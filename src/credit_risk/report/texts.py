"""Numbers written one way in the report: amounts in dinars with spaces between thousands,
ratios as "1.33x" or "12.5 %", with a decimal comma in French."""

from decimal import Decimal

from credit_risk.ui.texts import FRENCH


def amount_text(value: Decimal | float) -> str:
    """An amount in dinars, rounded to the dinar: -150229.4 -> "-150 229"."""
    rounded = round(Decimal(str(value)))
    text = f"{abs(rounded):,}".replace(",", " ")
    return f"-{text}" if rounded < 0 else text


def ratio_text(value: float, unit: str, language: str) -> str:
    if unit == "amount":
        return f"{amount_text(value)} TND"
    shown = f"{value:.2f}x" if unit == "ratio" else f"{value * 100:.1f} %"
    return shown.replace(".", ",") if language == FRENCH else shown


def change_text(change: float | None, language: str) -> str:
    """A change as a signed percentage: "+12.5 %", "-30,0 %"; empty without one."""
    if change is None:
        return ""
    shown = f"{change * 100:+.1f} %"
    return shown.replace(".", ",") if language == FRENCH else shown
