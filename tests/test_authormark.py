"""Tests for the authormark author-block integration in markmeld.

The source-resolution and payload tests need no network client, so they always
run. The client tests drive the real `authormark_client` (fetch, cache, failure
handling) against HTTP mocked with respx; they are skipped when
authormark-client, httpx or respx is not installed.
"""

import copy
import os

import pytest
import yaml

from markmeld import authormark
from markmeld.authormark import apply_payload, resolve_authormark_source
from markmeld.const import AUTHORMARK_BASE_URL_ENV, AUTHORMARK_DEFAULT_BASE_URL, EXTRACT_TITLE_KEY
from markmeld.melder import MarkdownMelder

try:
    import authormark_client  # noqa: F401
    import httpx
    import respx

    HAS_CLIENT = True
except ImportError:
    HAS_CLIENT = False

needs_client = pytest.mark.skipif(not HAS_CLIENT, reason="needs authormark-client, httpx and respx")

TEMPLATE = os.path.join(os.path.dirname(__file__), "test_data", "authormark", "paper.jinja")
BASE_URL = "https://authormark.test"
SLUG = "abc123capslug"

# A markmeld-shaped author block, as the authormark service returns it.
CANNED_MARKMELD = {
    "title": "A Study of Authormark",
    "authors": [
        {
            "given": "Ada",
            "family": "Lovelace",
            "orcid": "0000-0001-0000-0001",
            "email": "ada@example.org",
            "corresponding": True,
            "affiliation_markers": [1],
        },
        {
            "given": "Charles",
            "family": "Babbage",
            "orcid": None,
            "email": None,
            "corresponding": False,
            "affiliation_markers": [2],
        },
    ],
    "affiliations": [
        {"marker": 1, "name": "Analytical Engine Lab", "ror_id": None, "address": None},
        {"marker": 2, "name": "Cambridge", "ror_id": None, "address": None},
    ],
    "author_contributions": "Ada Lovelace: Writing - original draft.",
    "byline_latex": r"\author{Ada Lovelace$^{1}$, Charles Babbage$^{2}$}",
}


def _make_config(tmp_path, **target):
    """A programmatic markmeld config with one authormark target, `manuscript`."""
    target = {
        "_workpath": str(tmp_path),
        "_defpath": str(tmp_path),
        "jinja_template": TEMPLATE,
        "authormark": SLUG,
        "command": None,
        **target,
    }
    return {
        "_cfg_file_path": str(tmp_path / "_markmeld.yaml"),
        "_cache_root": str(tmp_path),
        "authormark_base_url": BASE_URL,
        "targets": {"manuscript": target},
    }


# --------------------------------------------------------------------------- #
# resolve_authormark_source
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "value, cfg, env, expected",
    [
        ("xyz", {}, None, (AUTHORMARK_DEFAULT_BASE_URL, "xyz")),
        (
            "xyz",
            {"authormark_base_url": "https://cfg.example/"},
            None,
            ("https://cfg.example", "xyz"),
        ),
        ("xyz", {}, "https://env.example", ("https://env.example", "xyz")),
        (
            "xyz",
            {"authormark_base_url": "https://cfg.example"},
            "https://env.example",
            ("https://cfg.example", "xyz"),
        ),
        ("https://host.example/p/abc999.yaml", {}, None, ("https://host.example", "abc999")),
        ("https://host.example/p/abc999", {}, None, ("https://host.example", "abc999")),
    ],
)
def test_resolve_authormark_source(monkeypatch, value, cfg, env, expected):
    if env:
        monkeypatch.setenv(AUTHORMARK_BASE_URL_ENV, env)
    else:
        monkeypatch.delenv(AUTHORMARK_BASE_URL_ENV, raising=False)
    assert resolve_authormark_source(value, cfg) == expected


@pytest.mark.parametrize("value", ["", "https://host.example/notapaper"])
def test_resolve_authormark_source_rejects(value):
    with pytest.raises(ValueError):
        resolve_authormark_source(value, {})


# --------------------------------------------------------------------------- #
# Payload splitting: content keys vs. the reserved `metadata` block
# --------------------------------------------------------------------------- #


def test_payload_is_split_into_frontmatter_and_target_config():
    """Content keys become frontmatter overrides; `metadata` becomes target config."""
    meta = {"authormark": SLUG}
    apply_payload(meta, {**CANNED_MARKMELD, "metadata": {"extract_title": True}})

    overrides = meta["frontmatter_overrides"]
    assert overrides["title"] == CANNED_MARKMELD["title"]
    assert overrides["byline_latex"] == CANNED_MARKMELD["byline_latex"]
    assert [a["family"] for a in overrides["authors"]] == ["Lovelace", "Babbage"]
    assert "metadata" not in overrides
    assert meta["extract_title"] is True
    assert "authormark" not in meta


def test_local_target_config_wins_over_metadata():
    meta = {"extract_title": False}
    apply_payload(meta, {**CANNED_MARKMELD, "metadata": {"extract_title": True}})
    assert meta["extract_title"] is False


