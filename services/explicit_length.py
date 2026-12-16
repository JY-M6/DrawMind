"""Strict whole-line parsing of explicitly marked standalone lengths."""

from fractions import Fraction
import re
import unicodedata


_FRACTIONS = "¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞"
_FOOT = "[′'’]"
_INCH = '(?:″|["”]|′′|\'\')'
_NUMBER = r"(?:[0-9]{1,6}(?:\.[0-9]{1,6})?|[0-9]{1,4}/[0-9]{1,4}|[0-9]{1,6} [0-9]{1,4}/[0-9]{1,4})"
_IMPERIAL = re.compile(rf"(?:(?P<feet>[0-9]{{1,6}}) *{_FOOT} *-? *)?(?P<inches>{_NUMBER}) *{_INCH}")
_METRIC = re.compile(r"(?P<value>[0-9]{1,6}(?:[.,][0-9]{1,6})?|[.,][0-9]{1,6}) *(?P<unit>M\.|m|cm)")
_QUOTED_FRAGMENT = re.compile(r"""(?=[^"'′″’”]*["'′″’”])(?=[^0-9]*[0-9])[0-9., /\-+=±"'′″’”⁄]+""")


def _fraction(text: str) -> Fraction:
    if "/" not in text:
        return Fraction(text)
    whole, _, fraction = text.rpartition(" ")
    num, den = map(int, fraction.split("/"))
    if not 0 < num < den:
        raise ValueError("expected a proper fraction")
    return int(whole or "0") + Fraction(num, den)


def _normalize_explicit_length(text: str) -> str:
    # Insert a separator before compatibility normalization: 8½ must not become 81/2.
    text = re.sub(f"([{_FRACTIONS}])", r" \1", text)
    text = unicodedata.normalize("NFKC", text).replace("⁄", "/")
    text = re.sub(r"[−–—－]", "-", text)
    return " ".join(text.split())


def explicit_length(text: str) -> tuple[Fraction, str] | None:
    text = _normalize_explicit_length(text)
    if match := _IMPERIAL.fullmatch(text):
        try:
            inches = _fraction(match["inches"])
        except ValueError:
            return None
        feet = match["feet"]
        if feet is not None and inches >= 12:
            return None
        return 12 * int(feet or "0") + inches, "inch"
    if match := _METRIC.fullmatch(text):
        return Fraction(match["value"].replace(",", ".")), match["unit"].rstrip(".").lower()
    return None


def is_explicit_compound_length(text: str) -> bool:
    match = _IMPERIAL.fullmatch(_normalize_explicit_length(text))
    return bool(match and match["feet"] is not None and explicit_length(text) is not None)


def ambiguous_quoted_length(normalized: str) -> bool:
    """Numeric quote-bearing line that must not fall back to bare numbers."""
    return bool(_QUOTED_FRAGMENT.fullmatch(normalized))
