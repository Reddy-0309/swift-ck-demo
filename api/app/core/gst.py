"""Facts of the Indian GST that do not change with a rate: numbers, states, years and sums.

Rates and service codes are not here. Finance enters them, and nothing has a default.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
    "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh",
}  # fmt: skip
#: Union territories without a legislature charge UTGST where a state charges SGST.
_UNION = frozenset({"04", "26", "31", "35", "38"})
_SHAPE = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def check_digit(first: str) -> str:
    total = 0
    for i, c in enumerate(first):
        value = _DIGITS.index(c) * (1 + i % 2)
        total += value // 36 + value % 36
    return _DIGITS[-total % 36]


def is_gstin(text: str) -> bool:
    return (
        _SHAPE.fullmatch(text) is not None
        and text[:2] in STATES
        and check_digit(text[:14]) == text[14]
    )


def year_of(day: date) -> str:
    """The financial year from April to March: "26-27"."""
    first = day.year if day.month >= 4 else day.year - 1
    return f"{first % 100:02d}-{(first + 1) % 100:02d}"


def state_tax(state: str) -> str:
    return "UTGST" if state in _UNION else "SGST"


@dataclass(frozen=True)
class Tax:
    cgst: int
    sgst: int
    igst: int


def tax(taxable: int, rate: int, seller_state: str, buyer_state: str) -> Tax:
    """In paise, half up. ``rate`` is in hundredths of a percent. Both halves are always equal."""

    def part(of: int) -> int:
        exact = Decimal(taxable) * rate / of
        return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))

    if seller_state == buyer_state:
        return Tax(part(20_000), part(20_000), 0)
    return Tax(0, 0, part(10_000))
