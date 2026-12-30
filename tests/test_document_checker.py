"""Tests for markmeld.document_checker figure reference analysis."""

import pytest

from markmeld.document_checker import DocumentChecker


@pytest.fixture
def dc():
    return DocumentChecker()


# ---------------------------------------------------------------------------
# extract_figure_references: format variants
# ---------------------------------------------------------------------------

EXTRACT_CASES = [
    pytest.param(
        """
        Some text with a figure reference (Fig. 1).
        Another reference (Figure 2A).
        Multiple panels (Fig. 3B-D).
        Supplemental figure (Figure S1).
        """,
        [("1", ""), ("2", "A"), ("3", "B-D"), ("S1", "")],
        id="parenthetic",
    ),
    pytest.param(
        """
        As shown in Figure 4, the results are clear.
        See Fig. 5 for details.
        """,
        [("4", ""), ("5", "")],
        id="non_parenthetic",
    ),
    pytest.param(
        """
        Results are shown in Figure \\ref{fig:methods}.
        (Fig. \\ref{fig:results}A)
        """,
        [("fig:methods", ""), ("fig:results", "A")],
        id="latex",
    ),
    pytest.param(
        """
        Results shown in (Fig. 3B, 3C).
        Also see (Figure 4A-C).
        """,
        [("3", "B"), ("3", "C"), ("4", "A-C")],
        id="multi_panel_same_figure",
    ),
    pytest.param(
        """
        Results are shown (Fig. \\ref{clustering-comp}A, see Methods).
        Additional data (Fig. \\ref{clustering-comp}B; see Supplement).
        """,
        [("clustering-comp", "A"), ("clustering-comp", "B")],
        id="punctuation_after_panel",
    ),
    pytest.param(
        """
        See the results (Fig. \\ref{bulk-analysis} D).
        Also shown in (Fig. \\ref{test-figure} C).
        """,
        [("bulk-analysis", ""), ("test-figure", "")],
        id="space_before_panel_is_error",
    ),
    pytest.param(
        """
        Standard reference (Fig. \\ref{test}A).
        Reference with space (Fig. \\ref{test} B).
        Reference with comma (Fig. \\ref{test}C, see Methods).
        Reference with semicolon (Fig. \\ref{test}D; additional info).
        """,
        [("test", "A"), ("test", ""), ("test", "C"), ("test", "D")],
        id="latex_various_formats",
    ),
    pytest.param(
        """
        Reference with comma: (Fig. \\ref{test}A, see Methods)
        Reference with semicolon: (Fig. \\ref{test}B; additional info)
        Reference with period: (Fig. \\ref{test}C).
        Reference clean: (Fig. \\ref{test}D)
        """,
        [("test", "A"), ("test", "B"), ("test", "C"), ("test", "D")],
        id="punctuation_variations",
    ),
    pytest.param(
        """
        Correct reference: (Fig. \\ref{test}A)
        Error with space: (Fig. \\ref{test} B)
        Another error: (Fig. \\ref{other} C)
        Correct again: (Fig. \\ref{test}D)
        """,
        [("test", "A"), ("test", ""), ("other", ""), ("test", "D")],
        id="space_errors",
    ),
    pytest.param(
        """
        Results were specific (Fig. 2C, Fig. S2), and the analysis confirmed this.
        The AUC was high (AUC >98%; Fig. 4C) as expected.
        Another example (see Fig. 3B for details).
        """,
        [("2", "C"), ("S2", ""), ("4", "C"), ("3", "B")],
        id="refs_in_parentheses_with_other_text",
    ),
    pytest.param(
        """
        Results shown (Fig. 1A, Fig. 1B, Fig. 2) are significant.
        Both methods work (see Fig. 3 and Fig. 4).
        Compare results (Fig. 5A vs Fig. 5B).
        """,
        [
            ("1", "A"),
            ("1", "B"),
            ("2", ""),
            ("3", ""),
            ("4", ""),
            ("5", "A"),
            ("5", "B"),
        ],
        id="multiple_figures_in_same_parentheses",
    ),
    pytest.param(
        """
        The AUC was high (AUC >98%; Fig. 4C) as expected.
        The specificity was good (specificity >95%, Fig. 5A) in tests.
        Results were significant (p<0.05; see Fig. 6B).
        """,
        [("4", "C"), ("5", "A"), ("6", "B")],
        id="figure_with_text_before_it_in_parentheses",
    ),
    pytest.param(
        """
        Same top sets (Figure 2C, Supplementary Figure 3 and Supplementary Figure 4).
        Loading took 15.2 s (Supplemental Fig. 2A) and less in v2 (Suppl. Fig. 2B, 2C).
        Both are listed (Figure 2D, Supplementary Figure 5).
        """,
        [
            ("2", "C"),
            ("S3", ""),
            ("S4", ""),
            ("S2", "A"),
            ("S2", "B"),
            ("S2", "C"),
            ("2", "D"),
            ("S5", ""),
        ],
        id="supplementary_prefix_is_its_own_numbering",
    ),
]


