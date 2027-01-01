"""Tests adversariales para entrega y ciclo de vida de secuencias de Stories (AD-6, AD-8, AD-11, AD-13)."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from models.schemas import User
from services.hermes.orchestrator import _filter_unavailable_drive_files
from services.hermes.workshops import destination_service
from services.post_media import archive_post_drive_media, committed_drive_ids
from services.post_publish_service import publish_post_now, resolve_uncertain_post
from services.publisher.instagram_publisher import (
    InstagramPublishError,
    InstagramPublishUncertain,
)
from services.scheduler import post_scheduler as ps_mod
from services.scheduler.post_scheduler import PostScheduler, publish_post_job
from services.story_sequence_service import deliver, is_sequence, missing_frames
from tests.fake_supabase import FakeSupabase, _Query

USER_ID = "user-story-1"
ACCOUNT_ID = 12
POST_ID = 700
CHAT_ID = "chat-tg-12"


class _SweepNot:
    def __init__(self, query: "_SweepQuery"):
        self.query = query

    def is_(self, col: str, val: Any):
        self.query.filters.append(
            lambda r: r.get(col) is not None if val == "null" else r.get(col) != val
        )
        return self.query

    def in_(self, col: str, vals: List[Any]):
        self.query.filters.append(lambda r: r.get(col) not in vals)
        return self.query


class _SweepQuery(_Query):
    def lt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) < str(val))
        return self

    def gt(self, col: str, val: Any):
        self.filters.append(lambda r: r.get(col) is not None and str(r.get(col)) > str(val))
        return self

    @property
    def not_(self):
        return _SweepNot(self)


class SequenceDB(FakeSupabase):
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__(tables)
        self.fail_post_updates = 0
        self.before_post_update = None

    def table(self, name: str):
        query = _SweepQuery(self.store, name)
        original = query.execute

        def execute():
            if name == "posts" and query.op == "update":
                if self.before_post_update is not None:
                    self.before_post_update(query)
                if self.fail_post_updates > 0:
                    self.fail_post_updates -= 1
                    raise RuntimeError("transient db write error")
            return original()

        query.execute = execute
        return query


def _frames(
    n: int = 4, with_media: bool = True, video_indices: set[int] | None = None
) -> List[Dict[str, Any]]:
    video_indices = video_indices or set()
    items = []
    for i in range(1, n + 1):
        is_vid = i in video_indices
        ext = "mp4" if is_vid else "jpg"
        items.append(
            {
                "index": i,
                "role": "hook" if i == 1 else "body",
                "text": f"Pantalla {i}",
                "media_type": "video" if is_vid else "image",
                "drive_file_id": f"drv-{i}" if with_media else None,
                "rendered_url": f"https://cdn.example.test/stories/{POST_ID}/{i}.{ext}"
                if with_media
                else None,
                "state": "pending",
            }
        )
    return items


def _seq_post(
    post_id: int = POST_ID,
    status: str = "scheduled",
    delivery: str | None = "instagram",
    n_frames: int = 4,
    with_media: bool = True,
    video_indices: set[int] | None = None,
    scheduled_at: str | None = None,
) -> Dict[str, Any]:
    cs: Dict[str, Any] = {"topic": "Satok", "frames": _frames(n_frames, with_media, video_indices)}
    if delivery is not None:
        cs["delivery"] = delivery
    return {
        "id": post_id,
        "user_id": USER_ID,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Pantalla 1",
        "media_url": f"https://cdn.example.test/stories/{post_id}/1.jpg" if with_media else None,
        "post_type": "STORIES",
        "content_format": "story",
        "status": status,
        "scheduled_at": scheduled_at or datetime.now(timezone.utc).isoformat(),
        "publication_date": None,
        "instagram_post_id": None,
        "content_structure": cs,
    }


def _make_db(
    posts: List[Dict[str, Any]] | None = None, token_invalid: bool = False, retry_count: int = 0
) -> SequenceDB:
    return SequenceDB(
        {
            "posts": posts or [_seq_post()],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": USER_ID,
                    "is_active": True,
                    "telegram_chat_id": CHAT_ID,
                    "token_invalid": token_invalid,
                    "primary_timezone": "Asia/Kuala_Lumpur",
                }
            ],
            "scheduled_jobs": [
                {
                    "id": 1,
                    "post_id": POST_ID,
                    "status": "pending",
                    "retry_count": retry_count,
                    "max_retries": 3,
                    "error_message": None,
                }
            ],
            "content_proposals": [],
        }
    )


def _run_job(db: SequenceDB, publisher: MagicMock):
    sched = MagicMock()
    sched.scheduler = MagicMock()
    tg = MagicMock()
    tg.send_status_notification = AsyncMock()
    tg.send_message = AsyncMock()
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=publisher),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=sched),
        patch("services.telegram_service.TelegramService", return_value=tg),
    ):
        publish_post_job(POST_ID)
    return sched, tg


def test_is_sequence_and_missing_frames() -> None:
    assert is_sequence(_seq_post(n_frames=2)) is True
    assert is_sequence(_seq_post(n_frames=1)) is False
    assert (
        is_sequence({**_seq_post(n_frames=4), "content_format": "post", "post_type": "IMAGE"})
        is False
    )
    post = _seq_post(n_frames=4, with_media=True)
    post["content_structure"]["frames"][1]["rendered_url"] = None
    post["content_structure"]["frames"][3]["rendered_url"] = None
    assert missing_frames(post) == [2, 4]


def test_4_frames_published_in_order_and_second_run_does_not_republish() -> None:
    db = _make_db()
    published_urls: List[str] = []
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = {"quota_usage": 10, "quota_total": 100}

    def fake_publish(**kwargs):
        url = kwargs["media_url"]
        published_urls.append(url)
        return {
            "id": f"ig-{len(published_urls)}",
            "permalink": f"https://ig.test/{len(published_urls)}",
        }

    publisher.publish_post.side_effect = fake_publish

    _run_job(db, publisher)

    assert published_urls == [
        f"https://cdn.example.test/stories/{POST_ID}/1.jpg",
        f"https://cdn.example.test/stories/{POST_ID}/2.jpg",
        f"https://cdn.example.test/stories/{POST_ID}/3.jpg",
        f"https://cdn.example.test/stories/{POST_ID}/4.jpg",
    ]
    post = db.store["posts"][0]
    assert post["status"] == "sequence_done"
    assert post["instagram_post_id"] is None
    assert post["media_url"] == f"https://cdn.example.test/stories/{POST_ID}/1.jpg"
    for idx, frame in enumerate(post["content_structure"]["frames"], start=1):
        assert frame["state"] == "published"
        assert frame["instagram_post_id"] == f"ig-{idx}"
        assert frame.get("published_at") is not None

    # Segunda ejecución del job: cero llamadas a Instagram
    publisher.publish_post.reset_mock()
    _run_job(db, publisher)
    publisher.publish_post.assert_not_called()


def test_failure_on_frame_3_retries_only_3_and_4_then_exhausts_as_failed_2_of_4() -> None:
    db = _make_db(retry_count=0)
    calls: List[str] = []
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None

    def fail_on_3(**kwargs):
        url = kwargs["media_url"]
        calls.append(url)
        if "/3.jpg" in url:
            raise InstagramPublishError("Meta 500 on frame 3")
        return {"id": f"ig-{len(calls)}"}

    publisher.publish_post.side_effect = fail_on_3
    _run_job(db, publisher)

    post = db.store["posts"][0]
    frames = post["content_structure"]["frames"]
    assert frames[0]["state"] == "published"
    assert frames[1]["state"] == "published"
    assert frames[2]["state"] == "pending"
    assert frames[3]["state"] == "pending"

    # Reintento cuando ya funcionan 3 y 4: no repite 1 ni 2
    calls.clear()
    db.store["scheduled_jobs"][0]["status"] = "retrying"
    publisher.publish_post.side_effect = lambda **kw: (
        calls.append(kw["media_url"]) or {"id": f"ig-{len(calls)}"}
    )
    _run_job(db, publisher)
    assert calls == [
        f"https://cdn.example.test/stories/{POST_ID}/3.jpg",
        f"https://cdn.example.test/stories/{POST_ID}/4.jpg",
    ]
    assert db.store["posts"][0]["status"] == "sequence_done"

    # Agotados reintentos: failed y aviso con "2 de 4"
    db2 = _make_db(retry_count=3)
    publisher2 = MagicMock()
    publisher2.get_publishing_quota.return_value = None
    publisher2.publish_post.side_effect = fail_on_3
    _sched2, tg2 = _run_job(db2, publisher2)

    assert db2.store["posts"][0]["status"] == "failed"
    assert db2.store["posts"][0]["content_structure"]["frames"][0]["state"] == "published"
    assert db2.store["posts"][0]["content_structure"]["frames"][1]["state"] == "published"
    tg_calls = str(tg2.send_status_notification.call_args_list) + str(
        tg2.send_message.call_args_list
    )
    assert "2 de 4" in tg_calls


def test_uncertain_on_frame_2_and_last_frame_with_resolve_uncertain() -> None:
    db = _make_db()
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None

    def uncertain_on_2(**kwargs):
        if "/2.jpg" in kwargs["media_url"]:
            raise InstagramPublishUncertain("timeout")
        return {"id": "ig-1"}

    publisher.publish_post.side_effect = uncertain_on_2
    sched, _tg = _run_job(db, publisher)

    post = db.store["posts"][0]
    assert post["status"] == "publish_uncertain"
    assert post["content_structure"]["frames"][0]["state"] == "published"
    assert post["content_structure"]["frames"][1]["state"] == "publishing"
    assert post["content_structure"]["frames"][2]["state"] == "pending"
    sched.scheduler.add_job.assert_not_called()

    # "Se publicó" en la 2 -> 1 y 2 published, 3 y 4 pending, post a draft
    resolve_uncertain_post(db, POST_ID, USER_ID, published=True)
    post = db.store["posts"][0]
    assert post["status"] == "draft"
    assert post["content_structure"]["frames"][1]["state"] == "published"
    assert post["content_structure"]["frames"][2]["state"] == "pending"

    # "No se publicó" en otro caso con la 2 en publishing -> 2 vuelve a pending
    post["status"] = "publish_uncertain"
    post["content_structure"]["frames"][1]["state"] = "publishing"
    resolve_uncertain_post(db, POST_ID, USER_ID, published=False)
    assert db.store["posts"][0]["content_structure"]["frames"][1]["state"] == "pending"
    assert db.store["posts"][0]["status"] == "draft"

    # Incierta en la última (4) y "Se publicó" -> todas publicadas -> sequence_done
    for idx in range(3):
        post["content_structure"]["frames"][idx]["state"] = "published"
    post["content_structure"]["frames"][3]["state"] = "publishing"
    post["status"] = "publish_uncertain"
    resolve_uncertain_post(db, POST_ID, USER_ID, published=True)
    assert db.store["posts"][0]["status"] == "sequence_done"
    assert db.store["posts"][0]["content_structure"]["frames"][3]["state"] == "published"


def test_db_failure_saving_published_retries_write_once_and_never_republishes() -> None:
    # Falla una vez al guardar frame 1: reintenta escritura y termina las 4 sin repetir la 1
    db1 = _make_db(posts=[_seq_post(n_frames=2)])
    # Primera update es 'publishing', segunda es 'published' -> fallar justo la segunda
    original_table = db1.table
    write_calls = {"n": 0}

    def table_fail_once(name):
        q = original_table(name)
        orig_exec = q.execute

        def exec_wrapped():
            if name == "posts" and q.op == "update":
                write_calls["n"] += 1
                if write_calls["n"] == 2:
                    raise RuntimeError("transient error")
            return orig_exec()

        q.execute = exec_wrapped
        return q

    db1.table = table_fail_once  # type: ignore[method-assign]
    pub1 = MagicMock()
    pub1.get_publishing_quota.return_value = None
    urls1: List[str] = []
    pub1.publish_post.side_effect = lambda **kw: (
        urls1.append(kw["media_url"]) or {"id": f"ig-{len(urls1)}"}
    )

    _run_job(db1, pub1)
    assert len(urls1) == 2
    assert db1.store["posts"][0]["status"] == "sequence_done"

    # Falla dos veces seguidas al guardar 'published' tras publicar frame 1 -> queda publish_uncertain y no repite
    db2 = _make_db(posts=[_seq_post(n_frames=2)])
    write_calls2 = {"n": 0}
    orig_table2 = db2.table

    def table_fail_twice(name):
        q = orig_table2(name)
        orig_exec = q.execute

        def exec_wrapped():
            if name == "posts" and q.op == "update":
                write_calls2["n"] += 1
                if write_calls2["n"] in (2, 3):
                    raise RuntimeError("db down")
            return orig_exec()

        q.execute = exec_wrapped
        return q

    db2.table = table_fail_twice  # type: ignore[method-assign]
    pub2 = MagicMock()
    pub2.get_publishing_quota.return_value = None
    urls2: List[str] = []
    pub2.publish_post.side_effect = lambda **kw: (
        urls2.append(kw["media_url"]) or {"id": f"ig-{len(urls2)}"}
    )

    _run_job(db2, pub2)
    assert len(urls2) == 1
    assert db2.store["posts"][0]["status"] == "publish_uncertain"


def test_restart_recovery_with_publishing_frame_and_with_none() -> None:
    post_mid = _seq_post(post_id=701, status="scheduled")
    post_mid["content_structure"]["frames"][0]["state"] = "published"
    post_mid["content_structure"]["frames"][1]["state"] = "publishing"

    post_between = _seq_post(post_id=702, status="scheduled")
    post_between["content_structure"]["frames"][0]["state"] = "published"
    post_between["content_structure"]["frames"][1]["state"] = "pending"

    db = SequenceDB(
        {
            "posts": [post_mid, post_between],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": USER_ID, "telegram_chat_id": CHAT_ID}
            ],
            "scheduled_jobs": [
                {"id": 1, "post_id": 701, "status": "running"},
                {"id": 2, "post_id": 702, "status": "running"},
            ],
        }
    )

    scheduler = PostScheduler.__new__(PostScheduler)
    scheduler.supabase = db
    scheduler.scheduler = MagicMock()

    with patch("services.telegram_service.TelegramService") as tg_cls:
        tg_cls.return_value.send_status_notification = AsyncMock()
        scheduler._resolve_interrupted_publications()

    assert db.store["posts"][0]["status"] == "publish_uncertain"
    assert db.store["posts"][1]["status"] == "publish_uncertain"

    # En el reinicio entre pantallas, confirmar "No se publicó" conserva la 1 ya publicada
    resolve_uncertain_post(db, 702, USER_ID, published=False)
    assert db.store["posts"][1]["content_structure"]["frames"][0]["state"] == "published"
    assert db.store["posts"][1]["content_structure"]["frames"][1]["state"] == "pending"


def test_quota_for_2_of_4_defers_without_publishing_and_none_quota_publishes() -> None:
    db = _make_db()
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = {"quota_usage": 98, "quota_total": 100}

    _run_job(db, publisher)

    publisher.publish_post.assert_not_called()
    assert db.store["posts"][0]["status"] == "scheduled"
    assert db.store["scheduled_jobs"][0]["status"] == "deferred_quota"

    # Cupo None -> publica las 4
    db.store["scheduled_jobs"][0]["status"] = "pending"
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.side_effect = lambda **kw: {"id": "ig-x"}
    _run_job(db, publisher)
    assert publisher.publish_post.call_count == 4


def test_invalid_token_fails_instagram_mode() -> None:
    db = _make_db(token_invalid=True)
    publisher = MagicMock()
    _run_job(db, publisher)
    publisher.publish_post.assert_not_called()
    assert db.store["posts"][0]["status"] == "failed"


def test_overdue_sweep_schedules_within_window_and_fails_past_window() -> None:
    now = datetime.now(timezone.utc)
    recent_late = _seq_post(
        post_id=801,
        status="scheduled",
        scheduled_at=(now - timedelta(minutes=30)).isoformat(),
    )
    too_late = _seq_post(
        post_id=802,
        status="scheduled",
        scheduled_at=(now - timedelta(hours=5)).isoformat(),
    )
    recent_tg = _seq_post(
        post_id=803,
        status="scheduled",
        delivery="telegram",
        scheduled_at=(now - timedelta(minutes=45)).isoformat(),
    )
    too_late_tg = _seq_post(
        post_id=804,
        status="scheduled",
        delivery="telegram",
        scheduled_at=(now - timedelta(hours=6)).isoformat(),
    )
    incomplete = _seq_post(
        post_id=805,
        status="scheduled",
        with_media=False,
        scheduled_at=(now - timedelta(minutes=30)).isoformat(),
    )

    db = SequenceDB(
        {
            "posts": [recent_late, too_late, recent_tg, too_late_tg, incomplete],
            "instagram_accounts": [
                {
                    "id": ACCOUNT_ID,
                    "user_id": USER_ID,
                    "telegram_chat_id": CHAT_ID,
                    "primary_timezone": "UTC",
                }
            ],
            "scheduled_jobs": [],
        }
    )

    scheduler = PostScheduler.__new__(PostScheduler)
    scheduler.supabase = db
    scheduler.scheduler = MagicMock()
    scheduler.scheduler.get_job.return_value = None
    scheduled_ids: List[int] = []

    def fake_schedule(post_id: int, run_at: datetime):
        if post_id == 805:
            raise ValueError("Faltan imágenes")
        scheduled_ids.append(post_id)

    scheduler.schedule_post = fake_schedule  # type: ignore[method-assign]

    with (
        patch.object(ps_mod, "scheduling_enabled", return_value=True),
        patch("services.telegram_service.TelegramService") as tg_cls,
    ):
        tg_cls.return_value.notify_overdue_post = AsyncMock()
        scheduler.sweep_overdue_posts()

    assert set(scheduled_ids) == {801, 803}
    by_id = {p["id"]: p for p in db.store["posts"]}
    assert by_id[802]["status"] == "failed"
    assert by_id[804]["status"] == "failed"


def test_post_cleanup_not_run_and_media_url_preserved_on_sequence() -> None:
    db = _make_db()
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    publisher.publish_post.return_value = {"id": "ig-1", "permalink": "https://ig.test/p/1"}

    with patch("services.post_cleanup.PostCleanupService") as cleanup_cls:
        _run_job(db, publisher)
        cleanup_cls.return_value.cleanup_post_media.assert_not_called()

    assert db.store["posts"][0]["media_url"] == f"https://cdn.example.test/stories/{POST_ID}/1.jpg"


def test_mixed_photo_and_video_sequence_publishes_each_as_its_media_type_in_order() -> None:
    post = _seq_post(n_frames=3, video_indices={2})
    db = _make_db(posts=[post])
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    sent: List[Dict[str, Any]] = []
    publisher.publish_post.side_effect = lambda **kw: sent.append(kw) or {"id": f"ig-{len(sent)}"}

    _run_job(db, publisher)

    assert len(sent) == 3
    assert sent[0]["media_url"].endswith("/1.jpg")
    assert sent[0].get("video_url") is None
    assert sent[1]["video_url"].endswith("/2.mp4")
    assert sent[2]["media_url"].endswith("/3.jpg")
    assert sent[2].get("video_url") is None


def test_single_frame_story_publishes_normally_and_2plus_without_delivery_publishes_all() -> None:
    # 1 pantalla -> flujo normal
    single = _seq_post(post_id=901, n_frames=1, delivery=None)
    db_single = _make_db(posts=[single])
    db_single.store["scheduled_jobs"] = [
        {"id": 1, "post_id": 901, "status": "pending", "retry_count": 0, "max_retries": 3}
    ]
    pub_single = MagicMock()
    pub_single.get_publishing_quota.return_value = None
    pub_single.publish_post.return_value = {"id": "ig-single", "permalink": "https://ig.test/s"}

    sched = MagicMock()
    sched.scheduler = MagicMock()
    tg = MagicMock()
    tg.send_status_notification = AsyncMock()
    with (
        patch(
            "services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db_single
        ),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=pub_single),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=sched),
        patch("services.telegram_service.TelegramService", return_value=tg),
    ):
        publish_post_job(901)

    pub_single.publish_post.assert_called_once()
    assert db_single.store["posts"][0]["status"] == "published"

    # 3 pantallas sin campo delivery -> sale entera (nunca solo la primera)
    multi = _seq_post(post_id=902, n_frames=3, delivery=None)
    db_multi = _make_db(posts=[multi])
    db_multi.store["scheduled_jobs"] = [
        {"id": 2, "post_id": 902, "status": "pending", "retry_count": 0, "max_retries": 3}
    ]
    pub_multi = MagicMock()
    pub_multi.get_publishing_quota.return_value = None
    pub_multi.publish_post.side_effect = lambda **kw: {"id": "ig-m"}
    with (
        patch("services.scheduler.post_scheduler.get_supabase_admin_client", return_value=db_multi),
        patch("services.scheduler.post_scheduler.InstagramPublisher", return_value=pub_multi),
        patch("services.scheduler.post_scheduler.PostScheduler", return_value=sched),
        patch("services.telegram_service.TelegramService", return_value=tg),
    ):
        publish_post_job(902)

    assert pub_multi.publish_post.call_count == 3
    assert db_multi.store["posts"][0]["status"] == "sequence_done"


def test_schedule_post_and_studio_missing_media_and_publish_now_guards() -> None:
    incomplete = _seq_post(post_id=910, status="draft", with_media=True)
    incomplete["content_structure"]["frames"][2]["rendered_url"] = None
    complete = _seq_post(post_id=911, status="draft", with_media=True)
    db = _make_db(posts=[incomplete, complete])

    scheduler = PostScheduler.__new__(PostScheduler)
    scheduler.supabase = db
    scheduler.scheduler = MagicMock()

    with pytest.raises(ValueError):
        scheduler.schedule_post(910, datetime.now(timezone.utc) + timedelta(hours=1))
    scheduler.scheduler.add_job.assert_not_called()

    with patch.object(destination_service, "get_supabase_admin_client", return_value=db):
        assert destination_service._missing_media([910, 911]) == [910]

    # publish_post_now rechaza cualquier secuencia
    result = publish_post_now(911, User(id=USER_ID, email="u@example.com"), db)
    assert result.status_code == 409
    assert b"STORY_SEQUENCE" in result.body


def test_concurrent_content_structure_edit_is_preserved_during_deliver() -> None:
    db = _make_db(posts=[_seq_post(n_frames=2)])
    publisher = MagicMock()
    publisher.get_publishing_quota.return_value = None
    call_n = {"n": 0}

    def publish_and_concurrent_edit(**_kw):
        call_n["n"] += 1
        if call_n["n"] == 1:
            # Otro proceso edita la segunda pantalla o el topic mientras sale la 1
            db.store["posts"][0]["content_structure"]["topic"] = "Tema editado"
            db.store["posts"][0]["content_structure"]["frames"][1]["text"] = (
                "Texto editado en paralelo"
            )
        return {"id": f"ig-{call_n['n']}"}

    publisher.publish_post.side_effect = publish_and_concurrent_edit
    deliver(db, publisher, deepcopy(db.store["posts"][0]))

    final_cs = db.store["posts"][0]["content_structure"]
    assert final_cs["topic"] == "Tema editado"
    assert final_cs["frames"][1]["text"] == "Texto editado en paralelo"
    assert final_cs["frames"][0]["state"] == "published"
    assert final_cs["frames"][1]["state"] == "published"


def test_drive_media_in_sequence_counts_as_used_across_statuses_and_is_archived_on_publish() -> (
    None
):
    posts = [
        _seq_post(post_id=1, status="draft"),
        _seq_post(post_id=2, status="scheduled"),
        _seq_post(post_id=3, status="sent_to_telegram"),
        _seq_post(post_id=4, status="sequence_done"),
    ]
    # Dar IDs de Drive distintos por estado
    for idx, p in enumerate(posts):
        p["drive_file_id"] = None
        for f_i, f in enumerate(p["content_structure"]["frames"], start=1):
            f["drive_file_id"] = f"drv-s{idx}-{f_i}"

    db = _make_db(posts=posts)

    used = committed_drive_ids(db, ACCOUNT_ID)
    for idx in range(4):
        for f_i in range(1, 5):
            assert f"drv-s{idx}-{f_i}" in used

    files = [
        {"id": "drv-s0-2", "name": "a.jpg"},
        {"id": "drv-s2-3", "name": "b.jpg"},
        {"id": "drv-s3-4", "name": "c.jpg"},
        {"id": "drv-free", "name": "free.jpg"},
    ]
    with patch("services.hermes.orchestrator.get_supabase_admin_client", return_value=db):
        available = _filter_unavailable_drive_files(files, ACCOUNT_ID)
    assert [f["id"] for f in available] == ["drv-free"]

    # Archivar al publicar: archiva los drive_file_id de todas las pantallas
    archived: List[str] = []
    with patch("services.google_drive_connector.get_drive_connector") as get_connector:
        get_connector.return_value.archive_to_published = lambda file_id, _folder: (
            archived.append(file_id) or True
        )
        archive_post_drive_media(db, posts[0], drive_folder_id="drv-folder")

    assert set(archived) == {"drv-s0-1", "drv-s0-2", "drv-s0-3", "drv-s0-4"}
