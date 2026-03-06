"""
Populate Groceries_1p/2p/3p/4p from the EPI Family Budget Calculator full dataset.

Usage:
    python data/load_epi.py <path-to-epi-file>

The EPI file can be .xlsx or .csv. Drop the downloaded file anywhere and pass
the path (or just the filename if it's in the project root or data/ folder).

On first run the script prints the column names and unique family-type values
it finds so you can verify the mapping before any data is written.
Pass --apply to actually write to expenses_al_counties.json.
"""
from __future__ import annotations

import csv
import json
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
JSON_PATH = ROOT / "data" / "expenses_al_counties.json"

# ---------------------------------------------------------------------------
# How EPI family type codes map to our grocery household sizes.
# EPI 2026 format uses short codes: 1p0c = 1 parent 0 children, etc.
# ---------------------------------------------------------------------------
FAMILY_TYPE_MAP: dict[str, str] = {
    "1p0c": "Groceries_1p",   # 1 adult, 0 children
    "2p0c": "Groceries_2p",   # 2 adults, 0 children
    "2p1c": "Groceries_3p",   # 2 adults, 1 child
    "2p2c": "Groceries_4p",   # 2 adults, 2 children
}

# EPI family type -> Daycare field (childcare column, monthly)
DAYCARE_TYPE_MAP: dict[str, str] = {
    "2p1c": "Daycare_1child",   # 2 adults, 1 child -> monthly childcare for 1 child
    "2p2c": "Daycare_2child",   # 2 adults, 2 children -> monthly childcare for 2 children
}

# Alabama FIPS state code prefix
AL_FIPS_PREFIX = "01"
AL_STATE_NAMES = {"alabama", "al", "AL"}


# ---------------------------------------------------------------------------
# Generic file loaders
# ---------------------------------------------------------------------------

def _parse_xlsx(path: Path, sheet_name: str = "County") -> tuple[list[str], list[list[str]]]:
    """Return (headers, rows) from the named sheet (default: 'County') of an xlsx file."""
    NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    with zipfile.ZipFile(path) as z:
        with z.open("xl/sharedStrings.xml") as f:
            sst = [
                " ".join(t.text or "" for t in si.iter(f"{{{NS}}}t")).strip()
                for si in ET.parse(f).getroot().findall(f".//{{{NS}}}si")
            ]
        # Resolve sheet name → file via workbook + rels
        with z.open("xl/workbook.xml") as f:
            wb = ET.parse(f).getroot()
        with z.open("xl/_rels/workbook.xml.rels") as f:
            rels_root = ET.parse(f).getroot()
        rid_to_target = {r.attrib["Id"]: r.attrib["Target"] for r in rels_root}

        sheet_file = None
        for sheet in wb.findall(f".//{{{NS}}}sheet"):
            if sheet.attrib.get("name", "").lower() == sheet_name.lower():
                rid = sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                target = rid_to_target.get(rid, "")
                sheet_file = f"xl/{target}" if not target.startswith("xl/") else target
                break
        if sheet_file is None:
            raise ValueError(f"Sheet {sheet_name!r} not found in {path}")

        with z.open(sheet_file) as f:
            ws = ET.parse(f).getroot()

    raw_rows: list[list[str]] = []
    for row in ws.findall(f".//{{{NS}}}row"):
        cells: list[str] = []
        for c in row.findall(f"{{{NS}}}c"):
            t = c.attrib.get("t", "")
            v_el = c.find(f"{{{NS}}}v")
            v = v_el.text if v_el is not None else ""
            if t == "s" and v:
                v = sst[int(v)]
            cells.append((v or "").strip())
        raw_rows.append(cells)

    if not raw_rows:
        return [], []
    # Normalize row widths
    width = max(len(r) for r in raw_rows)
    padded = [r + [""] * (width - len(r)) for r in raw_rows]
    # EPI 2026 format: row 0 = section labels ("Monthly", "Annual", ...),
    # row 1 = actual column headers.  Skip row 0.
    if all(v in ("", "Monthly", "Annual", "Rankings") for v in padded[0]):
        return padded[1], padded[2:]
    return padded[0], padded[1:]


def _parse_csv(path: Path) -> tuple[list[str], list[list[str]]]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        rows = list(reader)
    if not rows:
        return [], []
    return rows[0], rows[1:]


def load_file(path: Path) -> tuple[list[str], list[list[str]]]:
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xls"):
        return _parse_xlsx(path)
    if suffix == ".csv":
        return _parse_csv(path)
    # Try CSV fallback
    try:
        return _parse_csv(path)
    except Exception:
        raise ValueError(f"Unsupported file type: {path.suffix}")


# ---------------------------------------------------------------------------
# Column detection helpers
# ---------------------------------------------------------------------------

