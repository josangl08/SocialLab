"""
Tests desde spec.md y design.md (adversarial-tests) para fotos comprometidas e
inventario libre (backend/tests/test_campaign_inventory.py).

Contratos cubiertos (AD-1..AD-4, specs «Material disponible en el borrador mensual»
y «Entrada del Editorial»):
- committed_drive_ids(client, account_id)
- _monthly_inventory_summary(account_id)
- editorial_input_service._used_drive_ids / _drive_candidates
"""

from unittest.mock import MagicMock, patch

from services.hermes import monthly_strategy
from services.hermes.workshops import editorial_input_service
from tests.fake_supabase import FakeSupabase


# ---------------------------------------------------------------------------
# 1. committed_drive_ids (AD-1)
# ---------------------------------------------------------------------------


def test_committed_drive_ids_collects_posts_and_proposals_across_all_fields():
    from services.post_media import committed_drive_ids

    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 1,
                    "instagram_account_id": 7,
                    "status": "draft",
                    "drive_file_id": "post-draft-cover",
                    "content_structure": None,
                },
                {
                    "id": 2,
                    "instagram_account_id": 7,
                    "status": "scheduled",
                    "drive_file_id": "post-sched-cover",
                    "content_structure": {
                        "slides": [
                            {"drive_file_id": "slide-by-drive"},
                            {"image_id": "slide-by-image"},
                            {"source_drive_id": "slide-by-source"},
                        ]
                    },
                },
                {
                    "id": 3,
                    "instagram_account_id": 7,
                    "status": "published",
                    "drive_file_id": "post-pub-cover",
                    "content_structure": {"slides": [{"drive_file_id": "pub-slide"}]},
                },
                # Otra cuenta: no debe contaminar el resultado de la cuenta 7
                {
                    "id": 4,
                    "instagram_account_id": 99,
                    "status": "scheduled",
                    "drive_file_id": "other-account-post",
                    "content_structure": None,
                },
            ],
            "content_proposals": [
                {
                    "id": "p1",
                    "account_id": 7,
                    "status": "pending_approval",
                    "slots": [
                        {
                            "image_id": "prop-img-id",
                            "source_drive_id": "prop-src-id",
                            "carousel_photos": ["prop-car-1", "prop-car-2"],
                        },
                        {
                            "drive_file_id": "prop-drive-id",
                            "content_structure": {
                                "slides": [{"drive_file_id": "prop-struct-slide"}]
                            },
                        },
                    ],
                },
                {
                    "id": "p2",
                    "account_id": 7,
                    "status": "approved",
                    "slots": [{"carousel_photos": ["approved-car-1"]}],
                },
                {
                    "id": "p3",
                    "account_id": 99,
                    "status": "approved",
                    "slots": [{"image_id": "other-account-prop"}],
                },
            ],
        }
    )

    used = committed_drive_ids(db, 7)

    assert used == {
        "post-draft-cover",
        "post-sched-cover",
        "slide-by-drive",
        "slide-by-image",
        "slide-by-source",
        "post-pub-cover",
        "pub-slide",
        "prop-img-id",
        "prop-src-id",
        "prop-car-1",
        "prop-car-2",
        "prop-drive-id",
        "prop-struct-slide",
        "approved-car-1",
    }


def test_committed_drive_ids_excludes_failed_deleted_posts_and_rejected_proposals():
    from services.post_media import committed_drive_ids

    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 1,
                    "instagram_account_id": 7,
                    "status": "failed",
                    "drive_file_id": "failed-photo",
                    "content_structure": {"slides": [{"drive_file_id": "failed-slide"}]},
                },
                {
                    "id": 2,
                    "instagram_account_id": 7,
                    "status": "deleted",
                    "drive_file_id": "deleted-photo",
                    "content_structure": None,
                },
            ],
            "content_proposals": [
                {
                    "id": "p-rej",
                    "account_id": 7,
                    "status": "rejected",
                    "slots": [
                        {
                            "image_id": "rejected-img",
                            "source_drive_id": "rejected-src",
                            "carousel_photos": ["rejected-car"],
                        }
                    ],
                }
            ],
        }
    )

    assert committed_drive_ids(db, 7) == set()


# ---------------------------------------------------------------------------
# 2. _monthly_inventory_summary (AD-2, AD-3, AD-4)
# ---------------------------------------------------------------------------


def _make_visual_rows(count: int, prefix: str = "free"):
    return [
        {
            "account_id": 7,
            "drive_file_id": f"{prefix}-{i}",
            "gemini_description": {"theme": "playa", "mood": "calm"},
        }
        for i in range(count)
    ]


