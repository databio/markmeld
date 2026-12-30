"""Read a target's data sources (markdown, YAML, URLs) into template variables."""

import hashlib
import logging
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import frontmatter
import yaml
from ubiquerg import is_url

from .const import EXTRACT_SECTIONS_KEY
from .exceptions import OfflineError
from .utilities import globs_to_dict, make_abspath, read_url

MD_FILES_KEY = "md_files"
MD_GLOBS_KEY = "md_globs"
YAML_FILES_KEY = "yaml_files"
YAML_GLOBS_KEY = "yaml_globs"
YAML_GLOBS_UNKEYED_KEY = "yaml_globs_unkeyed"
MD_CONTENT_KEY = "md_content"
YAML_CONTENT_KEY = "yaml_content"

_LOGGER = logging.getLogger(__name__)


def remote_cache_path(remote_cache: str | Path, url: str) -> Path:
    """Where ``fetch_target`` keeps a URL source: ``<remote_cache>/<sha256 of url>``."""
    return Path(remote_cache) / hashlib.sha256(url.encode("utf-8")).hexdigest()


def read_cached_url(remote_cache: str | Path, url: str) -> str:
    """Read a URL source from the fetch cache; never touch the network.

    Raises:
        OfflineError: ``fetch_target`` never saved this URL.
    """
    path = remote_cache_path(remote_cache, url)
    if not path.exists():
        raise OfflineError(f"{url} is not in the cache (it was never fetched)")
    return path.read_text(encoding="utf-8")


class MarkdownResult(NamedTuple):
    """Result of parsing a markdown source."""

    key: str
    content: str
    raw: str
    metadata: dict[str, Any]
    md_info: dict[str, Any]


class _FrontmatterDumper(yaml.Dumper):
    """Ends every string that has a paragraph break with a newline, as a ``|`` block.

    Pandoc parses a metadata string as blocks only when it ends in a newline;
    otherwise it reads it as inline text, and the paragraph breaks in a
    multi-paragraph value (such as an abstract lifted by ``extract_sections``) become
    line breaks. The trailing newline is the fix. ``|`` is for readability, and PyYAML
    falls back to a quoted scalar (which still keeps the newline) when a line has
    trailing spaces or tabs. ``allow_unicode`` keeps non-ASCII text out of that
    fallback. Strings without a paragraph break dump as before, so a title wrapped
    over two lines stays inline.
    """


_PARAGRAPH_BREAK = re.compile(r"\n[ \t\r]*\n")


def _represent_str(dumper: yaml.Dumper, value: str) -> yaml.ScalarNode:
    if not _PARAGRAPH_BREAK.search(value.strip("\n")):
        return dumper.represent_scalar("tag:yaml.org,2002:str", value)
    value = value.rstrip("\n") + "\n"
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style="|")


_FrontmatterDumper.add_representer(str, _represent_str)


def get_frontmatter_formats(frontmatter: dict[str, Any]) -> dict[str, Any]:
    """Convert frontmatter dict to multiple format representations.

    Given a dictionary of content, returns three versions:
    the original dict, a YAML-dumped string, and a fenced YAML string.

    Args:
        frontmatter: A dict representing YAML frontmatter for a markdown file.

    Returns:
        Dict with keys:
            - 'raw': YAML-dumped string (empty string if frontmatter is empty)
            - 'fenced': YAML with --- fences (empty string if frontmatter is empty)
            - 'dict': Original frontmatter dictionary
    """
    if len(frontmatter) == 0:
        frontmatter_raw = ""
        frontmatter_fenced = ""
    else:
        frontmatter_raw = yaml.dump(frontmatter, Dumper=_FrontmatterDumper, allow_unicode=True)
        frontmatter_fenced = f"---\n{frontmatter_raw}---\n"

    return {
        "raw": frontmatter_raw,
        "fenced": frontmatter_fenced,
        "dict": frontmatter,
    }


