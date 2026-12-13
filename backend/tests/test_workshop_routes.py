"""
Tests para las rutas de Hermes Studio (FastAPI APIRouter en workshop_routes.py):
- Verificación de propiedad (404 si la cuenta/sesión no existe, 403 si pertenece a otro usuario)
- Códigos HTTP 202 (operaciones asíncronas: continue, substeps run)
- Códigos HTTP 409 (conflictos de estado: sesión running, no en review, doble despacho, fuera de puerta)
- Códigos HTTP 422 (validación de payload, cola solo para reciclaje, media requerida para calendar)
- Comentarios de revisión crean regla asociada al taller (workshop_type) y soportan regeneración
- Despacho crea posts asociados al user_id del usuario autenticado
"""

from datetime import datetime, timezone
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from models.schemas import User, WorkshopType
from routes import workshop_routes
from services.hermes.workshops import destination_service as dest
from services.hermes.workshops import workshop_service as ws
from tests.conftest import USER_ID
from tests.test_workshops import WorkshopFakeSupabase, _WorkshopQuery, _init_db

CURRENT_USER = User(id=USER_ID, email="user1@example.com")
OTHER_USER = User(id="user-2", email="user2@example.com")


class _RouteWorkshopQuery(_WorkshopQuery):
    def execute(self):
        if self.op in ("insert", "upsert") and self.table == "workshop_sessions":
            if isinstance(self.payload, dict) and "id" not in self.payload:
                self.payload["id"] = str(uuid4())
        return super().execute()


class RouteTestFakeSupabase(WorkshopFakeSupabase):
    def table(self, name: str) -> _RouteWorkshopQuery:
        return _RouteWorkshopQuery(self.store, name)


@pytest.fixture
def db():
    base = _init_db(1)
    fake = RouteTestFakeSupabase(base.store)
    fake.store["instagram_accounts"][0].update(
        {
            "user_id": CURRENT_USER.id,
            "primary_timezone": "Europe/Madrid",
            "studio_autorun": {"daily_stories": True},
        }
    )
    # Cuenta 2 de otro usuario para probar 403
    fake.store["instagram_accounts"].append(
        {
            "id": 2,
            "user_id": OTHER_USER.id,
            "username": "other_account",
            "sector": "Tech",
            "target_audience": "Devs",
            "default_language": "es",
            "timezone": "Europe/Madrid",
            "studio_autorun": {},
        }
    )

    with (
        patch.object(workshop_routes, "admin_supabase", fake),
        patch.object(workshop_routes, "get_supabase_admin_client", return_value=fake),
        patch.object(ws, "get_supabase_admin_client", return_value=fake),
        patch.object(dest, "get_supabase_admin_client", return_value=fake),
    ):
        yield fake


