"""Tests de comportamiento para el doble en memoria FakeSupabase."""

from datetime import datetime, timedelta, timezone

import pytest

from tests.fake_supabase import FakeSupabase


# ---------------------------------------------------------------------------
# 1. Comparaciones con NULL como en SQL
# ---------------------------------------------------------------------------


def test_neq_excludes_null_values():
    db = FakeSupabase(
        {
            "posts": [
                {"id": 1, "status": "draft"},
                {"id": 2, "status": "published"},
                {"id": 3, "status": None},
                {"id": 4},
            ]
        }
    )

    res = db.table("posts").select("*").neq("status", "draft").execute()

    assert [r["id"] for r in res.data] == [2]


def test_gte_and_lte_exclude_null_values():
    db = FakeSupabase(
        {
            "insights": [
                {"id": 1, "expires_at": "2026-12-10T00:00:00Z"},
                {"id": 2, "expires_at": None},
                {"id": 3},
            ]
        }
    )

    res_gte = db.table("insights").select("*").gte("expires_at", "2026-12-01T00:00:00Z").execute()
    res_lte = db.table("insights").select("*").lte("expires_at", "2026-12-31T00:00:00Z").execute()

    assert [r["id"] for r in res_gte.data] == [1]
    assert [r["id"] for r in res_lte.data] == [1]


# ---------------------------------------------------------------------------
# 2. Rangos de tiempo comparan instantes (y números como números)
# ---------------------------------------------------------------------------


def test_gte_and_lte_compare_same_instant_across_timezones():
    db = FakeSupabase(
        {
            "posts": [
                {"id": 1, "scheduled_at": "2026-12-01T10:00:00Z"},
            ]
        }
    )

    res_gte = (
        db.table("posts").select("*").gte("scheduled_at", "2026-12-01T11:00:00+01:00").execute()
    )
    res_lte = (
        db.table("posts").select("*").lte("scheduled_at", "2026-12-01T11:00:00+01:00").execute()
    )
    dt_query = datetime(2026, 12, 1, 11, 0, tzinfo=timezone(timedelta(hours=1)))
    res_dt = db.table("posts").select("*").gte("scheduled_at", dt_query).execute()

    assert [r["id"] for r in res_gte.data] == [1]
    assert [r["id"] for r in res_lte.data] == [1]
    assert [r["id"] for r in res_dt.data] == [1]


def test_lte_and_gte_compare_instants_not_lexicographic_text():
    # 09:30+00:00 es posterior a 10:00+01:00 (09:00 UTC), aunque como texto "09:30" < "10:00"
    db = FakeSupabase(
        {
            "posts": [
                {"id": 1, "scheduled_at": "2026-12-01T09:30:00+00:00"},
            ]
        }
    )

    res_lte = (
        db.table("posts").select("*").lte("scheduled_at", "2026-12-01T10:00:00+01:00").execute()
    )
    res_gte = (
        db.table("posts").select("*").gte("scheduled_at", "2026-12-01T10:00:00+01:00").execute()
    )

    assert res_lte.data == []
    assert [r["id"] for r in res_gte.data] == [1]


def test_gte_and_lte_compare_numbers_numerically():
    db = FakeSupabase(
        {
            "scheduled_jobs": [
                {"id": 1, "retry_count": 2},
                {"id": 2, "retry_count": 10},
            ]
        }
    )

    res_gte = db.table("scheduled_jobs").select("*").gte("retry_count", 9).execute()
    res_lte = db.table("scheduled_jobs").select("*").lte("retry_count", 9).execute()

    assert [r["id"] for r in res_gte.data] == [2]
    assert [r["id"] for r in res_lte.data] == [1]


# ---------------------------------------------------------------------------
# 3. Upsert por clave primaria
# ---------------------------------------------------------------------------


def test_upsert_without_on_conflict_updates_existing_id():
    db = FakeSupabase(
        {
            "posts": [
                {"id": 5, "title": "viejo", "status": "draft"},
            ]
        }
    )

    db.table("posts").upsert({"id": 5, "title": "nuevo"}).execute()

    rows = db.store["posts"]
    assert len(rows) == 1
    assert rows[0]["id"] == 5
    assert rows[0]["title"] == "nuevo"


def test_upsert_without_id_inserts_new_row():
    db = FakeSupabase(
        {
            "posts": [
                {"id": 1, "title": "existente"},
            ]
        }
    )

    db.table("posts").upsert({"title": "x"}).execute()

    rows = db.store["posts"]
    assert len(rows) == 2
    assert any(r["title"] == "x" for r in rows)


# ---------------------------------------------------------------------------
# 4. Filtros compuestos que usa la aplicación
# ---------------------------------------------------------------------------


def test_or_supports_eq_and_is_null_terms():
    db = FakeSupabase(
        {
            "templates": [
                {"id": 1, "instagram_account_id": 7},
                {"id": 2, "instagram_account_id": 8},
                {"id": 3, "instagram_account_id": None},
            ]
        }
    )

    res = (
        db.table("templates")
        .select("*")
        .or_("instagram_account_id.eq.7,instagram_account_id.is.null")
        .execute()
    )

    assert [r["id"] for r in res.data] == [1, 3]


def test_not_is_null_returns_only_non_null_rows():
    db = FakeSupabase(
        {
            "posts": [
                {"id": 1, "scheduled_at": "2026-12-01T10:00:00Z"},
                {"id": 2, "scheduled_at": None},
                {"id": 3},
            ]
        }
    )

    res = db.table("posts").select("*").not_.is_("scheduled_at", "null").execute()

    assert [r["id"] for r in res.data] == [1]


def test_or_unsupported_operator_raises_not_implemented_with_term():
    db = FakeSupabase({"posts": [{"id": 1, "title": "hola"}]})

    with pytest.raises(NotImplementedError) as exc_info:
        db.table("posts").select("*").or_("title.ilike.*x*").execute()

    assert "title.ilike.*x*" in str(exc_info.value)


def test_not_unsupported_usage_raises_not_implemented():
    db = FakeSupabase({"posts": [{"id": 1, "status": "draft"}]})

    with pytest.raises(NotImplementedError):
        db.table("posts").select("*").not_.eq("status", "draft").execute()


# ---------------------------------------------------------------------------
# 5. Respuestas sin atributos inventados y operadores desconocidos
# ---------------------------------------------------------------------------


def test_execute_response_has_count_and_error_none_and_rejects_unknown_attrs():
    db = FakeSupabase({"posts": [{"id": 1, "title": "a"}]})

    res = db.table("posts").select("*").execute()

    assert res.data == [{"id": 1, "title": "a"}]
    assert res.count is None
    assert res.error is None
    with pytest.raises(AttributeError):
        _ = res.algo_inexistente


def test_unknown_query_operator_raises_attribute_error():
    db = FakeSupabase({"posts": [{"id": 1, "title": "a"}]})

    with pytest.raises(AttributeError):
        db.table("posts").select("*").ilike("title", "%a%").execute()
