import datetime
import logging
import os
import re
import time
from collections.abc import Callable, Iterator
from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Template
from jinja2.filters import FILTERS, pass_environment
from jinja2.sandbox import SandboxedEnvironment
from ubiquerg import is_url

from . import authormark
from .const import (
    AUTHORMARK_KEY,
    BIB_SOURCE_GDRIVE,
    BIB_SOURCE_KEY,
    EXTRACT_TITLE_KEY,
    GOOGLE_DOC_TARGET_TYPE,
    GOOGLE_DOCS_KEY,
    REMOTE_CACHE_SUBDIR,
    TARGET_TYPE_KEY,
)
from .exceptions import (
    BibliographyFetchError,
    ConfigError,
    FetchError,
    OfflineError,
    TargetError,
)
from .inputs import (
    MD_FILES_KEY,
    YAML_FILES_KEY,
    process_data,
    read_cached_url,
    remote_cache_path,
    resolve_extract_sections,
)
from .utilities import (
    MyTemplate,
    atomic_replace_target,
    deep_update,
    expand_dict_templates,
    format_command,
    make_abspath,
    read_url,
    recursive_get,
    run_cmd,
)

_LOGGER = logging.getLogger(__name__)


tpl_generic = """
{{ _global_frontmatter.fenced}}{{ content }}
"""


@pass_environment
def datetimeformat(
    environment: Any,
    value: Any,
    to_format: str = "%Y-%m-%d",
    from_format: str = "%Y-%m-%d",
) -> str:
    """Format a date/time value from one format to another.

    A Jinja2 filter that converts date strings between different formats.
    Handles Unix timestamps when from_format is '%s'.

    Args:
        environment: The Jinja2 environment (automatically passed).
        value: The date value to format.
        to_format: The target strftime format string.
        from_format: The source strftime format string. Use '%s' for Unix timestamps.

    Returns:
        Formatted date string, or original value if parsing fails.
    """
    if from_format == "%s":
        value = time.ctime(int(value))
        from_format = "%a %b %d %H:%M:%S %Y"
    value = str(value)
    try:
        return datetime.datetime.strptime(value, from_format).strftime(to_format)
    except ValueError as ve:
        _LOGGER.warning(ve)
        return value


@pass_environment
def extract_refs(environment: Any, value: str) -> list[str]:
    """Extract BibTeX reference keys from a string.

    A Jinja2 filter used by the nih_biosketch template to find references
    in prose blocks for adding citations to NIH "contributions" sections.
    References are denoted by [@BibTexKey] format.

    Args:
        environment: The Jinja2 environment (automatically passed).
        value: The string from which to extract references.

    Returns:
        List of extracted BibTeX reference keys without the @ prefix.

    Raises:
        Exception: If value cannot be processed (e.g., not a string type).
    """
    try:
        m = re.findall("@([a-zA-Z0-9_]+)", value)
    except TypeError:
        valtype = type(value)
        msg = f"Error: Can't extract references from a '{valtype}'."
        msg += "Your template may refer to a variable incorrectly. "
        msg += f"value: '{value}'"
        raise Exception(msg)

    _LOGGER.debug(f"Extracted refs: {m}")
    return m


# Add custom date formatter filter
FILTERS["date"] = datetimeformat
# Add custom reference extraction filter
FILTERS["extract_refs"] = extract_refs

# Every template markmeld renders goes through this sandbox. A template (and,
# with recursive rendering, the text it renders) can come from someone else:
# an uploaded Jinja resource or a co-author's document on a shared server.
# Plain ``jinja2.Template`` lets ``{{ ''.__class__.__mro__ ... }}`` reach
# Python and run code; the sandbox refuses unsafe attributes and calls.
# Made after the FILTERS lines above, so it has the custom filters too.
_JINJA = SandboxedEnvironment()


def make_template(source: str) -> Template:
    """A sandboxed Jinja template for ``source`` (keeps it as ``.source``)."""
    template = _JINJA.from_string(source)
    template.source = source
    return template


# m = extract_refs("abc; hello @test;me @second one; and finally @three")
# m


def assess_variable_matches(template_source: str, provided_vars: dict) -> dict:
    """
    Compare variables referenced in a Jinja2 template against provided variables.

    Args:
        template_source: The raw Jinja2 template source string
        provided_vars: Dict of variables that will be passed to the template

    Returns:
        dict with keys:
            - 'template_vars': set of variables referenced in the template
            - 'provided_vars': set of top-level keys provided to the template
            - 'missing': set of variables in template but not provided
            - 'unused': set of variables provided but not in template
    """
    from jinja2 import Environment, meta

    env = Environment()
    try:
        parsed = env.parse(template_source)
        template_vars = meta.find_undeclared_variables(parsed)
    except Exception as e:
        _LOGGER.warning(f"Could not parse template for variable analysis: {e}")
        return {
            "template_vars": set(),
            "provided_vars": set(),
            "missing": set(),
            "unused": set(),
        }

    provided_keys = set(provided_vars.keys())

    missing = template_vars - provided_keys
    unused = provided_keys - template_vars

    # Filter out internal/special variables that start with underscore
    missing = {v for v in missing if not v.startswith("_")}
    unused = {v for v in unused if not v.startswith("_")}

    return {
        "template_vars": template_vars,
        "provided_vars": provided_keys,
        "missing": missing,
        "unused": unused,
    }


def resolve_jinja_template_path(cfg: dict[str, Any]) -> str | None:
    """The ``jinja_template`` a config names, as an absolute path or a URL."""
    if "jinja_template" not in cfg or not cfg["jinja_template"]:
        return None
    root = cfg["mm_templates"] if "mm_templates" in cfg else None
    substituted = MyTemplate(cfg["jinja_template"]).safe_substitute(**cfg)
    if os.path.isabs(substituted):
        return substituted
    return make_abspath(substituted, cfg["_cfg_file_path"], root)


def load_template(
    cfg: dict[str, Any],
    remote_cache: str | None = None,
    url_guard: Callable[[str], None] | None = None,
) -> Template | None:
    """Load a Jinja2 template from a file or URL.

    Reads the jinja_template path from configuration and loads the template
    content. Supports both local files and remote URLs.

    Args:
        cfg: Configuration dictionary containing 'jinja_template' path and
            optional 'mm_templates' base directory.
        remote_cache: Offline builds only: read a URL template from this
            folder (filled by ``fetch_target``), never from the network.
        url_guard: Passed to :func:`~markmeld.utilities.read_url`.

    Returns:
        Jinja2 Template object with .source attribute containing raw content,
        or None if no jinja_template is configured.

    Raises:
        Exception: The template file is not found.
        FetchError: A URL template could not be read, or was refused.
    """

    jinja_tpl = resolve_jinja_template_path(cfg)
    if jinja_tpl is None:
        return None
    _LOGGER.info(f"MM | jinja template: {jinja_tpl}")
    try:
        if is_url(jinja_tpl) and remote_cache is not None:
            jinja_tpl_contents = read_cached_url(remote_cache, jinja_tpl)
        elif is_url(jinja_tpl):
            jinja_tpl_contents = read_url(jinja_tpl, url_guard)
        else:
            if not os.path.isfile(jinja_tpl):
                _LOGGER.debug(cfg)
                raise Exception(f"jinja_template file not found: {jinja_tpl}")

            with open(jinja_tpl, "r") as f:
                jinja_tpl_contents = f.read()
        t = make_template(jinja_tpl_contents)
    except TypeError:
        raise Exception(f"Unable to open jinja_template. Path: {jinja_tpl}")
    return t


BIBDB_RENAMED = "`bibdb` was renamed to `bibliography` (target {target})"


def reject_bibdb(meta: dict[str, Any], target_name: str | None) -> None:
    """Fail on the retired `bibdb` key or a `{bibdb}` command placeholder.

    `bibliography` is the one bibliography setting. `bibdb` is not an alias.
    """
    command = meta.get("command")
    if "bibdb" in meta or (isinstance(command, str) and "{bibdb}" in command):
        raise ConfigError(BIBDB_RENAMED.format(target=target_name))


def append_bibliography_block(markdown: str, bibliography: str | list[str] | None) -> str:
    """Append a metadata block setting `bibliography` to rendered markdown.

    pandoc keeps the later value when two metadata blocks set the same field,
    so a block at the very end beats any `bibliography:` the document or the
    template wrote. This is what makes the target's value reach pandoc no
    matter what the Jinja template emits, without `--bibliography`.
    """
    if not bibliography:
        return markdown
    block = yaml.safe_dump({"bibliography": bibliography}, default_flow_style=False)
    body = markdown.rstrip("\n")
    return f"{body}\n\n---\n{block}---\n"


