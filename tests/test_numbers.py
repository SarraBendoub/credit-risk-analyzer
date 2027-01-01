"""The French amount parser, on the formats found in the sample documents."""

from decimal import Decimal

import pytest

from credit_risk.pipeline.numbers import AmountError, parse_amount


@pytest.mark.parametrize(
    ("text", "value"),
    [
        # Spaces between thousands (Land'Or, Office Plast, most documents).
        ("6 086 550", "6086550"),
        ("0", "0"),
        ("577", "577"),
        ("-1257453", "-1257453"),  # no thousands separator (OCR)
        # Non-breaking and narrow spaces, as some PDFs write them.
        ("6 086 550", "6086550"),
        ("6 086 550", "6086550"),
        # Decimal comma: the dinar has 3 decimals (SFBT).
        ("5 577 515,245", "5577515.245"),
        ("0,000", "0"),
        # Decimal point (Telnet).
        ("90 176.200", "90176.2"),
        ("0.000", "0"),
        ("1.234", "1.234"),  # one separator is always the decimal one
        # Points between thousands with a decimal comma, in the same Telnet table.
        ("12.130.800,000", "12130800"),
        ("14 680 107,717", "14680107.717"),
        # And the reverse.
        ("12,130,800.5", "12130800.5"),
        # A separator repeated without decimals is a thousands separator.
        ("1.234.567", "1234567"),
        # Negatives.
        ("-13", "-13"),
        ("-460 477", "-460477"),
        ("- 937 119.928", "-937119.928"),  # space after the minus (Telnet)
        ("−460 477", "-460477"),  # minus sign
        ("–460 477", "-460477"),  # en dash
        ("(4 020 398)", "-4020398"),  # Land'Or, SAH, Sotuver
        ("( 4 020 398 )", "-4020398"),
        ("<1 470 834>", "-1470834"),  # Somocer, Unimed
        ("<756>", "-756"),
        # A dash alone is zero (SAH, Sotuver, Somocer).
        ("-", "0"),
        ("–", "0"),
        ("—", "0"),
        # Spaces around the cell text.
        ("  6 086 550 \n", "6086550"),
        # The largest amount accepted: larger ones are two amounts in one cell.
        ("9 999 999 999 999,999", "9999999999999.999"),
    ],
)
def test_amounts(text, value):
    assert parse_amount(text) == Decimal(value)


def test_the_value_keeps_its_decimals_exactly():
    # Decimal, not float: 0.1 + 0.2 must stay 0.3 when totals are checked.
    assert parse_amount("0,100") + parse_amount("0,200") == Decimal("0.3")


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("()", "no digits"),
        ("abc", "unexpected characters"),
        ("1 000 DT", "unexpected characters"),
        ("12 %", "unexpected characters"),
        ("II.1", "unexpected characters"),  # a note reference
        ("1 000 (*)", "unexpected characters"),
        ("1 ,5", "unexpected characters"),  # space next to the decimal separator
        ("1, 234", "unexpected characters"),
        ("(-5)", "two negative signs"),
        ("1,234,56", "thousands groups are not 3 digits"),
        ("12.13.800", "thousands groups are not 3 digits"),
        ("1.234,5,6", "two decimal separators"),
        # Two amounts that ended up in one cell must not become one number.
        ("1 177 318 8 860", "thousands groups are not 3 digits"),
        ("1214 688", "thousands groups are not 3 digits"),
        # Printed this way in the PDFs. Telnet forgot the decimal point: the same row reads
        # "-1 375.600" in the other columns, so accepting it would be 1000 times too much.
        ("-1 375600", "thousands groups are not 3 digits"),
        ("-1777 548", "thousands groups are not 3 digits"),  # Office Plast
        # Two columns that Docling put in one cell (SAH cash flow statement).
        ("27 365 207 28 052 359", "thousands groups are not 3 digits"),
        ("(5 453 688) 51 039 811", "unexpected characters"),
        # Two columns in one cell whose groups all have 3 digits (Air Liquide scan).
        ("149 458 965 138 358 240", "too large"),
        ("21 718 975 561 292", "too large"),  # One Tech, two rows in one cell
        ("1 000 000 000 000 000", "too large"),
        ("(1 000 000 000 000 000)", "too large"),
    ],
)
def test_text_that_is_not_an_amount_raises_a_clear_error(text, reason):
    with pytest.raises(AmountError, match=reason) as error:
        parse_amount(text)
    assert error.value.text == text
    assert repr(text) in str(error.value)


def test_the_error_is_a_value_error():
    # Callers that only know ValueError still catch it.
    with pytest.raises(ValueError):
        parse_amount("abc")
