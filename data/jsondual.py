#!/usr/bin/env python3
"""
AL County Expenses JSON Builder/Updater

What this script does:
1) Ensures ALL_AL_COUNTIES exist in the JSON and contain required schema fields.
2) Applies statewide defaults (CarIns/RentIns/Cell + EmpSubInsSingle/Family) only when missing/None.
3) Updates Rent_1BR/Rent_2BR/Rent_3BR from HUD FY26 county-level FMR XLSX (cache-first).
4) Updates MedianIncome from HDPulse/NIMHD export CSV (cache-first; downloads via getExport endpoint).
5) Writes a sorted output JSON file.

Requirements:
  pip install requests openpyxl
"""

import csv
import json
import re
from pathlib import Path

import requests
from openpyxl import load_workbook
BASE_DIR = Path(__file__).resolve().parent


# ----------------------------
# Constants
# ----------------------------

ALL_AL_COUNTIES = [
    "Autauga","Baldwin","Barbour","Bibb","Blount","Bullock","Butler","Calhoun","Chambers",
    "Cherokee","Chilton","Choctaw","Clarke","Clay","Cleburne","Coffee","Colbert","Conecuh",
    "Coosa","Covington","Crenshaw","Cullman","Dale","Dallas","DeKalb","Elmore","Escambia",
    "Etowah","Fayette","Franklin","Geneva","Greene","Hale","Henry","Houston","Jackson",
    "Jefferson","Lamar","Lauderdale","Lawrence","Lee","Limestone","Lowndes","Macon","Madison",
    "Marengo","Marion","Marshall","Mobile","Monroe","Montgomery","Morgan","Perry","Pickens",
    "Pike","Randolph","Russell","St. Clair","Shelby","Sumter","Talladega","Tallapoosa",
    "Tuscaloosa","Walker","Washington","Wilcox","Winston"
]

# Your schema fields (keep your existing structure)
FIELDS = [
    "MedianIncome",        # annual dollars
    "EmpSubInsSingle",     # default 180.00
    "EmpSubInsFamily",     # default 570.83

    "Rent_1BR","Rent_2BR","Rent_3BR",
    "Power","Water","Internet",
    "CarIns","RentIns","Cell",
    "Groceries_1p","Groceries_2p","Groceries_3p","Groceries_4p",
    "Gas","Daycare_1child","Daycare_2child"
]

HUD_FY26_FMR_XLSX_URL = "https://www.huduser.gov/portal/datasets/fmr/fmr2026/FY26_FMRs.xlsx"

# Direct HDPulse export endpoint you captured from the Network tab
HDPULSE_MEDIAN_INCOME_AL_EXPORT_URL = (
    "https://hdpulse.nimhd.nih.gov/data-portal/api/data_setup.php"
    "?socialtopic=030&socialtopic_options=social_6"
    "&demo=00011&demo_options=income_3"
    "&race=00&race_options=race_7"
    "&sex=0&sex_options=sexboth_1"
    "&age=001&age_options=ageall_1"
    "&statefips=01&statefips_options=area_states"
    "&function=getExport&displayType=table&path=social"
)


# ----------------------------
# Utilities
# ----------------------------

def ensure_county_schema(county_obj: dict) -> dict:
    """Ensure all required keys exist (leave missing as null/None)."""
    for k in FIELDS:
        county_obj.setdefault(k, None)
    return county_obj


def norm_county_name(name: str) -> str:
    """
    Normalize county names for matching between datasets.
    - Strips trailing 'County'
    - Normalizes Saint/St.
    - Collapses whitespace
    """
    s = str(name).strip()
    s = re.sub(r"\s+County$", "", s, flags=re.IGNORECASE)
    s = s.replace("Saint ", "St. ")
    s = re.sub(r"\bSt\.?\s+", "St. ", s)  # "St Clair" -> "St. Clair"
    s = re.sub(r"\s+", " ", s).strip()
    return s


