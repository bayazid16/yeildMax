"""
Farm Views — Class-Based (SRP, DIP).
Each view class handles exactly one HTTP endpoint.
All business logic is delegated to FarmService (DIP).
"""
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError, connection
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from services.farm_service import FarmService


def _error_response(exc):
    if isinstance(exc, DRFValidationError):
        return Response(
            {"error": "Invalid input. Please correct the highlighted fields.", "field_errors": exc.detail},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if isinstance(exc, DjangoValidationError):
        return Response(
            {"error": "Invalid input.", "field_errors": exc.message_dict},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if isinstance(exc, DatabaseError):
        return Response(
            {
                "error": "Database unavailable. Configure PostgreSQL and run migrations.",
                "error_type": type(exc).__name__,
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    payload = {"error": str(exc)}
    if settings.DEBUG:
        payload["detail"] = f"{type(exc).__name__}: {exc}"
    return Response(payload, status=status.HTTP_400_BAD_REQUEST)


class HealthCheckView(APIView):
    """GET /api/health/ — liveness probe."""

    def get(self, request):
        return Response(
            {"status": "ok", "service": "YieldMax API"},
            status=status.HTTP_200_OK,
        )


class DatabaseHealthCheckView(APIView):
    """GET /api/health/db/ — database readiness probe."""

    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            return Response({"database": "ok"}, status=status.HTTP_200_OK)
        except DatabaseError as exc:
            return Response(
                {"database": "unavailable", "error_type": type(exc).__name__},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )


class FarmListView(APIView):
    """
    GET  /api/farms/ — list all farms
    POST /api/farms/ — create a new farm
    SRP: this view only handles farm collection operations.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._service = FarmService()

    def get(self, request):
        data = self._service.list_farms()
        return Response(data, status=status.HTTP_200_OK)

    def post(self, request):
        try:
            data = self._service.create_farm(request.data)
            return Response(data, status=status.HTTP_201_CREATED)
        except Exception as exc:
            return _error_response(exc)


class FarmDetailView(APIView):
    """GET /api/farms/<pk>/ — retrieve a single farm."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._service = FarmService()

    def get(self, request, pk):
        data = self._service.get_farm(pk)
        if data is None:
            return Response(
                {"error": "Farm not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(data, status=status.HTTP_200_OK)


class FarmerCreateView(APIView):
    """GET  /api/farmers/ — list farmers.
    POST /api/farmers/ — create a new farmer.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._service = FarmService()

    def get(self, request):
        data = self._service.list_farmers()
        return Response(data, status=status.HTTP_200_OK)

    def post(self, request):
        try:
            data = self._service.create_farmer(request.data)
            return Response(data, status=status.HTTP_201_CREATED)
        except Exception as exc:
            return _error_response(exc)
