"""
Tests adversariales desde spec (`specs/operacion-produccion/spec.md` — «Llamadas a Instagram con tiempo límite»)
y guarda AST para `requests` en rutas y servicios (AD-3).
"""

import ast
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests
from fastapi import HTTPException

import main
from services.instagram_insights import InstagramInsightsService
from tests.fake_supabase import FakeSupabase, _Query

BACKEND_ROOT = Path(__file__).resolve().parents[1]
HTTP_VERBS = {"get", "post", "put", "delete", "patch", "head", "request"}


class _BatchUpsertQuery(_Query):
    """Extiende FakeSupabase para soportar upsert por lotes (list[dict]), como supabase-py."""

    def execute(self):
        if self.op == "upsert" and isinstance(self.payload, list):
            rows = self.store.setdefault(self.table, [])
            keys = [k.strip() for k in self.on_conflict.split(",") if k.strip()]
            saved = []
            for item in self.payload:
                matched_row = next(
                    (r for r in rows if keys and all(r.get(k) == item.get(k) for k in keys)),
                    None,
                )
                if matched_row is not None:
                    matched_row.update(item)
                    saved.append(dict(matched_row))
                else:
                    new = {"id": len(rows) + 1, **item}
                    rows.append(new)
                    saved.append(dict(new))
            return MagicMock(data=saved)
        return super().execute()


class _BatchUpsertDB(FakeSupabase):
    def table(self, name: str) -> _BatchUpsertQuery:
        return _BatchUpsertQuery(self.store, name)


def _find_requests_without_timeout(source: str, rel_path: str) -> list[str]:
    tree = ast.parse(source, filename=rel_path)
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "requests"
            and func.attr in HTTP_VERBS
        ):
            has_timeout = any(kw.arg == "timeout" for kw in node.keywords)
            if not has_timeout:
                violations.append(
                    f"{rel_path}:{node.lineno} requests.{func.attr}(...) sin timeout="
                )
    return violations


def test_all_requests_calls_in_routes_and_services_specify_timeout():
    """Guarda AST: ninguna llamada requests.<verbo> en backend/routes/ ni backend/services/ puede omitir timeout=."""
    violations: list[str] = []
    for folder in ("routes", "services"):
        for py_file in sorted((BACKEND_ROOT / folder).rglob("*.py")):
            rel = py_file.relative_to(BACKEND_ROOT.parent).as_posix()
            violations.extend(
                _find_requests_without_timeout(py_file.read_text(encoding="utf-8"), rel)
            )

    assert not violations, "Llamadas a requests sin timeout=:\n" + "\n".join(violations)


def test_ast_guard_ignores_session_get_and_dict_get():
    """session.get y dict.get no son falsos positivos en la guarda AST."""
    sample = """
def f(session, payload):
    x = session.get("k")
    y = payload.get("url")
    return x, y
"""
    assert _find_requests_without_timeout(sample, "sample.py") == []


def test_make_request_passes_timeout_to_requests_get():
    """InstagramInsightsService._make_request siempre pasa timeout= a requests.get."""
    svc = InstagramInsightsService("tok", "ig-1", "instagram")
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"id": "ig-1"}

    with patch("services.instagram_insights.requests.get", return_value=mock_resp) as mock_get:
        data = svc._make_request("ig-1", {"fields": "username"})

    assert data == {"id": "ig-1"}
    mock_get.assert_called_once()
    timeout = mock_get.call_args.kwargs.get("timeout")
    assert isinstance(timeout, (int, float)) and timeout > 0


def test_make_request_short_circuits_after_timeout_and_new_instance_retries():
    """Tras el primer Timeout en una instancia, las siguientes llamadas fallan sin tocar la red; otra instancia sí llama."""
    svc1 = InstagramInsightsService("tok", "ig-1", "instagram")
    ok_resp = MagicMock()
    ok_resp.json.return_value = {"ok": True}

    with patch(
        "services.instagram_insights.requests.get",
        side_effect=[requests.exceptions.Timeout("read timed out"), ok_resp],
    ) as mock_get:
        with pytest.raises(HTTPException) as exc1:
            svc1._make_request("ep-1")
        assert exc1.value.status_code == 500

        with pytest.raises(HTTPException) as exc2:
            svc1._make_request("ep-2")
        assert exc2.value.status_code == 500

        with pytest.raises(HTTPException) as exc3:
            svc1._make_request("ep-3")
        assert exc3.value.status_code == 500

        assert mock_get.call_count == 1

        svc2 = InstagramInsightsService("tok", "ig-1", "instagram")
        res = svc2._make_request("ep-4")
        assert res == {"ok": True}
        assert mock_get.call_count == 2