def download_file(url: str, dest: Path) -> None:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "text/csv,application/vnd.ms-excel,*/*",
    }
    resp = requests.get(url, headers=headers, timeout=60)
    resp.raise_for_status()
    dest.write_bytes(resp.content)



def _parse_money(value) -> float | None:
    """Turn '$72,481' or '72481' into 72481.0; returns None if not parseable."""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    s = s.replace("$", "").replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


# ----------------------------
# HUD (FMR rents) cache + parse
# ----------------------------

def get_hud_fmr_xlsx(cache_dir: Path, force_download: bool = False) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    hud_xlsx = cache_dir / "FY26_FMRs.xlsx"

    if force_download or not hud_xlsx.exists():
        print("Downloading HUD FY26 FMR data...")
        download_file(HUD_FY26_FMR_XLSX_URL, hud_xlsx)

    return hud_xlsx


def _header_map(headers: list[str]) -> dict[str, int]:
    """
    Identify required columns in HUD XLSX by matching known header patterns.
    Returns 0-based indexes.
    """
    h = [x.lower().strip() for x in headers]

    def find_contains(*needles: str) -> int | None:
        for i, col in enumerate(h):
            if all(n in col for n in needles):
                return i
        return None

    state_i = (
        find_contains("state", "alpha") or
        find_contains("stusab") or
        find_contains("stateabbr") or
        find_contains("state", "abbr") or
        find_contains("state")
    )

    county_i = (
        find_contains("county", "name") or
        find_contains("countyname") or
        find_contains("county")
    )

    fmr1_i = find_contains("fmr", "1", "br") or find_contains("fmr", "1br") or find_contains("fmr", "1")
    fmr2_i = find_contains("fmr", "2", "br") or find_contains("fmr", "2br") or find_contains("fmr", "2")
    fmr3_i = find_contains("fmr", "3", "br") or find_contains("fmr", "3br") or find_contains("fmr", "3")

    if None in (state_i, county_i, fmr1_i, fmr2_i, fmr3_i):
        raise RuntimeError(
            "Could not detect required columns in HUD XLSX.\n"
            f"Detected indexes: state={state_i}, county={county_i}, fmr1={fmr1_i}, fmr2={fmr2_i}, fmr3={fmr3_i}\n"
            "Open the HUD XLSX and confirm header labels if this persists."
        )

    return {"state": state_i, "county": county_i, "fmr1": fmr1_i, "fmr2": fmr2_i, "fmr3": fmr3_i}


def _is_alabama_state(cell_value) -> bool:
    """
    HUD may encode Alabama as:
      - 'AL'
      - 'Alabama'
      - 1 (FIPS code)
      - '01' (FIPS with leading zero)
    """
    if cell_value is None:
        return False

    if isinstance(cell_value, (int, float)):
        return int(cell_value) == 1

    s = str(cell_value).strip().lower()
    if s.isdigit():
        return int(s) == 1

    return s in {"al", "ala", "alabama"}


def load_al_fmr_from_hud_xlsx(xlsx_path: Path) -> dict[str, tuple[float, float, float]]:
    wb = load_workbook(xlsx_path, data_only=True)
    ws = wb.active

    header_row_idx = None
    headers = None

    # Find header row in first ~25 rows
    for r in range(1, 26):
        row_vals = [ws.cell(row=r, column=c).value for c in range(1, ws.max_column + 1)]
        row_text = " ".join(str(v).lower() for v in row_vals if v is not None)
        if "county" in row_text and "fmr" in row_text:
            header_row_idx = r
            headers = [str(v).strip() if v is not None else "" for v in row_vals]
            break

    if header_row_idx is None or headers is None:
        raise RuntimeError("Could not find a header row in the first 25 rows of the HUD XLSX.")

    col = _header_map(headers)

    al: dict[str, tuple[float, float, float]] = {}
    for r in range(header_row_idx + 1, ws.max_row + 1):
        state_val = ws.cell(row=r, column=col["state"] + 1).value
        if not _is_alabama_state(state_val):
            continue

        county_val = ws.cell(row=r, column=col["county"] + 1).value
        if not county_val:
            continue

        fmr1 = ws.cell(row=r, column=col["fmr1"] + 1).value
        fmr2 = ws.cell(row=r, column=col["fmr2"] + 1).value
        fmr3 = ws.cell(row=r, column=col["fmr3"] + 1).value
        if fmr1 is None or fmr2 is None or fmr3 is None:
            continue

        county_name = norm_county_name(county_val)
        al[county_name] = (float(fmr1), float(fmr2), float(fmr3))

    return al


