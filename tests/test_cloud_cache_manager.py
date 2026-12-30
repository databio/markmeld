"""
Tests for CloudCacheManager (disk cache metadata for cached Google Drive
figures/CSVs/bibliographies) and the GoogleDriveProcessor disk-cache paths
that build on it.
"""

import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

try:
    from markmeld.google_drive import CloudCacheManager

    GOOGLE_DEPS_AVAILABLE = True
except ImportError:
    GOOGLE_DEPS_AVAILABLE = False


@pytest.mark.skipif(not GOOGLE_DEPS_AVAILABLE, reason="Google Drive dependencies not available")
def test_cache_manager_resolves_relative_and_absolute_paths(tmp_path):
    """cache_root is always resolved to an absolute path, whichever form it's given in."""
    for relative in (Path("relative/.cache"), "test/.cache"):
        manager = CloudCacheManager(cache_root=relative, create_dirs=False)
        assert manager.cache_root.is_absolute()

    absolute_cache = tmp_path / ".cache"
    manager = CloudCacheManager(cache_root=str(absolute_cache), create_dirs=False)
    assert manager.cache_root.is_absolute()
    assert manager.cache_root == absolute_cache.resolve()


def _doc_metadata(modified="2024-01-01T10:00:00Z"):
    return {"name": "test_document", "modifiedTime": modified}


class TestGoogleDriveDiskCache:
    """fetch_doc_text downloads a Doc again only when its modifiedTime changed."""

    @pytest.mark.parametrize(
        "has_suggestions, filename",
        [(False, "test_document.md"), (True, "test_document.changed.md")],
    )
    def test_unchanged_doc_is_served_from_cache(
        self, google_drive_processor, has_suggestions, filename
    ):
        processor = google_drive_processor().processor
        processor.get_metadata = MagicMock(return_value=_doc_metadata())
        processor._fetch_google_doc = MagicMock(return_value=("# Test\n\nContent", has_suggestions))

        content1 = processor.fetch_doc_text("test_doc_id")
        content2 = processor.fetch_doc_text("test_doc_id")

        assert "Test" in content1
        assert content2 == content1
        assert processor._fetch_google_doc.call_count == 1
        assert processor.cache_manager.cached_doc_path("test_doc_id").name == filename

    def test_changed_doc_is_downloaded_again(self, google_drive_processor):
        processor = google_drive_processor().processor
        processor.get_metadata = MagicMock(return_value=_doc_metadata())
        processor._fetch_google_doc = MagicMock(return_value=("# Original\n\nContent", False))
        assert "Original" in processor.fetch_doc_text("test_doc_id")

        processor.get_metadata.return_value = _doc_metadata("2024-06-18T12:00:00Z")
        processor._fetch_google_doc.return_value = ("# Modified\n\nContent", False)
        assert "Modified" in processor.fetch_doc_text("test_doc_id")