@pytest.mark.parametrize("markdown, expected", EXTRACT_CASES)
def test_extract_figure_references_formats(dc, markdown, expected):
    refs = dc.extract_figure_references(markdown)
    assert [(r.figure_num, r.panels) for r in refs] == expected


def test_skip_image_definitions(dc):
    """Image definitions and reference-style link defs are not figure references."""
    markdown = """
        ![Figure 1: Caption](path/to/figure.png)
        [fig1]: path/to/figure.png

        This is a real reference (Fig. 1).
        """

    refs = dc.extract_figure_references(markdown)

    assert len(refs) == 1
    assert refs[0].line_num == 5


PARSE_FIGURE_REFERENCE_CASES = [
    ("(Fig. 1)", ("1", "")),
    ("(Figure 2A)", ("2", "A")),
    ("(Fig. 3B-D)", ("3", "B-D")),
    ("Figure S1", ("S1", "")),
    ("(Supplemental Figure 2)", ("S2", "")),
    ("Supplementary Figure 3B", ("S3", "B")),
    ("Supplementary Figure S3", ("S3", "")),
    ("Figure \\ref{fig:test}", ("fig:test", "")),
    ("Figure \\ref{fig:test}C", ("fig:test", "C")),
]


@pytest.mark.parametrize("ref_text, expected", PARSE_FIGURE_REFERENCE_CASES)
def test_parse_figure_reference_formats(dc, ref_text, expected):
    assert dc.parse_figure_reference(ref_text) == expected


def test_line_numbers_correct(dc):
    markdown = """Line 1
Line 2 with (Fig. 1).
Line 3
Line 4 with (Fig. 2).
"""
    refs = dc.extract_figure_references(markdown)

    assert refs[0].line_num == 2
    assert refs[1].line_num == 4


def test_context_extraction(dc):
    markdown = "This is some text before (Fig. 1) and some text after."

    refs = dc.extract_figure_references(markdown)

    assert len(refs) == 1
    context = refs[0].context
    assert "text before" in context
    assert "text after" in context


# ---------------------------------------------------------------------------
# detect_figure_warnings
# ---------------------------------------------------------------------------

WARNING_CASES = [
    pytest.param(
        """
        This is shown in Figure 1.
        As described in Figure 2, the results are clear.
        Figure 3 shows the data.
        """,
        [("no_parentheses", "3")],
        id="standalone_figure_warns",
    ),
    pytest.param(
        """
        As shown in Figure 1, the results are clear.
        See Figure 2 for details.
        Results are shown in Figure 3.
        As described in Figure 4.
        As illustrated in Figure 5.
        """,
        [],
        id="acceptable_contexts_no_warning",
    ),
    pytest.param(
        """
        Same top sets by odds ratio (Figure 2C, Supplementary Figure 3 and Supplementary Figure 4). When every request waited.
        Fewer false positives than LOLA (0.84 against 0.92; Figure 2D and Supplementary Figure 5). On 14 files.
        """,
        [],
        id="later_items_of_a_parenthesized_list_no_warning",
    ),
    pytest.param(
        """
        Supplementary Figure 3 shows the data.
        """,
        [("no_parentheses", "S3")],
        id="standalone_supplementary_figure_warns",
    ),
]


@pytest.mark.parametrize("markdown, expected", WARNING_CASES)
def test_detect_figure_warnings(dc, markdown, expected):
    refs = dc.extract_figure_references(markdown)
    warnings = dc.detect_figure_warnings(refs)
    assert [(w["type"], w["figure"]) for w in warnings] == expected


# ---------------------------------------------------------------------------
# validate_figure_order: numeric and supplemental ordering/gaps
# ---------------------------------------------------------------------------

