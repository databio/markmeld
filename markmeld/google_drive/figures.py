"""Figure conversion for fetched Google Docs: SVG, CSV and Google Sheet figures to PDF.

Works only from what :meth:`GoogleDriveProcessor.fetch_document` left in the
cache, so it never calls Google: SVG with inkscape, CSV and Sheets (exported
as CSV by the fetch) with weasyprint. A PDF figure needs no conversion.
"""

import logging
import os
import re
from pathlib import Path
from typing import Any

from ..exceptions import OfflineError
from ..figure_conversion import (
    compute_params_digest,
    convert_csv,
    convert_svg,
    outside_path,
    parse_figure_label,
    parse_figure_parameters,
    update_figure_paths,
)
from ..figure_conversion import extract_figure_paths as _base_extract_figure_paths
from ..table_citations import has_table_citations, inject_table_cites, table_keys

_LOGGER = logging.getLogger(__name__)


def figure_type(path: str) -> str:
    """'svg', 'csv', 'pdf', 'sheet' (a Google Sheets URL) or 'unknown'."""
    for kind in ("svg", "csv", "pdf"):
        if path.lower().endswith("." + kind):
            return kind
    return "sheet" if "docs.google.com/spreadsheets" in path else "unknown"


def sheet_id(url: str) -> str:
    """The file id in a Google Sheets URL."""
    return url.split("/d/")[1].split("/")[0] if "docs.google.com" in url else url


def converted_path(fig_path: str, kind: str) -> str:
    """Where a figure's PDF is, relative to the Doc's ``converted/``; also the path the Doc then names."""
    if kind == "sheet":
        return f"sheets/{sheet_id(fig_path)}.pdf"
    if kind in ("svg", "csv"):
        return os.path.splitext(fig_path)[0] + ".pdf"
    return fig_path


def extract_figure_paths(markdown_content: str) -> list[tuple[str, dict[str, Any]]]:
    """Extract all figure paths and their parameters from markdown content.

    The shared extractor, plus the Drive-specific forms: CSV ``{csv/...}``
    syntax and Google Sheets URLs.
    """
    figures = _base_extract_figure_paths(markdown_content)

    # CSV files with {csv/...} syntax. It has no alt-text, so legend/label are None.
    for match in re.finditer(r"\{(csv/[^}]+\.csv)\}", markdown_content):
        if not outside_path(match.group(1)):
            figures.append((match.group(1), {"legend": None, "label": None}))

    # Re-add Google Sheets URLs that the shared extractor filters out.
    # Group 1 captures alt-text (legend), group 2 path, group 3 params.
    inline_pattern = r"!\[((?:[^\[\]]|\[[^\]]*\])*)\]\(([^)]+)\)(\{[^}]*\})?"
    for match in re.finditer(inline_pattern, markdown_content):
        path = match.group(2)
        if "docs.google.com/spreadsheets" in path:
            alt = match.group(1) or ""
            params = parse_figure_parameters(match.group(3) or "")
            params["legend"] = alt.strip() or None
            params["label"] = parse_figure_label(alt)
            figures.append((path, params))

    # Remove duplicates, keeping the first
    unique: dict[str, dict[str, Any]] = {}
    for path, params in figures:
        unique.setdefault(path, params)
    return list(unique.items())


def table_cites(csv_path: Path) -> bool:
    """True if a table's CSV cites papers (``@key`` in a cell)."""
    try:
        return has_table_citations(csv_path.read_text(encoding="utf-8"))
    except OSError:
        return False