class TestCloudCacheManagerMetadata:
    """v3.x metadata recording, file categorization, and cache stats."""

    @pytest.mark.parametrize(
        "filename, source_path, size, category, conversion_status",
        [
            pytest.param("image.svg", "fig/image.svg", 1234, "figures", "pending", id="svg"),
            pytest.param("data.csv", "csv/data.csv", 5678, "csvs", "pending", id="csv"),
            pytest.param(
                "photo.png",
                "fig/photo.png",
                9999,
                "figures",
                "skipped",
                id="png-no-conversion",
            ),
            pytest.param(
                "references.bib",
                "bib/references.bib",
                1024,
                "bibliographies",
                "skipped",
                id="bib",
            ),
        ],
    )
    def test_record_cached_file_by_category(
        self, ccm, filename, source_path, size, category, conversion_status
    ):
        ccm.record_cached_file(
            doc_id="test_doc", filename=filename, source_path=source_path, size=size
        )
        metadata = ccm.load_metadata("test_doc")
        assert metadata["cache_version"] == "3.3"
        assert len(metadata[category]) == 1

        entry = metadata[category][0]
        assert entry["filename"] == filename
        assert entry["source_path"] == source_path
        assert entry["size"] == size
        assert entry["conversion"]["status"] == conversion_status

    def test_bibliography_cache_subdir(self, ccm):
        bib_dir = ccm.get_cache_dir("doc123", "bib")
        assert bib_dir.exists()
        assert bib_dir.name == "bib"
        assert "doc123" in str(bib_dir)

    def test_record_cached_file_legend_label(self, ccm):
        ccm.record_cached_file(
            doc_id="test_doc",
            filename="tss.svg",
            source_path="fig/tss.svg",
            size=1234,
            legend="\\label{tss} Fig: TSS enrichment",
            label="tss",
        )
        fig = ccm.load_metadata("test_doc")["figures"][0]
        assert fig["legend"] == "\\label{tss} Fig: TSS enrichment"
        assert fig["label"] == "tss"

    def test_update_cached_file_preserves_legend_label(self, ccm):
        """update_cached_file must not erase legend/label set by record_cached_file."""
        ccm.record_cached_file(
            doc_id="test_doc",
            filename="tss.svg",
            source_path="fig/tss.svg",
            size=10,
            legend="Fig: TSS",
            label="tss",
        )
        cache_path = ccm.cache_root / "test_doc" / "fig" / "tss.svg"
        ccm.update_cached_file(cache_path, content="<svg>new</svg>")

        fig = ccm.load_metadata("test_doc")["figures"][0]
        assert fig["legend"] == "Fig: TSS"
        assert fig["label"] == "tss"

    def test_record_conversion_success(self, ccm):
        ccm.record_cached_file(
            doc_id="test_doc",
            filename="image.svg",
            source_path="fig/image.svg",
            size=1234,
        )
        ccm.record_conversion(
            doc_id="test_doc",
            filename="image.svg",
            output_path="converted/fig/image.pdf",
            output_size=5678,
            status="success",
        )
        fig = ccm.load_metadata("test_doc")["figures"][0]
        assert fig["conversion"]["status"] == "success"
        assert fig["conversion"]["output_path"] == "converted/fig/image.pdf"
        assert fig["conversion"]["output_size"] == 5678
        assert fig["conversion"]["converted_at"] is not None

    def test_record_conversion_failed(self, ccm):
        ccm.record_cached_file(
            doc_id="test_doc",
            filename="broken.svg",
            source_path="fig/broken.svg",
            size=100,
        )
        ccm.record_conversion(
            doc_id="test_doc",
            filename="broken.svg",
            status="failed",
            error="Inkscape conversion failed",
        )
        fig = ccm.load_metadata("test_doc")["figures"][0]
        assert fig["conversion"]["status"] == "failed"
        assert fig["conversion"]["error"] == "Inkscape conversion failed"
        assert fig["conversion"]["converted_at"] is None

    def test_cache_stats_update(self, ccm):
        ccm.record_cached_file("test_doc", "img1.svg", "fig/img1.svg", 1000)
        ccm.record_cached_file("test_doc", "img2.png", "fig/img2.png", 2000)
        ccm.record_cached_file("test_doc", "data.csv", "csv/data.csv", 3000)
        ccm.record_cached_file("test_doc", "refs.bib", "bib/refs.bib", 500)
        ccm.record_conversion("test_doc", "img1.svg", "converted/fig/img1.pdf", 1500, "success")

        stats = ccm.load_metadata("test_doc")["cache_stats"]
        assert stats["total_files"] == 4
        assert stats["figures_count"] == 2
        assert stats["csvs_count"] == 1
        assert stats["bibliographies_count"] == 1
        assert stats["total_size"] == 1000 + 2000 + 3000 + 500 + 1500
        assert stats["conversions_successful"] == 1
        assert stats["conversions_failed"] == 0
        assert stats["conversions_pending"] == 1

    def test_update_existing_file_record(self, ccm):
        ccm.record_cached_file("test_doc", "img.svg", "fig/img.svg", 1000, digest="old_digest")
        ccm.record_cached_file("test_doc", "img.svg", "fig/img.svg", 1100, digest="new_digest")

        metadata = ccm.load_metadata("test_doc")
        assert len(metadata["figures"]) == 1
        fig = metadata["figures"][0]
        assert fig["size"] == 1100
        assert fig["digest"] == "new_digest"

    def test_corrupt_metadata_handling(self, ccm):
        metadata_path = ccm.cache_root / "test_doc" / "metadata.json"
        metadata_path.parent.mkdir(parents=True, exist_ok=True)
        metadata_path.write_text("{invalid json}")

        assert ccm.load_metadata("test_doc") is None

    def test_get_folder_id_with_v3_metadata(self, ccm):
        ccm.save_metadata(
            "test_doc", {"document": {"doc_id": "test_doc", "folder_id": "folder123"}}
        )
        assert ccm.get_folder_id("test_doc") == "folder123"