FIGURE_ORDER_CASES = [
    pytest.param(
        """
        First reference (Fig. 1).
        Second reference (Fig. 2).
        Third reference (Fig. 3).
        """,
        [],
        id="correct_order",
    ),
    pytest.param(
        """
        First reference (Fig. 2).
        Second reference (Fig. 1).
        Third reference (Fig. 3).
        """,
        [("out_of_order", "1")],
        id="out_of_order",
    ),
    pytest.param(
        """
        Main figure (Fig. 1).
        First supplemental (Figure S1).
        Second supplemental (Figure S3).
        Third supplemental (Figure S2).
        """,
        [("out_of_order", "S2")],
        id="supplemental_out_of_order",
    ),
    pytest.param(
        """
        Main text:
        See (Fig. 1) and (Fig. 2) and (Fig. 3).

        ![Figure 1](fig1.svg)
        ![Figure 2](fig2.svg)
        ![Figure 3](fig3.svg)
        """,
        [],
        id="numeric_in_order",
    ),
    pytest.param(
        """
        Main text:
        See (Fig. 3) and then (Fig. 1).
        """,
        [("out_of_order", "1"), ("missing_figure", "2")],
        id="numeric_out_of_order",
    ),
    pytest.param(
        """
        Main text:
        See (Fig. S1) and (Fig. S2) and (Fig. S3).
        """,
        [],
        id="numeric_supplemental_in_order",
    ),
    pytest.param(
        """
        Main text:
        See (Fig. S3) and then (Fig. S1).
        """,
        [("out_of_order", "S1"), ("missing_figure", "S2")],
        id="numeric_supplemental_out_of_order",
    ),
    pytest.param(
        """
        Main text:
        See (Fig. 1) and (Fig. 5).
        """,
        [
            ("missing_figure", "2"),
            ("missing_figure", "3"),
            ("missing_figure", "4"),
        ],
        id="numeric_gap",
    ),
    pytest.param(
        """
        Main text:
        See (Fig. S1) and (Fig. S4) and (Fig. S10).
        """,
        [
            ("missing_figure", "S2"),
            ("missing_figure", "S3"),
            ("missing_figure", "S5"),
            ("missing_figure", "S6"),
            ("missing_figure", "S7"),
            ("missing_figure", "S8"),
            ("missing_figure", "S9"),
        ],
        id="numeric_supplemental_gap",
    ),
]


@pytest.mark.parametrize("markdown, expected", FIGURE_ORDER_CASES)
def test_validate_figure_order(dc, markdown, expected):
    refs = dc.extract_figure_references(markdown)
    violations = dc.validate_figure_order(refs)
    assert [(v["type"], v["figure"]) for v in violations] == expected


# ---------------------------------------------------------------------------
# validate_panel_order
# ---------------------------------------------------------------------------

