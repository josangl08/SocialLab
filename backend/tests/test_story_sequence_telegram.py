"""Tests adversariales para secuencias de Stories por Telegram (AD-9, AD-10, AD-13)."""

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from models.schemas import TelegramCallbackQuery
from services.scheduler.post_scheduler import PostScheduler, publish_post_job
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase

USER_ID = "user-tg-story-1"
ACCOUNT_ID = 12
POST_ID = 750
CHAT_ID = "999"
OTHER_CHAT_ID = "111"


def _frames(with_media: bool = True, video_indices: set[int] | None = None) -> List[Dict[str, Any]]:
    video_indices = video_indices or set()
    return [
        {
            "index": 1,
            "role": "hook",
            "text": "Primera",
            "sticker": None,
            "media_type": "video" if 1 in video_indices else "image",
            "rendered_url": f"https://cdn.example.test/stories/{POST_ID}/1.{'mp4' if 1 in video_indices else 'jpg'}"
            if with_media
            else None,
            "state": "pending",
        },
        {
            "index": 2,
            "role": "body",
            "text": "Segunda",
            "sticker": "poll",
            "sticker_payload": {"question": "Laksa / Kolo mee"},
            "media_type": "video" if 2 in video_indices else "image",
            "rendered_url": f"https://cdn.example.test/stories/{POST_ID}/2.{'mp4' if 2 in video_indices else 'jpg'}"
            if with_media
            else None,
            "state": "pending",
        },
        {
            "index": 3,
            "role": "body",
            "text": "Tercera",
            "sticker": None,
            "media_type": "video" if 3 in video_indices else "image",
            "rendered_url": f"https://cdn.example.test/stories/{POST_ID}/3.{'mp4' if 3 in video_indices else 'jpg'}"
            if with_media
            else None,
            "state": "pending",
        },
        {
            "index": 4,
            "role": "cta",
            "text": "Cuarta",
            "sticker": "question",
            "sticker_payload": {"prompt": "Pregúntame"},
            "media_type": "video" if 4 in video_indices else "image",
            "rendered_url": f"https://cdn.example.test/stories/{POST_ID}/4.{'mp4' if 4 in video_indices else 'jpg'}"
            if with_media
            else None,
            "state": "pending",
        },
    ]


def _seq_post(
    post_id: int = POST_ID,
    status: str = "scheduled",
    delivery: str = "telegram",
    with_media: bool = True,
    video_indices: set[int] | None = None,
    scheduled_at: str | None = None,
) -> Dict[str, Any]:
    return {
        "id": post_id,
        "user_id": USER_ID,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Primera",
        "media_url": f"https://cdn.example.test/stories/{post_id}/1.jpg" if with_media else None,
        "post_type": "STORIES",
        "content_format": "story",
        "status": status,
        "scheduled_at": scheduled_at
        or (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(),
        "publication_date": None,
        "instagram_post_id": None,
        "content_structure": {
            "topic": "Satok",
            "delivery": delivery,
            "frames": _frames(with_media, video_indices),
        },
    }


def _make_db(
    posts: List[Dict[str, Any]] | None = None,
    chat_id: str | None = CHAT_ID,
    token_invalid: bool = False,
) -> FakeSupabase:
    return FakeSupabase(
        {
            "posts": posts or [_seq_post()],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": USER_ID,
                    "username": "casa.kuching",
                    "is_active": True,
                    "telegram_chat_id": chat_id,
                    "token_invalid": token_invalid,
                    "primary_timezone": "UTC",
                }
            ],
            "scheduled_jobs": [
                {
                    "id": 1,
                    "post_id": POST_ID,
                    "status": "pending",
                    "retry_count": 0,
                    "max_retries": 3,
                }
            ],
            "content_proposals": [],
        }
    )


def _cb(data: str, chat_id: int = int(CHAT_ID)) -> TelegramCallbackQuery:
    return TelegramCallbackQuery(
        id="cb-1",
        **{"from": {"id": chat_id, "is_bot": False, "first_name": "Ana"}},
        message={"message_id": 55, "date": 1700000000, "chat": {"id": chat_id, "type": "private"}},
        data=data,
    )


def _ok_tg_resp():
    resp = MagicMock()
    resp.status_code = 200
    resp.text = "{}"
    resp.json.return_value = {"ok": True, "result": {"message_id": 100}}
    return resp


