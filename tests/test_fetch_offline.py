"""fetch_target fills the cache; an offline melder builds from it with no network.

A build is split in two: ``MarkdownMelder.fetch_target`` runs every outside
call (Google Docs and their figures, the Drive bibliography, URL sources) and
converts nothing; ``MarkdownMelder(cfg, offline=True)`` then reads only the
cache. Drive is faked at the processor's method level, so the real fetch and
convert code runs.
"""

import hashlib
import socket
from pathlib import Path

import pytest

import markmeld.google_drive
from markmeld import MarkdownMelder
from markmeld.exceptions import OfflineError
from markmeld.google_drive import GoogleDriveProcessor as RealGDP

DOC_ID = "DOC1"
FOLDER = "FOLDER"
SHEET_URL = "https://docs.google.com/spreadsheets/d/SHEET1/edit"
NOTES_URL = "https://example.org/notes.md"
DOC_MD = (
    f"Results are in Figure 1 [@a].\n\n![The plot](fig/plot.pdf)\n\n![The table]({SHEET_URL})\n"
)
PDF_BYTES = b"%PDF-1.4\n% fake figure\n"
BIB_BYTES = b"@article{a, title={A}, year={2020}}\n"
SHEET_CSV = b"name,value\nalpha,1\nbeta,2\n"
NOTES_MD = "These are the remote notes.\n"


def _md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


class FakeDrive:
    """Stands in for Drive and Docs, and counts every call made to them."""

    def __init__(self):
        self.calls = []

    def install(self, gdp):
        gdp.offline = False
        gdp.get_metadata = self.get_metadata
        gdp._document_has_suggestions = lambda doc_id: self.call("suggestions", doc_id) or False
        gdp._download_first_tab = lambda doc_id: self.call("doc", doc_id) or DOC_MD
        gdp._find_subfolder_by_name = lambda parent, name: self.call("subfolder", name) or "FIGS"
        gdp._list_all_files_in_folder = self.list_folder
        gdp.find_file_in_drive = self.find_file
        gdp.download_file = self.download_file
        gdp._export_sheet_csv = self.export_sheet

    def call(self, *args):
        self.calls.append(args)

    def get_metadata(self, file_id):
        self.call("metadata", file_id)
        return {
            "id": file_id,
            "name": "Manuscript",
            "modifiedTime": "2026-01-01T00:00:00Z",
            "parents": [FOLDER],
        }

    def list_folder(self, folder_id):
        self.call("list", folder_id)
        if folder_id == "FIGS":
            return [{"id": "PLOT", "name": "plot.pdf", "md5Checksum": _md5(PDF_BYTES)}]
        return []

    def find_file(self, name, folder_id):
        self.call("find", name)
        return {"id": "BIB", "md5Checksum": _md5(BIB_BYTES)} if name == "refs.bib" else None

    def download_file(self, file_id, destination):
        self.call("download", file_id)
        Path(destination).write_bytes({"PLOT": PDF_BYTES, "BIB": BIB_BYTES}[file_id])

    def export_sheet(self, sheet_id, destination):
        self.call("sheet", sheet_id)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(SHEET_CSV)


class FakeResponse:
    status_code = 200
    text = NOTES_MD


@pytest.fixture
def drive(monkeypatch):
    """Patch markmeld to use the fake Drive for online processors.

    An offline processor is the real class, untouched: it must not need it.
    """
    fake = FakeDrive()

    def factory(cache_root=".cache", offline=False, **kwargs):
        gdp = RealGDP(cache_root=cache_root, offline=True)
        if not offline:
            fake.install(gdp)
        return gdp

    monkeypatch.setattr(markmeld.google_drive, "GoogleDriveProcessor", factory)
    monkeypatch.setattr("requests.get", lambda url, **kw: fake.call("url", url) or FakeResponse())
    monkeypatch.delenv("MM_GOOGLE_DRIVE_CREDENTIALS", raising=False)
    return fake


def _cfg(tmp_path, cache, **target):
    (tmp_path / "t.jinja").write_text("{{ content }}\n\n{{ notes }}\n")
    base = {
        "type": "google-doc",
        "command": None,
        "jinja_template": str(tmp_path / "t.jinja"),
        "_workpath": str(tmp_path),
        "_defpath": str(tmp_path),
        "data": {
            "google_docs": {"content": DOC_ID, "folder_id": FOLDER},
            "md_files": {"notes": NOTES_URL},
        },
    }
    base.update(target)
    return {
        "_cfg_file_path": str(tmp_path / "_markmeld.yaml"),
        "_cache_root": str(tmp_path / cache),
        "targets": {"t": base},
    }


