# Install

Use some variant of:

```
pip install markmeld
```

These docs describe the version under development, which has features that are not in the release on PyPI yet (0.3.0). To get it, install from GitHub:

```
pip install git+https://github.com/databio/markmeld@cloud
```

## Testing

Markmeld provides the `mm` executable. You can test using the demos in the mm repository if you clone it:

```
cd demo
mm default
```

This will produce the output, automatically piping to pandoc. You can also get the raw output with `-p`, like this:

```
mm default -p > rendered.md
```

Next, move on to basic configuration.