def _find_col(headers: list[str], *candidates: str) -> int | None:
    """Return the index of the first header that matches any candidate (case-insensitive)."""
    lower = [h.lower().strip() for h in headers]
    for candidate in candidates:
        c = candidate.lower()
        if c in lower:
            return lower.index(c)
    return None


def _detect_columns(headers: list[str]) -> dict[str, int | None]:
    return {
        "state":       _find_col(headers, "state abv.", "state", "statename", "state_name"),
        "county":      _find_col(headers, "county", "areaname", "area_name", "countyname", "county_name", "name"),
        "fips":        _find_col(headers, "county_fips", "fips", "geoid", "fips_code"),
        "family_type": _find_col(headers, "family", "family_type", "familytype", "family type", "type", "household_type"),
        # "Food" appears twice (monthly then annual); _find_col returns the FIRST match = monthly
        "food":        _find_col(headers, "food", "food_cost", "groceries"),
        # "Childcare" appears twice (monthly then annual); first match = monthly
        "childcare":   _find_col(headers, "childcare", "child care", "childcare_cost"),
    }


# ---------------------------------------------------------------------------
# Main logic
# ---------------------------------------------------------------------------

def inspect(headers: list[str], rows: list[list[str]], cols: dict[str, int | None]) -> None:
    print("=== COLUMN DETECTION ===")
    for name, idx in cols.items():
        label = headers[idx] if idx is not None else "NOT FOUND"
        idx_str = str(idx) if idx is not None else "—"
        print(f"  {name:12} -> col {idx_str:>4}  ({label!r})")

    print(f"\nTotal columns: {len(headers)}")
    print("All column names:")
    for i, h in enumerate(headers):
        print(f"  [{i:>3}] {h!r}")

    print(f"\nTotal data rows: {len(rows)}")

    # Sample unique family type values
    ft_col = cols["family_type"]
    if ft_col is not None:
        unique_ft = sorted(set(r[ft_col] for r in rows if ft_col < len(r) and r[ft_col]))
        print(f"\nUnique family_type values ({len(unique_ft)}):")
        for v in unique_ft:
            print(f"  {v!r}")

    # Sample state values
    st_col = cols["state"]
    if st_col is not None:
        unique_st = sorted(set(r[st_col] for r in rows if st_col < len(r) and r[st_col]))
        print(f"\nUnique state values (first 10 of {len(unique_st)}):")
        for v in unique_st[:10]:
            print(f"  {v!r}")

    print("\n--- Run with --apply to write data to expenses_al_counties.json ---")


def _is_alabama_row(row: list[str], cols: dict[str, int | None]) -> bool:
    """Return True if this row is for an Alabama county."""
    st_col = cols["state"]
    fips_col = cols["fips"]
    if st_col is not None and st_col < len(row):
        if row[st_col].strip().lower() in AL_STATE_NAMES:
            return True
    if fips_col is not None and fips_col < len(row):
        fips = row[fips_col].strip().zfill(5)
        if fips.startswith(AL_FIPS_PREFIX):
            return True
    return False


def _match_family_type(value: str) -> str | None:
    """Return the Groceries_Np key for this family type value, or None."""
    v = value.lower().strip()
    for pattern, key in FAMILY_TYPE_MAP.items():
        if pattern.lower() in v:
            return key
    return None


def _match_daycare_type(value: str) -> str | None:
    """Return the Daycare_Nchild key for this family type value, or None."""
    v = value.lower().strip()
    for pattern, key in DAYCARE_TYPE_MAP.items():
        if pattern.lower() in v:
            return key
    return None


