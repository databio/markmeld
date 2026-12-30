"""The bundled filters, templates and CSL files are found, and reach commands as variables."""

import os

from markmeld.resource_manager import ResourceManager, get_filter_path, list_filters


def test_every_filter_folder_resolves_to_its_lua_file():
    filters = list_filters()
    assert {"change-marker", "consistent-citations", "multi-refs", "unicode-symbols"} <= set(
        filters
    )
    for name in filters:
        path = get_filter_path(name)
        assert path.endswith(".lua") and os.path.exists(path)
    assert get_filter_path("nonexistent-filter") is None


def test_templates_csl_and_variables():
    rm = ResourceManager()
    assert {"generic", "letter", "manuscript"} <= set(rm.list_resources("template"))
    assert {"nature", "bioinformatics"} <= set(rm.list_resources("csl"))
    assert rm.get_resource_path("csl", "nope") is None
    assert rm.list_resources("invalid_type") == []

    variables = rm.get_all_resource_variables()
    assert variables["mm-template-generic"].endswith("generic.jinja")
    assert variables["mm-csl-nature"].endswith("nature.csl")
    assert variables["mm-filter-multi-refs"].endswith("multi-refs.lua")
    assert all(os.path.exists(p) for p in variables.values())
