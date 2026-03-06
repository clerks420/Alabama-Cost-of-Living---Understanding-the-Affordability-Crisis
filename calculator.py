"""Core calculation logic (pure functions)."""
from __future__ import annotations

import math
from typing import Dict

from models import CalcInputs, CalcOutputs, CountyExpenses
from tax import alabama_income_tax, federal_income_tax, payroll_taxes_annual, payroll_taxes_monthly

# SNAP (FY 2026) - 48 states/DC gross monthly income limit at 130% FPL
SNAP_130_GROSS_LIMIT = {
    1: 1696.0,
    2: 2292.0,
    3: 2888.0,
    4: 3483.0,
}

# ACA Medicaid expansion - 138% FPL monthly gross income limit (2025 FPL)
MEDICAID_138_GROSS_LIMIT = {
    1: 1800.0,
    2: 2432.0,
    3: 3065.0,
    4: 3697.0,
}

# SNAP (FY 2026) - Estimated average monthly benefit by household size
SNAP_AVG_BENEFIT = {
    1: 204.0,
    2: 370.0,
    3: 588.0,
    4: 715.0,
}


HOUSING_MAP = {
    "1 Bedroom": "Rent_1BR",
    "2 Bedroom": "Rent_2BR",
    "3 Bedroom": "Rent_3BR",
}


def clamp_people(people: int) -> int:
    """Clamp people count to 1..4 for groceries."""
    return max(1, min(4, people))


def select_groceries(exp: CountyExpenses, people: int) -> float:
    """Select grocery cost based on household size."""
    p = clamp_people(people)
    return getattr(exp, f"Groceries_{p}p")


def select_rent(exp: CountyExpenses, housing_choice: str) -> float:
    """Select rent based on housing choice label."""
    key = HOUSING_MAP.get(housing_choice, "Rent_2BR")
    return getattr(exp, key)


def select_daycare(exp: CountyExpenses, daycare_children: int) -> float:
    """Select daycare based on children in daycare."""
    if daycare_children <= 0:
        return 0.0
    if daycare_children == 1:
        return exp.Daycare_1child
    return exp.Daycare_2child


def _snap_household_size(people: int) -> int:
    return max(1, min(4, people))


def estimate_snap_monthly(monthly_gross: float, people: int) -> float:
    """Estimate SNAP monthly benefit using FY 2026 130% FPL and avg benefit tables."""
    size = _snap_household_size(people)
    if monthly_gross <= SNAP_130_GROSS_LIMIT[size]:
        return SNAP_AVG_BENEFIT[size]
    return 0.0


def _sum_payroll_for_parents(parent1_income: float, parent2_income: float) -> tuple[float, float, float, float]:
    ss_1, med_1, addl_1, _ = payroll_taxes_monthly(parent1_income)
    ss_2, med_2, addl_2, _ = payroll_taxes_monthly(parent2_income)
    ss_total = round(ss_1 + ss_2, 2)
    med_total = round(med_1 + med_2, 2)
    addl_total = round(addl_1 + addl_2, 2)
    payroll_total = round(ss_total + med_total + addl_total, 2)
    return ss_total, med_total, addl_total, payroll_total


def _sum_payroll_annual_for_parents(parent1_income: float, parent2_income: float) -> tuple[float, float, float, float]:
    ss_1, med_1, addl_1, _ = payroll_taxes_annual(parent1_income)
    ss_2, med_2, addl_2, _ = payroll_taxes_annual(parent2_income)
    ss_total = ss_1 + ss_2
    med_total = med_1 + med_2
    addl_total = addl_1 + addl_2
    payroll_total = ss_total + med_total + addl_total
    return ss_total, med_total, addl_total, payroll_total


def _compute_down_payment_amount(
    home_price: float, down_payment_mode: str, down_payment_value: float
) -> float:
    """Compute down payment in dollars based on mode."""
    if down_payment_mode == "amount":
        return max(0.0, min(home_price, down_payment_value))
    pct = max(0.0, down_payment_value) / 100.0
    return max(0.0, min(home_price, home_price * pct))


def _mortgage_payment_monthly(loan_amount: float, annual_rate_percent: float, years: int) -> float:
    """Monthly principal+interest for a fixed-rate loan."""
    if loan_amount <= 0 or years <= 0:
        return 0.0
    monthly_rate = max(0.0, annual_rate_percent) / 100.0 / 12.0
    periods = years * 12
    if monthly_rate == 0.0:
        return loan_amount / periods
    numerator = loan_amount * monthly_rate
    denominator = 1 - math.pow(1 + monthly_rate, -periods)
    return numerator / denominator