def test_telegram_delivery_sends_documents_in_order_with_stickers_and_done_button() -> None:
    db = _make_db(token_invalid=True)  # Token de IG inválido no impide entrega por Telegram
    publisher = MagicMock()
    tg_calls: List[tuple[str, Dict[str, Any]]] = []

    def fake_tg_post(url: str, **kwargs):
        payload = kwargs.get("json") or kwargs.get("data") or {}
        tg_calls.append((url, dict(payload)))
        return _ok_tg_resp()

    sched = MagicMock()
    sched.scheduler = MagicMock()

    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=sched),
        patch("httpx.AsyncClient.post", side_effect=fake_tg_post),
        patch("httpx.Client.post", side_effect=fake_tg_post),
        patch(
            "httpx.get",
            return_value=MagicMock(
                status_code=200, content=b"img-bytes", headers={"content-length": "100"}
            ),
        ),
        patch(
            "httpx.head", return_value=MagicMock(status_code=200, headers={"content-length": "100"})
        ),
    ):
        publish_post_job(POST_ID)

    publisher.publish_post.assert_not_called()

    doc_calls = [(u, p) for u, p in tg_calls if "sendDocument" in u]
    assert len(doc_calls) == 4
    assert not any("sendPhoto" in u for u, _ in tg_calls)
    assert "2 de 4" in (doc_calls[1][1].get("caption") or "")
    assert "Laksa / Kolo mee" in (doc_calls[1][1].get("caption") or "")
    assert "4 de 4" in (doc_calls[3][1].get("caption") or "")
    assert "Pregúntame" in (doc_calls[3][1].get("caption") or "")

    post = db.store["posts"][0]
    assert post["status"] == "sent_to_telegram"
    assert all(f["state"] == "sent" for f in post["content_structure"]["frames"])

    # Mensaje final con botón "Ya las he subido" (st:{id}:done)
    msg_calls = [p for u, p in tg_calls if "sendMessage" in u]
    assert any(f"st:{POST_ID}:done" in json.dumps(p) for p in msg_calls)


def test_telegram_failure_on_second_frame_does_not_repeat_first() -> None:
    db = _make_db()
    sent_docs: List[str] = []

    def fail_second(url: str, **kwargs):
        if "sendDocument" in url:
            payload = kwargs.get("json") or kwargs.get("data") or {}
            cap = str(payload.get("caption") or "")
            sent_docs.append(cap)
            if "2 de 4" in cap:
                raise RuntimeError("Telegram temporary error")
        return _ok_tg_resp()

    sched = MagicMock()
    sched.scheduler = MagicMock()

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=sched),
        patch("httpx.AsyncClient.post", side_effect=fail_second),
        patch("httpx.Client.post", side_effect=fail_second),
        patch(
            "httpx.get",
            return_value=MagicMock(
                status_code=200, content=b"img-bytes", headers={"content-length": "100"}
            ),
        ),
        patch(
            "httpx.head", return_value=MagicMock(status_code=200, headers={"content-length": "100"})
        ),
    ):
        publish_post_job(POST_ID)

    assert db.store["posts"][0]["content_structure"]["frames"][0]["state"] == "sent"
    assert db.store["posts"][0]["content_structure"]["frames"][1]["state"] == "pending"

    # Reintento: la primera ya está 'sent', no se vuelve a enviar
    sent_docs.clear()
    db.store["scheduled_jobs"][0]["status"] = "retrying"
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=sched),
        patch(
            "httpx.AsyncClient.post",
            side_effect=lambda u, **kw: (
                sent_docs.append(str((kw.get("json") or kw.get("data") or {}).get("caption")))
                or _ok_tg_resp()
            ),
        ),
        patch(
            "httpx.Client.post",
            side_effect=lambda u, **kw: (
                sent_docs.append(str((kw.get("json") or kw.get("data") or {}).get("caption")))
                or _ok_tg_resp()
            ),
        ),
        patch(
            "httpx.get",
            return_value=MagicMock(
                status_code=200, content=b"img-bytes", headers={"content-length": "100"}
            ),
        ),
        patch(
            "httpx.head", return_value=MagicMock(status_code=200, headers={"content-length": "100"})
        ),
    ):
        publish_post_job(POST_ID)

    assert not any("1 de 4" in c for c in sent_docs)
    assert any("2 de 4" in c for c in sent_docs)


def test_telegram_without_linked_chat_fails_cleanly() -> None:
    db = _make_db(chat_id=None)
    sched = MagicMock()
    sched.scheduler = MagicMock()

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=sched),
    ):
        publish_post_job(POST_ID)

    assert db.store["posts"][0]["status"] == "failed"


def test_telegram_mixed_media_and_video_50mb_threshold() -> None:
    # Frame 1: foto, Frame 2: vídeo de exactamente 50 MB (fichero), Frame 3: vídeo > 50 MB (enlace), Frame 4: foto
    post = _seq_post(video_indices={2, 3})
    db = _make_db(posts=[post])
    calls: List[tuple[str, Dict[str, Any]]] = []
    exact_50mb = str(50 * 1024 * 1024)
    over_50mb = str(50 * 1024 * 1024 + 1)

    def fake_head(url: str, **_kw):
        if "/2.mp4" in url:
            return MagicMock(status_code=200, headers={"content-length": exact_50mb})
        if "/3.mp4" in url:
            return MagicMock(status_code=200, headers={"content-length": over_50mb})
        return MagicMock(status_code=200, headers={"content-length": "1024"})

    def fake_post(url: str, **kwargs):
        payload = kwargs.get("json") or kwargs.get("data") or {}
        calls.append((url, dict(payload)))
        return _ok_tg_resp()

    sched = MagicMock()
    sched.scheduler = MagicMock()

    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=sched),
        patch("httpx.AsyncClient.post", side_effect=fake_post),
        patch("httpx.Client.post", side_effect=fake_post),
        patch("httpx.head", side_effect=fake_head),
        patch(
            "httpx.get",
            return_value=MagicMock(
                status_code=200, content=b"bytes", headers={"content-length": "1024"}
            ),
        ),
    ):
        publish_post_job(POST_ID)

    doc_captions = [str(p.get("caption") or "") for u, p in calls if "sendDocument" in u]
    msg_texts = [str(p.get("text") or "") for u, p in calls if "sendMessage" in u]
    assert any("2 de 4" in c for c in doc_captions)
    assert not any("3 de 4" in c for c in doc_captions)
    assert any(f"/stories/{POST_ID}/3.mp4" in t and "3 de 4" in t for t in msg_texts)


