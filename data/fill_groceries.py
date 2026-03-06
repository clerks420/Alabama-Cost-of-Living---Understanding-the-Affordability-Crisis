"""
Fill missing Groceries_1p/2p/3p/4p values in expenses_al_counties.json using
USDA Thrifty Food Plan individual monthly costs (Mainland U.S., most recent month).

Formula (USDA household-size adjustment factors):
  1p: avg(Male 20-50, Female 20-50) * 1.20
  2p: (Male 20-50 + Female 20-50) * 1.10
  3p: (Male 20-50 + Female 20-50 + avg_child) * 1.05
  4p: (Male 20-50 + Female 20-50 + 2 * avg_child) * 1.00

avg_child = average of all child age groups (1yr through 9-11yr).

Only counties missing ALL FOUR grocery fields are updated.
Existing values are left unchanged.

Run from the project root:
    python data/fill_groceries.py
"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
MONTH_ORDER = {
    "January": 1, "February": 2, "March": 3, "April": 4,
    "May": 5, "June": 6, "July": 7, "Aug": 8,
    "Sep": 9, "October": 10, "Nov": 11, "Dec": 12,
}

ROOT = Path(__file__).resolve().parent.parent
XLSX_PATH = ROOT / "usda-thriftyplanjune2021-present.xlsx"
JSON_PATH = ROOT / "data" / "expenses_al_counties.json"

# USDA household-size adjustment multipliers (official USDA reference)
SIZE_ADJUSTMENTS = {1: 1.20, 2: 1.10, 3: 1.05, 4: 1.00}


def _load_usda_rows() -> list[list[str]]:
    with zipfile.ZipFile(XLSX_PATH) as z:
        with z.open("xl/sharedStrings.xml") as f:
            sst = [
                " ".join(t.text or "" for t in si.iter(f"{{{NS}}}t")).strip()
                for si in ET.parse(f).getroot().findall(f".//{{{NS}}}si")
            ]
        with z.open("xl/worksheets/sheet2.xml") as f:
            ws = ET.parse(f).getroot()

    rows = []
    for row in ws.findall(f".//{{{NS}}}row"):
        cells = []
        for c in row.findall(f"{{{NS}}}c"):
            t = c.attrib.get("t", "")
            v_el = c.find(f"{{{NS}}}v")
            v = v_el.text if v_el is not None else ""
            if t == "s" and v:
                v = sst[int(v)]
            cells.append(v)
        if len(cells) >= 9:
            rows.append(cells)
    return rows[1:]  # skip header


def _latest_individual_monthly_costs() -> tuple[float, float, float, str, str]:
    """
    Return (male_20_50, female_20_50, avg_child, month_name, year) for the
    most recent month of Mainland U.S. Thrifty monthly data.
    """
    all_rows = _load_usda_rows()

    mainland_monthly = [
        r for r in all_rows
        if r[0] == "Mainland U.S."
        and r[7] == "Monthly"
        and r[6] == "Thrifty"
        and r[1] == "Individual"
    ]

    # Find the latest year, then latest month within that year
    latest_year = max(r[4] for r in mainland_monthly)
    year_rows = [r for r in mainland_monthly if r[4] == latest_year]
    latest_month_num = max(MONTH_ORDER.get(r[5], 0) for r in year_rows)
    latest_month_name = next(k for k, v in MONTH_ORDER.items() if v == latest_month_num)

    snapshot = [r for r in year_rows if MONTH_ORDER.get(r[5], 0) == latest_month_num]

    def _cost(group: str, age: str) -> float:
        for r in snapshot:
            if r[2] == group and r[3] == age:
                return float(r[8])
        raise KeyError(f"Missing USDA row: group={group!r} age={age!r}")

    male_adult = _cost("Male", "20-50 years")
    female_adult = _cost("Female", "20-50 years")

    child_ages = ["1 year", "2-3 years", "4-5 years", "6-8 years", "9-11 years"]
    child_costs = [_cost("Child", age) for age in child_ages]
    avg_child = sum(child_costs) / len(child_costs)

    return male_adult, female_adult, avg_child, latest_month_name, latest_year


def _compute_grocery_costs(
    male: float, female: float, avg_child: float
) -> dict[str, float]:
    adult_sum = male + female
    avg_adult = adult_sum / 2.0
    return {
        "Groceries_1p": round(avg_adult * SIZE_ADJUSTMENTS[1], 2),
        "Groceries_2p": round(adult_sum * SIZE_ADJUSTMENTS[2], 2),
        "Groceries_3p": round((adult_sum + avg_child) * SIZE_ADJUSTMENTS[3], 2),
        "Groceries_4p": round((adult_sum + 2 * avg_child) * SIZE_ADJUSTMENTS[4], 2),
    }


def main() -> None:
    male, female, avg_child, month, year = _latest_individual_monthly_costs()
    grocery_values = _compute_grocery_costs(male, female, avg_child)

    print(f"USDA Thrifty Food Plan — {month} {year} (Mainland U.S., Monthly)")
    print(f"  Male 20-50:    ${male:.2f}")
    print(f"  Female 20-50:  ${female:.2f}")
    print(f"  Avg child:     ${avg_child:.2f}")
    print()
    print("Derived household grocery costs:")
    for k, v in grocery_values.items():
        print(f"  {k}: ${v:.2f}")
    print()

    raw = json.loads(JSON_PATH.read_text(encoding="utf-8-sig"))

    grocery_fields = ["Groceries_1p", "Groceries_2p", "Groceries_3p", "Groceries_4p"]
    filled = []
    skipped = []

    for county, vals in raw.items():
        already_has = all(vals.get(f) is not None for f in grocery_fields)
        if already_has:
            skipped.append(county)
            continue
        for field, value in grocery_values.items():
            vals[field] = value
        filled.append(county)

    JSON_PATH.write_text(json.dumps(raw, indent=2), encoding="utf-8")

    print(f"Filled {len(filled)} counties: {', '.join(filled)}")
    print(f"Skipped {len(skipped)} counties (existing data preserved): {', '.join(skipped)}")
    print()
    print("Done. expenses_al_counties.json updated.")


if __name__ == "__main__":
    main()
