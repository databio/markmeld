# Google Drive Processor

Markmeld can use Google Docs as sources: it downloads a Doc as markdown, caches it, and converts the figures it references to PDF.

## Requirements

```bash
pip install "markmeld[google]"

# For SVG figures
sudo apt-get install inkscape  # Ubuntu/Debian
brew install inkscape          # macOS
```

## Setup

1. Create a service account in Google Cloud Console
2. Download the service account credentials JSON file
3. Place credentials in a secure location, and point the `MM_GOOGLE_DRIVE_CREDENTIALS` environment variable at it
4. Share the Google Drive files/folders you want to access with the service account email

## From Python

```python
from markmeld.google_drive import GoogleDriveProcessor

processor = GoogleDriveProcessor(cache_root=".cache")

# Cleaned markdown of a Doc (re-downloaded only when the Doc changed)
markdown = processor.fetch_doc_text("<doc id>")

# Drive metadata of any file: name, modifiedTime, md5Checksum, ...
metadata = processor.get_metadata("<file id>")
```

## Using Google Docs as Markmeld Target Sources

### Overview

Markmeld supports using Google Docs directly as content sources through special target configuration. This allows you to:
- Author content in Google Docs collaboratively
- Build documents without manual exports
- Automatically handle figures from Google Drive folders
- Cache content locally for fast rebuilds

### Configuration in `_markmeld.yaml`

To use a Google Doc as a target source, set the `type` field to `google-doc`:

```yaml
targets:
  my_manuscript:
    type: google-doc  # This tells markmeld to fetch from Google Drive
    jinja_template: template.jinja
    output_file: manuscript.pdf
    data:
      google_docs:
        content: "YOUR_GOOGLE_DOC_ID_HERE"
        folder_id: "YOUR_FOLDER_ID_HERE"  # Optional: defaults to doc's parent folder
```

#### Field Options

The `google_docs` section supports these fields:
- Any other key: a Google Doc ID (from the document URL). The key becomes the template variable that holds the Doc's markdown.
- `folder_id`: Optional folder ID containing figures (SVGs, CSVs, etc.). If omitted, automatically uses the document's parent folder

Example with alternative field name:
```yaml
data:
  google_docs:
    manuscript: "1234567890abcdef"  # the key names the template variable: {{ manuscript }}
    folder_id: "0987654321fedcba"
```

### Environment Setup

Set your Google Drive credentials using the environment variable:

```bash
# Option 1: Path to credentials file
export MM_GOOGLE_DRIVE_CREDENTIALS="/path/to/service-account-key.json"

# Option 2: JSON content directly
export MM_GOOGLE_DRIVE_CREDENTIALS='{"type": "service_account", ...}'
```

### Getting IDs from Google Drive

1. **Document ID**: 
   - Open your Google Doc
   - Find the ID in the URL: `https://docs.google.com/document/d/YOUR_DOC_ID_HERE/edit`

2. **Folder ID** (for figures):
   - Open the Google Drive folder
   - Find the ID in the URL: `https://drive.google.com/drive/folders/YOUR_FOLDER_ID_HERE`

### Building Google Doc Targets

Once configured, build your target normally:

```bash
# Build the target
mm my_manuscript

# Force refresh from Google Drive (bypass cache)
mm my_manuscript --force-refresh

# Clear cache before building
mm my_manuscript --clear-cache

# Check cache status
mm my_manuscript --cache-status
```

### Processing Pipeline

When you build a Google Doc target, markmeld:

1. **Downloads the Google Doc** as markdown (with automatic cleaning)
2. **Processes figures** from the folder (specified or auto-detected):
   - Uses the specified `folder_id` if provided
   - Otherwise, automatically uses the document's parent folder
   - Converts SVG files to PDF
   - Downloads CSV and other data files
   - Updates figure paths in the document
3. **Caches everything** locally for fast rebuilds
4. **Continues normally** as if the content was local

### Cache Management

Cached content is stored in `.cache/<doc id>/` under the folder you run `mm` from.

Cache behavior:
- Every build asks Drive for the Doc's last-modified time and downloads the Doc again only if it changed. `--force-refresh` downloads it regardless.
- Converted figures are redrawn only when their source file or their figure settings change.
- Clear the cache with the `--clear-cache` flag, or delete the `.cache/` folder.

