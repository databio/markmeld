"""A stand-in for GoogleDriveProcessor, shared by the tests that build google-doc targets."""

from pathlib import Path


def fake_gdp(document, results=None):
    """A GoogleDriveProcessor class that serves ``document`` for every Doc id.

    Patch it in with ``patch("markmeld.google_drive.GoogleDriveProcessor", fake_gdp(md))``.
    """

    class FakeGDP:
        def __init__(self, cache_root=".cache", **kwargs):
            self.cache_root = Path(cache_root).resolve()

        def citation_source(self, doc_id, force_refresh=False):
            path = self.cache_root / doc_id / "citation_source.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(document)
            return str(path)

        def process_document_figures(self, doc_id, folder_id=None, **kwargs):
            return {"document": document, "results": results or {}, "used_cite_numbers": {}}

    return FakeGDP
