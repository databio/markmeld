# Citation Groups

Citation groups let multiple build targets share a citation namespace so that reference numbers are consistent across documents. This is essential for grant applications where separate PDFs (e.g., project summary, project description, references cited) must use the same citation numbering.

## The problem

When you build multiple targets independently, each one numbers its citations starting from 1. If your project summary cites Smith2020 as [1], your project description might call it [5] because it appears later there. The references cited page has no way to collect citations from both.

## How it works

Declare a citation group in your `_markmeld.yaml`:

```yaml
citation_groups:
  grant:
    - project_summary
    - project_description
    - references_cited

targets:
  project_summary:
    suppress-bibliography: true
    data:
      md_files:
        content: src/project_summary.md
    # ... other config

  project_description:
    suppress-bibliography: true
    data:
      md_files:
        content: src/project_description.md

  references_cited:
    bibliography-only: true
    data:
      md_files:
        content: src/references_cited.md
```

When you build any target in a group, markmeld automatically:

1. Collects all markdown source files from every target in the group
2. Resolves citations across all of them to determine a canonical numbering
3. Applies that numbering to the target being built
4. Respects `suppress-bibliography` and `bibliography-only` flags per target

## Target options

| Option | Effect |
|--------|--------|
| `suppress-bibliography: true` | Inline citations are resolved, but no bibliography appears at the end. Use for body sections. |
| `bibliography-only: true` | Only the bibliography is rendered, no body text. Use for the references cited page. |
| *(neither)* | Normal behavior: inline citations and bibliography both appear. |

## In Sciquill

In [Sciquill](https://sciquill.databio.org), the web app built on markmeld, each target has an optional **citation group** field. Targets with the same citation group value share a citation namespace. Set it to any string (e.g., `main`) on the targets you want grouped.

The NSF and NIH grant project templates automatically set `citation_group: "main"` on the relevant targets when you apply them.

## How citation ordering works

Citations are numbered by first appearance across all source files, in the order the targets are listed in the citation group. In the example above:

1. All citations in `project_summary.md` are numbered first (in order of appearance)
2. New citations in `project_description.md` get the next numbers
3. `references_cited.md` contributes no new citations (it's typically empty or just a header)

If project_summary cites `[@Alpha; @Beta]` and project_description cites `[@Beta; @Gamma]`:

- Alpha = [1], Beta = [2] everywhere
- Gamma = [3] in project_description
- References cited lists all three: [1] Alpha, [2] Beta, [3] Gamma

## Requirements

- Pandoc 2.19+ (the feature uses `pandoc.utils.citeproc()` internally; for older pandoc, it falls back to `pandoc.utils.run_json_filter`)
- A bibliography file (`.bib`) specified via `bibliography` in the target config
- A CSL style specified via `csl` in the target config

## Under the hood

Citation groups use the `consistent-citations` Lua filter. When a target belongs to a group, markmeld:

- Injects the filter into the pandoc command (replacing `--citeproc`)
- Passes all sibling source file paths as `citation_group_sources` metadata
- The filter reads all sources, builds a canonical citation ordering, injects phantom citations to force that ordering, then runs citeproc internally
- The phantom citations are stripped from the output before rendering
