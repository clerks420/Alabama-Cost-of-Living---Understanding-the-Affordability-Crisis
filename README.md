# Alabama Cost of Living & Benefit Cliff Calculator

A desktop tool for exploring real monthly take-home resources, living expenses, and benefit cliffs across all 67 Alabama counties. Built for policy analysis, community education, and advocacy work.

---

## Requirements

- Python 3.11+
- `matplotlib` — required for all charts

```powershell
pip install matplotlib
```

Tkinter is bundled with the standard Python Windows installer and requires no separate install.

---

## Quick Start

```powershell
python app.py
```

---

## How to Use

### Calculator Tab

This is the main tab. Fill in the inputs from top to bottom and results update live.

**1. County**
Select any of Alabama's 67 counties. Expenses (rent, groceries, utilities, etc.) are pre-populated from county-level data sources.

**2. Household Scenario**
Choose the household type that best fits — single income, dual income, married filing jointly/separately, and varying numbers of dependents. This determines tax filing status, SNAP eligibility, and household size used for all calculations.

**3. Housing**
- **Rent** — choose 1, 2, or 3 bedroom. Median rent for that county is used.
- **Own** — enter home price, down payment (% or $), mortgage term (15 or 30 yr), interest rate, PMI %, home insurance (monthly), and property tax (monthly). The default home price is based on the Zillow ZHVI Data through January 2026. The Alabama statewide average home insurance (~$212/mo) is pre-filled as a starting point.

**4. Children in Daycare**
Select 0, 1, or 2. County-level childcare costs from the EPI Family Budget Calculator are applied.

**5. Income**
Enter income as an annual salary or an hourly wage (with hours/week and weeks/year). For dual-income households, both Parent 1 and Parent 2 have separate income fields.

**6. Insurance**
- **Medicaid / $0** — auto-selected for households below 138% FPL. Switches automatically to manual when income exceeds the Medicaid threshold, and switches back if income drops below it.
- **Manual monthly insurance** — enter employer-subsidized and/or marketplace premium amounts.

**Results Panel**
Once all inputs are complete, the results panel shows:
- Monthly gross income, federal tax, Alabama tax, Social Security, Medicare, and FICA total
- Effective tax rates
- SNAP benefit (auto-calculated from FY2026 130% FPL limits and average benefit tables)
- Net resources (take-home + SNAP − insurance)
- Full expense breakdown: housing, utilities, car insurance, renters/homeowners insurance, cell phone, groceries, gas, daycare
- **Monthly remaining after all expenses** — highlighted green (positive) or red (negative)
- Benefit cliff warning when income is in the 130–150% FPL band

**Buttons (bottom of Calculator tab)**

| Button | What it does |
|--------|-------------|
| Export to CSV | Saves the full results to a CSV file |
| Show Expense Chart | Pie chart of expense or full-outflow breakdown |
| Benefit Cliff Chart | Line chart of monthly remaining vs. income — see below |
| Find Break-Even | Calculates the income needed to cover all expenses — see below |
| Reset | Returns all inputs to defaults |

---

### Benefit Cliff Chart

Click **Benefit Cliff Chart** after entering your inputs. A window opens showing:

- **Dark blue solid line** — monthly remaining after all expenses, plotted from ~$1k to $100k+ annual income
- **Light blue dashed line** — monthly net resources (take-home + SNAP − insurance, before expenses)
- **Green shaded zone** — both SNAP and Medicaid are active
- **Yellow shaded zone** — Medicaid only (SNAP has been lost above 130% FPL)
- **Grey shaded zone** — no benefits (above 138% FPL)
- **Orange dotted line** — SNAP cliff (130% FPL for this household size)
- **Purple dotted line** — Medicaid cliff (138% FPL)
- **Red line** — current income from the Calculator tab
- **Black horizontal line** — break-even ($0 remaining)

The cliff is visible as a literal drop in the line when SNAP disappears and again when insurance costs kick in. This chart is the core visualization of the "benefit cliff" problem.

---

### Find Break-Even

Click **Find Break-Even** after entering your inputs. A popup shows:

- The annual income, monthly income, and hourly wage (at 40 hrs × 52 wks) required to cover all expenses
- What benefits (SNAP, Medicaid) are still in effect at that income level
- **Cliff dip detection**: if break-even falls below the SNAP cliff but crossing the cliff pushes the household back into deficit, the popup identifies the *true break-even* — the higher income above the cliff where the household is genuinely better off — and shows exactly how much more than the SNAP cutoff you must earn to get there
- Federal minimum wage and FPL thresholds for reference

---

### Historical Trends Tab

Click the **Historical Trends** tab to explore how housing costs have changed relative to wages over time.

1. Select a county from the dropdown
2. Choose **Indexed (first year = 100)** to see relative growth — both home values and minimum-wage income start at 100, making the divergence immediately visible
3. Choose **Actual ($)** for a dual-axis chart showing raw dollar amounts
4. Click **Draw Chart**

The chart overlays:
- **Blue line** — ZHVI median home value for the selected county (Jan 2000 – Jan 2026, monthly)
- **Orange dashed line** — annual income at the federal minimum wage (40 hrs × 52 wks)

A note at the bottom of the chart reads: *"Alabama has no state minimum wage; follows federal. Federal minimum wage: $7.25/hr since Jul 2009 (unchanged for 15+ years)."*

---

## Data Sources

