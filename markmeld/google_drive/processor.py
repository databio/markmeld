"""Google Drive Processor for markmeld.

This module provides the GoogleDriveProcessor class for unified Google Drive
file operations, including:
- Downloading and cleaning Google Docs as markdown
- Processing SVG and CSV files with PDF conversion
- Managing disk cache for efficient re-downloads
- Detecting document changes by comparing Drive modifiedTime
"""

import contextlib
import io
import json
import logging
import os
from datetime import datetime
from functools import cached_property, wraps
from pathlib import Path
from typing import Any

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload

from ..const import PROJECT_CACHE_SUBDIR
from ..exceptions import BibliographyFetchError, OfflineError
from ..utilities import atomic_replace_target, sanitize_filename, write_to_file
from .cache_manager import CloudCacheManager
from .doc_to_markdown import doc_to_markdown
from .figures import FigureConverter, extract_figure_paths, figure_type, sheet_id
from .markdown_clean import clean_markdown

# Suppress the 403 Forbidden warnings from googleapiclient
logging.getLogger("googleapiclient.http").setLevel(logging.ERROR)

_LOGGER = logging.getLogger(__name__)

# A plain markdown file stored in Drive (not a Google Doc). Read as-is.
MARKDOWN_MIME = "text/markdown"


def handle_drive_errors(func: Any) -> Any:
    """Decorator for common Google Drive API error handling.

    Wraps functions that make Drive API calls to log errors before re-raising.

    Args:
        func: The function to wrap.

    Returns:
        Wrapped function with error handling.
    """

    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            _LOGGER.error(f"Error in {func.__name__}: {e}")
            raise

    return wrapper


def _holds_doc_lock(method: Any) -> Any:
    """Run a method whose first argument is a Doc id while holding that Doc's lock.

    The lock lets a thread take it again, so such methods can call one another.
    """

    @wraps(method)
    def wrapper(self, doc_id: str, *args, **kwargs):
        with self.cache_manager.doc_lock(doc_id):
            return method(self, doc_id, *args, **kwargs)

    return wrapper


def _has_suggestions(node: Any) -> bool:
    """Whether part of a Docs API response holds a suggestion: a non-empty ``suggested*`` key."""
    if isinstance(node, dict):
        return any(
            (key.startswith("suggested") and value) or _has_suggestions(value)
            for key, value in node.items()
        )
    return isinstance(node, list) and any(_has_suggestions(item) for item in node)