def test_monthly_inventory_summary_14_free_and_deficit_6_without_external_calls():
    visual_rows = _make_visual_rows(14, "free") + [
        {
            "account_id": 7,
            "drive_file_id": "reserved-in-carousel",
            "gemini_description": {"theme": "playa", "mood": "calm"},
        },
        {
            "account_id": 7,
            "drive_file_id": "reserved-in-slide",
            "gemini_description": {"theme": "playa", "mood": "calm"},
        },
    ]
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "drive_folder_id": "folder-7",
                    "content_type_mix": {"post": 2, "carousel": 1},
                }
            ],
            "visual_analyses": visual_rows,
            "posts": [
                {
                    "id": 1,
                    "instagram_account_id": 7,
                    "status": "scheduled",
                    "drive_file_id": None,
                    "content_structure": {"slides": [{"drive_file_id": "reserved-in-slide"}]},
                }
            ],
            "content_proposals": [
                {
                    "id": "p1",
                    "account_id": 7,
                    "status": "pending_approval",
                    "slots": [{"carousel_photos": ["reserved-in-carousel"]}],
                }
            ],
        }
    )

    with (
        patch.object(monthly_strategy, "get_supabase_admin_client", return_value=db),
        patch(
            "services.google_drive_connector.get_drive_connector",
            side_effect=AssertionError("No se debe llamar a Drive API"),
        ),
        patch(
            "services.gemini_service.analyze_image_vision",
            side_effect=AssertionError("No se debe llamar a Gemini Vision"),
        ),
    ):
        summary = monthly_strategy._monthly_inventory_summary(7)

    assert summary is not None
    assert "14" in summary
    assert "8 posts" in summary
    assert "4 carruseles" in summary
    assert "20 fotos" in summary
    assert "Déficit estimado: 6 fotos" in summary
    assert "Reels:" not in summary


def test_monthly_inventory_summary_with_reels_adds_pending_line_without_changing_photo_deficit():
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "drive_folder_id": "folder-7",
                    "content_type_mix": {"post": 2, "carousel": 1, "reel": 1},
                }
            ],
            "visual_analyses": _make_visual_rows(14, "free"),
            "posts": [],
            "content_proposals": [],
        }
    )

    with patch.object(monthly_strategy, "get_supabase_admin_client", return_value=db):
        summary = monthly_strategy._monthly_inventory_summary(7)

    assert summary is not None
    assert "Déficit estimado: 6 fotos" in summary
    assert "Reels: 4 al mes" in summary
    assert "pendientes" in summary


def test_monthly_inventory_summary_ignores_non_integer_mix_values():
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": 7,
                    "drive_folder_id": "folder-7",
                    "content_type_mix": {
                        "post": 1,
                        "carousel": "2",
                        "story": 1.5,
                        "reel": None,
                    },
                }
            ],
            "visual_analyses": _make_visual_rows(2, "free"),
            "posts": [],
            "content_proposals": [],
        }
    )

    with patch.object(monthly_strategy, "get_supabase_admin_client", return_value=db):
        summary = monthly_strategy._monthly_inventory_summary(7)

    assert summary is not None
    # Solo post=1 es int > 0 -> 4 posts = 4 fotos, 2 libres -> déficit 2
    assert "4 posts" in summary
    assert "4 fotos" in summary
    assert "Déficit estimado: 2 fotos" in summary
    assert "Reels:" not in summary


def test_monthly_inventory_summary_empty_mix_omits_need_and_deficit_lines():
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 7, "drive_folder_id": "folder-7", "content_type_mix": {}}
            ],
            "visual_analyses": _make_visual_rows(5, "free"),
            "posts": [],
            "content_proposals": [],
        }
    )

    with patch.object(monthly_strategy, "get_supabase_admin_client", return_value=db):
        summary = monthly_strategy._monthly_inventory_summary(7)

    assert summary is not None
    assert "5" in summary
    assert "Necesidad estimada" not in summary
    assert "Déficit estimado" not in summary


def test_monthly_inventory_summary_returns_none_without_drive_folder():
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 7, "drive_folder_id": None, "content_type_mix": {"post": 3}}
            ],
            "visual_analyses": _make_visual_rows(5, "free"),
            "posts": [],
            "content_proposals": [],
        }
    )

    with patch.object(monthly_strategy, "get_supabase_admin_client", return_value=db):
        assert monthly_strategy._monthly_inventory_summary(7) is None


def test_monthly_inventory_summary_caps_top_5_themes_and_top_3_moods():
    themes = ["tema1", "tema2", "tema3", "tema4", "tema5", "tema6"]
    moods = ["calm", "energetic", "fun", "nostalgic"]
    visual_rows = []
    idx = 0
    # Pesos decrecientes para que el orden del top sea determinista
    for rank, theme in enumerate(themes):
        copies = 6 - rank
        for _ in range(copies):
            visual_rows.append(
                {
                    "account_id": 7,
                    "drive_file_id": f"f-{idx}",
                    "gemini_description": {"theme": theme, "mood": moods[rank % len(moods)]},
                }
            )
            idx += 1

    # Ajustar moods explícitamente: calm=6, energetic=5, fun=4, nostalgic=1
    for i, r in enumerate(visual_rows):
        if i < 6:
            r["gemini_description"]["mood"] = "calm"
        elif i < 11:
            r["gemini_description"]["mood"] = "energetic"
        elif i < 15:
            r["gemini_description"]["mood"] = "fun"
        elif i < 20:
            r["gemini_description"].pop("mood", None)
        else:
            r["gemini_description"]["mood"] = "nostalgic"

    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 7, "drive_folder_id": "folder-7", "content_type_mix": {}}
            ],
            "visual_analyses": visual_rows,
            "posts": [],
            "content_proposals": [],
        }
    )

    with patch.object(monthly_strategy, "get_supabase_admin_client", return_value=db):
        summary = monthly_strategy._monthly_inventory_summary(7)

    assert summary is not None
    for t in themes[:5]:
        assert t in summary
    assert "tema6" not in summary
    for m in ("calm", "energetic", "fun"):
        assert m in summary
    assert "nostalgic" not in summary


