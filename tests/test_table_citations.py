"""Citation keys in CSV / Google Sheet table cells become citeproc's numbers."""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

pd = pytest.importorskip("pandas")

from markmeld import MarkdownMelder
from markmeld.table_citations import (
    apply_table_citations,
    check_cite_numbers,
    citation_numbers,
    format_numbers,
    inject_table_cites,
    resolve_cell,
    table_keys,
)

pytestmark = pytest.mark.skipif(shutil.which("pandoc") is None, reason="needs pandoc")

FILTER = (
    Path(__file__).parent.parent
    / "markmeld"
    / "filters"
    / "consistent-citations"
    / "consistent-citations.lua"
)

AIMS = "Aims cite [@aa2020] and [@bb2021; @cc2022].\n"
STRATEGY = (
    "Text cites [@bb2021] and @dd2023 in text.\n\n"
    "![**Table 1.** Sources. [@ee2024; @aa2020]{.hidden-cites}](table.pdf)\n\n"
    "Later [@ff2025].\n"
)


def test_numbers_follow_first_appearance_across_sources():
    n = citation_numbers([AIMS, STRATEGY])
    assert n == {"aa2020": 1, "bb2021": 2, "cc2022": 3, "dd2023": 4, "ee2024": 5, "ff2025": 6}


def test_cell_with_only_citations_becomes_a_number_list():
    n = {"a": 3, "b": 1, "c": 4, "d": 5, "e": 9}
    assert resolve_cell("@a; @b", n) == ("1, 3", [])
    assert resolve_cell("@a; @c; @d", n) == ("3–5", [])
    assert resolve_cell("@e", n) == ("9", [])


def test_cell_with_text_keeps_text_and_flags_unknown_keys():
    n = {"kim2026whole": 12}
    assert resolve_cell("Debban et al., in prep.", n) == ("Debban et al., in prep.", [])
    assert resolve_cell("see @kim2026whole.", n) == ("see 12.", [])
    assert resolve_cell("@kim2026whole; @nope2020", n) == ("12, ?", ["nope2020"])
    assert resolve_cell("mail me at x@example.org", n) == ("mail me at x@example.org", [])


def test_format_numbers_collapses_runs_of_three():
    assert format_numbers([7, 1, 2, 3, 9, 10]) == "1–3, 7, 9, 10"


def test_apply_table_citations_only_asks_for_numbers_when_needed():
    calls = []

    def provider():
        calls.append(1)
        return {"a": 2, "b": 5}

    plain = pd.DataFrame({"x": ["one", "two"]})
    assert apply_table_citations(plain, provider) is plain
    assert calls == []

    df = pd.DataFrame({"Data": ["A", "B"], "Citation": ["@a", "@a; @b"]})
    out = apply_table_citations(df, provider)
    assert list(out["Citation"]) == ["2", "2, 5"]
    assert list(df["Citation"]) == ["@a", "@a; @b"]  # input untouched
    assert len(calls) == 1


def test_hidden_cites_are_numbered_listed_and_removed(tmp_path):
    bib = tmp_path / "refs.bib"
    bib.write_text(
        "".join(
            f"@article{{{k}, title={{T {k}}}, author={{A, {k}}}, year={{2020}}, journal={{J}}}}\n"
            for k in ("aa2020", "bb2021", "cc2022", "dd2023", "ee2024", "ff2025")
        )
    )
    src = tmp_path / "strategy.md"
    src.write_text(STRATEGY)
    out = subprocess.run(
        [
            "pandoc",
            str(src),
            "--lua-filter",
            str(FILTER),
            f"--metadata=citation_group_sources:{src}",
            "--bibliography",
            str(bib),
            "-t",
            "plain",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "Sources." in out
    assert "hidden-cites" not in out
    assert "t ee2024" in out.lower()  # cited only in the hidden span, still listed


NUMERIC_CSL = """<?xml version="1.0" encoding="utf-8"?>
<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">
  <info><title>Numeric test</title><id>numeric-test</id>
    <updated>2024-01-01T00:00:00+00:00</updated></info>
  <citation collapse="citation-number">
    <sort><key variable="citation-number"/></sort>
    <layout delimiter=","><text variable="citation-number"/></layout>
  </citation>
  <bibliography second-field-align="flush">
    <layout><text variable="citation-number" suffix="."/><text variable="title"/></layout>
  </bibliography>
</style>
"""


def test_table_keys_in_reading_order_without_repeats():
    csv_text = "Data,Citation\nA,@bb2021\nB,@aa2020; @bb2021\nC,someone@example.org\n"
    assert table_keys(csv_text) == ["bb2021", "aa2020"]


def test_inject_table_cites_adds_hidden_span_to_the_right_table_once():
    md = "![**Table 1.** Sources.](sheet-url){fullwidth=ht}\n\n![Figure 2.](fig.pdf)\n"
    out = inject_table_cites(md, {"sheet-url": ["aa2020", "bb2021"]})
    assert out == (
        "![**Table 1.** Sources. [@aa2020; @bb2021]{.hidden-cites}](sheet-url){fullwidth=ht}"
        "\n\n![Figure 2.](fig.pdf)\n"
    )
    assert inject_table_cites(out, {"sheet-url": ["aa2020", "bb2021"]}) == out


def test_check_cite_numbers_reports_differences():
    assert check_cite_numbers({"a": 1, "b": 2}, {"a": 1, "b": 2, "c": 3}) == {}
    assert check_cite_numbers({"a": 1, "b": 2}, {"a": 1, "b": 3}) == {"b": (2, 3)}
    assert check_cite_numbers({"a": 1}, {}) == {"a": (1, None)}


def test_filter_reports_numbers_even_when_bibliography_is_suppressed(tmp_path):
    bib = tmp_path / "refs.bib"
    bib.write_text(
        "".join(
            f"@article{{{k}, title={{T {k}}}, author={{A, {k}}}, year={{2020}}, journal={{J}}}}\n"
            for k in ("aa2020", "bb2021", "cc2022", "dd2023", "ee2024", "ff2025")
        )
    )
    csl = tmp_path / "numeric.csl"
    csl.write_text(NUMERIC_CSL)
    src = tmp_path / "strategy.md"
    src.write_text(STRATEGY)
    numbers_out = tmp_path / "numbers.json"
    out = subprocess.run(
        [
            "pandoc",
            str(src),
            "--lua-filter",
            str(FILTER),
            f"--metadata=citation_group_sources:{src}",
            f"--metadata=citation_numbers_out:{numbers_out}",
            "--metadata=suppress-bibliography:true",
            "--bibliography",
            str(bib),
            "--csl",
            str(csl),
            "-t",
            "plain",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    reported = json.loads(numbers_out.read_text())
    assert reported == citation_numbers([STRATEGY])  # pandoc agrees with markmeld
    assert "T bb2021" not in out  # bibliography still suppressed


def test_build_fails_when_table_numbers_differ(tmp_path):
    out = tmp_path / "numbers.json"
    out.write_text(json.dumps({"aa2020": 1, "bb2021": 3}))
    tgt = SimpleNamespace(
        meta={"_table_cite_numbers": {"aa2020": 1, "bb2021": 2}, "_cite_numbers_out": str(out)},
        returncode=0,
        stderr="",
    )
    MarkdownMelder._check_table_cite_numbers(tgt)
    assert tgt.returncode == 1
    assert "@bb2021: table 2, text 3" in tgt.stderr

    tgt.meta["_table_cite_numbers"] = {"aa2020": 1}
    tgt.returncode, tgt.stderr = 0, ""
    MarkdownMelder._check_table_cite_numbers(tgt)
    assert tgt.returncode == 0