def _quote(value: str) -> str:
    """A file name made safe inside a single-quoted Drive query string."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


class GoogleDriveProcessor:
    """Processor for Google Drive documents and figure files.

    Provides unified functionality for:
    - Downloading Google Docs and converting them to clean markdown
    - Processing SVG/CSV files from Google Drive and converting them to PDFs
    - Disk caching of documents to avoid redundant downloads
    - Change detection by comparing the Doc's Drive modifiedTime

    Attributes:
        credentials: Google service account credentials.
        credentials_path: Path to credentials file (if file-based).
        scopes: List of Google API scopes.
        cache_manager: CloudCacheManager instance for cache operations.
        drive_service: Google Drive API service instance.
        docs_service: Google Docs API service instance, built on first use.
        figure_converter: FigureConverter instance for figure processing.
        service_account_email: Email of the service account.
    """

    def __init__(
        self,
        credentials_path: str | None = None,
        credentials_dict: dict[str, Any] | None = None,
        cache_root: str | Path = ".cache",
        scopes: list[str] | None = None,
        offline: bool = False,
    ) -> None:
        """Initialize the Google Drive Processor.

        Args:
            credentials_path: Path to the service account credentials JSON file.
            credentials_dict: Dictionary containing service account credentials.
            cache_root: Root directory for the centralized cache.
            scopes: List of Google API scopes.
            offline: Work from the cache only. No credentials are read and no
                Drive or Docs client is made; every method that would call
                Google raises :class:`OfflineError` instead.
                :meth:`process_document_figures` and :meth:`citation_text`
                work from the cache.

        Raises:
            ValueError: If no credentials are provided (and not offline).

        Note:
            Credentials can be provided in three ways (in order of precedence):
            1. credentials_dict parameter
            2. MM_GOOGLE_DRIVE_CREDENTIALS environment variable (JSON string or file path)
            3. credentials_path parameter
        """
        # Set default scopes
        if scopes is None:
            scopes = [
                "https://www.googleapis.com/auth/drive.readonly",
                "https://www.googleapis.com/auth/documents.readonly",
            ]

        # Track credential source for logging
        self._credentials_source = None
        self._credentials_info = {}
        self.offline = offline

        # Determine credentials source (in order of precedence)
        if offline:
            self.credentials = None
            self.credentials_path = None
            self._credentials_source = "none (offline)"
        elif credentials_dict is not None:
            # Use provided dictionary directly
            self.credentials = service_account.Credentials.from_service_account_info(
                credentials_dict, scopes=scopes
            )
            self.credentials_path = None  # No file path when using dict
            self._credentials_source = "dictionary parameter"
            self._credentials_info = self._extract_credentials_info(credentials_dict)

        elif os.environ.get("MM_GOOGLE_DRIVE_CREDENTIALS"):
            # Check environment variable
            env_creds = os.environ["MM_GOOGLE_DRIVE_CREDENTIALS"]

            # Try to parse as JSON first
            try:
                creds_dict = json.loads(env_creds)
                self.credentials = service_account.Credentials.from_service_account_info(
                    creds_dict, scopes=scopes
                )
                self.credentials_path = None
                self._credentials_source = "MM_GOOGLE_DRIVE_CREDENTIALS env var (JSON)"
                self._credentials_info = self._extract_credentials_info(creds_dict)
            except json.JSONDecodeError:
                # Not JSON, treat as file path
                self.credentials_path = env_creds
                self.credentials = service_account.Credentials.from_service_account_file(
                    self.credentials_path, scopes=scopes
                )
                self._credentials_source = (
                    f"MM_GOOGLE_DRIVE_CREDENTIALS env var (file: {env_creds})"
                )
                # Load file to extract info
                with open(env_creds, "r") as f:
                    creds_dict = json.load(f)
                self._credentials_info = self._extract_credentials_info(creds_dict)

        elif credentials_path is not None:
            # Use provided file path
            self.credentials_path = credentials_path
            self.credentials = service_account.Credentials.from_service_account_file(
                credentials_path, scopes=scopes
            )
            self._credentials_source = f"credentials_path parameter (file: {credentials_path})"
            # Load file to extract info
            with open(credentials_path, "r") as f:
                creds_dict = json.load(f)
            self._credentials_info = self._extract_credentials_info(creds_dict)

        else:
            # No credentials provided
            raise ValueError(
                "No Google Drive credentials provided. Please provide credentials via:\n"
                "  1. credentials_dict parameter\n"
                "  2. MM_GOOGLE_DRIVE_CREDENTIALS environment variable\n"
                "  3. credentials_path parameter"
            )

        # Store initialization parameters
        self.scopes = scopes

        # Initialize cache manager
        self.cache_manager = CloudCacheManager(cache_root)

        # Initialize drive service (none offline: nothing may call Google)
        self.drive_service = (
            None
            if offline
            else build("drive", "v3", credentials=self.credentials, cache_discovery=False)
        )

        # Initialize figure converter
        self.figure_converter = FigureConverter(self.cache_manager)

        # Get service account email
        try:
            self.service_account_email = self.credentials.service_account_email
        except Exception:
            self.service_account_email = "unknown"

        # Log credentials information
        self._log_credentials_info()

    def _extract_credentials_info(self, creds_dict: dict[str, Any]) -> dict[str, str]:
        """Extract key information from credentials dictionary.

        Args:
            creds_dict: Service account credentials dictionary.

        Returns:
            Dict with 'type', 'project_id', and 'client_email' keys.
        """
        return {
            "type": creds_dict.get("type", "unknown"),
            "project_id": creds_dict.get("project_id", "unknown"),
            "client_email": creds_dict.get("client_email", "unknown"),
        }

    def _log_credentials_info(self) -> None:
        """Log information about the credentials being used."""
        if self.offline:
            _LOGGER.info("Google Drive Processor initialized offline (cache only)")
            return
        _LOGGER.info(
            f"Google Drive Processor initialized: {self._credentials_info.get('client_email', 'unknown')} ({self._credentials_info.get('project_id', 'unknown')})"
        )

    def __repr__(self) -> str:
        """Return string representation of the GoogleDriveProcessor."""
        return (
            f"GoogleDriveProcessor(\n"
            f"  credentials_source={self._credentials_source},\n"
            f"  type={self._credentials_info.get('type', 'unknown')},\n"
            f"  project_id={self._credentials_info.get('project_id', 'unknown')},\n"
            f"  client_email={self._credentials_info.get('client_email', 'unknown')},\n"
            f"  cache_root={self.cache_manager.cache_root}\n"
            f")"
        )

    def _require_online(self, what: str) -> None:
        """Refuse a call to Google in an offline processor."""
        if self.offline:
            raise OfflineError(f"{what}: not in the cache, and this build is offline")

    # ====================
    # Core Download and Processing
    # ====================

    @handle_drive_errors
    def download_file(self, file_id: str, destination_path: str) -> None:
        """Download any file from Google Drive to a local path.

        Args:
            file_id: The Google Drive file ID.
            destination_path: Local path to save the file.
        """
        self._require_online(f"Drive file {file_id}")
        request = self.drive_service.files().get_media(fileId=file_id)

        # Download to a sibling temp file, then atomically swap it in, so a
        # concurrent build never reads a truncated file at the final path.
        tmp_path = atomic_replace_target(destination_path)
        try:
            with io.FileIO(tmp_path, "wb") as fh:
                downloader = MediaIoBaseDownload(fh, request)
                done = False
                while not done:
                    status, done = downloader.next_chunk()
            os.replace(tmp_path, destination_path)
        finally:
            tmp_path.unlink(missing_ok=True)

    @handle_drive_errors
    def get_metadata(self, file_id: str) -> dict[str, Any]:
        """Get metadata about any Google Drive file.

        Args:
            file_id: The Google Drive file ID.

        Returns:
            Dict containing file metadata (id, name, mimeType, size, modifiedTime,
            createdTime, owners, md5Checksum, parents).
        """
        self._require_online(f"Drive metadata of {file_id}")
        file_metadata = (
            self.drive_service.files()
            .get(
                fileId=file_id,
                fields="id, name, mimeType, size, modifiedTime, createdTime, owners, md5Checksum, parents",
            )
            .execute()
        )
        return file_metadata

    @handle_drive_errors
    def update_file(
        self,
        file_id: str,
        content: str | bytes,
        mime_type: str = "text/plain",
        access_token: str | None = None,
    ) -> dict[str, Any]:
        """Update a file on Google Drive with new content.

        This method can use either service account credentials (default) or
        a user OAuth token when access_token is provided.

        Args:
            file_id: The ID of the file to update.
            content: The new content (string or bytes).
            mime_type: MIME type of the content.
            access_token: Optional OAuth access token for user-based updates.

        Returns:
            Dict containing updated file metadata (id, name, modifiedTime, md5Checksum).

        Raises:
            Exception: If update fails due to auth, network, or permission issues.
        """
        self._require_online(f"Drive update of {file_id}")
        # Convert string content to bytes if needed
        if isinstance(content, str):
            content_bytes = content.encode("utf-8")
        else:
            content_bytes = content

        # Create media upload object
        media_body = MediaIoBaseUpload(
            io.BytesIO(content_bytes), mimetype=mime_type, resumable=True
        )

        # Use appropriate service (OAuth or service account)
        if access_token:
            # Build temporary drive service with OAuth token
            from google.oauth2.credentials import Credentials

            user_credentials = Credentials(token=access_token)
            user_drive_service = build(
                "drive", "v3", credentials=user_credentials, cache_discovery=False
            )
            drive_service = user_drive_service
            _LOGGER.info(f"Updating file {file_id} using user OAuth token")
        else:
            # Use existing service account credentials
            drive_service = self.drive_service
            _LOGGER.info(f"Updating file {file_id} using service account")

        # Update the file
        updated_file = (
            drive_service.files()
            .update(
                fileId=file_id,
                media_body=media_body,
                fields="id, name, modifiedTime, md5Checksum, size, mimeType",
            )
            .execute()
        )

        _LOGGER.info(f"File updated successfully: {updated_file['name']} (ID: {file_id})")
        _LOGGER.info(f"  Modified time: {updated_file.get('modifiedTime', 'N/A')}")
        _LOGGER.info(f"  MD5 checksum: {updated_file.get('md5Checksum', 'N/A')}")
        _LOGGER.info(f"  Size: {updated_file.get('size', 'N/A')} bytes")

        return updated_file

    @_holds_doc_lock
    def fetch_doc_text(self, doc_id: str, force_refresh: bool = False) -> str:
        """Bring a Doc's markdown into the cache (skipped when unchanged); return it.

        When the Doc's Drive modifiedTime matches the cached copy's, the cached
        text is returned and nothing more is asked of Google. Otherwise a Google
        Doc is read through the Docs API and cleaned; a plain markdown file in
        Drive (mimeType ``text/markdown``) is read as-is, since the cleaning
        repairs Google's export and would damage hand-written markdown.
        ``force_refresh`` downloads even when the Doc is unchanged.
        """
        # Read before the text, so the modifiedTime stamped on the cached copy is
        # never newer than its text: a Doc edited mid-download is fetched again.
        doc_metadata = self.get_metadata(doc_id)
        if not force_refresh:
            cached = self._cached_text(doc_id, doc_metadata)
            if cached is not None:
                return cached
        if doc_metadata.get("mimeType") == MARKDOWN_MIME:
            _LOGGER.info(f"⬇ Downloading markdown file from Google Drive: {doc_id}")
            content, has_suggestions = self._download_text(doc_id), False
        else:
            content, has_suggestions = self._fetch_google_doc(doc_id)
            content = clean_markdown(content)
        self._save_to_disk(doc_id, content, doc_metadata, has_suggestions)
        return content

    def _cached_text(self, doc_id: str, doc_metadata: dict[str, Any]) -> str | None:
        """The cached text if its stored modifiedTime matches Drive's, else None.

        modifiedTime changes with any edit by anyone, also on a Doc the service
        account can only read. The file served is the variant (plain or
        ``.changed``) that ``metadata.json`` names.
        """
        document = (self.cache_manager.load_metadata(doc_id) or {}).get("document", {})
        stored, live = document.get("modified_time"), doc_metadata.get("modifiedTime")
        if stored and stored == live:
            with contextlib.suppress(OfflineError):  # the file it names may be gone
                text = self.cache_manager.cached_doc_text(doc_id)
                _LOGGER.info(f"  {doc_id} unchanged (modifiedTime {stored}): using the cache")
                return text
        _LOGGER.info(f"⬇ Downloading {doc_id} (modifiedTime {stored} -> {live})")
        return None

    @handle_drive_errors
    def _download_text(self, file_id: str) -> str:
        """A Drive file's bytes as text: UTF-8 (BOM dropped), LF line endings."""
        self._require_online(f"Drive file {file_id}")
        request = self.drive_service.files().get_media(fileId=file_id)
        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        text = buffer.getvalue().decode("utf-8-sig")
        return text.replace("\r\n", "\n")

    @cached_property
    def docs_service(self) -> Any:
        """The Google Docs API client, built on first use."""
        return build("docs", "v1", credentials=self.credentials, cache_discovery=False)

    def _fetch_google_doc(self, doc_id: str) -> tuple[str, bool]:
        """A Google Doc's markdown (first tab) from one Docs API read, and whether it has suggestions.

        The Doc is read with suggestions inline: doc_to_markdown marks a
        suggested insertion ``[text]{.changed}`` and drops a suggested deletion.
        That view needs permission to see suggestions; without it the Doc is
        read again in the default view, unmarked.
        """
        self._require_online(f"Google Doc {doc_id}")
        documents = self.docs_service.documents()
        try:
            doc = documents.get(
                documentId=doc_id, suggestionsViewMode="SUGGESTIONS_INLINE"
            ).execute()
        except Exception as e:
            _LOGGER.warning(f"Could not read {doc_id} with suggestions ({e}); reading it unmarked")
            return doc_to_markdown(documents.get(documentId=doc_id).execute()), False
        parts = ("body", "headers", "footers", "footnotes")
        has_suggestions = any(_has_suggestions(doc.get(part)) for part in parts)
        if has_suggestions:
            _LOGGER.info("Document has suggestions: marking them [text]{.changed}")
        return doc_to_markdown(doc), has_suggestions

    def _save_to_disk(
        self, doc_id: str, content: str, doc_metadata: dict[str, Any], has_suggestions: bool
    ) -> None:
        """Write a Doc's text to ``docs/`` and record it in ``metadata.json``.

        The file is ``<Doc name>.md``, or ``<Doc name>.changed.md`` when the Doc
        has suggestions. The stored modifiedTime, read before the download, is
        what :meth:`_cached_text` compares with Drive on the next build.
        """
        name = sanitize_filename(str(doc_metadata.get("name") or doc_id)).removesuffix(".md")
        suffix = ".changed.md" if has_suggestions else ".md"
        doc_path = self.cache_manager.get_cache_path(doc_id, "docs", name + suffix)
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = atomic_replace_target(doc_path)
        try:
            tmp_path.write_text(content, encoding="utf-8")
            os.replace(tmp_path, doc_path)
        finally:
            tmp_path.unlink(missing_ok=True)

        mime_type = doc_metadata.get("mimeType")
        modified_time = doc_metadata.get("modifiedTime", "")
        self.cache_manager.record_document(
            doc_id,
            doc_path,
            doc_name=doc_metadata.get("name", "Unknown"),
            cleaned_state="raw" if mime_type == MARKDOWN_MIME else "cleaned",
            mime_type=mime_type,
            modified_time=modified_time,
            folder_id=(doc_metadata.get("parents") or [None])[0],
        )
        _LOGGER.info(f"Saved to disk: {doc_path} (modifiedTime {modified_time})")

    def citation_text(self, doc_id: str) -> str:
        """A Doc's cached markdown, its tables' citations added to their captions. Never calls Google.

        What the citation numbering reads (see FigureConverter.with_table_cites).

        Raises:
            OfflineError: The Doc was never fetched into this cache.
        """
        return self.figure_converter.with_table_cites(
            doc_id, self.cache_manager.cached_doc_text(doc_id)
        )

    @_holds_doc_lock
    def citation_source(self, doc_id: str, force_refresh: bool = False) -> str:
        """Fetch a Doc's text (not when offline) and write :meth:`citation_text` to a file.

        The file, ``<cache_root>/<doc_id>/citation_source.md``, is what the
        consistent-citations filter reads.

        Returns:
            The file's absolute path.
        """
        if not self.offline:
            self.fetch_doc_text(doc_id, force_refresh=force_refresh)
        out = self.cache_manager.doc_dir(doc_id) / "citation_source.md"
        tmp = atomic_replace_target(out)
        try:
            tmp.write_text(self.citation_text(doc_id), encoding="utf-8")
            os.replace(tmp, out)
        finally:
            tmp.unlink(missing_ok=True)
        return str(out)

    def resolve_folder_id(self, doc_id: str, folder_id: str | None = None) -> str | None:
        """Get folder ID from parameter, cache, or document parents.

        Args:
            doc_id: The document ID to resolve folder for.
            folder_id: Optional folder ID if already known.

        Returns:
            The resolved folder ID, or None if not found.
        """
        if folder_id:
            return folder_id

        # Check cached metadata first
        folder_id = self.cache_manager.get_folder_id(doc_id)
        if folder_id:
            return folder_id

        # Fall back to looking up from document parents
        try:
            doc_metadata = self.get_metadata(doc_id)
            parents = doc_metadata.get("parents", [])
            if parents:
                _LOGGER.info(f"Using document's parent folder: {parents[0]}")
                return parents[0]
            else:
                _LOGGER.warning("No parent folder found for document")
        except Exception as e:
            _LOGGER.error(f"Error getting document parent folder: {e}")

        return None

    @handle_drive_errors
    def find_file_in_drive(self, file_path: str, folder_id: str) -> dict[str, Any] | None:
        """Find a file by name in a Google Drive folder.

        Args:
            file_path: The file path/name to search for (only the name is used).
            folder_id: The Google Drive folder ID to search in.

        Returns:
            File metadata dict (id, name, mimeType, md5Checksum, modifiedTime)
            if found, None if the folder has no such file.

        Raises:
            Exception: Drive API errors propagate, so a failed request is never
                mistaken for a missing file.
        """
        self._require_online(f"Drive folder {folder_id}")
        filename = Path(file_path).name
        response = (
            self.drive_service.files()
            .list(
                q=f"'{folder_id}' in parents and name='{_quote(filename)}' and trashed=false",
                fields="files(id, name, mimeType, md5Checksum, modifiedTime)",
            )
            .execute()
        )
        files = response.get("files", [])
        return files[0] if files else None

    def project_bibliography_path(self, entry: str) -> Path:
        """Where a ``bibliography`` entry's Drive file is cached: ``<cache_root>/_project/bib/<name>``."""
        return self.cache_manager.doc_dir(PROJECT_CACHE_SUBDIR) / "bib" / Path(entry).name

    def fetch_project_bibliography(
        self, entry: str, folder_id: str, force_refresh: bool = False
    ) -> dict[str, str]:
        """Fetch a ``bibliography`` entry's file from a Drive folder into ``<cache_root>/_project/bib/``.

        One copy serves every target of the project. The download is skipped
        when the cached copy's md5 matches Drive's. A ``<name>.drive.json``
        sidecar records the Drive file id and folder for tools that link to or
        edit the Drive original.

        Args:
            entry: One relative entry of the target's ``bibliography``; its
                file name is looked up in the Drive folder.
            folder_id: The Drive folder holding the bibliography.
            force_refresh: Download even when the md5 matches.

        Returns:
            ``{"path": <absolute path>, "status": "downloaded" | "unchanged"}``.

        Raises:
            BibliographyFetchError: The folder has no file with that name.
        """
        dest = self.project_bibliography_path(entry)
        name = dest.name
        with self.cache_manager.doc_lock(PROJECT_CACHE_SUBDIR):
            info = self.find_file_in_drive(name, folder_id)
            if info is None:
                raise BibliographyFetchError(f"{name} not found in Drive folder {folder_id}")
            remote = info.get("md5Checksum")
            if (
                not force_refresh
                and remote
                and dest.exists()
                and self.cache_manager.compute_md5(dest) == remote
            ):
                return {"path": str(dest), "status": "unchanged"}

            dest.parent.mkdir(parents=True, exist_ok=True)
            self.download_file(info["id"], str(dest))  # atomic replace
            sidecar = {
                "drive_file_id": info["id"],
                "folder_id": folder_id,
                "md5Checksum": remote,
                "modifiedTime": info.get("modifiedTime"),
                "fetched_at": datetime.now().isoformat(),
            }
            write_to_file(json.dumps(sidecar, indent=2), dest.with_name(f"{name}.drive.json"))
            return {"path": str(dest), "status": "downloaded"}

    @staticmethod
    def _raw_cache_relpath(fig_path: str, figure_type: str) -> str:
        """Where a figure's raw Drive file is kept, relative to the doc's cache.

        SVGs go in ``fig/`` and CSVs in ``csv/`` (the conversion inputs). A
        PDF needs no conversion, so it goes straight to ``converted/<path>``,
        where pandoc finds every converted figure.
        """
        if figure_type == "svg":
            return "fig/" + (fig_path[4:] if fig_path.startswith("fig/") else fig_path)
        if figure_type == "csv":
            return "csv/" + (fig_path[4:] if fig_path.startswith("csv/") else fig_path)
        return f"converted/{fig_path}"

    def _export_sheet_csv(self, sheet_id: str, destination_path: Path) -> None:
        """Export the first sheet of a Google Sheet as CSV to a local file."""
        self._require_online(f"Google Sheet {sheet_id}")
        request = self.drive_service.files().export_media(fileId=sheet_id, mimeType="text/csv")
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = atomic_replace_target(destination_path)
        try:
            with io.FileIO(tmp_path, "wb") as fh:
                downloader = MediaIoBaseDownload(fh, request)
                done = False
                while not done:
                    _status, done = downloader.next_chunk()
            os.replace(tmp_path, destination_path)
        finally:
            tmp_path.unlink(missing_ok=True)

    @_holds_doc_lock
    def fetch_document(
        self, doc_id: str, folder_id: str | None = None, force_refresh: bool = False
    ) -> dict[str, Any]:
        """Download a Doc and every figure it names into the cache. Converts nothing.

        The markdown goes to ``docs/``; each SVG to ``fig/`` and CSV to
        ``csv/`` (skipped when the cached copy's md5 matches Drive's); a PDF
        figure to ``converted/``; each Google Sheet, exported as CSV, to
        ``sheets/<sheet id>.csv``. ``fetch.json`` records what each figure
        resolved to, so FigureConverter.convert_document can run with no Drive access.

        Returns:
            ``{"document": <markdown>, "results": {"downloaded", "unchanged",
            "missing", "failed"}}`` (lists of figure paths).
        """
        _LOGGER.info(f"Fetching document and figures: {doc_id}")
        doc_content = self.fetch_doc_text(doc_id, force_refresh=force_refresh)
        figure_data = extract_figure_paths(doc_content)
        _LOGGER.info(f"Found {len(figure_data)} figure references in document")
        folder_id = self.resolve_folder_id(doc_id, folder_id)

        drive_paths = [p for p, _ in figure_data if figure_type(p) in ("svg", "csv", "pdf")]
        folder_file_cache = (
            self._batch_fetch_folder_metadata(drive_paths, folder_id)
            if folder_id and drive_paths
            else {}
        )

        doc_dir = self.cache_manager.doc_dir(doc_id)
        figures: dict[str, dict[str, Any]] = {}
        results = {"downloaded": [], "unchanged": [], "missing": [], "failed": []}
        for reference_order, (fig_path, params) in enumerate(figure_data, start=1):
            kind = figure_type(fig_path)
            if kind == "unknown":
                continue
            try:
                rel = (
                    f"sheets/{sheet_id(fig_path)}.csv"
                    if kind == "sheet"
                    else self._raw_cache_relpath(fig_path, kind)
                )
                dest = doc_dir / rel
                if not dest.resolve().is_relative_to(doc_dir.resolve()):
                    raise ValueError("it would be written outside the Doc's cache")
                if kind == "sheet":
                    self._export_sheet_csv(sheet_id(fig_path), dest)
                    figures[fig_path] = {
                        "type": "sheet",
                        "status": "ok",
                        "source": rel,
                        "md5": self.cache_manager.compute_md5(dest),
                    }
                    results["downloaded"].append(fig_path)
                    continue

                file_info = self._find_file_in_cache(fig_path, folder_file_cache)
                if not file_info:
                    _LOGGER.error(f"  {fig_path}: not found in Google Drive")
                    figures[fig_path] = {"type": kind, "status": "missing"}
                    results["missing"].append(fig_path)
                    continue

                md5 = file_info.get("md5Checksum")
                if (
                    not force_refresh
                    and md5
                    and dest.exists()
                    and self.cache_manager.compute_md5(dest) == md5
                ):
                    results["unchanged"].append(fig_path)
                else:
                    _LOGGER.info(f"  Downloading {kind.upper()}: {fig_path}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    self.download_file(file_info["id"], str(dest))
                    results["downloaded"].append(fig_path)

                if kind in ("svg", "csv"):
                    self.cache_manager.record_cached_file(
                        doc_id=doc_id,
                        filename=dest.name,
                        source_path=fig_path,
                        size=dest.stat().st_size,
                        drive_file_id=file_info["id"],
                        digest=md5,
                        reference_order=reference_order,
                        legend=params.get("legend"),
                        label=params.get("label"),
                    )
                figures[fig_path] = {
                    "type": kind,
                    "status": "ok",
                    "source": rel,
                    "md5": md5,
                    "drive_id": file_info["id"],
                }
            except OfflineError:
                raise
            except Exception as e:
                _LOGGER.error(f"  Error fetching {fig_path}: {str(e)[:200]}")
                figures[fig_path] = {"type": kind, "status": "failed"}
                results["failed"].append(fig_path)

        self.cache_manager.save_fetch_manifest(
            doc_id, {"doc_id": doc_id, "folder_id": folder_id, "figures": figures}
        )

        _LOGGER.info(
            f"Fetched {doc_id}: {len(results['downloaded'])} downloaded, "
            f"{len(results['unchanged'])} unchanged, {len(results['missing'])} missing, "
            f"{len(results['failed'])} failed"
        )
        return {"document": doc_content, "results": results}

    @_holds_doc_lock
    def process_document_figures(
        self,
        doc_id: str,
        folder_id: str | None = None,
        force_refresh: bool = False,
        cite_numbers: Any = None,
    ) -> dict[str, Any]:
        """Fetch a Doc and its figures (not when offline), then convert them.

        :meth:`fetch_document` followed by FigureConverter.convert_document,
        under one hold of the Doc's lock: concurrent builds sharing the Doc
        wait, then find fresh digests and skip the conversions.

        Args:
            doc_id: The Google Doc ID.
            folder_id: Optional folder ID (uses doc's parent if not provided).
            force_refresh: Re-download the markdown and every figure.
            cite_numbers: Callable returning ``{cite key: number}`` for tables
                that cite papers.

        Returns:
            ``{"document", "results", "used_cite_numbers"}``; see
            FigureConverter.convert_document.
        """
        if not self.offline:
            self.fetch_document(doc_id, folder_id, force_refresh=force_refresh)
        return self.figure_converter.convert_document(doc_id, cite_numbers)

    def _batch_fetch_folder_metadata(
        self, figure_paths: list[str], parent_folder_id: str
    ) -> dict[str, dict[str, Any]]:
        """Pre-fetch metadata for all files in referenced folders.

        Minimizes API calls by fetching all files in each folder once.

        Args:
            figure_paths: List of figure paths to fetch metadata for.
            parent_folder_id: The parent folder ID to search in.

        Returns:
            Dict mapping folder_path -> {filename -> file_info}.
        """
        folders_to_fetch = set()
        folders_to_fetch.add("")  # Root folder

        for path in figure_paths:
            path_parts = Path(path).parts
            if len(path_parts) > 1:
                # Add the subfolder (e.g., 'fig' from 'fig/image.svg')
                folders_to_fetch.add(path_parts[0])

        folder_cache = {}
        folder_counts = []

        for folder_name in folders_to_fetch:
            if folder_name == "":
                # Root folder
                target_folder_id = parent_folder_id
                cache_key = ""
            else:
                # Find subfolder ID
                subfolder_id = self._find_subfolder_by_name(parent_folder_id, folder_name)
                if not subfolder_id:
                    _LOGGER.warning(f"Subfolder '{folder_name}' not found")
                    continue
                target_folder_id = subfolder_id
                cache_key = folder_name

            # List all files in this folder
            files_in_folder = self._list_all_files_in_folder(target_folder_id)

            # Create a mapping of filename -> file_info
            file_map = {}
            for file_info in files_in_folder:
                file_map[file_info["name"]] = file_info

            folder_cache[cache_key] = file_map
            folder_counts.append(f"{folder_name or 'root'} ({len(file_map)})")

        _LOGGER.info(f"Pre-fetched metadata: {', '.join(folder_counts)}")

        return folder_cache

    def _list_all_files_in_folder(self, folder_id: str) -> list[dict[str, Any]]:
        """List all files (not folders) in a Google Drive folder.

        Args:
            folder_id: The Google Drive folder ID.

        Returns:
            List of file metadata dicts.
        """
        self._require_online(f"Drive folder {folder_id}")
        files = []
        page_token = None

        while True:
            try:
                response = (
                    self.drive_service.files()
                    .list(
                        q=f"'{folder_id}' in parents and mimeType != 'application/vnd.google-apps.folder' and trashed=false",
                        fields="nextPageToken, files(id, name, mimeType, md5Checksum, modifiedTime)",
                        pageToken=page_token,
                        pageSize=1000,  # Max page size for efficiency
                    )
                    .execute()
                )

                files.extend(response.get("files", []))
                page_token = response.get("nextPageToken")

                if not page_token:
                    break
            except Exception as e:
                _LOGGER.error(f"Error listing files in folder {folder_id}: {e}")
                break

        return files

    def _find_file_in_cache(
        self, file_path: str, folder_cache: dict[str, dict[str, Any]]
    ) -> dict[str, Any] | None:
        """Find a file in the pre-fetched folder cache.

        Args:
            file_path: The file path to look up.
            folder_cache: Pre-fetched folder metadata cache.

        Returns:
            File metadata dict if found, None otherwise.
        """
        path_parts = Path(file_path).parts

        # Determine which folder to look in
        if len(path_parts) == 1:
            # File is in root
            folder_key = ""
            filename = path_parts[0]
        else:
            # File is in a subfolder
            folder_key = path_parts[0]
            filename = path_parts[-1]  # Just the filename

        # Look up in cache
        if folder_key in folder_cache:
            return folder_cache[folder_key].get(filename)

        return None

    def _find_subfolder_by_name(self, parent_folder_id: str, subfolder_name: str) -> str | None:
        """Find a subfolder by name within a parent folder.

        Args:
            parent_folder_id: The parent folder ID.
            subfolder_name: Name of the subfolder to find.

        Returns:
            Subfolder ID if found, None otherwise.
        """
        self._require_online(f"Drive folder {parent_folder_id}")
        try:
            response = (
                self.drive_service.files()
                .list(
                    q=f"'{parent_folder_id}' in parents and mimeType='application/vnd.google-apps.folder' "
                    f"and name='{_quote(subfolder_name)}' and trashed=false",
                    fields="files(id, name)",
                )
                .execute()
            )

            folders = response.get("files", [])
            return folders[0]["id"] if folders else None
        except Exception as e:
            _LOGGER.error(f"Error searching for subfolder {subfolder_name}: {e}")
            return None
