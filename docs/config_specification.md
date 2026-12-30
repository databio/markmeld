# Configuration specification

A markmeld project is configured using a yaml configuration file, by default named `_markmeld.yaml`. This file specifies *targets* to build, each with data/content, templates, and build options.

## Root configuration

- `version`: Should be "1" for the current config specification.
- `targets`: A list of targets that can be built (described below).
- `target_factories`: Auto-generate targets using Python plugins (see [target factories](target_factories.md)).
- `imports`: Import other markmeld config files (see [imports](imports.md)).
- `imports_relative`: Like `imports`, but imported targets build relative to the importing file.

## Target configuration

Each target supports these attributes:

### Core attributes

- `jinja_template`: Path to the jinja template for rendering output (see [writing jinja templates](jinja_template.md)).
- `output_file`: Path for the output file. Supports variables like `{today}`, `{target_name}`.
- `command`: Shell command to execute. Markmeld pipes rendered output to stdin (see [commands](commands.md)).
- `type`: Target type. Use `raw` for targets that don't render through jinja.
- `data`: Input content specification (see below).

### Data block

The `data` block specifies input content:

- `md_files`: Named list of markdown files.
- `md_globs`: Glob patterns for markdown files, keyed by filename.
- `yaml_files`: Named list of yaml files.
- `yaml_globs`: Glob patterns for yaml files, keyed by filename.
- `yaml_globs_unkeyed`: Glob patterns for yaml files, directly available (not keyed).
- `variables`: Direct yaml data for templates.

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

