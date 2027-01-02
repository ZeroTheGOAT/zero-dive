"""Value checks shared by typing, expectations and local waits."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

# Allow grouping only in threes. Do not infer the locale of a decimal comma.
_AMOUNT = re.compile(r"(?P<sign>[+−-]?)\s*(?P<currency>[$€£]?)\s*(?P<inner>[+−-]?)"
                     r"(?P<digits>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?P<percent>%?)")


def _amount(text: str) -> tuple[Decimal, str, str] | None:
    m = _AMOUNT.fullmatch(text.strip())
    if not m or m["sign"] and m["inner"]:
        return None
    sign = (m["sign"] or m["inner"]).replace("−", "-")
    return Decimal(sign + m["digits"].replace(",", "")), m["currency"], m["percent"]


def number_in(text: str) -> Decimal | None:
    """One unambiguous reading. Never compare a row number with a price."""
    # Keep malformed grouping, adjacent signs, times and ranges from becoming
    # valid by matching only a suffix. A separate field value takes precedence.
    if re.search(r"\d\s*[:/]\s*\d|\(\s*[$€£]?\s*\d|[^\W\d_]-?\d", text):
        return None
    parts = re.findall(r"(?:[+−$€£-]\s*){0,2}(?:\d[\d.,]*|\.\d+)%?", text)
    if len(parts) != 1:
        return None
    value = _amount(parts[0].rstrip(".,"))
    return value[0] if value else None


def _date(text: str) -> date | None:
    """Accept a year first or an unambiguous day over 12. Never guess MM/DD."""
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", text):
            return date.fromisoformat(text)
        if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", text):
            a, b, year = map(int, text.split("/"))
            if a > 12 or b > 12:
                return date(year, min(a, b), max(a, b))
    except ValueError:
        pass
    return None


def same_value(want: str, got: str) -> bool:
    """Whole-field replacement. Preserve literal text, units and padded identifiers."""
    if want == got:
        return True
    if ("/" in want or "-" in want) and (day := _date(want)):
        return day == _date(got)
    if any(re.match(r"^[+\-−$€£\s]*0\d", s) for s in (want, got)):
        return False
    amount = _amount(want)
    return amount is not None and amount == _amount(got)


def masked(value: str) -> bool:
    """A password field never says what is in it."""
    return value == "(password)" or bool(re.fullmatch(r"[•●*]+", value))


def same_entry(want: str, got: str, *, address: bool = False) -> bool:
    """What a field shows after typing. Fields add capitals, separators, a currency or the rest of a known name."""
    if same_value(want, got):
        return True
    a, b = want.casefold(), got.casefold()
    if not a or not b:
        return False
    if a == b or address and b.startswith(a):
        return True
    if re.search(r"[^\W\d_]", a):
        # Kyoto -> Kyoto, Japan and youtube -> youtube.com. Never North -> Northwest or North Carolina.
        return b.startswith(a) and b[len(a)] in ",.("
    amounts = _amount(want), _amount(got)
    if all(amounts) and not amounts[0][1] and not any(re.match(r"[+\-−$€£\s]*0\d", s) for s in (want, got)):
        return amounts[0][0] == amounts[1][0] and amounts[0][2] == amounts[1][2]
    # 5551234567 -> (555) 123-4567. Only long numbers, and a sign or a decimal point is no separator.
    digits = lambda s: re.sub(r"\D", "", s)
    return (len(digits(a)) >= 7 and digits(a) == digits(b)
            and all(re.fullmatch(r"\+?\(?\d[\d\s()/-]*", s) for s in (a, b)))


def positive_phrase(want: str, text: str) -> bool:
    """A state in a text node may have a label, or an explicit negation."""
    if not want:
        return False
    for match in re.finditer(r"(?<!\w)" + re.escape(want) + r"(?!\w)", text):
        if not re.search(r"\b(?:no|not|never|isn['’]t|aren['’]t)(?: yet| currently| now)?\s*$", text[:match.start()]):
            return True
    return False


_MARKS = dict.fromkeys((0x200E, 0x200F, 0x061C, *range(0x202A, 0x202F), *range(0x2066, 0x206A)))


def unmarked(s: str) -> str:
    """Without the invisible marks for the writing direction. Windows puts them into its dates, and nobody types them."""
    return s if s.isascii() else s.translate(_MARKS)


def matches_state(want: str, name: str, value: str, state: str) -> bool:
    """Equality is different from an explicit 'contains' search."""
    expected = " ".join(unmarked(want).casefold().split())
    actual = " ".join(unmarked(value or name).casefold().split())
    if not expected:
        return not actual
    if same_value(expected, actual) or expected in state.casefold().split():
        return True
    # Some displays put the label and a short status in one text node.
    if not value and ": " in actual:
        actual = actual.rsplit(": ", 1)[1]
    return same_value(expected, actual) or actual == expected + " now"
