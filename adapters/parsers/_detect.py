"""Content-based format detection (MIME / magic-byte sniff) for invoice sources.

Production intake often renames files, strips extensions, or mangles MIME
types in email attachments. Extension-only routing silently mis-parses
those cases. This module:

  1. Sniffs file content (magic bytes / lightweight structure probes).
  2. Falls back to the file extension when sniffing is inconclusive
     (plain text / CSV are not reliably magic-byte-distinguishable).
  3. Returns a structured result so callers can note extension/content
     mismatches and quarantine truly unknown payloads without crashing
     the batch.

No third-party MIME libraries -- signatures are small and stable enough
to keep in-tree.
"""

from __future__ import annotations

import os
import zipfile
from dataclasses import dataclass


# Canonical format keys used by the parser registry (not dotted extensions).
FORMAT_PDF = "pdf"
FORMAT_JSON = "json"
FORMAT_XML = "xml"
FORMAT_CSV = "csv"
FORMAT_TXT = "txt"
FORMAT_XLSX = "xlsx"

SUPPORTED_FORMATS = frozenset(
    {FORMAT_PDF, FORMAT_JSON, FORMAT_XML, FORMAT_CSV, FORMAT_TXT, FORMAT_XLSX}
)

_EXT_TO_FORMAT: dict[str, str] = {
    ".pdf": FORMAT_PDF,
    ".json": FORMAT_JSON,
    ".xml": FORMAT_XML,
    ".csv": FORMAT_CSV,
    ".txt": FORMAT_TXT,
    ".xlsx": FORMAT_XLSX,
    ".xlsm": FORMAT_XLSX,  # macro-enabled workbook; same OpenXML package shape
}


@dataclass(frozen=True)
class DetectedFormat:
    """Result of sniffing a path.

    ``format`` is a registry key (e.g. ``"pdf"``) or ``None`` when the
    file cannot be associated with any registered parser -- the caller
    should quarantine rather than invent a parse.

    ``method`` is ``"content"``, ``"extension"``, or ``"unknown"``.
    ``extension_format`` is what the extension alone would have implied
    (may be None). When content and extension disagree and both are
    non-None, callers should prefer ``format`` (content wins) and surface
    the mismatch in ``RawExtraction.notes``.
    """

    format: str | None
    method: str
    extension_format: str | None
    detail: str = ""

    @property
    def extension_mismatch(self) -> bool:
        return (
            self.format is not None
            and self.extension_format is not None
            and self.format != self.extension_format
        )


def _ext_format(path: str) -> str | None:
    _, ext = os.path.splitext(path)
    return _EXT_TO_FORMAT.get(ext.lower())


def _read_head(path: str, n: int = 8192) -> bytes:
    with open(path, "rb") as f:
        return f.read(n)


def _looks_like_xlsx(path: str, head: bytes) -> bool:
    """XLSX is a ZIP package containing ``xl/workbook.xml`` (ECMA-376)."""
    if not head.startswith(b"PK"):
        return False
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
    except (zipfile.BadZipFile, OSError):
        return False
    return "xl/workbook.xml" in names or any(n.startswith("xl/") for n in names)


def _sniff_content(path: str) -> tuple[str | None, str]:
    """Return (format_key | None, detail). Content-only; no extension."""
    try:
        head = _read_head(path)
    except OSError as exc:
        return None, f"cannot read file for sniff: {exc}"

    if not head:
        return None, "file is empty"

    # Strip UTF-8 BOM if present for text-format probes.
    probe = head[3:] if head.startswith(b"\xef\xbb\xbf") else head

    if probe.startswith(b"%PDF"):
        return FORMAT_PDF, "magic %PDF"

    if _looks_like_xlsx(path, head):
        return FORMAT_XLSX, "ZIP package contains xl/ workbook"

    # ZIP that is not an XLSX (docx, plain zip, etc.) -- unknown to us.
    if head.startswith(b"PK"):
        return None, "ZIP package without xlsx workbook layout"

    # Textual probes: decode a head slice leniently.
    text = probe.decode("utf-8", errors="replace").lstrip()
    if not text:
        return None, "no decodable text head"

    if text[0] in "{[":
        return FORMAT_JSON, "text head starts with JSON delimiter"

    # XML: declaration or a root-ish tag (not HTML -- we don't claim HTML).
    lower_prefix = text[:200].lower()
    if text.startswith("<?xml") or (
        text.startswith("<")
        and not lower_prefix.startswith("<!doctype html")
        and not lower_prefix.startswith("<html")
    ):
        return FORMAT_XML, "text head looks like XML"

    # CSV vs TXT cannot be reliably magic-sniffed. Leave to extension.
    return None, "no conclusive content signature"


def detect_format(path: str) -> DetectedFormat:
    """Detect the invoice format for ``path``.

    Preference order:
      1. Conclusive content sniff (PDF, XLSX, JSON, XML).
      2. Extension mapping (CSV, TXT, and any of the above when sniff
         was inconclusive -- e.g. empty JSON file edge cases).
      3. ``format=None`` → quarantine.
    """
    extension_format = _ext_format(path)
    content_format, detail = _sniff_content(path)

    if content_format is not None:
        return DetectedFormat(
            format=content_format,
            method="content",
            extension_format=extension_format,
            detail=detail,
        )

    if extension_format is not None:
        return DetectedFormat(
            format=extension_format,
            method="extension",
            extension_format=extension_format,
            detail=detail or "content sniff inconclusive; used extension",
        )

    return DetectedFormat(
        format=None,
        method="unknown",
        extension_format=None,
        detail=detail or "no content signature and no known extension",
    )
