# Title and sections from the text

A markdown file often starts with a `# Title` heading and has an `# Abstract` section. Many templates want these as separate variables, for a title block or an abstract box. Two target settings take them out of the text. Both are off unless you set them.

## `extract_title`

```yaml
targets:
  manuscript:
    extract_title: true
    data:
      md_files:
        content: paper.md
```

markmeld takes the first `#` heading of the text, puts its words in the `title` variable, and removes the heading line from the text. Bold and italic marks are dropped. If the file's frontmatter has a `title:`, it wins, and nothing is taken.

Put the title heading first. Whatever `#` heading comes first becomes the title.

## `extract_sections`

```yaml
targets:
  manuscript:
    extract_sections:
      abstract: [Abstract, Summary]   # heading names to look for
      significance: Significance      # one name can be a plain string
    data:
      md_files:
        content: paper.md
```

Each entry names a variable and the headings to look for. For each one, markmeld:

1. Finds a heading with one of the names, at any level (`#` to `######`). Case and bold, italic or code marks do not matter, so `## **Abstract**` matches `Abstract`. If several headings match, the one with the fewest `#` wins.
2. Takes the text from that heading to the next heading of the same or a higher level (the same number of `#` or fewer). The heading line itself is not included.
3. Puts that text in the variable and removes the whole section from the body.

If the file's frontmatter already has the variable (for example `abstract:`), the frontmatter wins, and the section stays in the text.

The variables also go into `_global_frontmatter`, so pandoc sees them as metadata, as if you had written them in the frontmatter. Paragraph breaks are kept.

Both settings apply to every markdown source of the target.

### Turn it off in a child target

In a target that inherits (`inherit_from`), set one name to `null` to drop it, or set `extract_sections: false` to turn the whole feature off:

```yaml
targets:
  short_version:
    inherit_from: manuscript
    extract_sections:
      significance: null
```
