"""Tests adversariales desde specs/publicaciones-pasadas/spec.md y AD-11..AD-14.

Cubren:
- Contrato 409 `late_posts` en POST /api/agent/proposals/{id}/approve y POST /api/workshops/{id}/dispatch
- Regla de 5 minutos (<= now + 5 min o ausente = pasada) y propuesta ya resuelta (409)
- Decisiones: skip (libera foto y borra borrador), reschedule (valida futuro), publish_now (job inmediato)
- Omitir todas las publicaciones -> propuesta rejected + sesión Editorial discarded (sin error "no tiene piezas")
- POST /api/agent/proposals/{id}/slots/{i}/skip borra borrador y limpia post_id e image_id
- Siguiente hueco libre (AD-13): excluye días con posts, otros slots de la propuesta, ya sugeridos y respeta fixed_days
- Aislamiento por user_id
"""

import copy
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from auth.dependencies import get_current_user
from main import app
from models.schemas import User
from routes.agent_routes import get_user_supabase_client
from tests.conftest import USER_ID
from tests.fake_supabase import FakeSupabase

client = TestClient(app)


def _future(days: int = 2, hours: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days, hours=hours)).isoformat()


def _past(hours: int = 2) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def _setup_db(
    *,
    posts=None,
    slots=None,
    proposal_status: str = "pending_approval",
    account_extra=None,
    session_status: str = "ready",
):
    account = {
        "id": 7,
        "user_id": USER_ID,
        "primary_timezone": "UTC",
        "best_times": ["10:00", "18:00"],
        "scheduling_mode": "flexible",
        "preferred_days": [],
        **(account_extra or {}),
    }
    return FakeSupabase(
        {
            "instagram_accounts": [account],
            "content_proposals": [
                {
                    "id": "prop-late-1",
                    "account_id": 7,
                    "week_start": "2026-12-07",
                    "status": proposal_status,
                    "slots": slots if slots is not None else [],
                }
            ],
            "posts": posts if posts is not None else [],
            "workshop_sessions": [
                {
                    "id": "ws-late-1",
                    "account_id": 7,
                    "workshop_type": "editorial_planner",
                    "status": session_status,
                    "stage": "destination" if session_status == "ready" else "review",
                    "trigger": "manual",
                    "input": {},
                    "metadata": {
                        "proposal_id": "prop-late-1",
                        "post_ids": [p["id"] for p in (posts or [])],
                    },
                    "created_at": _past(5),
                    "updated_at": _past(1),
                }
            ],
            "workshop_substeps": [
                {
                    "id": 1,
                    "session_id": "ws-late-1",
                    "step_key": "produce",
                    "position": 3,
                    "status": "done",
                    "payload": {
                        "proposal_id": "prop-late-1",
                        "post_ids": [p["id"] for p in (posts or [])],
                        "slots": slots if slots is not None else [],
                    },
                }
            ],
            "post_analytics": [],
            "media_assets": [],
        }
    )