def defining_dir(meta: dict[str, Any]) -> str | None:
    """The folder of the config file that defines a target.

    ``_defpath`` is the config file's path when loaded from a file, but a
    folder in configs built in code.
    """
    defpath = meta.get("_defpath")
    if defpath and not os.path.isdir(defpath):
        return os.path.dirname(defpath)
    return defpath


def doc_ids(google_docs: dict[str, Any] | None) -> dict[str, str]:
    """The Google Doc ids in a ``google_docs`` map, by variable name.

    Skips the reserved ``folder_id`` key (the Drive folder, not a Doc) and
    empty or non-string values.
    """
    return {
        k: v
        for k, v in (google_docs or {}).items()
        if k != "folder_id" and isinstance(v, str) and v
    }


class Target:
    """Represents a single build target in markmeld.

    Holds configuration data, metadata, and build state for a target.
    Combines variables for template rendering with variables for command
    execution into a unified concept.

    Attributes:
        root_cfg: The root configuration dictionary from _markmeld.yaml.
        target_name: Name of this target.
        meta: Merged metadata dictionary for this target.
        messages: List of status messages from building.
        returncode: Return code from command execution (None if not run).
        stdout: Captured stdout from subprocess.
        stderr: Captured stderr from subprocess.
        melded_input: Data dictionary passed to template (set during build).
        melded_output: Rendered template output (set during build).
    """

    def __init__(
        self,
        root_cfg: dict[str, Any] | None = None,
        target_name: str | None = None,
        vardata: list[str] | None = None,
    ) -> None:
        """Initialize a Target object.

        Args:
            root_cfg: The root configuration dictionary from _markmeld.yaml.
            target_name: Name of the target to build.
            vardata: Optional list of "key=value" strings for CLI variables.

        Raises:
            TargetError: If targets are not specified or target_name not found.
        """
        if root_cfg is None:
            root_cfg = {}
        self.root_cfg = root_cfg
        self.target_name = target_name

        # Initialize some local variables
        self.messages = []  # A list of messages
        self.returncode = None
        self.stdout = ""  # Capture stdout from subprocess
        self.stderr = ""  # Capture stderr from subprocess

        meta = {}
        meta["now"] = date.today().strftime("%s")
        meta["today"] = date.today().strftime("%Y-%m-%d")
        meta["target_name"] = target_name

        # Since a target has available to it all the variables in the _markmeld.yaml
        # config file, we start from there, then make a few changes:
        # 1. Elevate the variables in the given target up one level.
        # 2. To simplify debugging and reduce memory, remove the 'targets' key

        # _LOGGER.info(list(data["targets"].keys()))
        _LOGGER.debug(f"MM | Creating Target object for target: {target_name}")

        if target_name:
            if "targets" not in root_cfg:
                error_msg = "No targets specified in config."
                _LOGGER.error(error_msg)
                raise TargetError(error_msg)
            if target_name not in list(root_cfg["targets"].keys()):
                error_msg = f"Target {target_name} not found"
                _LOGGER.error(error_msg)
                raise TargetError(error_msg)
            meta = deep_update(meta, self.resolve_target_inheritance(target_name))
            _LOGGER.debug(f"Config for this target: {root_cfg['targets'][target_name]}")

        # del meta["targets"]
        meta["_cfg_file_path"] = root_cfg["_cfg_file_path"]
        meta.pop("version", None)  # a config-file field, not a template variable

        if vardata:
            cli_vars = {y[0]: y[1] for y in [x.split("=") for x in vardata]}
            meta.update(cli_vars)
        else:
            cli_vars = {}

        reject_bibdb(meta, target_name)

        # Inject embedded resource variables EARLY (before command generation)
        # This allows user variables containing resource references to be expanded
        from .resource_manager import inject_resource_variables

        meta = inject_resource_variables(meta)

        # Expand template variables in meta values (e.g., csl: "{mm-csl-nature}")
        # before the pandoc command is generated
        expand_dict_templates(meta)

        if "command" not in meta:
            meta["command"] = self._build_default_command(meta)
            # markmeld's own pandoc command: safe to append metadata to its stdin
            meta["_default_command"] = True

        _LOGGER.debug(f"meta: {meta}")
        self.meta = meta
        _LOGGER.debug(f"MM | Config file path: {self.meta['_cfg_file_path']}")
        if "output_file" in self.meta:
            _LOGGER.info(f"MM | Output file: {self.meta['output_file']}")

    @staticmethod
    def _build_default_command(meta: dict[str, Any]) -> str:
        """Build a default pandoc command from target metadata."""
        from .resource_manager import get_filter_path

        options_array = []

        if "latex_template" in meta:
            options_array.append('--template "{latex_template}"')

        # No --bibliography: the target's `bibliography` reaches pandoc through
        # document metadata (see MarkdownMelder._apply_target_bibliography).

        if "csl" in meta:
            options_array.append('--csl "{csl}"')

        # Citation group targets: add the consistent-citations Lua filter
        # and skip --citeproc (the filter handles citeproc internally)
        has_citation_group = "_citation_group_sources" in meta and meta["_citation_group_sources"]

        if has_citation_group:
            filter_path = get_filter_path("consistent-citations")
            if filter_path:
                options_array.append(f'--lua-filter "{filter_path}"')
                # Add citation_group_sources as metadata
                for source_path in meta["_citation_group_sources"]:
                    options_array.append(f"--metadata=citation_group_sources:{source_path}")
                # Add suppress-bibliography and bibliography-only metadata if set
                if meta.get("suppress-bibliography"):
                    options_array.append("--metadata=suppress-bibliography:true")
                if meta.get("bibliography-only"):
                    options_array.append("--metadata=bibliography-only:true")
                if meta.get("_cite_numbers_out"):
                    options_array.append(
                        f"--metadata=citation_numbers_out:{meta['_cite_numbers_out']}"
                    )
        elif "citeproc" in meta and meta["citeproc"]:
            options_array.append("--citeproc")

        if "lua_filters" in meta and meta["lua_filters"]:
            filters_list = meta["lua_filters"]
            if isinstance(filters_list, str):
                filters_list = [filters_list]
            for filter_ref in filters_list:
                options_array.append(f'--lua-filter "{filter_ref}"')

        # Unconditional, and last so it also cleans up anything citeproc or an
        # earlier filter inserted. Authors paste "≤", "×" and friends into prose
        # from Word and email; pdflatex (pandoc's default engine) has no inputenc
        # mapping for the Mathematical Operators block, so one pasted character
        # kills the whole PDF. Fixing it here rather than in a LaTeX template
        # covers every template at once -- including the ones that live in a
        # Google Drive sync cache and cannot be version controlled. The filter
        # installs itself only for LaTeX output; every other writer is untouched.
        unicode_filter = get_filter_path("unicode-symbols")
        if unicode_filter:
            options_array.append(f'--lua-filter "{unicode_filter}"')

        if "output_file" in meta:
            options_array.append('-o "{output_file}"')

        if "pandoc_extra_args" in meta and meta["pandoc_extra_args"]:
            extra_args = meta["pandoc_extra_args"]
            if isinstance(extra_args, list):
                options_array.extend(extra_args)
            else:
                options_array.append(extra_args)

        options = " ".join(options_array)
        return f"pandoc {options}"

    def __repr__(self) -> str:
        """Return YAML representation of target metadata."""
        return yaml.dump(self.__dict__["meta"], default_flow_style=False)

    def add_message(self, message: str, status: str = "success") -> None:
        """Add a status message to the target's message list.

        Args:
            message: The message text to add.
            status: Message status, either 'success' or 'fail'.
        """
        if status == "fail":
            _LOGGER.warning(message)
        self.messages.append({"status": status, "message": message})

    def report(self, print_output: bool = False, dump_output: bool = False) -> None:
        """Report the results of building this target.

        Logs status messages, stdout/stderr from commands, and success/failure status.
        Moved from CLI to make it accessible for API usage.

        Args:
            print_output: Whether output was printed only (no command run).
            dump_output: Whether output was dumped for debugging.
        """
        color_red = "\x1b[31;20m"
        color_reset = "\x1b[0m"
        color_green = "\x1b[32;20m"

        # Report any messages collected during build
        for item in self.messages:
            if item["status"] == "fail":
                color_code = color_red
            else:
                color_code = color_green
            _LOGGER.info(f"{color_code}{item['status']}: {item['message']}{color_reset}")

        # Print captured stdout/stderr from subprocess commands
        if self.stdout and self.stdout.strip():
            _LOGGER.info("Command output (stdout):")
            print(self.stdout)

        if self.stderr and self.stderr.strip():
            _LOGGER.info("Command errors (stderr):")
            print(self.stderr)

        # Report success/failure
        if self.returncode != 0:
            _LOGGER.error(f"{color_red}Building target '{self.target_name}' failed.{color_reset}")
            return

        # Report output location
        if "output_file" in self.meta and self.meta["output_file"]:
            _LOGGER.info(
                f"Target '{self.target_name}' built successfully -> {self.meta['output_file']}"
            )
        else:
            _LOGGER.info(f"Target '{self.target_name}' built successfully")

        _LOGGER.info(f"Return code: {self.returncode}")

    def resolve_target_inheritance(self, target_name: str) -> dict[str, Any]:
        """Resolve configuration inheritance for a target.

        Recursively resolves the 'inherit_from' chain to build the complete
        configuration for a target, merging parent configurations in order.

        Args:
            target_name: Name of the target to resolve.

        Returns:
            Merged configuration dictionary for the target.

        Raises:
            TargetError: If an inherited target is not found.
        """
        root_cfg = self.root_cfg
        if "targets" not in root_cfg:
            error_msg = "No targets specified in config."
            _LOGGER.debug(error_msg)
            return {}
        if target_name not in list(root_cfg["targets"].keys()):
            error_msg = f"Target inherits from target '{target_name}', which was not found. Did you forget an import?"
            _LOGGER.error(error_msg)
            raise TargetError(error_msg)
            # return {}
        # _LOGGER.debug(f"Root cft targets: {root_cfg['targets']}")

        if "inherit_from" not in root_cfg["targets"][target_name]:
            ## base case
            return root_cfg["targets"][target_name]
        else:
            ## recurse
            accumulated = {}
            # root_cfg["targets"][target_name]
            inherit_from = root_cfg["targets"][target_name]["inherit_from"]
            # del accumulated["inherit_from"]
            if not isinstance(inherit_from, list):
                inherit_from = [inherit_from]
            for base_target in inherit_from:
                _LOGGER.info(f"Loading from base target: {base_target}")
                base_target_data = self.resolve_target_inheritance(base_target)
                accumulated = deep_update(accumulated, base_target_data)

            accumulated = deep_update(accumulated, root_cfg["targets"][target_name])
            return accumulated