# Section extraction is opt-in: a target lifts a body "# Abstract" heading into
# the `abstract` variable only when its `extract_sections:` key asks for it (see
# resolve_extract_sections). Lifting by default emptied documents whose whole
# body is the abstract when the template never prints `abstract`.
DEFAULT_EXTRACT_SECTIONS: dict[str, list] = {}

_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*$", re.MULTILINE)
_H1_RE = re.compile(r"^#[ \t]+(.*?)[ \t]*$", re.MULTILINE)
_AUTHORMARK_LINE_RE = re.compile(r"^authormark:[ \t]+\S+[ \t]*\n?", re.MULTILINE)

# Markdown emphasis / code markers to ignore when matching heading text, so a
# bold "## **Abstract**" heading still matches the wanted name "Abstract".
_EMPHASIS_RE = re.compile(r"[*_`]")


def extract_body_title(content: str) -> tuple[str | None, str]:
    """Extract the first H1 heading's text as the title.

    Returns (title_text, remaining_content). title_text is None if no H1 is
    found. The H1 line (and any immediately following blank line) is stripped
    from the body.
    """
    m = _H1_RE.search(content)
    if m is None:
        return None, content
    title = _EMPHASIS_RE.sub("", m.group(1)).strip()
    before = content[: m.start()]
    after = content[m.end() :]
    if after.startswith("\n"):
        after = after[1:]
    remaining = (before + after).strip()
    return title, remaining


def _normalize_heading(text: str) -> str:
    """Normalize heading text for matching: drop emphasis markers, lowercase.

    Also strips any trailing ATX closing '#' sequence (e.g. '## Abstract ##').
    """
    text = text.rstrip("#").strip()
    return _EMPHASIS_RE.sub("", text).strip().lower()


def extract_body_section(content: str, heading_names: list) -> tuple[str | None, str]:
    """Find a markdown section by heading text and split it out of the body.

    Returns (section_text, remaining_content). section_text is None if no
    matching heading is found (remaining_content is then the original).
    Matching is case-insensitive on the heading text and ignores markdown
    emphasis markers (so "## **Abstract**" matches "Abstract"); among matches
    the shallowest (lowest '#'-count) heading wins. The section spans from the
    matched heading to the next heading of the same-or-shallower level.
    """
    wanted = {_normalize_heading(h) for h in heading_names}
    headings = [
        (m.start(), m.end(), len(m.group(1)), m.group(2).strip())
        for m in _HEADING_RE.finditer(content)
    ]
    matches = [h for h in headings if _normalize_heading(h[3]) in wanted]
    if not matches:
        return None, content
    start_pos, head_end, level, _text = min(matches, key=lambda h: (h[2], h[0]))
    section_end = len(content)
    for h_start, _h_end, h_level, _h_text in headings:
        if h_start > start_pos and h_level <= level:
            section_end = h_start
            break
    section_text = content[head_end:section_end].strip()
    remaining = (content[:start_pos] + content[section_end:]).strip()
    return section_text, remaining


def resolve_extract_sections(target_meta: dict) -> dict:
    """Merge the built-in defaults with a target's extract_sections key.

    Resolution semantics:
      - key absent            -> DEFAULT_EXTRACT_SECTIONS (no extraction)
      - False / None / {}     -> disable all extraction ({} returned)
      - {var: None}           -> drop that section from the effective map
      - {var: [X, Y]} / "X"   -> override heading list for that section
    """
    if EXTRACT_SECTIONS_KEY not in target_meta:
        return dict(DEFAULT_EXTRACT_SECTIONS)
    user = target_meta[EXTRACT_SECTIONS_KEY]
    if not user:  # False / None / {} -> disable all
        return {}
    effective = dict(DEFAULT_EXTRACT_SECTIONS)
    for var_name, headings in user.items():
        if headings is None:  # opt out of this section
            effective.pop(var_name, None)
        else:
            effective[var_name] = headings if isinstance(headings, list) else [headings]
    return effective


