"""Data models for the calculator."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class HouseholdScenario:
    """Represents a household scenario (benefit assumptions + household size)."""

    key: str
    label: str
    filing_status: str  # "Single", "HoH", "MFJ", "MFS"
    people: int
    dependents: int
    snap_monthly: float
    insurance_status_label: str
    dual_income: bool


@dataclass(frozen=True)
class CountyExpenses:
    """Monthly median expense values for a county."""

    MedianIncome: float
    EmpSubInsSingle: float
    EmpSubInsFamily: float
    MedHomeCost: float
    HomeIns: float
    Rent_1BR: float
    Rent_2BR: float
    Rent_3BR: float
    Power: float
    Water: float
    CarIns: float
    RentIns: float
    Cell_1line: float
    Cell_2line: float
    Cell_3line: float
    Cell_4line: float
    Groceries_1p: float
    Groceries_2p: float
    Groceries_3p: float
    Groceries_4p: float
    Gas: float
    Daycare_1child: float
    Daycare_2child: float


@dataclass(frozen=True)
class CalcInputs:
    """All inputs needed to run a calculation."""

    county_name: str
    scenario: HouseholdScenario
    housing_choice: str  # "1BR", "2BR", "3BR"
    annual_income: float
    insurance_monthly: float
    parent1_income: float
    parent2_income: float
    daycare_children: int
    internet_monthly: float = 0.0
    cell_monthly: float = 0.0
    housing_mode: str = "rent"  # "rent" or "own"
    home_price: float = 0.0
    mortgage_years: int = 30
    down_payment_mode: str = "percent"  # "percent" or "amount"
    down_payment_value: float = 0.0
    mortgage_rate_annual: float = 0.0  # percent
    pmi_rate_annual: float = 0.0  # percent of original loan amount per year
    home_insurance_monthly: float = 0.0
    property_tax_monthly: float = 0.0


@dataclass(frozen=True)
class CalcOutputs:
    """All computed outputs for display and export."""

    annual_income: float
    monthly_gross: float
    fed_monthly: float
    al_monthly: float
    ss_monthly: float
    medicare_monthly: float
    addl_medicare_monthly: float
    payroll_total_monthly: float
    effective_fed_rate: float
    effective_al_rate: float
    effective_ss_rate: float
    effective_medicare_rate: float
    effective_total_tax_rate: float
    snap_monthly: float
    insurance_monthly: float
    net_resources: float
    rent: float
    housing_monthly: float
    power: float
    water: float
    internet: float
    utilities_total: float
    car_insurance: float
    renters_insurance: float
    cell: float
    groceries: float
    gas: float
    daycare: float
    mortgage_pi_monthly: float
    pmi_monthly: float
    home_insurance_monthly: float
    property_tax_monthly: float
    down_payment_amount: float
    loan_amount: float
    total_home_paid: float
    total_expenses: float
    remaining: float


CountyExpenseMap = Dict[str, CountyExpenses]
