"""Tkinter UI for the calculator."""
from __future__ import annotations

import csv
import dataclasses
import sys
import json
import webbrowser
from pathlib import Path
from tkinter import messagebox
from typing import Dict, List, Optional, Tuple

import tkinter as tk
from tkinter import ttk, filedialog

import updater
from calculator import MEDICAID_138_GROSS_LIMIT, SNAP_130_GROSS_LIMIT, SNAP_AVG_BENEFIT, calculate, estimate_snap_monthly
from models import CalcInputs, CalcOutputs, CountyExpenses, HouseholdScenario


LOGO_PATH = updater.get_resource_path("BCDlogo.png")
_COUNTY_FIELDS = {f.name for f in dataclasses.fields(CountyExpenses)}
ASSUMPTIONS_VERSION = "Assumptions: SNAP FY2026, Federal brackets TY2025, simplified model."
WINDOW_GEOMETRY_COMPACT = "1024x860"
WINDOW_GEOMETRY_EXPANDED = "1024x1280"
_AL_AVG_HOME_INS_MONTHLY = 212.0  # Alabama statewide avg ~$2,540/yr (2025)
_AL_AVG_INTERNET_MONTHLY = 72.0   # Alabama statewide avg broadband (no county data available)
# Per-line cell plan rates (national carrier averages, applied statewide)
_CELL_PLAN_RATES: Dict[int, float] = {1: 65.0, 2: 100.0, 3: 125.0, 4: 140.0}
# Federal minimum wage history — (YYYY-MM effective date, $/hr)
_FED_MIN_WAGE_STEPS: List[Tuple[str, float]] = [
    ("1996-10", 4.75), ("1997-09", 5.15),
    ("2007-07", 5.85), ("2008-07", 6.55), ("2009-07", 7.25),
]


def _fed_min_wage_at(ym: str) -> float:
    """Return the federal minimum wage ($/hr) in effect for a given YYYY-MM."""
    rate = _FED_MIN_WAGE_STEPS[0][1]
    for step_ym, step_rate in _FED_MIN_WAGE_STEPS:
        if ym >= step_ym:
            rate = step_rate
        else:
            break
    return rate


def _format_currency(value: float) -> str:
    return f"${value:,.2f}"


def _format_percent(value: float) -> str:
    return f"{value * 100:.2f}%"


def _load_county_expenses() -> Tuple[Dict[str, CountyExpenses], Dict[str, List[str]]]:
    raw = json.loads(updater.get_data_path("expenses_al_counties.json").read_text(encoding="utf-8-sig"))
    data: Dict[str, CountyExpenses] = {}
    quality_issues: Dict[str, List[str]] = {}
    required_defaults = {
        "MedHomeCost": 0.0,
        "HomeIns": 0.0,
        "MedianIncome": 0.0,
        "EmpSubInsSingle": 0.0,
        "EmpSubInsFamily": 0.0,
        "Cell_1line": _CELL_PLAN_RATES[1],
        "Cell_2line": _CELL_PLAN_RATES[2],
        "Cell_3line": _CELL_PLAN_RATES[3],
        "Cell_4line": _CELL_PLAN_RATES[4],
    }
    critical_fields = [
        "MedianIncome",
        "Rent_1BR",
        "Rent_2BR",
        "Rent_3BR",
        "Power",
        "Water",
        "CarIns",
        "Cell_1line",
        "Cell_2line",
        "Cell_3line",
        "Cell_4line",
        "Groceries_1p",
        "Groceries_2p",
        "Groceries_3p",
        "Groceries_4p",
        "Gas",
        "MedHomeCost",
        "HomeIns",
    ]
    for name, vals in raw.items():
        for key, default_value in required_defaults.items():
            vals.setdefault(key, default_value)
        issues: List[str] = []
        for field in critical_fields:
            value = vals.get(field)
            if value is None:
                issues.append(f"{field}=missing")
            elif isinstance(value, (int, float)) and value == 0:
                issues.append(f"{field}=0")
        cleaned = {k: (0.0 if v is None else v) for k, v in vals.items() if k in _COUNTY_FIELDS}
        data[name] = CountyExpenses(**cleaned)
        if issues:
            quality_issues[name] = issues
    return data, quality_issues


def _load_scenarios() -> List[HouseholdScenario]:
    raw = json.loads(updater.get_data_path("household_scenarios.json").read_text(encoding="utf-8-sig"))
    scenarios = [HouseholdScenario(**item) for item in raw]
    return scenarios


