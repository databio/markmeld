# Multiple reference lists

The `multi-refs` pandoc filter comes with markmeld (`{mm-filter-multi-refs}`, see [built-in resources](built_in_resources.md)). It lets you have multiple references sections. It's similar to the earlier `section-refs.lua` filter, but provides a bit more control: instead of automatically generating a bibliography for every section, it lets the user select where the bibliographies will go by including `multi-refs` divs. Each div will display the references that have accumulated to that point in the document.

I use this to divide my references section into one for the primary manuscript, and a separate references section for supplemental text.

## Configuration

### Specifying bibliographies

Place this in your markdown file to specify where you want your bibliography placed:

```
<div class="multi-refs"></div>
```

You can put that in multiple places and it will just show the citations that have accumulated to that point in the document.

### Duplicate references

What do you want to do if you have a reference that repeats across sections? Do you want it to be listed in both bibliographies, or only the first one?

I think it looks nicest if you include it in both for alphabetical citation styles, but only include it in the first one for numerically ordered citation styles. By default it will list the entity in both bibliographies, but you can turn it off by adding this to the metadata:

```
---
multiref_no_duplicates: true
---
```

### Citeproc order handling

The filter automatically handles citation processing internally and works correctly regardless of whether `--citeproc` is specified before the filter, after the filter, or not at all. By default, after processing citations, the filter clears the bibliography metadata to prevent external `--citeproc` from re-processing citations.

If for some reason you need to preserve the bibliography metadata for further processing, you can disable this behavior:

```
---
multiref_keep_bibliography: true
---
```

Note: Setting this to `true` may cause issues if `--citeproc` is specified after `--lua-filter multi-refs.lua` in the command line.

## Try it

The filter's [test folder on GitHub](https://github.com/databio/markmeld/tree/master/tests/test_data/multi_refs_filter) has a sample document and its PDF output. See also this blog post: [Handling supplemental citations with pandoc](https://databio.org/posts/2021-09-22-pandoc_supplementary_citations/).
