"""Tests adversariales contra inanición en `sync_carousel_children` (bloque 22.1c, S6).

Contrato desde `specs/calendar-image-previews/spec.md` («A carousel that always fails»):
- Con 20 carruseles que siempre fallan y 1 carrusel bueno detrás, el bueno acaba
  recibiendo su `carousel_children` en syncs posteriores.
- Ningún sync supera el tope de 20 llamadas a `children`.
"""

from unittest.mock import patch

from services.instagram_insights import CHILDREN_CALL_BUDGET, InstagramInsightsService
from tests.fake_supabase import FakeSupabase

USER_ID = "user-starvation"


def test_failing_carousels_do_not_starve_healthy_carousel():
    """20 carruseles rotos delante no deben impedir nunca sincronizar el carrusel 21."""
    posts: list[dict] = []
    media: list[dict] = []
    db_posts: dict[str, int] = {}

    for i in range(1, 21):
        ig_id = f"ig-fail-{i:02d}"
        posts.append(
            {
                "id": i,
                "user_id": USER_ID,
                "instagram_post_id": ig_id,
                "post_type": "CAROUSEL_ALBUM",
                "carousel_children": None,
            }
        )
        media.append({"id": ig_id, "media_type": "CAROUSEL_ALBUM"})
        db_posts[ig_id] = i

    good_ig_id = "ig-good-21"
    good_internal_id = 21
    posts.append(
        {
            "id": good_internal_id,
            "user_id": USER_ID,
            "instagram_post_id": good_ig_id,
            "post_type": "CAROUSEL_ALBUM",
            "carousel_children": None,
        }
    )
    media.append({"id": good_ig_id, "media_type": "CAROUSEL_ALBUM"})
    db_posts[good_ig_id] = good_internal_id

    db = FakeSupabase({"posts": posts})
    svc = InstagramInsightsService("tok", "ig-acct", "facebook")

    expected_children = [
        {"thumbnail_base": "https://storage.local/good/1", "media_type": "IMAGE"},
        {"thumbnail_base": "https://storage.local/good/2", "media_type": "IMAGE"},
    ]
    calls_per_sync: list[int] = []

    def _fake_make_request(ig_id: str, _params: dict):
        calls_per_sync[-1] += 1
        if ig_id == good_ig_id:
            return {
                "children": {
                    "data": [
                        {"id": "g1", "media_type": "IMAGE", "media_url": "https://cdn.test/g1.jpg"},
                        {"id": "g2", "media_type": "IMAGE", "media_url": "https://cdn.test/g2.jpg"},
                    ]
                }
            }
        raise RuntimeError(f"Instagram fallo persistente en {ig_id}")

    with (
        patch.object(svc, "_make_request", side_effect=_fake_make_request),
        patch("services.carousel_children.children_from_instagram", return_value=expected_children),
    ):
        for _ in range(150):
            calls_per_sync.append(0)
            svc.sync_carousel_children(db, USER_ID, media, db_posts)
            assert calls_per_sync[-1] <= CHILDREN_CALL_BUDGET
            good_row = next(r for r in db.store["posts"] if r["id"] == good_internal_id)
            if good_row.get("carousel_children"):
                break

    good_row = next(r for r in db.store["posts"] if r["id"] == good_internal_id)
    assert good_row.get("carousel_children") == expected_children, (
        "El carrusel sano quedó sin lista tras 150 syncs por culpa de los 20 que fallan siempre"
    )
    assert max(calls_per_sync) <= CHILDREN_CALL_BUDGET