PANEL_ORDER_CASES = [
    pytest.param(
        """
        First reference (Fig. 1B).
        Second reference (Fig. 2).
        Third reference (Fig. 1D).
        Fourth reference (Fig. 3C).
        """,
        [
            ("missing_panel_A", "1", None),
            ("missing_panel", "1", "A"),
            ("missing_panel", "1", "C"),
            ("missing_panel_A", "3", None),
        ],
        id="missing_panel_a_and_gap",
    ),
    pytest.param(
        """
        First (Fig. 5A).
        Then (Fig. 5C).
        Finally (Fig. 5E).
        """,
        [("missing_panel", "5", "B"), ("missing_panel", "5", "D")],
        id="gaps_in_sequence",
    ),
    pytest.param(
        """
        Figure with missing A: (Fig. 1B)
        Then has C: (Fig. 1C)
        Missing D: (Fig. 1E)

        Figure starting correctly: (Fig. 2A)
        Then B: (Fig. 2B)
        Skip to D: (Fig. 2D)
        """,
        [
            ("missing_panel_A", "1", None),
            ("missing_panel", "1", "A"),
            ("missing_panel", "1", "D"),
            ("missing_panel", "2", "C"),
        ],
        id="two_figures_comprehensive",
    ),
    pytest.param(
        """
        First (Fig. 1A).
        Second (Fig. 1B).
        Third (Fig. 1C).
        """,
        [],
        id="complete_sequence_no_violations",
    ),
    pytest.param(
        """
        Main figure (Figure 2A, 2B).
        Peak memory (Supplementary Figure 2C).
        """,
        [("missing_panel_A", "S2", None)],
        id="supplementary_panels_are_not_main_figure_panels",
    ),
    # Regression: "(Fig. 3A, 3B)" was split, so B was first recorded at the
    # later standalone "(Fig. 3B)", after C, and flagged out of order.
    pytest.param(
        """
        De novo motif analysis across region subgroups highlighted MADS box (MEF2 family)
        and C4 zinc-finger classes in primary WT samples and bZIP (ATF/AP-1) class in
        Tumoral samples (Fig. 3A, 3B), consistent with prior studies. We observed similar
        patterns in other pairwise combinations. Single-cell RNA-seq from JG cells supported
        candidate factors within motif families (e.g., Mef2d, Mafg; Fig. 3C). Interestingly,
        in the recruited group, the top motifs were a mix of the top motifs found in the
        WT and tumoral groups.

        Later in the document:
        We conducted de novo motif enrichment analyses for the core renin-specific regions.
        In the core renin-specific regions, the top enriched motifs were the MADS box class,
        bZip class, and C4 zinc finger class (Fig. 3A). For the other combination sets, we
        found notable differences in the top enriched TF motifs among the 3 groups (Fig. 3B).
        """,
        [],
        id="multi_panel_in_parentheses_then_repeated",
    ),
    # Regression: Figure 7A-7D on one line were sorted by line number only,
    # losing text order, and B was flagged as appearing before D.
    pytest.param(
        """(Figure 7A). To make it simpler to interpret results of the comparison function, we developed the Seqcol Comparison Interpretation Module (SCIM), which allows a user to paste the output of a comparison endpoint and get a human-friendly interpretation of the result (Figure 7B; https://refget.databio.org/scim). This module interprets the numbers of the comparison into a simpler, understandable observation about how related two sequence collections are. To extend this reference discovery, or identifying existing collections that are similar in some way to a user-provided query, we developed the Seqcol Comparison Overview Module (SCOM), which goes beyond the 1-to-1 query provided by the comparison API to a 1-vs-many comparison. Users with a query collection can send this to the server, which iteratively compares it to each of the human or mouse reference genomes assembled for the analysis in this paper, and aggregates the results (Figure 7C;  https://refget.databio.org/scom). The resulting summary figure describes similarity scores for the 4 key attributes, highlighting existing references that may be usable for the analysis, encouraging reuse (Figure 7D).""",
        [],
        id="all_panels_on_one_line",
    ),
]


@pytest.mark.parametrize("markdown, expected", PANEL_ORDER_CASES)
def test_validate_panel_order(dc, markdown, expected):
    refs = dc.extract_figure_references(markdown)
    violations = dc.validate_panel_order(refs)
    assert [(v["type"], v["figure"], v.get("missing_panel")) for v in violations] == expected


# ---------------------------------------------------------------------------
# generate_figure_analysis_report
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "markdown",
    ["", "This is text without any figure references.", "First (Fig. 1).\nSecond (Fig. 2)."],
    ids=["empty_markdown", "no_references", "all_correct"],
)
def test_report_empty_when_no_issues(dc, markdown):
    assert dc.generate_figure_analysis_report(markdown) == ""


@pytest.mark.parametrize(
    "markdown, expected",
    [
        pytest.param(
            "First (Fig. 2).\nSecond (Fig. 1).\nThird Figure 3 shows the data.",
            {("out_of_order", "1"), ("no_parentheses", "3")},
            id="out_of_order_and_unparenthesized",
        ),
        pytest.param(
            "Intro (Fig. 1C).\nMethods (Fig. 2).\nResults (Fig. 1A).\nDiscussion (Fig. 3B).",
            {("missing_panel", "1"), ("panel_out_of_order", "1"), ("missing_panel_A", "3")},
            id="panel_violations",
        ),
    ],
)
def test_check_issue_types(dc, markdown, expected):
    _, issues = dc.check(markdown)
    assert {(i.type, i.figure) for i in issues} == expected


# ---------------------------------------------------------------------------
# TestLabelFigureValidation: LaTeX label-based figure validation
# ---------------------------------------------------------------------------

LABEL_EXTRACTION_CASES = [
    pytest.param(
        r"""
        ![**\label{overview} Figure 1.** Overview diagram](fig/overview.svg)
        ![**\label{methods} Figure 2.** Methods schematic](fig/methods.svg)
        """,
        {"overview": "main", "methods": "main"},
        id="main_figures",
    ),
    pytest.param(
        r"""
        ![**\label{supp-data} Supplemental Figure 1.** Extra data](fig/supp1.svg)
        ![**\label{supp-methods} Supplemental Figure 2.** Methods details](fig/supp2.svg)
        """,
        {"supp-data": "supplemental", "supp-methods": "supplemental"},
        id="supplemental_figures",
    ),
]


