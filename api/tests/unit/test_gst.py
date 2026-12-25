"""P8.1: GST numbers, financial years, and sums that are exact to the paisa."""

from __future__ import annotations

from datetime import date

import pytest

from app.core import gst
from app.services.billing.paper import rupees
from app.services.billing.register import band
from app.services.support.contracts import _year_after


@pytest.mark.parametrize("known", ["27AAPFU0939F1ZV", "29AAGCB7383J1Z4", "24AAACC1206D1ZM"])
def test_a_real_gst_number_passes_and_one_wrong_letter_does_not(known: str) -> None:
    assert gst.is_gstin(known)
    for at in range(len(known)):
        for other in "0A7Z":
            changed = known[:at] + other + known[at + 1 :]
            assert gst.is_gstin(changed) == (changed == known), changed


@pytest.mark.parametrize("bad", ["", "27AAPFU0939F1Z", "99AAPFU0939F1ZV", "27aapfu0939f1zv"])
def test_what_is_not_a_gst_number(bad: str) -> None:
    assert not gst.is_gstin(bad)


def test_the_financial_year_starts_in_april() -> None:
    days = (date(2027, 3, 31), date(2027, 4, 1), date(2099, 12, 1), date(2000, 1, 1))
    assert [gst.year_of(d) for d in days] == ["26-27", "27-28", "99-00", "99-00"]


@pytest.mark.parametrize(
    ("taxable", "rate", "half", "whole"),
    [
        (841_500, 1800, 75_735, 151_470),
        (3, 1800, 0, 1),  # 0.27 each, 0.54 together
        (50, 1000, 3, 5),  # 2.5 rounds up
        (10**12, 1800, 90_000_000_000, 180_000_000_000),
        (841_500, 0, 0, 0),
    ],
)
def test_tax_by_state(taxable: int, rate: int, half: int, whole: int) -> None:
    assert gst.tax(taxable, rate, "29", "29") == gst.Tax(half, half, 0)
    assert gst.tax(taxable, rate, "29", "27") == gst.Tax(0, 0, whole)


def test_the_tax_beside_cgst_has_two_names() -> None:
    assert [gst.state_tax(x) for x in ("29", "07", "34", "04", "35")] == [
        "SGST", "SGST", "SGST", "UTGST", "UTGST",
    ]  # fmt: skip


def test_a_year_of_maintenance_that_starts_on_29_february() -> None:
    assert _year_after(date(2028, 2, 29)) == date(2029, 2, 27)  # so the next starts on the 28th
    assert _year_after(date(2027, 3, 1)) == date(2028, 2, 29)


def test_ageing_bands_at_their_edges() -> None:
    days = (-5, 0, 1, 30, 31, 60, 61, 90, 91)
    assert [band(d) for d in days] == [
        "not_due", "not_due", "to_30", "to_30", "to_60", "to_60", "to_90", "to_90", "over_90",
    ]  # fmt: skip


def test_rupees_are_grouped_the_indian_way() -> None:
    sums = (0, 5, 99_999, 100_000, 12_345_678, 1_234_567_890)
    assert [rupees(x) for x in sums] == [
        "0.00", "0.05", "999.99", "1,000.00", "1,23,456.78", "1,23,45,678.90",
    ]  # fmt: skip
