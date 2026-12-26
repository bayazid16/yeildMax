from django.test import TestCase
from rest_framework.test import APIClient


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
