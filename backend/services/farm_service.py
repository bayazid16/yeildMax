"""
FarmService — Service Layer (SRP, DIP).
Orchestrates Farmer and Farm business logic.
Views depend on this service, not on ORM or serializers directly.
"""
from typing import Optional

from django.db import transaction
from rest_framework import serializers

from apps.farms.models import Farmer
from apps.farms.serializers import FarmerSerializer, FarmSerializer
from services.repositories import FarmerRepository, FarmRepository


class FarmService:
    """
    Single responsibility: all farm-related business operations.
    Depends on repository abstractions (DIP), not on concrete ORM calls.
    """

    def __init__(
        self,
        farmer_repo: FarmerRepository = None,
        farm_repo: FarmRepository = None,
    ):
        self._farmer_repo = farmer_repo or FarmerRepository()
        self._farm_repo = farm_repo or FarmRepository()

    def list_farmers(self) -> list:
        farmers = self._farmer_repo.list_all()
        return FarmerSerializer(farmers, many=True).data

    def create_farmer(self, data: dict) -> dict:
        serializer = FarmerSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        farmer = serializer.save()
        return FarmerSerializer(farmer).data

    def create_farm(self, data: dict) -> dict:
        """Create a farm, auto-creating or linking its Farmer when needed.

        Accepts either an existing ``farmer`` primary key or an inline
        ``farmer_name`` (case-insensitive lookup, creates the Farmer if absent).
        This allows farm creation directly from a fresh/empty database.
        """
        payload = dict(data)
        farmer_name = str(payload.pop("farmer_name", "") or "").strip()
        farmer_id = payload.get("farmer")

        # Validate and create atomically so invalid farm data never leaves an orphan Farmer.
        with transaction.atomic():
            if farmer_id in (None, ""):
                if not farmer_name:
                    raise serializers.ValidationError(
                        {"farmer": ["Provide an existing 'farmer' ID or a 'farmer_name'."]}
                    )
                farmer, _ = Farmer.objects.get_or_create(
                    name__iexact=farmer_name,
                    defaults={"name": farmer_name},
                )
                payload["farmer"] = farmer.id

            serializer = FarmSerializer(data=payload)
            serializer.is_valid(raise_exception=True)
            farm = serializer.save()
        return FarmSerializer(farm).data

    def list_farms(self) -> list:
        farms = self._farm_repo.list_all()
        return FarmSerializer(farms, many=True).data

    def get_farm(self, pk: int) -> Optional[dict]:
        farm = self._farm_repo.get_by_id(pk)
        if farm is None:
            return None
        return FarmSerializer(farm).data