# ----------------------------
# HDPulse export cache + parse
# ----------------------------

def get_hdpulse_export_csv(cache_dir: Path, force_download: bool = False) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_path = cache_dir / "hdpulse_median_income_al.json"  # JSON wrapper

    def looks_like_hdpulse_export(p: Path) -> bool:
        if not p.exists():
            return False
        raw = p.read_bytes()
        if len(raw) < 50:
            return False

        sample = raw[:2000].decode("utf-8", errors="ignore").strip()
        if not sample:
            return False

        # HDPulse export returns JSON with a "csvData" key
        if sample.startswith("{") and '"csvData"' in sample:
            return True

        # fallback: if they ever switch to raw CSV
        first_line = sample.splitlines()[0]
        return ("," in first_line) or ("\t" in first_line) or (";" in first_line)

    # Download if forced or missing/invalid
    if force_download or not looks_like_hdpulse_export(out_path):
        print("Downloading HDPulse median income export...")
        download_file(HDPULSE_MEDIAN_INCOME_AL_EXPORT_URL, out_path)

        if not looks_like_hdpulse_export(out_path):
            snippet = out_path.read_text(encoding="utf-8", errors="ignore")[:800]
            raise RuntimeError(
                "HDPulse export download did not produce expected JSON/CSV.\n"
                f"First 800 chars:\n{snippet}"
            )
    else:
        print("Using cached HDPulse export:", out_path)

    return out_path


def load_median_income_from_hdpulse_csv(csv_path: Path) -> dict[str, float]:
    """
    HDPulse getExport returns JSON like:
      {"csvData":"<csv text>", "displayType":"table"}

    That csvData begins with title / notes lines before the real CSV header.
    We locate the real header row (starts with 'County,') and parse from there.
    """
    raw_text = csv_path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw_text:
        raise RuntimeError("HDPulse export file is empty.")

    # If JSON-wrapped, extract csvData
    if raw_text.startswith("{"):
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"HDPulse export looks like JSON but failed to parse: {e}")

        csv_text = payload.get("csvData")
        if not csv_text:
            raise RuntimeError("HDPulse JSON export did not contain 'csvData'.")
        raw_text = csv_text

    # Split and keep non-empty lines
    lines_all = [ln for ln in raw_text.splitlines() if ln.strip()]
    if not lines_all:
        raise RuntimeError("HDPulse export contained no usable lines.")

    # Find the real header row (the one that has County + Value)
    header_idx = None
    for i, ln in enumerate(lines_all):
        l = ln.strip().lower()
        # HDPulse typically has: County,FIPS,Value (Dollars),Rank...
        if l.startswith("county,") and ("value" in l):
            header_idx = i
            break

    if header_idx is None:
        # helpful debug
        preview = "\n".join(lines_all[:15])
        raise RuntimeError(
            "Could not find the CSV header row in HDPulse export.\n"
            "Expected a line starting with 'County,' containing 'Value'.\n"
            f"First 15 non-blank lines:\n{preview}"
        )

    lines = lines_all[header_idx:]  # parse from header onward

    # Detect delimiter from header line
    header_line = lines[0]
    try:
        dialect = csv.Sniffer().sniff(header_line, delimiters=[",", "\t", ";", "|"])
        delimiter = dialect.delimiter
    except Exception:
        delimiter = ","

    reader = csv.DictReader(lines, delimiter=delimiter)
    if not reader.fieldnames:
        raise RuntimeError(f"HDPulse CSV has no headers. Header line was: {header_line[:200]}")

    headers = {h.lower().strip(): h for h in reader.fieldnames}

    # Prefer exact HDPulse names if present
    county_col = headers.get("county")
    value_col = headers.get("value (dollars)") or headers.get("value")

    # Fallback matching (in case they rename columns)
    if not county_col:
        for key in ("county name", "geography", "area", "location"):
            if key in headers:
                county_col = headers[key]
                break
    if not value_col:
        for key in ("estimate", "median income", "income"):
            if key in headers:
                value_col = headers[key]
                break

    if not county_col or not value_col:
        raise RuntimeError(
            "Could not identify County/Value columns in HDPulse export.\n"
            f"Headers found: {reader.fieldnames}"
        )

    out: dict[str, float] = {}
    for row in reader:
        c_raw = row.get(county_col)
        v_raw = row.get(value_col)
        if not c_raw:
            continue

        c_norm = norm_county_name(c_raw)
        if c_norm in {"Alabama", "United States"}:
            continue

        val = _parse_money(v_raw)
        if val is None:
            continue

        out[c_norm] = val

    return out