def _parse_markdown_source(
    key: str,
    post: Any,
    path: str | None = None,
    ext: str = "md",
    extract_sections: dict[str, list] | None = None,
    extract_title: bool = False,
) -> MarkdownResult:
    """Parse a markdown source into a structured result.

    Args:
        key: The variable name for this content.
        post: A frontmatter Post object with .content and .metadata.
        path: Optional path/identifier for the source.
        ext: File extension for metadata tracking.
        extract_sections: Optional {var_name: heading_names} map. For each entry
            not already set in the file's frontmatter, the matching body section
            is lifted into post.metadata[var_name] and stripped from the body.
        extract_title: If True, extract the first H1 heading as the ``title``
            variable and strip it from the body. Off by default, because a
            template that never renders ``title`` would silently delete the
            heading. Frontmatter ``title`` takes precedence.

    Returns:
        MarkdownResult with parsed content, raw text, and metadata.
    """
    if extract_title and "title" not in post.metadata:
        title_text, remaining = extract_body_title(post.content)
        if title_text is not None:
            post.metadata["title"] = title_text
            post.content = remaining

    post.content = _AUTHORMARK_LINE_RE.sub("", post.content).strip()

    for var_name, heading_names in (extract_sections or {}).items():
        if var_name in post.metadata:  # frontmatter precedence -- always wins
            continue
        section_text, remaining = extract_body_section(post.content, heading_names)
        if section_text is not None:
            post.metadata[var_name] = section_text
            post.content = remaining

    return MarkdownResult(
        key=key,
        content=post.content,
        raw=frontmatter.dumps(post),
        metadata=post.metadata,
        md_info={
            "content": post.content,
            "frontmatter": post.metadata,
            "path": path,
            "ext": ext,
        },
    )


