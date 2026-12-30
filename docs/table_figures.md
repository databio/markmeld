# Tables from CSV files and Google Sheets

markmeld can draw a CSV file or a Google Sheet as a table and place it in your document like a figure. It draws the table as a small PDF before pandoc runs, and points the image at that PDF.

## What you need

```bash
pip install "markmeld[tables]"
```

This installs pandas and weasyprint, which draw the tables. SVG figures are converted to PDF in the same step, with [Inkscape](https://inkscape.org), which you install yourself.

## A CSV file in a markdown file

Write the CSV file as an image, with table settings in braces after it:

```markdown
![Sample sizes.](tables/samples.csv){font-size=7pt col-widths=40,30,30}
```

The path is looked up from the folder of `_markmeld.yaml` and must stay inside it: markmeld skips, with a warning, an absolute path or one with `..` (this applies to SVG figures too). markmeld draws the table when it runs the target's command (so not with `-p` or `-d`), and keeps the PDF in `.cache/local/converted/` in the target's folder. It draws it again only when the CSV file or the settings change.

## A table in a Google Doc

In a [Google Doc target](google_drive_processor.md), write the same image syntax in the Doc. markmeld looks for the CSV file in the Doc's Drive folder; one level of subfolder works, such as `csv/samples.csv`.

To use a Google Sheet, give its link:

```markdown
![Results.](https://docs.google.com/spreadsheets/d/<sheet id>/edit){font-size=6pt}
```

markmeld exports the first sheet as CSV, leaves out empty rows, and draws it the same way.

## Table settings

| Setting | What it sets | Default |
|---------|--------------|---------|
| `fig_width` | Width of the table's page, in mm (`174mm` or `174`), or `auto` | `174mm` |
| `fig_height` | Height of the table's page, in mm, or `auto` | The smallest height that fits the table on one page |
| `font-size` | Font size, in points (`6pt` or `6`) | `6pt` |
| `col-names` | Column headers, separated by commas, in place of the CSV's header row | The CSV's header row |
| `col-widths` | Column widths, in percent, separated by commas | Equal widths |
| `col-align` | Column alignments, separated by commas: `left`, `center` or `right` | All `left` |
| `padding-v` | Space above and below the text in each cell, in pixels | `1` |
| `padding-h` | Space left and right of the text in each cell, in pixels | `3` |

Put a value in double quotes if it has spaces, for example `col-names="Sample,Read count"`. The number of names, widths and alignments must match the number of columns, or the table is not drawn.

`fig_width` sets the size of the page the table is drawn on. To set the size of the image in your document, use pandoc's own `width` setting.

## Citations in table cells

In a Google Doc target, a cell can cite papers the same way the text does: `@key`, or `@key1; @key2`. When markmeld draws the table, it prints each key as the number the key has in the document, so a numbered citation style (such as `{mm-csl-nature}`) shows the same number in the table and in the text. A cell that holds only citations prints a list of numbers, such as `3, 5–7`. Numbers follow the order in which papers are first cited, across the target's Docs, or across every document of its citation group. So that a paper cited only in a table still gets a number and a place in the bibliography, markmeld adds the table's keys to its caption as a hidden span: `[@key1; @key2]{.hidden-cites}`. A key that still has no number prints as `?`, and the log names it.

Use table citations in a target that belongs to a [citation group](citation_groups.md) (a group may hold a single target). In a group, the `consistent-citations` filter removes the hidden span and reports the numbers pandoc used, and the build fails if a table printed a different number. Outside a group, the numbers are not checked (the log warns), and the hidden span stays in the caption.

In a CSV file from a markdown target, `@key` prints as written.

## Draw one table from the command line

`mm csv2pdf` draws a single CSV file as a PDF table, with the same settings:

```bash
mm csv2pdf samples.csv samples.pdf --font-size 7pt --col-widths 40,30,30
```

| Option | Same as |
|--------|---------|
| `-w`, `--width` | `fig_width` |
| `--height` | `fig_height` |
| `-f`, `--font-size` | `font-size` |
| `--col-names` | `col-names` |
| `--col-widths` | `col-widths` |
| `--col-align` | `col-align` |
| `--padding-v` | `padding-v` |
| `--padding-h` | `padding-h` |