def apply_data(headers: list[str], rows: list[list[str]], cols: dict[str, int | None], force: bool = False) -> None:
    county_col = cols["county"]
    ft_col = cols["family_type"]
    food_col = cols["food"]
    childcare_col = cols.get("childcare")

    if any(v is None for v in [county_col, ft_col, food_col]):
        missing = [k for k, v in cols.items() if v is None and k in ("county", "family_type", "food")]
        print(f"ERROR: Could not detect required columns: {missing}")
        print("Run without --apply to inspect the file and adjust FAMILY_TYPE_MAP / _detect_columns().")
        sys.exit(1)

    # Build lookup: county_name -> {grocery_field -> value, daycare_field -> value}
    al_data: dict[str, dict[str, float]] = {}
    unmatched_types: set[str] = set()

    for row in rows:
        if not _is_alabama_row(row, cols):
            continue
        if ft_col >= len(row) or county_col >= len(row) or food_col >= len(row):
            continue

        ft_raw = row[ft_col]
        grocery_key = _match_family_type(ft_raw)
        daycare_key = _match_daycare_type(ft_raw) if childcare_col is not None else None

        if grocery_key is None and daycare_key is None:
            unmatched_types.add(ft_raw)
            continue

        county_raw = row[county_col].strip()
        # Strip " County", " county" suffix that EPI sometimes includes
        county_name = county_raw.removesuffix(" County").removesuffix(" county").strip()

        if grocery_key is not None:
            raw_food = row[food_col].replace("$", "").replace(",", "").strip()
            try:
                al_data.setdefault(county_name, {})[grocery_key] = round(float(raw_food), 2)
            except ValueError:
                pass

        if daycare_key is not None and childcare_col is not None and childcare_col < len(row):
            raw_care = row[childcare_col].replace("$", "").replace(",", "").strip()
            try:
                al_data.setdefault(county_name, {})[daycare_key] = round(float(raw_care), 2)
            except ValueError:
                pass

    if unmatched_types:
        print(f"Note: {len(unmatched_types)} family type(s) not mapped (not needed): {sorted(unmatched_types)}")

    print(f"\nAlabama counties found in EPI data: {len(al_data)}")

    # Load existing JSON
    raw_json = json.loads(JSON_PATH.read_text(encoding="utf-8-sig"))

    grocery_fields = ["Groceries_1p", "Groceries_2p", "Groceries_3p", "Groceries_4p"]
    daycare_fields = ["Daycare_1child", "Daycare_2child"]

    grocery_filled: list[str] = []
    daycare_filled: list[str] = []
    skipped: list[str] = []
    no_match: list[str] = []

    for county_json, vals in raw_json.items():
        grocery_done = all(vals.get(f) is not None for f in grocery_fields)
        daycare_done = all(vals.get(f) is not None for f in daycare_fields)
        if grocery_done and daycare_done and not force:
            skipped.append(county_json)
            continue

        # Try to find a matching EPI county name
        epi_match = None
        for epi_name in al_data:
            if epi_name.lower() == county_json.lower():
                epi_match = epi_name
                break
        # Fuzzy: try without "St." vs "Saint", etc.
        if epi_match is None:
            normalized_json = county_json.lower().replace("st.", "saint").replace(".", "")
            for epi_name in al_data:
                normalized_epi = epi_name.lower().replace("st.", "saint").replace(".", "")
                if normalized_epi == normalized_json:
                    epi_match = epi_name
                    break

        if epi_match is None:
            no_match.append(county_json)
            continue

        epi_vals = al_data[epi_match]

        if not grocery_done or force:
            if all(k in epi_vals for k in grocery_fields):
                for field in grocery_fields:
                    vals[field] = epi_vals[field]
                grocery_filled.append(county_json)
            else:
                missing_keys = [k for k in grocery_fields if k not in epi_vals]
                print(f"  WARNING: {county_json} missing grocery family types: {missing_keys}")

        if (not daycare_done or force) and childcare_col is not None:
            if all(k in epi_vals for k in daycare_fields):
                for field in daycare_fields:
                    vals[field] = epi_vals[field]
                if county_json not in daycare_filled:
                    daycare_filled.append(county_json)
            else:
                missing_keys = [k for k in daycare_fields if k not in epi_vals]
                print(f"  WARNING: {county_json} missing daycare family types: {missing_keys}")

    JSON_PATH.write_text(json.dumps(raw_json, indent=2), encoding="utf-8")

    print(f"Groceries filled  {len(grocery_filled)} counties: {', '.join(grocery_filled)}")
    print(f"Daycare filled    {len(daycare_filled)} counties: {', '.join(daycare_filled)}")
    print(f"Skipped  {len(skipped)} counties (existing data kept): {', '.join(skipped)}")
    if no_match:
        print(f"No match {len(no_match)} counties (check names): {', '.join(no_match)}")
    print("\nDone. expenses_al_counties.json updated.")


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    flags = [a for a in sys.argv[1:] if a.startswith("-")]
    apply = "--apply" in flags

    if not args:
        print("Usage: python data/load_epi.py <epi-file.xlsx|csv> [--apply]")
        print()
        print("  Omit --apply to inspect column structure only.")
        print("  Add  --apply to write county food costs to expenses_al_counties.json.")
        sys.exit(1)

    file_path = Path(args[0])
    if not file_path.exists():
        # Try relative to project root and data/
        for base in [ROOT, ROOT / "data"]:
            candidate = base / args[0]
            if candidate.exists():
                file_path = candidate
                break

    if not file_path.exists():
        print(f"File not found: {args[0]}")
        sys.exit(1)

    print(f"Loading: {file_path}")
    headers, rows = load_file(file_path)
    cols = _detect_columns(headers)

    force = "--force" in flags
    if apply:
        apply_data(headers, rows, cols, force=force)
    else:
        inspect(headers, rows, cols)


if __name__ == "__main__":
    main()
