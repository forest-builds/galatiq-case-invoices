"""Parser adapters implementing ``InvoiceSourcePort`` (AD-3), plus a router
that picks the right one by **content sniff first, extension fallback**.

``get_parser(path)`` returns an ``InvoiceSourcePort`` instance for the
detected format; ``parse_invoice(path)`` is a thin convenience wrapper that
also calls ``.parse(path)`` and attaches detection metadata (extension
mismatch notes, quarantine marker) onto the resulting ``RawExtraction``.

Unsupported / unrecognizable payloads are **quarantined**: they still
produce a ``RawExtraction`` (so the pipeline fails closed via Validation
findings rather than crashing the batch on an uncaught raise), with
``source_format="quarantine"`` and an explicit note.
"""

from __future__ import annotations

from backend.core.domain import RawExtraction
from backend.core.errors import InvoiceSourceError
from backend.core.ports import InvoiceSourcePort

from ._detect import DetectedFormat, detect_format
from .csv_ import CsvInvoiceParser
from .json_ import JsonInvoiceParser
from .pdf import PdfInvoiceParser
from .txt import TxtInvoiceParser
from .xlsx_ import XlsxInvoiceParser
from .xml_ import XmlInvoiceParser

_PARSERS_BY_FORMAT: dict[str, type[InvoiceSourcePort]] = {
    "txt": TxtInvoiceParser,
    "csv": CsvInvoiceParser,
    "json": JsonInvoiceParser,
    "xml": XmlInvoiceParser,
    "pdf": PdfInvoiceParser,
    "xlsx": XlsxInvoiceParser,
}

# Back-compat alias used by older call sites / tests that introspected
# extension maps. Keys remain dotted extensions.
_PARSERS_BY_EXT: dict[str, type[InvoiceSourcePort]] = {
    f".{fmt}": cls for fmt, cls in _PARSERS_BY_FORMAT.items()
}


class QuarantineInvoiceParser(InvoiceSourcePort):
    """Produces a non-raising ``RawExtraction`` for unrecognized sources.

    Payment is fail-closed: Validation turns the quarantine note into a
    CRITICAL DATA_INTEGRITY finding; Approval/offline rejects rather than
    paying an unparsed document. The file path and detection detail are
    preserved for human review / ops queues.
    """

    def __init__(self, detection: DetectedFormat):
        self._detection = detection

    def parse(self, path: str) -> RawExtraction:
        detail = self._detection.detail or "unrecognized invoice payload"
        extraction = RawExtraction()
        extraction.notes.append(
            f"QUARANTINE: unsupported or unrecognized invoice format ({detail})"
        )
        extraction.notes.append(
            f"detection_method={self._detection.method}; "
            f"extension_format={self._detection.extension_format!r}"
        )
        extraction.source_path = path
        extraction.source_format = "quarantine"
        return extraction


def get_parser(path: str) -> InvoiceSourcePort:
    """Return the ``InvoiceSourcePort`` adapter for ``path``.

    Uses content sniff + extension fallback. Unknown formats return a
    :class:`QuarantineInvoiceParser` (does not raise) so batch runs can
    continue and still surface a human-reviewable finding.
    """
    detection = detect_format(path)
    if detection.format is None:
        return QuarantineInvoiceParser(detection)

    parser_cls = _PARSERS_BY_FORMAT.get(detection.format)
    if parser_cls is None:  # pragma: no cover - registry invariant
        raise InvoiceSourceError(
            f"internal error: detected format {detection.format!r} has no parser"
        )
    return parser_cls()


def _annotate_detection(extraction: RawExtraction, detection: DetectedFormat) -> None:
    if detection.extension_mismatch:
        extraction.notes.append(
            f"FORMAT_MISMATCH: extension implies {detection.extension_format!r} "
            f"but content sniffed as {detection.format!r} "
            f"({detection.detail}); used content."
        )
    # Surface how we decided, useful for audit without being noisy on the
    # happy path -- only when content won over a conflicting extension or
    # the source was extension-only after an inconclusive sniff for binary-ish types.
    if detection.method == "content" and detection.extension_format is None:
        extraction.notes.append(
            f"format detected from content only ({detection.detail}); no known extension"
        )


def parse_invoice(path: str) -> RawExtraction:
    """Detect format, parse, and attach detection annotations to notes."""
    detection = detect_format(path)
    if detection.format is None:
        return QuarantineInvoiceParser(detection).parse(path)

    parser_cls = _PARSERS_BY_FORMAT[detection.format]
    extraction = parser_cls().parse(path)
    _annotate_detection(extraction, detection)
    return extraction


__all__ = [
    "QuarantineInvoiceParser",
    "get_parser",
    "parse_invoice",
    "detect_format",
    "_PARSERS_BY_EXT",
    "_PARSERS_BY_FORMAT",
]