def _run_with_db(db: FakeSupabase, fn):
    orig_user = app.dependency_overrides.get(get_current_user)
    orig_sup = app.dependency_overrides.get(get_user_supabase_client)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, email="test@example.com")
    app.dependency_overrides[get_user_supabase_client] = lambda: db
    try:
        with (
            patch("routes.agent_routes.admin_supabase", db),
            patch("routes.workshop_routes.admin_supabase", db),
            patch(
                "services.hermes.workshops.destination_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch("services.account_timezone.get_supabase_admin_client", return_value=db),
        ):
            return fn()
    finally:
        if orig_sup is not None:
            app.dependency_overrides[get_user_supabase_client] = orig_sup
        else:
            app.dependency_overrides.pop(get_user_supabase_client, None)
        if orig_user is not None:
            app.dependency_overrides[get_current_user] = orig_user
        else:
            app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# 1. Contrato 409 en approve_proposal y margen de 5 minutos
# ---------------------------------------------------------------------------


def test_approve_proposal_con_una_publicacion_pasada_devuelve_409_y_no_programa_nada():
    past_ts = _past(3)
    future_ts = _future(3)
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": past_ts,
                "drive_file_id": "d1",
            },
            {
                "id": 102,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": future_ts,
                "drive_file_id": "d2",
            },
        ],
        slots=[
            {
                "day": "Monday",
                "post_id": 101,
                "image_id": "d1",
                "theme": "Tema pasado",
                "caption": "C1",
            },
            {
                "day": "Thursday",
                "post_id": 102,
                "image_id": "d2",
                "theme": "Tema futuro",
                "caption": "C2",
            },
        ],
    )

    with patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched_cls:
        res = _run_with_db(db, lambda: client.post("/api/agent/proposals/prop-late-1/approve"))

    assert res.status_code == 409
    body = res.json()
    assert body.get("code") == "late_posts"
    late_items = body.get("posts") or []
    assert [item["post_id"] for item in late_items] == [101]
    assert late_items[0].get("suggested_at") is not None
    suggested_dt = datetime.fromisoformat(str(late_items[0]["suggested_at"]).replace("Z", "+00:00"))
    assert suggested_dt > datetime.now(timezone.utc) + timedelta(minutes=5)

    # Invariante: nada se aprueba ni se programa
    assert db.store["content_proposals"][0]["status"] == "pending_approval"
    assert all(p["status"] == "draft" for p in db.store["posts"])
    mock_sched_cls.return_value.schedule_post.assert_not_called()


def test_publicacion_a_menos_de_5_min_o_sin_fecha_cuenta_como_pasada():
    almost_now = (datetime.now(timezone.utc) + timedelta(minutes=3)).isoformat()
    safe_future = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": almost_now,
                "drive_file_id": "d1",
            },
            {
                "id": 102,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": None,
                "drive_file_id": "d2",
            },
            {
                "id": 103,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": safe_future,
                "drive_file_id": "d3",
            },
        ],
        slots=[
            {"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"},
            {"day": "Tuesday", "post_id": 102, "image_id": "d2", "theme": "T2", "caption": "C2"},
            {"day": "Wednesday", "post_id": 103, "image_id": "d3", "theme": "T3", "caption": "C3"},
        ],
    )

    with patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched_cls:
        res = _run_with_db(db, lambda: client.post("/api/agent/proposals/prop-late-1/approve"))

    assert res.status_code == 409
    body = res.json()
    assert body.get("code") == "late_posts"
    assert sorted(item["post_id"] for item in body["posts"]) == [101, 102]
    mock_sched_cls.return_value.schedule_post.assert_not_called()


def test_decision_parcial_o_nueva_publicacion_vencida_al_confirmar_devuelve_409_sin_aprobar():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(2),
                "drive_file_id": "d1",
            },
            {
                "id": 102,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(1),
                "drive_file_id": "d2",
            },
        ],
        slots=[
            {"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"},
            {"day": "Tuesday", "post_id": 102, "image_id": "d2", "theme": "T2", "caption": "C2"},
        ],
    )

    with patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched_cls:
        res = _run_with_db(
            db,
            lambda: client.post(
                "/api/agent/proposals/prop-late-1/approve",
                json={"decisions": [{"post_id": 101, "action": "skip"}]},
            ),
        )

    assert res.status_code == 409
    body = res.json()
    assert body.get("code") == "late_posts"
    assert [item["post_id"] for item in body["posts"]] == [102]
    assert len(db.store["posts"]) == 2  # skip de 101 tampoco se ejecutó a medias
    assert db.store["content_proposals"][0]["status"] == "pending_approval"
    mock_sched_cls.return_value.schedule_post.assert_not_called()