# ----------------------------
# Main
# ----------------------------

def main():
    base = BASE_DIR  # script folder

    in_path = base / "expenses_al_counties.json"
    out_path = base / "expenses_al_counties_full.json"
    cache_dir = base / "cache"


    # Statewide defaults applied ONLY if missing/None
    STATEWIDE_DEFAULTS = {
        "CarIns": 150.0,            # set to your statewide median
        "RentIns": 22.0,            # set to your statewide median
        "Cell": 140.0,              # set to your statewide median
        "EmpSubInsSingle": 180.00,
        "EmpSubInsFamily": 570.83
    }

    data = json.loads(in_path.read_text(encoding="utf-8")) if in_path.exists() else {}

    # Ensure counties exist + schema + defaults
    for county in ALL_AL_COUNTIES:
        data.setdefault(county, {})
        data[county] = ensure_county_schema(data[county])

        for k, v in STATEWIDE_DEFAULTS.items():
            if data[county].get(k) is None:
                data[county][k] = v

    # --- HUD rents update (cache-first) ---
    hud_xlsx = get_hud_fmr_xlsx(cache_dir, force_download=False)
    al_fmr = load_al_fmr_from_hud_xlsx(hud_xlsx)
    print(f"HUD Alabama counties found: {len(al_fmr)}")

    updated_rents = 0
    for county in ALL_AL_COUNTIES:
        norm = norm_county_name(county)
        if norm not in al_fmr:
            continue
        fmr1, fmr2, fmr3 = al_fmr[norm]
        data[county]["Rent_1BR"] = round(fmr1, 2)
        data[county]["Rent_2BR"] = round(fmr2, 2)
        data[county]["Rent_3BR"] = round(fmr3, 2)
        updated_rents += 1

    print(f"Updated rents for {updated_rents} counties.")

    # --- HDPulse MedianIncome update (cache-first) ---
    hdpulse_csv = get_hdpulse_export_csv(cache_dir, force_download=True)
    incomes = load_median_income_from_hdpulse_csv(hdpulse_csv)
    print(f"HDPulse county incomes found: {len(incomes)}")

    updated_income = 0
    for county in ALL_AL_COUNTIES:
        norm = norm_county_name(county)
        if norm not in incomes:
            continue
        data[county]["MedianIncome"] = round(incomes[norm], 2)
        updated_income += 1

    print(f"Updated MedianIncome for {updated_income} counties.")

    # Write output
    ordered = {c: data[c] for c in sorted(ALL_AL_COUNTIES)}
    out_path.write_text(json.dumps(ordered, indent=2), encoding="utf-8")
    print(f"Wrote: {out_path.resolve()}")

    print("BASE_DIR:", base)
    print("Input JSON:", in_path)
    print("Output JSON:", out_path)
    print("Cache dir:", cache_dir)


if __name__ == "__main__":
    main()