class FigureConverter:
    """Converts the figures of a fetched Doc to PDF and points the Doc's text at them.

    Attributes:
        cache_manager: CloudCacheManager holding the fetched Doc and its figures.
    """

    def __init__(self, cache_manager: Any) -> None:
        self.cache_manager = cache_manager

    def with_table_cites(self, doc_id: str, markdown: str) -> str:
        """A Doc's markdown with each citing table's keys added to its caption, hidden.

        Every reader of the Doc's text (the build, the citation group sources,
        the table numbers) goes through this, so a key cited only in a table is
        still numbered and in the bibliography. See markmeld.table_citations.
        """
        manifest = self.cache_manager.load_fetch_manifest(doc_id) or {}
        keys_by_path: dict[str, list[str]] = {}
        for fig_path, entry in manifest.get("figures", {}).items():
            if entry.get("status") != "ok" or figure_type(fig_path) not in ("csv", "sheet"):
                continue
            path = self.cache_manager.doc_dir(doc_id) / entry["source"]
            if path.exists():
                keys = table_keys(path.read_text(encoding="utf-8"))
                if keys:
                    keys_by_path[fig_path] = keys
        return inject_table_cites(markdown, keys_by_path)

    def convert_document(self, doc_id: str, cite_numbers: Any = None) -> dict[str, Any]:
        """Convert a fetched Doc's figures and rewrite its figure paths. No Drive calls.

        Converts what changed (a digest per figure skips the rest) and points
        each figure at its PDF.

        Args:
            doc_id: The Google Doc ID.
            cite_numbers: Callable returning ``{cite key: number}``; table cells
                that cite ``@key`` print these numbers (see markmeld.table_citations).

        Returns:
            ``{"document": <markdown>, "results": {"processed", "skipped",
            "failed", "mapping"}, "used_cite_numbers": {key: number}}``, the
            last holding every number a table printed.

        Raises:
            OfflineError: The Doc, or a figure it names, was never fetched.
        """
        _LOGGER.info(f"Converting figures for document: {doc_id}")
        manifest = self.cache_manager.load_fetch_manifest(doc_id)
        if manifest is None:
            raise OfflineError(f"Google Doc {doc_id} is not in the cache (it was never fetched)")
        doc_content = self.with_table_cites(doc_id, self.cache_manager.cached_doc_text(doc_id))
        fetched = manifest.get("figures", {})
        used: dict[str, int] = {}

        results = {"processed": [], "skipped": [], "failed": [], "mapping": {}}
        for fig_path, params in extract_figure_paths(doc_content):
            kind = figure_type(fig_path)
            if kind == "unknown":
                _LOGGER.info(f"  Skipping unknown file type: {fig_path}")
                continue
            entry = fetched.get(fig_path)
            if entry is None:
                raise OfflineError(f"Figure {fig_path} of Google Doc {doc_id} was never fetched")
            if entry.get("status") != "ok":
                missing = entry.get("status") == "missing"
                _LOGGER.error(
                    f"  Failed: {fig_path} ({'not found in Google Drive' if missing else 'fetch failed'})"
                )
                results["failed"].append(fig_path)
                continue
            source = self.cache_manager.doc_dir(doc_id) / entry["source"]
            if not source.exists():
                raise OfflineError(f"Figure {fig_path} is not in the cache")
            if kind == "pdf":
                results["processed"].append(fig_path)
                continue
            try:
                relative, skipped = self._convert_figure(
                    doc_id, fig_path, kind, source, entry.get("md5"), params, cite_numbers, used
                )
            except Exception as e:
                _LOGGER.error(f"  Error processing {fig_path}: {str(e)[:200]}")
                relative, skipped = None, False
            if relative:
                results["skipped" if skipped else "processed"].append(fig_path)
                results["mapping"][fig_path] = relative
            else:
                results["failed"].append(fig_path)

        updated = update_figure_paths(doc_content, results["mapping"])
        unreplaced = re.findall(r"!\[[^\]]*\]\(([^)]+\.svg)\)", updated)
        unexplained = [svg for svg in unreplaced if svg not in results["failed"]]
        if unexplained:
            _LOGGER.warning(f"SVG path(s) not replaced for unknown reasons: {unexplained[:5]}")
        _LOGGER.info(
            f"Figures of {doc_id}: {len(results['processed'])} processed, "
            f"{len(results['skipped'])} unchanged, {len(results['failed'])} failed"
        )
        if results["failed"]:
            _LOGGER.warning(f"These figures FAILED to convert to PDF: {results['failed']}")
        return {"document": updated, "results": results, "used_cite_numbers": used}

    def _convert_figure(
        self,
        doc_id: str,
        fig_path: str,
        kind: str,
        source: Path,
        md5: str | None,
        params: dict[str, Any],
        cite_numbers: Any,
        used: dict[str, int],
    ) -> tuple[str | None, bool]:
        """Convert one fetched SVG, CSV or Sheet to PDF, unless its digest shows the PDF is current.

        The digest is the source's md5, plus the table parameters for a table.
        A table that cites papers is always redrawn: its numbers change when
        the text does, not when the table does.

        Returns:
            (the PDF's path relative to ``converted/``, whether it was skipped),
            or (None, False) if the conversion failed.
        """
        relative = converted_path(fig_path, kind)
        output = self.cache_manager.get_cache_path(doc_id, "converted", relative)
        digest = md5 and (md5 if kind == "svg" else f"{md5}:{compute_params_digest(params)}")
        skipped = (
            bool(digest)
            and output.exists()
            and not (kind != "svg" and table_cites(source))
            and self.cache_manager.load_digest(doc_id, relative) == digest
        )
        if skipped:
            _LOGGER.info(f"  Cached: {fig_path} -> {relative}")
        else:
            if kind == "svg":
                ok = convert_svg(str(source), output)
            else:
                ok = convert_csv(
                    str(source), output, params, cite_numbers, used, drop_empty_rows=kind == "sheet"
                )
            if not ok:
                _LOGGER.warning(f"  PDF conversion failed for {fig_path} (from {source})")
                if kind != "sheet":
                    tool = "Inkscape" if kind == "svg" else "table_pdf_builder"
                    self.cache_manager.record_conversion(
                        doc_id, source.name, status="failed", error=f"{tool} conversion failed"
                    )
                return None, False
            if digest:
                self.cache_manager.save_digest(doc_id, relative, digest)
        if kind != "sheet":  # a Sheet is not in metadata.json
            self.cache_manager.record_conversion(
                doc_id, source.name, f"converted/{relative}", output.stat().st_size
            )
        return relative, skipped
