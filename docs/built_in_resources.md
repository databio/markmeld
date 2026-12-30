# Built-in Resources

Markmeld includes built-in resources (filters, templates, and CSL files) that you can reference in your configuration files using special bracketed variable syntax. These resources are automatically discovered and made available when you use markmeld.

## How to Use Built-in Resources

You can reference built-in resources in your `_markmeld.yaml` file using bracketed variables with the `mm-` prefix. These variables are automatically substituted with the full path to the resource.

### Example Usage

```yaml
targets:
  my_document:
    jinja_template: "{mm-template-manuscript}"
    output_file: output.pdf
    command: |
      pandoc \
        --lua-filter {mm-filter-figczar} \
        --lua-filter {mm-filter-multi-refs} \
        --csl {mm-csl-nature} \
        --output {output_file}
    data:
      md_files:
        content: my_content.md
```

You can also define these as variables in a base target and import them (see [imports](imports.md)):

```yaml
targets:
  base_config:
    abstract: true
    figczar: "{mm-filter-figczar}"
    multirefs: "{mm-filter-multi-refs}"
    csl_nature: "{mm-csl-nature}"

  my_target:
    inherit_from: base_config
    command: |
      pandoc \
        --lua-filter {figczar} \
        --lua-filter {multirefs} \
        --csl {csl_nature} \
        --output output.pdf
```

## Available Built-in Resources

### Jinja Templates

Built-in Jinja templates for common document types:

**General:**

| Variable | Description |
|----------|-------------|
| `{mm-template-generic}` | Basic generic template |
| `{mm-template-letter}` | Letter template |
| `{mm-template-letter-with-signature}` | Letter template with signature block |

**Manuscripts:**

| Variable | Description |
|----------|-------------|
| `{mm-template-manuscript}` | Standard manuscript template |
| `{mm-template-manuscript-supplement}` | Manuscript supplement |
| `{mm-template-simple-supplement}` | Simplified supplement |

**Grants:**

| Variable | Description |
|----------|-------------|
| `{mm-template-research-plan}` | Research plan template |

**Citation Lists:**

| Variable | Description |
|----------|-------------|
| `{mm-template-citation-list-template}` | Citation list template |
| `{mm-template-citation-list-template-simple}` | Simple citation list |
| `{mm-template-citation-list-template-very-simple}` | Minimal citation list |

**Other:**

| Variable | Description |
|----------|-------------|
| `{mm-template-biorxiv-author-tsv}` | BioRxiv author TSV format |

You can use these in your target's `jinja_template` attribute or reference them in commands.

### Pandoc Lua Filters

Built-in pandoc filters that enhance document processing:

| Variable | Description |
|----------|-------------|
| `{mm-filter-change-marker}` | Highlights text marked as changed (see [marking changes](change_marker.md)) |
| `{mm-filter-consistent-citations}` | Gives citations the same numbers across several documents. markmeld adds it to targets in a [citation group](citation_groups.md) |
| `{mm-filter-figczar}` | Figures in LaTeX output: labels, wrapped and full-width figures (see [figures](figczar.md)) |
| `{mm-filter-multi-refs}` | Several reference lists in one document (see [multiple reference lists](multi_refs.md)) |
| `{mm-filter-supplement}` | Starts the supplement in LaTeX output: a new page, one column, and figures and tables numbered S1, S2. Turn it on with a `::: supplement` div, or with `auto_supplement: true` in the metadata (it then starts at the first heading that begins with "Supplement") |
| `{mm-filter-supplemental-labels}` | Unfinished. Meant to hide labeled figures but keep their LaTeX labels |
| `{mm-filter-unicode-symbols}` | Turns pasted math symbols, such as ≤ and ×, into LaTeX math so pdflatex can print them. markmeld adds it to its default pandoc command |

Use these with pandoc's `--lua-filter` option in your `command` attribute, or list them in the target's `lua_filters` key. `mm -f` lists the bundled filters, and `mm -f <name>` prints the path to one.