To fill the cache first and build later with no network, see [build without network access](use_as_library.md#build-without-network-access). For tables drawn from CSV files and Google Sheets, see [tables](table_figures.md).

### Complete Example

Here's a full example `_markmeld.yaml` for a manuscript project:

```yaml
targets:
  # Basic manuscript from Google Doc
  manuscript:
    type: google-doc
    jinja_template: manuscript_template.jinja
    output_file: "{today}_manuscript.pdf"
    data:
      google_docs:
        content: "1a2b3c4d5e6f7g8h9i0j"
      variables:
        author: "Your Name"
        title: "My Research Paper"
    pandoc_extra_args:
      - "--pdf-engine=xelatex"
      - "--citeproc"
  
  # Manuscript with auto-detected figures (from doc's parent folder)
  manuscript_auto_figures:
    type: google-doc
    jinja_template: manuscript_template.jinja
    output_file: "manuscript_with_figures.pdf"
    data:
      google_docs:
        content: "1a2b3c4d5e6f7g8h9i0j"
        # No folder_id - uses document's parent folder automatically
  
  # Manuscript with explicit figures folder (different from parent)
  manuscript_custom_figures:
    type: google-doc
    jinja_template: manuscript_template.jinja
    output_file: "manuscript_custom.pdf"
    data:
      google_docs:
        content: "1a2b3c4d5e6f7g8h9i0j"
        folder_id: "9i8h7g6f5e4d3c2b1a0"  # Explicit folder (e.g., shared figures folder)
  
  # A different variable name: the template uses {{ manuscript }}
  research_paper:
    type: google-doc
    jinja_template: paper_template.jinja
    output_file: "research_paper.pdf"
    data:
      google_docs:
        manuscript: "1a2b3c4d5e6f7g8h9i0j"
```

### Jinja Template Considerations

Each key under `google_docs` (except `folder_id`) becomes a template variable holding that Doc's markdown. With `content: <doc id>`, use `{{ content }}`:

```jinja
# {{ title }}

**Author:** {{ author }}

{{ content }}

## References
```

If you have frontmatter in your Google Doc (YAML between `---` markers), it's automatically parsed and made available as variables.

### Advantages of Google Doc Targets

1. **Collaborative Editing**: Multiple authors can work simultaneously in Google Docs
2. **Version Control**: Google Docs provides automatic version history
3. **Cloud-native**: No need to manually download/export documents
4. **Automatic Updates**: Changes in Google Docs are reflected in next build
5. **Figure Management**: Automatically handles figures from Drive folders
6. **Smart Caching**: Fast rebuilds with intelligent cache management

### Troubleshooting

Common issues and solutions:

1. **Authentication Errors**:
   - Verify service account has access to the document
   - Check credentials environment variable is set correctly
   - Share document with service account email

2. **Missing Figures**:
   - If using auto-detection, ensure figures are in the same folder as the document
   - If specifying folder_id, ensure it's correct
   - Verify service account has access to the folder
   - Check figure paths in the document match actual filenames

3. **Cache Issues**:
   - Use `--force-refresh` to bypass cache
   - Delete `.cache/` directory for complete refresh
   - Check cache status with `--cache-status` flag

4. **Document Not Found**:
   - Verify the Doc ID is correct (from the document URL)
   - Ensure document is shared with service account
   - Check for typos in configuration

### Integration with CI/CD

For automated builds in CI/CD pipelines:

```yaml
# GitHub Actions example
steps:
  - name: Set Google Credentials
    run: echo "${{ secrets.GOOGLE_CREDENTIALS }}" > credentials.json
  
  - name: Build manuscript
    env:
      MM_GOOGLE_DRIVE_CREDENTIALS: ./credentials.json
    run: |
      mm manuscript --force-refresh
```

### Advanced Configuration

You can combine Google Doc targets with other markmeld features:

```yaml
targets:
  # Target with prebuild/postbuild
  manuscript_with_bib:
    type: google-doc
    prebuild:
      - update_bibliography
    data:
      google_docs:
        content: "manuscript_id"
    postbuild:
      - extract_references
```
