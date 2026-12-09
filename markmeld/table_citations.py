"""Citation numbers inside CSV and Google Sheet tables.

A table drawn from a CSV or a Sheet is a picture made before pandoc runs, so
pandoc never sees its cells. A cell may still cite papers: write the keys as in
markdown, ``@key`` or ``@key1; @key2``. When the table is drawn, each key
becomes the number citeproc gives it in the document, so a numbered style
(e.g. nature) prints the same number in the table as in the text.

Numbers follow the rule of the consistent-citations filter: keys are numbered
in order of first appearance across the target's citation group sources (or
the target's own documents). So that every table key is numbered and listed
in the bibliography, markmeld adds the table's keys to its caption as a hidden
span, ``[@key1; @key2]{.hidden-cites}`` (:func:`inject_table_cites`), wherever
it reads the Doc's text; consistent-citations numbers the span with the rest,
then removes it from the output.

To be sure the table shows the numbers pandoc used, consistent-citations writes
the number citeproc gave each key (``citation_numbers_out`` metadata), and
markmeld fails the build if any table number differs
(:func:`check_cite_numbers`).
"""

import json
import re
import subprocess
from collections.abc import Callable, Iterable
from logging import getLogger
from typing import Any

from .const import PKG_NAME

_LOGGER = getLogger(PKG_NAME)

# A pandoc citation key: starts with a letter, digit or _, may contain internal
# punctuation, but never ends with it ("@key." ends a sentence).
CITE_KEY_RE = re.compile(r"(?<![\w@])@([\w][\w:.#$%&\-+?<>~/]*[\w])|(?<![\w@])@(\w)")
UNKNOWN = "?"


def _keys_in(text: str) -> list[str]:
    return [a or b for a, b in CITE_KEY_RE.findall(text)]


def has_table_citations(text: str) -> bool:
    """True if a CSV text contains at least one ``@key`` citation."""
    return bool(CITE_KEY_RE.search(text))


def table_keys(text: str) -> list[str]:
    """The keys a table's CSV text cites, in reading order, without repeats."""
    return list(dict.fromkeys(_keys_in(text)))


HIDDEN_CLASS = "hidden-cites"
# A markdown image, allowing one level of brackets in the alt text (as
# markmeld's figure extractor does): ![alt](path)
_FIGURE_RE = re.compile(r"(!\[)((?:[^\[\]]|\[[^\]]*\])*)(\]\()([^)]+)(\))")


def inject_table_cites(markdown: str, keys_by_path: dict[str, list[str]]) -> str:
    """Add each table's keys to the end of its caption as a hidden citation span.

    ``keys_by_path`` maps a figure path, as written in the markdown, to the keys
    its table cites. Tables not in the map, and captions that already hold the
    same span, are left alone.
    """
    if not keys_by_path:
        return markdown

    def add(m: re.Match) -> str:
        keys = keys_by_path.get(m.group(4))
        if not keys:
            return m.group(0)
        span = "[" + "; ".join(f"@{k}" for k in keys) + "]{." + HIDDEN_CLASS + "}"
        alt = m.group(2)
        if span in alt:
            return m.group(0)
        alt = f"{alt.rstrip()} {span}" if alt.strip() else span
        return f"{m.group(1)}{alt}{m.group(3)}{m.group(4)}{m.group(5)}"

    return _FIGURE_RE.sub(add, markdown)


def check_cite_numbers(
    table_numbers: dict[str, int], pandoc_numbers: dict[str, int]
) -> dict[str, tuple[int, int | None]]:
    """Keys whose table number differs from pandoc's: ``{key: (table, pandoc)}``."""
    return {
        k: (n, pandoc_numbers.get(k))
        for k, n in sorted(table_numbers.items())
        if pandoc_numbers.get(k) != n
    }


