"""
Acceptance tests for the citation_groups feature.

citation_groups allow multiple targets to share a citation namespace so that
reference numbers are consistent across documents (e.g., grant proposals where
project_summary, project_description, and references_cited must agree on numbering).
"""

import shutil
from pathlib import Path
from unittest.mock import patch

import pytest

import markmeld

from .fakes import fake_gdp

CFG_PATH = Path(__file__).parent / "test_data" / "citation_groups" / "_markmeld.yaml"


def _flat(text: str) -> str:
    """Text with its line wrapping undone, so checks do not depend on pandoc's wrap width."""
    return " ".join(text.split())


@pytest.fixture(scope="module")
def grant_outputs():
    """The four targets of the test grant, built once (each build runs pandoc)."""
    if shutil.which("pandoc") is None:
        pytest.skip("needs pandoc")
    mm = markmeld.MarkdownMelder(markmeld.load_config_wrapper(str(CFG_PATH)))
    names = ["project_summary", "project_description", "references_cited", "budget_justification"]
    return {n: _flat(mm.build_target(n, print_only=True).melded_output) for n in names}


def test_grouped_targets_share_numbers_and_hide_the_bibliography(grant_outputs):
    # Numbers follow first appearance across the group: Alpha [1], Beta [2], Gamma [3].
    summary = grant_outputs["project_summary"]
    desc = grant_outputs["project_description"]
    assert "foundational work of [1] and extends the methodology of [2]" in summary
    assert "As shown by [2]" in desc and "from [3]" in desc
    # suppress-bibliography: the body targets print no entries.
    assert "study on" not in summary and "study on" not in desc


def test_references_cited_is_the_bibliography_only(grant_outputs):
    refs = grant_outputs["references_cited"]
    for entry in ("1. Alpha A. First study", "2. Beta B. Second study", "3. Gamma G. Third study"):
        assert entry in refs
    assert "foundational work" not in refs and "approach is valid" not in refs


def test_ungrouped_target_numbers_its_own_citations(grant_outputs):
    out = grant_outputs["budget_justification"]
    assert "justified by [1] and [2]" in out
    assert "1. Delta D." in out and "2. Alpha A." in out
    assert "Beta" not in out and "Gamma" not in out


# ---------------------------------------------------------------------------
# Google Doc members, authored "References" heading, and failure handling
# ---------------------------------------------------------------------------


TEST_DATA = Path(__file__).parent / "test_data" / "citation_groups"

DOC1_MD = """Our approach extends prior work [@Beta2021] and the aims framework [@Alpha2020].

\\newpage

# References

<div id="refs"></div>
"""


_FakeGDP = fake_gdp(DOC1_MD)


def _group_cfg(tmp_path, targets, group):
    shutil.copy(TEST_DATA / "references.bib", tmp_path / "references.bib")
    (tmp_path / "generic.jinja").write_text("{{ content }}")
    common = {
        "jinja_template": str(tmp_path / "generic.jinja"),
        "csl": "{mm-csl-biomed-central}",
        "bibliography": str(tmp_path / "references.bib"),
        "_workpath": str(tmp_path),
        "_defpath": str(tmp_path),
    }
    return {
        "_cfg_file_path": str(tmp_path / "_markmeld.yaml"),
        "_cache_root": str(tmp_path / "cache"),
        "citation_groups": {"main": group},
        "targets": {name: {**common, **cfg} for name, cfg in targets.items()},
    }