def test_disallowed_metadata_key_is_dropped(melder_log):
    """Security: a remote payload may set only AUTHORMARK_ALLOWED_META_KEYS."""
    bad = {"command": "rm -rf /", "prebuild": ["evil"], "postbuild": ["evil"]}
    meta = {}
    apply_payload(meta, {**CANNED_MARKMELD, "metadata": {**bad, "extract_title": True}})

    assert not bad.keys() & meta.keys()
    assert not bad.keys() & meta["frontmatter_overrides"].keys()
    assert meta["extract_title"] is True
    assert "command" in melder_log.text


def test_cached_payload_is_not_mutated():
    payload = {
        **CANNED_MARKMELD,
        "metadata": {"extract_title": True, "frontmatter": {"mark_changes": True}},
    }
    before = copy.deepcopy(payload)
    apply_payload({}, payload)
    assert payload == before


def test_metadata_absent_is_fine():
    meta = {}
    apply_payload(meta, dict(CANNED_MARKMELD))
    assert meta["frontmatter_overrides"]["title"] == CANNED_MARKMELD["title"]
    assert EXTRACT_TITLE_KEY not in meta


def test_authormark_title_renders_and_h1_is_stripped(tmp_path, monkeypatch):
    """End to end: authormark's title beats a local one and reaches pandoc
    frontmatter, and its `extract_title` strips the body H1."""
    payload = {**CANNED_MARKMELD, "metadata": {"extract_title": True}}
    monkeypatch.setattr(authormark, "load_payload", lambda *args, **kwargs: (SLUG, payload))
    cfg = _make_config(
        tmp_path,
        frontmatter={"title": "STALE TITLE"},
        data={"md_content": {"body": "# Body Heading Title\n\n## Introduction\n\nText.\n"}},
    )
    out = MarkdownMelder(cfg).build_target("manuscript", print_only=True).melded_output

    assert "title: A Study of Authormark" in out
    assert "STALE" not in out
    assert "# Body Heading Title" not in out
    assert "## Introduction" in out


# --------------------------------------------------------------------------- #
# The authormark client: fetch, cache, failure handling (HTTP mocked)
# --------------------------------------------------------------------------- #


def _probe(version):
    """A /p/<slug>/modified response for `version`."""
    body = {"slug": SLUG, "modified": "2026-06-18T00:00:00Z", "version": version, "state": "active"}
    return httpx.Response(200, json=body)


@pytest.fixture
def routes():
    """Serve SLUG's /modified probe (version 1) and its .yaml payload; yield both routes."""
    with respx.mock(assert_all_called=False) as mock:
        probe = mock.get(f"{BASE_URL}/p/{SLUG}/modified").mock(return_value=_probe(1))
        payload = mock.get(f"{BASE_URL}/p/{SLUG}.yaml").mock(
            return_value=httpx.Response(200, text=yaml.safe_dump(CANNED_MARKMELD))
        )
        yield probe, payload


def _build(cfg, **kwargs):
    return MarkdownMelder(cfg).build_target("manuscript", print_only=True, **kwargs)


@needs_client
@pytest.mark.parametrize("at_root", [False, True], ids=["target", "root"])
def test_fetch_injects_author_block(tmp_path, routes, at_root):
    cfg = _make_config(tmp_path)
    if at_root:
        cfg["authormark"] = cfg["targets"]["manuscript"].pop("authormark")
    mi = _build(cfg).melded_input

    assert mi["title"] == CANNED_MARKMELD["title"]
    assert mi["byline_latex"] == CANNED_MARKMELD["byline_latex"]
    assert [a["family"] for a in mi["authors"]] == ["Lovelace", "Babbage"]
    assert [a["marker"] for a in mi["affiliations"]] == [1, 2]


@needs_client
@pytest.mark.parametrize(
    "version, force_refresh, downloads",
    [(1, False, 1), (2, False, 2), (1, True, 2)],
    ids=["unchanged-uses-cache", "new-version-refetches", "force-refresh-refetches"],
)
def test_second_build_cache(tmp_path, routes, version, force_refresh, downloads):
    probe, payload = routes
    cfg = _make_config(tmp_path)
    _build(cfg)
    probe.mock(return_value=_probe(version))
    _build(cfg, force_refresh=force_refresh)
    assert payload.call_count == downloads


@needs_client
def test_unreachable_with_cache_falls_back(tmp_path, routes):
    probe, _ = routes
    cfg = _make_config(tmp_path)
    _build(cfg)
    probe.mock(side_effect=httpx.ConnectError("boom"))
    assert _build(cfg).melded_input["title"] == CANNED_MARKMELD["title"]


@needs_client
@pytest.mark.parametrize("unreachable", [False, True], ids=["404", "unreachable"])
def test_failure_without_cache_returns_none(tmp_path, routes, unreachable):
    for route in routes:
        if unreachable:
            route.mock(side_effect=httpx.ConnectError("boom"))
        else:
            route.mock(return_value=httpx.Response(404, text="not found"))
    assert _build(_make_config(tmp_path)) is None


@needs_client
def test_empty_slug_returns_none(tmp_path):
    assert _build(_make_config(tmp_path, authormark="")) is None
