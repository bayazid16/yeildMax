"""
Prediction Views — Class-Based (SRP, DIP).
Each view class handles one endpoint.
All business logic is in PredictionService / EconomicsService.
"""
import logging
from datetime import date

from django.conf import settings
from django.db import DatabaseError
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from services.prediction_service import EconomicsService, PredictionService

PREDICTION_REQUIRED = [
    "farmer_name", "area_ha", "district", "upazila",
    "land_type", "crop_code", "planting_date",
    "market_price_bdt_per_kg", "total_cost_bdt",
]

ECONOMICS_REQUIRED = [
    "area_ha", "yield_t_per_ha",
    "market_price_bdt_per_kg", "total_cost_bdt",
]

MIN_PLANTING_DATE = date(2020, 1, 1)
MAX_PLANTING_DATE = date(2035, 12, 31)

logger = logging.getLogger(__name__)


def _validate_prediction_payload(data):
    field_errors = {}

    for field in ["farmer_name", "district", "upazila", "land_type", "crop_code", "planting_date"]:
        value = data.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            field_errors.setdefault(field, []).append("This field is required.")

    # Numeric validations
    numeric_rules = {
        "area_ha": {"min": 0.01, "label": "Area (ha)"},
        "market_price_bdt_per_kg": {"min": 0.01, "label": "Market price (BDT/kg)"},
        "total_cost_bdt": {"min": 0, "label": "Total cost (BDT)"},
    }
    for field, rule in numeric_rules.items():
        raw = data.get(field)
        try:
            num = float(raw)
        except (TypeError, ValueError):
            field_errors.setdefault(field, []).append(f"{rule['label']} must be a number.")
            continue
        if num < rule["min"]:
            field_errors.setdefault(field, []).append(f"{rule['label']} must be >= {rule['min']}.")

    # Date validation (accepts YYYY-MM-DD)
    raw_date = data.get("planting_date")
    if isinstance(raw_date, str) and raw_date.strip():
        try:
            parsed = date.fromisoformat(raw_date.strip())
        except ValueError:
            field_errors.setdefault("planting_date", []).append("Use a valid date in YYYY-MM-DD format.")
        else:
            if parsed < MIN_PLANTING_DATE or parsed > MAX_PLANTING_DATE:
                field_errors.setdefault("planting_date", []).append(
                    f"Planting date must be between {MIN_PLANTING_DATE.isoformat()} and {MAX_PLANTING_DATE.isoformat()}."
                )

    return field_errors


class PredictionListView(APIView):
    """POST /api/predictions/ — create a full 3-scenario prediction."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._service = PredictionService()

    def post(self, request):
        missing = [f for f in PREDICTION_REQUIRED if f not in request.data]
        if missing:
            return Response(
                {"success": False, "error": "Missing required fields", "fields": missing},
                status=status.HTTP_400_BAD_REQUEST,
            )

        field_errors = _validate_prediction_payload(request.data)
        if field_errors:
            return Response(
                {
                    "success": False,
                    "error": "Invalid input. Please correct the highlighted fields.",
                    "field_errors": field_errors,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            data = self._service.create_prediction(request.data)
            return Response(data, status=status.HTTP_201_CREATED)
        except DatabaseError as exc:
            # Serverless deployments (e.g. Vercel) may not have a reachable
            # PostgreSQL database. Degrade to a clearly labeled stateless
            # calculation instead of masking the DB failure as a 400.
            logger.warning("Prediction DB unavailable, using stateless fallback: %s", exc)
            try:
                data = PredictionService.calculate_stateless(request.data)
            except (ValueError, TypeError) as calc_exc:
                return Response(
                    {"success": False, "error": str(calc_exc)},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(data, status=status.HTTP_200_OK)
        except (ValueError, TypeError) as exc:
            return Response(
                {"success": False, "error": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as exc:
            logger.exception("Prediction creation failed")
            payload = {"success": False, "error": "Could not create prediction. Check input data."}
            if settings.DEBUG:
                payload["detail"] = f"{type(exc).__name__}: {exc}"
            return Response(payload, status=status.HTTP_400_BAD_REQUEST)


class PredictionDetailView(APIView):
    """GET /api/predictions/<pk>/ — retrieve one prediction with its scenarios."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._service = PredictionService()

    def get(self, request, pk):
        data = self._service.get_prediction(pk)
        if data is None:
            return Response(
                {"error": "Prediction not found"},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(data, status=status.HTTP_200_OK)


class EconomicsCalculateView(APIView):
    """POST /api/predictions/economics/calculate/ — stateless profit calculator."""

    def post(self, request):
        missing = [f for f in ECONOMICS_REQUIRED if f not in request.data]
        if missing:
            return Response(
                {"success": False, "error": "Missing required fields", "fields": missing},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            data = EconomicsService.calculate(request.data)
            return Response(data, status=status.HTTP_200_OK)
        except (ValueError, TypeError) as exc:
            return Response(
                {"success": False, "error": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
