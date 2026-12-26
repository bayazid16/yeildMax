"""Idempotent demo data seeder for YieldMax-AI.

Restores:
1. Rahim Uddin (Bogura, Sherpur) demo farmer + 2.0 ha irrigated boro_rice farm
   with a ~2.0 ha GeoJSON polygon boundary.
2. 3-scenario prediction (Normal 150,000 / Heavy Rain 120,000 / Low Rain 90,000 BDT
   net profit) for the demo farm.
3. Verified Bengali + English agronomic guidelines for all 5 supported crops.

Safe to run repeatedly: existing rows are reused, never duplicated.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone as dj_timezone

from apps.advisory.models import CropGuideline
from apps.farms.models import Farm, Farmer
from apps.geo.models import FarmBoundary
from apps.predictions.models import Prediction, ScenarioResult
from services.calculations import calculate_profit, estimate_yield
from services.repositories import FarmerRepository
from services.strategies import ScenarioStrategyFactory

REVIEWED_AT = datetime(2024, 1, 15, tzinfo=timezone.utc)
REVIEWED_BY = "Dr. Islam (DAE)"

# Sherpur, Bogura polygon (~2.0 ha via the shoelace/haversine approximation in apps.geo.models)
RAHIM_BOUNDARY_GEOJSON = {
    "type": "Polygon",
    "coordinates": [[
        [90.0000, 24.7000],
        [90.0011765, 24.7000],
        [90.0011765, 24.7015],
        [90.0000, 24.7015],
        [90.0000, 24.7000],
    ]],
}

# season, source_name, source_url, and (stage, start_day, end_day, bn, en) per crop
CROP_GUIDELINES = {
    "boro_rice": {
        "season": "rabi",
        "source_name": "Bangladesh Agricultural Research Institute (BARI)",
        "source_url": "https://bari.gov.bd",
        "tasks": [
            ("pre_planting", 0, 30,
             "জমি ২-৩ বার চাষ করে সমতল করুন। প্রতি হেক্টরে ১০-১৫ টন পচা সার প্রয়োগ করুন।",
             "Plough the field 2-3 times to a fine tilth and apply 10-15 t/ha well-rotted farmyard manure."),
            ("transplanted", 31, 60,
             "জমিতে পর্যাপ্ত পানি রাখুন। প্রতি হেক্টরে ৫০ কেজি ইউরিয়া ১৫ ও ৩০ দিন পর পর দুই কিস্তিতে প্রয়োগ করুন।",
             "Maintain standing water and apply 50 kg/ha urea in two splits at 15 and 30 days after transplanting."),
            ("growing", 61, 90,
             "কণিকা উৎপত্তি অবস্থায় প্রতি হেক্টরে ৩০ কেজি পটাশ প্রয়োগ করুন এবং পোকামাকড় নিয়মিত পর্যবেক্ষণ করুন।",
             "Apply 30 kg/ha potash at panicle initiation and monitor pests using integrated pest management."),
            ("harvested", 91, 120,
             "৮০% দানা খড়ের মতো হলো ফসল কাটুন এবং ১৪% আর্দ্রতায় শুকিয়ে সংরক্ষণ করুন।",
             "Harvest when 80% of grains are straw-coloured and dry to 14% moisture before storage."),
        ],
    },
    "aman_rice": {
        "season": "kharif",
        "source_name": "Department of Agricultural Extension (DAE)",
        "source_url": "https://dae.gov.bd",
        "tasks": [
            ("pre_planting", 0, 30,
             "বর্ষা শুরুর আগে জমি তৈরি করুন এবং ভালোভাবে নিষ্কাশন ব্যবস্থা নিশ্চিত করুন।",
             "Prepare land before the monsoon begins and ensure adequate field drainage."),
            ("transplanted", 31, 60,
             "রোপণের ১৫-২০ দিন পর প্রতি হেক্টরে ৪০ কেজি ইউরিয়া প্রয়োগ করুন।",
             "Apply 40 kg/ha urea 15-20 days after transplanting."),
            ("growing", 61, 90,
             "পানি জমে থাকলে নিষ্কাশন করুন এবং ব্লাস্ট রোগের লক্ষণ পর্যবেক্ষণ করুন।",
             "Drain excess standing water and watch for rice blast symptoms."),
            ("harvested", 91, 120,
             "দানা পাকার পর শুকনো আবহাওয়ায় ফসল কাটুন ও ১৪% আর্দ্রতায় শুকান।",
             "Harvest after grain maturity in dry weather and dry to 14% moisture."),
        ],
    },
    "wheat": {
        "season": "rabi",
        "source_name": "Bangladesh Agricultural Research Institute (BARI)",
        "source_url": "https://bari.gov.bd",
        "tasks": [
            ("pre_planting", 0, 30,
             "নভেম্বরের মাঝামাঝি সমতল, ভালো নিষ্কাশনযুক্ত জমিতে বীজ বপন করুন।",
             "Sow on well-drained, level land by mid-November."),
            ("transplanted", 31, 60,
             "বপনের ২০-২৫ দিন পর প্রথম সেচ দিন এবং প্রতি হেক্টরে ৫০ কেজি ইউরিয়া দিন।",
             "Give the first irrigation 20-25 days after sowing and apply 50 kg/ha urea."),
            ("growing", 61, 90,
             "কার্নিশ বা পাতায় দাগ রোগ দেখা দিলে সুপারিশকৃত ছত্রাকনাশক প্রয়োগ করুন।",
             "Apply recommended fungicide if leaf blotch or rust appears."),
            ("harvested", 91, 120,
             "শীষ পুরোপুরি পাকলে কাটুন এবং যত্নসহকারে শুকিয়ে মজুদ করুন।",
             "Harvest when ears are fully ripe, dry thoroughly, and store safely."),
        ],
    },
    "maize": {
        "season": "rabi",
        "source_name": "Bangladesh Agricultural Research Institute (BARI)",
        "source_url": "https://bari.gov.bd",
        "tasks": [
            ("pre_planting", 0, 30,
             "গভীরভাবে চাষ করে সারি অনুযায়ী উন্নত জাতের ভুট্টা বীজ বপন করুন।",
             "Deep-plough and sow certified hybrid maize in rows with recommended spacing."),
            ("transplanted", 31, 60,
             "বপনের ২৫ দিন পর প্রথম সেচ ও প্রতি হেক্টরে ৬০ কেজি ইউরিয়া প্রয়োগ করুন।",
             "Irrigate 25 days after sowing and apply 60 kg/ha urea."),
            ("growing", 61, 90,
             "ফুল ফোটার সময় পর্যাপ্ত পানি নিশ্চিত করুন এবং মাজরা পোকা নিয়ন্ত্রণ করুন।",
             "Ensure adequate moisture at tasselling and control maize stem borer."),
            ("harvested", 91, 120,
             "শস্য কঠিন ও ১৫% আর্দ্রতায় পৌঁছালে ফসল তুলুন।",
             "Harvest when kernels are firm and grain moisture reaches about 15%."),
        ],
    },
    "potato": {
        "season": "rabi",
        "source_name": "Soil Resource Development Institute (SRDI)",
        "source_url": "https://srdi.gov.bd",
        "tasks": [
            ("pre_planting", 0, 30,
             "সুস্থ রোগমুক্ত বীজ আলু ব্যবহার করুন এবং টিলা তৈরি করে লাগান।",
             "Use certified disease-free seed potatoes and plant on raised ridges."),
            ("transplanted", 31, 60,
             "বীজ বপনের ২০-২৫ দিন পর মাটি ঢিলা করে প্রথম সেচ দিন।",
             "Loosen the soil and give the first irrigation 20-25 days after planting."),
            ("growing", 61, 90,
             "আলু মূল বেড়ে ওঠার সময় নিয়মিত সেচ দিন এবং পর্যাপ্ত পটাশ নিশ্চিত করুন।",
             "Irrigate regularly during tuber bulking and maintain adequate potash."),
            ("harvested", 91, 120,
             "গাছ হলুদ হয়ে শুকালে আলু তুলুন এবং ২-৩ দিন ছায়ায় শুকিয়ে সংরক্ষণ করুন।",
             "Harvest after haulms yellow and dry, cure in shade for 2-3 days, then store."),
        ],
    },
}


class Command(BaseCommand):
    help = "Idempotently seed Rahim demo farm, 3-scenario prediction, boundary and verified guidelines"

    def handle(self, *args, **options):
        with transaction.atomic():
            farmer, farm, prediction = self._seed_rahim_demo()
            guideline_counts = self._seed_guidelines()

        self.stdout.write(self.style.SUCCESS(
            f"Demo data ready: farmer='{farmer.name}', farm=#{farm.id} "
            f"({farm.area_ha} ha {farm.crop_code}, {farm.district}/{farm.upazila}), "
            f"prediction=#{prediction.id}, boundary={farm.boundary.area_ha} ha, "
            f"verified guidelines={guideline_counts['created']} created / "
            f"{guideline_counts['existing']} existing, "
            f"scenarios={prediction.scenarios.count()}"
        ))

    def _seed_rahim_demo(self):
        farmer = FarmerRepository.get_or_create_by_name("Rahim Uddin")

        # Keep DAT ~25 days so /api/advisory/<farm_id>/ returns do_now + coming_up.
        default_planting_date = dj_timezone.localdate() - timedelta(days=25)
        demo_defaults = {
            "area_ha": Decimal("2.00"),
            "land_type": "irrigated",
            "crop_code": "boro_rice",
            "planting_date": default_planting_date,
            "crop_stage": "transplanted",
        }
        farm, created = Farm.objects.get_or_create(
            farmer=farmer,
            district="Bogura",
            upazila="Sherpur",
            defaults=demo_defaults,
        )
        # Restore canonical demo attributes if an existing farm drifted, without
        # overwriting the planting date on repeated runs.
        if not created:
            canonical = {
                "area_ha": demo_defaults["area_ha"],
                "land_type": demo_defaults["land_type"],
                "crop_code": demo_defaults["crop_code"],
                "crop_stage": demo_defaults["crop_stage"],
            }
            if any(getattr(farm, field) != value for field, value in canonical.items()):
                for field, value in canonical.items():
                    setattr(farm, field, value)
                farm.save(update_fields=list(canonical))

        FarmBoundary.objects.update_or_create(
            farm=farm,
            defaults={"geojson": RAHIM_BOUNDARY_GEOJSON},
        )

        base_yield = estimate_yield(farm.crop_code)
        prediction, _ = Prediction.objects.update_or_create(
            farm=farm,
            market_price_bdt_per_kg=Decimal("30.00"),
            total_cost_bdt=Decimal("150000.00"),
            defaults={"baseline_yield_t_per_ha": Decimal(str(base_yield))},
        )
        # Always ensure all 3 deterministic scenarios exist and match the
        # prediction/economics service (also repairs partial demo data).
        for strategy in ScenarioStrategyFactory.all_strategies():
            scenario_yield = strategy.apply(base_yield)
            result = calculate_profit(
                area_ha=float(farm.area_ha),
                yield_t_per_ha=scenario_yield,
                market_price_bdt_per_kg=float(prediction.market_price_bdt_per_kg),
                total_cost_bdt=float(prediction.total_cost_bdt),
                crop_code=farm.crop_code,
            )
            ScenarioResult.objects.update_or_create(
                prediction=prediction,
                scenario_code=strategy.scenario_code,
                defaults={
                    "yield_t_per_ha": Decimal(str(scenario_yield)),
                    "total_production_kg": Decimal(str(result["total_production_kg"])),
                    "revenue_bdt": Decimal(str(result["revenue_bdt"])),
                    "total_cost_bdt": Decimal(str(result["total_cost_bdt"])),
                    "net_profit_bdt": Decimal(str(result["net_profit_bdt"])),
                },
            )

        return farmer, farm, prediction

    def _seed_guidelines(self):
        # Older `seed_guidelines` runs left blank-topic rows marked verified with
        # English text labelled 'bn'. Unverify them so they do not appear beside
        # the curated Bengali guidelines in the Farm Advisor.
        CropGuideline.objects.filter(
            crop_code__in=CROP_GUIDELINES,
            topic="",
            is_verified=True,
        ).update(is_verified=False)

        created = 0
        existing = 0
        for crop_code, spec in CROP_GUIDELINES.items():
            for stage, start_day, end_day, bn_text, en_text in spec["tasks"]:
                for language_code, instruction in (("bn", bn_text), ("en", en_text)):
                    _, is_created = CropGuideline.objects.update_or_create(
                        crop_code=crop_code,
                        stage=stage,
                        topic=f"{crop_code}_{stage}_{language_code}",
                        language_code=language_code,
                        defaults={
                            "season": spec["season"],
                            "land_type": "all",
                            "start_day": start_day,
                            "end_day": end_day,
                            "instruction": instruction,
                            "source_name": spec["source_name"],
                            "source_url": spec["source_url"],
                            "reviewed_by": REVIEWED_BY,
                            "reviewed_at": REVIEWED_AT,
                            "is_verified": True,
                        },
                    )
                    if is_created:
                        created += 1
                    else:
                        existing += 1
        return {"created": created, "existing": existing}
