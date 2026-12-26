from unittest.mock import patch

from django.db import OperationalError
from django.test import TestCase
from rest_framework.test import APIClient

from apps.predictions.models import Prediction


class PredictionApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.url = "/api/predictions/"
        self.valid_payload = {
            "farmer_name": "Anisur Rahman",
            "area_ha": 1.5,
            "district": "Mymensingh",
            "upazila": "Trishal",
            "land_type": "irrigated",
            "crop_code": "boro_rice",
            "planting_date": "2026-11-15",
            "market_price_bdt_per_kg": 28.5,
            "total_cost_bdt": 85000,
        }

    def test_create_prediction_success(self):
        response = self.client.post(self.url, self.valid_payload, format="json")

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.data["success"])
        self.assertTrue(response.data["is_prototype_estimate"])
        self.assertEqual(response.data["crop_code"], "boro_rice")
        self.assertEqual(len(response.data["scenarios"]), 3)
        self.assertEqual(Prediction.objects.count(), 1)

    def test_create_prediction_rejects_invalid_date_format(self):
        payload = {**self.valid_payload, "planting_date": "08/08/0008"}
        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.data["success"])
        self.assertIn("planting_date", response.data["field_errors"])

    def test_create_prediction_rejects_out_of_range_date(self):
        payload = {**self.valid_payload, "planting_date": "0008-08-08"}
        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertIn("planting_date", response.data["field_errors"])

    def test_create_prediction_rejects_invalid_numbers(self):
        payload = {
            **self.valid_payload,
            "area_ha": 0,
            "market_price_bdt_per_kg": -1,
            "total_cost_bdt": -5,
        }
        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertIn("area_ha", response.data["field_errors"])
        self.assertIn("market_price_bdt_per_kg", response.data["field_errors"])
        self.assertIn("total_cost_bdt", response.data["field_errors"])

    @patch(
        "apps.predictions.views.PredictionService.create_prediction",
        side_effect=OperationalError("connection to server failed"),
    )
    def test_create_prediction_falls_back_when_db_unavailable(self, mock_create):
        response = self.client.post(self.url, self.valid_payload, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["success"])
        self.assertFalse(response.data["is_persisted"])
        self.assertEqual(response.data["storage"], "stateless_fallback")
        self.assertEqual(len(response.data["scenarios"]), 3)
        self.assertEqual(Prediction.objects.count(), 0)
        mock_create.assert_called_once()

    def test_create_prediction_missing_required_field(self):
        payload = {**self.valid_payload}
        payload.pop("crop_code")
        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"], "Missing required fields")
        self.assertIn("crop_code", response.data["fields"])
