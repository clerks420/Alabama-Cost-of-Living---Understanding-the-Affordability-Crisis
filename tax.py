"""Tax calculation helpers."""
from __future__ import annotations

from typing import Iterable, List, Optional, Tuple

Bracket = Tuple[Optional[float], float]


FED_BRACKETS_SINGLE: List[Bracket] = [
    (11_925, 0.10),
    (48_475, 0.12),
    (103_350, 0.22),
    (197_300, 0.24),
    (250_525, 0.32),
    (626_350, 0.35),
    (None, 0.37),
]

FED_BRACKETS_HOH: List[Bracket] = [
    (17_000, 0.10),
    (64_850, 0.12),
    (103_350, 0.22),
    (197_300, 0.24),
    (250_500, 0.32),
    (626_350, 0.35),
    (None, 0.37),
]

FED_BRACKETS_MFJ: List[Bracket] = [
    (23_850, 0.10),
    (96_950, 0.12),
    (206_700, 0.22),
    (394_600, 0.24),
    (501_050, 0.32),
    (751_600, 0.35),
    (None, 0.37),
]

FED_BRACKETS_MFS: List[Bracket] = [
    (11_925, 0.10),
    (48_475, 0.12),
    (103_350, 0.22),
    (197_300, 0.24),
    (250_525, 0.32),
    (375_800, 0.35),
    (None, 0.37),
]


def progressive_tax(income: float, brackets: Iterable[Bracket]) -> float:
    """Compute tax owed with progressive brackets.

    Args:
        income: Annual taxable income.
        brackets: Iterable of (cap, rate) where cap is the upper bound
            for that bracket, or None for the final bracket.

    Returns:
        Total tax owed for the given income.
    """
    if income <= 0:
        return 0.0

    tax = 0.0
    last_cap = 0.0
    for cap, rate in brackets:
        if cap is None:
            taxable = max(0.0, income - last_cap)
            tax += taxable * rate
            break
        if income <= cap:
            taxable = max(0.0, income - last_cap)
            tax += taxable * rate
            break
        taxable = cap - last_cap
        tax += taxable * rate
        last_cap = cap
    return tax


def alabama_income_tax(income: float) -> float:
    """Simplified Alabama income tax (annual)."""
    if income <= 0:
        return 0.0
    if income <= 500:
        return income * 0.02
    if income <= 3000:
        return 10.0 + (income - 500) * 0.04
    return 110.0 + 0.05 * (income - 3000)


def federal_income_tax(income: float, filing_status: str) -> float:
    """Simplified federal income tax (annual)."""
    key = filing_status.strip().lower()
    if key in {"hoh", "head of household"}:
        return progressive_tax(income, FED_BRACKETS_HOH)
    if key in {"mfj", "married filing jointly", "married filing joint"}:
        return progressive_tax(income, FED_BRACKETS_MFJ)
    if key in {"mfs", "married filing separately", "married filing separate"}:
        return progressive_tax(income, FED_BRACKETS_MFS)
    return progressive_tax(income, FED_BRACKETS_SINGLE)


def payroll_taxes_monthly(income: float) -> Tuple[float, float, float, float]:
    """Compute monthly payroll taxes with required rounding.

    Returns (ss_monthly, medicare_monthly, addl_medicare_monthly, total_monthly).
    """
    if income <= 0:
        return 0.0, 0.0, 0.0, 0.0

    wage_base = 184_500
    ss_annual = min(income, wage_base) * 0.062
    medicare_annual = income * 0.0145
    addl_medicare_annual = max(0.0, income - 200_000) * 0.009

    ss_monthly = round(ss_annual / 12.0, 2)
    medicare_monthly = round(medicare_annual / 12.0, 2)
    addl_medicare_monthly = round(addl_medicare_annual / 12.0, 2)
    total_monthly = round(ss_monthly + medicare_monthly + addl_medicare_monthly, 2)
    return ss_monthly, medicare_monthly, addl_medicare_monthly, total_monthly


def payroll_taxes_annual(income: float) -> Tuple[float, float, float, float]:
    """Compute annual payroll taxes without monthly rounding."""
    if income <= 0:
        return 0.0, 0.0, 0.0, 0.0

    wage_base = 184_500
    ss_annual = min(income, wage_base) * 0.062
    medicare_annual = income * 0.0145
    addl_medicare_annual = max(0.0, income - 200_000) * 0.009
    total_annual = ss_annual + medicare_annual + addl_medicare_annual
    return ss_annual, medicare_annual, addl_medicare_annual, total_annual
