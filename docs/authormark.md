# Authors from Authormark

[Authormark](https://authormark.databio.org) is a service that keeps a paper's authors, affiliations and author contributions. Instead of writing an author block in YAML, a target can name an Authormark record, and markmeld downloads the author block when it builds.

## What you need

This feature needs the `authormark-client` Python package. That package is not on PyPI yet, so `pip` cannot install it. Without it, a target that uses the `authormark` key fails with a message that names the missing package. The rest of markmeld works without it.

## Set it up

```yaml
targets:
  manuscript:
    authormark: bkb52l34jb523jk5bkdbj3
    data:
      md_files:
        content: paper.md
```

The value is the record's slug, or its full link, such as `https://authormark.databio.org/p/bkb52l34jb523jk5bkdbj3`. To use one record for every target, put the `authormark` key at the top level of `_markmeld.yaml`. A target's own key wins over the top-level key.

Other settings:

- `authormark_base_url` (top level of `_markmeld.yaml`): the server a bare slug is looked up on. Without it, markmeld uses the `MM_AUTHORMARK_BASE_URL` environment variable, and then `https://authormark.databio.org`.

## What you get

The fields of the author block, for example `authors`, `affiliations` and `title`, become template variables and pandoc metadata. markmeld also builds two lists in the form pandoc templates expect, unless the block already has them:

- `author`, from `authors`: each with `name` and `affiliation`, plus `correspondence` and `orcid` when they are known.
- `institutions`, from `affiliations`: each with `key` and `name`.

So a LaTeX template that loops over `$for(author)$` works unchanged.

These values win over everything else, including an author block or a `title:` in your markdown frontmatter. To use your own title again, remove the `authormark` key.

A record can also carry two build settings: `extract_title` and `extract_sections` (see [title and sections](extract_sections.md)). markmeld applies them only when the target does not set them itself. It ignores any other setting in the record, with a warning, so a record can never change a target's `command` or anything else that runs a program.

A line of the form `authormark: <slug>` in the body of a markdown file is removed, so it does not print. Such a line does not turn this feature on; only the config key does.

## Caching and failures

markmeld keeps a copy of each record in `.cache/authormark/` and asks the service whether the record changed before it downloads it again. Use `mm <target> --force-refresh` to download it anyway.

- The download fails (for example, the service is down or the record is not found): markmeld uses its copy and warns you. With no copy, the build fails.
- The key is empty, or is a link without `/p/<slug>`: the build fails.
