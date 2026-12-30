"""Tests for local figure conversion (markmeld.figure_conversion)."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from markmeld.figure_conversion import (
    _compute_file_md5,
    _save_digest,
    convert_svg,
    extract_figure_paths,
    parse_figure_label,
    parse_figure_parameters,
    process_local_figures,
    update_figure_paths,
)


class TestExtractFigurePaths:
    def test_basic_svg(self):
        md = "![diagram](fig/overview.svg)"
        result = extract_figure_paths(md)
        # Plain inline image: legend is the alt-text, label is None.
        assert result == [("fig/overview.svg", {"legend": "diagram", "label": None})]

    def test_multiple_figures(self):
        md = "![a](fig/a.svg)\n![b](fig/b.png)\n![c](fig/c.svg)"
        result = extract_figure_paths(md)
        assert len(result) == 3
        assert result[0][0] == "fig/a.svg"
        assert result[1][0] == "fig/b.png"
        assert result[2][0] == "fig/c.svg"

    def test_with_parameters(self):
        md = "![diagram](fig/overview.svg){width=174mm}"
        result = extract_figure_paths(md)
        assert result[0][0] == "fig/overview.svg"
        assert result[0][1] == {"width": "174mm", "legend": "diagram", "label": None}

    def test_filters_urls(self):
        md = "![ext](https://example.com/img.svg)\n![local](fig/local.svg)"
        result = extract_figure_paths(md)
        assert len(result) == 1
        assert result[0][0] == "fig/local.svg"

    def test_deduplicates(self):
        md = "![a](fig/x.svg)\n![b](fig/x.svg)"
        result = extract_figure_paths(md)
        assert len(result) == 1

    def test_reference_style(self):
        md = "[fig1]: fig/diagram.svg"
        result = extract_figure_paths(md)
        # Reference-style images have no alt-text: legend and label are None.
        assert result == [("fig/diagram.svg", {"legend": None, "label": None})]

    def test_legend_and_label(self):
        md = "![\\label{tss} Fig: **TSS enrichment**. A) ... B) ...](fig/tss.pdf){width=174mm}"
        result = extract_figure_paths(md)
        assert result[0][0] == "fig/tss.pdf"
        params = result[0][1]
        assert params["legend"] == "\\label{tss} Fig: **TSS enrichment**. A) ... B) ..."
        assert params["label"] == "tss"
        assert params["width"] == "174mm"

    def test_plain_image_has_no_label(self):
        md = "![just a caption](fig/plain.svg)"
        params = extract_figure_paths(md)[0][1]
        assert params["legend"] == "just a caption"
        assert params["label"] is None

    def test_empty_alt_text(self):
        md = "![](fig/blank.svg)"
        params = extract_figure_paths(md)[0][1]
        assert params["legend"] is None
        assert params["label"] is None


class TestParseFigureLabel:
    def test_extracts_label(self):
        assert parse_figure_label("\\label{tss} Fig: caption") == "tss"

    def test_no_label(self):
        assert parse_figure_label("Fig: caption with no label") is None

    def test_empty(self):
        assert parse_figure_label("") is None
        assert parse_figure_label(None) is None


class TestParseFigureParameters:
    def test_empty(self):
        assert parse_figure_parameters("") == {}

    def test_simple(self):
        assert parse_figure_parameters("{width=174mm}") == {"width": "174mm"}

    def test_quoted(self):
        assert parse_figure_parameters('{col-widths="20,5,8"}') == {"col-widths": "20,5,8"}

    def test_multiple(self):
        result = parse_figure_parameters("{width=174mm font-size=6pt}")
        assert result == {"width": "174mm", "font-size": "6pt"}


class TestUpdateFigurePaths:
    def test_basic_replacement(self):
        md = "![diagram](fig/overview.svg)"
        result = update_figure_paths(md, {"fig/overview.svg": "/cache/fig/overview.pdf"})
        assert "](/cache/fig/overview.pdf)" in result

    def test_preserves_parameters(self):
        md = "![diagram](fig/overview.svg){width=174mm}"
        result = update_figure_paths(md, {"fig/overview.svg": "/cache/fig/overview.pdf"})
        assert "](/cache/fig/overview.pdf){width=174mm}" in result

    def test_no_mapping_leaves_unchanged(self):
        md = "![diagram](fig/overview.svg)"
        result = update_figure_paths(md, {"fig/other.svg": "/cache/fig/other.pdf"})
        assert result == md

    def test_several_figures_with_and_without_parameters(self):
        md = "![A](a.svg){width=10} and ![B](b.jpg) and ![C](c.svg){}"
        mapping = {"a.svg": "a.pdf", "b.jpg": "b.pdf", "c.svg": "c.pdf"}
        result = update_figure_paths(md, mapping)
        assert result == "![A](a.pdf){width=10} and ![B](b.pdf) and ![C](c.pdf){}"

    def test_reference_style(self):
        md = "[fig1]: fig/diagram.svg"
        result = update_figure_paths(md, {"fig/diagram.svg": "/cache/fig/diagram.pdf"})
        assert "[fig1]: /cache/fig/diagram.pdf" in result


class TestConvertSvg:
    def test_missing_inkscape(self, tmp_path):
        svg_file = tmp_path / "test.svg"
        svg_file.write_text("<svg></svg>")
        output = tmp_path / "test.pdf"
        with patch("markmeld.figure_conversion.INKSCAPE_COMMAND", "/nonexistent/inkscape"):
            result = convert_svg(str(svg_file), output)
        assert result is False

    def test_successful_conversion(self, tmp_path):
        svg_file = tmp_path / "test.svg"
        svg_file.write_text("<svg></svg>")
        output = tmp_path / "out" / "test.pdf"

        mock_result = MagicMock()
        mock_result.returncode = 0

        def fake_inkscape(cmd, **kwargs):
            # Simulate inkscape writing to its --export-filename (a temp path)
            export = next(a for a in cmd if a.startswith("--export-filename="))
            Path(export.split("=", 1)[1]).write_text("fake pdf")
            return mock_result

        with patch("markmeld.figure_conversion.subprocess.run", side_effect=fake_inkscape):
            result = convert_svg(str(svg_file), output)

        assert result is True
        # The temp file was swapped into the final path, leaving nothing behind
        assert output.read_text() == "fake pdf"
        assert list(output.parent.iterdir()) == [output]


class TestProcessLocalFigures:
    def test_no_svgs_passthrough(self):
        md = "![photo](fig/photo.png)"
        result = process_local_figures(md, "/some/path", Path("/tmp/cache"))
        assert result == md

    def test_missing_svg_warns(self, tmp_path):
        md = "![diagram](fig/missing.svg)"
        result = process_local_figures(md, str(tmp_path), tmp_path)
        # Should return unchanged since file doesn't exist
        assert result == md

    def test_rewrites_svg_to_pdf(self, tmp_path):
        # Create a fake SVG file
        fig_dir = tmp_path / "fig"
        fig_dir.mkdir()
        svg_file = fig_dir / "diagram.svg"
        svg_file.write_text("<svg></svg>")

        md = "![diagram](fig/diagram.svg)"

        mock_result = MagicMock()
        mock_result.returncode = 0

        def fake_run(cmd, **kwargs):
            # Simulate inkscape creating the PDF
            for i, arg in enumerate(cmd):
                if arg.startswith("--export-filename="):
                    pdf_path = Path(arg.split("=", 1)[1])
                    pdf_path.parent.mkdir(parents=True, exist_ok=True)
                    pdf_path.write_text("fake pdf")
            return mock_result

        with patch("markmeld.figure_conversion.subprocess.run", side_effect=fake_run):
            result = process_local_figures(md, str(tmp_path), tmp_path)

        assert "fig/diagram.svg" not in result
        assert "diagram.pdf" in result

    def test_caching_skips_reconversion(self, tmp_path):
        # Create a fake SVG file
        fig_dir = tmp_path / "fig"
        fig_dir.mkdir()
        svg_file = fig_dir / "diagram.svg"
        svg_file.write_text("<svg></svg>")

        # Pre-populate cache
        converted_dir = tmp_path / ".cache" / "local" / "converted"
        pdf_path = converted_dir / "fig" / "diagram.pdf"
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        pdf_path.write_text("cached pdf")

        digest_dir = tmp_path / ".cache" / "local" / "digest"
        digest_path = digest_dir / "fig" / "diagram.svg.md5"
        current_md5 = _compute_file_md5(str(svg_file))
        _save_digest(digest_path, current_md5)

        md = "![diagram](fig/diagram.svg)"

        with patch("markmeld.figure_conversion.convert_svg") as mock_convert:
            result = process_local_figures(md, str(tmp_path), tmp_path)

        # Should NOT have called convert_svg since cache is valid
        mock_convert.assert_not_called()
        assert "diagram.pdf" in result

    @pytest.mark.parametrize("fig", ["../outside.csv", "ABS"])
    def test_paths_outside_the_project_are_left_alone(self, tmp_path, fig):
        """A figure path could read or write outside the project and its cache."""
        (tmp_path / "outside.csv").write_text("a,b\n1,2\n")
        project = tmp_path / "project"
        project.mkdir()
        fig = str(tmp_path / "outside.csv") if fig == "ABS" else fig
        md = f"![table]({fig})"
        with patch("markmeld.figure_conversion.convert_csv") as convert:
            assert process_local_figures(md, str(project), project) == md
        convert.assert_not_called()
        assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == ["outside.csv"]


def test_local_csv_figure_converts_in_a_build_from_a_config_file(tmp_path):
    """Figures resolve against the folder of the config file, not the file itself."""
    pytest.importorskip("pandas")
    pytest.importorskip("weasyprint")
    from markmeld import MarkdownMelder, load_config_file

    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "data.csv").write_text("a,b\n1,2\n")
    (tmp_path / "doc.md").write_text("![My table](sub/data.csv)\n")
    (tmp_path / "_markmeld.yaml").write_text(
        "targets:\n  t:\n    output_file: out.md\n    command: cat > {output_file}\n"
        "    data:\n      md_files:\n        content: doc.md\n"
    )
    cfg = load_config_file(str(tmp_path / "_markmeld.yaml"))
    MarkdownMelder(cfg).build_target("t")
    out = (tmp_path / "out.md").read_text()
    assert "sub/data.pdf" in out and Path(out.split("(")[1].split(")")[0]).exists()