def process_data(
    data_block: dict[str, Any],
    filepath: str,
    frontmatter_base: dict[str, Any] | None = None,
    frontmatter_overrides: dict[str, Any] | None = None,
    extract_sections: dict[str, list] | None = None,
    extract_title: bool = False,
    remote_cache: str | None = None,
    url_guard: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Process a data block and extract metadata from all sources.

    The data_block is the 'data:' section from a target in _markmeld.yaml.
    This function reads all specified sources and builds a flat namespace
    of variables available to the Jinja2 template.

    PRECEDENCE MODEL (lowest to highest -- later sources override earlier):

        1. frontmatter:            -- base defaults from target config
        2. md frontmatter          -- YAML frontmatter inside .md files
        3. yaml data               -- standalone .yaml files
        4. variables:              -- explicit variables from target config
        5. frontmatter_overrides:  -- overrides that always win

    Sources within the same level (e.g., multiple md_files) are processed
    in iteration order. The last one wins for any overlapping keys.

    Args:
        data_block: The data configuration block from the target.
        filepath: Path to the config file for resolving relative paths.
        frontmatter_base: Base frontmatter values (level 1).
        frontmatter_overrides: Override frontmatter values (level 5).
        extract_sections: {var_name: heading_names} map of body sections to lift
            into variables (see resolve_extract_sections). Applied per markdown
            source; frontmatter values take precedence.
        extract_title: If True, extract the first H1 heading as the ``title``
            variable. Off by default. Frontmatter ``title`` takes precedence.
        remote_cache: Offline builds only. A URL in ``md_files`` is read from
            this folder (filled by ``fetch_target``), never from the network.
        url_guard: Passed to :func:`~markmeld.utilities.read_url`.

    Returns:
        Dictionary containing processed data including:
        - Content keyed by variable names
        - '_raw': Raw content for each source
        - '_md': Metadata about markdown sources
        - '_yaml': Metadata about YAML sources
        - '_global_frontmatter': Merged frontmatter from all sources
        - '_local_frontmatter': Per-file frontmatter
        - '_global_vars': All template variables
    """
    _LOGGER.info("MM | Processing data block...")
    data = {"_raw": {}, "_md": {}, "_yaml": {}}  # Initialize return value
    frontmatter_temp = {}
    local_frontmatter_temp = {}
    vars_temp = {}

    def _apply_markdown_result(result: MarkdownResult):
        """Apply a parsed markdown result to the accumulator dicts."""
        data[result.key] = result.content
        data["_md"][result.key] = result.md_info
        data["_raw"][result.key] = result.raw
        frontmatter_temp.update(result.metadata)
        local_frontmatter_temp[result.key] = result.metadata
        if result.metadata:
            vars_temp.update(result.metadata)

    # Process frontmatter: section first (base defaults - lowest precedence)
    if frontmatter_base:
        for k, v in frontmatter_base.items():
            frontmatter_temp[k] = v
            vars_temp[k] = v
            data[k] = v

    md_files = {}
    yaml_files = {}
    unkeyed_yaml_files = []
    md_content = {}
    yaml_content = {}

    if MD_GLOBS_KEY in data_block and data_block[MD_GLOBS_KEY]:
        _LOGGER.info("MM | Populating md data globs...")
        md_files.update(globs_to_dict(data_block[MD_GLOBS_KEY], filepath))
    if YAML_GLOBS_KEY in data_block and data_block[YAML_GLOBS_KEY]:
        _LOGGER.info("MM | Populating yaml data globs...")
        yaml_files.update(globs_to_dict(data_block[YAML_GLOBS_KEY], filepath))
    if YAML_GLOBS_UNKEYED_KEY in data_block and data_block[YAML_GLOBS_UNKEYED_KEY]:
        _LOGGER.info("MM | Populating unkeyed yaml globs...")
        tmp_files = globs_to_dict(data_block[YAML_GLOBS_UNKEYED_KEY], filepath)
        yaml_files.update(tmp_files)
        unkeyed_yaml_files = tmp_files
    if MD_FILES_KEY in data_block and data_block[MD_FILES_KEY]:
        md_files.update(data_block[MD_FILES_KEY])
    if YAML_FILES_KEY in data_block and data_block[YAML_FILES_KEY]:
        yaml_files.update(data_block[YAML_FILES_KEY])
    if MD_CONTENT_KEY in data_block and data_block[MD_CONTENT_KEY]:
        md_content.update(data_block[MD_CONTENT_KEY])
    if YAML_CONTENT_KEY in data_block and data_block[YAML_CONTENT_KEY]:
        yaml_content.update(data_block[YAML_CONTENT_KEY])

    # Process md_files BEFORE yaml_files (see precedence model in docstring)
    for k, v in md_files.items():
        _LOGGER.info(f"MM | Processing md file {k}:{v}")
        if not v:
            data[k] = v
            continue
        if is_url(v) and remote_cache is not None:
            p = frontmatter.loads(read_cached_url(remote_cache, v))
        elif is_url(v):
            p = frontmatter.loads(read_url(v, url_guard))
        else:
            vabs = make_abspath(v, filepath)
            if os.path.exists(vabs):
                p = frontmatter.load(vabs)
            else:
                _LOGGER.warning(f"Skipping file that does not exist: {vabs}")
                data[k] = ""  # Populate with empty values
                data["_raw"][k] = {}
                continue
        _apply_markdown_result(
            _parse_markdown_source(
                k,
                p,
                path=os.path.relpath(v, os.path.dirname(filepath)),
                ext=get_file_extension(v),
                extract_sections=extract_sections,
                extract_title=extract_title,
            )
        )

    for k, v in md_content.items():
        _LOGGER.info(f"MM | Processing md content {k}")
        if not v:
            data[k] = v
            continue

        if isinstance(v, str):
            p = frontmatter.loads(v)
        elif isinstance(v, dict):
            content_str = v.get("content", "")
            p = frontmatter.loads(content_str)
            if "frontmatter" in v and isinstance(v["frontmatter"], dict):
                p.metadata.update(v["frontmatter"])
        elif hasattr(v, "content") and hasattr(v, "metadata"):
            p = v
        else:
            _LOGGER.warning(f"Unsupported content type for {k}: {type(v)}")
            data[k] = ""
            data["_raw"][k] = {}
            continue

        _apply_markdown_result(
            _parse_markdown_source(
                k, p, extract_sections=extract_sections, extract_title=extract_title
            )
        )

    # Process yaml_files AFTER md so yaml values can override md frontmatter
    for k, v in yaml_files.items():
        _LOGGER.info(f"MM | Processing yaml file {k}: {v}")
        vabs = make_abspath(v, filepath)
        if not os.path.exists(vabs):
            _LOGGER.error(f"File not found: {vabs}")
        else:
            with open(vabs, "r") as f:
                yaml_dict = yaml.load(f, Loader=yaml.SafeLoader)
                _LOGGER.debug(yaml_dict)
                if k in unkeyed_yaml_files:
                    data.update(yaml_dict)
                    data["_yaml"].update(yaml_dict)
                    # For unkeyed yaml files, also update vars_temp and frontmatter_temp
                    vars_temp.update(yaml_dict)
                    frontmatter_temp.update(yaml_dict)
                else:
                    data[k] = yaml_dict
                    data["_yaml"][k] = {
                        "content": yaml_dict,
                        "path": os.path.relpath(v, os.path.dirname(filepath)),
                        "ext": get_file_extension(v),
                    }
                    vars_temp[k] = yaml_dict
                    # Keyed yaml files starting with "frontmatter" merge into global frontmatter
                    if k[:11] == "frontmatter":
                        frontmatter_temp.update(yaml_dict)
                data["_raw"][k] = yaml.dump(yaml_dict)

    for k, v in yaml_content.items():
        _LOGGER.info(f"MM | Processing yaml content {k}")
        if isinstance(v, dict):
            yaml_dict = v
        elif isinstance(v, str):
            yaml_dict = yaml.load(v, Loader=yaml.SafeLoader)
        else:
            _LOGGER.warning(f"Unsupported yaml content type for {k}: {type(v)}")
            continue

        data[k] = yaml_dict
        data["_yaml"][k] = {
            "content": yaml_dict,
            "path": None,
            "ext": "yaml",
        }
        vars_temp[k] = yaml_dict
        data["_raw"][k] = yaml.dump(yaml_dict)

    if "variables" in data_block and data_block["variables"]:
        data.update(data_block["variables"])
        vars_temp.update(data_block["variables"])

    # Process frontmatter_overrides: section last (highest precedence - always wins)
    if frontmatter_overrides:
        frontmatter_temp.update(frontmatter_overrides)
        vars_temp.update(frontmatter_overrides)
        data.update(frontmatter_overrides)

    # Make frontmatter variables available at top level
    # This allows templates to access variables like {{ author }} instead of {{ _global_vars.author }}
    data.update(vars_temp)

    # Every variable (frontmatter and data), without the markdown content.
    data["_global_vars"] = vars_temp

    # Integrated, global frontmatter from all sources in precedence order
    data["_global_frontmatter"] = get_frontmatter_formats(frontmatter_temp)

    # Local frontmatter (per markdown file)
    data["_local_frontmatter"] = {}
    for k, v in local_frontmatter_temp.items():
        data["_local_frontmatter"][k] = get_frontmatter_formats(v)

    return data


def get_file_extension(path: str) -> str:
    """Get the file extension from a file path.

    Args:
        path: The file path to extract extension from.

    Returns:
        The file extension including the dot (e.g., '.md', '.yaml').
    """
    basename = os.path.basename(path)
    splitext = os.path.splitext(basename)
    ext = splitext[1]
    return ext
