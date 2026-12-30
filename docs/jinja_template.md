# Writing Jinja templates for markmeld

The data content for a target is specified in the markmeld config through a variety of options under a target's `data` attribute, such as `md_files`, `yaml_globs`, and more. Markmeld loads this data and then runs it through a jinja template. To write a template, you'll need to be able to reference specific data elements. This document explains how to do that for each of the various ways of specifying data for a target.

## Standard variable naming

While markmeld allows any variable names, we recommend using **`content`** as the standard name for your main document:

```yaml
# For Google Docs
data:
  google_docs:
    content: "1abc123xyz..."

# For markdown files
data:
  md_files:
    content: manuscript.md
```

In your template:

```jinja
{{ content }}
```

**Why `content`?**

- Generic enough for any document type (manuscripts, letters, proposals)
- Clear and self-documenting
- Doesn't conflict with the `data` config block
- Used by markmeld's built-in generic template

**For multiple documents**, use descriptive secondary names:

```yaml
data:
  google_docs:
    content: "1abc123..."      # Main document
    supplement: "1def456..."   # Secondary document
  md_files:
    appendix: appendix.md
```

Using consistent naming makes templates more reusable and debugging easier. Markmeld will warn you if your template references variables that aren't provided.

## `*_files` directives

For `md_files`, `yaml_files` you specify a key for each file, and your content will be available under the key you defined. For example, if you have the following `_markmeld.yaml` file:

```yaml
targets:
  my_target:
    data:
      md_files:
        my_md_file: path/to/file1.md
      yaml_files:
        my_yaml_file: path/to/file2.yaml
```

You can then access them in the jinja template as jinja variables, like this. For markdown files, the content is directly accessible using the key:

```jinja
{{ my_md_file }}
```

You can also access the frontmatter for an individual `.md` file with `_local_frontmatter`. This provides three formats:

```jinja
{{ _local_frontmatter.my_md_file.dict.some_var }}  {# access a specific variable #}
{{ _local_frontmatter.my_md_file.fenced }}         {# frontmatter as fenced yaml #}
{{ _local_frontmatter.my_md_file.raw }}            {# frontmatter as raw yaml #}
```

For yaml files, using the key directly will get you a dictionary of the yaml content, which you can then access using sub-attributes, like this:

```jinja
{{ my_yaml_file.variable_defined_in_file2 }}
```


## `*_globs` directives

If you are using the `md_globs`, or `yaml_globs` directives, the content of the files will be available under corresponding filename (without extension). For example, for this config file:

```yaml
targets:
  my_target:
    data:
      md_globs:
        - path/to/file1.md
      yaml_globs:
        - path/to/file2.yaml
```

You'd reference content in your jinja template with:

```jinja
{{ file1 }}

{{ file2.variable_defined_in_file2 }}
```

### `yaml_globs_unkeyed` directive

The `yaml_globs_unkeyed` directive behaves a bit differently. Unlike markdown content, yaml content can be keyed natively (within the file), and sometimes you may need to rely on these keys directly, instead of using a filename, the yaml content is available directly as specified in the file.

## `variables` directive

You can define variables directly in your config without external files:

```yaml
targets:
  my_target:
    data:
      variables:
        author: "Jane Doe"
        year: 2025
```

Access them directly in your template: `{{ author }}`, `{{ year }}`.

## Special variables

In addition to the variables you define in your `data` section, you'll automatically have access to some markmeld-produced variables:

- `{{ today }}`: Today's date in standard form (YYYY-MM-DD).
- `{{ now }}`: The start of today in seconds since the UNIX epoch.
- `{{ target_name }}`: The name of the current target being built.
- `{{ _global_frontmatter }}`: Integrated frontmatter across all provided `.md` files. (Details below)
- `{{ _local_frontmatter }}`: Frontmatter from individual markdown files, keyed by file key.
- `{{ _md }}`: Structured access to markdown content, frontmatter, and file metadata.
- `{{ _yaml }}`: Structured access to yaml content and file metadata.
- `{{ _raw }}`: Raw file content (including frontmatter) for each file.

## Frontmatter Configuration

Markmeld provides two dedicated sections for controlling pandoc frontmatter: `frontmatter:` (base defaults) and `frontmatter_overrides:` (always win).

### `frontmatter:` section

Provides base default values for pandoc frontmatter. Document frontmatter can override these values. This section is placed at the **target level** (sibling of `data:`), not inside the `data:` block.

```yaml
targets:
  my_target:
    frontmatter:
      csl: "nature.csl"    # default, document can override
      author: "Anonymous"  # default author
    data:
      md_files:
        content: manuscript.md
```

### `frontmatter_overrides:` section

