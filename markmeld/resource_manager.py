"""Resources that ship inside the markmeld package: Lua filters, Jinja templates and CSL files.

Each is available to command templates as a variable: ``{mm-filter-<name>}``,
``{mm-template-<name>}`` and ``{mm-csl-<name>}``.
"""

from functools import cache
from pathlib import Path

_BASE = Path(__file__).parent


class ResourceManager:
    """Finds the filters, templates and CSL files bundled with markmeld.

    A filter is a folder under ``filters/`` holding one ``.lua`` file; a
    template is ``templates/<name>.jinja``; a CSL style is ``csl/<name>.csl``.
    """

    def __init__(self) -> None:
        self._resources: dict[str, dict[str, str]] = {
            "filter": {
                d.name: str(lua)
                for d in sorted((_BASE / "filters").iterdir())
                if d.is_dir()
                for lua in sorted(d.glob("*.lua"))[:1]
            },
            "template": {p.stem: str(p) for p in sorted((_BASE / "templates").glob("*.jinja"))},
            "csl": {p.stem: str(p) for p in sorted((_BASE / "csl").glob("*.csl"))},
        }

    def list_resources(self, resource_type: str) -> list[str]:
        """Sorted names of the resources of one type ("filter", "template" or "csl")."""
        return sorted(self._resources.get(resource_type, {}))

    def get_resource_path(self, resource_type: str, resource_name: str) -> str | None:
        """Absolute path to one resource, or None if there is no such resource."""
        return self._resources.get(resource_type, {}).get(resource_name)

    def get_all_resource_variables(self) -> dict[str, str]:
        """Every resource as a command variable: ``mm-<type>-<name>`` -> absolute path."""
        return {
            f"mm-{kind}-{name}": path
            for kind, items in self._resources.items()
            for name, path in items.items()
        }


@cache
def _manager() -> ResourceManager:
    """The bundled resources do not change while markmeld runs, so find them once."""
    return ResourceManager()


def list_filters() -> list[str]:
    """Names of the bundled Lua filters."""
    return _manager().list_resources("filter")


def get_filter_path(filter_name: str) -> str | None:
    """Absolute path to a bundled Lua filter, or None."""
    return _manager().get_resource_path("filter", filter_name)


def inject_resource_variables(target_dict: dict) -> dict:
    """Add every ``mm-<type>-<name>`` resource variable to ``target_dict`` and return it."""
    target_dict.update(_manager().get_all_resource_variables())
    return target_dict