def test_offline_build_of_google_doc_never_opens_a_socket(tmp_path, drive, monkeypatch):
    pytest.importorskip("weasyprint")
    cfg = _cfg(tmp_path, "cache", bib_source="gdrive", bibliography="refs.bib")
    fetched = MarkdownMelder(cfg).fetch_target("t")
    assert any("Google Doc content (DOC1)" in line for line in fetched)
    assert f"URL {NOTES_URL}" in fetched

    # From here on nothing outside may be reached: no fake, no sockets.
    monkeypatch.setattr(markmeld.google_drive, "GoogleDriveProcessor", RealGDP)
    monkeypatch.setattr("requests.get", None)

    def refuse(self, *args, **kwargs):
        raise AssertionError(f"offline build opened a socket to {args}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    before = len(drive.calls)
    res = MarkdownMelder(cfg, offline=True).build_target("t", vardump=True, report=False)
    assert len(drive.calls) == before

    melded = res.melded_output
    assert "![The plot](fig/plot.pdf)" in melded["content"]
    assert "![The table](sheets/SHEET1.pdf)" in melded["content"]
    assert melded["notes"].strip() == NOTES_MD.strip()
    bib = tmp_path / "cache" / "_project" / "bib" / "refs.bib"
    assert res.meta["bibliography"] == str(bib.resolve())
    assert (tmp_path / "cache" / DOC_ID / "converted" / "sheets" / "SHEET1.pdf").exists()


def test_fetch_converts_nothing(tmp_path, drive):
    MarkdownMelder(_cfg(tmp_path, "cache")).fetch_target("t")
    doc = tmp_path / "cache" / DOC_ID
    assert (doc / "converted" / "fig" / "plot.pdf").read_bytes() == PDF_BYTES
    assert (doc / "sheets" / "SHEET1.csv").read_bytes() == SHEET_CSV
    assert not (doc / "converted" / "sheets").exists()


def test_fetch_then_offline_matches_one_call_build(tmp_path, drive):
    pytest.importorskip("weasyprint")
    one_call = MarkdownMelder(_cfg(tmp_path, "cache_a")).build_target(
        "t", print_only=True, report=False
    )

    cfg = _cfg(tmp_path, "cache_b")
    MarkdownMelder(cfg).fetch_target("t")
    offline = MarkdownMelder(cfg, offline=True).build_target("t", print_only=True, report=False)

    assert one_call.returncode == offline.returncode == 0
    assert offline.melded_output == one_call.melded_output
    assert "sheets/SHEET1.pdf" in offline.melded_output


def test_second_fetch_downloads_nothing_unchanged(tmp_path, drive):
    cfg = _cfg(tmp_path, "cache")
    MarkdownMelder(cfg).fetch_target("t")
    downloads = [c for c in drive.calls if c[0] in ("download", "doc")]
    MarkdownMelder(cfg).fetch_target("t")
    again = [c for c in drive.calls if c[0] in ("download", "doc")]
    assert len(again) == len(downloads)


def test_offline_build_with_empty_cache_fails_with_offline_error(tmp_path, monkeypatch, caplog):
    import logging

    from markmeld import melder
    from markmeld.melder import Target

    monkeypatch.delenv("MM_GOOGLE_DRIVE_CREDENTIALS", raising=False)
    cfg = _cfg(tmp_path, "empty")
    mm = MarkdownMelder(cfg, offline=True)
    with pytest.raises(OfflineError, match="DOC1 is not in the cache"):
        mm.preprocess_google_doc(Target(cfg, "t"))

    melder._LOGGER.addHandler(caplog.handler)
    level = melder._LOGGER.level
    melder._LOGGER.setLevel(logging.INFO)
    try:
        assert mm.build_target("t", vardump=True, report=False) is None
    finally:
        melder._LOGGER.setLevel(level)
        melder._LOGGER.removeHandler(caplog.handler)
    assert "Offline build of 't' failed" in caplog.text
    assert "not in the cache" in caplog.text


def test_offline_refuses_url_never_fetched(tmp_path):
    from markmeld.melder import process_data

    with pytest.raises(OfflineError, match="never fetched"):
        process_data({"md_files": {"x": NOTES_URL}}, str(tmp_path), remote_cache=str(tmp_path))
    with pytest.raises(OfflineError, match="remote_notes"):
        process_data({"remote_notes": {"x": "n1"}}, str(tmp_path), remote_cache=str(tmp_path))


def test_offline_authormark_reads_only_the_cache(tmp_path):
    pytest.importorskip("authormark_client")
    from authormark_client import DirCache, make_key
    from authormark_client.cache import CacheEntry

    from markmeld.melder import Target

    cfg = {
        "_cfg_file_path": str(tmp_path / "_markmeld.yaml"),
        "_cache_root": str(tmp_path / "cache"),
        "authormark": "https://authormark.example.org/p/paper1",
        "targets": {"t": {"command": None, "_workpath": str(tmp_path)}},
    }
    mm = MarkdownMelder(cfg, offline=True)
    with pytest.raises(OfflineError, match="paper1"):
        mm.preprocess_authormark(Target(cfg, "t"))

    DirCache(str(tmp_path / "cache" / "authormark")).set(
        make_key("https://authormark.example.org", "paper1"),
        CacheEntry(version=1, etag=None, data={"title": "Cached title"}, fetched_at=0.0),
    )
    out = mm.preprocess_authormark(Target(cfg, "t"))
    assert out.meta["frontmatter_overrides"]["title"] == "Cached title"


def test_offline_processor_reads_no_credentials_and_refuses_google(tmp_path, monkeypatch):
    monkeypatch.setenv("MM_GOOGLE_DRIVE_CREDENTIALS", "/nonexistent/creds.json")
    gdp = RealGDP(cache_root=tmp_path, offline=True)
    assert gdp.drive_service is None
    with pytest.raises(OfflineError):
        gdp.get_metadata("X")
    with pytest.raises(OfflineError):
        gdp.download_file("X", str(tmp_path / "x"))


def test_fetch_walks_prebuild_and_citation_siblings(tmp_path, drive):
    cfg = _cfg(tmp_path, "cache")
    cfg["targets"]["pre"] = dict(cfg["targets"]["t"])
    cfg["targets"]["pre"]["data"] = {"google_docs": {"content": "DOC2", "folder_id": FOLDER}}
    cfg["targets"]["sib"] = {
        "type": "google-doc",
        "command": None,
        "_workpath": str(tmp_path),
        "data": {"google_docs": {"content": "DOC3"}},
    }
    cfg["targets"]["t"]["prebuild"] = ["pre"]
    cfg["citation_groups"] = {"g": ["t", "sib"]}
    fetched = MarkdownMelder(cfg).fetch_target("t")
    text = "\n".join(fetched)
    assert "DOC2" in text and "DOC3" in text
    gdp = RealGDP(cache_root=tmp_path / "cache", offline=True)
    assert gdp.cached_doc_text("DOC3").strip() == DOC_MD.strip()


MD_FILE = (
    "Hand-written [@a].\n\n"
    "```python\nx = 1\n\n\n# a comment, not a heading\n```\n\n"
    "![The plot](fig/plot.pdf)\n"
)


class FakeMarkdownDrive(FakeDrive):
    """The same Drive, but the document is a markdown file, not a Google Doc."""

    def install(self, gdp):
        super().install(gdp)
        gdp._download_text = lambda file_id: self.call("media", file_id) or MD_FILE

        def no_docs_api(doc_id):
            raise AssertionError("the Docs API was called for a markdown file")

        gdp._document_has_suggestions = no_docs_api
        gdp._download_first_tab = no_docs_api

    def get_metadata(self, file_id):
        return {**super().get_metadata(file_id), "mimeType": "text/markdown"}


def test_drive_markdown_file_fetches_then_builds_offline(tmp_path, monkeypatch):
    fake = FakeMarkdownDrive()

    def factory(cache_root=".cache", offline=False, **kwargs):
        gdp = RealGDP(cache_root=cache_root, offline=True)
        if not offline:
            fake.install(gdp)
        return gdp

    monkeypatch.setattr(markmeld.google_drive, "GoogleDriveProcessor", factory)
    monkeypatch.setattr("requests.get", lambda url, **kw: fake.call("url", url) or FakeResponse())
    monkeypatch.delenv("MM_GOOGLE_DRIVE_CREDENTIALS", raising=False)

    cfg = _cfg(tmp_path, "cache")
    MarkdownMelder(cfg).fetch_target("t")
    MarkdownMelder(cfg).fetch_target("t")
    assert [c for c in fake.calls if c[0] == "media"] == [("media", DOC_ID)]

    monkeypatch.setattr(markmeld.google_drive, "GoogleDriveProcessor", RealGDP)
    before = len(fake.calls)
    res = MarkdownMelder(cfg, offline=True).build_target("t", vardump=True, report=False)
    assert len(fake.calls) == before
    content = res.melded_output["content"]
    assert "```python\nx = 1\n\n\n# a comment, not a heading\n```" in content
    assert "![The plot](fig/plot.pdf)" in content