class App(ttk.Frame):
    """Main application frame."""

    def __init__(self, master: tk.Tk) -> None:
        super().__init__(master)
        self.master = master
        self.county_expenses, self.county_quality_issues = _load_county_expenses()
        self.scenarios = _load_scenarios()
        self.scenario_by_label = {s.label: s for s in self.scenarios}
        self._debounce_id: Optional[str] = None
        self._suspend_recalc = False
        self._is_recalculating = False
        self._user_has_interacted = False
        self._results_visible = False
        self._last_outputs: Optional[CalcOutputs] = None

        self._build_vars()
        self._build_ui()
        self._refresh_data_quality_message()
        self._bind_live_updates()
        self.reset_defaults()

    def _build_vars(self) -> None:
        self.var_county = tk.StringVar()
        self.var_scenario = tk.StringVar()
        self.var_housing = tk.StringVar()
        self.var_housing_mode = tk.StringVar(value="rent")
        self.var_daycare_children = tk.StringVar()

        self.var_income_mode = tk.StringVar(value="annual")
        self.var_annual_income = tk.StringVar()
        self.var_hourly_wage = tk.StringVar()
        self.var_hours_week = tk.StringVar(value="40")
        self.var_weeks_year = tk.StringVar(value="52")

        self.var_income_mode_2 = tk.StringVar(value="annual")
        self.var_annual_income_2 = tk.StringVar()
        self.var_hourly_wage_2 = tk.StringVar()
        self.var_hours_week_2 = tk.StringVar(value="40")
        self.var_weeks_year_2 = tk.StringVar(value="52")

        self.var_insurance_mode = tk.StringVar(value="medicaid")
        self.var_insurance_type = tk.StringVar(value="single")
        self.var_emp_sub = tk.StringVar()
        self.var_marketplace = tk.StringVar()
        self.var_cell_lines = tk.StringVar(value="1")
        self.var_cell_cost = tk.StringVar()
        self.var_internet_cost = tk.StringVar()
        self.var_home_price = tk.StringVar()
        self.var_mortgage_years = tk.StringVar(value="30")
        self.var_down_payment_mode = tk.StringVar(value="percent")
        self.var_down_payment_value = tk.StringVar(value="20")
        self.var_mortgage_rate = tk.StringVar(value="6.50")
        self.var_pmi_rate = tk.StringVar(value="0.80")
        self.var_home_insurance = tk.StringVar()
        self.var_property_tax = tk.StringVar(value="0.00")

        self.var_error = tk.StringVar()
        self.var_data_quality = tk.StringVar()
        self.var_assumptions = tk.StringVar(value=ASSUMPTIONS_VERSION)
        self.var_results_hint = tk.StringVar(value="Select inputs to see results.")

        # Output vars
        self.out_annual_income = tk.StringVar()
        self.out_monthly_gross = tk.StringVar()
        self.out_fed_tax = tk.StringVar()
        self.out_al_tax = tk.StringVar()
        self.out_ss = tk.StringVar()
        self.out_medicare = tk.StringVar()
        self.out_payroll_total = tk.StringVar()
        self.out_eff_fed = tk.StringVar()
        self.out_eff_al = tk.StringVar()
        self.out_eff_ss = tk.StringVar()
        self.out_eff_medicare = tk.StringVar()
        self.out_eff_total = tk.StringVar()
        self.out_snap = tk.StringVar()
        self.out_insurance = tk.StringVar()
        self.out_net_resources = tk.StringVar()
        self.out_rent = tk.StringVar()
        self.out_housing_cost = tk.StringVar()
        self.out_mortgage_pi = tk.StringVar()
        self.out_pmi = tk.StringVar()
        self.out_home_insurance = tk.StringVar()
        self.out_property_tax = tk.StringVar()
        self.out_down_payment = tk.StringVar()
        self.out_loan_amount = tk.StringVar()
        self.out_total_home_paid = tk.StringVar()
        self.out_power = tk.StringVar()
        self.out_water = tk.StringVar()
        self.out_internet = tk.StringVar()
        self.out_utilities_total = tk.StringVar()
        self.out_car_insurance = tk.StringVar()
        self.out_renters_insurance = tk.StringVar()
        self.out_cell = tk.StringVar()
        self.out_groceries = tk.StringVar()
        self.out_gas = tk.StringVar()
        self.out_daycare = tk.StringVar()
        self.out_total_expenses = tk.StringVar()
        self.out_remaining = tk.StringVar()
        self.var_cliff_warning = tk.StringVar()

    def _build_ui(self) -> None:
        self.master.title("Alabama Cost of Living & Benefit Cliff Calculator")
        self.pack(fill="both", expand=True)

        self.columnconfigure(0, weight=1)

        self.notebook = ttk.Notebook(self)
        self.notebook.grid(row=0, column=0, sticky="nsew", padx=12, pady=10)
        self.rowconfigure(0, weight=1)

        calc_tab = ttk.Frame(self.notebook)
        self.notebook.add(calc_tab, text="Calculator")
        calc_tab.columnconfigure(0, weight=1)

        calc_tab.rowconfigure(0, weight=1)

        _scroll_canvas = tk.Canvas(calc_tab, highlightthickness=0)
        _vscroll = ttk.Scrollbar(calc_tab, orient="vertical", command=_scroll_canvas.yview)
        _scroll_canvas.configure(yscrollcommand=_vscroll.set)
        _scroll_canvas.grid(row=0, column=0, sticky="nsew")
        _vscroll.grid(row=0, column=1, sticky="ns")

        scroll_frame = ttk.Frame(_scroll_canvas)
        scroll_frame.columnconfigure(0, weight=1)
        _win_id = _scroll_canvas.create_window((0, 0), window=scroll_frame, anchor="nw")

        scroll_frame.bind(
            "<Configure>",
            lambda e: _scroll_canvas.configure(scrollregion=_scroll_canvas.bbox("all")),
        )
        _scroll_canvas.bind(
            "<Configure>",
            lambda e: _scroll_canvas.itemconfig(_win_id, width=e.width),
        )

        def _on_mousewheel(event):
            # macOS trackpad/mouse reports delta in smaller units than Windows
            if sys.platform == "darwin":
                _scroll_canvas.yview_scroll(int(-1 * event.delta), "units")
            else:
                _scroll_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        _scroll_canvas.bind_all("<MouseWheel>", _on_mousewheel)
        self._scroll_canvas = _scroll_canvas

        if LOGO_PATH.exists():
            self.logo_image = tk.PhotoImage(file=str(LOGO_PATH))
            logo_label = ttk.Label(scroll_frame, image=self.logo_image)
            logo_label.grid(row=0, column=0, sticky="n", padx=12, pady=6)
        else:
            self.logo_image = None

        input_frame = ttk.LabelFrame(scroll_frame, text="Inputs")
        input_frame.grid(row=1, column=0, sticky="ew", padx=12, pady=10)
        input_frame.columnconfigure(1, weight=1)

        # County
        ttk.Label(input_frame, text="County").grid(row=0, column=0, sticky="w", padx=8, pady=4)
        counties = sorted(self.county_expenses.keys())
        self.combo_county = ttk.Combobox(
            input_frame, textvariable=self.var_county, values=counties, state="readonly"
        )
        self.combo_county.grid(row=0, column=1, sticky="ew", padx=8, pady=4)

        # Scenario
        ttk.Label(input_frame, text="Household scenario").grid(
            row=1, column=0, sticky="w", padx=8, pady=4
        )
        scenario_labels = [s.label for s in self.scenarios]
        self.combo_scenario = ttk.Combobox(
            input_frame, textvariable=self.var_scenario, values=scenario_labels, state="readonly"
        )
        self.combo_scenario.grid(row=1, column=1, sticky="ew", padx=8, pady=4)

        # Housing
        ttk.Label(input_frame, text="Housing").grid(row=2, column=0, sticky="w", padx=8, pady=4)
        housing_mode_frame = ttk.Frame(input_frame)
        housing_mode_frame.grid(row=2, column=1, sticky="w", padx=8, pady=4)
        ttk.Radiobutton(
            housing_mode_frame, text="Rent", value="rent", variable=self.var_housing_mode
        ).grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(
            housing_mode_frame, text="Own", value="own", variable=self.var_housing_mode
        ).grid(row=0, column=1, sticky="w", padx=12)

        self.frame_rent = ttk.Frame(input_frame)
        self.frame_rent.grid(row=3, column=1, sticky="ew", padx=8, pady=4)
        self.combo_housing = ttk.Combobox(
            self.frame_rent,
            textvariable=self.var_housing,
            values=["1 Bedroom", "2 Bedroom", "3 Bedroom"],
            state="readonly",
        )
        self.combo_housing.grid(row=0, column=0, sticky="w")

        self.frame_own = ttk.Frame(input_frame)
        self.frame_own.grid(row=3, column=1, sticky="ew", padx=8, pady=4)
        ttk.Label(self.frame_own, text="Home price").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.frame_own, textvariable=self.var_home_price, width=12).grid(
            row=0, column=1, sticky="w", padx=6
        )
        ttk.Label(self.frame_own, text="Term").grid(row=0, column=2, sticky="w", padx=10)
        ttk.Combobox(
            self.frame_own, textvariable=self.var_mortgage_years, values=["15", "30"], state="readonly", width=5
        ).grid(row=0, column=3, sticky="w", padx=6)

        ttk.Label(self.frame_own, text="Down payment").grid(row=1, column=0, sticky="w")
        ttk.Entry(self.frame_own, textvariable=self.var_down_payment_value, width=10).grid(
            row=1, column=1, sticky="w", padx=6
        )
        ttk.Radiobutton(
            self.frame_own, text="Percent", value="percent", variable=self.var_down_payment_mode
        ).grid(row=1, column=2, sticky="w", padx=6)
        ttk.Radiobutton(
            self.frame_own, text="Dollar", value="amount", variable=self.var_down_payment_mode
        ).grid(row=1, column=3, sticky="w", padx=6)

        ttk.Label(self.frame_own, text="Rate %").grid(row=2, column=0, sticky="w")
        ttk.Entry(self.frame_own, textvariable=self.var_mortgage_rate, width=8).grid(
            row=2, column=1, sticky="w", padx=6
        )
        ttk.Label(self.frame_own, text="PMI %").grid(row=2, column=2, sticky="w", padx=6)
        self.entry_pmi = ttk.Entry(self.frame_own, textvariable=self.var_pmi_rate, width=8)
        self.entry_pmi.grid(
            row=2, column=3, sticky="w", padx=6
        )
        ttk.Label(self.frame_own, text="PMI typical: 0.46% to 1.50%").grid(
            row=2, column=4, sticky="w", padx=6
        )

        ttk.Label(self.frame_own, text="Home insurance").grid(row=3, column=0, sticky="w")
        ttk.Entry(self.frame_own, textvariable=self.var_home_insurance, width=12).grid(
            row=3, column=1, sticky="w", padx=6
        )
        ttk.Label(self.frame_own, text="Property tax (monthly)").grid(row=3, column=2, sticky="w", padx=6)
        ttk.Entry(self.frame_own, textvariable=self.var_property_tax, width=12).grid(
            row=3, column=3, sticky="w", padx=6
        )
        ttk.Label(self.frame_own, text="AL avg ~$212/mo ($2,540/yr)", foreground="gray").grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(0, 2)
        )

        # Daycare children
        ttk.Label(input_frame, text="Children in daycare").grid(row=4, column=0, sticky="w", padx=8, pady=4)
        self.combo_daycare = ttk.Combobox(
            input_frame,
            textvariable=self.var_daycare_children,
            values=["0", "1", "2"],
            state="readonly",
            width=6,
        )
        self.combo_daycare.grid(row=4, column=1, sticky="w", padx=8, pady=4)

        # Parent 1 income mode
        self.label_parent1_mode = ttk.Label(input_frame, text="Parent 1 income mode")
        self.label_parent1_mode.grid(row=5, column=0, sticky="w", padx=8, pady=4)
        income_mode_frame = ttk.Frame(input_frame)
        income_mode_frame.grid(row=5, column=1, sticky="w", padx=8, pady=4)
        ttk.Radiobutton(
            income_mode_frame, text="Annual salary", value="annual", variable=self.var_income_mode
        ).grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(
            income_mode_frame, text="Hourly wage", value="hourly", variable=self.var_income_mode
        ).grid(row=0, column=1, sticky="w", padx=12)

        # Parent 1 income inputs
        self.frame_annual = ttk.Frame(input_frame)
        self.frame_annual.grid(row=6, column=1, sticky="ew", padx=8, pady=4)
        self.label_parent1_income = ttk.Label(input_frame, text="Parent 1 income")
        self.label_parent1_income.grid(row=6, column=0, sticky="w", padx=8, pady=4)
        ttk.Label(self.frame_annual, text="Annual income").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.frame_annual, textvariable=self.var_annual_income, width=16).grid(
            row=0, column=1, sticky="w", padx=6
        )

        self.frame_hourly = ttk.Frame(input_frame)
        self.frame_hourly.grid(row=6, column=1, sticky="ew", padx=8, pady=4)
        ttk.Label(self.frame_hourly, text="Hourly wage").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.frame_hourly, textvariable=self.var_hourly_wage, width=10).grid(
            row=0, column=1, sticky="w", padx=6
        )
        ttk.Label(self.frame_hourly, text="Hours/week").grid(row=0, column=2, sticky="w", padx=12)
        ttk.Entry(self.frame_hourly, textvariable=self.var_hours_week, width=6).grid(
            row=0, column=3, sticky="w", padx=6
        )
        ttk.Label(self.frame_hourly, text="Weeks/year").grid(row=0, column=4, sticky="w", padx=12)
        ttk.Entry(self.frame_hourly, textvariable=self.var_weeks_year, width=6).grid(
            row=0, column=5, sticky="w", padx=6
        )

        # Parent 2 income mode
        self.frame_parent2_mode = ttk.Frame(input_frame)
        self.frame_parent2_mode.grid(row=7, column=1, sticky="w", padx=8, pady=4)
        self.label_parent2_mode = ttk.Label(input_frame, text="Parent 2 income mode")
        self.label_parent2_mode.grid(row=7, column=0, sticky="w", padx=8, pady=4)
        ttk.Radiobutton(
            self.frame_parent2_mode, text="Annual salary", value="annual", variable=self.var_income_mode_2
        ).grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(
            self.frame_parent2_mode, text="Hourly wage", value="hourly", variable=self.var_income_mode_2
        ).grid(row=0, column=1, sticky="w", padx=12)

        # Parent 2 income inputs
        self.frame_annual_2 = ttk.Frame(input_frame)
        self.frame_annual_2.grid(row=8, column=1, sticky="ew", padx=8, pady=4)
        self.label_parent2_income = ttk.Label(input_frame, text="Parent 2 income")
        self.label_parent2_income.grid(row=8, column=0, sticky="w", padx=8, pady=4)
        ttk.Label(self.frame_annual_2, text="Annual income").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.frame_annual_2, textvariable=self.var_annual_income_2, width=16).grid(
            row=0, column=1, sticky="w", padx=6
        )

        self.frame_hourly_2 = ttk.Frame(input_frame)
        self.frame_hourly_2.grid(row=8, column=1, sticky="ew", padx=8, pady=4)
        ttk.Label(self.frame_hourly_2, text="Hourly wage").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.frame_hourly_2, textvariable=self.var_hourly_wage_2, width=10).grid(
            row=0, column=1, sticky="w", padx=6
        )
        ttk.Label(self.frame_hourly_2, text="Hours/week").grid(row=0, column=2, sticky="w", padx=12)
        ttk.Entry(self.frame_hourly_2, textvariable=self.var_hours_week_2, width=6).grid(
            row=0, column=3, sticky="w", padx=6
        )
        ttk.Label(self.frame_hourly_2, text="Weeks/year").grid(row=0, column=4, sticky="w", padx=12)
        ttk.Entry(self.frame_hourly_2, textvariable=self.var_weeks_year_2, width=6).grid(
            row=0, column=5, sticky="w", padx=6
        )

        # Insurance
        ttk.Label(input_frame, text="Insurance").grid(row=9, column=0, sticky="w", padx=8, pady=4)
        insurance_mode_frame = ttk.Frame(input_frame)
        insurance_mode_frame.grid(row=9, column=1, sticky="w", padx=8, pady=4)
        ttk.Radiobutton(
            insurance_mode_frame,
            text="Medicaid / $0",
            value="medicaid",
            variable=self.var_insurance_mode,
        ).grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(
            insurance_mode_frame,
            text="Manual monthly insurance",
            value="manual",
            variable=self.var_insurance_mode,
        ).grid(row=0, column=1, sticky="w", padx=12)

        self.frame_insurance = ttk.Frame(input_frame)
        self.frame_insurance.grid(row=10, column=1, sticky="w", padx=8, pady=4)
        ttk.Label(self.frame_insurance, text="Coverage").grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(
            self.frame_insurance, text="Single", value="single", variable=self.var_insurance_type
        ).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Radiobutton(
            self.frame_insurance, text="Family", value="family", variable=self.var_insurance_type
        ).grid(row=0, column=2, sticky="w", padx=6)

        ttk.Label(self.frame_insurance, text="Employer subsidized").grid(row=1, column=0, sticky="w")
        self.entry_emp_sub = ttk.Entry(self.frame_insurance, textvariable=self.var_emp_sub, width=12)
        self.entry_emp_sub.grid(row=1, column=1, sticky="w", padx=6)

        ttk.Label(self.frame_insurance, text="Marketplace").grid(row=2, column=0, sticky="w")
        self.entry_marketplace = ttk.Entry(self.frame_insurance, textvariable=self.var_marketplace, width=12)
        self.entry_marketplace.grid(row=2, column=1, sticky="w", padx=6)

        # Cell phone
        ttk.Label(input_frame, text="Cell phone").grid(row=11, column=0, sticky="w", padx=8, pady=4)
        cell_frame = ttk.Frame(input_frame)
        cell_frame.grid(row=11, column=1, sticky="w", padx=8, pady=4)
        ttk.Label(cell_frame, text="Lines:").grid(row=0, column=0, sticky="w")
        ttk.Combobox(
            cell_frame, textvariable=self.var_cell_lines,
            values=["1", "2", "3", "4"], state="readonly", width=4,
        ).grid(row=0, column=1, sticky="w", padx=4)
        ttk.Label(cell_frame, text="Monthly $").grid(row=0, column=2, sticky="w", padx=10)
        ttk.Entry(cell_frame, textvariable=self.var_cell_cost, width=10).grid(row=0, column=3, sticky="w", padx=4)
        ttk.Label(cell_frame, text="(auto-filled; edit if needed)", foreground="gray").grid(
            row=0, column=4, sticky="w", padx=6
        )

        # Internet
        ttk.Label(input_frame, text="Internet").grid(row=12, column=0, sticky="w", padx=8, pady=4)
        internet_frame = ttk.Frame(input_frame)
        internet_frame.grid(row=12, column=1, sticky="w", padx=8, pady=4)
        ttk.Label(internet_frame, text="Monthly $").grid(row=0, column=0, sticky="w")
        ttk.Entry(internet_frame, textvariable=self.var_internet_cost, width=10).grid(
            row=0, column=1, sticky="w", padx=4
        )
        ttk.Label(internet_frame, text="(AL avg ~$72/mo; edit if known)", foreground="gray").grid(
            row=0, column=2, sticky="w", padx=6
        )

        # Error label
        self.label_error = ttk.Label(input_frame, textvariable=self.var_error, foreground="#b00020")
        self.label_error.grid(row=13, column=0, columnspan=2, sticky="w", padx=8, pady=4)
        self.label_data_quality = ttk.Label(input_frame, textvariable=self.var_data_quality, foreground="#7a4f00")
        self.label_data_quality.grid(row=14, column=0, columnspan=2, sticky="w", padx=8, pady=2)

        # Outputs
        self.output_frame = ttk.LabelFrame(scroll_frame, text="Results")
        self.output_frame.grid(row=2, column=0, sticky="ew", padx=12, pady=10)
        self.results_hint_label = ttk.Label(scroll_frame, textvariable=self.var_results_hint, foreground="#555555")
        self.results_hint_label.grid(row=2, column=0, sticky="w", padx=12, pady=10)
        self.output_frame.grid_remove()
        for col in range(4):
            self.output_frame.columnconfigure(col, weight=1)

        def out_row(r: int, label: str, var: tk.StringVar, c: int = 0) -> None:
            ttk.Label(self.output_frame, text=label).grid(row=r, column=c, sticky="w", padx=8, pady=2)
            ttk.Label(self.output_frame, textvariable=var).grid(row=r, column=c + 1, sticky="w", padx=8, pady=2)

        out_row(0, "Annual income", self.out_annual_income, 0)
        out_row(1, "Monthly gross", self.out_monthly_gross, 0)
        out_row(2, "Federal tax", self.out_fed_tax, 0)
        out_row(3, "Alabama tax", self.out_al_tax, 0)
        out_row(4, "Social Security", self.out_ss, 0)
        out_row(5, "Medicare", self.out_medicare, 0)
        out_row(6, "FICA total (SS + Medicare)", self.out_payroll_total, 0)
        out_row(7, "Effective federal tax rate", self.out_eff_fed, 0)
        out_row(8, "Effective Alabama tax rate", self.out_eff_al, 0)
        out_row(9, "Effective SS tax rate", self.out_eff_ss, 0)
        out_row(10, "Effective Medicare tax rate", self.out_eff_medicare, 0)
        out_row(11, "Total effective tax rate", self.out_eff_total, 0)
        out_row(12, "SNAP", self.out_snap, 0)
        out_row(13, "Insurance cost used", self.out_insurance, 0)
        out_row(14, "Net resources", self.out_net_resources, 0)

        out_row(0, "Rent", self.out_rent, 2)
        out_row(1, "Housing monthly used", self.out_housing_cost, 2)
        out_row(2, "Mortgage P+I", self.out_mortgage_pi, 2)
        out_row(3, "PMI", self.out_pmi, 2)
        out_row(4, "Home insurance", self.out_home_insurance, 2)
        out_row(5, "Property tax (monthly)", self.out_property_tax, 2)
        out_row(6, "Down payment", self.out_down_payment, 2)
        out_row(7, "Loan amount", self.out_loan_amount, 2)
        out_row(8, "Total home paid", self.out_total_home_paid, 2)
        out_row(9, "Power", self.out_power, 2)
        out_row(10, "Water", self.out_water, 2)
        out_row(11, "Internet", self.out_internet, 2)
        out_row(12, "Utilities total", self.out_utilities_total, 2)
        out_row(13, "Car insurance", self.out_car_insurance, 2)
        out_row(14, "Renters insurance", self.out_renters_insurance, 2)
        out_row(15, "Cell phone", self.out_cell, 2)
        out_row(16, "Groceries", self.out_groceries, 2)
        out_row(17, "Gas", self.out_gas, 2)
        out_row(18, "Daycare", self.out_daycare, 2)
        out_row(19, "Total expenses", self.out_total_expenses, 2)

        remaining_label = ttk.Label(self.output_frame, text="Remaining after expenses")
        remaining_label.grid(row=20, column=2, sticky="w", padx=8, pady=4)
        self.label_remaining = ttk.Label(self.output_frame, textvariable=self.out_remaining, font=("Segoe UI", 12, "bold"))
        self.label_remaining.grid(row=20, column=3, sticky="w", padx=8, pady=4)

        self.label_cliff = ttk.Label(self.output_frame, textvariable=self.var_cliff_warning, foreground="#b00020")
        self.label_cliff.grid(row=21, column=0, columnspan=4, sticky="w", padx=8, pady=4)
        self.label_assumptions = ttk.Label(self.output_frame, textvariable=self.var_assumptions, foreground="#555555")
        self.label_assumptions.grid(row=22, column=0, columnspan=4, sticky="w", padx=8, pady=2)

        # Buttons
        button_frame = ttk.Frame(scroll_frame)
        button_frame.grid(row=3, column=0, sticky="ew", padx=12, pady=10)
        button_frame.columnconfigure(0, weight=1)
        ttk.Button(button_frame, text="Export to CSV", command=self.export_csv).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Button(button_frame, text="Show Expense Chart", command=self.show_expense_chart).grid(
            row=0, column=1, sticky="w", padx=12
        )
        ttk.Button(button_frame, text="Benefit Cliff Chart", command=self.show_cliff_chart).grid(
            row=0, column=3, sticky="w", padx=12
        )
        ttk.Button(button_frame, text="Find Break-Even", command=self.find_breakeven).grid(
            row=0, column=4, sticky="w", padx=12
        )
        ttk.Button(button_frame, text="Reset", command=self.reset_defaults).grid(
            row=0, column=2, sticky="w", padx=12
        )

        self._update_visibility()
        self._build_trends_tab()

        # Update status bar (shown only when an update message arrives)
        self.var_update_status = tk.StringVar()
        ttk.Label(
            self, textvariable=self.var_update_status, foreground="#1a5276",
            font=("Segoe UI", 8),
        ).grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 3))

    def _bind_live_updates(self) -> None:
        vars_to_watch = [
            self.var_county,
            self.var_scenario,
            self.var_housing,
            self.var_housing_mode,
            self.var_daycare_children,
            self.var_income_mode,
            self.var_annual_income,
            self.var_hourly_wage,
            self.var_hours_week,
            self.var_weeks_year,
            self.var_income_mode_2,
            self.var_annual_income_2,
            self.var_hourly_wage_2,
            self.var_hours_week_2,
            self.var_weeks_year_2,
            self.var_insurance_mode,
            self.var_insurance_type,
            self.var_emp_sub,
            self.var_marketplace,
            self.var_home_price,
            self.var_mortgage_years,
            self.var_down_payment_mode,
            self.var_down_payment_value,
            self.var_mortgage_rate,
            self.var_pmi_rate,
            self.var_home_insurance,
            self.var_property_tax,
            self.var_cell_cost,
            self.var_internet_cost,
        ]
        for var in vars_to_watch:
            var.trace_add("write", self._mark_user_interaction)
            var.trace_add("write", self._schedule_recalc)
        self.var_scenario.trace_add("write", lambda *_: self._set_default_daycare_from_scenario())
        self.var_scenario.trace_add("write", lambda *_: self._set_default_cell_lines_from_scenario())
        self.var_county.trace_add("write", lambda *_: self._set_default_income_from_county())
        self.var_county.trace_add("write", lambda *_: self._set_default_insurance_from_county())
        self.var_county.trace_add("write", lambda *_: self._set_default_home_values_from_county())
        self.var_county.trace_add("write", lambda *_: self._set_default_internet_from_county())
        self.var_county.trace_add("write", lambda *_: self._set_default_cell_from_lines())
        self.var_cell_lines.trace_add("write", lambda *_: self._set_default_cell_from_lines())
        self.var_insurance_type.trace_add("write", lambda *_: self._set_default_insurance_from_county())
        self.var_marketplace.trace_add("write", lambda *_: self._zero_emp_sub_if_marketplace())
        self.var_housing_mode.trace_add("write", lambda *_: self._update_pmi_state())
        self.var_home_price.trace_add("write", lambda *_: self._update_pmi_state())
        self.var_down_payment_mode.trace_add("write", lambda *_: self._update_pmi_state())
        self.var_down_payment_value.trace_add("write", lambda *_: self._update_pmi_state())

    def _mark_user_interaction(self, *_: object) -> None:
        if self._suspend_recalc or self._is_recalculating:
            return
        self._user_has_interacted = True

    def _schedule_recalc(self, *_: object) -> None:
        if self._suspend_recalc:
            return
        if self._debounce_id is not None:
            self.after_cancel(self._debounce_id)
        self._debounce_id = self.after(250, self.recalculate)

    def _set_results_visible(self, visible: bool, hint: str = "") -> None:
        if visible:
            self.results_hint_label.grid_remove()
            self.output_frame.grid()
            if not self._results_visible:
                screen_h = self.master.winfo_screenheight()
                expanded_h = min(1280, int(screen_h * 0.92))
                self.master.geometry(f"1024x{expanded_h}")
            self._results_visible = True
            return
        self.output_frame.grid_remove()
        self.var_results_hint.set(hint or "Select inputs to see results.")
        self.results_hint_label.grid()
        if self._results_visible:
            self.master.geometry(WINDOW_GEOMETRY_COMPACT)
        self._results_visible = False

    def _update_visibility(self) -> None:
        if self._is_dual_income():
            self.label_parent1_mode.configure(text="Parent 1 income mode")
            self.label_parent1_income.configure(text="Parent 1 income")
        else:
            self.label_parent1_mode.configure(text="Income mode")
            self.label_parent1_income.configure(text="Income")

        if self.var_housing_mode.get() == "own":
            self.frame_rent.grid_remove()
            self.frame_own.grid()
        else:
            self.frame_own.grid_remove()
            self.frame_rent.grid()
        self._update_pmi_state()

        if self.var_income_mode.get() == "annual":
            self.frame_hourly.grid_remove()
            self.frame_annual.grid()
        else:
            self.frame_annual.grid_remove()
            self.frame_hourly.grid()

        scenario = self.scenario_by_label.get(self.var_scenario.get())
        if scenario and scenario.dependents <= 0:
            self.combo_daycare.state(["disabled"])
            self.var_daycare_children.set("0")
        else:
            self.combo_daycare.state(["!disabled"])

        if self._is_dual_income():
            self.label_parent2_mode.grid()
            self.label_parent2_income.grid()
            self.frame_parent2_mode.grid()
            self.frame_annual_2.grid()
            self.frame_hourly_2.grid()
            if self.var_income_mode_2.get() == "annual":
                self.frame_hourly_2.grid_remove()
                self.frame_annual_2.grid()
            else:
                self.frame_annual_2.grid_remove()
                self.frame_hourly_2.grid()
        else:
            self.label_parent2_mode.grid_remove()
            self.label_parent2_income.grid_remove()
            self.frame_parent2_mode.grid_remove()
            self.frame_annual_2.grid_remove()
            self.frame_hourly_2.grid_remove()

        manual = self.var_insurance_mode.get() == "manual"
        if manual:
            self.entry_emp_sub.state(["!disabled"])
            self.entry_marketplace.state(["!disabled"])
        else:
            self.entry_emp_sub.state(["disabled"])
            self.entry_marketplace.state(["disabled"])

    def _is_dual_income(self) -> bool:
        scenario = self.scenario_by_label.get(self.var_scenario.get())
        return bool(scenario and scenario.dual_income)

    def _parse_float(self, value: str, field_name: str) -> Optional[float]:
        if value.strip() == "":
            return 0.0
        try:
            num = float(value)
        except ValueError:
            self.var_error.set(f"Please enter a valid number for {field_name}.")
            return None
        if num < 0:
            self.var_error.set(f"Please enter a non-negative number for {field_name}.")
            return None
        return num

    def _parse_daycare_children(self) -> Optional[int]:
        value = self.var_daycare_children.get().strip()
        if value == "":
            return 0
        try:
            num = int(value)
        except ValueError:
            self.var_error.set("Please select 0, 1, or 2 children in daycare.")
            return None
        if num not in (0, 1, 2):
            self.var_error.set("Please select 0, 1, or 2 children in daycare.")
            return None
        return num

    def _try_parse_nonnegative_float(self, value: str) -> Optional[float]:
        raw = value.strip()
        if raw == "":
            return None
        try:
            num = float(raw)
        except ValueError:
            return None
        if num < 0:
            return None
        return num

    def _is_down_payment_at_least_20_percent(self) -> bool:
        home_price = self._try_parse_nonnegative_float(self.var_home_price.get())
        down_value = self._try_parse_nonnegative_float(self.var_down_payment_value.get())
        if home_price is None or down_value is None:
            return False
        if self.var_down_payment_mode.get() == "percent":
            return down_value >= 20.0
        if home_price <= 0:
            return False
        return down_value >= (0.20 * home_price)

    def _update_pmi_state(self) -> None:
        if self.var_housing_mode.get() != "own":
            self.var_pmi_rate.set("0.00")
            self.entry_pmi.state(["disabled"])
            return
        if self._is_down_payment_at_least_20_percent():
            self.var_pmi_rate.set("0.00")
            self.entry_pmi.state(["disabled"])
        else:
            self.entry_pmi.state(["!disabled"])

    def _parse_home_inputs(self) -> Optional[Dict[str, float | int | str]]:
        if self.var_housing_mode.get() != "own":
            return {
                "housing_mode": "rent",
                "home_price": 0.0,
                "mortgage_years": 30,
                "down_payment_mode": "percent",
                "down_payment_value": 0.0,
                "mortgage_rate_annual": 0.0,
                "pmi_rate_annual": 0.0,
                "home_insurance_monthly": 0.0,
                "property_tax_monthly": 0.0,
            }

        home_price = self._parse_float(self.var_home_price.get(), "home price")
        down_payment_value = self._parse_float(self.var_down_payment_value.get(), "down payment")
        mortgage_rate = self._parse_float(self.var_mortgage_rate.get(), "mortgage rate")
        pmi_rate = self._parse_float(self.var_pmi_rate.get(), "PMI rate")
        home_insurance = self._parse_float(self.var_home_insurance.get(), "home insurance")
        property_tax = self._parse_float(self.var_property_tax.get(), "property tax (monthly)")
        if None in (home_price, down_payment_value, mortgage_rate, pmi_rate, home_insurance, property_tax):
            return None

        try:
            mortgage_years = int(self.var_mortgage_years.get())
        except ValueError:
            self.var_error.set("Please select 15 or 30 years for mortgage term.")
            return None
        if mortgage_years not in (15, 30):
            self.var_error.set("Please select 15 or 30 years for mortgage term.")
            return None

        down_mode = self.var_down_payment_mode.get()
        down_amount = down_payment_value
        if down_mode == "percent":
            down_amount = home_price * (down_payment_value / 100.0)
        down_amount = max(0.0, min(home_price, down_amount))

        if home_price > 0 and down_amount >= (0.20 * home_price):
            pmi_rate = 0.0
        elif home_price > 0 and down_amount < (0.20 * home_price) and pmi_rate <= 0:
            self.var_error.set("PMI rate is required when down payment is below 20%.")
            return None

        return {
            "housing_mode": "own",
            "home_price": home_price,
            "mortgage_years": mortgage_years,
            "down_payment_mode": down_mode,
            "down_payment_value": down_payment_value,
            "mortgage_rate_annual": mortgage_rate,
            "pmi_rate_annual": pmi_rate,
            "home_insurance_monthly": home_insurance,
            "property_tax_monthly": property_tax,
        }

    def _compute_parent_income(
        self,
        mode: str,
        annual_value: str,
        hourly_value: str,
        hours_value: str,
        weeks_value: str,
        label_prefix: str,
    ) -> Optional[float]:
        if mode == "annual":
            return self._parse_float(annual_value, f"{label_prefix} annual income")

        wage = self._parse_float(hourly_value, f"{label_prefix} hourly wage")
        hours = self._parse_float(hours_value, f"{label_prefix} hours per week")
        weeks = self._parse_float(weeks_value, f"{label_prefix} weeks per year")
        if wage is None or hours is None or weeks is None:
            return None
        return wage * hours * weeks

    def _build_calc_request(self) -> Optional[tuple[CalcInputs, HouseholdScenario, float, float]]:
        """Parse current UI state into calculation inputs."""
        scenario_label = self.var_scenario.get()
        scenario = self.scenario_by_label.get(scenario_label)
        if scenario is None:
            return None
        county = self.var_county.get()
        if not county:
            return None

        income_1 = self._compute_parent_income(
            self.var_income_mode.get(),
            self.var_annual_income.get(),
            self.var_hourly_wage.get(),
            self.var_hours_week.get(),
            self.var_weeks_year.get(),
            "Parent 1",
        )
        if income_1 is None:
            return None
        income_2 = 0.0
        if self._is_dual_income():
            income_2 = self._compute_parent_income(
                self.var_income_mode_2.get(),
                self.var_annual_income_2.get(),
                self.var_hourly_wage_2.get(),
                self.var_hours_week_2.get(),
                self.var_weeks_year_2.get(),
                "Parent 2",
            )
            if income_2 is None:
                return None
        annual_income = income_1 + income_2
        monthly_gross = annual_income / 12.0
        self._enforce_medicaid_eligibility(monthly_gross, scenario.people)

        daycare_children = self._parse_daycare_children()
        if daycare_children is None:
            return None
        home_inputs = self._parse_home_inputs()
        if home_inputs is None:
            return None
        insurance_cost = self._insurance_cost()
        if insurance_cost is None:
            return None
        internet_cost = self._parse_float(self.var_internet_cost.get(), "internet")
        if internet_cost is None:
            return None
        cell_cost = self._parse_float(self.var_cell_cost.get(), "cell phone")
        if cell_cost is None:
            return None

        calc_inputs = CalcInputs(
            county_name=county,
            scenario=scenario,
            housing_choice=self.var_housing.get(),
            annual_income=annual_income,
            insurance_monthly=insurance_cost,
            parent1_income=income_1,
            parent2_income=income_2,
            daycare_children=daycare_children,
            internet_monthly=internet_cost,
            cell_monthly=cell_cost,
            housing_mode=str(home_inputs["housing_mode"]),
            home_price=float(home_inputs["home_price"]),
            mortgage_years=int(home_inputs["mortgage_years"]),
            down_payment_mode=str(home_inputs["down_payment_mode"]),
            down_payment_value=float(home_inputs["down_payment_value"]),
            mortgage_rate_annual=float(home_inputs["mortgage_rate_annual"]),
            pmi_rate_annual=float(home_inputs["pmi_rate_annual"]),
            home_insurance_monthly=float(home_inputs["home_insurance_monthly"]),
            property_tax_monthly=float(home_inputs["property_tax_monthly"]),
        )
        return calc_inputs, scenario, income_1, income_2

    def _enforce_medicaid_eligibility(self, monthly_gross: float, people: int) -> None:
        """Auto-switch insurance mode based on 138% FPL (ACA Medicaid expansion limit)."""
        size = max(1, min(4, people))
        limit = MEDICAID_138_GROSS_LIMIT.get(size)
        if limit is None:
            return
        self._suspend_recalc = True
        try:
            if monthly_gross > limit and self.var_insurance_mode.get() == "medicaid":
                self.var_insurance_mode.set("manual")
                self._set_default_insurance_from_county()
            elif monthly_gross <= limit and self.var_insurance_mode.get() == "manual":
                self.var_insurance_mode.set("medicaid")
        finally:
            self._suspend_recalc = False

    def _insurance_cost(self) -> Optional[float]:
        if self.var_insurance_mode.get() == "medicaid":
            return 0.0
        marketplace = self._parse_float(self.var_marketplace.get(), "marketplace insurance")
        if marketplace is None:
            return None
        if marketplace > 0:
            return marketplace
        emp_sub = self._parse_float(self.var_emp_sub.get(), "employer subsidized insurance")
        return emp_sub

    def _set_default_daycare_from_scenario(self) -> None:
        scenario = self.scenario_by_label.get(self.var_scenario.get())
        if scenario is None:
            return
        dependents = max(0, scenario.dependents)
        if dependents >= 2:
            self.var_daycare_children.set("2")
        else:
            self.var_daycare_children.set(str(dependents))
        if scenario.people >= 2:
            self.var_insurance_type.set("family")
        else:
            self.var_insurance_type.set("single")

    def _set_default_income_from_county(self) -> None:
        county = self.var_county.get()
        if not county or county not in self.county_expenses:
            return
        median_income = self.county_expenses[county].MedianIncome
        if self.var_income_mode.get() == "annual":
            self.var_annual_income.set(f"{median_income:.2f}")
        else:
            self.var_hourly_wage.set("")

    def _set_default_home_values_from_county(self) -> None:
        county = self.var_county.get()
        if not county or county not in self.county_expenses:
            return
        data = self.county_expenses[county]
        self.var_home_price.set(f"{data.MedHomeCost:.2f}")
        home_ins = data.HomeIns if data.HomeIns > 0 else _AL_AVG_HOME_INS_MONTHLY
        self.var_home_insurance.set(f"{home_ins:.2f}")
        self._update_pmi_state()

    def _set_default_internet_from_county(self) -> None:
        self.var_internet_cost.set(f"{_AL_AVG_INTERNET_MONTHLY:.2f}")

    def _set_default_cell_from_lines(self) -> None:
        county = self.var_county.get()
        try:
            lines = int(self.var_cell_lines.get())
        except (ValueError, TypeError):
            lines = 1
        lines = max(1, min(4, lines))
        if county and county in self.county_expenses:
            exp = self.county_expenses[county]
            rate = getattr(exp, f"Cell_{lines}line", _CELL_PLAN_RATES.get(lines, 65.0))
        else:
            rate = _CELL_PLAN_RATES.get(lines, 65.0)
        self.var_cell_cost.set(f"{rate:.2f}")

    def _set_default_cell_lines_from_scenario(self) -> None:
        scenario = self.scenario_by_label.get(self.var_scenario.get())
        if scenario is None:
            return
        lines = max(1, min(4, scenario.people))
        self.var_cell_lines.set(str(lines))
        self._set_default_cell_from_lines()

    def _refresh_data_quality_message(self) -> None:
        issue_count = len(self.county_quality_issues)
        if issue_count == 0:
            self.var_data_quality.set("County data check: all counties have required values.")
            return
        sample = ", ".join(sorted(self.county_quality_issues.keys())[:3])
        self.var_data_quality.set(
            f"County data check: {issue_count} counties have missing/zero critical values (e.g., {sample})."
        )

    def _set_default_insurance_from_county(self) -> None:
        county = self.var_county.get()
        if not county or county not in self.county_expenses:
            return
        raw_marketplace = self.var_marketplace.get().strip()
        if raw_marketplace == "":
            marketplace_value = 0.0
        else:
            try:
                marketplace_value = float(raw_marketplace)
            except ValueError:
                return
            if marketplace_value < 0:
                return
        if marketplace_value > 0:
            self.var_emp_sub.set("0.00")
            return
        data = self.county_expenses[county]
        if self.var_insurance_type.get() == "family":
            self.var_emp_sub.set(f"{data.EmpSubInsFamily:.2f}")
        else:
            self.var_emp_sub.set(f"{data.EmpSubInsSingle:.2f}")

    def _zero_emp_sub_if_marketplace(self) -> None:
        value = self._parse_float(self.var_marketplace.get(), "marketplace insurance")
        if value is None:
            return
        if value > 0:
            self.var_emp_sub.set("0.00")
        elif not self.var_emp_sub.get().strip():
            self._set_default_insurance_from_county()

    def recalculate(self) -> None:
        self._is_recalculating = True
        try:
            self._update_visibility()
            self.var_error.set("")
            if not self._user_has_interacted:
                self._last_outputs = None
                self._set_results_visible(False, "Select inputs to see results.")
                return
            request = self._build_calc_request()
            if request is None:
                self._last_outputs = None
                self._set_results_visible(False, "Complete required inputs to see results.")
                return
            calc_inputs, scenario, _income_1, _income_2 = request

            try:
                outputs = calculate(calc_inputs, self.county_expenses)
            except KeyError:
                self.var_error.set("County data missing. Please update the county JSON.")
                self._last_outputs = None
                self._set_results_visible(False, "Complete required inputs to see results.")
                return
            self._last_outputs = outputs
            self._set_results_visible(True)

            self.out_annual_income.set(_format_currency(outputs.annual_income))
            self.out_monthly_gross.set(_format_currency(outputs.monthly_gross))
            self.out_fed_tax.set(_format_currency(outputs.fed_monthly))
            self.out_al_tax.set(_format_currency(outputs.al_monthly))
            self.out_ss.set(_format_currency(outputs.ss_monthly))
            self.out_medicare.set(_format_currency(outputs.medicare_monthly))
            self.out_payroll_total.set(_format_currency(outputs.payroll_total_monthly))
            self.out_eff_fed.set(_format_percent(outputs.effective_fed_rate))
            self.out_eff_al.set(_format_percent(outputs.effective_al_rate))
            self.out_eff_ss.set(_format_percent(outputs.effective_ss_rate))
            self.out_eff_medicare.set(_format_percent(outputs.effective_medicare_rate))
            self.out_eff_total.set(_format_percent(outputs.effective_total_tax_rate))
            self.out_snap.set(_format_currency(outputs.snap_monthly))
            self.out_insurance.set(_format_currency(outputs.insurance_monthly))
            self.out_net_resources.set(_format_currency(outputs.net_resources))
            self.out_rent.set(_format_currency(outputs.rent))
            self.out_housing_cost.set(_format_currency(outputs.housing_monthly))
            self.out_mortgage_pi.set(_format_currency(outputs.mortgage_pi_monthly))
            self.out_pmi.set(_format_currency(outputs.pmi_monthly))
            self.out_home_insurance.set(_format_currency(outputs.home_insurance_monthly))
            self.out_property_tax.set(_format_currency(outputs.property_tax_monthly))
            self.out_down_payment.set(_format_currency(outputs.down_payment_amount))
            self.out_loan_amount.set(_format_currency(outputs.loan_amount))
            self.out_total_home_paid.set(_format_currency(outputs.total_home_paid))
            self.out_power.set(_format_currency(outputs.power))
            self.out_water.set(_format_currency(outputs.water))
            self.out_internet.set(_format_currency(outputs.internet))
            self.out_utilities_total.set(_format_currency(outputs.utilities_total))
            self.out_car_insurance.set(_format_currency(outputs.car_insurance))
            self.out_renters_insurance.set(_format_currency(outputs.renters_insurance))
            self.out_cell.set(_format_currency(outputs.cell))
            self.out_groceries.set(_format_currency(outputs.groceries))
            self.out_gas.set(_format_currency(outputs.gas))
            self.out_daycare.set(_format_currency(outputs.daycare))
            self.out_total_expenses.set(_format_currency(outputs.total_expenses))
            self.out_remaining.set(_format_currency(outputs.remaining))

            if self.var_housing_mode.get() == "own":
                self.out_rent.set("$0.00")

            if outputs.remaining < 0:
                self.label_remaining.configure(foreground="#b00020")
            else:
                self.label_remaining.configure(foreground="#1b5e20")

            self._update_cliff_warning(outputs.monthly_gross, scenario.people)
        finally:
            self._is_recalculating = False

    def _update_cliff_warning(self, monthly_gross: float, people: int) -> None:
        size = max(1, min(4, people))
        limit = SNAP_130_GROSS_LIMIT.get(size)
        if limit is None:
            self.var_cliff_warning.set("")
            return

        snap_now = estimate_snap_monthly(monthly_gross, people)
        limit_150 = limit * (150.0 / 130.0)
        if limit < monthly_gross <= limit_150 and snap_now == 0.0:
            snap_below = SNAP_AVG_BENEFIT.get(size, 0.0)
            insurance_note = ""
            if self.var_insurance_mode.get() == "medicaid":
                insurance_note = " If Medicaid ends, add insurance costs to see the full impact."
            self.var_cliff_warning.set(
                f"Benefit cliff warning: income is above 130% FPL for {size} people. "
                f"Estimated SNAP may drop by about {_format_currency(snap_below)} per month."
                f"{insurance_note}"
            )
        else:
            self.var_cliff_warning.set("")

    def show_expense_chart(self) -> None:
        try:
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        except ImportError:
            self.var_error.set("matplotlib is required for charts. Run: pip install matplotlib")
            return

        outputs = self._last_outputs
        if outputs is None:
            self.var_error.set("No results to chart yet. Enter inputs first.")
            return

        top = tk.Toplevel(self.master)
        top.title("Monthly Expense Chart")
        top.geometry("980x680")
        top.columnconfigure(0, weight=1)
        top.rowconfigure(1, weight=1)

        mode_var = tk.StringVar(value="expenses")
        mode_frame = ttk.Frame(top)
        mode_frame.grid(row=0, column=0, sticky="w", padx=12, pady=(10, 4))
        ttk.Radiobutton(
            mode_frame, text="Expenses breakdown", value="expenses", variable=mode_var,
        ).grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(
            mode_frame, text="Full picture (all outflows)", value="outflows", variable=mode_var,
        ).grid(row=0, column=1, sticky="w", padx=16)

        fig = Figure(figsize=(9.8, 5.8), dpi=100)
        fig.patch.set_facecolor("#f8f8f8")
        ax = fig.add_subplot(111)

        mpl_canvas = FigureCanvasTkAgg(fig, master=top)
        mpl_canvas.get_tk_widget().grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))

        COLORS = [
            "#1565c0", "#2e7d32", "#ef6c00", "#6a1b9a", "#00838f",
            "#ad1457", "#5d4037", "#4527a0", "#558b2f", "#e65100",
            "#0277bd", "#37474f", "#c0ca33", "#6d4c41",
        ]
        REMAINING_COLOR = "#e0e0e0"

        def build_slices(mode: str) -> List[tuple[str, float]]:
            expense_items = [
                ("Housing", outputs.housing_monthly),
                ("Groceries", outputs.groceries),
                ("Daycare", outputs.daycare),
                ("Power", outputs.power),
                ("Water", outputs.water),
                ("Internet", outputs.internet),
                ("Car insurance", outputs.car_insurance),
                ("Renters insurance", outputs.renters_insurance),
                ("Cell phone", outputs.cell),
                ("Gas", outputs.gas),
            ]
            if mode == "outflows":
                items = expense_items + [
                    ("Federal tax", outputs.fed_monthly),
                    ("Alabama tax", outputs.al_monthly),
                    ("Social Security", outputs.ss_monthly),
                    ("Medicare", outputs.medicare_monthly),
                    ("Health insurance", outputs.insurance_monthly),
                ]
            else:
                items = expense_items
            slices = [(name, value) for name, value in items if value > 0]
            slices.sort(key=lambda x: x[1], reverse=True)
            return slices

        def draw_chart(*_: object) -> None:
            ax.clear()
            mode = mode_var.get()
            slices = build_slices(mode)
            gross = max(0.0, outputs.monthly_gross)

            if not slices:
                ax.text(0.5, 0.5, "No positive values to display.",
                        ha="center", va="center", transform=ax.transAxes)
                mpl_canvas.draw()
                return

            total_shown = sum(v for _, v in slices)
            if mode == "outflows" and outputs.remaining > 0:
                slices.append(("Remaining", outputs.remaining))

            labels = [name for name, _ in slices]
            values = [value for _, value in slices]
            total = sum(values)

            # Consolidate slices < 2% of total into Other
            threshold = total * 0.02
            main_slices = [(l, v) for l, v in zip(labels, values)
                           if v >= threshold or l == "Remaining"]
            other_val = sum(v for l, v in zip(labels, values)
                            if v < threshold and l != "Remaining")
            if other_val > 0:
                insert_idx = next(
                    (i for i, (l, _) in enumerate(main_slices) if l == "Remaining"),
                    len(main_slices)
                )
                main_slices.insert(insert_idx, ("Other", other_val))
            labels = [l for l, _ in main_slices]
            values = [v for _, v in main_slices]

            color_idx = 0
            slice_colors = []
            for lbl in labels:
                if lbl == "Remaining":
                    slice_colors.append(REMAINING_COLOR)
                else:
                    slice_colors.append(COLORS[color_idx % len(COLORS)])
                    color_idx += 1

            def autopct(pct: float) -> str:
                return f"{pct:.1f}%" if pct >= 3.5 else ""

            wedges, _, autotexts = ax.pie(
                values,
                colors=slice_colors,
                autopct=autopct,
                startangle=140,
                pctdistance=0.78,
                wedgeprops={"linewidth": 0.6, "edgecolor": "white"},
            )
            for at in autotexts:
                at.set_fontsize(8)

            legend_labels = [
                f"{l}  —  {_format_currency(v)}  ({v / gross * 100:.1f}% of gross)"
                if l != "Remaining" else f"{l}  —  {_format_currency(v)}"
                for l, v in zip(labels, values)
            ]
            ax.legend(
                wedges, legend_labels,
                title="Category",
                loc="center left",
                bbox_to_anchor=(1.01, 0.5),
                fontsize=8.5,
                title_fontsize=9,
                framealpha=0.9,
            )

            if mode == "outflows":
                title = (f"Monthly Gross: {_format_currency(gross)}"
                         f"   |   Total Outflows: {_format_currency(total_shown)}")
            else:
                title = (f"Monthly Gross: {_format_currency(gross)}"
                         f"   |   Total Expenses: {_format_currency(outputs.total_expenses)}")
            ax.set_title(title, fontsize=10, pad=14)
            fig.tight_layout()
            mpl_canvas.draw()

        mode_var.trace_add("write", draw_chart)
        draw_chart()


    def show_cliff_chart(self) -> None:
        # Plot monthly remaining vs annual income, highlighting benefit cliffs.
        try:
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        except ImportError:
            self.var_error.set("matplotlib is required for charts. Run: pip install matplotlib")
            return

        county_name = self.var_county.get()
        scenario_label = self.var_scenario.get()
        if not county_name or not scenario_label:
            self.var_error.set("Select a county and scenario first.")
            return

        scenario = self.scenario_by_label[scenario_label]
        data = self.county_expenses[county_name]

        home_inputs = self._parse_home_inputs()
        if home_inputs is None:
            return
        daycare_children = self._parse_daycare_children()
        if daycare_children is None:
            return
        internet_cost = self._parse_float(self.var_internet_cost.get(), "internet")
        if internet_cost is None:
            return
        cell_cost = self._parse_float(self.var_cell_cost.get(), "cell phone")
        if cell_cost is None:
            return
        housing_choice = self.var_housing.get()

        size = max(1, min(4, scenario.people))

        # Income split ratio for dual-income households
        if scenario.dual_income:
            p1 = self._compute_parent_income(
                self.var_income_mode.get(), self.var_annual_income.get(),
                self.var_hourly_wage.get(), self.var_hours_week.get(),
                self.var_weeks_year.get(), "Parent 1",
            ) or 0.0
            p2 = self._compute_parent_income(
                self.var_income_mode_2.get(), self.var_annual_income_2.get(),
                self.var_hourly_wage_2.get(), self.var_hours_week_2.get(),
                self.var_weeks_year_2.get(), "Parent 2",
            ) or 0.0
            ratio = p1 / (p1 + p2) if (p1 + p2) > 0 else 0.5
        else:
            ratio = 1.0

        # Insurance cost to apply above the Medicaid threshold
        ins_type = self.var_insurance_type.get()
        above_medicaid_ins = (
            data.EmpSubInsFamily if ins_type == "family" else data.EmpSubInsSingle
        )
        if self.var_insurance_mode.get() == "manual":
            try:
                manual_total = float(self.var_emp_sub.get() or 0) + float(self.var_marketplace.get() or 0)
                if manual_total > 0:
                    above_medicaid_ins = manual_total
            except ValueError:
                pass

        medicaid_limit_mo = MEDICAID_138_GROSS_LIMIT.get(size, 9999)
        snap_limit_mo = SNAP_130_GROSS_LIMIT.get(size, 9999)

        # Income range: $1k to max($100k, 150% county median), $500 steps
        max_income = max(100_000, round(data.MedianIncome * 1.5 / 10_000) * 10_000)
        incomes = range(1_000, max_income + 500, 500)

        remainings: List[float] = []
        net_resources_list: List[float] = []

        for income in incomes:
            monthly_gross = income / 12.0
            ins = 0.0 if monthly_gross <= medicaid_limit_mo else above_medicaid_ins
            p1_inc = income * ratio if scenario.dual_income else float(income)
            p2_inc = income * (1 - ratio) if scenario.dual_income else 0.0

            inputs = CalcInputs(
                county_name=county_name,
                scenario=scenario,
                housing_choice=housing_choice,
                annual_income=float(income),
                insurance_monthly=ins,
                parent1_income=p1_inc,
                parent2_income=p2_inc,
                daycare_children=daycare_children,
                internet_monthly=internet_cost,
                cell_monthly=cell_cost,
                housing_mode=str(home_inputs["housing_mode"]),
                home_price=float(home_inputs["home_price"]),
                mortgage_years=int(home_inputs["mortgage_years"]),
                down_payment_mode=str(home_inputs["down_payment_mode"]),
                down_payment_value=float(home_inputs["down_payment_value"]),
                mortgage_rate_annual=float(home_inputs["mortgage_rate_annual"]),
                pmi_rate_annual=float(home_inputs["pmi_rate_annual"]),
                home_insurance_monthly=float(home_inputs["home_insurance_monthly"]),
                property_tax_monthly=float(home_inputs["property_tax_monthly"]),
            )
            try:
                out = calculate(inputs, self.county_expenses)
                remainings.append(out.remaining)
                net_resources_list.append(out.net_resources)
            except Exception:
                remainings.append(float("nan"))
                net_resources_list.append(float("nan"))

        # Build the chart window
        top = tk.Toplevel(self.master)
        top.title(f"Benefit Cliff — {scenario_label} | {county_name} County")
        top.geometry("980x640")
        top.columnconfigure(0, weight=1)
        top.rowconfigure(0, weight=1)

        fig = Figure(figsize=(9.8, 5.8), dpi=100)
        fig.patch.set_facecolor("#f8f8f8")
        ax = fig.add_subplot(111)

        incomes_k = [i / 1_000 for i in incomes]
        snap_k = snap_limit_mo * 12 / 1_000
        med_k = medicaid_limit_mo * 12 / 1_000
        max_k = max_income / 1_000

        # Shaded benefit zones
        ax.axvspan(0, snap_k, color="#c8e6c9", alpha=0.35)
        ax.axvspan(snap_k, med_k, color="#fff9c4", alpha=0.55)
        ax.axvspan(med_k, max_k, color="#eeeeee", alpha=0.45)

        # Net resources (dashed) and remaining after expenses (solid)
        ax.plot(incomes_k, net_resources_list, color="#1976d2", linewidth=1.4,
                linestyle="--", alpha=0.7, label="Net resources (after tax + SNAP − insurance)")
        ax.plot(incomes_k, remainings, color="#1a237e", linewidth=2.2,
                label="Monthly remaining after all expenses")

        # Break-even reference
        ax.axhline(0, color="#333333", linewidth=1.0, linestyle="-", alpha=0.55)

        # Cliff threshold lines
        ax.axvline(snap_k, color="#e65100", linewidth=1.8, linestyle=":",
                   label=f"SNAP cliff — 130% FPL  (${snap_limit_mo * 12:,.0f}/yr)")
        ax.axvline(med_k, color="#7b1fa2", linewidth=1.8, linestyle=":",
                   label=f"Medicaid cliff — 138% FPL  (${medicaid_limit_mo * 12:,.0f}/yr)")

        # Current income marker
        if self._last_outputs and self._last_outputs.annual_income > 0:
            cur_k = self._last_outputs.annual_income / 1_000
            ax.axvline(cur_k, color="#c62828", linewidth=1.5, linestyle="-", alpha=0.8,
                       label=f"Current income  (${self._last_outputs.annual_income:,.0f}/yr)")

        # Zone labels positioned just above the bottom of the plot
        ylims = ax.get_ylim()
        label_y = ylims[0] + (ylims[1] - ylims[0]) * 0.03
        ax.text(snap_k / 2, label_y, "SNAP +\nMedicaid", ha="center", va="bottom",
                fontsize=7.5, color="#2e7d32", alpha=0.85)
        ax.text((snap_k + med_k) / 2, label_y, "Medicaid\nonly", ha="center", va="bottom",
                fontsize=7.5, color="#f57f17", alpha=0.9)
        ax.text((med_k + max_k) / 2, label_y, "No\nbenefits", ha="center", va="bottom",
                fontsize=7.5, color="#757575", alpha=0.9)

        ax.set_xlabel("Annual Household Income ($thousands)", fontsize=11)
        ax.set_ylabel("Monthly Amount ($)", fontsize=11)
        ax.set_title(
            f"Benefit Cliff — {scenario_label}\n{county_name} County, AL",
            fontsize=12, fontweight="bold",
        )
        ax.legend(loc="lower right", fontsize=8.5, framealpha=0.92)
        ax.grid(True, alpha=0.22)
        ax.set_xlim(0, max_k)
        fig.tight_layout()

        mpl_canvas = FigureCanvasTkAgg(fig, master=top)
        mpl_canvas.draw()
        mpl_canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew", padx=8, pady=8)


    def _build_trends_tab(self) -> None:
        self._zhvi_history = None
        self._trends_fig = None
        self._trends_mpl_canvas = None

        trends_tab = ttk.Frame(self.notebook)
        self.notebook.add(trends_tab, text="Historical Trends")
        trends_tab.columnconfigure(0, weight=1)
        trends_tab.rowconfigure(1, weight=1)

        ctrl = ttk.Frame(trends_tab)
        ctrl.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))

        ttk.Label(ctrl, text="County:").grid(row=0, column=0, sticky="w")
        counties = sorted(self.county_expenses.keys())
        self.var_trends_county = tk.StringVar()
        ttk.Combobox(
            ctrl, textvariable=self.var_trends_county,
            values=counties, state="readonly", width=22,
        ).grid(row=0, column=1, sticky="w", padx=(6, 20))

        self.var_trends_view = tk.StringVar(value="indexed")
        ttk.Radiobutton(ctrl, text="Indexed (first year = 100)", value="indexed",
                        variable=self.var_trends_view).grid(row=0, column=2, sticky="w")
        ttk.Radiobutton(ctrl, text="Actual ($)", value="actual",
                        variable=self.var_trends_view).grid(row=0, column=3, sticky="w", padx=(12, 20))

        ttk.Button(ctrl, text="Draw Chart", command=self._draw_trends_chart).grid(
            row=0, column=4, sticky="w"
        )

        self.var_trends_status = tk.StringVar()
        ttk.Label(ctrl, textvariable=self.var_trends_status, foreground="#b00020").grid(
            row=1, column=0, columnspan=5, sticky="w", pady=(4, 0)
        )

        self._trends_chart_frame = ttk.Frame(trends_tab)
        self._trends_chart_frame.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self._trends_chart_frame.columnconfigure(0, weight=1)
        self._trends_chart_frame.rowconfigure(0, weight=1)

        self._trends_placeholder = ttk.Label(
            self._trends_chart_frame,
            text=(
                "Select a county above and click Draw Chart.\n\n"
                "If no data appears, generate it first:\n"
                "  python data/prep_zhvi_history.py data/County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"
            ),
            foreground="#555555",
            justify="left",
        )
        self._trends_placeholder.grid(row=0, column=0, padx=20, pady=20, sticky="nw")

    def _draw_trends_chart(self) -> None:
        try:
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        except ImportError:
            self.var_trends_status.set("matplotlib is required. Run: pip install matplotlib")
            return

        county = self.var_trends_county.get()
        if not county:
            self.var_trends_status.set("Select a county first.")
            return

        if self._zhvi_history is None:
            hist_path = updater.get_data_path("zhvi_al_history.json")
            if not hist_path.exists():
                self.var_trends_status.set(
                    "Historical data not found. Run: python data/prep_zhvi_history.py <csv_file>"
                )
                return
            try:
                self._zhvi_history = json.loads(hist_path.read_text(encoding="utf-8"))
            except Exception as exc:
                self.var_trends_status.set(f"Error loading data: {exc}")
                return

        if county not in self._zhvi_history:
            self.var_trends_status.set(f"No historical data for {county} County.")
            return

        self.var_trends_status.set("")
        county_series = self._zhvi_history[county]
        sorted_months = sorted(county_series.keys())
        home_values = [county_series[m] for m in sorted_months]
        wage_annual = [_fed_min_wage_at(m) * 2080 for m in sorted_months]
        view = self.var_trends_view.get()
        x = list(range(len(sorted_months)))

        if self._trends_fig is None:
            self._trends_fig = Figure(figsize=(9.5, 5.5), dpi=100)
            self._trends_mpl_canvas = FigureCanvasTkAgg(
                self._trends_fig, master=self._trends_chart_frame
            )
            self._trends_mpl_canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew")
            self._trends_placeholder.grid_remove()

        self._trends_fig.clear()
        self._trends_fig.patch.set_facecolor("#f8f8f8")

        if view == "indexed":
            ax = self._trends_fig.add_subplot(111)
            base_home = home_values[0]
            base_wage = wage_annual[0]
            idx_home = [v / base_home * 100 for v in home_values]
            idx_wage = [v / base_wage * 100 for v in wage_annual]
            pct_home = idx_home[-1] - 100
            pct_wage = idx_wage[-1] - 100
            ax.plot(x, idx_home, color="#1565c0", linewidth=2,
                    label=f"{county} median home value (+{pct_home:.0f}% since {sorted_months[0][:4]})")
            ax.plot(x, idx_wage, color="#e65100", linewidth=2, linestyle="--",
                    label=f"Annual income at federal min wage (+{pct_wage:.0f}% since {sorted_months[0][:4]})")
            ax.axhline(100, color="#aaaaaa", linewidth=0.8, linestyle=":")
            ax.set_ylabel(f"Index ({sorted_months[0][:4]} = 100)", fontsize=11)
            ax.legend(loc="upper left", fontsize=9, framealpha=0.92)
            ax.grid(True, alpha=0.25)
            ax_ticks = ax
        else:
            ax1 = self._trends_fig.add_subplot(111)
            ax2 = ax1.twinx()
            ax1.plot(x, home_values, color="#1565c0", linewidth=2, label="Median home value")
            ax2.plot(x, wage_annual, color="#e65100", linewidth=2, linestyle="--",
                     label="Annual income at federal min wage")
            ax1.set_ylabel("Median Home Value ($)", color="#1565c0", fontsize=11)
            ax2.set_ylabel("Annual Min-Wage Income ($)", color="#e65100", fontsize=11)
            ax1.tick_params(axis="y", labelcolor="#1565c0")
            ax2.tick_params(axis="y", labelcolor="#e65100")
            lines1, lbl1 = ax1.get_legend_handles_labels()
            lines2, lbl2 = ax2.get_legend_handles_labels()
            ax1.legend(lines1 + lines2, lbl1 + lbl2, loc="upper left", fontsize=9, framealpha=0.92)
            ax1.grid(True, alpha=0.25)
            ax_ticks = ax1

        year_pos = [i for i, m in enumerate(sorted_months)
                    if m.endswith("-01") and int(m[:4]) % 2 == 0]
        year_lbl = [m[:4] for m in sorted_months
                    if m.endswith("-01") and int(m[:4]) % 2 == 0]
        ax_ticks.set_xticks(year_pos)
        ax_ticks.set_xticklabels(year_lbl, rotation=45, ha="right")
        ax_ticks.set_xlim(0, len(sorted_months) - 1)
        ax_ticks.set_xlabel("Year", fontsize=11)
        ax_ticks.set_title(
            f"Home Value vs. Minimum Wage Income \u2014 {county} County, AL",
            fontsize=12, fontweight="bold",
        )

        note = (
            "Alabama has no state minimum wage; follows federal.  "
            "Federal minimum wage: $7.25/hr since Jul 2009 (unchanged for 15+ years)."
        )
        self._trends_fig.text(
            0.01, 0.01, note, fontsize=7.5, color="#666666", verticalalignment="bottom"
        )
        self._trends_fig.tight_layout(rect=[0, 0.06, 1, 1])
        self._trends_mpl_canvas.draw()

    def find_breakeven(self) -> None:
        request = self._build_calc_request()
        if request is None:
            self.var_error.set("Complete all inputs first, then click Find Break-Even.")
            return

        calc_base, scenario, income_1, income_2 = request
        total = income_1 + income_2
        ratio = income_1 / total if total > 0 else 1.0
        size = max(1, min(4, scenario.people))
        data = self.county_expenses[calc_base.county_name]
        ins_type = self.var_insurance_type.get()
        above_ins = data.EmpSubInsFamily if ins_type == "family" else data.EmpSubInsSingle
        if self.var_insurance_mode.get() == "manual":
            try:
                mt = float(self.var_emp_sub.get() or 0) + float(self.var_marketplace.get() or 0)
                if mt > 0:
                    above_ins = mt
            except ValueError:
                pass

        snap_annual = SNAP_130_GROSS_LIMIT.get(size, 0) * 12
        medicaid_annual = MEDICAID_138_GROSS_LIMIT.get(size, 0) * 12

        def _rem(annual_income: float) -> float:
            mg = annual_income / 12.0
            ins = 0.0 if mg <= MEDICAID_138_GROSS_LIMIT.get(size, 0) else above_ins
            p1 = annual_income * ratio if scenario.dual_income else annual_income
            p2 = annual_income * (1 - ratio) if scenario.dual_income else 0.0
            inp = CalcInputs(
                county_name=calc_base.county_name, scenario=scenario,
                housing_choice=calc_base.housing_choice,
                annual_income=annual_income, insurance_monthly=ins,
                parent1_income=p1, parent2_income=p2,
                daycare_children=calc_base.daycare_children,
                internet_monthly=calc_base.internet_monthly,
                cell_monthly=calc_base.cell_monthly,
                housing_mode=calc_base.housing_mode,
                home_price=calc_base.home_price,
                mortgage_years=calc_base.mortgage_years,
                down_payment_mode=calc_base.down_payment_mode,
                down_payment_value=calc_base.down_payment_value,
                mortgage_rate_annual=calc_base.mortgage_rate_annual,
                pmi_rate_annual=calc_base.pmi_rate_annual,
                home_insurance_monthly=calc_base.home_insurance_monthly,
                property_tax_monthly=calc_base.property_tax_monthly,
            )
            try:
                return calculate(inp, self.county_expenses).remaining
            except Exception:
                return 0.0

        # Binary search: lowest income where remaining >= 0
        lo, hi = 0.0, 500_000.0
        for _ in range(40):
            mid = (lo + hi) / 2.0
            if _rem(mid) < 0:
                lo = mid
            else:
                hi = mid
        breakeven = hi

        # Check if a cliff dip pushes remaining negative again after first crossing
        cliff_second = None
        if breakeven < snap_annual:
            post_snap = _rem(snap_annual * 1.05)
            if post_snap < 0:
                lo2, hi2 = snap_annual, 500_000.0
                for _ in range(40):
                    mid2 = (lo2 + hi2) / 2.0
                    if _rem(mid2) < 0:
                        lo2 = mid2
                    else:
                        hi2 = mid2
                cliff_second = hi2

        be_gross = breakeven / 12.0
        snap_at_be = estimate_snap_monthly(be_gross, scenario.people)
        medicaid_at_be = be_gross <= MEDICAID_138_GROSS_LIMIT.get(size, 0)
        hourly = breakeven / 2080.0

        R = []
        R.append(f"Household:  {scenario.label}")
        R.append(f"County:     {calc_base.county_name}")
        R.append("")

        if cliff_second is not None:
            snap_lost = SNAP_AVG_BENEFIT.get(size, 0)
            R.append("BENEFIT CLIFF WARNING")
            R.append("-" * 48)
            R.append(f"Expenses covered at ${breakeven:,.0f}/yr — but this is below")
            R.append(f"the SNAP cliff (${snap_annual:,.0f}/yr).")
            R.append("")
            R.append(f"Above the cliff you lose ~${snap_lost:,.0f}/mo in SNAP and")
            R.append( "fall back into a monthly deficit.")
            R.append("")
            R.append( "True break-even (above the cliff):")
            R.append(f"  ${cliff_second:,.0f}/yr  =  ${cliff_second/12:,.0f}/mo  =  ${cliff_second/2080:.2f}/hr")
            R.append("")
            R.append(f"You must earn ${cliff_second - snap_annual:,.0f}/yr MORE than the")
            R.append( "SNAP cliff just to break even.")
        else:
            R.append( "To cover all monthly expenses:")
            R.append(f"  Annual:  ${breakeven:,.2f}/yr")
            R.append(f"  Monthly: ${breakeven/12:,.2f}/mo")
            R.append(f"  Hourly:  ${hourly:.2f}/hr  (40 hrs x 52 wks)")
            R.append("")
            R.append( "Benefits at break-even income:")
            snap_str = (
                f"${snap_at_be:,.0f}/mo (still eligible)"
                if snap_at_be > 0
                else "Lost (above 130% FPL)"
            )
            med_str = (
                "Eligible"
                if medicaid_at_be
                else "Lost (above 138% FPL -- insurance cost applies)"
            )
            R.append(f"  SNAP:     {snap_str}")
            R.append(f"  Medicaid: {med_str}")
            if breakeven > snap_annual:
                snap_lost = SNAP_AVG_BENEFIT.get(size, 0)
                R.append("")
                R.append(f"  Note: SNAP cliff crossed. Without benefit loss you")
                R.append(f"  would only need ${breakeven - snap_lost * 12:,.0f}/yr.")

        R.append("")
        R.append("-" * 48)
        R.append( "For reference:")
        R.append( "  Federal minimum wage:  $7.25/hr = $15,080/yr")
        R.append( "  AL has no state minimum wage (follows federal)")
        R.append(f"  SNAP cliff  ({size}-person):    ${snap_annual:,.0f}/yr")
        R.append(f"  Medicaid cliff ({size}-person): ${medicaid_annual:,.0f}/yr")

        top = tk.Toplevel(self.master)
        top.title("Break-Even Analysis")
        top.resizable(False, False)
        frm = ttk.Frame(top, padding=16)
        frm.grid(row=0, column=0, sticky="nsew")
        ttk.Label(frm, text="Break-Even Income Finder",
                  font=("Segoe UI", 12, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 8))
        txt = tk.Text(
            frm, width=54, height=len(R) + 1, wrap="none",
            font=("Courier New", 10), relief="flat",
        )
        txt.insert("1.0", "\n".join(R))
        txt.configure(state="disabled")
        txt.grid(row=1, column=0, sticky="nsew")
        ttk.Button(frm, text="Close", command=top.destroy).grid(row=2, column=0, pady=(10, 0))

    def export_csv(self) -> None:
        request = self._build_calc_request()
        if request is None:
            return
        calc_inputs, scenario, income_1, income_2 = request

        try:
            outputs = calculate(calc_inputs, self.county_expenses)
        except KeyError:
            self.var_error.set("County data missing. Please update the county JSON.")
            return

        path = filedialog.asksaveasfilename(
            title="Export CSV",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
        )
        if not path:
            return

        rows = []
        rows.append(["Summary", "Annual income", outputs.annual_income])
        rows.append(["Summary", "Parent 1 annual income", income_1])
        if self._is_dual_income():
            rows.append(["Summary", "Parent 2 annual income", income_2])
        rows.append(["Summary", "Monthly gross", outputs.monthly_gross])
        rows.append(["Summary", "Net resources", outputs.net_resources])
        rows.append(["Summary", "Total expenses", outputs.total_expenses])
        rows.append(["Summary", "Remaining", outputs.remaining])
        rows.append(["Summary", "Assumptions version", ASSUMPTIONS_VERSION])

        rows.append(["Taxes", "Federal monthly", outputs.fed_monthly])
        rows.append(["Taxes", "Alabama monthly", outputs.al_monthly])
        rows.append(["Taxes", "Social Security monthly", outputs.ss_monthly])
        rows.append(["Taxes", "Medicare monthly", outputs.medicare_monthly])
        rows.append(["Taxes", "FICA total (SS + Medicare) monthly", outputs.payroll_total_monthly])

        rows.append(["Expenses", "Rent", outputs.rent])
        rows.append(["Expenses", "Housing monthly used", outputs.housing_monthly])
        rows.append(["Expenses", "Mortgage P+I", outputs.mortgage_pi_monthly])
        rows.append(["Expenses", "PMI", outputs.pmi_monthly])
        rows.append(["Expenses", "Home insurance", outputs.home_insurance_monthly])
        rows.append(["Expenses", "Property tax (monthly)", outputs.property_tax_monthly])
        rows.append(["Expenses", "Down payment", outputs.down_payment_amount])
        rows.append(["Expenses", "Loan amount", outputs.loan_amount])
        rows.append(["Expenses", "Total home paid", outputs.total_home_paid])
        rows.append(["Expenses", "Power", outputs.power])
        rows.append(["Expenses", "Water", outputs.water])
        rows.append(["Expenses", "Internet", outputs.internet])
        rows.append(["Expenses", "Utilities total", outputs.utilities_total])
        rows.append(["Expenses", "Car insurance", outputs.car_insurance])
        rows.append(["Expenses", "Renters insurance", outputs.renters_insurance])
        rows.append(["Expenses", "Cell phone", outputs.cell])
        rows.append(["Expenses", "Groceries", outputs.groceries])
        rows.append(["Expenses", "Gas", outputs.gas])
        rows.append(["Expenses", "Daycare", outputs.daycare])

        rows.append(["Benefits", "SNAP monthly", outputs.snap_monthly])
        rows.append(["Benefits", "Insurance monthly", outputs.insurance_monthly])

        meta = {
            "County": calc_inputs.county_name,
            "Scenario": scenario.label,
            "Housing": self.var_housing.get(),
            "Housing mode": self.var_housing_mode.get(),
            "Children in daycare": self.var_daycare_children.get(),
            "Income mode (Parent 1)": self.var_income_mode.get(),
            "Income mode (Parent 2)": self.var_income_mode_2.get() if self._is_dual_income() else "",
            "Parent 1 annual income": income_1,
            "Parent 2 annual income": income_2 if self._is_dual_income() else 0.0,
            "Assumptions": ASSUMPTIONS_VERSION,
        }
        rows.append(["Meta", "Inputs", json.dumps(meta)])

        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["Section", "Item", "Amount"])
            writer.writerows(rows)

    def reset_defaults(self) -> None:
        counties = sorted(self.county_expenses.keys())
        self._suspend_recalc = True
        self._user_has_interacted = False
        try:
            self.var_county.set(counties[0] if counties else "")
            self.var_scenario.set(self.scenarios[0].label if self.scenarios else "")
            self.var_housing_mode.set("rent")
            self.var_housing.set("1 Bedroom")

            self.var_income_mode.set("annual")
            self.var_annual_income.set("")
            self.var_hourly_wage.set("")
            self.var_hours_week.set("40")
            self.var_weeks_year.set("52")

            self.var_income_mode_2.set("annual")
            self.var_annual_income_2.set("")
            self.var_hourly_wage_2.set("")
            self.var_hours_week_2.set("40")
            self.var_weeks_year_2.set("52")

            self.var_insurance_mode.set("medicaid")
            self.var_insurance_type.set("single")
            self.var_emp_sub.set("")
            self.var_marketplace.set("")
            self.var_home_price.set("")
            self.var_mortgage_years.set("30")
            self.var_down_payment_mode.set("percent")
            self.var_down_payment_value.set("20")
            self.var_mortgage_rate.set("6.50")
            self.var_pmi_rate.set("0.80")
            self.var_home_insurance.set("")
            self.var_property_tax.set("0.00")

            self.var_cell_lines.set("1")
            self.var_cell_cost.set("")
            self.var_internet_cost.set("")

            self.var_error.set("")
            if counties:
                self.var_county.set(counties[0])
            self._set_default_daycare_from_scenario()
            self._set_default_cell_lines_from_scenario()
            self._set_default_income_from_county()
            self._set_default_insurance_from_county()
            self._set_default_home_values_from_county()
            self._set_default_internet_from_county()
        finally:
            self._suspend_recalc = False
        self._set_results_visible(False, "Select inputs to see results.")
        self.recalculate()

    def _on_update_message(self, message: str) -> None:
        """Handle an update notification from the background updater thread."""
        if not message:
            return
        app_update = updater.parse_app_update_message(message)
        if app_update:
            version, url, notes = app_update
            body = f"Version {version} is available."
            if notes:
                body += f"\n\n{notes}"
            body += "\n\nOpen the download page now?"
            if messagebox.askyesno("App Update Available", body, parent=self.master):
                webbrowser.open(url)
        else:
            self.var_update_status.set(f"  \u21ba  {message}")

    def _reload_county_data(self) -> None:
        self.county_expenses, self.county_quality_issues = _load_county_expenses()
        self.combo_county["values"] = sorted(self.county_expenses.keys())
        self._refresh_data_quality_message()
        self.recalculate()


def run_app() -> None:
    updater.ensure_user_data()
    root = tk.Tk()
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    root.geometry(WINDOW_GEOMETRY_COMPACT)
    app = App(root)
    updater.check_for_updates(
        lambda msg: root.after(0, lambda m=msg: app._on_update_message(m))
    )
    root.minsize(760, 540)
    root.mainloop()
