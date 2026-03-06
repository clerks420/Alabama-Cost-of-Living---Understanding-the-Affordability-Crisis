import json
from pathlib import Path
import re
import requests
from openpyxl import load_workbook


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

# Your existing fields + NEW fields
FIELDS = [
    "MedianIncome",        # annual dollars, leave None until populated
    "EmpSubInsSingle",     # default 180.00
    "EmpSubInsFamily",     # default 570.83

    "Rent_1BR","Rent_2BR","Rent_3BR",
    "Power","Water","Internet",
    "CarIns","RentIns","Cell",
    "Groceries_1p","Groceries_2p","Groceries_3p","Groceries_4p",
    "Gas","Daycare_1child","Daycare_2child"
]

def ensure_county_schema(county_obj: dict) -> dict:
    """Ensure all required keys exist (leave missing as null)."""
    for k in FIELDS:
        county_obj.setdefault(k, None)
    return county_obj

HUD_FY26_FMR_XLSX_URL = "https://www.huduser.gov/portal/datasets/fmr/fmr2026/FY26_FMRs.xlsx"

def norm_county_name(name: str) -> str:
    """Normalize to improve matching between HUD and your JSON keys."""
    s = str(name).strip()
    s = re.sub(r"\s+County$", "", s, flags=re.IGNORECASE)  # remove trailing "County"
    s = s.replace("Saint ", "St. ")
    # normalize "St Clair" / "St. Clair"
    s = re.sub(r"\bSt\.?\s+", "St. ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def download_file(url: str, dest: Path) -> None:
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    dest.write_bytes(resp.content)

def _header_map(headers: list[str]) -> dict[str, int]:
    h = [x.lower().strip() for x in headers]

    def find_contains(*needles: str) -> int | None:
        for i, col in enumerate(h):
            if all(n in col for n in needles):
                return i
        return None

    # Prefer the two-letter abbreviation column if present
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

    # FMR columns – prefer "fmr" + "1br" etc if present
    fmr1_i = find_contains("fmr", "1", "br") or find_contains("fmr", "1br") or find_contains("fmr", "1")
    fmr2_i = find_contains("fmr", "2", "br") or find_contains("fmr", "2br") or find_contains("fmr", "2")
    fmr3_i = find_contains("fmr", "3", "br") or find_contains("fmr", "3br") or find_contains("fmr", "3")

    if None in (state_i, county_i, fmr1_i, fmr2_i, fmr3_i):
        raise RuntimeError(
            "Could not detect required columns in HUD XLSX.\n"
            f"Detected indexes: state={state_i}, county={county_i}, fmr1={fmr1_i}, fmr2={fmr2_i}, fmr3={fmr3_i}\n"
            "Tip: open FY26_FMRs.xlsx and confirm header labels."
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

    # numeric FIPS
    if isinstance(cell_value, (int, float)):
        return int(cell_value) == 1  # Alabama FIPS is 01

    s = str(cell_value).strip().lower()

    # string FIPS like "01"
    if s.isdigit():
        return int(s) == 1

    return s in {"al", "ala", "alabama"}


def load_al_fmr_from_hud_xlsx(xlsx_path: Path) -> dict[str, tuple[float, float, float]]:
    wb = load_workbook(xlsx_path, data_only=True)
    ws = wb.active

    # Find header row by scanning first ~25 rows for something that looks like headers.
    header_row_idx = None
    headers = None

    for r in range(1, 26):
        row_vals = [ws.cell(row=r, column=c).value for c in range(1, ws.max_column + 1)]
        row_text = " ".join(str(v).lower() for v in row_vals if v is not None)
        if "county" in row_text and "fmr" in row_text and ("1" in row_text and "2" in row_text):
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
        if county_val is None:
            continue

        fmr1 = ws.cell(row=r, column=col["fmr1"] + 1).value
        fmr2 = ws.cell(row=r, column=col["fmr2"] + 1).value
        fmr3 = ws.cell(row=r, column=col["fmr3"] + 1).value

        # skip incomplete rows
        if fmr1 is None or fmr2 is None or fmr3 is None:
            continue

        county_name = norm_county_name(county_val)
        al[county_name] = (float(fmr1), float(fmr2), float(fmr3))

    return al

def main():
    in_path = Path("expenses_al_counties.json")
    out_path = Path("expenses_al_counties_full.json")

    # Statewide fields you want enforced per county (only if missing/None)
    STATEWIDE = {
        "CarIns": 150.0,            # change if needed
        "RentIns": 22.0,            # change if needed
        "Cell": 140.0,              # change if needed
        "EmpSubInsSingle": 180.00,
        "EmpSubInsFamily": 570.83
    }

    data = json.loads(in_path.read_text(encoding="utf-8")) if in_path.exists() else {}

    for county in ALL_AL_COUNTIES:
        data.setdefault(county, {})
        data[county] = ensure_county_schema(data[county])

        # Apply statewide defaults without overwriting real county-specific values
        for k, v in STATEWIDE.items():
            if data[county].get(k) is None:
                data[county][k] = v


    # ---- Update rents from HUD FMR ----
    hud_xlsx = Path("FY26_FMRs.xlsx")
    if not hud_xlsx.exists():
        print("Downloading HUD FY26 FMR data...")
        download_file(HUD_FY26_FMR_XLSX_URL, hud_xlsx)

    al_fmr = load_al_fmr_from_hud_xlsx(hud_xlsx)
    print(f"HUD Alabama counties found: {len(al_fmr)}")
    if al_fmr:
        sample = list(al_fmr.items())[:5]
        print("Sample HUD counties:", [k for k, _ in sample])

    updated = 0
    unmatched = []
    for county in ALL_AL_COUNTIES:
        norm = norm_county_name(county)
        if norm not in al_fmr:
            unmatched.append(county)
            continue

        fmr1, fmr2, fmr3 = al_fmr[norm]
        data[county]["Rent_1BR"] = round(fmr1, 2)
        data[county]["Rent_2BR"] = round(fmr2, 2)
        data[county]["Rent_3BR"] = round(fmr3, 2)
        updated += 1

    print(f"Updated rents for {updated} counties.")
    if unmatched:
        print(f"Unmatched counties: {len(unmatched)} (showing up to 15)")
        for c in unmatched[:15]:
            print(" -", c)

                # ---- Write output JSON ----
    ordered = {c: data[c] for c in sorted(ALL_AL_COUNTIES)}
    out_path.write_text(json.dumps(ordered, indent=2), encoding="utf-8")
    print(f"Wrote: {out_path.resolve()}")

if __name__ == "__main__":
    main()
