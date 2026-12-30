# Configuration specification

A markmeld project is configured using a yaml configuration file, by default named `_markmeld.yaml`. This file specifies *targets* to build, each with data/content, templates, and build options.

## Root configuration

- `version`: Should be "1" for the current config specification.
- `targets`: A list of targets that can be built (described below).
- `target_factories`: Auto-generate targets using Python plugins (see [target factories](target_factories.md)).
- `imports`: Import other markmeld config files (see [imports](imports.md)).
- `imports_relative`: Like `imports`, but imported targets build relative to the importing file.
- `citation_groups`: Groups of targets that share citation numbers (see [citation groups](citation_groups.md)).
- `authormark`: Get the author block of every target from Authormark. `authormark_base_url` names another Authormark server (see [Authormark](authormark.md)).

## Target configuration

Each target supports these attributes:

### Core attributes

- `jinja_template`: Path to the jinja template for rendering output (see [writing jinja templates](jinja_template.md)).
- `output_file`: Path for the output file. Supports variables like `{today}`, `{target_name}`.
- `command`: Shell command to execute. Markmeld pipes rendered output to stdin (see [commands](commands.md)).
- `type`: Target type. `raw` runs the command without rendering the template, `meta` runs no command (see [commands](commands.md)), and `google-doc` builds from Google Docs (see [Google Docs](google_drive_processor.md)).
- `data`: Input content specification (see below).

### Data block

The `data` block specifies input content:

- `md_files`: Named list of markdown files.
- `md_globs`: Glob patterns for markdown files, keyed by filename.
- `yaml_files`: Named list of yaml files.
- `yaml_globs`: Glob patterns for yaml files, keyed by filename.
- `yaml_globs_unkeyed`: Glob patterns for yaml files, directly available (not keyed).
- `variables`: Direct yaml data for templates.

### Pandoc options

When a target has no `command`, markmeld runs pandoc with options built from these keys (see [commands](commands.md)):

- `latex_template`: Pandoc template, passed as `--template`.
- `csl`: Citation style, passed as `--csl`. It can name a bundled style, such as `"{mm-csl-nature}"` (see [built-in resources](built_in_resources.md)).
- `citeproc`: Set to `true` to pass `--citeproc`, so pandoc formats the citations.
- `lua_filters`: A pandoc Lua filter, or a list of them, each passed as `--lua-filter`.
- `pandoc_extra_args`: More pandoc options, as one string or a list, added at the end.

### Bibliography

- `bibliography`: The bibliography file, or a list of files. It wins over a `bibliography:` line in a markdown file (see [bibliography](bibliography.md)).
- `bib_source`: Set to `gdrive` on a `google-doc` target to download the bibliography from the project's Drive folder (see [bibliography](bibliography.md)).

### Content from the text and from services

- `extract_title`: Set to `true` to take the first `#` heading out of the text into the `title` variable (see [title and sections](extract_sections.md)).
- `extract_sections`: Take sections, such as `# Abstract`, out of the text into variables (see [title and sections](extract_sections.md)).
- `authormark`: Get the author block from Authormark (see [Authormark](authormark.md)).

### Postprocess

- `postprocess`: A shell command that runs in the target's working folder after the target builds successfully. It can use variables, such as `{output_file}`.

### Frontmatter control

- `frontmatter`: Base defaults for pandoc frontmatter. Document frontmatter overrides these.
- `frontmatter_overrides`: Values that always win over document frontmatter.

### Target inheritance

Use `inherit_from` to share configuration between targets:

```yaml
targets:
  base_target:
    jinja_template: shared.jinja
    data:
      yaml_files:
        common: shared_data.yaml
  target2:
    inherit_from: base_target
    data:
      md_files:
        content: specific.md
```

Targets are loaded in order with the specified target last, so local attributes take priority.

### Side targets (prebuild/postbuild)

Build other targets before or after the main target:

```yaml
targets:
  build_figures:
    type: raw
    command: ./build_figs.sh
  main_target:
    prebuild:
      - build_figures
    postbuild:
      - cleanup_target
```

Side targets must be defined somewhere (same file or imported). Use `type: raw` for targets that don't produce markmeld output directly.

### Recursive rendering

By default, markmeld renders templates twice, allowing variables in your content to contain jinja variables. To disable:

```yaml
targets:
  my_target:
    recursive_render: false
```

### Prevent auto-open

By default, markmeld opens output files after building. To disable for a target:

```yaml
targets:
  my_target:
    stopopen: true
```

### Multi-output targets

- `loop`: Specify a multi-output target for mail-merge functionality (see [Multi-output targets](multi_output_targets.md)).