def test_aprobar_propuesta_ya_resuelta_devuelve_409_y_no_programa():
    for resolved_status in ("approved", "rejected"):
        db = _setup_db(
            proposal_status=resolved_status,
            posts=[
                {
                    "id": 101,
                    "instagram_account_id": 7,
                    "status": "scheduled",
                    "scheduled_at": _future(2),
                    "drive_file_id": "d1",
                }
            ],
            slots=[
                {
                    "day": "Wednesday",
                    "post_id": 101,
                    "image_id": "d1",
                    "theme": "T1",
                    "caption": "C1",
                }
            ],
        )
        with patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched_cls:
            res = _run_with_db(db, lambda: client.post("/api/agent/proposals/prop-late-1/approve"))

        assert res.status_code == 409
        mock_sched_cls.return_value.schedule_post.assert_not_called()


# ---------------------------------------------------------------------------
# 2. Decisiones: skip, reschedule, publish_now, omitir todas
# ---------------------------------------------------------------------------


def test_approve_con_decisiones_mixtas_aplica_cada_una():
    new_time = _future(4)
    future_time = _future(5)
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(4),
                "drive_file_id": "d1",
            },
            {
                "id": 102,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(2),
                "drive_file_id": "d2",
            },
            {
                "id": 103,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(1),
                "drive_file_id": "d3",
            },
            {
                "id": 104,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": future_time,
                "drive_file_id": "d4",
            },
        ],
        slots=[
            {
                "day": "Monday",
                "post_id": 101,
                "image_id": "d1",
                "theme": "Omitida",
                "caption": "C1",
            },
            {
                "day": "Tuesday",
                "post_id": 102,
                "image_id": "d2",
                "theme": "Reprog",
                "caption": "C2",
            },
            {
                "day": "Wednesday",
                "post_id": 103,
                "image_id": "d3",
                "theme": "Ahora",
                "caption": "C3",
            },
            {
                "day": "Saturday",
                "post_id": 104,
                "image_id": "d4",
                "theme": "Futura",
                "caption": "C4",
            },
        ],
    )

    with patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched_cls:
        res = _run_with_db(
            db,
            lambda: client.post(
                "/api/agent/proposals/prop-late-1/approve",
                json={
                    "decisions": [
                        {"post_id": 101, "action": "skip"},
                        {"post_id": 102, "action": "reschedule", "scheduled_at": new_time},
                        {"post_id": 103, "action": "publish_now"},
                    ]
                },
            ),
        )

    assert res.status_code == 200
    assert db.store["content_proposals"][0]["status"] == "approved"

    # 101 borrado y su foto liberada en el slot
    remaining_ids = {p["id"] for p in db.store["posts"]}
    assert 101 not in remaining_ids
    slot_0 = db.store["content_proposals"][0]["slots"][0]
    assert slot_0["post_id"] is None
    assert slot_0["image_id"] is None

    # 102 reprogramado a new_time, 103 programado para "ahora", 104 en future_time
    by_id = {p["id"]: p for p in db.store["posts"]}
    assert by_id[102]["status"] == "scheduled"
    assert by_id[103]["status"] == "scheduled"
    assert by_id[104]["status"] == "scheduled"

    scheduled_calls = {
        call.args[0]: call.args[1]
        for call in mock_sched_cls.return_value.schedule_post.call_args_list
    }
    assert set(scheduled_calls.keys()) == {102, 103, 104}
    assert abs((scheduled_calls[102] - datetime.fromisoformat(new_time)).total_seconds()) < 2
    assert scheduled_calls[103] <= datetime.now(timezone.utc) + timedelta(seconds=30)


def test_approve_reschedule_con_fecha_pasada_es_rechazado_sin_aprobar():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(3),
                "drive_file_id": "d1",
            }
        ],
        slots=[{"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"}],
    )

    with patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched_cls:
        res = _run_with_db(
            db,
            lambda: client.post(
                "/api/agent/proposals/prop-late-1/approve",
                json={
                    "decisions": [
                        {"post_id": 101, "action": "reschedule", "scheduled_at": _past(1)}
                    ]
                },
            ),
        )

    assert res.status_code in (409, 422)
    assert db.store["content_proposals"][0]["status"] == "pending_approval"
    mock_sched_cls.return_value.schedule_post.assert_not_called()


