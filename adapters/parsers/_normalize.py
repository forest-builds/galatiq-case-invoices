"""Shared, format-agnostic token normalization helpers used by every parser
in this package (AD-3: parsing is deterministic code; the rules below are
purely mechanical string/number cleanup, never a judgment call about the
*meaning* of a field).

Rules implemented here (see the story brief):
  - Money/quantity token cleanup: strip ``$`` and ``,``.
  - OCR digit repair: a capital letter ``O`` sometimes appears in place of a
    digit ``0`` in scanned/typo'd numbers (``"$3,500.O0"`` -> ``3500.00``,
    ``"2O26"`` -> ``"2026"``). The fix is scoped to characters adjacent to an
    actual digit so it never mangles real words (vendor/item names keep
    their letters verbatim -- this module is never applied to a
    ``raw_name``).
"""

from __future__ import annotations


def fix_ocr_zero(token: str) -> str:
    """Replace a capital ``O`` with ``0`` wherever it sits next to a digit.

    Deliberately conservative: an ``O`` with no digit on either side (i.e.
    part of an ordinary word) is left untouched, so this is safe to run on
    strings that mix words and numbers (e.g. a full date string like
    ``"26-Jan-2O26"``).
    """
    if "O" not in token:
        return token
    chars = list(token)
    for i, ch in enumerate(chars):
        if ch != "O":
            continue
        prev_ch = chars[i - 1] if i > 0 else ""
        next_ch = chars[i + 1] if i + 1 < len(chars) else ""
        if prev_ch.isdigit() or next_ch.isdigit():
            chars[i] = "0"
    return "".join(chars)


def clean_numeric_token(token: str) -> str:
    """Strip ``$``/``,`` and repair OCR zeros -- the string is still a
    string afterwards; callers attempt numeric parsing separately."""
    cleaned = token.strip().replace("$", "").replace(",", "")
    return fix_ocr_zero(cleaned)


def try_parse_number(token: str) -> int | float | None:
    """Best-effort numeric parse of a cleaned token. Returns ``None`` (never
    raises) if the token still isn't numeric after cleanup -- callers are
    responsible for falling back to the raw string plus a note, per AD-11:
    parsers never drop or silently coerce ambiguous data."""
    cleaned = clean_numeric_token(token)
    if not cleaned:
        return None
    try:
        if "." in cleaned:
            return float(cleaned)
        return int(cleaned)
    except ValueError:
        try:
            return float(cleaned)
        except ValueError:
            return None
