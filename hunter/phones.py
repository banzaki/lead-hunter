"""Brazilian phone numbers: normalise, tell mobile from landline, build WhatsApp links."""
import re
from urllib.parse import quote

_SPLIT = re.compile(r"[;,/]| ou ")


def split_raw(raw):
    if not raw:
        return []
    return [p.strip() for p in _SPLIT.split(raw) if p.strip()]


def normalize(raw):
    """Return the national number (DDD + number, digits only) or None if it does not look Brazilian."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("0") and len(digits) in (11, 12):  # 0 + DDD + number
        digits = digits[1:]
    if digits.startswith("55") and len(digits) in (12, 13):
        digits = digits[2:]
    if len(digits) == 10 or len(digits) == 11:
        ddd = int(digits[:2])
        if 11 <= ddd <= 99:
            return digits
    return None


def is_mobile(national):
    """Mobile numbers have 11 digits and the number starts with 9 after the area code."""
    return bool(national) and len(national) == 11 and national[2] == "9"


def pretty(national):
    if not national:
        return ""
    if len(national) == 11:
        return f"({national[:2]}) {national[2:7]}-{national[7:]}"
    return f"({national[:2]}) {national[2:6]}-{national[6:]}"


def best(raw_values):
    """From several raw phone fields, return (all normalised numbers, first mobile or None)."""
    seen = []
    for raw in raw_values:
        for part in split_raw(raw):
            n = normalize(part)
            if n and n not in seen:
                seen.append(n)
    mobile = next((n for n in seen if is_mobile(n)), None)
    return seen, mobile


def wa_link(national, text=""):
    if not is_mobile(national):
        return ""
    url = f"https://wa.me/55{national}"
    if text:
        url += "?text=" + quote(text, safe="")
    return url