# A Drive markdown file (not a Google Doc) is read as-is: these would all be
# damaged by the Google-export cleaning (blank lines in a fence, a `# comment`
# that looks like a heading, an intended escape, a pipe table).
HAND_WRITTEN_MD = (
    "# Title\n\n"
    "Text with an escaped \\*star\\* [@key].\n\n"
    '```json {.small}\n{\n  "a": 1,\n\n\n  "b": 2\n}\n# comment\n```\n\n'
    "| col | val |\n|-----|-----|\n| x   | 1   |\n\n"
    "![Figure one](fig1.svg){.wide}\n"
)


def _md_metadata(modified="2026-01-01T00:00:00Z"):
    return {
        "name": "draft.md",
        "mimeType": "text/markdown",
        "modifiedTime": modified,
        "parents": ["FOLDER"],
    }


@pytest.fixture
def clean_spy(monkeypatch):
    import markmeld.google_drive.processor as processor_module

    spy = MagicMock(side_effect=processor_module.clean_markdown)
    monkeypatch.setattr(processor_module, "clean_markdown", spy)
    return spy


class TestDriveMarkdownFile:
    def _processor(self, google_drive_processor, metadata):
        processor = google_drive_processor().processor
        processor.get_metadata = MagicMock(return_value=metadata)
        processor._fetch_google_doc = MagicMock(return_value=("# Doc\n", False))
        processor._download_text = MagicMock(return_value=HAND_WRITTEN_MD)
        return processor

    def test_markdown_file_is_returned_unchanged(self, google_drive_processor, clean_spy):
        processor = self._processor(google_drive_processor, _md_metadata())

        assert processor.fetch_doc_text("MD1") == HAND_WRITTEN_MD
        processor._fetch_google_doc.assert_not_called()
        clean_spy.assert_not_called()
        cached = processor.cache_manager.cached_doc_path("MD1")
        assert cached.name == "draft.md"
        assert cached.read_text(encoding="utf-8") == HAND_WRITTEN_MD
        document = processor.cache_manager.load_metadata("MD1")["document"]
        assert document["mime_type"] == "text/markdown"

    def test_markdown_file_cache_follows_modified_time(self, google_drive_processor):
        processor = self._processor(google_drive_processor, _md_metadata())
        processor.fetch_doc_text("MD1")
        processor.fetch_doc_text("MD1")
        assert processor._download_text.call_count == 1

        processor.get_metadata.return_value = _md_metadata("2026-02-01T00:00:00Z")
        processor._download_text.return_value = "changed\n"
        assert processor.fetch_doc_text("MD1") == "changed\n"
        assert processor._download_text.call_count == 2

    def test_download_text_drops_bom_and_crlf(self, google_drive_processor, monkeypatch):
        import markmeld.google_drive.processor as processor_module

        class FakeDownload:
            def __init__(self, fh, request):
                fh.write("﻿line one\r\nline two\r\n".encode("utf-8"))

            def next_chunk(self):
                return None, True

        monkeypatch.setattr(processor_module, "MediaIoBaseDownload", FakeDownload)
        processor = google_drive_processor().processor
        assert processor._download_text("MD1") == "line one\nline two\n"


