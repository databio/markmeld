"""The ``authormark:`` key: a paper's author block from the authormark service.

``load_payload`` gets the block (from the service, or the cache under
``<cache_root>/authormark/``) and ``apply_payload`` puts it into a target. The
``authormark-client`` package is imported only when the key is used.
"""

import logging
import os
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from ubiquerg import is_url

from .const import (
    AUTHORMARK_ALLOWED_META_KEYS,
    AUTHORMARK_BASE_URL_ENV,
    AUTHORMARK_BASE_URL_KEY,
    AUTHORMARK_DEFAULT_BASE_URL,
    AUTHORMARK_KEY,
)
from .exceptions import FetchError, OfflineError
from .utilities import check_url

_LOGGER = logging.getLogger(__name__)


def resolve_authormark_source(
    slug_or_url: str, cfg: dict[str, Any] | None = None
) -> tuple[str, str]:
    """Split an ``authormark:`` value into ``(base_url, slug)``.

    A capability URL (``https://<host>/p/<slug>``, maybe with ``.yaml`` or
    another extension) gives both. A bare slug takes its base URL from
    ``authormark_base_url`` in ``cfg``, else the ``MM_AUTHORMARK_BASE_URL``
    environment variable, else the deployed default. ``base_url`` never ends
    in a slash.

    Raises:
        ValueError: The value is empty, or is a URL with no ``/p/<slug>``.
    """
    value = str(slug_or_url or "").strip()
    if not value:
        raise ValueError("authormark key present but empty.")
    if not is_url(value):
        base_url = (
            (cfg or {}).get(AUTHORMARK_BASE_URL_KEY)
            or os.environ.get(AUTHORMARK_BASE_URL_ENV)
            or AUTHORMARK_DEFAULT_BASE_URL
        )
        return base_url.rstrip("/"), value
    parts = urlsplit(value)
    prefix, marker, tail = parts.path.rstrip("/").partition("/p/")
    slug = tail.split("/")[0].split(".", 1)[0]
    if not marker or not slug:
        raise ValueError(
            f"authormark URL does not look like a capability URL (expected '/p/<slug>'): {value}"
        )
    return f"{parts.scheme}://{parts.netloc}{prefix}".rstrip("/"), slug


def load_payload(
    meta: dict[str, Any],
    cfg: dict[str, Any],
    cache_root: str,
    offline: bool = False,
    force_refresh: bool = False,
    url_guard: Callable[[str], None] | None = None,
) -> tuple[str, dict]:
    """Get the author block named by the ``authormark:`` key; return ``(slug, payload)``.

    The key is read from the target ``meta``, else
    the root ``cfg``. Online, the client's cache is checked against the cheap
    ``/modified`` endpoint (``force_refresh`` skips it), and a cached block is
    used with a warning when the service is unreachable. Offline, only the
    cache is read. Online, the base URL goes through
    :func:`~markmeld.utilities.check_url` (with ``url_guard``) first.

    Raises:
        FetchError: authormark-client is not installed, the key is invalid,
            the base URL is refused, or the block could not be fetched and
            is not cached.
        OfflineError: offline, and the block was never fetched.
    """
    try:
        from authormark_client import AuthormarkClient, DirCache, make_key
    except ImportError as e:
        raise FetchError(
            "authormark key is set but the 'authormark-client' package is "
            f"not installed: {e}. Install it with `pip install authormark-client`."
        ) from e
    try:
        base_url, slug = resolve_authormark_source(
            meta.get(AUTHORMARK_KEY, cfg.get(AUTHORMARK_KEY)), cfg
        )
    except ValueError as e:
        raise FetchError(f"Invalid authormark configuration: {e}") from e

    cache = DirCache(os.path.join(cache_root, "authormark"))
    if offline:
        entry = cache.get(make_key(base_url, slug))
        if entry is None:
            raise OfflineError(
                f"authormark author block for '{slug}' is not in the cache (it was never fetched)"
            )
        payload = entry.data
    else:
        check_url(base_url, url_guard)
        client = AuthormarkClient(base_url=base_url, cache=cache)
        try:
            payload = client.get_markmeld_data(slug, use_cache=not force_refresh)
        except Exception as e:
            cached = cache.get(make_key(base_url, slug))
            if cached is None:
                raise FetchError(
                    f"authormark unreachable for slug '{slug}' at {base_url} "
                    f"and no cache is available: {e}"
                ) from e
            _LOGGER.warning(
                f"authormark unreachable for slug '{slug}' at {base_url} "
                f"({e}); falling back to cached author block."
            )
            payload = cached.data
        finally:
            client.close()

    if not isinstance(payload, dict) or not payload:
        raise FetchError(f"authormark returned no usable author data for slug '{slug}'.")
    return slug, payload


def apply_payload(meta: dict[str, Any], payload: dict) -> None:
    """Put an authormark payload into a target's ``meta``.

    - Content keys (``authors``, ``affiliations``, ``title``, ...) go into
      ``frontmatter_overrides``, precedence level 5 (highest), so authormark
      beats any inline author block and ``title`` reaches pandoc metadata.
      Pandoc-style ``author`` and ``institutions`` are built from ``authors``
      and ``affiliations`` unless the payload has them.
    - The reserved ``metadata`` key: its ``frontmatter`` sub-key adds
      overrides not already set; its other keys are set on ``meta`` only when
      they are in ``AUTHORMARK_ALLOWED_META_KEYS`` and the target does not set
      them already (local config wins). The whitelist is a security boundary:
      ``meta`` holds ``command``/``prebuild``/``postbuild``, which markmeld runs.

    ``payload`` is not changed: it may be a cache entry shared across targets.
    """
    content = dict(payload)
    metadata = dict(content.pop("metadata", None) or {})

    overrides = meta.setdefault("frontmatter_overrides", {})
    overrides.update(content)

    # Pandoc-standard keys, so LaTeX templates that iterate $for(author)$ with
    # .name/.affiliation/.correspondence work without modification.
    if "authors" in content and "author" not in content:
        pandoc_authors = []
        for a in content["authors"]:
            entry = {
                "name": f"{a.get('given', '')} {a.get('family', '')}".strip(),
                "affiliation": ",".join(str(m) for m in a.get("affiliation_markers", [])),
            }
            if a.get("corresponding") and a.get("email"):
                entry["correspondence"] = a["email"]
            if a.get("orcid"):
                entry["orcid"] = a["orcid"]
            pandoc_authors.append(entry)
        overrides["author"] = pandoc_authors
    if "affiliations" in content and "institutions" not in content:
        overrides["institutions"] = [
            {"key": aff["marker"], "name": aff["name"]} for aff in content["affiliations"]
        ]

    frontmatter = metadata.pop("frontmatter", None)
    if isinstance(frontmatter, dict):
        for k, v in frontmatter.items():
            overrides.setdefault(k, v)
    for k, v in metadata.items():
        if k not in AUTHORMARK_ALLOWED_META_KEYS:
            _LOGGER.warning(
                f"authormark metadata key '{k}' is not an allowed target-config key; ignoring."
            )
        elif k not in meta:  # explicit local config always wins
            meta[k] = v

    # So meld_inputs/process_data does not meet them again.
    meta.pop(AUTHORMARK_KEY, None)
