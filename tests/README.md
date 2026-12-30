# Tests

Run the tests from the repository root:

```bash
pip install -e ".[test]"   # pytest plus the google and tables extras
pytest                     # pandoc must be on PATH
```

- Inkscape is not needed: the SVG tests fake it.
- The authormark tests that talk to a fake server are skipped unless `authormark-client`, `httpx` and `respx` are installed.
- CI runs `.github/workflows/test.yml`: the shared ruff lint job, then `pip install ".[test]"` and `pytest -q` on Python 3.11 and 3.14.

Some interactive tests:

```
cd test_data
mm -c _markmeld_inherit.yaml test_merged_frontmatter -p
mm -c _markmeld_inherit.yaml test_merged_frontmatter -d
```