def _create_db_session(
    db: RouteTestFakeSupabase,
    workshop_type: str = "daily_stories",
    status: str = "paused",
    stage: str = "fabrication",
    account_id: int = 1,
    payloads: Optional[Dict[str, Any]] = None,
    trigger: str = "manual",
    queue_position: Optional[int] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> str:
    session = ws.create_session(
        account_id, workshop_type, {"topic": "Tema test"}, trigger=trigger, metadata=metadata
    )
    session_id = str(session["id"])
    payloads = payloads or {}
    for substep in db.store["workshop_substeps"]:
        if str(substep["session_id"]) == session_id:
            substep.update(status="done", payload=payloads.get(substep["step_key"], {}))
    rec = next(s for s in db.store["workshop_sessions"] if str(s["id"]) == session_id)
    rec.update(status=status, stage=stage, queue_position=queue_position)
    return session_id


# ==============================================================================
# 1. VERIFICACIÓN DE PROPIEDAD: 404 Y 403
# ==============================================================================


class TestOwnershipGuards:
    def test_list_workshops_404_account_not_found(self, client, db):
        res = client.get("/api/workshops?account_id=999")
        assert res.status_code == 404
        assert "Cuenta no encontrada" in res.json()["detail"]

    def test_list_workshops_403_forbidden(self, client, db):
        res = client.get("/api/workshops?account_id=2")
        assert res.status_code == 403
        assert "No tienes acceso a esta cuenta" in res.json()["detail"]

    def test_get_session_404_not_found(self, client, db):
        res = client.get("/api/workshops/non-existent-uuid")
        assert res.status_code == 404
        assert "Sesión de taller no encontrada" in res.json()["detail"]

    def test_get_session_403_forbidden(self, client, db):
        session_id = _create_db_session(db, account_id=2)
        res = client.get(f"/api/workshops/{session_id}")
        assert res.status_code == 403
        assert "No tienes acceso a esta sesión" in res.json()["detail"]

    def test_start_workshop_403_forbidden(self, client, db):
        res = client.post(
            "/api/workshops/start",
            json={
                "account_id": 2,
                "workshop_type": "daily_stories",
                "input": {"topic": "Test"},
            },
        )
        assert res.status_code == 403

    def test_continue_workshop_403_forbidden(self, client, db):
        session_id = _create_db_session(db, account_id=2)
        res = client.post(f"/api/workshops/{session_id}/continue", json={"payload": {}})
        assert res.status_code == 403

    def test_run_substep_403_forbidden(self, client, db):
        session_id = _create_db_session(db, account_id=2)
        res = client.post(f"/api/workshops/{session_id}/substeps/story/run", json={})
        assert res.status_code == 403

    def test_review_comment_403_forbidden(self, client, db):
        session_id = _create_db_session(db, account_id=2, status="review", stage="review")
        res = client.post(
            f"/api/workshops/{session_id}/review/comments",
            json={
                "piece_ref": "story",
                "body": "Buen gancho",
            },
        )
        assert res.status_code == 403

    def test_dispatch_403_forbidden(self, client, db):
        session_id = _create_db_session(db, account_id=2, status="ready", stage="destination")
        res = client.post(
            f"/api/workshops/{session_id}/dispatch", json={"dispatch_action": "save_draft"}
        )
        assert res.status_code == 403

    def test_discard_403_forbidden(self, client, db):
        session_id = _create_db_session(db, account_id=2)
        res = client.post(f"/api/workshops/{session_id}/discard")
        assert res.status_code == 403

    def test_chain_403_forbidden(self, client, db):
        session_id = _create_db_session(
            db, workshop_type="radar_intelligence", account_id=2, status="dispatched"
        )
        res = client.post(f"/api/workshops/{session_id}/chain-to/rapid_reaction")
        assert res.status_code == 403

    def test_get_queue_404_account_not_found(self, client, db):
        res = client.get("/api/workshops/queue/999")
        assert res.status_code == 404
        assert "Cuenta no encontrada" in res.json()["detail"]

    def test_get_queue_403_forbidden(self, client, db):
        res = client.get("/api/workshops/queue/2")
        assert res.status_code == 403
        assert "No tienes acceso a esta cuenta" in res.json()["detail"]


# ==============================================================================
# 2. CÓDIGOS HTTP 202 ACCEPTED (OPERACIONES ASÍNCRONAS EN BACKGROUND)
# ==============================================================================


class TestAcceptedAsyncOperations:
    def test_continue_workshop_returns_202(self, client, db):
        session_id = _create_db_session(db, status="paused", stage="fabrication")
        # El subpaso en la puerta queda en status="review"
        next(s for s in db.store["workshop_substeps"] if str(s["session_id"]) == session_id).update(
            status="review"
        )

        with patch.object(workshop_routes, "run_line", new_callable=AsyncMock) as mock_run:
            res = client.post(
                f"/api/workshops/{session_id}/continue", json={"payload": {"choice": "A"}}
            )

        assert res.status_code == 202
        data = res.json()
        assert data["id"] == session_id
        assert data["status"] == "running"
        mock_run.assert_called_once_with(session_id)

    def test_run_substep_returns_202(self, client, db):
        session_id = _create_db_session(db, status="paused", stage="fabrication")

        with patch.object(workshop_routes, "execute_substep", new_callable=AsyncMock) as mock_exec:
            res = client.post(
                f"/api/workshops/{session_id}/substeps/story/run",
                json={"custom_instructions": "Hacer más dinámico", "slot_index": None},
            )

        assert res.status_code == 202
        assert res.json()["status"] == "running"
        mock_exec.assert_called_once_with(
            session_id, "story", slot_index=None, custom_instructions="Hacer más dinámico"
        )


# ==============================================================================
# 3. CÓDIGOS HTTP 409 CONFLICT (ESTADOS INCOMPATIBLES)
# ==============================================================================


class TestConflictStatusErrors:
    def test_continue_when_not_paused_returns_409(self, client, db):
        session_id = _create_db_session(db, status="ready", stage="destination")
        res = client.post(f"/api/workshops/{session_id}/continue", json={"payload": {}})
        assert res.status_code == 409
        assert "esperando en una puerta" in res.json()["detail"]

    def test_run_substep_when_session_running_returns_409(self, client, db):
        session_id = _create_db_session(db, status="running", stage="fabrication")
        res = client.post(f"/api/workshops/{session_id}/substeps/story/run", json={})
        assert res.status_code == 409
        assert "La línea está trabajando" in res.json()["detail"]

    def test_review_comment_when_not_in_review_returns_409(self, client, db):
        session_id = _create_db_session(db, status="paused", stage="fabrication")
        res = client.post(
            f"/api/workshops/{session_id}/review/comments",
            json={
                "piece_ref": "story",
                "body": "Cambiar el cierre",
            },
        )
        assert res.status_code == 409
        assert "no está en la Sala de revisión" in res.json()["detail"]

    def test_double_dispatch_returns_409(self, client, db):
        payloads = {
            "story": {"story": {"frames": [{"index": 1, "text": "Hola", "sticker": "poll"}]}}
        }
        session_id = _create_db_session(db, status="ready", stage="destination", payloads=payloads)

        # Primer despacho
        res1 = client.post(
            f"/api/workshops/{session_id}/dispatch", json={"dispatch_action": "save_draft"}
        )
        assert res1.status_code == 200

        # Segundo despacho
        res2 = client.post(
            f"/api/workshops/{session_id}/dispatch", json={"dispatch_action": "save_draft"}
        )
        assert res2.status_code == 409
        assert "ya se envió a su destino" in res2.json()["detail"]

    def test_dispatch_when_in_review_without_approval_returns_409(self, client, db):
        session_id = _create_db_session(db, status="review", stage="review")
        res = client.post(
            f"/api/workshops/{session_id}/dispatch", json={"dispatch_action": "save_draft"}
        )
        assert res.status_code == 409
        assert "Aprueba" in res.json()["detail"]

    def test_chain_when_source_session_unfinished_returns_409(self, client, db):
        session_id = _create_db_session(
            db, workshop_type="radar_intelligence", status="paused", stage="fabrication"
        )
        res = client.post(f"/api/workshops/{session_id}/chain-to/rapid_reaction")
        assert res.status_code == 409
        assert "aún no ha terminado" in res.json()["detail"]

    def test_discard_already_dispatched_session_returns_409(self, client, db):
        session_id = _create_db_session(db, status="dispatched", stage="destination")
        res = client.post(f"/api/workshops/{session_id}/discard")
        assert res.status_code == 409
        assert "ya se envió a su destino" in res.json()["detail"]


# ==============================================================================
# 4. CÓDIGOS HTTP 422 UNPROCESSABLE ENTITY
# ==============================================================================


class TestUnprocessableEntityErrors:
    def test_patch_queue_for_non_repurposing_returns_422(self, client, db):
        session_id = _create_db_session(db, workshop_type="daily_stories")
        res = client.patch(f"/api/workshops/queue/{session_id}", json={"position": 1})
        assert res.status_code == 422
        assert "solo aplica al taller de Reciclaje" in res.json()["detail"]

    def test_patch_queue_for_non_queue_trigger_returns_422(self, client, db):
        session_id = _create_db_session(db, workshop_type="repurposing_evergreen", trigger="manual")
        res = client.patch(f"/api/workshops/queue/{session_id}", json={"position": 1})
        assert res.status_code == 422
        assert "solo aplica al taller de Reciclaje" in res.json()["detail"]

    def test_chain_target_not_in_matrix_returns_422(self, client, db):
        session_id = _create_db_session(db, workshop_type="daily_stories", status="ready")
        res = client.post(f"/api/workshops/{session_id}/chain-to/rapid_reaction")
        assert res.status_code == 422
        assert "no se pueden encadenar" in res.json()["detail"]

    def test_review_comment_invalid_piece_ref_returns_422(self, client, db):
        session_id = _create_db_session(
            db, workshop_type="editorial_planner", status="review", stage="review"
        )
        res = client.post(
            f"/api/workshops/{session_id}/review/comments",
            json={
                "piece_ref": "invalid_ref",
                "body": "Comentario",
                "regenerate": True,
            },
        )
        assert res.status_code == 422

    def test_dispatch_calendar_missing_media_returns_422_media_required(self, client, db):
        rapid_piece = {
            "piece": {
                "format": "carousel",
                "caption": "Gancho\nCuerpo",
                "angle": "Explica la noticia",
                "piece": {"slides": [{"index": 1, "role": "cover", "text": "Portada"}]},
            }
        }
        session_id = _create_db_session(
            db,
            workshop_type="rapid_reaction",
            status="ready",
            stage="destination",
            payloads=rapid_piece,
        )
        res = client.post(
            f"/api/workshops/{session_id}/dispatch", json={"dispatch_action": "calendar"}
        )
        assert res.status_code == 422
        data = res.json()
        assert data["code"] == "MEDIA_REQUIRED"
        assert len(data["post_ids"]) == 1

    def test_comment_body_over_1000_chars_returns_422_schema_validation(self, client, db):
        session_id = _create_db_session(db, status="review", stage="review")
        res = client.post(
            f"/api/workshops/{session_id}/review/comments",
            json={
                "piece_ref": "story",
                "body": "x" * 1001,
            },
        )
        assert res.status_code == 422


# ==============================================================================
# 5. COMENTARIOS CREAN REGLA CON TALLER (AD-5) Y SOPORTAN REGENERACIÓN
# ==============================================================================


class TestReviewCommentLearnsRule:
    def test_review_comment_creates_rule_associated_with_workshop_type(self, client, db):
        session_id = _create_db_session(
            db, workshop_type="daily_stories", status="review", stage="review"
        )

        def _mock_append(account_id, edit_type, body, resolution, workshop_type=None):
            rule = {
                "id": 99,
                "account_id": account_id,
                "rule": f"Regla: {body}",
                "rule_type": "tone",
                "source_correction_id": 55,
                "workshop_type": workshop_type,
                "is_active": True,
            }
            db.store["account_brand_rules"].append(rule)
            return {"id": 55}

        with patch.object(ws, "append_correction", side_effect=_mock_append) as mock_append:
            res = client.post(
                f"/api/workshops/{session_id}/review/comments",
                json={
                    "piece_ref": "story",
                    "body": "Usar frases más cortas en Stories",
                    "regenerate": False,
                },
            )

        assert res.status_code == 201
        data = res.json()
        assert data["regenerating"] is False
        assert data["comment"]["body"] == "Usar frases más cortas en Stories"
        assert data["comment"]["rule_id"] == 99
        assert data["comment"]["author_user_id"] == CURRENT_USER.id
        assert data["comment"]["author_name"] == "user1"
        assert data["rule"]["workshop_type"] == "daily_stories"
        assert mock_append.call_args.kwargs["workshop_type"] == "daily_stories"

        stored_rule = next(r for r in db.store["account_brand_rules"] if r["id"] == 99)
        assert stored_rule["workshop_type"] == "daily_stories"

    def test_review_comment_with_regenerate_triggers_background_substep(self, client, db):
        session_id = _create_db_session(
            db,
            workshop_type="daily_stories",
            status="review",
            stage="review",
            payloads={"story": {"story": {"frames": []}}},
        )

        with (
            patch.object(ws, "append_correction", return_value={"id": 10}),
            patch.object(workshop_routes, "execute_substep", new_callable=AsyncMock) as mock_exec,
        ):
            res = client.post(
                f"/api/workshops/{session_id}/review/comments",
                json={
                    "piece_ref": "story",
                    "body": "Añadir un quiz al segundo frame",
                    "regenerate": True,
                },
            )

        assert res.status_code == 201
        assert res.json()["regenerating"] is True
        mock_exec.assert_called_once_with(
            session_id,
            "story",
            slot_index=None,
            custom_instructions="Añadir un quiz al segundo frame",
            refresh_after=True,
        )


# ==============================================================================
# 6. DESPACHO CREA POSTS CON USER_ID Y ACCOUNT_ID
# ==============================================================================


class TestDispatchWithUserId:
    def test_dispatch_save_draft_sets_user_id_and_account_id(self, client, db):
        payload = {
            "piece": {
                "format": "carousel",
                "caption": "Texto del carrusel",
                "angle": "Enfoque técnico",
                "piece": {"slides": [{"index": 1, "role": "cover", "text": "Portada"}]},
            }
        }
        session_id = _create_db_session(
            db,
            workshop_type="rapid_reaction",
            status="ready",
            stage="destination",
            payloads=payload,
        )

        res = client.post(
            f"/api/workshops/{session_id}/dispatch", json={"dispatch_action": "save_draft"}
        )
        assert res.status_code == 200
        data = res.json()
        assert data["dispatched"] is True
        assert data["status"] == "stored"

        post = db.store["posts"][0]
        assert post["user_id"] == CURRENT_USER.id
        assert post["instagram_account_id"] == 1
        assert post["status"] == "draft"
        assert post["content_format"] == "carousel"

    def test_dispatch_publish_now_success(self, client, db):
        payload = {
            "piece": {
                "format": "carousel",
                "caption": "Texto del carrusel",
                "angle": "Enfoque técnico",
                "piece": {"slides": [{"index": 1, "role": "cover", "text": "Portada"}]},
            }
        }
        session_id = _create_db_session(
            db,
            workshop_type="rapid_reaction",
            status="ready",
            stage="destination",
            payloads=payload,
            metadata={"post_ids": [501]},
        )
        db.store.setdefault("posts", []).append(
            {"id": 501, "status": "draft", "media_url": "https://cdn/imagen.jpg"}
        )

        with patch.object(
            dest, "publish_post_now", return_value={"success": True, "instagram_post_id": "ig-123"}
        ) as mock_pub:
            res = client.post(
                f"/api/workshops/{session_id}/dispatch", json={"dispatch_action": "publish_now"}
            )

        assert res.status_code == 200
        data = res.json()
        assert data["dispatched"] is True
        assert data["status"] == "dispatched"
        mock_pub.assert_called_once()


# ==============================================================================
# 7. OPERACIONES GENERALES DEL HUB Y DE LÍNEA
# ==============================================================================


class TestGeneralWorkshopRoutes:
    def test_list_workshops_success(self, client, db):
        res = client.get("/api/workshops?account_id=1")
        assert res.status_code == 200
        items = res.json()
        assert len(items) == 5
        types = {item["workshop_type"] for item in items}
        assert types == {w.value for w in WorkshopType}

    def test_set_autorun_success(self, client, db):
        res = client.patch(
            "/api/workshops/autorun",
            json={
                "account_id": 1,
                "workshop_type": "radar_intelligence",
                "enabled": True,
            },
        )
        assert res.status_code == 200
        assert res.json() == {"workshop_type": "radar_intelligence", "enabled": True}
        acc = db.store["instagram_accounts"][0]
        assert acc["studio_autorun"]["radar_intelligence"] is True

    def test_start_workshop_success(self, client, db):
        with patch.object(workshop_routes, "run_line", new_callable=AsyncMock) as mock_run:
            res = client.post(
                "/api/workshops/start",
                json={
                    "account_id": 1,
                    "workshop_type": "daily_stories",
                    "input": {"topic": "Historias de hoy"},
                },
            )
        assert res.status_code == 201
        session_id = res.json()["id"]
        assert res.json()["workshop_type"] == "daily_stories"
        mock_run.assert_called_once_with(session_id)

    def test_radar_refresh_success(self, client, db):
        with patch.object(workshop_routes, "run_line", new_callable=AsyncMock) as mock_run:
            res = client.post(
                "/api/workshops/radar/refresh",
                json={
                    "account_id": 1,
                },
            )
        assert res.status_code == 200
        assert res.json()["workshop_type"] == "radar_intelligence"
        mock_run.assert_called_once()

    def test_patch_substep_success(self, client, db):
        session_id = _create_db_session(db, status="paused", stage="fabrication")
        res = client.patch(
            f"/api/workshops/{session_id}/substeps/story",
            json={"payload": {"custom": "data"}},
        )
        assert res.status_code == 200
        step = next(
            s
            for s in db.store["workshop_substeps"]
            if str(s["session_id"]) == session_id and s["step_key"] == "story"
        )
        assert step["payload"]["custom"] == "data"
        assert step["payload"]["edited"] is True

    def test_discard_workshop_success(self, client, db):
        session_id = _create_db_session(db, status="paused")
        res = client.post(f"/api/workshops/{session_id}/discard")
        assert res.status_code == 200
        assert res.json() == {"status": "discarded"}

    def test_chain_to_workshop_success(self, client, db):
        radar_payload = {"synthesis": {"directives": [{"title": "Dir 1", "summary": "Resumen 1"}]}}
        session_id = _create_db_session(
            db, workshop_type="radar_intelligence", status="dispatched", payloads=radar_payload
        )
        with patch.object(workshop_routes, "run_line", new_callable=AsyncMock) as mock_run:
            res = client.post(f"/api/workshops/{session_id}/chain-to/rapid_reaction")
        assert res.status_code == 201
        assert res.json()["trigger"] == "chained"
        assert res.json()["status"] == "running"
        mock_run.assert_called_once()

    def test_chain_editorial_to_stories_success(self, client, db):
        db.store["posts"].append(
            {
                "id": 10,
                "instagram_account_id": 1,
                "user_id": CURRENT_USER.id,
                "content": "Post 1\nLínea 2",
                "content_format": "post",
            }
        )
        session_id = _create_db_session(
            db,
            workshop_type="editorial_planner",
            status="ready",
            stage="destination",
            payloads={"produce": {"post_ids": [10]}},
        )
        before = dict(next(s for s in db.store["workshop_sessions"] if str(s["id"]) == session_id))
        with patch.object(workshop_routes, "run_line", new_callable=AsyncMock) as mock_run:
            res = client.post(f"/api/workshops/{session_id}/chain-to/daily_stories?index=0")

        assert res.status_code == 201
        data = res.json()
        assert data["workshop_type"] == "daily_stories"
        assert data["input"]["source_post_id"] == 10
        assert data["input"]["topic"] == "Amplifica el post: Post 1"
        assert (
            next(s for s in db.store["workshop_sessions"] if str(s["id"]) == session_id) == before
        )
        mock_run.assert_called_once()

    def test_chain_editorial_to_repurposing_success(self, client, db):
        db.store["posts"].append(
            {
                "id": 20,
                "instagram_account_id": 1,
                "user_id": CURRENT_USER.id,
                "content": "Post 2\nLínea 2",
                "post_type": "CAROUSEL_ALBUM",
            }
        )
        session_id = _create_db_session(
            db,
            workshop_type="editorial_planner",
            status="ready",
            stage="destination",
            payloads={"produce": {"post_ids": [20]}},
        )
        before = dict(next(s for s in db.store["workshop_sessions"] if str(s["id"]) == session_id))
        with patch.object(workshop_routes, "run_line", new_callable=AsyncMock) as mock_run:
            res = client.post(f"/api/workshops/{session_id}/chain-to/repurposing_evergreen?index=0")

        assert res.status_code == 201
        data = res.json()
        assert data["workshop_type"] == "repurposing_evergreen"
        assert data["input"]["source_post_id"] == 20
        assert data["input"]["original_post_type"] == "carousel"
        assert (
            next(s for s in db.store["workshop_sessions"] if str(s["id"]) == session_id) == before
        )
        mock_run.assert_called_once()

    def test_get_queue_order_and_capped_at_five(self, client, db):
        # Insertar 7 candidatos desordenados
        positions = [3, 1, 5, 2, 4, 7, 6]
        for pos in positions:
            _create_db_session(
                db,
                workshop_type="repurposing_evergreen",
                status="queued",
                stage="input",
                account_id=1,
                trigger="queue",
                queue_position=pos,
            )

        res = client.get("/api/workshops/queue/1")
        assert res.status_code == 200
        items = res.json()
        assert len(items) == 5
        assert [item["queue_position"] for item in items] == [1, 2, 3, 4, 5]
        for item in items:
            assert item["status"] == "queued"
            assert "input" in item
            assert "id" in item

    def test_get_queue_is_read_only_and_does_not_mutate_db(self, client, db):
        for _ in range(3):
            _create_db_session(
                db,
                workshop_type="repurposing_evergreen",
                status="queued",
                stage="input",
                account_id=1,
                trigger="queue",
                queue_position=None,
            )

        sessions_before = [dict(s) for s in db.store["workshop_sessions"]]

        res = client.get("/api/workshops/queue/1")
        assert res.status_code == 200
        items = res.json()
        assert len(items) == 3
        assert [item["queue_position"] for item in items] == [1, 2, 3]

        sessions_after = [dict(s) for s in db.store["workshop_sessions"]]
        assert sessions_after == sessions_before

    def test_activate_workshop_rule_success(self, client, db):
        db.store["account_brand_rules"] = [
            {
                "id": 105,
                "account_id": 1,
                "rule_type": "tone",
                "rule_text": "Tono cercano",
                "is_active": False,
            }
        ]
        res = client.post("/api/workshops/rules/105/activate")
        assert res.status_code == 200
        rule = next(r for r in db.store["account_brand_rules"] if r["id"] == 105)
        assert rule["is_active"] is True
