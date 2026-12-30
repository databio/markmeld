# Multi-refs Filter Test Data

This directory contains test files for the multi-refs pandoc filter, which enables multiple reference sections in a single document.

## Test Files

- `sample.md` - Sample markdown with multiple sections and citations, each with a `<div class="multi-refs"></div>` marker
- `bibliography.bib` - BibTeX bibliography with 7 test references
- `sample.pdf` - The sample rendered with the filter

The tests run the filter that ships with markmeld (`markmeld/filters/multi-refs/multi-refs.lua`).

## What These Tests Verify

The tests ensure that the multi-refs filter works correctly **regardless of --citeproc flag placement**:

1. **--citeproc BEFORE --lua-filter** (traditional order)
2. **--citeproc AFTER --lua-filter**
3. **NO --citeproc** (filter handles it internally)

All three scenarios should produce **identical output** with section-specific references.

## Configuration Options

The sample.md includes:
- `multiref_no_duplicates: true` - Repeated citations only appear in the first section where they occur
- (Optional) `multiref_keep_bibliography: true` - Preserves bibliography metadata (not set in sample, would disable the fix)
