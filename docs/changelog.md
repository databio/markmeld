# Changelog

## [0.4.0] -- 2026-12-30

This release collects two years of work. Most of it adds features, but a few changes can break a config or template written for 0.3.0. Read the first section before you upgrade.

### Breaking changes, and how to update

- **Python 3.11 or newer is required.** Python 3.8, 3.9 and 3.10 are no longer supported. Upgrade Python, or stay on markmeld 0.3.0.
- **`bibdb` is now `bibliography`.** A target with a `bibdb:` key, or a `command:` that uses `{bibdb}`, now stops with the error "`bibdb` was renamed to `bibliography`". Rename the key to `bibliography`, and write `{bibliography}` in custom commands. A `bibliography` set on a target (or on a target it inherits from) now also wins over a `bibliography:` line inside a markdown file.
- **Templates render in a Jinja sandbox.** A template that reaches into Python internals (for example `__class__` or other underscore attributes) now fails with a security error. Ordinary templates, including ones that read `_md`, `_yaml` and `_global_frontmatter`, are not affected.
- **`type: raw` targets run in the folder of the config file that defines them,** not in the folder where you run `mm`. This only matters for a raw target defined in an imported config whose command uses relative paths. Make those paths absolute, or define the target in the config you build from.
- **`{_today}` and `{_now}` are now `{today}` and `{now}`.** Rename them in `output_file`, `command` and templates.
- **The bundled citation filters (`multi-refs`, `consistent-citations`) need pandoc 2.19.1 or newer.**
- **`markmeld._version` is gone.** Read the version from `markmeld.__version__` (or `importlib.metadata.version("markmeld")`).
- **Figure paths must stay inside the project folder.** A figure path that is absolute or contains `..` is skipped with a warning. Write figure paths relative to the folder of `_markmeld.yaml`.
- **The docs moved** to https://docs.databio.org/markmeld/.

### Added

- Google Docs and Drive as sources (`type: google-doc`): pulls a Doc as markdown, caches it and re-downloads only when it changed, converts its figures and Sheets, supports change-tracked export (`mark_changes`) and plain markdown files in Drive. Install with `pip install "markmeld[google]"`.
- Bundled resources: Lua filters (`multi-refs`, `figczar`, `supplement`, `supplemental-labels`, `change-marker`, `consistent-citations`, `unicode-symbols`), Jinja templates and CSL styles ship inside the package and can be named from a config. `mm -f` lists the filters.
- `bibliography` target setting; with `bib_source: gdrive`, a Google Doc target fetches its bibliography from the project's Drive folder.
- `citation_groups`: consistent citation numbers across several documents, including Google Doc members. Cells in CSV tables can cite `@key` and print the number.
- Local figure conversion for SVG and CSV figures, and the `mm csv2pdf` subcommand to render a CSV as a PDF table. Install with `pip install "markmeld[tables]"` (pandas and weasyprint); SVG conversion also needs Inkscape.
- `extract_title` and `extract_sections` (both off unless you set them): lift the first `# Title`, or a section such as `# Abstract`, from the markdown body into a template variable.
- `authormark:` key: pull the author, affiliation and contribution block from the Authormark service at build time. Needs the `authormark-client` package, which is not on PyPI yet.
- `postprocess` commands that run after a successful build.
- Offline builds: `MarkdownMelder.fetch_target` saves remote sources to the cache, and `MarkdownMelder(cfg, offline=True)` builds from the cache only.
- `DocumentChecker`, which checks figure and supplementary figure references in a document.
- New CLI flags: `--input`, `-o/--output`, `-f/--filters`, `--clear-cache`, `--force-refresh`, `--cache-status`.
- Library use without files: `md_content` and `yaml_content` data sources. Build results now carry `stdout`, `stderr` and `returncode`.
- `{target_name}` variable in commands and output paths.

### Changed

- When a target has no `command:`, the default pandoc command now also passes `--csl` (if `csl` is set), `--citeproc` (if `citeproc: true`), `lua_filters` and `pandoc_extra_args`, and always adds the `unicode-symbols` filter, which only acts on LaTeX and PDF output.
- Pasted Unicode math symbols (such as ≤ and ×) are converted so pdflatex can typeset them.
- Frontmatter values with paragraph breaks keep them.
- Missing output folders are created automatically.
- Reading a URL (a remote template or markdown file) times out after 60 seconds, follows at most 5 redirects, accepts only http and https, and fails if the server does not answer 200. `MarkdownMelder(cfg, url_guard=...)` lets a server refuse URLs before they are read.
- Templates require jinja2 3.1.6 or newer.
- Packaging moved from `setup.py` to `pyproject.toml`; linting moved from black to ruff. The `docs` extra is gone (the docs are built by docs.databio.org).
- The bundled resources are found once per process instead of once per target.
- Google Docs: a build checks each Doc's last-modified time and downloads it only when it changed. The figure cache uses a new record format, so the first build after upgrading redraws each Doc's figures once.

### Fixed

- `-p` and `-d` crashed on loop targets.
- `mm --init` failed.
- Commands containing braces that are not variables crashed.
- Duplicate entries in the `multi-refs` bibliography; `figczar` with pandoc 3 figures.
- Clearer errors when a remote template or loop data is missing.
- Table PDFs work with weasyprint 70.
- An authormark payload shared by several targets is no longer changed when the first target uses it.
- Local SVG and CSV figures are converted when building from a `_markmeld.yaml`; before, the figure files were not found.
- A Google Doc's figure paths and Doc ids can no longer write files outside the cache folder.

## [0.3.0] -- 2023-11-06

- Revamped the `_md` and `_array` variables to be dicts, with `ext`, `content`, `frontmatter`, and `path` properties.
- Added in ability to specify abstract targets, which don't show up in buildable lists, [issue 19](https://github.com/databio/markmeld/issues/19)
- mm now raises an error if you try to inherit from an non-existing target, [issue 20](https://github.com/databio/markmeld/issues/20)
- Overriding targets is no longer allowed, [issue 22](https://github.com/databio/markmeld/issues/22)
- Major revamps on data structures available to jinja template
- Add `-t` flag to view template for a target
- Allow glob factory to use `inherit_from`.
- Improve user messages to guide when there are problems

## [0.2.0] -- 2023-01-07

- Added `-e` flag to explain a target
- Add `-i` flag to initialize an empty `_markmeld.yaml` file
- Fixed bugs with importing
- Fixed bug with prebuilds
- Allow opening files on MacOS
- Enabled using environment variables in variables
- Sort targets
- Enable multiple inheritance
- Enable recursive imports

## [0.1.0] -- 2022-11-21

### Changed

- Removed support for original beta config version
- Implemented base targets instead of inheriting from root config
- Completed refactoring and various bugfixes and tests

## [0.0.2] -- 2022-11-18

- Transitional release that can handle both original beta and version 1 config formats.


