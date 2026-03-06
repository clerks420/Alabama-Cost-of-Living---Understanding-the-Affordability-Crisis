import unittest

from calculator import calculate, estimate_snap_monthly
from models import CalcInputs, CountyExpenses, HouseholdScenario
from tax import federal_income_tax


class CalculatorTaxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.county = CountyExpenses(
            MedianIncome=50000,
            EmpSubInsSingle=120,
            EmpSubInsFamily=300,
            MedHomeCost=250000,
            HomeIns=150,
            Rent_1BR=1000,
            Rent_2BR=1300,
            Rent_3BR=1600,
            Power=150,
            Water=60,
            CarIns=120,
            RentIns=25,
            Cell_1line=65,
            Cell_2line=100,
            Cell_3line=125,
            Cell_4line=140,
            Groceries_1p=300,
            Groceries_2p=550,
            Groceries_3p=750,
            Groceries_4p=900,
            Gas=140,
            Daycare_1child=700,
            Daycare_2child=1200,
        )
        self.counties = {"Test": self.county}
        self.single_scenario = HouseholdScenario(
            key="single",
            label="Single",
            filing_status="Single",
            people=1,
            dependents=0,
            snap_monthly=0,
            insurance_status_label="Medicaid",
            dual_income=False,
        )
        self.mfs_dual = HouseholdScenario(
            key="mfs",
            label="MFS Dual",
            filing_status="MFS",
            people=2,
            dependents=0,
            snap_monthly=0,
            insurance_status_label="Medicaid",
            dual_income=True,
        )

    def test_snap_estimate_threshold(self) -> None:
        self.assertEqual(estimate_snap_monthly(1600, 1), 204.0)
        self.assertEqual(estimate_snap_monthly(2000, 1), 0.0)

    def test_mfs_alabama_tax_is_per_parent(self) -> None:
        inputs = CalcInputs(
            county_name="Test",
            scenario=self.mfs_dual,
            housing_choice="1 Bedroom",
            annual_income=60000,
            insurance_monthly=0,
            parent1_income=10000,
            parent2_income=50000,
            daycare_children=0,
            housing_mode="rent",
        )
        outputs = calculate(inputs, self.counties)
        from tax import alabama_income_tax
        expected_al = alabama_income_tax(10000) + alabama_income_tax(50000)
        self.assertAlmostEqual(outputs.al_monthly, expected_al / 12.0, places=6)

    def test_mfs_federal_tax_is_per_parent(self) -> None:
        inputs = CalcInputs(
            county_name="Test",
            scenario=self.mfs_dual,
            housing_choice="1 Bedroom",
            annual_income=60000,
            insurance_monthly=0,
            parent1_income=10000,
            parent2_income=50000,
            daycare_children=0,
            housing_mode="rent",
        )
        outputs = calculate(inputs, self.counties)
        expected_fed = federal_income_tax(10000, "MFS") + federal_income_tax(50000, "MFS")
        self.assertAlmostEqual(outputs.fed_monthly, expected_fed / 12.0, places=6)

    def test_own_mode_uses_mortgage_bundle_not_rent(self) -> None:
        inputs = CalcInputs(
            county_name="Test",
            scenario=self.single_scenario,
            housing_choice="1 Bedroom",
            annual_income=50000,
            insurance_monthly=0,
            parent1_income=50000,
            parent2_income=0,
            daycare_children=0,
            housing_mode="own",
            home_price=200000,
            mortgage_years=30,
            down_payment_mode="percent",
            down_payment_value=20,
            mortgage_rate_annual=6.0,
            pmi_rate_annual=1.0,
            home_insurance_monthly=100,
            property_tax_monthly=200,
        )
        outputs = calculate(inputs, self.counties)
        self.assertEqual(outputs.pmi_monthly, 0.0)
        self.assertGreater(outputs.housing_monthly, 0.0)
        self.assertNotEqual(outputs.housing_monthly, outputs.rent)

    def test_pmi_applies_below_20_percent(self) -> None:
        inputs = CalcInputs(
            county_name="Test",
            scenario=self.single_scenario,
            housing_choice="1 Bedroom",
            annual_income=50000,
            insurance_monthly=0,
            parent1_income=50000,
            parent2_income=0,
            daycare_children=0,
            housing_mode="own",
            home_price=200000,
            mortgage_years=30,
            down_payment_mode="percent",
            down_payment_value=10,
            mortgage_rate_annual=6.0,
            pmi_rate_annual=1.0,
            home_insurance_monthly=100,
            property_tax_monthly=200,
        )
        outputs = calculate(inputs, self.counties)
        self.assertGreater(outputs.pmi_monthly, 0.0)


if __name__ == "__main__":
    unittest.main()