def test_telegram_restart_does_not_mark_publish_uncertain() -> None:
    post = _seq_post(status="scheduled", delivery="telegram")
    post["content_structure"]["frames"][0]["state"] = "sent"
    db = _make_db(posts=[post])
    db.store["scheduled_jobs"] = [{"id": 1, "post_id": POST_ID, "status": "running"}]

    scheduler = PostScheduler.__new__(PostScheduler)
    scheduler.supabase = db
    scheduler.scheduler = MagicMock()

    with patch("services.telegram_service.TelegramService") as tg_cls:
        tg_cls.return_value.send_status_notification = AsyncMock()
        scheduler._resolve_interrupted_publications()

    assert db.store["posts"][0]["status"] == "scheduled"


@pytest.mark.asyncio
async def test_st_done_callback_checks_owner_transitions_once_and_is_idempotent() -> None:
    db = _make_db(posts=[_seq_post(status="sent_to_telegram")])
    tg = TelegramService()

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("httpx.AsyncClient.post", return_value=_ok_tg_resp()),
    ):
        # Chat ajeno: no cambia nada
        await tg.handle_callback_query(_cb(f"st:{POST_ID}:done", chat_id=int(OTHER_CHAT_ID)))
        assert db.store["posts"][0]["status"] == "sent_to_telegram"

        # Chat dueño: pasa a sequence_done
        await tg.handle_callback_query(_cb(f"st:{POST_ID}:done", chat_id=int(CHAT_ID)))
        assert db.store["posts"][0]["status"] == "sequence_done"

        # Pulsado dos veces: inocuo
        await tg.handle_callback_query(_cb(f"st:{POST_ID}:done", chat_id=int(CHAT_ID)))
        assert db.store["posts"][0]["status"] == "sequence_done"


@pytest.mark.asyncio
@pytest.mark.parametrize("prefix", ["approve", "lp", "ov"])
async def test_telegram_callbacks_reject_incomplete_sequence_and_schedule_complete_one(
    prefix: str,
) -> None:
    incomplete = _seq_post(
        post_id=760,
        status="failed" if prefix == "ov" else "draft",
        delivery="instagram",
        with_media=False,
    )
    complete = _seq_post(
        post_id=761,
        status="failed" if prefix == "ov" else "draft",
        delivery="instagram",
        with_media=True,
    )
    if prefix == "ov":
        complete["content_structure"]["frames"][0]["state"] = "published"
        complete["content_structure"]["frames"][1]["state"] = "published"
    future_at = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    incomplete["scheduled_at"] = future_at
    complete["scheduled_at"] = future_at

    db = _make_db(posts=[incomplete, complete])
    tg = TelegramService()
    sent_texts: List[str] = []
    scheduled_ids: List[int] = []

    def capture_tg(url: str, **kwargs):
        payload = kwargs.get("json") or {}
        if "text" in payload:
            sent_texts.append(str(payload["text"]))
        return _ok_tg_resp()

    cb_incomplete = {
        "approve": f"approve:{incomplete['id']}",
        "lp": f"lp:{incomplete['id']}:pn",
        "ov": f"ov:{incomplete['id']}:pn",
    }[prefix]
    cb_complete = {
        "approve": f"approve:{complete['id']}",
        "lp": f"lp:{complete['id']}:pn",
        "ov": f"ov:{complete['id']}:pn",
    }[prefix]

    mock_sched = MagicMock()
    mock_sched.schedule_post.side_effect = lambda pid, _dt: scheduled_ids.append(pid)

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch("services.telegram_service.PostScheduler", return_value=mock_sched),
        patch("httpx.AsyncClient.post", side_effect=capture_tg),
    ):
        await tg.handle_callback_query(_cb(cb_incomplete))
        assert scheduled_ids == []
        assert db.store["posts"][0]["status"] == incomplete["status"]
        assert any("4 fotos" in t or "Faltan" in t for t in sent_texts)

        await tg.handle_callback_query(_cb(cb_complete))
        assert scheduled_ids == [complete["id"]]
        assert db.store["posts"][1]["status"] == "scheduled"
