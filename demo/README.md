# Markmeld demo

This folder contains a basic "hello world" demo. From a clone of the repository, run:

```
cd markmeld/demo
mm default
```

This uses [_markmeld.yaml](_markmeld.yaml):

```yaml
targets:
  default:
    jinja_template: md_template.jinja
    output_file: "{today}_demo_output.pdf"
    data:
      yaml_globs_unkeyed:
        - some_data.yaml
      md_files:
        some_text_data: some_text.md
```

It combines the structured data in [some_data.yaml](some_data.yaml) with the markdown in [some_text.md](some_text.md) through the [md_template.jinja](md_template.jinja) template, and pipes the result to pandoc to make a PDF (this needs a LaTeX engine such as pdflatex). To see the rendered markdown instead, run `mm default -p`.