@pytest.mark.parametrize(
    "metadata",
    [
        pytest.param(
            {
                "name": "Paper",
                "mimeType": "application/vnd.google-apps.document",
                "modifiedTime": "2026-01-01T00:00:00Z",
            },
            id="google-doc",
        ),
        pytest.param({"name": "Paper", "modifiedTime": "2026-01-01T00:00:00Z"}, id="no-mimetype"),
    ],
)
def test_google_doc_is_cleaned_then_cached(google_drive_processor, metadata):
    """A native Doc goes through the Docs API and the cleaning, with one
    metadata call, and the cache holds the cleaned text."""
    processor = google_drive_processor().processor
    processor.get_metadata = MagicMock(return_value=metadata)
    raw = "# Test\\-Title\n\nContent with \\*escaped\\* characters"
    processor._fetch_google_doc = MagicMock(return_value=(raw, False))
    processor._download_text = MagicMock()

    result = processor.fetch_doc_text("DOC1")
    assert "\\*" not in result
    assert "\\-" not in result
    assert "*escaped*" in result
    assert "Test-Title" in result
    assert processor.cache_manager.cached_doc_text("DOC1") == result
    processor._fetch_google_doc.assert_called_once_with("DOC1")
    processor._download_text.assert_not_called()
    assert processor.get_metadata.call_count == 1


@pytest.mark.parametrize(
    "run, markdown, has_suggestions",
    [
        ({"content": "Kept text\n"}, "Kept text", False),
        ({"content": "New text\n", "suggestedInsertionIds": ["s1"]}, "[New text]{.changed}", True),
    ],
)
def test_fetch_google_doc_reads_the_doc_once(
    google_drive_processor, run, markdown, has_suggestions
):
    """One Docs API read, suggestions inline, gives both the markdown and the suggestion check."""
    services = google_drive_processor()
    get = services.docs.documents.return_value.get
    doc = {"body": {"content": [{"paragraph": {"elements": [{"textRun": run}]}}]}}
    get.return_value.execute.return_value = doc

    assert services.processor._fetch_google_doc("DOC1") == (markdown, has_suggestions)
    get.assert_called_once_with(documentId="DOC1", suggestionsViewMode="SUGGESTIONS_INLINE")


@pytest.mark.skipif(not GOOGLE_DEPS_AVAILABLE, reason="Google Drive dependencies not available")
class TestCacheConcurrency:
    def test_doc_lock_serializes_threads(self, tmp_path):
        ccm = CloudCacheManager(cache_root=tmp_path)
        events = []
        first_in = threading.Event()

        def first():
            with ccm.doc_lock("DOC"):
                with ccm.doc_lock("DOC"):  # the thread that holds it may take it again
                    events.append("first-in")
                    first_in.set()
                time.sleep(0.2)  # still held after the inner block
                events.append("first-out")

        def second():
            first_in.wait()
            with ccm.doc_lock("DOC"):
                events.append("second-in")

        t1 = threading.Thread(target=first)
        t2 = threading.Thread(target=second)
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        assert events == ["first-in", "first-out", "second-in"]

    def test_download_file_is_atomic(self, google_drive_processor, tmp_path):
        services = google_drive_processor()
        dest = tmp_path / "fig" / "a.svg"
        dest.parent.mkdir()
        written_to = []

        class FakeDownloader:
            def __init__(self, fh, request):
                self.fh = fh
                self.calls = 0

            def next_chunk(self):
                self.calls += 1
                # Mid-download, the final path must not exist yet
                assert not dest.exists()
                written_to.append(Path(self.fh.name))
                self.fh.write(b"chunk%d" % self.calls)
                return MagicMock(), self.calls >= 2

        with patch("markmeld.google_drive.processor.MediaIoBaseDownload", FakeDownloader):
            services.processor.download_file("FILE", str(dest))

        assert dest.read_bytes() == b"chunk1chunk2"
        assert all(p != dest and p.parent == dest.parent for p in written_to)
        assert list(dest.parent.iterdir()) == [dest]
