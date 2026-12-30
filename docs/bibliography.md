# Bibliography

Set a target's bibliography with the `bibliography` key. Give one path or a list of paths:

```yaml
targets:
  manuscript:
    bibliography: references.bib
    csl: "{mm-csl-nature}"
    citeproc: true
    data:
      md_files:
        content: paper.md
```

A relative path is looked up in the target's working folder, which is normally the folder of `_markmeld.yaml`. If no file is there, the path is passed on as written. You can also set `bibliography` on a target that other targets inherit from (`inherit_from`).

## How the bibliography reaches pandoc

The target's `bibliography` wins over every other setting, including a `bibliography:` line in a markdown file. It is also a template variable, `{{ bibliography }}`.

- **No `command:`** (markmeld's own pandoc command): markmeld adds the value as a metadata block at the end of the rendered markdown. Pandoc uses the last value it reads, so this works whatever your Jinja template writes.
- **Your own `command:`**: markmeld adds nothing. Put `{bibliography}` in the command yourself, for example `pandoc --citeproc --bibliography {bibliography} -o {output_file}`.

With `mm <target> -p`, a target that has a bibliography prints pandoc's plain-text output, with the citations filled in.

If the target sets no `bibliography`, or sets it empty, a `bibliography:` line in a markdown file is used as usual.

## `bibdb` was renamed

The `bibdb` key and the `{bibdb}` placeholder no longer exist. A target that uses either stops with the error "`bibdb` was renamed to `bibliography` (target <name>)". Rename the key to `bibliography`, and write `{bibliography}` in commands.

## Keep the bibliography in Google Drive

A [Google Doc target](google_drive_processor.md) can download its bibliography from the project's Drive folder. Add `bib_source: gdrive`:

```yaml
targets:
  research_strategy:
    type: google-doc
    bib_source: gdrive
    bibliography: ref.bib            # a file in the Drive folder
    data:
      google_docs:
        content: <doc id>
        folder_id: <drive folder id>   # optional
```

- Each relative entry of `bibliography` names a file in the Drive folder. Only the file name counts: `bib/ref.bib` also means `ref.bib` in the folder itself.
- The folder is `folder_id` if you set it. If not, it is the folder that holds the first Doc.
- On every build, markmeld compares its copy with the Drive file and downloads the file only when it changed. One copy, in `.cache/_project/bib/`, serves every target of the project.
- An absolute path is a local file. It is not downloaded.
- The build fails if `bibliography` is not set, or if the folder has no file with that name. If Drive cannot be reached, markmeld uses its copy and warns you. With no copy, the build fails.
- Only the target setting turns this on. A `bibliography:` line inside the Doc never does. markmeld ignores any other value of `bib_source`.