def _walk_cites(node: Any, out: list[str], seen: set[str]) -> None:
    """Collect Cite ids from a pandoc JSON AST in document order."""
    if isinstance(node, dict):
        if node.get("t") == "Cite":
            for citation in node["c"][0]:
                key = citation["citationId"]
                if key not in seen:
                    seen.add(key)
                    out.append(key)
            return
        for value in node.values():
            _walk_cites(value, out, seen)
    elif isinstance(node, list):
        for item in node:
            _walk_cites(item, out, seen)


def cite_order(markdown: str) -> list[str]:
    """Citation keys of one markdown text, in order of first appearance."""
    result = subprocess.run(
        ["pandoc", "-f", "markdown", "-t", "json"],
        input=markdown,
        capture_output=True,
        text=True,
        check=True,
    )
    keys: list[str] = []
    _walk_cites(json.loads(result.stdout)["blocks"], keys, set())
    return keys


def citation_numbers(texts: Iterable[str]) -> dict[str, int]:
    """Number every key across texts by first appearance, as consistent-citations does."""
    numbers: dict[str, int] = {}
    for text in texts:
        for key in cite_order(text):
            if key not in numbers:
                numbers[key] = len(numbers) + 1
    return numbers


def format_numbers(numbers: list[int]) -> str:
    """Sorted, comma-separated numbers; three or more in a row become a range (5–7)."""
    nums = sorted(set(numbers))
    parts: list[str] = []
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        if j - i >= 2:
            parts.append(f"{nums[i]}–{nums[j]}")
        else:
            parts.extend(str(n) for n in nums[i : j + 1])
        i = j + 1
    return ", ".join(parts)


def resolve_cell(cell: str, numbers: dict[str, int]) -> tuple[str, list[str]]:
    """Replace the citations in one cell with their numbers.

    A cell that holds only citations ("@a; @b") becomes one number list ("3, 7").
    Otherwise each ``@key`` is replaced in place. Unknown keys print as "?".

    Returns:
        The new cell text and the keys that have no number.
    """
    keys = _keys_in(cell)
    if not keys:
        return cell, []
    missing = [k for k in keys if k not in numbers]
    rest = CITE_KEY_RE.sub("", cell)
    if not re.sub(r"[\s;,]", "", rest):
        known = [numbers[k] for k in keys if k in numbers]
        text = format_numbers(known)
        if missing:
            text = ", ".join(t for t in (text, UNKNOWN) if t)
        return text, missing

    def one(m: re.Match) -> str:
        key = m.group(1) or m.group(2)
        return str(numbers[key]) if key in numbers else UNKNOWN

    return CITE_KEY_RE.sub(one, cell), missing


def apply_table_citations(
    df: Any,
    numbers_provider: Callable[[], dict[str, int] | None] | None,
    label: str = "",
    used: dict[str, int] | None = None,
) -> Any:
    """Return a copy of a pandas DataFrame with cell citations replaced by numbers.

    ``numbers_provider`` is called only when some cell cites a key, so tables
    without citations cost nothing. If it is missing or returns None, the table
    is left as it is. ``used``, if given, receives ``{key: number}`` for every
    key the table printed, for :func:`check_cite_numbers`.
    """
    cells = [c for c in df.astype(str).to_numpy().ravel() if "@" in c]
    if not any(_keys_in(c) for c in cells):
        return df
    numbers = numbers_provider() if numbers_provider else None
    if numbers is None:
        _LOGGER.warning(f"  Table {label} cites papers, but no citation numbers are available")
        return df
    out = df.copy()
    missing: list[str] = []
    for col in out.columns:

        def fix(value: Any) -> Any:
            if not isinstance(value, str):
                return value
            text, miss = resolve_cell(value, numbers)
            missing.extend(miss)
            if used is not None:
                used.update({k: numbers[k] for k in _keys_in(value) if k in numbers})
            return text

        out[col] = out[col].map(fix)
    if missing:
        _LOGGER.error(
            f"  Table {label} cites keys that no document cites, printed as '{UNKNOWN}': "
            f"{', '.join(dict.fromkeys(missing))}. Cite them in the text or in the caption "
            "as [@key]{.hidden-cites}."
        )
    return out
