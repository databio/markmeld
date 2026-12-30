# <img src="https://raw.githubusercontent.com/databio/markmeld/master/docs/img/markmeld_logo_long.svg?sanitize=true" alt="markmeld logo" height="70">

Markmeld is a markdown melder. It merges yaml and markdown content using jinja2 templates. You configure markmeld with your content in computer-readable .md and .yaml files, and markmeld helps produce polished, publication-ready versions of your content, such as a PDF or HTML format. Markmeld is useful for many types of output document, including resumes, biosketches, manuscripts, proposals, books, and more. 

Read the complete documentation at [docs.databio.org/markmeld](https://docs.databio.org/markmeld/).

## Abstract extraction

A target can lift a body `# Abstract` section into the `abstract` variable (and
strip it from the body), so it renders in a template's abstract slot just like a
frontmatter `abstract:` would. It is off unless the target asks for it:

```yaml
targets:
  manuscript:
    extract_sections: {abstract: [Abstract]}   # or [Abstract, Summary]
```

A frontmatter `abstract:` still takes precedence.

## Testing

Test with

```
pytest
```

You can also just build the demos.

```
cd demo
mm default
```