Values that ALWAYS win over document frontmatter. Use when config must override author-provided values. Like `frontmatter:`, this section is placed at the **target level**.

```yaml
targets:
  my_target:
    frontmatter:
      csl: "nature.csl"
    frontmatter_overrides:
      lab: "Example Lab"  # always wins, even if document sets lab:
    data:
      md_files:
        content: manuscript.md
```

### Precedence order

When the same key appears in multiple places, later sources win:

```
frontmatter: (base)  <  md frontmatter  <  yaml data  <  variables  <  frontmatter_overrides: (wins)
```

Values from both `frontmatter:` and `frontmatter_overrides:` are auto-elevated to top-level template variables, so you can access them directly as `{{ csl }}` or `{{ lab }}`.

## Global frontmatter

The `{{ _global_frontmatter }}` variable integrates frontmatter across all sources. When combining multiple markdown files into one document, you need merged frontmatter. Pandoc chokes on duplicate keys, so markmeld merges them following the precedence order above.

Markmeld formats the final values into 3 different forms:

- `{{ _global_frontmatter.fenced }}` -- in raw, fenced yaml. Useful if you want to produce integrated frontmatter for an output `.md` file. If the frontmatter is empty, fences are automatically omitted.
- `{{ _global_frontmatter.raw }}` -- in raw, unfenced yaml.
- `{{ _global_frontmatter.dict }}` -- A dict version, so you can access individual elements, like `{{ _global_frontmatter.dict.author }}`

Note: Frontmatter variables are also auto-elevated to the top level, so you can access them directly as `{{ author }}` instead of `{{ _global_frontmatter.dict.author }}`.

## Local frontmatter

Sometimes you need to access the frontmatter from a specific md file, rather than the global integrated version. You can do that with `_local_frontmatter.<KEY>`, where `<KEY>` is the key for the markdown file. Like the `_global_frontmatter` variable, local frontmatter is also provided in 3 forms:

```jinja
{{ _local_frontmatter.manuscript.fenced }}
{{ _local_frontmatter.manuscript.raw }}
{{ _local_frontmatter.manuscript.dict }}
{{ _local_frontmatter.manuscript.dict.title }}  {# access specific variable #}
```

## Dynamic key access with `_md` and `_yaml`

For direct access with known keys, use `{{ key }}`. But when you need to access content dynamically (e.g., in a loop), use `_md` or `_yaml`.

### Making templates reusable

Consider a book with chapters. A naive template hardcodes each chapter:

```jinja
{{ intro }}
{{ credit }}
{{ savings }}
```

This breaks if you add chapters. Instead, define a chapter list in config and loop through `_md`:

```yaml
targets:
  book:
    jinja_template: book.jinja
    data:
      md_files:
        intro: md/01-intro.md
        credit: md/02-credit.md
        savings: md/03-savings.md
      variables:
        chapters:
          - intro
          - credit
          - savings
```

```jinja
{% for chapter in chapters %}
{{ _md[chapter].content }}
{% endfor %}
```

Now the chapter order is in config, and the template works for any book.

### `_md` properties

- `{{ _md[key].content }}` -- the markdown content (same as `{{ key }}`)
- `{{ _md[key].frontmatter }}` -- frontmatter as a dict
- `{{ _md[key].path }}` -- relative path to the source file
- `{{ _md[key].ext }}` -- file extension

### `_yaml` properties

- `{{ _yaml[key].content }}` -- the yaml content as a dict
- `{{ _yaml[key].path }}` -- relative path to the source file
- `{{ _yaml[key].ext }}` -- file extension

## Raw content

Sometimes you need the actual file itself, not processed at all (including frontmatter). That's available in `{{ _raw.<KEY> }}`.

## Custom Jinja filters

Markmeld provides custom Jinja filters:

### `date` filter

Format dates between different formats:

```jinja
{{ some_date | date(to_format="%B %d, %Y", from_format="%Y-%m-%d") }}
```

### `extract_refs` filter

Extract BibTeX citation keys from text (matches `@CiteKey` patterns):

```jinja
{% set refs = some_text | extract_refs %}
```

## Recursive rendering

By default, markmeld renders templates twice. This allows variables in your rendered output to be expanded in a second pass. For example, if your markdown content contains `{{ author }}`, it will be replaced with the actual author value.

To disable this behavior, set `recursive_render: false` in your target config:

```yaml
targets:
  my_target:
    recursive_render: false
    ...
```

## Programmatic data (API usage)

When using markmeld programmatically, you can pass content directly without files:

```yaml
data:
  md_content:
    body: "# Title\n\nContent here"
  yaml_content:
    metadata:
      author: "Jane Doe"
```

These work the same as `md_files` and `yaml_files` but accept content strings or dicts directly instead of file paths.
