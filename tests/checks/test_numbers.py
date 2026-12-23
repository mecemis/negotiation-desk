from decimal import Decimal

import pytest

from negotiation_desk.checks.numbers import find_numbers, numbers_in, parse_amount, redact_amounts


@pytest.mark.parametrize(
    "text",
    [
        "200.000 €", "€200,000", "200k EUR", "200000", "200 000 euro", "EUR 200,000.00", "200.000,00 €",
        "200 bin euro", "200 Tsd. EUR", "200 Tsd EUR", "200 TEUR", "0.2 million EUR", "at most 200,000 euros",
    ],
)  # fmt: skip
def test_parse_amount_reads_local_formats(text):
    assert parse_amount(text) == 20_000_000


@pytest.mark.parametrize(("text", "cents"), [("955.50", 95_550), ("955,5", 95_550), ("1.008", 100_800)])
def test_parse_amount_keeps_small_decimals(text, cents):
    assert parse_amount(text) == cents


@pytest.mark.parametrize("text", ["", "a lot", "between 100 and 200 EUR", "0 EUR"])
def test_parse_amount_refuses_unclear_text(text):
    assert parse_amount(text) is None


def test_numbers_in_finds_every_number():
    assert numbers_in("1,008 EUR for 200 units in 15 days") == [Decimal(1008), Decimal(200), Decimal(15)]


def test_units_are_recognised():
    found = [
        (n.value, n.unit) for n in find_numbers("€900, 15-day delivery, 24 months, 3 years, 5%, 200 units")
    ]
    assert found == [
        (Decimal(900), "money"),
        (Decimal(15), "days"),
        (Decimal(24), "months"),
        (Decimal(36), "months"),
        (Decimal(5), "percent"),
        (Decimal(200), None),
    ]


@pytest.mark.parametrize("amount", ["200.000 €", "€200,000", "200k", "200000 EUR", "200 000 euro"])
def test_redaction_removes_the_amount_in_any_format(amount):
    redacted = redact_amounts(f"No, {amount} is too much", [20_000_000])
    assert "[amount]" in redacted
    assert "200" not in redacted
    assert redacted.endswith("is too much")


def test_redaction_leaves_other_numbers_alone():
    assert redact_amounts("200 laptops in 20 days", [20_000_000, 100_000]) == "200 laptops in 20 days"
