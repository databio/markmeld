"""Content from someone else cannot reach Python, local files or refused URLs.

On a shared server a Jinja template, or a co-author's text rendered a second
time, can come from someone else; so can a table config, or a URL in a config.
"""

import pytest
from jinja2.exceptions import SecurityError

from markmeld import MarkdownMelder
from markmeld.exceptions import FetchError
from markmeld.figure_conversion import _table_url_fetcher
from markmeld.melder import make_template
from markmeld.utilities import read_url


def test_templates_render_normally_with_markmeld_filters():
    tpl = make_template(
        "{{ title }}: {% for x in items %}{{ x|upper }} {% endfor %}{{ refs|extract_refs }}"
    )
    out = tpl.render(title="T", items=["a", "b"], refs="see @smith2020")
    assert out.startswith("T: A B ")
    assert "smith2020" in out
    assert tpl.source.startswith("{{ title }}")


@pytest.mark.parametrize(
    "attack",
    [
        "{{ ''.__class__.__mro__[1].__subclasses__() }}",
        "{{ cycler.__init__.__globals__.os.popen('id').read() }}",
        "{{ self.__init__.__globals__ }}",
    ],
)
def test_templates_cannot_reach_python(attack):
    with pytest.raises(SecurityError):
        make_template(attack).render()


def test_table_pdfs_refuse_file_and_network_urls():
    pytest.importorskip("weasyprint")
    fetcher = _table_url_fetcher()
    for url in ("file:///etc/passwd", "http://169.254.169.254/latest", "https://example.com/x.css"):
        with pytest.raises(ValueError, match="disallowed protocol"):
            fetcher.fetch(url)
    assert fetcher.fetch("data:text/plain,hello").read() == b"hello"


def _no_network(*args, **kwargs):
    raise AssertionError(f"a refused URL was requested: {args}")


def test_fetch_target_never_requests_a_url_the_guard_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr("requests.get", _no_network)
    data = {"md_files": {"x": "http://127.0.0.1/x"}}
    cfg = {
        "_cfg_file_path": str(tmp_path / "_markmeld.yaml"),
        "_cache_root": str(tmp_path / "cache"),
        "targets": {"t": {"command": None, "_workpath": str(tmp_path), "data": data}},
    }

    def guard(url):
        raise ValueError("not a public address")

    with pytest.raises(FetchError, match="Refused URL http://127.0.0.1/x: not a public address"):
        MarkdownMelder(cfg, url_guard=guard).fetch_target("t")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/x"])
def test_only_http_and_https_urls_are_read(url, monkeypatch):
    monkeypatch.setattr("requests.get", _no_network)
    with pytest.raises(FetchError, match="only http and https"):
        read_url(url)
