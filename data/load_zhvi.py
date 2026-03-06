"""
load_zhvi.py — Populate MedHomeCost in expenses_al_counties.json
from the Zillow Home Value Index (ZHVI) county-level CSV.

Usage:
    python data/load_zhvi.py data/County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv
    python data/load_zhvi.py data/County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv --apply
    python data/load_zhvi.py data/County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv --apply --force

Without --apply: dry run (prints what would change, writes nothing).
With --apply:    writes MedHomeCost to expenses_al_counties.json.
With --force:    overrides counties that already have a MedHomeCost value.
"""

import csv
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

JSON_PATH = Path(__file__).parent / "expenses_al_counties.json"
STATE_COL = "StateName"
NAME_COL = "RegionName"


def _most_recent_value(row, date_cols):
    for col in reversed(date_cols):
        val = row.get(col, "").strip()
        if val:
            try:
                return float(val)
            except ValueError:
                continue
    return None


def _normalize(name):
    return name.lower().replace("st.", "saint").replace(".", "").replace(" ", "").strip()


def load_zhvi(csv_path):
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []

        meta_cols = {"RegionID", "SizeRank", "RegionName", "RegionType",
                     "StateName", "State", "Metro", "StateCodeFIPS", "MunicipalCodeFIPS"}
        date_cols = [h for h in headers if h not in meta_cols]

        if not date_cols:
            print("ERROR: No date columns found. Check the CSV format.")
            sys.exit(1)

        print(f"Most recent month in data: {date_cols[-1]}")
        print(f"Historical range: {date_cols[0]} to {date_cols[-1]} ({len(date_cols)} months)")

        result = {}
        for row in reader:
            if row.get(STATE_COL, "").strip() != "AL":
                continue
            raw_name = row.get(NAME_COL, "").strip()
            county_name = raw_name.removesuffix(" County").removesuffix(" county").strip()
            value = _most_recent_value(row, date_cols)
            if value is not None:
                result[county_name] = round(value)
    return result


def _find_match(county_json, zhvi_data):
    if county_json in zhvi_data:
        return county_json
    norm_json = _normalize(county_json)
    for zhvi_name in zhvi_data:
        if _normalize(zhvi_name) == norm_json:
            return zhvi_name
    return None


def apply_data(zhvi_data, force=False):
    raw_json = json.loads(JSON_PATH.read_text(encoding="utf-8-sig"))

    filled = []
    skipped = []
    no_match = []

    for county_json, vals in raw_json.items():
        already_has = vals.get("MedHomeCost") is not None
        if already_has and not force:
            skipped.append(county_json)
            continue

        match = _find_match(county_json, zhvi_data)
        if match is None:
            no_match.append(county_json)
            continue

        vals["MedHomeCost"] = zhvi_data[match]
        filled.append(f"{county_json} (${zhvi_data[match]:,.0f})")

    JSON_PATH.write_text(json.dumps(raw_json, indent=2), encoding="utf-8")

    print(f"\nFilled   {len(filled)} counties:")
    for entry in filled:
        print(f"  {entry}")
    if skipped:
        print(f"\nSkipped  {len(skipped)} (already have data; use --force to override)")
    if no_match:
        print(f"\nNo match {len(no_match)}: {', '.join(no_match)}")
    print("\nDone. expenses_al_counties.json updated.")


def preview(zhvi_data):
    raw_json = json.loads(JSON_PATH.read_text(encoding="utf-8-sig"))
    print(f"\n{'County':<16}  {'ZHVI Value':>12}  {'Already has?':>12}")
    print("-" * 44)
    for county_json in raw_json:
        match = _find_match(county_json, zhvi_data)
        value_str = f"${zhvi_data[match]:>10,.0f}" if match else "  NO MATCH"
        has_str = "yes" if raw_json[county_json].get("MedHomeCost") is not None else "-"
        print(f"{county_json:<16}  {value_str:>12}  {has_str:>12}")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    flags = [a for a in sys.argv[1:] if a.startswith("-")]
    do_apply = "--apply" in flags
    force = "--force" in flags

    if not args:
        print("Usage: python data/load_zhvi.py <path_to_zhvi_csv> [--apply] [--force]")
        sys.exit(1)

    csv_path = Path(args[0])
    if not csv_path.exists():
        print(f"ERROR: File not found: {csv_path}")
        sys.exit(1)

    print(f"Loading: {csv_path}")
    zhvi_data = load_zhvi(csv_path)
    print(f"Alabama counties found in ZHVI data: {len(zhvi_data)}")

    if do_apply:
        apply_data(zhvi_data, force=force)
    else:
        print("\n-- DRY RUN (pass --apply to write changes) --")
        preview(zhvi_data)


if __name__ == "__main__":
    main()