def test_omitir_todas_rechaza_propuesta_y_descarta_sesion_editorial():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(3),
                "drive_file_id": "d1",
            },
            {
                "id": 102,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(1),
                "drive_file_id": "d2",
            },
        ],
        slots=[
            {"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"},
            {"day": "Tuesday", "post_id": 102, "image_id": "d2", "theme": "T2", "caption": "C2"},
        ],
    )

    with patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched_cls:
        res = _run_with_db(
            db,
            lambda: client.post(
                "/api/agent/proposals/prop-late-1/approve",
                json={
                    "decisions": [
                        {"post_id": 101, "action": "skip"},
                        {"post_id": 102, "action": "skip"},
                    ]
                },
            ),
        )

    assert res.status_code == 200
    assert db.store["content_proposals"][0]["status"] == "rejected"
    assert db.store["workshop_sessions"][0]["status"] == "discarded"
    assert db.store["posts"] == []
    for slot in db.store["content_proposals"][0]["slots"]:
        assert slot["post_id"] is None
        assert slot["image_id"] is None
    mock_sched_cls.return_value.schedule_post.assert_not_called()


# ---------------------------------------------------------------------------
# 3. Despacho de Studio (`POST /api/workshops/{id}/dispatch`)
# ---------------------------------------------------------------------------


def test_dispatch_calendar_con_publicacion_pasada_devuelve_409_y_mantiene_sesion_lista():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(2),
                "drive_file_id": "d1",
            }
        ],
        slots=[{"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"}],
    )

    with patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched_cls:
        res = _run_with_db(
            db,
            lambda: client.post(
                "/api/workshops/ws-late-1/dispatch",
                json={"dispatch_action": "calendar"},
            ),
        )

    assert res.status_code == 409
    assert res.json().get("code") == "late_posts"
    assert db.store["workshop_sessions"][0]["status"] == "ready"
    assert db.store["content_proposals"][0]["status"] == "pending_approval"
    mock_sched_cls.return_value.schedule_post.assert_not_called()


def test_dispatch_calendar_omitir_todas_descarta_sesion_sin_fallar_por_piezas_vacias():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(2),
                "drive_file_id": "d1",
            }
        ],
        slots=[{"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"}],
    )

    with patch("services.scheduler.post_scheduler.PostScheduler") as mock_sched_cls:
        res = _run_with_db(
            db,
            lambda: client.post(
                "/api/workshops/ws-late-1/dispatch",
                json={
                    "dispatch_action": "calendar",
                    "decisions": [{"post_id": 101, "action": "skip"}],
                },
            ),
        )

    assert res.status_code == 200
    assert db.store["content_proposals"][0]["status"] == "rejected"
    assert db.store["workshop_sessions"][0]["status"] == "discarded"
    mock_sched_cls.return_value.schedule_post.assert_not_called()


# ---------------------------------------------------------------------------
# 4. Omitir un hueco suelto (`skip_slot`) libera foto (AD-12)
# ---------------------------------------------------------------------------


def test_skip_slot_borra_borrador_y_limpia_post_id_e_image_id():
    db = _setup_db(
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _future(2),
                "drive_file_id": "d1",
            }
        ],
        slots=[
            {"day": "Wednesday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"}
        ],
    )

    res = _run_with_db(db, lambda: client.post("/api/agent/proposals/prop-late-1/slots/0/skip"))

    assert res.status_code == 200
    assert db.store["posts"] == []
    slot = db.store["content_proposals"][0]["slots"][0]
    assert slot["post_id"] is None
    assert slot["image_id"] is None


# ---------------------------------------------------------------------------
# 5. Siguiente hueco libre (AD-13)
# ---------------------------------------------------------------------------


