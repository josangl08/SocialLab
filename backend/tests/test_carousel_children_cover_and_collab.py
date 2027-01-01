"""Portada de un carrusel y reparto del tope en colaboraciones (AD-20, avisos de la revisión del bloque 22)."""

import threading
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from services.instagram_insights import DISCOVERY_CALL_BUDGET, InstagramInsightsService
from services.post_media import apply_slot_image
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase

USER_ID = "user-cover"
OLD_LIST = [{"thumbnail_base": "https://s.test/old", "media_type": "IMAGE"}] * 2


class _DB(FakeSupabase):
    storage = MagicMock()


def _db(status: str = "draft", slides: list[dict[str, Any]] | None = None) -> _DB:
    db = _DB(
        {
            "posts": [
                {
                    "id": 5,
                    "user_id": USER_ID,
                    "status": status,
                    "content_format": "carousel",
                    "media_url": None,
                    "drive_file_id": "drv-0",
                    "content_structure": {
                        "slides": slides
                        or [
                            {"index": 1, "drive_file_id": "drv-0"},
                            {"index": 2, "drive_file_id": "drv-1"},
                        ]
                    },
                    "carousel_children": list(OLD_LIST),
                }
            ],
            "content_proposals": [{"id": "prop", "slots": []}],
        }
    )
    db.storage.from_.return_value.get_public_url.return_value = "https://s.test/cover.jpg"
    return db


def _from_sources(_user: str, _post: int, structure: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {"thumbnail_base": s.get("media_url") or s["drive_file_id"], "media_type": "IMAGE"}
        for s in structure["slides"]
    ]


def _bases(db: _DB) -> list[str]:
    return [c["thumbnail_base"] for c in db.store["posts"][0]["carousel_children"] or []]


def test_new_cover_replaces_first_child_without_touching_slides():
    db = _db()
    with patch("services.carousel_children.children_from_slides", side_effect=_from_sources):
        apply_slot_image(db, "prop", 0, [{"post_id": 5, "image_id": "drv-0"}], 5, b"jpg")

    assert _bases(db) == ["https://s.test/cover.jpg", "drv-1"]
    assert "media_url" not in db.store["posts"][0]["content_structure"]["slides"][0]


def test_cover_does_not_replace_a_first_slide_with_its_own_image():
    """Al publicar manda la imagen propia de la lámina 1: la lista enseña lo mismo."""
    db = _db(slides=[{"media_url": "https://s.test/own.jpg"}, {"drive_file_id": "drv-1"}])
    with patch("services.carousel_children.children_from_slides", side_effect=_from_sources):
        apply_slot_image(db, "prop", 0, [{"post_id": 5}], 5, b"jpg")

    assert _bases(db) == ["https://s.test/own.jpg", "drv-1"]


def test_cover_failure_clears_list_and_keeps_the_new_cover():
    db = _db()
    slots = [{"post_id": 5, "image_id": "drv-0"}]
    with patch("services.carousel_children.children_from_slides", side_effect=RuntimeError("x")):
        apply_slot_image(db, "prop", 0, slots, 5, b"jpg")

    assert not db.store["posts"][0]["carousel_children"]
    assert db.store["posts"][0]["media_url"] == "https://s.test/cover.jpg"
    assert db.store["content_proposals"][0]["slots"] == slots


def test_cover_of_published_carousel_keeps_its_list():
    db = _db(status="published")
    with patch("services.carousel_children.children_from_slides") as compute:
        apply_slot_image(db, "prop", 0, [{"post_id": 5}], 5, b"jpg")

    compute.assert_not_called()
    assert db.store["posts"][0]["carousel_children"] == OLD_LIST


@pytest.mark.asyncio
async def test_telegram_cover_runs_outside_the_event_loop():
    threads: list[int] = []

    def _apply(*_args: Any) -> str:
        threads.append(threading.get_ident())
        return "url"

    with patch("services.telegram_service.apply_slot_image", side_effect=_apply):
        assert await TelegramService()._apply_slot_image(MagicMock(), "p", 0, [], 5, b"x") == "url"

    assert threads and threads[0] != threading.get_ident()


def test_failing_authors_do_not_starve_other_collaborations():
    """Los autores que agotan el tope sin resultado no dejan siempre fuera al que sí responde."""
    failing = [f"bad{i}" for i in range(DISCOVERY_CALL_BUDGET)]
    svc = InstagramInsightsService("tok", "ig-7", "facebook")
    svc._collab_carousels = {
        f"ig-{name}": (name, f"https://ig.test/{name}", None) for name in [*failing, "good"]
    }
    db_posts = {ig_id: i for i, ig_id in enumerate(svc._collab_carousels, start=1)}
    db = FakeSupabase({"posts": [{"id": i, "user_id": USER_ID} for i in db_posts.values()]})
    calls = 0

    def _request(_endpoint: str, params: dict[str, str]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        if "username(good)" not in params["fields"]:
            raise RuntimeError("autor sin cuenta profesional")
        item = {"permalink": "https://ig.test/good", "children": {"data": [{"id": "c"}]}}
        return {"business_discovery": {"media": {"data": [item]}}}

    row = db.store["posts"][db_posts["ig-good"] - 1]
    with (
        patch.object(svc, "_make_request", side_effect=_request),
        patch("services.carousel_children.children_from_instagram", return_value=OLD_LIST),
    ):
        # Cada sync lo deja fuera con probabilidad 1/31: 20 seguidos es imposible en la práctica
        for _ in range(20):
            calls = 0
            svc.sync_collaborative_carousel_children(db, USER_ID, db_posts)
            assert calls <= DISCOVERY_CALL_BUDGET
            if row.get("carousel_children"):
                break

    assert row.get("carousel_children") == OLD_LIST