### CSL Citation Styles

Built-in Citation Style Language (CSL) files for bibliography formatting:

| Variable | Description |
|----------|-------------|
| `{mm-csl-nature}` | Nature journal style |
| `{mm-csl-nature_pmcid}` | Nature style with PMC IDs |
| `{mm-csl-bioinformatics}` | Bioinformatics journal style |
| `{mm-csl-bioinformatics-nobib}` | Bioinformatics style without bibliography |
| `{mm-csl-biomed-central}` | BioMed Central style |
| `{mm-csl-biomed-central-extended-author-list}` | BioMed Central with extended author lists |
| `{mm-csl-biomed-central-nobib}` | BioMed Central without bibliography |
| `{mm-csl-biomed-central_ns}` | BioMed Central namespace variant |
| `{mm-csl-genomebiology}` | Genome Biology journal style |
| `{mm-csl-nucleic-acids-research}` | Nucleic Acids Research style |
| `{mm-csl-nucleic-acids-research-with-links}` | NAR style with hyperlinks |
| `{mm-csl-cell}` | Cell journal style |
| `{mm-csl-science-without-titles}` | Science journal style without titles |
| `{mm-csl-compact}` | Compact citation style |
| `{mm-csl-apa-cv}` | APA style for CVs |
| `{mm-csl-annual-review-of-genomics-and-human-genetics}` | Annual Review of Genomics and Human Genetics style |

Use these with pandoc's `--csl` option in your `command` attribute.

## How Resource Discovery Works

Markmeld automatically discovers resources using the `ResourceManager` class:

- **Filters**: Scans `markmeld/filters/` for subdirectories containing `.lua` files
- **Templates**: Recursively scans `markmeld/templates/` for `.jinja` files
- **CSL files**: Scans `markmeld/csl/` for `.csl` files

The naming convention for variables is:
- Filters: `mm-filter-{name}` (e.g., `mm-filter-figczar`)
- Templates: `mm-template-{name}` (e.g., `mm-template-manuscript`)
- CSL: `mm-csl-{name}` (e.g., `mm-csl-nature`)

## Discovering Available Resources Programmatically

You can list all available resources using Python:

```python
from markmeld.resource_manager import ResourceManager

rm = ResourceManager()

# List all filters
filters = rm.list_resources("filter")
print("Available filters:", filters)

# List all templates
templates = rm.list_resources("template")
print("Available templates:", templates)

# List all CSL files
csl_files = rm.list_resources("csl")
print("Available CSL files:", csl_files)

# Get all variables for substitution
variables = rm.get_all_resource_variables()
for var_name, var_path in variables.items():
    print(f"{var_name}: {var_path}")
```

## Using Custom Resources

If the built-in resources don't meet your needs, you can:

1. **Use remote templates**: See [remote templates](remote_templates.md)
2. **Specify custom paths**: Use regular file paths instead of bracketed variables
3. **Import from other configs**: Use [imports](imports.md) to define your own resource variables

Example with custom resources:

```yaml
targets:
  my_target:
    jinja_template: /path/to/my/custom/template.jinja
    csl_file: /path/to/my/custom/style.csl
    command: |
      pandoc \
        --lua-filter /path/to/custom/filter.lua \
        --csl {csl_file} \
        --output output.pdf
```

## Best Practices

1. **Use built-in resources when possible**: They're tested and maintained as part of markmeld
2. **Create reusable base configs**: Define commonly-used resource variables in an abstract base target
3. **Import shared configs**: Use [imports](imports.md) to share resource configurations across projects
4. **Combine built-in and custom**: Mix built-in resources with your own custom paths as needed

## See Also

- [Imports](imports.md) - How to import and reuse configurations
- [Configuration specification](config_specification.md#target-inheritance) - How to inherit configurations
- [Writing jinja templates](jinja_template.md) - How to create custom Jinja templates
- [Figures](figczar.md), [marking changes](change_marker.md), [multiple reference lists](multi_refs.md) - How to use the filters