def test_suggested_at_excluye_dias_de_la_propuesta_y_ya_sugeridos_y_respeta_fixed_days():
    today = datetime.now(timezone.utc).date()
    # Fijamos dos huecos ocupados en la misma semana/próximos días mediante otros posts de la propuesta y un post ya programado
    day_plus_1 = (datetime.now(timezone.utc) + timedelta(days=1)).replace(
        hour=12, minute=0, second=0, microsecond=0
    )
    day_plus_2 = (datetime.now(timezone.utc) + timedelta(days=2)).replace(
        hour=12, minute=0, second=0, microsecond=0
    )

    db = _setup_db(
        posts=[
            # 2 pasados que necesitan sugerencia
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(4),
                "drive_file_id": "d1",
            },
            {
                "id": 102,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(2),
                "drive_file_id": "d2",
            },
            # 1 futuro de la misma propuesta en day_plus_1
            {
                "id": 103,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": day_plus_1.isoformat(),
                "drive_file_id": "d3",
            },
            # 1 post ya programado en el calendario en day_plus_2
            {
                "id": 999,
                "instagram_account_id": 7,
                "status": "scheduled",
                "scheduled_at": day_plus_2.isoformat(),
                "drive_file_id": "d9",
            },
        ],
        slots=[
            {"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"},
            {"day": "Tuesday", "post_id": 102, "image_id": "d2", "theme": "T2", "caption": "C2"},
            {"day": "Wednesday", "post_id": 103, "image_id": "d3", "theme": "T3", "caption": "C3"},
        ],
    )

    with patch("services.scheduler.post_scheduler.PostScheduler"):
        res = _run_with_db(db, lambda: client.post("/api/agent/proposals/prop-late-1/approve"))
    assert res.status_code == 409
    suggestions = [
        datetime.fromisoformat(str(item["suggested_at"]).replace("Z", "+00:00")).date()
        for item in res.json()["posts"]
    ]
    assert len(suggestions) == 2
    assert len(set(suggestions)) == 2  # no repite el mismo día para dos pasadas
    assert day_plus_1.date() not in suggestions
    assert day_plus_2.date() not in suggestions
    assert all(d >= today for d in suggestions)

    # Ahora en modo fixed solo miércoles y viernes
    db_fixed = _setup_db(
        account_extra={"scheduling_mode": "fixed", "preferred_days": ["Wednesday", "Friday"]},
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _past(3),
                "drive_file_id": "d1",
            }
        ],
        slots=[{"day": "Monday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"}],
    )
    with patch("services.scheduler.post_scheduler.PostScheduler"):
        res_fixed = _run_with_db(
            db_fixed, lambda: client.post("/api/agent/proposals/prop-late-1/approve")
        )
    assert res_fixed.status_code == 409
    fixed_dt = datetime.fromisoformat(
        str(res_fixed.json()["posts"][0]["suggested_at"]).replace("Z", "+00:00")
    )
    assert fixed_dt.weekday() in (2, 4)  # 2=Wednesday, 4=Friday


# ---------------------------------------------------------------------------
# 6. Aislamiento por user_id
# ---------------------------------------------------------------------------


def test_usuario_ajeno_no_puede_aprobar_ni_omitir_propuesta():
    db = _setup_db(
        account_extra={"user_id": "otro-usuario-999"},
        posts=[
            {
                "id": 101,
                "instagram_account_id": 7,
                "status": "draft",
                "scheduled_at": _future(2),
                "drive_file_id": "d1",
            }
        ],
        slots=[
            {"day": "Wednesday", "post_id": 101, "image_id": "d1", "theme": "T1", "caption": "C1"}
        ],
    )
    before = copy.deepcopy(db.store)

    res_approve = _run_with_db(db, lambda: client.post("/api/agent/proposals/prop-late-1/approve"))
    res_skip = _run_with_db(
        db, lambda: client.post("/api/agent/proposals/prop-late-1/slots/0/skip")
    )

    assert res_approve.status_code == 403
    assert res_skip.status_code == 403
    assert db.store == before
