from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from apps.advisory.models import CropGuideline
from apps.farms.models import Farm, Farmer
from apps.geo.models import FarmBoundary
from apps.predictions.models import Prediction, ScenarioResult


class HealthCheckApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_health_endpoint(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "ok")

    def test_database_health_endpoint(self):
        response = self.client.get("/api/health/db/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["database"], "ok")


class FarmCreationApiTests(TestCase):
    """Creating a farm must work on a fresh/empty database."""

    def setUp(self):
        self.client = APIClient()

    def _valid_payload(self):
        return {
            "farmer_name": "Anisur Rahman",
            "area_ha": 1.5,
            "district": "Mymensingh",
            "upazila": "Trishal",
            "land_type": "irrigated",
            "crop_code": "boro_rice",
            "planting_date": "2026-12-26",
        }

    def test_create_farm_auto_creates_farmer_from_name(self):
        self.assertEqual(Farmer.objects.count(), 0)
        response = self.client.post("/api/farms/", self._valid_payload(), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["farmer_name"], "Anisur Rahman")
        self.assertEqual(Farmer.objects.count(), 1)
        self.assertEqual(Farm.objects.count(), 1)
        self.assertEqual(Decimal(str(response.data["area_ha"])), Decimal("1.50"))

    def test_create_farm_links_existing_farmer_case_insensitively(self):
        farmer = Farmer.objects.create(name="Rahim Uddin")
        payload = self._valid_payload()
        payload["farmer_name"] = "rahim uddin"
        response = self.client.post("/api/farms/", payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["farmer"], farmer.id)
        self.assertEqual(Farmer.objects.count(), 1)

    def test_create_farm_with_existing_farmer_id(self):
        farmer = Farmer.objects.create(name="Karim Mia")
        payload = self._valid_payload()
        payload.pop("farmer_name")
        payload["farmer"] = farmer.id
        response = self.client.post("/api/farms/", payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["farmer_name"], "Karim Mia")

    def test_create_farm_requires_farmer_or_farmer_name(self):
        payload = self._valid_payload()
        payload.pop("farmer_name")
        response = self.client.post("/api/farms/", payload, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("farmer", response.data["field_errors"])
        self.assertIn("Invalid input", response.data["error"])

    def test_create_farm_returns_field_errors_for_invalid_values(self):
        payload = self._valid_payload()
        payload["crop_code"] = "tomato"
        payload["area_ha"] = 0
        payload["planting_date"] = "1900-01-01"
        response = self.client.post("/api/farms/", payload, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.data)
        self.assertIn("crop_code", response.data["field_errors"])
        self.assertIn("area_ha", response.data["field_errors"])
        self.assertIn("planting_date", response.data["field_errors"])
        self.assertEqual(Farm.objects.count(), 0)
        self.assertEqual(Farmer.objects.count(), 0)

    def test_prediction_after_farm_creation(self):
        farm_response = self.client.post("/api/farms/", self._valid_payload(), format="json")
        self.assertEqual(farm_response.status_code, 201)
        self.assertEqual(Farm.objects.count(), 1)
        payload = self._valid_payload()
        payload.update({"market_price_bdt_per_kg": 23, "total_cost_bdt": 3333})
        response = self.client.post("/api/predictions/", payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["success"])
        self.assertEqual(response.data["prediction_id"], Prediction.objects.first().id)
        self.assertEqual(response.data["farmer_name"], "Anisur Rahman")
        self.assertEqual(len(response.data["scenarios"]), 3)


class SeedDemoDataCommandTests(TestCase):
    def test_seeder_is_idempotent_and_restores_demo_data(self):
        out = StringIO()
        call_command("seed_demo_data", stdout=out)
        self.assertIn("Rahim Uddin", out.getvalue())

        farmer = Farmer.objects.get(name="Rahim Uddin")
        farm = Farm.objects.get(farmer=farmer, district="Bogura", upazila="Sherpur")
        self.assertEqual(farm.area_ha, Decimal("2.00"))
        self.assertEqual(farm.crop_code, "boro_rice")
        self.assertEqual(farm.land_type, "irrigated")

        boundary = FarmBoundary.objects.get(farm=farm)
        self.assertAlmostEqual(float(boundary.area_ha), 2.0, places=2)

        prediction = Prediction.objects.get(farm=farm)
        self.assertEqual(prediction.market_price_bdt_per_kg, Decimal("30.00"))
        self.assertEqual(prediction.total_cost_bdt, Decimal("150000.00"))
        profits = {
            s.scenario_code: Decimal(str(s.net_profit_bdt))
            for s in ScenarioResult.objects.filter(prediction=prediction)
        }
        self.assertEqual(profits, {
            "normal": Decimal("150000.00"),
            "heavy_rain": Decimal("120000.00"),
            "low_rain": Decimal("90000.00"),
        })

        verified = CropGuideline.objects.filter(is_verified=True)
        self.assertEqual(
            set(verified.values_list("crop_code", flat=True)),
            {"boro_rice", "aman_rice", "wheat", "maize", "potato"},
        )
        self.assertGreaterEqual(verified.count(), 20)

        # Bengali advisory works out of the box for Rahim's farm.
        advisory = self.client.get(f"/api/advisory/{farm.id}/")
        self.assertEqual(advisory.status_code, 200)
        self.assertTrue(
            all(g["language_code"] == "bn" for g in advisory.data["do_now"])
        )
        self.assertTrue(
            all(g["reviewed_by"] for g in advisory.data["do_now"])
        )

        # Running the command again creates no duplicates.
        call_command("seed_demo_data", stdout=StringIO())
        self.assertEqual(Farmer.objects.count(), 1)
        self.assertEqual(Farm.objects.count(), 1)
        self.assertEqual(Prediction.objects.count(), 1)
        self.assertEqual(ScenarioResult.objects.count(), 3)
        self.assertEqual(FarmBoundary.objects.count(), 1)
        self.assertEqual(CropGuideline.objects.count(), verified.count())
