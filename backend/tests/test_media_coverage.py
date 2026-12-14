"""
Tests desde spec.md y design.md (adversarial-tests) para necesidad semanal de material,
cobertura, huecos del plan y week_of_month (backend/tests/test_media_coverage.py).

Contratos cubiertos (AD-1, AD-3, AD-5, spec «Necesidad semanal de material» y
«Huecos sin foto en el plan semanal»):
- weekly_mix, weekly_need, coverage, plan_gaps en services.media_coverage
- week_of_month en services.campaign_shot_list
- _monthly_inventory_summary sigue dando el texto esperado (4x necesidad semanal)
"""

from datetime import date
from unittest.mock import patch

from services.campaign_shot_list import week_of_month
from services.hermes import monthly_strategy
from services.media_coverage import (
    CAROUSEL_MIN_PHOTOS,
    CAROUSEL_PHOTOS_ESTIMATE,
    PHOTO_FORMATS,
    coverage,
    plan_gaps,
    weekly_mix,
    weekly_need,
)
from tests.fake_supabase import FakeSupabase


# ---------------------------------------------------------------------------
# 1. weekly_mix & weekly_need
# ---------------------------------------------------------------------------


def test_weekly_mix_discards_zero_negatives_floats_strings_and_none():
    raw = {
        "post": 2,
        "carousel": 0,
        "story": -1,
        "reel": 1.5,
        "extra_str": "3",
        "extra_none": None,
    }
    assert weekly_mix(raw) == {"post": 2}
    assert weekly_mix(None) == {}
    assert weekly_mix({}) == {}


def test_weekly_need_all_formats_and_empty_mix():
    assert CAROUSEL_PHOTOS_ESTIMATE == 3
    assert CAROUSEL_MIN_PHOTOS == 2
    assert set(PHOTO_FORMATS) == {"post", "carousel", "story"}

    need = weekly_need({"post": 2, "carousel": 1, "story": 1, "reel": 1})
    assert need["pieces"] == {"post": 2, "carousel": 1, "story": 1, "reel": 1}
    assert need["photos"] == 6  # 2 + 1*3 + 1
    assert need["videos"] == 1

    empty = weekly_need({})
    assert empty["pieces"] == {}
    assert empty["photos"] == 0
    assert empty["videos"] == 0


# ---------------------------------------------------------------------------
# 2. coverage
# ---------------------------------------------------------------------------


def test_coverage_empty_mix_returns_none():
    assert coverage({}, 5, 2) is None
    assert coverage({"post": 0, "reel": -2}, 5, 2) is None


def test_coverage_without_drive_returns_null_availability_and_missing():
    res = coverage({"post": 2, "carousel": 1, "story": 1, "reel": 1}, None, None)
    assert res is not None
    assert res["pieces"] == {"post": 2, "carousel": 1, "story": 1, "reel": 1}
    assert res["photos_needed"] == 6
    assert res["videos_needed"] == 1
    assert res["photos_available"] is None
    assert res["videos_available"] is None
    assert res["missing_photos"] is None
    assert res["missing_videos"] is None


def test_coverage_never_returns_negative_missing_and_photos_never_cover_reels():
    surplus = coverage({"post": 1, "reel": 1}, free_photos=10, free_videos=3)
    assert surplus is not None
    assert surplus["missing_photos"] == 0
    assert surplus["missing_videos"] == 0

    only_photos = coverage({"post": 1, "reel": 1}, free_photos=10, free_videos=0)
    assert only_photos is not None
    assert only_photos["missing_photos"] == 0
    assert only_photos["missing_videos"] == 1


# ---------------------------------------------------------------------------
# 3. plan_gaps
# ---------------------------------------------------------------------------


def test_plan_gaps_spec_example_4_photos_0_videos_2_posts_1_story():
    """WHEN mezcla=2 posts, 1 carrusel, 1 story, 1 reel; 4 fotos y 0 vídeos; plan usa 3 fotos (2 posts, 1 story)
    THEN huecos: carrusel con photos_available=1 y reel con videos_needed=1."""
    mix = {"post": 2, "carousel": 1, "story": 1, "reel": 1}
    slots = [
        {"content_type": "post", "drive_file_id": "p1"},
        {"content_type": "post", "drive_file_id": "p2"},
        {"content_type": "story", "drive_file_id": "s1"},
    ]
    # Queda 1 foto libre (4 totales - 3 usadas) y 0 vídeos libres
    gaps = plan_gaps(mix, slots, free_photos=1, free_videos=0)

    assert len(gaps) == 2
    assert gaps[0]["content_type"] == "carousel"
    assert gaps[0]["photos_needed"] == 3
    assert gaps[0]["videos_needed"] == 0
    assert gaps[0]["photos_available"] == 1
    assert gaps[0]["brief"] is None

    assert gaps[1]["content_type"] == "reel"
    assert gaps[1]["photos_needed"] == 0
    assert gaps[1]["videos_needed"] == 1
    assert gaps[1]["brief"] is None


