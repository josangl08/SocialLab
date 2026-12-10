"""Carreras residuales de la cuarta revisión (specs/publicaciones-atrasadas/spec.md,
escenario «Programar un post que se está publicando»).

- La reserva de «Publicar ahora» llega entre la última comprobación de `schedule_post` y su
  insert: el insert choca con el `job_id` único → `PublicationInProgress`, sin job en
  APScheduler y sin tocar el post.
- `PublicationInProgress` al reprogramar desde el aviso de Telegram contesta que el post se
  está publicando, no con el texto de la excepción.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from services.scheduler import post_scheduler as ps_mod
from services.telegram_service import TelegramService
from tests.test_reservation_ad15 import _FakeAPScheduler, _build_scheduler, _db, _job, _post


class _UniqueViolation(Exception):
    code = "23505"


@pytest.fixture(autouse=True)
def _reset_scheduler_singleton():
    ps_mod.PostScheduler._instance = None
    yield
    ps_mod.PostScheduler._instance = None


def test_schedule_post_insert_collides_with_late_reservation(monkeypatch):
    post_id = 961
    db = _db([_post(post_id, status="draft", media_url=f"https://cdn.test/{post_id}.jpg")])
    aps = _FakeAPScheduler()
    scheduler, _ = _build_scheduler(monkeypatch, db, aps=aps)

    original_table = db.table

    def _table(name):
        query = original_table(name)
        if name != "scheduled_jobs":
            return query
        original_insert = query.insert

        def _insert(payload):
            # «Publicar ahora» reserva justo antes de nuestro insert
            db.store["scheduled_jobs"].append(
                _job(post_id, status="running", scheduled_time=datetime.now(timezone.utc).isoformat())
            )
            original_insert(payload)
            query.execute = MagicMock(side_effect=_UniqueViolation("duplicate key job_id"))
            return query

        query.insert = _insert
        return query

    monkeypatch.setattr(db, "table", _table)

    with pytest.raises(ps_mod.PublicationInProgress):
        scheduler.schedule_post(post_id, datetime.now(timezone.utc) + timedelta(hours=1))

    assert aps.get_job(f"post_{post_id}") is None
    assert [j["status"] for j in db.store["scheduled_jobs"]] == ["running"]
    assert db.store["posts"][0]["status"] == "draft"


def test_schedule_post_other_insert_errors_still_raise(monkeypatch):
    post_id = 962
    db = _db([_post(post_id, status="draft", media_url=f"https://cdn.test/{post_id}.jpg")])
    aps = _FakeAPScheduler()
    scheduler, _ = _build_scheduler(monkeypatch, db, aps=aps)

    original_table = db.table

    def _table(name):
        query = original_table(name)
        if name == "scheduled_jobs":
            original_insert = query.insert

            def _insert(payload):
                original_insert(payload)
                query.execute = MagicMock(side_effect=RuntimeError("db down"))
                return query

            query.insert = _insert
        return query

    monkeypatch.setattr(db, "table", _table)

    with pytest.raises(RuntimeError):
        scheduler.schedule_post(post_id, datetime.now(timezone.utc) + timedelta(hours=1))

    assert aps.get_job(f"post_{post_id}") is None


@pytest.mark.asyncio
async def test_overdue_reschedule_publication_in_progress_answers_publishing():
    post_id = 963
    db = _db([_post(post_id, status="failed")])
    service = TelegramService.__new__(TelegramService)

    scheduler_mock = MagicMock()
    scheduler_mock.schedule_post.side_effect = ps_mod.PublicationInProgress(post_id)
    with patch("services.telegram_service.PostScheduler", return_value=scheduler_mock):
        text = await service._overdue_reschedule(db, post_id, datetime.now(timezone.utc))

    assert text == "⏳ Este post se está publicando ahora mismo: no he cambiado nada."
    assert db.store["posts"][0]["status"] == "failed"