@pytest.mark.parametrize("content, expected_types", LABEL_EXTRACTION_CASES)
def test_extract_figure_labels(dc, content, expected_types):
    labels = dc.extract_figure_labels(content)
    for label, fig_type in expected_types.items():
        assert label in labels
        assert labels[label][1] == fig_type


LABEL_ORDER_CASES = [
    pytest.param(
        r"""
        Main text:
        See Fig. \ref{suppfig1} and Fig. \ref{suppfig2}.

        # Supplement
        ![**\label{suppfig1} Supplemental Figure \ref{suppfig1}.**](fig1.svg)
        ![**\label{suppfig2} Supplemental Figure \ref{suppfig2}.**](fig2.svg)
        """,
        [],
        id="correct_order",
    ),
    pytest.param(
        r"""
        Main text:
        See Fig. \ref{suppfig2} for details.
        Also see Fig. \ref{suppfig1}.

        # Supplement
        ![**\label{suppfig1} Supplemental Figure \ref{suppfig1}.**](fig1.svg)
        ![**\label{suppfig2} Supplemental Figure \ref{suppfig2}.**](fig2.svg)
        """,
        [("label_out_of_order", "suppfig1", "suppfig2")],
        id="out_of_order",
    ),
    pytest.param(
        r"""
        Main text:
        See Fig. \ref{suppfig1} and Fig. \ref{suppfig3}.

        # Supplement
        ![**\label{suppfig1} Supplemental Figure \ref{suppfig1}.**](fig1.svg)
        ![**\label{suppfig2} Supplemental Figure \ref{suppfig2}.**](fig2.svg)
        ![**\label{suppfig3} Supplemental Figure \ref{suppfig3}.**](fig3.svg)
        """,
        [("missing_supplemental_label", "suppfig2", None)],
        id="gap",
    ),
]


@pytest.mark.parametrize("content, expected", LABEL_ORDER_CASES)
def test_label_figure_order(dc, content, expected):
    refs = dc.extract_figure_references(content)
    violations = dc.validate_figure_order(refs, content)
    assert [(v["type"], v["figure"], v.get("expected_after")) for v in violations] == expected


def test_mixed_numeric_and_label_references(dc):
    """A document using both numeric (Fig. 1, Fig. S1) and label-based
    (\\ref{overview}, \\ref{supp-data}) references for otherwise-consistent,
    in-order figures gets flagged only for the style mix, not spurious
    ordering/gap violations."""
    content = r"""
        Main text:
        See (Fig. 1) and Fig. \ref{overview}.
        Also (Fig. S1) and Fig. \ref{supp-data}.

        ![Figure 1](fig1.svg)
        ![**\label{overview} Figure 2.**](fig2.svg)

        # Supplement
        ![**\label{supp-data} Supplemental Figure \ref{supp-data}.**](supp1.svg)
        """

    refs = dc.extract_figure_references(content)
    violations = dc.validate_figure_order(refs, content)

    assert [v["type"] for v in violations] == ["mixed_reference_style"]


# ---------------------------------------------------------------------------
# check(): structured issues
# ---------------------------------------------------------------------------


def test_check_returns_structured_issues(dc):
    md = (
        "Intro (Figure 1).\n"
        "\n"
        "Later (Figure 3).\n"
        "\n"
        "More (Figure 4).\n"
        "\n"
        "Again (Figure 5).\n"
        "\n"
        "Also (Figure 6).\n"
        "\n"
        "And (Figure 7).\n"
        "\n"
        "And (Fig. 8).\n"
    )
    refs, issues = dc.check(md)
    assert [r.figure_num for r in refs] == ["1", "3", "4", "5", "6", "7", "8"]
    by_type = {i.type: i for i in issues}
    gap = by_type["missing_figure"]
    assert (gap.figure, gap.severity, gap.line) == ("2", "error", 3)
    prefix = by_type["prefix_inconsistency"]
    assert (prefix.severity, prefix.line) == ("warning", 13)
    assert prefix.data["dominant_prefix"] == "Figure"
    assert prefix.data["text"]


def test_check_without_references_is_empty(dc):
    assert dc.check("No figures here.") == ([], [])