class TestGoogleDocSibling:
    """Google Doc targets take part in citation groups."""

    @pytest.fixture
    def mm(self, tmp_path):
        pytest.importorskip("googleapiclient")
        aims = tmp_path / "aims.md"
        aims.write_text("The aims build on [@Alpha2020].\n")
        cfg = _group_cfg(
            tmp_path,
            {
                "specific_aims": {
                    "type": "markdown-file",
                    "suppress-bibliography": True,
                    "data": {"md_files": {"content": str(aims)}},
                },
                "research_strategy": {
                    "type": "google-doc",
                    "suppress-bibliography": True,
                    "data": {"google_docs": {"content": "DOC1"}},
                },
                "references": {
                    "type": "google-doc",
                    "bibliography-only": True,
                    "data": {"google_docs": {"content": "DOC1"}},
                },
            },
            ["specific_aims", "research_strategy", "references"],
        )
        with patch("markmeld.google_drive.GoogleDriveProcessor", _FakeGDP):
            yield markmeld.MarkdownMelder(cfg)

    def test_research_strategy_numbering_and_no_refs(self, mm):
        res = mm.build_target("research_strategy", print_only=True)
        out = res.melded_output
        # Alpha2020 is numbered from the aims (first in group), Beta2021 next
        assert out.find("[2]") < out.find("[1]"), out
        assert "[1]" in out and "[2]" in out, out
        assert "first study on alpha" not in out.lower(), out
        assert "second study on beta" not in out.lower(), out
        assert "references" not in out.lower(), out

    def test_references_heading_and_entries(self, mm):
        res = mm.build_target("references", print_only=True)
        out = res.melded_output
        assert "references" in out.lower(), out
        assert "first study on alpha" in out.lower(), out
        assert "second study on beta" in out.lower(), out
        assert "prior work" not in out, out

    def test_sources_include_gdoc_once(self, mm, tmp_path):
        res = mm.build_target("research_strategy", print_only=True)
        sources = res.meta["_citation_group_sources"]
        expected = str((tmp_path / "cache").resolve() / "DOC1" / "citation_source.md")
        assert sources.count(expected) == 1, sources
        assert sources[0] == str(tmp_path / "aims.md"), sources
        assert len(sources) == 2, sources
        assert Path(expected).read_text() == DOC1_MD


class TestAuthoredRefsHeading:
    """The filter handles a "# References" heading written before an authored refs div."""

    def _mm(self, tmp_path, body_text):
        body = tmp_path / "body.md"
        body.write_text(body_text)
        cfg = _group_cfg(
            tmp_path,
            {
                "body": {
                    "suppress-bibliography": True,
                    "data": {"md_files": {"content": str(body)}},
                },
                "refs": {
                    "bibliography-only": True,
                    "data": {"md_files": {"content": str(body)}},
                },
            },
            ["body", "refs"],
        )
        return markmeld.MarkdownMelder(cfg)

    def test_authored_heading_dropped_in_body_kept_in_refs(self, tmp_path):
        mm = self._mm(
            tmp_path,
            "# Plan\n\nWe cite [@Alpha2020].\n\n\\newpage\n\n# References\n\n"
            '<div id="refs"></div>\n',
        )
        body = mm.build_target("body", print_only=True).melded_output
        assert "Plan" in body and "[1]" in body, body
        assert "References" not in body, body
        assert "first study on alpha" not in body.lower(), body

        refs = mm.build_target("refs", print_only=True).melded_output
        assert "References" in refs, refs
        assert "first study on alpha" in refs.lower(), refs
        assert "We cite" not in refs, refs

    def test_last_heading_kept_without_authored_refs(self, tmp_path):
        mm = self._mm(tmp_path, "# Plan\n\nIntro.\n\n# Outlook\n\nWe cite [@Alpha2020].\n")
        body = mm.build_target("body", print_only=True).melded_output
        assert "Outlook" in body, body
        assert "We cite" in body, body

        refs = mm.build_target("refs", print_only=True).melded_output
        assert "Outlook" not in refs, refs
        assert "first study on alpha" in refs.lower(), refs


class TestMissingGroupSource:
    def test_missing_sibling_md_fails_build(self, tmp_path):
        body = tmp_path / "body.md"
        body.write_text("We cite [@Alpha2020].\n")
        cfg = _group_cfg(
            tmp_path,
            {
                "body": {
                    "suppress-bibliography": True,
                    "data": {"md_files": {"content": str(body)}},
                },
                "other": {
                    "suppress-bibliography": True,
                    "data": {"md_files": {"content": str(tmp_path / "missing.md")}},
                },
            },
            ["body", "other"],
        )
        mm = markmeld.MarkdownMelder(cfg)
        assert mm.build_target("body", print_only=True) is None