| Data | Source | File | Script |
|------|--------|------|--------|
| County rent, power, water, car/renters insurance | Manual research / HUD FMR | `data/expenses_al_counties.json` | — |
| Internet (broadband) | AL statewide avg ~$72/mo (no public county-level pricing data exists) | UI constant | — |
| Grocery costs | EPI Family Budget Calculator 2026 | `data/fbc_data_2026.xlsx` | `data/load_epi.py` |
| Childcare costs | EPI Family Budget Calculator 2026 | `data/fbc_data_2026.xlsx` | `data/load_epi.py` |
| Median home values (current) | Zillow ZHVI county CSV | — | `data/load_zhvi.py` |
| Median home values (history) | Zillow ZHVI county CSV | `data/zhvi_al_history.json` | `data/prep_zhvi_history.py` |
| Gas | AAA/BLS state average/ Wallethub Study on Nationwide Energy Costs | `data/expenses_al_counties.json` | — |
| Tax brackets | IRS TY2025 / Alabama DOR | `tax.py` | — |
| SNAP limits/benefits | USDA FY2026 | `calculator.py` | — |
| Federal minimum wage | DOL (hardcoded history) | `ui.py` | — |

### Updating county data from EPI

```powershell
python data/load_epi.py data/fbc_data_2026.xlsx --apply --force
```

### Updating median home values from Zillow

Download the Zillow ZHVI county-level CSV (single-family + condo, smoothed, seasonally adjusted) and run:

```powershell
# Current values only (populates MedHomeCost in expenses_al_counties.json)
python data/load_zhvi.py data/County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv --apply

# Full history for the Historical Trends tab
python data/prep_zhvi_history.py data/County_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv
```

### Data file format — `expenses_al_counties.json`

All values are **monthly dollar amounts** unless noted.

| Field | Description |
|-------|-------------|
| `MedianIncome` | Median household income (annual) |
| `EmpSubInsSingle` / `EmpSubInsFamily` | Employer-subsidized insurance premium |
| `MedHomeCost` | Median home value (from ZHVI) |
| `HomeIns` | Homeowners insurance monthly premium |
| `Rent_1BR` / `Rent_2BR` / `Rent_3BR` | Median rent by unit size |
| `Power` / `Water` | Utility costs (electricity and water/sewer) |
| `CarIns` / `RentIns` | Car and renters insurance |
| `Cell_1line` / `Cell_2line` / `Cell_3line` / `Cell_4line` | Monthly cell plan by number of lines (auto-selected from household size, editable in UI) |
| `Groceries_1p` … `Groceries_4p` | Monthly groceries by household size |
| `Gas` | Monthly transportation fuel |
| `Daycare_1child` / `Daycare_2child` | Monthly childcare for 1 or 2 children |

---

## Packaging — Windows (build.bat)

Requires PyInstaller:

```powershell
pip install pyinstaller
```

Build the single-file Windows executable:

```powershell
build.bat
```

Output: `dist\AL Cost of Living.exe` — no Python installation required on the target machine.

The build script bundles `BCDlogo.png`, all JSON data files (including `zhvi_al_history.json`), and the matplotlib backend.

---

## Packaging — macOS (build_mac.sh)

Must be run **on a Mac**. Requires PyInstaller and matplotlib:

```bash
pip install pyinstaller matplotlib
```

Make the script executable and run it:

```bash
chmod +x build_mac.sh
./build_mac.sh
```

Output: `dist/AL Cost of Living.app` — a standard macOS `.app` bundle. The script also applies ad-hoc signing automatically, which avoids some common macOS complaints without requiring an Apple Developer account.

### Distributing to others

When recipients download the app from the internet, macOS stamps it with a quarantine flag and Gatekeeper will block it on first open. Recipients unblock it once with:

**System Settings → Privacy & Security → scroll down → "Open Anyway"**

This is a one-time step per machine. For a known audience you can brief directly, this is the practical approach and requires nothing extra from you.

### Optional: package as DMG

A DMG gives recipients a familiar drag-to-Applications install experience:

```bash
hdiutil create \
    -volname "AL Cost of Living" \
    -srcfolder "dist/AL Cost of Living.app" \
    -ov -format UDZO \
    "dist/AL_Cost_of_Living.dmg"
```

### Optional: full notarization (zero-warning for any recipient)

If you ever need the app to open silently for anyone without the Privacy & Security step — e.g. wider public distribution — notarization is the path. The `build_mac.sh` script contains fully documented, commented-out blocks for:

1. **Developer ID signing** — requires a Developer ID Application certificate from your Apple Developer account
2. **Notarization** — submit to Apple for malware scanning (~2–10 min), then staple the ticket to the app

Uncomment and fill in `DEVELOPER_ID`, `APPLE_ID`, `TEAM_ID`, and `APP_PASSWORD` (an app-specific password from [appleid.apple.com](https://appleid.apple.com)) in `build_mac.sh` and re-run.

---

## Tests

```powershell
python -m unittest -v tests.test_calculator_tax
```

---

## Technical Notes

- **Tax model**: Uses IRS TY2025 federal brackets and Alabama DOR brackets. No standard deduction is applied — this models a paycheck-to-paycheck household where deductions are only realized at tax filing time, not in monthly cash flow.
- **SNAP**: Auto-calculated using FY2026 130% FPL gross income limits and average benefit amounts by household size (capped at size 4).
- **Medicaid**: Auto-switches at 138% FPL (ACA expansion threshold). The UI enforces this bidirectionally — it switches to manual insurance when income exceeds the threshold and back to Medicaid if income drops below it.
- **Benefit cliff detection**: Both the cliff chart and break-even finder use the existing `calculate()` function in a loop/binary search, so they reflect all tax, SNAP, and insurance logic automatically.
- **Historical data**: `zhvi_al_history.json` is pre-generated from the Zillow CSV and bundled with the app (~224 KB). It does not need to be regenerated unless the source CSV is updated.
- No networking, logins, or databases are used. All data is local.