def test_plan_gaps_omits_piece_covered_by_remaining_media_including_carousel_with_2_photos():
    mix = {"post": 1, "carousel": 1}
    slots = [{"content_type": "post", "drive_file_id": "p1"}]

    # 2 fotos sobrantes cubren el mínimo del carrusel -> 0 huecos
    assert plan_gaps(mix, slots, free_photos=2, free_videos=0) == []

    # Solo 1 foto sobrante -> el carrusel es hueco con photos_available=1
    gaps = plan_gaps(mix, slots, free_photos=1, free_videos=0)
    assert len(gaps) == 1
    assert gaps[0]["content_type"] == "carousel"
    assert gaps[0]["photos_available"] == 1


def test_plan_gaps_free_video_covers_reel_and_free_photo_never_does():
    mix = {"reel": 1}
    assert plan_gaps(mix, [], free_photos=0, free_videos=1) == []

    gaps = plan_gaps(mix, [], free_photos=5, free_videos=0)
    assert len(gaps) == 1
    assert gaps[0]["content_type"] == "reel"
    assert gaps[0]["videos_needed"] == 1


def test_plan_gaps_reel_slot_with_image_consumes_photo_and_reel_still_gap():
    mix = {"post": 1, "reel": 1}
    # El modelo propuso un reel usando una imagen; esa foto ya no está libre y el reel sigue faltando
    slots = [{"content_type": "reel", "drive_file_id": "img-1", "mime_type": "image/jpeg"}]
    gaps = plan_gaps(mix, slots, free_photos=0, free_videos=0)

    types = [g["content_type"] for g in gaps]
    assert types == ["post", "reel"]


def test_plan_gaps_orders_carousel_post_story_reel():
    mix = {"reel": 1, "story": 1, "post": 1, "carousel": 1}
    gaps = plan_gaps(mix, [], free_photos=0, free_videos=0)
    assert [g["content_type"] for g in gaps] == ["carousel", "post", "story", "reel"]


def test_plan_gaps_extra_slots_of_one_format_do_not_reduce_other_formats():
    mix = {"post": 2, "story": 1}
    slots = [
        {"content_type": "post", "drive_file_id": "p1"},
        {"content_type": "post", "drive_file_id": "p2"},
        {"content_type": "post", "drive_file_id": "p3"},
    ]
    gaps = plan_gaps(mix, slots, free_photos=0, free_videos=0)
    assert len(gaps) == 1
    assert gaps[0]["content_type"] == "story"


def test_plan_gaps_attaches_first_matching_shot_list_brief_or_none():
    mix = {"carousel": 1, "reel": 1, "story": 1}
    shots = [
        {"format": "carousel", "brief": "Primer carrusel"},
        {"format": "carousel", "brief": "Segundo carrusel"},
        {"format": "reel", "brief": "Manos montando la mesa"},
    ]
    gaps = plan_gaps(mix, [], free_photos=0, free_videos=0, shot_list=shots)
    by_type = {g["content_type"]: g for g in gaps}
    assert by_type["carousel"]["brief"] == "Primer carrusel"
    assert by_type["reel"]["brief"] == "Manos montando la mesa"
    assert by_type["story"]["brief"] is None


# ---------------------------------------------------------------------------
# 4. week_of_month & _monthly_inventory_summary
# ---------------------------------------------------------------------------


def test_week_of_month_boundaries():
    assert week_of_month(date(2026, 12, 1)) == 1
    assert week_of_month(date(2026, 12, 7)) == 1
    assert week_of_month(date(2026, 12, 8)) == 2
    assert week_of_month(date(2026, 12, 28)) == 4
    assert week_of_month(date(2026, 12, 29)) == 4
    assert week_of_month(date(2026, 12, 31)) == 4


def test_monthly_inventory_summary_matches_4x_weekly_need_text():
    visual_rows = [
        {
            "account_id": 7,
            "drive_file_id": f"free-{i}",
            "gemini_description": {"theme": "cocina", "mood": "cálido"},
        }
        for i in range(14)
    ]
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "drive_folder_id": "folder-7",
                    "content_type_mix": {"post": 2, "carousel": 1, "story": 1, "reel": 1},
                }
            ],
            "visual_analyses": visual_rows,
            "posts": [],
            "content_proposals": [],
        }
    )

    with patch.object(monthly_strategy, "get_supabase_admin_client", return_value=db):
        summary = monthly_strategy._monthly_inventory_summary(7)

    assert summary is not None
    assert (
        "- Necesidad estimada del mes (mix): 8 posts, 4 carruseles (~12 fotos), 4 stories → 24 fotos"
        in summary
    )
    assert "- Déficit estimado: 10 fotos" in summary
    assert (
        "- Reels: 4 al mes; los vídeos de Drive no se registran — cuéntalos como pendientes"
        in summary
    )
