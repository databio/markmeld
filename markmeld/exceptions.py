"""Custom exceptions for the markmeld package."""


class TargetError(Exception):
    """Raised when there is a problem with a build target."""

    pass


class ConfigError(Exception):
    """Raised when there is a problem with the configuration file."""

    pass


class BibliographyFetchError(Exception):
    """Raised when a target's Drive bibliography is not in its Drive folder."""

    pass


class OfflineError(Exception):
    """Raised by an offline build when something it needs was never fetched.

    An offline build (``MarkdownMelder(cfg, offline=True)``) reads only the
    cache that ``MarkdownMelder.fetch_target`` filled. The message names what
    is missing, so a build log can say it plainly.
    """

    pass


class FetchError(Exception):
    """Raised by ``MarkdownMelder.fetch_target`` when an outside source failed
    and there is no cached copy to build from."""

    pass