def test_monthly_inventory_summary_isolates_visual_analyses_by_account():
    other_rows = [
        {
            "account_id": 99,
            "drive_file_id": f"other-acc-{i}",
            "gemini_description": {"theme": "noche", "mood": "energetic"},
        }
        for i in range(10)
    ]
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 7, "drive_folder_id": "folder-7", "content_type_mix": {"post": 1}},
                {"id": 99, "drive_folder_id": "folder-99", "content_type_mix": {"post": 2}},
            ],
            "visual_analyses": _make_visual_rows(2, "acc7") + other_rows,
            "posts": [],
            "content_proposals": [],
        }
    )

    with patch.object(monthly_strategy, "get_supabase_admin_client", return_value=db):
        summary = monthly_strategy._monthly_inventory_summary(7)

    assert summary is not None
    assert "(aprox.): 2" in summary
    assert "12" not in summary
    assert "Déficit estimado: 2 fotos" in summary
    assert "playa" in summary
    assert "calm" in summary
    assert "noche" not in summary
    assert "energetic" not in summary


def test_monthly_inventory_summary_other_account_posts_and_proposals_do_not_reserve_photos():
    shared_ids = ["shared-cover", "shared-slide", "shared-prop-img", "shared-prop-carousel"]
    visual_rows = [
        {
            "account_id": 7,
            "drive_file_id": fid,
            "gemini_description": {"theme": "playa", "mood": "calm"},
        }
        for fid in shared_ids
    ]
    db = FakeSupabase(
        {
            "instagram_accounts": [
                {"id": 7, "drive_folder_id": "folder-7", "content_type_mix": {"post": 1}},
                {"id": 99, "drive_folder_id": "folder-99", "content_type_mix": {"post": 1}},
            ],
            "visual_analyses": visual_rows,
            "posts": [
                {
                    "id": 10,
                    "instagram_account_id": 99,
                    "status": "scheduled",
                    "drive_file_id": "shared-cover",
                    "content_structure": {"slides": [{"drive_file_id": "shared-slide"}]},
                }
            ],
            "content_proposals": [
                {
                    "id": "p-other",
                    "account_id": 99,
                    "status": "pending_approval",
                    "slots": [
                        {
                            "image_id": "shared-prop-img",
                            "source_drive_id": "shared-prop-img",
                            "carousel_photos": ["shared-prop-carousel"],
                        }
                    ],
                }
            ],
        }
    )

    with patch.object(monthly_strategy, "get_supabase_admin_client", return_value=db):
        summary = monthly_strategy._monthly_inventory_summary(7)

    assert summary is not None
    assert "(aprox.): 4" in summary
    assert "Déficit estimado: 0 fotos" in summary


# ---------------------------------------------------------------------------
# 3. Entrada del Editorial: _used_drive_ids / _drive_candidates (AD-1)
# ---------------------------------------------------------------------------


def test_editorial_input_excludes_carousel_photos_and_source_drive_id_from_candidates():
    db = FakeSupabase(
        {
            "posts": [
                {
                    "id": 1,
                    "instagram_account_id": 7,
                    "status": "draft",
                    "drive_file_id": None,
                    "content_structure": {"slides": [{"drive_file_id": "post-slide-1"}]},
                }
            ],
            "content_proposals": [
                {
                    "id": "p-pending",
                    "account_id": 7,
                    "status": "pending_approval",
                    "slots": [
                        {
                            "source_drive_id": "prop-source-1",
                            "carousel_photos": ["prop-carousel-1", "prop-carousel-2"],
                        }
                    ],
                },
                {
                    "id": "p-rejected",
                    "account_id": 7,
                    "status": "rejected",
                    "slots": [{"carousel_photos": ["free-from-rejected"]}],
                },
            ],
        }
    )

    mock_drive = MagicMock()
    mock_drive.list_files.return_value = [
        {"id": "post-slide-1", "mimeType": "image/jpeg"},
        {"id": "prop-source-1", "mimeType": "image/jpeg"},
        {"id": "prop-carousel-1", "mimeType": "image/jpeg"},
        {"id": "prop-carousel-2", "mimeType": "image/jpeg"},
        {"id": "free-from-rejected", "mimeType": "image/jpeg"},
        {"id": "free-photo", "mimeType": "image/jpeg"},
    ]

    account = {"id": 7, "user_id": "user-7", "drive_folder_id": "folder-7"}
    with patch("services.google_drive_connector.get_drive_connector", return_value=mock_drive):
        candidates = editorial_input_service._drive_candidates(db, account)

    assert candidates == 2