def test_sync_posts_to_database_short_circuits_insights_on_timeout():
    """Si los insights dan Timeout con varios posts recientes, requests.get solo se llama una vez para insights."""
    recent_ts = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    media_items = [
        {
            "id": f"ig-post-{i}",
            "caption": f"Caption {i}",
            "media_type": "IMAGE",
            "media_url": f"https://cdn.example.com/{i}.jpg",
            "timestamp": recent_ts,
            "like_count": 10 + i,
            "comments_count": i,
        }
        for i in range(1, 5)
    ]

    db = _BatchUpsertDB({"posts": [], "post_performance": []})
    svc = InstagramInsightsService("tok", "ig-acc-1", "instagram")

    insights_calls = 0

    def fake_get(url, *args, **kwargs):
        nonlocal insights_calls
        if url.endswith("/collaborative_media"):
            resp = MagicMock()
            resp.json.return_value = {"data": [], "paging": {}}
            return resp
        if url.endswith("/media"):
            resp = MagicMock()
            resp.json.return_value = {"data": media_items, "paging": {}}
            return resp
        if "/insights" in url:
            insights_calls += 1
            raise requests.exceptions.Timeout("insights timeout")
        raise AssertionError(f"Unexpected URL: {url}")

    with (
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
    ):
        svc.sync_posts_to_database(db_client=db, user_id="user-1", instagram_account_id_db=10)

    assert insights_calls == 1
    assert len(db.store["posts"]) == 4
    assert len(db.store["post_performance"]) == 4


def test_sync_all_accounts_metrics_continues_after_first_account_timeout():
    """Si la primera cuenta da Timeout en la lista de media, su last_sync_at no cambia y la segunda se sincroniza."""
    recent_ts = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    db = _BatchUpsertDB(
        {
            "instagram_accounts": [
                {
                    "id": 1,
                    "user_id": "user-1",
                    "long_lived_access_token": "tok-1",
                    "instagram_business_account_id": "ig-acc-1",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                },
                {
                    "id": 2,
                    "user_id": "user-2",
                    "long_lived_access_token": "tok-2",
                    "instagram_business_account_id": "ig-acc-2",
                    "login_type": "instagram",
                    "is_active": True,
                    "token_invalid": False,
                    "last_sync_at": None,
                },
            ],
            "posts": [],
            "post_performance": [],
        }
    )

    def fake_get(url, *args, **kwargs):
        if "ig-acc-1/media" in url:
            raise requests.exceptions.Timeout("account 1 timeout")
        if "ig-acc-2/media" in url:
            resp = MagicMock()
            resp.json.return_value = {
                "data": [
                    {
                        "id": "ig-2-p1",
                        "caption": "Post acc 2",
                        "media_type": "IMAGE",
                        "media_url": "https://cdn.example.com/2.jpg",
                        "timestamp": recent_ts,
                        "like_count": 7,
                        "comments_count": 2,
                    }
                ],
                "paging": {},
            }
            return resp
        if "ig-acc-2/collaborative_media" in url:
            resp = MagicMock()
            resp.json.return_value = {"data": [], "paging": {}}
            return resp
        if "ig-2-p1/insights" in url:
            resp = MagicMock()
            resp.json.return_value = {"data": [{"name": "reach", "values": [{"value": 120}]}]}
            return resp
        raise AssertionError(f"Unexpected URL: {url}")

    with (
        patch.object(main, "admin_supabase", db),
        patch.object(main, "decrypt_token", side_effect=lambda t: t),
        patch("services.instagram_insights.requests.get", side_effect=fake_get),
        patch("services.instagram_insights.time.sleep"),
    ):
        main.sync_all_accounts_metrics()

    accounts_by_id = {a["id"]: a for a in db.store["instagram_accounts"]}
    assert accounts_by_id[1]["last_sync_at"] is None
    assert accounts_by_id[2]["last_sync_at"] is not None
    assert any(p["instagram_post_id"] == "ig-2-p1" for p in db.store["posts"])
