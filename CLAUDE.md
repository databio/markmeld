# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

Markmeld is a markdown melder that merges YAML and markdown content using Jinja2 templates to produce polished documents like resumes, proposals, manuscripts, and more. It's particularly powerful when combined with pandoc for various output formats (HTML, PDF via LaTeX).

Markmeld provides the core functionality around building PDF and other outputs from input markdown files.

## Key Commands

### Development
```bash
# Run tests (see Testing below for setup)
pytest

# Run specific test
pytest tests/test_markmeld.py::test_name

# Lint and format with the ruff version pinned in pyproject.toml (used in CI)
uvx ruff@0.17.8 check .
uvx ruff@0.17.8 format .

# Build demo documents
cd demo
mm default
```

## Architecture

### Modules

`markmeld/`:
- `__init__.py`: public API (`MarkdownMelder`, `load_config_file`, `load_config_wrapper`, `DocumentChecker`) and `__version__`.
- `cli.py`: the `mm` command and the `mm csv2pdf` subcommand.
- `melder.py`: `Target` (one target's merged config and its default pandoc command) and `MarkdownMelder` (builds targets: prebuild/postbuild, loops, postprocess, Google Doc and authormark preprocessing, bibliography, citation groups, `fetch_target` and offline builds, template rendering).
- `inputs.py`: reads a target's `data` sources (md/yaml files and globs, URLs, `md_content`, `yaml_content`) into template variables; `extract_title` and `extract_sections`.
- `utilities.py`: config loading (imports, target factories, the glob factory), variable substitution, running commands.
- `const.py`: shared constants, mostly config key names.
- `exceptions.py`: `TargetError`, `ConfigError`, `FetchError`, `OfflineError`, `BibliographyFetchError`.
- `authormark.py`: the `authormark:` key (fetch and apply the author block).
- `figure_conversion.py`: SVG to PDF (inkscape) and CSV to PDF tables (weasyprint), for local figures and `mm csv2pdf`.
- `table_citations.py`: `@key` citations inside CSV and Google Sheet tables.
- `document_checker.py`: `DocumentChecker`, which checks figure references; its report is logged on every build.
- `resource_manager.py`: finds the bundled filters, templates and CSL files (`{mm-filter-*}`, `{mm-template-*}`, `{mm-csl-*}`).
- `metadata_blocks.py`: finds pandoc metadata blocks anywhere in a document (`find_bibliography`). Used by sciquill; markmeld itself does not call it.

`markmeld/google_drive/` (needs the `google` extra):
- `processor.py`: `GoogleDriveProcessor`, every Drive and Docs API call: fetches Docs, their figures and Sheets, and the Drive bibliography.
- `cache_manager.py`: `CloudCacheManager`, the on-disk cache under `.cache/`.
- `doc_to_markdown.py`: turns a Google Doc (Docs API JSON) into markdown, with suggestions marked.
- `markdown_clean.py`: cleans up the markdown from a Google Doc.
- `figures.py`: `FigureConverter`, converts a fetched Doc's figures from the cache, with no Drive calls.

Data folders shipped in the package: `filters/` (Lua filters), `templates/` (Jinja templates), `csl/` (citation styles), `autocomplete/` (bash completion).

**Data Processing Flow**:
1. Load configuration from `_markmeld.yaml` (`utilities.py`)
2. Preprocess Google Doc and authormark targets (`melder.py`)
3. Read data sources and merge frontmatter (`inputs.py`)
4. Apply Jinja2 template with custom filters (`melder.py`)
5. Output to file or pipe to pandoc

### Configuration Structure

Markmeld uses `_markmeld.yaml` files with this structure:
- `imports`: Import other config files
- `targets`: Define output targets with:
  - `jinja_template`: Template file path
  - `output_file`: Output path (supports variables like `{today}`)
  - `data`: Sources specification
    - `md_files`, `md_globs`: Markdown sources
    - `yaml_files`, `yaml_globs`: YAML sources
    - `variables`: Direct variable definitions
  - `loop`: For mail-merge functionality
  - `prebuild`/`postbuild`: Side targets

### Key Features

**Template System**: Uses Jinja2 with custom filters:
- `date`: Format dates between different formats
- `extract_refs`: Extract bibliography references from text

**Data Sources**: Supports multiple input types:
- Markdown files with optional YAML frontmatter
- YAML files (keyed and unkeyed)
- Direct content strings (`md_content`, `yaml_content`)
- Remote templates via URLs
- Glob patterns for batch processing

**Title and section extraction** (`extract_title`, `extract_sections`): see `docs/extract_sections.md`.

**Advanced Features**:
- **Loop targets**: Mail merge functionality for generating multiple documents
- **Target factories**: Auto-generate targets using Python plugins
- **Side targets**: Pre/post-build hooks for tasks like updating bibliographies
- **Inheritance**: Targets can inherit configuration from others
- **Variable variables**: Dynamic variable resolution in templates

### Special Variables

Markmeld provides several special variables that are automatically available in command templates and output file paths:

**Always available**:
- `{today}`: Current date in YYYY-MM-DD format (e.g., "2025-10-31")
- `{now}`: Current timestamp in Unix epoch format
- `{target_name}`: Name of the current target being built

**Usage examples**:
```yaml
targets:
  my-target:
    output_file: "out/{target_name}-{today}.pdf"
    command: |
      pandoc input.md -o out/{target_name}.pdf
      echo "Built {target_name} on {today}"
```

Variables use Python's `string.Template.safe_substitute()`, which means:
- Undefined variables are left as-is (no errors)
- Variables can contain other variables (recursive expansion up to 5 levels)
- Both `{variable}` syntax is supported

## Authormark author source

See `docs/authormark.md`. The `const.AUTHORMARK_ALLOWED_META_KEYS` whitelist is a security boundary: an authormark payload must never set `command`, `prebuild` or `postbuild`.

## Bibliography (`bibliography`, `bib_source: gdrive`)

See `docs/bibliography.md`.

## Testing

```bash
pip install -e ".[test]"   # pytest plus the google and tables extras
pytest                     # pandoc must be on PATH
```

- Tests live in `tests/test_*.py`; test data in `tests/test_data/`. Shared fakes are in `tests/fakes.py` and `tests/conftest.py`.
- Inkscape is not needed: the SVG tests fake it. It is needed only to convert real SVG figures, for example when building demos.
- The authormark tests that talk to a fake server are skipped unless `authormark-client`, `httpx` and `respx` are installed.
- CI runs `.github/workflows/test.yml`: the shared ruff lint job, then `pip install ".[test]"` and `pytest -q` on Python 3.11 and 3.14.

## Using Markmeld 

### CLI Usage
```bash
# Initialize a config file
mm --init

# Build a target
mm <target_name>

# List available targets
mm -l

# Print output instead of running pandoc
mm <target_name> -p

# Dump content object for debugging
mm <target_name> -d
```



### Basic Usage as a Python Library
```python
from markmeld import MarkdownMelder, load_config_file

# Load configuration from file
cfg = load_config_file("_markmeld.yaml")

# Create MarkdownMelder instance
mm = MarkdownMelder(cfg)

# Build target (print_only=True renders without running command)
result = mm.build_target("my_target", print_only=True)

# Access rendered output
print(result.melded_output)
```

### Programmatic Configuration (No Files Needed) as a Python Library
```python
from markmeld import MarkdownMelder

config = {
    "_cfg_file_path": "/tmp/temp.yaml",  # Required for path resolution
    "targets": {
        "document": {
            "_workpath": "/tmp",  # Required working directory
            "_defpath": "/tmp",  # Required definition path
            "data": {
                "md_content": {"body": "# Title\n\nContent here"},
                "yaml_content": {"metadata": {"author": "John Doe", "date": "2024-01-01"}},
            },
            "jinja_template": "template.jinja",
            "command": None,  # Just render, don't execute
        }
    },
}

mm = MarkdownMelder(config)
result = mm.build_target("document", print_only=True)
```

### Working with Build Results
```python
result = mm.build_target("target_name", print_only=True)

# Access rendered output
result.melded_output  # String of rendered content

# Access input data passed to template
result.melded_input  # Dict with all template variables

# Check return code (0 = success)
result.returncode  # Integer return code

# Access target metadata
result.meta  # Dict of target configuration
```

### Building with Subprocess Execution
```python
# To actually run commands (e.g., pandoc), omit print_only
result = mm.build_target("target_name")  # Runs command defined in config

# Or explicitly set print_only=False
result = mm.build_target("target_name", print_only=False)
```

### Loop Targets (Mail Merge)
```python
# When target has loop configuration, returns dict of results
results = mm.build_target("loop_target", print_only=True)

# Iterate through results
for idx, result in results.items():
    print(f"Iteration {idx}: {result.melded_output}")
```

## Common Workflows

### Adding a New Feature
1. Implement it in the module that owns that step (see Modules above): `inputs.py` for reading data sources, `melder.py` for target building, `cli.py` for flags, `google_drive/` for anything that talks to Google
2. Add tests in `tests/`
3. Lint and format with `uvx ruff@0.17.8 check . && uvx ruff@0.17.8 format .`
4. Run full test suite with `pytest`
5. Document user-facing changes in `docs/` (navigation in `docs/docs.yml`)

### Debugging Template Issues
1. Use `mm <target> -d` to dump the content object
2. Use `mm <target> -p` to print output without running pandoc
3. Check template syntax and variable names in Jinja2 template

### Working with Complex Documents
1. Structure content in YAML for lists/structured data
2. Use markdown for prose sections
3. Design Jinja2 template to combine and arrange content
4. Configure output pipeline (usually to pandoc)