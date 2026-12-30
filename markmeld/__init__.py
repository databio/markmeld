"""
Markmeld: A markdown melder for document generation.

Markmeld merges YAML and markdown content using Jinja2 templates to produce
polished documents like resumes, proposals, manuscripts, and more.
"""

from importlib.metadata import version

__version__ = version("markmeld")

from .document_checker import DocumentChecker, FigureReference, ValidationIssue
from .melder import MarkdownMelder
from .utilities import load_config_file, load_config_wrapper

__all__ = [
    "MarkdownMelder",
    "load_config_file",
    "load_config_wrapper",
    "DocumentChecker",
    "FigureReference",
    "ValidationIssue",
]