def calculate(inputs: CalcInputs, county_expenses: Dict[str, CountyExpenses]) -> CalcOutputs:
    """Run full calculation based on inputs and county data."""
    if inputs.county_name not in county_expenses:
        raise KeyError(f"Missing county data: {inputs.county_name}")

    exp = county_expenses[inputs.county_name]
    annual_income = max(0.0, inputs.annual_income)
    monthly_gross = annual_income / 12.0

    filing_status = inputs.scenario.filing_status
    if filing_status == "MFS" and inputs.parent2_income > 0:
        fed_annual = (
            federal_income_tax(inputs.parent1_income, "MFS")
            + federal_income_tax(inputs.parent2_income, "MFS")
        )
        al_annual = alabama_income_tax(inputs.parent1_income) + alabama_income_tax(inputs.parent2_income)
    else:
        fed_annual = federal_income_tax(annual_income, filing_status)
        al_annual = alabama_income_tax(annual_income)

    fed_monthly = fed_annual / 12.0
    al_monthly = al_annual / 12.0

    if inputs.parent2_income > 0:
        ss_m, medicare_m, addl_m, payroll_total = _sum_payroll_for_parents(
            inputs.parent1_income, inputs.parent2_income
        )
        ss_a, medicare_a, addl_a, payroll_a = _sum_payroll_annual_for_parents(
            inputs.parent1_income, inputs.parent2_income
        )
    else:
        ss_m, medicare_m, addl_m, payroll_total = payroll_taxes_monthly(annual_income)
        ss_a, medicare_a, addl_a, payroll_a = payroll_taxes_annual(annual_income)

    snap_monthly = estimate_snap_monthly(monthly_gross, inputs.scenario.people)
    insurance_monthly = max(0.0, inputs.insurance_monthly)

    if annual_income > 0:
        effective_fed = fed_annual / annual_income
        effective_al = al_annual / annual_income
        effective_ss = ss_a / annual_income
        effective_medicare = (medicare_a + addl_a) / annual_income
        effective_total = (fed_annual + al_annual + payroll_a) / annual_income
    else:
        effective_fed = effective_al = effective_ss = effective_medicare = effective_total = 0.0

    net_resources = (
        monthly_gross
        - fed_monthly
        - al_monthly
        - ss_m
        - medicare_m
        - addl_m
        - insurance_monthly
        + snap_monthly
    )

    rent = select_rent(exp, inputs.housing_choice)
    internet = inputs.internet_monthly
    utilities_total = exp.Power + exp.Water + internet
    groceries = select_groceries(exp, inputs.scenario.people)
    gas = exp.Gas
    daycare = select_daycare(exp, inputs.daycare_children)
    cell = inputs.cell_monthly

    housing_monthly = rent
    mortgage_pi_monthly = 0.0
    pmi_monthly = 0.0
    home_insurance_monthly = 0.0
    property_tax_monthly = 0.0
    down_payment_amount = 0.0
    loan_amount = 0.0
    total_home_paid = 0.0
    renters_insurance = exp.RentIns

    if inputs.housing_mode == "own":
        home_price = max(0.0, inputs.home_price)
        down_payment_amount = _compute_down_payment_amount(
            home_price, inputs.down_payment_mode, max(0.0, inputs.down_payment_value)
        )
        loan_amount = max(0.0, home_price - down_payment_amount)
        mortgage_pi_monthly = _mortgage_payment_monthly(
            loan_amount, inputs.mortgage_rate_annual, inputs.mortgage_years
        )
        if home_price > 0 and down_payment_amount < (0.20 * home_price):
            pmi_monthly = (max(0.0, inputs.pmi_rate_annual) / 100.0 * loan_amount) / 12.0
        home_insurance_monthly = max(0.0, inputs.home_insurance_monthly)
        property_tax_monthly = max(0.0, inputs.property_tax_monthly)
        housing_monthly = mortgage_pi_monthly + pmi_monthly + home_insurance_monthly + property_tax_monthly
        renters_insurance = 0.0
        total_home_paid = mortgage_pi_monthly * (inputs.mortgage_years * 12) + down_payment_amount

    total_expenses = (
        housing_monthly
        + utilities_total
        + exp.CarIns
        + renters_insurance
        + cell
        + groceries
        + gas
        + daycare
    )
    remaining = net_resources - total_expenses

    return CalcOutputs(
        annual_income=annual_income,
        monthly_gross=monthly_gross,
        fed_monthly=fed_monthly,
        al_monthly=al_monthly,
        ss_monthly=ss_m,
        medicare_monthly=medicare_m,
        addl_medicare_monthly=addl_m,
        payroll_total_monthly=payroll_total,
        effective_fed_rate=effective_fed,
        effective_al_rate=effective_al,
        effective_ss_rate=effective_ss,
        effective_medicare_rate=effective_medicare,
        effective_total_tax_rate=effective_total,
        snap_monthly=snap_monthly,
        insurance_monthly=insurance_monthly,
        net_resources=net_resources,
        rent=rent,
        housing_monthly=housing_monthly,
        power=exp.Power,
        water=exp.Water,
        internet=internet,
        utilities_total=utilities_total,
        car_insurance=exp.CarIns,
        renters_insurance=renters_insurance,
        cell=cell,
        groceries=groceries,
        gas=gas,
        daycare=daycare,
        mortgage_pi_monthly=mortgage_pi_monthly,
        pmi_monthly=pmi_monthly,
        home_insurance_monthly=home_insurance_monthly,
        property_tax_monthly=property_tax_monthly,
        down_payment_amount=down_payment_amount,
        loan_amount=loan_amount,
        total_home_paid=total_home_paid,
        total_expenses=total_expenses,
        remaining=remaining,
    )
