"""Tests adversariales para paginación (>1000 filas, límite PostgREST) en
`GET /instagram/accounts/{id}/summary` y `delete_account`.

Usa un doble de Supabase que recorta cualquier `select` a 1000 filas por llamada
(como PostgREST en producción), de modo que una consulta sin paginar pierda filas.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from apscheduler.jobstores.base import JobLookupError
from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
import database.supabase_client as supabase_client_mod
from main import app
from models.schemas import User
from services.scheduler.post_scheduler import PostScheduler
from tests.fake_supabase import FakeSupabase, _Query

USER_A = "user-page-a"
USER_B = "user-page-b"
POSTGREST_MAX_ROWS = 1000


class _CappedQuery(_Query):
    def execute(self):
        resp = super().execute()
        if (
            self.op == "select"
            and isinstance(resp.data, list)
            and len(resp.data) > POSTGREST_MAX_ROWS
        ):
            resp.data = resp.data[:POSTGREST_MAX_ROWS]
        return resp


class CappedFakeSupabase(FakeSupabase):
    """FakeSupabase con tope duro de 1000 filas por SELECT, igual que PostgREST."""

    def table(self, name: str) -> _CappedQuery:
        return _CappedQuery(self.store, name)


@pytest.fixture
def client_user_a():
    orig = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_A, email="a@example.com")
    try:
        yield TestClient(app)
    finally:
        if orig is not None:
            app.dependency_overrides[get_current_user] = orig
        else:
            app.dependency_overrides.pop(get_current_user, None)


def _account_row(account_id: int, user_id: str = USER_A, *, is_active: bool = False) -> dict:
    return {
        "id": account_id,
        "user_id": user_id,
        "instagram_business_account_id": f"ig-{account_id}",
        "username": f"user_{account_id}",
        "account_name": f"Cuenta {account_id}",
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        "is_active": is_active,
        "token_invalid": not is_active,
        "long_lived_access_token": "" if not is_active else "enc:tok",
        "login_type": "facebook",
    }


def _patch_admin_db(db: FakeSupabase):
    return (
        patch("routes.instagram_routes.admin_supabase", db),
        patch.object(supabase_client_mod, "_supabase_admin_client", db),
    )


def test_summary_paginates_over_1000_posts_with_gaps_and_other_accounts(client_user_a):
    """Una cuenta con >1000 posts (y >2000 en 3 páginas) cuenta todos los estados sin truncarse en 1000."""
    posts = []
    # 2050 posts para la cuenta 1 con saltos de id (p. ej. huecos de borrados previos)
    # y un post intercalado de otra cuenta que no debe sumarse.
    statuses = (
        ["published"] * 700
        + ["scheduled"] * 450
        + ["draft"] * 500
        + ["failed"] * 250
        + ["publish_uncertain"] * 150
    )
    assert len(statuses) == 2050

    for idx, st in enumerate(statuses):
        post_id = 10 + idx * 3
        posts.append(
            {
                "id": post_id,
                "user_id": USER_A,
                "instagram_account_id": 1,
                "status": st,
            }
        )

    # Posts de otra cuenta del mismo usuario y de otro usuario intercalados
    posts.append({"id": 5, "user_id": USER_A, "instagram_account_id": 2, "status": "published"})
    posts.append({"id": 3001, "user_id": USER_A, "instagram_account_id": 2, "status": "scheduled"})
    posts.append({"id": 9000, "user_id": USER_B, "instagram_account_id": 9, "status": "published"})

    db = CappedFakeSupabase(
        {
            "instagram_accounts": [
                _account_row(1, USER_A, is_active=False),
                _account_row(2, USER_A, is_active=True),
                _account_row(9, USER_B, is_active=False),
            ],
            "posts": posts,
        }
    )

    p1, p2 = _patch_admin_db(db)
    with p1, p2:
        res = client_user_a.get("/instagram/accounts/1/summary")

    assert res.status_code == 200
    assert res.json() == {
        "data": {
            "published": 700,
            "scheduled": 450,
            "draft": 900,  # 500 draft + 250 failed + 150 publish_uncertain
            "total": 2050,
        }
    }


def test_summary_exact_boundary_1001_posts(client_user_a):
    """Frontera exacta de 1001 posts: el post 1001 también entra en el resumen."""
    posts = [
        {"id": i + 1, "user_id": USER_A, "instagram_account_id": 1, "status": "published"}
        for i in range(1000)
    ]
    posts.append({"id": 1001, "user_id": USER_A, "instagram_account_id": 1, "status": "draft"})

    db = CappedFakeSupabase(
        {
            "instagram_accounts": [_account_row(1, USER_A, is_active=False)],
            "posts": posts,
        }
    )

    p1, p2 = _patch_admin_db(db)
    with p1, p2:
        res = client_user_a.get("/instagram/accounts/1/summary")

    assert res.status_code == 200
    assert res.json() == {"data": {"published": 1000, "scheduled": 0, "draft": 1, "total": 1001}}


def test_delete_account_removes_jobs_for_all_posts_beyond_1000_before_deleting(client_user_a):
    """delete_account quita los jobs `post_<id>` de TODOS los posts de la cuenta,
    también los que pasan de la fila 1000, antes de borrar la fila de `instagram_accounts`."""
    account1_post_ids = [100 + i * 2 for i in range(1250)]  # 1250 posts (>1000)
    posts = [
        {
            "id": pid,
            "user_id": USER_A,
            "instagram_account_id": 1,
            "status": "draft" if i < 1200 else "scheduled",
        }
        for i, pid in enumerate(account1_post_ids)
    ]
    # Post de otra cuenta que no debe tocarse
    posts.append({"id": 99999, "user_id": USER_A, "instagram_account_id": 2, "status": "scheduled"})

    db = CappedFakeSupabase(
        {
            "instagram_accounts": [
                _account_row(1, USER_A, is_active=False),
                _account_row(2, USER_A, is_active=True),
            ],
            "posts": posts,
        }
    )

    events: list[tuple[str, str]] = []
    orig_table = db.table

    def tracking_table(name: str):
        q = orig_table(name)
        if name == "instagram_accounts":
            orig_delete = q.delete

            def tracked_delete():
                events.append(("db_delete", "instagram_accounts"))
                return orig_delete()

            q.delete = tracked_delete
        return q

    db.table = tracking_table  # type: ignore[method-assign]

    scheduler = object.__new__(PostScheduler)
    scheduler._initialized = True
    scheduler.supabase = db
    scheduler.publisher = MagicMock()
    scheduler.scheduler = MagicMock()

    last_post_id = account1_post_ids[-1]

    def fake_remove_job(job_id: str):
        events.append(("remove_job", job_id))
        if job_id == f"post_{last_post_id}":
            raise JobLookupError(job_id)

    scheduler.scheduler.remove_job.side_effect = fake_remove_job
    orig_instance = PostScheduler._instance
    PostScheduler._instance = scheduler

    try:
        p1, p2 = _patch_admin_db(db)
        with p1, p2:
            res = client_user_a.delete("/instagram/accounts/1")
    finally:
        PostScheduler._instance = orig_instance

    assert res.status_code == 204
    assert res.content == b""
    assert [a["id"] for a in db.store["instagram_accounts"]] == [2]

    removed_jobs = [val for kind, val in events if kind == "remove_job"]
    expected_jobs = {f"post_{pid}" for pid in account1_post_ids}
    assert len(removed_jobs) == 1250
    assert set(removed_jobs) == expected_jobs
    assert "post_99999" not in expected_jobs

    delete_idx = next(i for i, e in enumerate(events) if e == ("db_delete", "instagram_accounts"))
    last_remove_idx = max(i for i, e in enumerate(events) if e[0] == "remove_job")
    assert last_remove_idx < delete_idx