class MarkdownMelder:
    """Main class for the markmeld package.

    Responsible for building targets specified in the markmeld config file.
    Orchestrates template rendering, data processing, and command execution.

    Attributes:
        cfg: The configuration dictionary from _markmeld.yaml.
        target_objects: Cache of built Target objects.
    """

    def __init__(
        self,
        cfg: dict[str, Any],
        offline: bool = False,
        url_guard: Callable[[str], None] | None = None,
    ) -> None:
        """Initialize a MarkdownMelder instance.

        Args:
            cfg: The configuration dictionary from _markmeld.yaml.
            offline: Build from the cache only. Nothing calls Google, authormark
                or any URL; everything outside comes from what
                :meth:`fetch_target` put in ``_cache_root``, and anything
                missing fails the target with an :class:`OfflineError` message.
                No credentials are needed.
            url_guard: Called with every URL before markmeld requests it
                (each redirect hop too, and the authormark base URL); it
                refuses a URL by raising, and markmeld then raises
                :class:`FetchError`. For servers that build other people's
                configs. Without it any http or https URL is read.
        """
        _LOGGER.info("Initializing MarkdownMelder...")
        self.cfg = cfg
        self.offline = offline
        self.url_guard = url_guard
        self.target_objects = {}
        # Build citation group lookup: target_name -> group_name
        self._citation_group_map = {}
        if "citation_groups" in cfg:
            for group_name, target_list in cfg["citation_groups"].items():
                for tgt_name in target_list:
                    self._citation_group_map[tgt_name] = group_name

    def _gdrive_processor(self):
        """Create a GoogleDriveProcessor rooted at this config's cache root."""
        from .google_drive import GoogleDriveProcessor

        return GoogleDriveProcessor(cache_root=self.get_cache_root(), offline=self.offline)

    def _remote_cache(self) -> str | None:
        """Offline: the folder URL sources are read from. Online: None (live)."""
        if not self.offline:
            return None
        return os.path.join(self.get_cache_root(), REMOTE_CACHE_SUBDIR)

    def get_cache_root(self) -> str:
        """
        Get the cache root directory from configuration.

        Returns:
            Path to cache root directory (defaults to ".cache" if not configured)
        """
        cache_root = self.cfg.get("_cache_root", ".cache")
        _LOGGER.debug(
            f"get_cache_root() returning: {cache_root} (found in config: {'_cache_root' in self.cfg})"
        )
        return cache_root

    def open_target(self, target_name: str) -> str | bool:
        """Get the output file path for a target if it should be opened.

        Args:
            target_name: Name of the target.

        Returns:
            Output file path string if target has output and should be opened,
            False otherwise.
        """
        tgt = Target(self.cfg, target_name)

        if tgt.meta["output_file"] and "stopopen" not in tgt.meta:
            return tgt.meta["output_file"]
        else:
            return False

    def describe_target(self, target_name: str) -> bool:
        """Log description of a target's configuration.

        Args:
            target_name: Name of the target to describe.

        Returns:
            Always returns True.
        """
        tgt = Target(self.cfg, target_name)
        _LOGGER.info(f"MM | Describing target: {tgt.target_name}")
        _LOGGER.info(tgt)
        return True

    def _fetch_drive_bibliography(
        self, tgt: Target, gdp: Any, google_docs: dict[str, Any], force_refresh: bool
    ) -> bool:
        """Fill a ``bib_source: gdrive`` target's ``bibliography`` from Drive.

        Each relative entry of the target's ``bibliography`` (a string or a
        list) names a file in the project's Drive folder. It is fetched into
        ``<cache_root>/_project/bib/``, shared by every target of the project,
        and the entry is replaced by that absolute path. Absolute entries are
        local files and are left alone. The target setting decides the fetch,
        never anything written inside the Google Doc.

        Returns:
            False when the build must fail: no ``bibliography``, no folder, a
            file not in the folder, or Drive failed with no cached copy.
        """
        bibliography = tgt.meta.get("bibliography")
        if not bibliography:
            _LOGGER.error(
                f"MM | bib_source: gdrive needs a bibliography (target {tgt.target_name}): "
                "set `bibliography: <file name in the Drive folder>` on the target"
            )
            return False
        entries = bibliography if isinstance(bibliography, list) else [bibliography]

        resolved = []
        folder_id = None
        for entry in entries:
            if os.path.isabs(entry):
                resolved.append(entry)
                continue
            if self.offline:
                cached = gdp.project_bibliography_path(entry)
                if not cached.exists():
                    raise OfflineError(
                        f"Bibliography {Path(entry).name} is not in the cache (it was never fetched)"
                    )
                resolved.append(str(cached))
                continue
            if folder_id is None:
                folder_id = google_docs.get("folder_id")
                if not folder_id:
                    first_doc = next(iter(doc_ids(google_docs).values()), None)
                    folder_id = gdp.resolve_folder_id(first_doc) if first_doc else None
            path = self._fetch_one_drive_bib(gdp, entry, folder_id, force_refresh)
            if path is None:
                return False
            resolved.append(path)

        tgt.meta["bibliography"] = resolved if isinstance(bibliography, list) else resolved[0]
        return True

    @staticmethod
    def _fetch_one_drive_bib(
        gdp: Any, entry: str, folder_id: str | None, force_refresh: bool
    ) -> str | None:
        """Fetch one Drive bib; return its local path, or None to fail the build."""
        name = Path(entry).name
        if not folder_id:
            _LOGGER.error(f"MM | Bibliography {name}: no Drive folder to fetch it from")
            return None
        try:
            fetched = gdp.fetch_project_bibliography(entry, folder_id, force_refresh)
        except BibliographyFetchError as e:
            _LOGGER.error(f"MM | Bibliography {name}: {e}")
            return None
        except Exception as e:
            cached = gdp.project_bibliography_path(entry)
            if not cached.exists():
                _LOGGER.error(f"MM | Bibliography {name}: Drive check failed ({e}), no cached copy")
                return None
            _LOGGER.warning(
                f"MM | Bibliography {name}: Drive check failed ({e}); "
                f"using cached copy {cached} (may be stale)"
            )
            return str(cached)
        _LOGGER.info(f"MM | Bibliography {name}: {fetched['status']} (Drive md5)")
        _LOGGER.info(f"MM | Bibliography path: {fetched['path']}")
        return fetched["path"]

    @staticmethod
    def _apply_target_bibliography(tgt: Target) -> None:
        """Make the target's ``bibliography`` the document's, at top priority.

        A relative entry becomes absolute when the file exists under the
        target's ``_defpath`` (then ``_workpath``); otherwise it is left
        relative for pandoc's ``--resource-path`` to find. The value goes into
        ``frontmatter_overrides``, which beats every other metadata source. An
        empty value means the target has no bibliography of its own, so a
        document's own ``bibliography:`` line stays in effect.
        """
        bibliography = tgt.meta.get("bibliography")
        if not bibliography:
            tgt.meta.pop("bibliography", None)
            return

        bases = [defining_dir(tgt.meta), tgt.meta.get("_workpath")]

        def resolve(entry: str) -> str:
            if os.path.isabs(entry):
                return entry
            for base in bases:
                if base:
                    candidate = os.path.normpath(os.path.join(base, entry))
                    if os.path.exists(candidate):
                        return candidate
            return entry

        if isinstance(bibliography, list):
            resolved = [resolve(str(b)) for b in bibliography]
        else:
            resolved = resolve(str(bibliography))
        tgt.meta["bibliography"] = resolved
        # Copy: frontmatter_overrides may be shared with the root config.
        overrides = dict(tgt.meta.get("frontmatter_overrides") or {})
        overrides["bibliography"] = resolved
        tgt.meta["frontmatter_overrides"] = overrides

    def preprocess_google_doc(self, tgt: Target) -> Target | None:
        """Preprocess a Google Doc target by fetching document and figures.

        Downloads the Google Doc content and associated figures to local cache,
        then transforms the target's data configuration to use the cached content.

        Args:
            tgt: Target object with google-doc type configuration.

        Returns:
            Modified Target object with local cached content, or None on failure.
        """
        try:
            # Extract Google Doc configuration
            if "data" not in tgt.meta or GOOGLE_DOCS_KEY not in tgt.meta["data"]:
                _LOGGER.error(f"Google Doc target missing 'data.{GOOGLE_DOCS_KEY}' configuration")
                return None

            google_docs = tgt.meta["data"][GOOGLE_DOCS_KEY]

            # google_docs should now be a dict like:
            # { "manuscript": "doc_id_1", "data": "doc_id_2" }
            if not isinstance(google_docs, dict):
                _LOGGER.error(
                    f"Google Doc target 'data.{GOOGLE_DOCS_KEY}' must be a dictionary mapping variable names to document IDs"
                )
                return None

            if not google_docs:
                _LOGGER.error(f"Google Doc target 'data.{GOOGLE_DOCS_KEY}' dictionary is empty")
                return None

            force_refresh = tgt.meta.get("force_refresh", False)

            # Initialize Google Drive processor with cache root
            _LOGGER.info(f"MM | Using cache root from config: {self.get_cache_root()}")
            gdp = self._gdrive_processor()
            cite_numbers = self._table_cite_numbers(tgt.target_name, gdp, google_docs)
            used_cite_numbers: dict[str, int] = {}

            md_content = {}

            # `folder_id` is a RESERVED key naming the Drive folder that holds
            # the docs' figures and the project bibliography. It is NOT a document to download,
            # so it is pulled out here and skipped in the download loop below.
            folder_id = google_docs.get("folder_id")

            if tgt.meta.get(BIB_SOURCE_KEY) == BIB_SOURCE_GDRIVE:
                if not self._fetch_drive_bibliography(tgt, gdp, google_docs, force_refresh):
                    return None

            # Process each Google Doc
            for var_name, doc_id in google_docs.items():
                if var_name == "folder_id":
                    continue
                if not doc_id:
                    _LOGGER.warning(f"Skipping empty doc_id for variable '{var_name}'")
                    md_content[var_name] = ""
                    continue

                # Ensure doc_id is a string (handle tuple/list configurations)
                if not isinstance(doc_id, str):
                    _LOGGER.error(
                        f"Document ID for '{var_name}' must be a string, got {type(doc_id)}: {doc_id}"
                    )
                    raise ValueError(
                        f"Document ID for '{var_name}' must be a string, got {type(doc_id)}: {doc_id}"
                    )

                _LOGGER.info(f"MM | Fetching Google Doc '{var_name}': {doc_id}")

                # Process document and figures in one pass
                _LOGGER.info(
                    f"MM | Processing document '{var_name}' and all associated figures/CSVs..."
                )
                result = gdp.process_document_figures(
                    doc_id,
                    folder_id,  # reserved folder_id if given; else parent is auto-resolved
                    force_refresh=force_refresh,
                    cite_numbers=cite_numbers,
                )
                used_cite_numbers.update(result["used_cite_numbers"])

                # Store content using the variable name as the key
                md_content[var_name] = result["document"]

                # Log figure processing results
                if "results" in result:
                    results = result["results"]
                    if results.get("processed"):
                        _LOGGER.info(
                            f"MM | Processed {len(results['processed'])} figures/CSVs for '{var_name}'"
                        )
                    if results.get("skipped"):
                        _LOGGER.info(
                            f"MM | Skipped {len(results['skipped'])} unchanged figures/CSVs for '{var_name}'"
                        )
                    if results.get("failed"):
                        _LOGGER.warning(
                            f"MM | Failed to process {len(results['failed'])} figures/CSVs for '{var_name}'"
                        )

            # Tables that printed citation numbers: have consistent-citations
            # report pandoc's numbers so the build can check them.
            if used_cite_numbers:
                tgt.meta["_table_cite_numbers"] = used_cite_numbers
                tgt.meta["_cite_numbers_out"] = str(
                    Path(self.get_cache_root()).resolve()
                    / "_cite_numbers"
                    / f"{tgt.target_name}.json"
                )

            # Transform target data: preserve existing fields (like variables),
            # remove processed google_docs, add md_content
            existing_data = tgt.meta.get("data", {})
            _LOGGER.info(f"MM | Existing data keys before transform: {list(existing_data.keys())}")
            if "variables" in existing_data:
                _LOGGER.info(f"MM | Preserving variables: {existing_data['variables']}")
            existing_data.pop(GOOGLE_DOCS_KEY, None)  # Remove processed google_docs
            tgt.meta["data"] = deep_update(
                existing_data, {"md_content": md_content}, warn_override=False
            )
            _LOGGER.info(f"MM | Final data keys after transform: {list(tgt.meta['data'].keys())}")

            # Remove the type field so it processes as a normal target
            del tgt.meta[TARGET_TYPE_KEY]

            _LOGGER.info("MM | Google Doc preprocessing complete")
            return tgt

        except OfflineError:
            raise
        except Exception as e:
            _LOGGER.error(f"Error preprocessing Google Doc: {e}")
            import traceback

            _LOGGER.error(f"Full traceback:\n{traceback.format_exc()}")
            return None

    def preprocess_authormark(self, tgt: Target) -> Target | None:
        """Inject the target's authormark author block (see :mod:`markmeld.authormark`).

        Returns:
            The Target, or None on failure (like ``preprocess_google_doc``).

        Raises:
            OfflineError: An offline melder and the block was never fetched.
        """
        try:
            slug, payload = authormark.load_payload(
                tgt.meta,
                self.cfg,
                self.get_cache_root(),
                offline=self.offline,
                force_refresh=tgt.meta.get("force_refresh", False),
                url_guard=self.url_guard,
            )
        except FetchError as e:
            _LOGGER.error(str(e))
            return None
        authormark.apply_payload(tgt.meta, payload)
        _LOGGER.info(f"MM | Injected authormark author block for slug '{slug}'")
        return tgt

    def _table_cite_numbers(self, target_name: str, gdp: Any, google_docs: dict):
        """A callable giving ``{cite key: number}`` for tables that cite papers.

        Numbers follow the consistent-citations rule (first appearance across
        the citation group's sources, in group order); a target outside a group
        uses its own Docs. Computed once, on first use, from the cached Doc
        text (no lock taken, no Google call), so tables without citations cost
        nothing. A Doc not yet in the cache makes the numbering fail, logged.
        """
        box: dict[str, Any] = {}

        def texts() -> list[str]:
            group = self._citation_group_map.get(target_name)
            if group is None:
                return [gdp.citation_text(doc_id) for doc_id in doc_ids(google_docs).values()]
            out: list[str] = []
            seen_paths: set[str] = set()
            seen_docs: set[str] = set()
            for _, md_paths, ids in self._citation_group_sources(group):
                for abs_path in md_paths or []:
                    if abs_path not in seen_paths and os.path.exists(abs_path):
                        seen_paths.add(abs_path)
                        out.append(Path(abs_path).read_text(encoding="utf-8"))
                for doc_id in ids or []:
                    if doc_id not in seen_docs:
                        seen_docs.add(doc_id)
                        out.append(gdp.citation_text(doc_id))
            return out

        def numbers() -> dict[str, int] | None:
            if "numbers" not in box:
                from .table_citations import citation_numbers

                try:
                    box["numbers"] = citation_numbers(texts())
                except Exception as e:
                    _LOGGER.error(f"MM | Table citations: could not number citations: {e}")
                    box["numbers"] = None
            return box["numbers"]

        return numbers

    def _citation_group_sources(
        self, group: str
    ) -> Iterator[tuple[str, list[str] | None, list[str] | None]]:
        """Each target of a citation group: (name, absolute md_files paths, Doc ids).

        Doc ids are listed only for ``type: google-doc`` targets. A name that is
        not a target in the config yields ``(name, None, None)``; each caller
        decides whether that is an error.
        """
        targets = self.cfg.get("targets", {})
        for name in self.cfg["citation_groups"][group]:
            if name not in targets:
                yield name, None, None
                continue
            sib = Target(self.cfg, name).meta
            data = sib.get("data", {}) or {}
            workpath = sib.get("_workpath", os.path.dirname(self.cfg.get("_cfg_file_path", "")))
            md_paths = [
                p if os.path.isabs(p) else os.path.normpath(os.path.join(workpath, p))
                for p in (data.get(MD_FILES_KEY) or {}).values()
            ]
            is_gdoc = sib.get(TARGET_TYPE_KEY) == GOOGLE_DOC_TARGET_TYPE
            ids = list(doc_ids(data.get(GOOGLE_DOCS_KEY)).values()) if is_gdoc else []
            yield name, md_paths, ids

    def _resolve_citation_group_sources(
        self, target_name: str, force_refresh: bool = False
    ) -> list[str] | None:
        """Resolve absolute file paths for all markdown sources in a target's citation group.

        Handles both ``md_files`` siblings and ``google-doc`` siblings (whose
        markdown is fetched through the Google Doc cache). Sibling configs are
        resolved through ``Target`` so ``inherit_from`` is honored.

        Args:
            target_name: Name of the target to resolve group sources for.
            force_refresh: If True, bypass the Google Doc cache.

        Returns:
            List of absolute file paths to markdown source files for all targets
            in the citation group, in group order, de-duplicated. Returns None if
            the target is not in a citation group.

        Raises:
            TargetError: If the target is in a group but a sibling source cannot
                be resolved, or no sources are found at all.
        """
        if target_name not in self._citation_group_map:
            return None

        group_name = self._citation_group_map[target_name]
        source_paths = []
        seen_paths = set()
        seen_docs = set()
        gdp = None

        def add(path: str) -> None:
            if path not in seen_paths:
                seen_paths.add(path)
                source_paths.append(path)

        for sibling_name, md_paths, ids in self._citation_group_sources(group_name):
            if md_paths is None:
                raise TargetError(
                    f"Citation group '{group_name}': target '{sibling_name}' not in config"
                )
            for abs_path in md_paths:
                if not os.path.exists(abs_path):
                    raise TargetError(
                        f"Citation group source not found for '{sibling_name}': {abs_path}"
                    )
                add(abs_path)

            for doc_id in ids:
                if doc_id in seen_docs:
                    continue
                seen_docs.add(doc_id)
                try:
                    gdp = gdp or self._gdrive_processor()
                    add(gdp.citation_source(doc_id, force_refresh))
                except OfflineError:
                    raise
                except Exception as e:
                    raise TargetError(
                        f"Citation group '{group_name}': could not fetch Google Doc "
                        f"'{doc_id}' for '{sibling_name}': {e}"
                    ) from e

        if not source_paths:
            raise TargetError(
                f"Citation group '{group_name}': no citation sources found for '{target_name}'"
            )
        return source_paths

    def _run_pandoc_citation_group(self, markdown_content: str, tgt: "Target") -> str:
        """Run pandoc with the consistent-citations filter for citation group processing.

        This is used when print_only=True to still process citations consistently.
        Pipes the markdown through pandoc with the Lua filter, outputting plain text.

        Args:
            markdown_content: Rendered markdown content to process.
            tgt: Target object with metadata.

        Returns:
            Pandoc-processed output as plain text.
        """
        import subprocess

        from .resource_manager import get_filter_path

        filter_path = get_filter_path("consistent-citations")
        if not filter_path:
            _LOGGER.error("consistent-citations filter not found")
            return markdown_content

        citation_group_sources = tgt.meta.get("_citation_group_sources", [])
        workpath = tgt.meta.get("_workpath", ".")

        # Build pandoc command for plain text output with citation processing
        cmd_parts = ["pandoc", "--from=markdown", "--to=plain"]
        cmd_parts.append(f'--lua-filter="{filter_path}"')

        # The rendered content may not carry the target's bibliography (that
        # depends on the template), so append it as the last metadata block,
        # the same way the real build does. No --bibliography.
        markdown_content = append_bibliography_block(markdown_content, tgt.meta.get("bibliography"))

        # Add CSL if specified
        if "csl" in tgt.meta:
            csl = tgt.meta["csl"]
            if not os.path.isabs(csl):
                csl = os.path.normpath(os.path.join(workpath, csl))
            cmd_parts.append(f'--csl="{csl}"')

        # Add citation_group_sources as metadata
        for source_path in citation_group_sources:
            cmd_parts.append(f"--metadata=citation_group_sources:{source_path}")

        # Add suppress-bibliography and bibliography-only as metadata if set
        if tgt.meta.get("suppress-bibliography"):
            cmd_parts.append("--metadata=suppress-bibliography:true")
        if tgt.meta.get("bibliography-only"):
            cmd_parts.append("--metadata=bibliography-only:true")

        cmd = " ".join(cmd_parts)
        _LOGGER.info(f"MM | Citation group pandoc command: {cmd}")

        # Determine cwd
        if os.path.isdir(workpath):
            cwd = workpath
        else:
            cwd = os.path.dirname(workpath)

        p = subprocess.Popen(
            cmd,
            shell=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
        )
        stdout, stderr = p.communicate(input=markdown_content.encode())

        if p.returncode != 0:
            _LOGGER.error(
                f"Pandoc citation group processing failed: {stderr.decode('utf-8', errors='replace')}"
            )
            return markdown_content

        if stderr:
            _LOGGER.debug(f"Pandoc stderr: {stderr.decode('utf-8', errors='replace')}")

        return stdout.decode("utf-8", errors="replace")

    def _run_pandoc_citeproc(self, markdown_content: str, tgt: "Target") -> str:
        """Run pandoc with --citeproc for normal citation processing.

        Used in print_only mode for targets that have a bibliography but are
        not in a citation group.

        Args:
            markdown_content: Rendered markdown content to process.
            tgt: Target object with metadata.

        Returns:
            Pandoc-processed output as plain text.
        """
        import subprocess

        workpath = tgt.meta.get("_workpath", ".")

        cmd_parts = ["pandoc", "--from=markdown", "--to=plain", "--citeproc"]

        # The rendered content may not carry the target's bibliography (that
        # depends on the template), so append it as the last metadata block,
        # the same way the real build does. No --bibliography.
        markdown_content = append_bibliography_block(markdown_content, tgt.meta.get("bibliography"))

        if "csl" in tgt.meta:
            csl = tgt.meta["csl"]
            if not os.path.isabs(csl):
                csl = os.path.normpath(os.path.join(workpath, csl))
            cmd_parts.append(f'--csl="{csl}"')

        cmd = " ".join(cmd_parts)
        _LOGGER.info(f"MM | Citeproc pandoc command: {cmd}")

        if os.path.isdir(workpath):
            cwd = workpath
        else:
            cwd = os.path.dirname(workpath)

        p = subprocess.Popen(
            cmd,
            shell=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
        )
        stdout, stderr = p.communicate(input=markdown_content.encode())

        if p.returncode != 0:
            _LOGGER.error(
                f"Pandoc citeproc processing failed: {stderr.decode('utf-8', errors='replace')}"
            )
            return markdown_content

        return stdout.decode("utf-8", errors="replace")

    # ------------------------------------------------------------------
    # Fetch: every outside call of a build, and nothing else
    # ------------------------------------------------------------------

    def fetch_target(self, target_name: str, force_refresh: bool = False) -> list[str]:
        """Fill the cache with everything outside that building a target reads.

        Walks the target, its ``prebuild`` and ``postbuild`` targets (and
        theirs), and its citation-group siblings. For each it runs only the
        steps that need the network or credentials: every Google Doc and its
        figures (:meth:`GoogleDriveProcessor.fetch_document`), the
        ``bib_source: gdrive`` bibliography, the authormark payload, and any
        URL in ``md_files`` or ``jinja_template`` (saved under
        ``<cache_root>/_remote/``). Nothing is converted or rendered, so an
        offline melder (``MarkdownMelder(cfg, offline=True)``) can then build
        from this cache with no network.

        Returns:
            One line per thing fetched, for a build log.

        Raises:
            FetchError: A source failed and there is no cached copy to use.
        """
        if self.offline:
            raise FetchError("an offline melder cannot fetch")
        fetched: list[str] = []
        fetched_docs: set[str] = set()
        text_docs: set[str] = set()
        seen: set[str] = set()
        gdp_box: list[Any] = []

        def gdp() -> Any:
            if not gdp_box:
                gdp_box.append(self._gdrive_processor())
            return gdp_box[0]

        targets = self.cfg.get("targets", {})
        queue = [target_name]
        while queue:
            name = queue.pop(0)
            if name in seen or name not in targets:
                continue
            seen.add(name)
            tgt = Target(self.cfg, name)
            force = force_refresh or bool(tgt.meta.get("force_refresh", False))
            self._fetch_one_target(tgt, gdp, fetched_docs, force, fetched)
            for key in ("prebuild", "postbuild"):
                queue.extend(tgt.meta.get(key) or [])

            group = self._citation_group_map.get(name)
            for sibling, _, ids in self._citation_group_sources(group) if group else []:
                for doc_id in ids or []:
                    if doc_id in fetched_docs or doc_id in text_docs:
                        continue
                    text_docs.add(doc_id)
                    try:
                        gdp().fetch_doc_text(doc_id, force_refresh=force)
                    except Exception as e:
                        raise FetchError(
                            f"Citation group: could not fetch Google Doc {doc_id} "
                            f"of '{sibling}': {e}"
                        ) from e
                    fetched.append(f"Google Doc {doc_id} (citation source for {name})")
        return fetched

    def _fetch_one_target(
        self,
        tgt: Target,
        gdp: Any,
        fetched_docs: set[str],
        force_refresh: bool,
        fetched: list[str],
    ) -> None:
        """Run the outside steps of one target (see :meth:`fetch_target`)."""
        name = tgt.target_name
        data = tgt.meta.get("data") or {}

        if tgt.meta.get(TARGET_TYPE_KEY) == GOOGLE_DOC_TARGET_TYPE:
            google_docs = data.get(GOOGLE_DOCS_KEY)
            if isinstance(google_docs, dict) and google_docs:
                if tgt.meta.get(BIB_SOURCE_KEY) == BIB_SOURCE_GDRIVE:
                    if not self._fetch_drive_bibliography(tgt, gdp(), google_docs, force_refresh):
                        raise FetchError(
                            f"Target '{name}': the Drive bibliography could not be fetched"
                        )
                    fetched.append(f"Drive bibliography for {name}")
                folder_id = google_docs.get("folder_id")
                for var, doc_id in doc_ids(google_docs).items():
                    if doc_id in fetched_docs:
                        continue
                    fetched_docs.add(doc_id)
                    try:
                        res = gdp().fetch_document(doc_id, folder_id, force_refresh=force_refresh)
                    except Exception as e:
                        raise FetchError(f"Google Doc '{var}' ({doc_id}): {e}") from e
                    r = res.get("results", {})
                    line = (
                        f"Google Doc {var} ({doc_id}): {len(r.get('downloaded', []))} figure(s) "
                        f"downloaded, {len(r.get('unchanged', []))} unchanged"
                    )
                    if r.get("missing"):
                        line += f", not in Drive: {', '.join(r['missing'])}"
                    if r.get("failed"):
                        line += f", failed: {', '.join(r['failed'])}"
                    fetched.append(line)

        if AUTHORMARK_KEY in tgt.meta or AUTHORMARK_KEY in self.cfg:
            slug, _ = authormark.load_payload(
                tgt.meta,
                self.cfg,
                self.get_cache_root(),
                force_refresh=force_refresh,
                url_guard=self.url_guard,
            )
            fetched.append(f"authormark {slug}")

        urls = [v for v in (data.get(MD_FILES_KEY) or {}).values() if v and is_url(str(v))]
        try:
            template = resolve_jinja_template_path(tgt.meta)
        except Exception:
            template = None
        if template and is_url(template):
            urls.append(template)
        for url in urls:
            self._fetch_url(url)
            fetched.append(f"URL {url}")

    def _fetch_url(self, url: str) -> None:
        text = read_url(url, self.url_guard)
        dest = remote_cache_path(os.path.join(self.get_cache_root(), REMOTE_CACHE_SUBDIR), url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = atomic_replace_target(dest)
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)

    def build_target(
        self,
        target_name: str,
        print_only: bool = False,
        vardump: bool = False,
        report: bool = True,
        input_file: str | None = None,
        output_file: str | None = None,
        vardata: list[str] | None = None,
        force_refresh: bool = False,
    ) -> Target | dict[int, Target] | None:
        """Build a target by processing inputs and running the command.

        Main entry point for building targets. Handles preprocessing for
        special target types (e.g., Google Doc), runs prebuilds, melds inputs,
        renders templates, executes commands, and runs postbuilds.

        An offline melder reads everything outside from the cache that
        :meth:`fetch_target` filled; when something is missing the target
        fails (returns None) and the log names what was never fetched.

        Args:
            target_name: Name of the target to build.
            print_only: If True, render template but don't run command.
            vardump: If True, dump variables instead of rendering.
            report: If True, log build results.
            input_file: Override content source with an external file path.
            output_file: Override output file path.
            vardata: Optional list of "key=value" strings for CLI variable overrides.
            force_refresh: If True, bypass remote caches (Google Doc and
                authormark) and refetch from source.

        Returns:
            Target object with build results, dict of Target objects for loop
            targets (keyed by iteration index), or None if preprocessing fails.
        """
        try:
            return self._build_target(
                target_name,
                print_only=print_only,
                vardump=vardump,
                report=report,
                input_file=input_file,
                output_file=output_file,
                vardata=vardata,
                force_refresh=force_refresh,
            )
        except OfflineError as e:
            _LOGGER.error(f"MM | Offline build of '{target_name}' failed: {e}")
            return None

    def _build_target(
        self,
        target_name: str,
        print_only: bool,
        vardump: bool,
        report: bool,
        input_file: str | None,
        output_file: str | None,
        vardata: list[str] | None,
        force_refresh: bool,
    ) -> Target | dict[int, Target] | None:
        tgt = Target(self.cfg, target_name, vardata=vardata)
        _LOGGER.info(
            f"MM | Building target: {tgt.target_name} from file {tgt.meta['_cfg_file_path']}"
        )

        # Propagate the CLI/caller force-refresh flag onto the target meta so the
        # preprocessing hooks (Google Doc, authormark) can bypass their caches.
        if force_refresh:
            tgt.meta["force_refresh"] = True

        # Inject ad-hoc input file into target data
        if input_file:
            input_path = str(Path(input_file).resolve())
            tgt.meta.setdefault("data", {})
            tgt.meta["data"].setdefault("md_files", {})
            tgt.meta["data"]["md_files"]["content"] = input_path

        # Override output file
        if output_file:
            tgt.meta["output_file"] = str(Path(output_file).resolve())
        elif input_file and not tgt.meta.get("output_file"):
            input_path = Path(input_file).resolve()
            tgt.meta["output_file"] = str(input_path.with_suffix(".pdf"))

        # Check for Google Doc type and preprocess if needed
        if TARGET_TYPE_KEY in tgt.meta and tgt.meta[TARGET_TYPE_KEY] == GOOGLE_DOC_TARGET_TYPE:
            _LOGGER.info("MM | Processing Google Doc target...")
            tgt = self.preprocess_google_doc(tgt)
            if not tgt:
                _LOGGER.error("Failed to preprocess Google Doc target")
                return tgt

        # Check for an authormark author-block source (target or root config)
        # and inject the fetched author variables before melding.
        if AUTHORMARK_KEY in tgt.meta or AUTHORMARK_KEY in self.cfg:
            _LOGGER.info("MM | Processing authormark author block...")
            tgt = self.preprocess_authormark(tgt)
            if not tgt:
                _LOGGER.error("Failed to preprocess authormark author block")
                return tgt

        # After preprocessing: a `bib_source: gdrive` fetch has just replaced
        # the target's Drive bibliography with its local copy.
        self._apply_target_bibliography(tgt)

        # Inject citation group sources if this target is in a citation group.
        # Runs after preprocessing so this target's own Google Doc was just
        # fetched and its fetch_doc_text call hits the fresh cache.
        try:
            citation_group_sources = self._resolve_citation_group_sources(
                target_name, force_refresh=force_refresh
            )
        except TargetError as e:
            _LOGGER.error(f"Citation group resolution failed: {e}")
            return None
        if citation_group_sources:
            tgt.meta["_citation_group_sources"] = citation_group_sources
            # Rebuild the command now that we have citation group info
            # (the original command was built in Target.__init__ before injection)
            tgt.meta["command"] = Target._build_default_command(tgt.meta)
            _LOGGER.info(
                f"MM | Citation group sources for '{target_name}': {citation_group_sources}"
            )

        # First, run any pre-builds
        prebuild_results = self.build_side_targets(tgt, "prebuild")
        if not prebuild_results:
            _LOGGER.debug("Failed building prebuild side targets")
            return tgt

        # Next, meld the inputs. This can be time-consuming, it reads data to populate variables
        tgt.melded_input = self.meld_inputs(tgt)
        _LOGGER.debug(f"Melded input: {tgt.melded_input}")
        if "loop" in tgt.meta:
            result = self.build_target_in_loop(tgt, print_only, vardump, report)
            return result

        # Run command...
        result = self.run_command_for_target(tgt, print_only, vardump)

        # Run postprocess commands (shell commands in _workpath)
        if "postprocess" in tgt.meta and tgt.meta["postprocess"] and result.returncode == 0:
            postprocess_result = self.run_postprocess(result)
            if not postprocess_result:
                return result

        # Finally, run any postbuilds
        postbuild_results = self.build_side_targets(tgt, "postbuild")
        if not postbuild_results:
            _LOGGER.debug("Failed building postbuild side targets")
            return tgt

        # Report the result if requested
        if report:
            result.report(print_output=print_only, dump_output=vardump)

        return result

    def run_postprocess(self, tgt: Target) -> bool:
        """Run postprocess shell commands for a target.

        Postprocess commands run in _workpath (the output directory) after
        the main build completes. This allows post-processing of build outputs
        (e.g., splitting PDFs) without needing separate targets.

        Args:
            tgt: Target object with postprocess commands in meta.

        Returns:
            True if postprocess succeeded, False otherwise.
        """
        postprocess_cmd = tgt.meta["postprocess"]
        workpath = tgt.meta.get("_workpath", ".")

        _LOGGER.info(f"MM | Running postprocess for target: {tgt.target_name}")
        _LOGGER.info(f"MM | Postprocess command: {postprocess_cmd}")
        _LOGGER.info(f"MM | Postprocess working directory: {workpath}")

        # Format command with target variables (like {today}, etc.)
        cmd_formatted = MyTemplate(postprocess_cmd).safe_substitute(**tgt.meta)

        returncode, stdout, stderr = run_cmd(cmd_formatted, None, workpath)

        if stdout:
            tgt.stdout += f"\n[postprocess stdout]\n{stdout}"
        if stderr:
            tgt.stderr += f"\n[postprocess stderr]\n{stderr}"

        if returncode != 0:
            tgt.add_message(f"Postprocess failed with return code {returncode}", "fail")
            tgt.returncode = returncode
            return False

        tgt.add_message("Postprocess completed successfully", "success")
        return True

    def build_side_targets(self, tgt: Target, side_list_key: str = "prebuild") -> bool:
        """Build side targets (prebuilds or postbuilds) for a target.

        Side targets accompany a main target and are built either before
        (prebuild) or after (postbuild) the main target.

        Args:
            tgt: The main target whose side targets should be built.
            side_list_key: Key in target metadata containing list of side target
                names ('prebuild' or 'postbuild').

        Returns:
            True if all side targets built successfully, False otherwise.
        """
        if side_list_key in tgt.meta:
            _LOGGER.info(f"MM | Run {side_list_key} for target: {tgt.target_name}")
            for side_tgt in tgt.meta[side_list_key]:
                _LOGGER.info(f"MM | {side_list_key} target: {side_tgt}")
                if side_tgt in self.cfg["targets"]:
                    self.build_target(side_tgt, report=False)
                    tgt.add_message(
                        f"MM | Built {side_list_key} target '{side_tgt}' requested by target '{tgt.target_name}' from file '{tgt.meta['_cfg_file_path']}'",
                        "success",
                    )
                else:
                    tgt.add_message(
                        f"MM | No target called '{side_tgt}', requested prebuild by target '{tgt.target_name}' from file '{tgt.meta['_cfg_file_path']}'",
                        "fail",
                    )
                    return False
        return True

    def run_command_for_target(
        self, tgt: Target, print_only: bool, vardump: bool = False
    ) -> Target:
        """Execute the command for a target.

        Handles different target types (raw, meta, normal) and either renders
        the template, dumps variables, or runs the configured command.

        Args:
            tgt: Target object with melded_input already populated.
            print_only: If True, render template but don't run command.
            vardump: If True, return variables instead of rendering.

        Returns:
            Target object with melded_output and returncode set.
        """
        _LOGGER.info(f"Defined path for this target: {tgt.meta['_defpath']}")
        _LOGGER.info(f"Working path for this target: {tgt.meta['_workpath']}")

        # Create output folder if it doesn't exist (before any processing)
        if "output_file" in tgt.meta and tgt.meta["output_file"]:
            output_dir = os.path.dirname(tgt.meta["output_file"])
            if output_dir:
                # Build absolute path relative to working directory
                workpath = tgt.meta.get("_workpath", ".")
                abs_output_dir = (
                    os.path.join(workpath, output_dir)
                    if not os.path.isabs(output_dir)
                    else output_dir
                )

                if not os.path.exists(abs_output_dir):
                    _LOGGER.warning(
                        f"Missing output folder. Creating output folder: '{abs_output_dir}' for file '{tgt.meta['output_file']}'"
                    )
                    os.makedirs(abs_output_dir, exist_ok=True)

        if "type" in tgt.meta and tgt.meta["type"] == "raw":
            # Raw = No subprocess stdin printing. (so, it doesn't render anything)
            cmd_fmt = format_command(tgt)
            tgt.melded_output = None
            raw_cwd = tgt.meta.get("_defpath", tgt.meta["_workpath"])
            tgt.returncode, tgt.stdout, tgt.stderr = run_cmd(cmd_fmt, None, raw_cwd)
        elif "type" in tgt.meta and tgt.meta["type"] == "meta":
            # Meta = No command, it's a meta-target used for prebuilds or something else
            tgt.melded_output = None
            tgt.returncode = 0
        elif print_only:
            # Case 2: print_only means just render but run no command.
            tgt.melded_output = self.render_template(tgt.melded_input, tgt)
            # If this target is in a citation group, run pandoc with the
            # consistent-citations filter to produce processed output
            if tgt.meta.get("_citation_group_sources"):
                tgt.melded_output = self._run_pandoc_citation_group(tgt.melded_output, tgt)
            elif tgt.meta.get("bibliography"):
                # For targets with bibliography, run pandoc with citeproc
                # to resolve citations even in print_only mode
                tgt.melded_output = self._run_pandoc_citeproc(tgt.melded_output, tgt)
            tgt.returncode = 0
        elif vardump:
            tgt.melded_output = tgt.melded_input
            tgt.returncode = 0
        elif tgt.meta["command"]:
            cmd_fmt = format_command(tgt)
            _LOGGER.debug(f"Running regular command: '{cmd_fmt}'")
            tgt.melded_output = self.render_template(tgt.melded_input, tgt)
            _LOGGER.debug(
                f"melded_output length: {len(tgt.melded_output) if tgt.melded_output else 0} characters"
            )
            if tgt.melded_output == "" or tgt.melded_output is None:
                _LOGGER.error("No input detected. Check variable names")
                tgt.returncode = 2
            else:
                # Run figure reference analysis if we have markdown content
                if tgt.melded_output and isinstance(tgt.melded_output, str):
                    try:
                        from .document_checker import DocumentChecker

                        dc = DocumentChecker()
                        analysis_report = dc.generate_figure_analysis_report(tgt.melded_output)
                        if analysis_report:
                            # Log the analysis report as warnings
                            for line in analysis_report.split("\n"):
                                if line.strip():
                                    _LOGGER.warning(line)
                    except Exception as e:
                        _LOGGER.debug(f"Could not analyze figure references: {e}")

                # Convert local SVG figures to PDF before passing to pandoc
                if tgt.melded_output and isinstance(tgt.melded_output, str):
                    try:
                        from .figure_conversion import process_local_figures

                        tgt.melded_output = process_local_figures(
                            tgt.melded_output,
                            defpath=defining_dir(tgt.meta),
                            cache_dir=(
                                Path(tgt.meta["_cache_root"]).parent
                                if "_cache_root" in tgt.meta
                                else Path(tgt.meta.get("_workpath", "."))
                            ),
                        )
                    except Exception as e:
                        _LOGGER.warning(f"Could not process local figures: {e}")
                        import traceback

                        _LOGGER.warning(traceback.format_exc())

                # The target's bibliography goes last, so it beats whatever
                # the document or template set, and it reaches pandoc even
                # when the template emits no frontmatter. Only for markmeld's
                # own pandoc command: a custom command may not read markdown
                # (it can pass `{bibliography}` itself).
                if tgt.meta.get("_default_command"):
                    tgt.melded_output = append_bibliography_block(
                        tgt.melded_output, tgt.meta.get("bibliography")
                    )
                numbers_out = tgt.meta.get("_cite_numbers_out")
                if numbers_out:
                    Path(numbers_out).parent.mkdir(parents=True, exist_ok=True)
                    Path(numbers_out).unlink(missing_ok=True)
                tgt.returncode, tgt.stdout, tgt.stderr = run_cmd(
                    cmd_fmt, tgt.melded_output.encode(), tgt.meta["_workpath"]
                )
                if tgt.returncode == 0 and tgt.meta.get("_table_cite_numbers"):
                    self._check_table_cite_numbers(tgt)
        return tgt

    @staticmethod
    def _check_table_cite_numbers(tgt: "Target") -> None:
        """Fail the target if a table printed a citation number pandoc did not use."""
        import json

        from .table_citations import check_cite_numbers

        path = Path(tgt.meta.get("_cite_numbers_out", ""))
        if not tgt.meta.get("_cite_numbers_out") or not path.exists():
            _LOGGER.warning(
                "MM | Table citation numbers not checked: pandoc reported no numbers "
                "(is the target in a citation group, with a numbered citation style?)"
            )
            return
        bad = check_cite_numbers(
            tgt.meta["_table_cite_numbers"], json.loads(path.read_text(encoding="utf-8"))
        )
        if bad:
            detail = "; ".join(f"@{k}: table {t}, text {p}" for k, (t, p) in bad.items())
            msg = f"Table citation numbers differ from pandoc's: {detail}"
            _LOGGER.error(f"MM | {msg}")
            tgt.returncode = 1
            if isinstance(tgt.stderr, bytes):
                tgt.stderr += f"\n{msg}\n".encode()
            else:
                tgt.stderr = f"{tgt.stderr or ''}\n{msg}\n"
        else:
            _LOGGER.info(
                f"MM | Table citation numbers match pandoc's ({len(tgt.meta['_table_cite_numbers'])} keys)"
            )

    def build_target_in_loop(
        self,
        tgt: Target,
        print_only: bool = False,
        vardump: bool = False,
        report: bool = True,
    ) -> dict[int, Target]:
        """Build a target multiple times using loop configuration.

        Implements mail-merge functionality by iterating over a data collection
        and building the target once for each item.

        Args:
            tgt: Target object with loop configuration in meta.
            print_only: If True, render template but don't run command.
            vardump: If True, dump variables instead of rendering.
            report: If True, log build results for each iteration.

        Returns:
            Dictionary mapping iteration index to Target objects.

        Raises:
            Exception: If loop_data variable is not found.
        """
        # Process each iteration of the loop
        melded_input = tgt.melded_input
        loop_data_var = tgt.meta["loop"]["loop_data"].split(".")
        _LOGGER.debug(f"Retrieve loop data variable named {loop_data_var}")
        loop_dat = recursive_get(melded_input, loop_data_var)
        _LOGGER.debug(f"Loop dat: {loop_dat}")
        _LOGGER.debug(f"Target melded_input: {tgt.melded_input}")
        if not loop_dat:
            _LOGGER.error(f"Loop data not found: {loop_data_var}")
            raise Exception(f"Loop data not found: {loop_data_var}")
        n = len(loop_dat)
        _LOGGER.info(f"Loop found: {n} elements.")
        _LOGGER.debug(loop_dat)

        return_target_objects = {}
        for i in range(len(loop_dat)):
            loop_var_value = loop_dat[i]
            tgt_copy = deepcopy(tgt)
            var = tgt_copy.meta["loop"]["assign_to"]
            _LOGGER.info(f"{var}: {loop_var_value}")
            tgt_copy.melded_input.update({var: loop_var_value})
            tgt_copy.meta.update({var: loop_var_value})
            _LOGGER.debug(tgt_copy.meta)
            # _LOGGER.debug(cmd_data)
            self.render_template(tgt_copy.melded_input, tgt_copy, double=False)
            return_target_objects[i] = self.run_command_for_target(tgt_copy, print_only, vardump)

        # Report loop results if requested
        if report:
            successful_builds = sum(1 for t in return_target_objects.values() if t.returncode == 0)
            _LOGGER.info(
                f"Built loop target '{tgt.target_name}': {successful_builds}/{len(return_target_objects)} successful"
            )
            for i, loop_tgt in return_target_objects.items():
                _LOGGER.info(
                    f"  Loop iteration {i}: Return code: {loop_tgt.returncode}. Output: {loop_tgt.meta.get('output_file', 'N/A')}"
                )

        return return_target_objects

    def meld_inputs(self, tgt: Target) -> dict[str, Any]:
        """Process and merge all inputs for a target.

        Reads data sources specified in the target configuration, processes
        frontmatter, and merges everything into a single data dictionary
        for template rendering.

        Args:
            tgt: Target object to process inputs for.

        Returns:
            Merged data dictionary ready for template rendering.
        """
        data_copy = deepcopy(tgt.meta)

        # Extract frontmatter sections from target meta (not from data block)
        frontmatter_base = tgt.meta.get("frontmatter", None)
        frontmatter_overrides = tgt.meta.get("frontmatter_overrides", None)
        extract_sections = resolve_extract_sections(tgt.meta)
        extract_title = tgt.meta.get(EXTRACT_TITLE_KEY, False)

        if "data" in tgt.meta:
            processed_data_block = process_data(
                tgt.meta["data"],
                tgt.meta["_workpath"],
                frontmatter_base=frontmatter_base,
                frontmatter_overrides=frontmatter_overrides,
                extract_sections=extract_sections,
                extract_title=extract_title,
                remote_cache=self._remote_cache(),
                url_guard=self.url_guard,
            )
        else:
            processed_data_block = process_data(
                {},
                tgt.meta["_workpath"],
                frontmatter_base=frontmatter_base,
                frontmatter_overrides=frontmatter_overrides,
                extract_sections=extract_sections,
                extract_title=extract_title,
                remote_cache=self._remote_cache(),
                url_guard=self.url_guard,
            )
        _LOGGER.debug("processed_data_block: %s", processed_data_block)
        data_copy.update(processed_data_block)

        # Expand template variables in data_copy values (e.g., csl: "{mm-csl-nature}")
        expand_dict_templates(data_copy)

        k = list(data_copy.keys())
        _LOGGER.debug(f"MM | Available keys: {k}")
        if MD_FILES_KEY in data_copy:
            _LOGGER.debug(
                f"MM | Available keys [{MD_FILES_KEY}]: {list(data_copy[MD_FILES_KEY].keys())}"
            )
        if YAML_FILES_KEY in data_copy:
            _LOGGER.debug(
                f"MM | Available keys [{YAML_FILES_KEY}]: {list(data_copy[YAML_FILES_KEY].keys())}"
            )
        return data_copy

    def render_template(
        self,
        melded_input: dict[str, Any],
        target: Target,
        double: bool | None = None,
    ) -> str:
        """Render the Jinja2 template with the melded input data.

        Args:
            melded_input: Data dictionary to pass to the template.
            target: Target object containing template configuration.
            double: Whether to render twice (recursive rendering). If None,
                uses target's recursive_render setting (defaults to True).

        Returns:
            Rendered template string.
        """
        if "data" not in melded_input:
            melded_input["data"] = {}

        if "jinja_template" in target.meta and target.meta["jinja_template"]:
            tpl = load_template(
                target.meta, remote_cache=self._remote_cache(), url_guard=self.url_guard
            )
        else:
            # cmd_data["jinja_template"] = None
            tpl = make_template(tpl_generic)
            _LOGGER.error("No jinja_template provided. Using generic markmeld jinja_template.")

        # Check for variable mismatches before rendering
        if hasattr(tpl, "source") and tpl.source:
            mismatch_report = assess_variable_matches(tpl.source, melded_input)
            if mismatch_report["missing"]:
                _LOGGER.warning(
                    f"Template references variables not provided: {mismatch_report['missing']}"
                )
            # Log unused vars at debug level (less critical)
            if mismatch_report["unused"]:
                _LOGGER.debug(
                    f"Provided variables not used in template: {mismatch_report['unused']}"
                )

        if double is None:
            if "recursive_render" in target.meta and not target.meta["recursive_render"]:
                double = False
            else:
                # Recursive rendering allows your template to include variables
                double = True

        if double:
            return make_template(tpl.render(melded_input)).render(melded_input)  # two times
        else:
            return tpl.render(melded_input)
