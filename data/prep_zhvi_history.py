"""
prep_zhvi_history.py - Extract Alabama ZHVI monthly history into a compact JSON.

Run once before building the app:
    python data/prep_zhvi_history.py data/County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv

Generates: data/zhvi_al_history.json
Format:  {"Autauga": {"2000-01": 95000, "2000-02": 96500, ...}, ...}
"""
import csv, json, re, sys
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")

JSON_PATH = Path(__file__).parent / "zhvi_al_history.json"
META_COLS = {"RegionID","SizeRank","RegionName","RegionType","StateName","State","Metro","StateCodeFIPS","MunicipalCodeFIPS"}
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

def main():
    if len(sys.argv) < 2:
        print("Usage: python data/prep_zhvi_history.py <path_to_zhvi_csv>")
        sys.exit(1)
    csv_path = Path(sys.argv[1])
    if not csv_path.exists():
        print(f"ERROR: File not found: {csv_path}")
        sys.exit(1)
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        date_cols = [h for h in headers if h not in META_COLS and DATE_RE.match(h)]
        if not date_cols:
            print("ERROR: No date columns found.")
            sys.exit(1)
        print(f"Date range: {date_cols[0]} to {date_cols[-1]}  ({len(date_cols)} months)")
        result = {}
        al_count = 0
        for row in reader:
            if row.get("StateName","").strip() != "AL":
                continue
            al_count += 1
            county = row.get("RegionName","").strip().removesuffix(" County").removesuffix(" county").strip()
            series = {}
            for col in date_cols:
                val = row.get(col,"").strip()
                if val:
                    try:
                        series[col[:7]] = round(float(val))
                    except ValueError:
                        pass
            if series:
                result[county] = series
    print(f"Alabama counties processed: {al_count}")
    JSON_PATH.write_text(json.dumps(result, separators=(",",":")), encoding="utf-8")
    print(f"Saved: {JSON_PATH}  ({JSON_PATH.stat().st_size // 1024} KB)")

if __name__ == "__main__":
    main()
