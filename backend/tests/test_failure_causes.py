"""
Tests adversariales de causa del fallo y nombre del paso (AD-11 / specs/studio-shell/spec.md).

Escenarios cubiertos:
- `classify_failure`: cuota (429), tiempo de espera (timeout), 5xx (`ai_unavailable`),
  `WorkshopStepError` con y sin `code` (por defecto `step`), y excepción inesperada
  sin filtrar `str(e)`.
- `_execute`: guarda `metadata.failure.code` y `step_key` en fallos por cuota, falta
  de material y error inesperado.
- `get_hub` + `WorkshopHubItem`: expone `step_key` y `failure_code`, conserva
  `substep_progress` y `summary`, trata un fallo antiguo sin `code` como `unexpected`
  y mantiene aislamiento por `account_id`.
- Reglas AD-11 en los mensajes de `WorkshopStepError`: sin "Hermes", sin "Billy",
  sin empezar por "Error", sin primera persona y sin "reintenta".
"""

import ast
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from google.genai import errors

from models.schemas import WorkshopHubItem, WorkshopType
from services.hermes.workshops import base_workshop, workshop_service
from services.hermes.workshops.base_workshop import WorkshopStepError
from services.hermes.workshops.workshop_service import get_hub, start_session
from tests.fake_supabase import FakeSupabase, _Query

WORKSHOPS_DIR = Path(__file__).resolve().parent.parent / "services" / "hermes" / "workshops"
FIRST_PERSON_RE = re.compile(
    r"\b(he|estoy|tengo|voy|puedo|pude|hice|sé|me|mi|mis|conmigo)\b",
    re.IGNORECASE,
)


class _WorkshopQuery(_Query):
    def eq(self, col, val):
        if "->>" in col:
            return super().eq(col, val)

        def _match(r):
            curr = r.get(col)
            if curr == val:
                return True
            if not isinstance(curr, bool) and not isinstance(val, bool):
                return str(curr) == str(val)
            return False

        self.filters.append(_match)
        return self

    def neq(self, col, val):
        def _match(r):
            curr = r.get(col)
            if curr == val:
                return False
            if not isinstance(curr, bool) and not isinstance(val, bool):
                return str(curr) != str(val)
            return True

        self.filters.append(_match)
        return self


class _WorkshopFakeSupabase(FakeSupabase):
    def table(self, name: str) -> _WorkshopQuery:
        return _WorkshopQuery(self.store, name)


def _init_db(
    account_id: int = 1,
    sessions: Optional[List[Dict[str, Any]]] = None,
) -> _WorkshopFakeSupabase:
    return _WorkshopFakeSupabase(
        {
            "instagram_accounts": [
                {
                    "id": account_id,
                    "username": "sociallab_test",
                    "sector": "Marketing Digital",
                    "target_audience": "Emprendedores",
                    "default_language": "es",
                    "timezone": "Europe/Madrid",
                    "banned_phrases": [],
                    "studio_autorun": {},
                }
            ],
            "workshop_sessions": sessions or [],
            "workshop_substeps": [],
            "workshop_review_comments": [],
            "content_proposals": [],
            "posts": [],
            "account_performance_insights": [],
            "account_brand_rules": [],
            "agent_decisions": [],
        }
    )


def _get_classify_failure():
    fn = getattr(workshop_service, "classify_failure", None) or getattr(
        base_workshop, "classify_failure", None
    )
    assert callable(fn), "classify_failure debe existir en workshop_service o base_workshop"
    return fn


def _render_str_ast(node: ast.AST) -> Optional[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts: List[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            elif isinstance(value, ast.FormattedValue):
                parts.append("X")
        return "".join(parts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _render_str_ast(node.left)
        right = _render_str_ast(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _collect_workshop_error_messages() -> List[Tuple[str, str]]:
    collected: List[Tuple[str, str]] = []
    for py_file in sorted(WORKSHOPS_DIR.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "WorkshopStepError"
            ):
                arg = (
                    node.args[0]
                    if node.args
                    else next(
                        (kw.value for kw in node.keywords if kw.arg in ("message", "msg")),
                        None,
                    )
                )
                if arg is not None:
                    rendered = _render_str_ast(arg)
                    if rendered is not None:
                        collected.append((f"{py_file.name}:{node.lineno}", rendered))

            if (
                py_file.name == "editorial_workshop.py"
                and isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "_SESSION_ERRORS" for t in node.targets)
                and isinstance(node.value, ast.Dict)
            ):
                for val in node.value.values:
                    rendered = _render_str_ast(val)
                    if rendered is not None:
                        collected.append((f"{py_file.name}:{val.lineno}", rendered))
                    elif isinstance(val, ast.Tuple):
                        for elem in val.elts:
                            sub = _render_str_ast(elem)
                            if sub is not None and " " in sub:
                                collected.append((f"{py_file.name}:{val.lineno}", sub))

            if (
                py_file.name == "editorial_workshop.py"
                and isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef)
                and node.name == "_session_error"
            ):
                for inner in ast.walk(node):
                    if isinstance(inner, ast.Return) and inner.value is not None:
                        rendered = _render_str_ast(inner.value)
                        if rendered is not None:
                            collected.append((f"{py_file.name}:{inner.lineno}", rendered))
    return collected


class TestClassifyFailure:
    """Scenario: clasificación por tipo de excepción (AD-11)."""

    def test_quota_429_classified_as_quota(self):
        classify_failure = _get_classify_failure()
        exc = errors.ClientError(code=429, response_json={}, response=MagicMock())
        code, message = classify_failure(exc)
        assert code == "quota"
        assert message == "Gemini no tiene cuota disponible ahora."

    def test_timeout_classified_as_timeout(self):
        classify_failure = _get_classify_failure()
        for exc in (httpx.ReadTimeout("read timed out"), httpx.TimeoutException("timeout")):
            code, message = classify_failure(exc)
            assert code == "timeout"
            assert message == "Gemini ha tardado demasiado en responder."

    def test_server_error_5xx_classified_as_ai_unavailable(self):
        classify_failure = _get_classify_failure()
        exc = errors.ServerError(code=503, response_json={}, response=MagicMock())
        code, message = classify_failure(exc)
        assert code == "ai_unavailable"
        assert message == "Gemini no está disponible ahora."

    def test_workshop_step_error_with_explicit_code(self):
        classify_failure = _get_classify_failure()
        cases = [
            ("unreadable", "La respuesta no traía ángulos legibles."),
            ("missing_input", "No hay fotos nuevas en la carpeta de Drive."),
            ("drive_disconnected", "Drive está desconectado."),
        ]
        for expected_code, expected_msg in cases:
            err = WorkshopStepError(expected_msg, code=expected_code)
            assert err.code == expected_code
            code, message = classify_failure(err)
            assert code == expected_code
            assert message == expected_msg

    def test_workshop_step_error_without_code_defaults_to_step(self):
        classify_failure = _get_classify_failure()
        err = WorkshopStepError("Ese slot no existe en el plan.")
        assert getattr(err, "code", None) == "step"
        code, message = classify_failure(err)
        assert code == "step"
        assert message == "Ese slot no existe en el plan."

    def test_unexpected_exception_never_leaks_str_e(self):
        classify_failure = _get_classify_failure()
        runtime_err = RuntimeError("psycopg2.OperationalError: password=super_secret_123")
        code, message = classify_failure(runtime_err)
        assert code == "unexpected"
        assert message == "Ha fallado algo que no esperaba."
        assert "super_secret_123" not in message
        assert "psycopg2" not in message

        client_400 = errors.ClientError(
            code=400,
            response_json={"detail": "internal_api_key_xyz"},
            response=MagicMock(),
        )
        code_400, msg_400 = classify_failure(client_400)
        assert code_400 == "unexpected"
        assert msg_400 == "Ha fallado algo que no esperaba."
        assert "internal_api_key_xyz" not in msg_400


class TestExecuteSavesFailureCode:
    """Scenario: _execute guarda metadata.failure.code y step_key al fallar."""

    @pytest.mark.asyncio
    async def test_execute_saves_quota_code_in_metadata_failure(self):
        db = _init_db(1)
        with (
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch("services.hermes.workshops.workshop_service._notify_telegram", new=AsyncMock()),
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_performance_insights",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_algorithm_directives",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_brand_rules", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.generate_story",
                side_effect=errors.ClientError(code=429, response_json={}, response=MagicMock()),
            ),
        ):
            session = await start_session(
                1, WorkshopType.DAILY_STORIES.value, {"topic": "Lanzamiento"}
            )

        assert session["status"] == "failed"
        failure = session["metadata"]["failure"]
        assert failure["code"] == "quota"
        assert failure["step_key"] == "story"
        assert failure["message"] == "Gemini no tiene cuota disponible ahora."

    @pytest.mark.asyncio
    async def test_execute_saves_missing_input_code_in_metadata_failure(self):
        db = _init_db(1)
        with (
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch("services.hermes.workshops.workshop_service._notify_telegram", new=AsyncMock()),
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_performance_insights",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_algorithm_directives",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_brand_rules", return_value=[]
            ),
        ):
            session = await start_session(1, WorkshopType.DAILY_STORIES.value, {"topic": ""})

        assert session["status"] == "failed"
        failure = session["metadata"]["failure"]
        assert failure["code"] == "missing_input"
        assert failure["step_key"] == "story"

    @pytest.mark.asyncio
    async def test_execute_unexpected_exception_saves_unexpected_code_and_hides_internal_error(
        self,
    ):
        db = _init_db(1)
        with (
            patch(
                "services.hermes.workshops.workshop_service.get_supabase_admin_client",
                return_value=db,
            ),
            patch("services.hermes.workshops.workshop_service._notify_telegram", new=AsyncMock()),
            patch(
                "services.hermes.workshops.stories_workshop.get_supabase_admin_client",
                return_value=db,
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_performance_insights",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_algorithm_directives",
                return_value=[],
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_active_brand_rules", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.get_reference_examples", return_value=[]
            ),
            patch(
                "services.hermes.workshops.stories_workshop.generate_story",
                side_effect=RuntimeError("SECRET_DB_TRACE_999"),
            ),
        ):
            session = await start_session(
                1, WorkshopType.DAILY_STORIES.value, {"topic": "Lanzamiento"}
            )

        assert session["status"] == "failed"
        failure = session["metadata"]["failure"]
        assert failure["code"] == "unexpected"
        assert failure["message"] == "Ha fallado algo que no esperaba."
        assert "SECRET_DB_TRACE_999" not in json.dumps(session)


class TestGetHubFailureAndStepKey:
    """Scenario: get_hub y WorkshopHubItem exponen step_key y failure_code."""

    def test_get_hub_working_exposes_step_key_and_keeps_substep_progress(self):
        db = _init_db(
            1,
            sessions=[
                {
                    "id": "sess-working",
                    "account_id": 1,
                    "workshop_type": WorkshopType.RAPID_REACTION.value,
                    "status": "running",
                    "stage": "fabrication",
                    "metadata": {"progress": {"step_key": "angles", "position": 2, "total": 5}},
                    "updated_at": "2026-11-17T10:00:00Z",
                }
            ],
        )
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            items = get_hub(1)

        item = next(i for i in items if i["workshop_type"] == WorkshopType.RAPID_REACTION.value)
        assert item["state"] == "working"
        assert item["step_key"] == "angles"
        assert item["failure_code"] is None
        assert item["substep_progress"] == "paso 2 de 5"

        parsed = WorkshopHubItem(**item)
        assert parsed.step_key == "angles"
        assert parsed.failure_code is None

    def test_get_hub_failed_exposes_step_key_and_failure_code_and_keeps_summary(self):
        db = _init_db(
            1,
            sessions=[
                {
                    "id": "sess-failed",
                    "account_id": 1,
                    "workshop_type": WorkshopType.EDITORIAL_PLANNER.value,
                    "status": "failed",
                    "stage": "fabrication",
                    "metadata": {
                        "failure": {
                            "step_key": "plan",
                            "position": 2,
                            "total": 5,
                            "code": "quota",
                            "message": "Gemini no tiene cuota disponible ahora.",
                        }
                    },
                    "updated_at": "2026-11-17T10:00:00Z",
                }
            ],
        )
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            items = get_hub(1)

        item = next(i for i in items if i["workshop_type"] == WorkshopType.EDITORIAL_PLANNER.value)
        assert item["state"] == "failed"
        assert item["step_key"] == "plan"
        assert item["failure_code"] == "quota"
        assert item["summary"] == "Gemini no tiene cuota disponible ahora."

        parsed = WorkshopHubItem(**item)
        assert parsed.step_key == "plan"
        assert parsed.failure_code == "quota"

    def test_get_hub_legacy_failure_without_code_treated_as_unexpected(self):
        db = _init_db(
            1,
            sessions=[
                {
                    "id": "sess-legacy-failed",
                    "account_id": 1,
                    "workshop_type": WorkshopType.EDITORIAL_PLANNER.value,
                    "status": "failed",
                    "stage": "fabrication",
                    "metadata": {
                        "failure": {
                            "step_key": "plan",
                            "position": 2,
                            "total": 5,
                            "message": "Hermes no devolvió un plan legible; reintenta",
                        }
                    },
                    "updated_at": "2026-11-10T10:00:00Z",
                }
            ],
        )
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            items = get_hub(1)

        item = next(i for i in items if i["workshop_type"] == WorkshopType.EDITORIAL_PLANNER.value)
        assert item["state"] == "failed"
        assert item["step_key"] == "plan"
        assert item["failure_code"] == "unexpected"

    def test_get_hub_account_isolation(self):
        db = _init_db(
            1,
            sessions=[
                {
                    "id": "sess-other-account",
                    "account_id": 2,
                    "workshop_type": WorkshopType.EDITORIAL_PLANNER.value,
                    "status": "failed",
                    "stage": "fabrication",
                    "metadata": {
                        "failure": {
                            "step_key": "plan",
                            "position": 2,
                            "total": 5,
                            "code": "quota",
                            "message": "Gemini no tiene cuota disponible ahora.",
                        }
                    },
                    "updated_at": "2026-11-17T10:00:00Z",
                }
            ],
        )
        with patch(
            "services.hermes.workshops.workshop_service.get_supabase_admin_client", return_value=db
        ):
            items = get_hub(1)

        for item in items:
            assert item["state"] == "idle"
            assert item["step_key"] is None
            assert item["failure_code"] is None


class TestWorkshopStepErrorMessages:
    """Scenario: mensajes de fallo sin Hermes, sin Error, sin 1.a persona y sin reintenta."""

    def test_all_workshop_step_error_messages_follow_ad11_rules(self):
        messages = _collect_workshop_error_messages()
        assert len(messages) >= 25, f"Se esperaban >=25 mensajes, encontrados {len(messages)}"

        violations: List[str] = []
        for location, msg in messages:
            lowered = msg.lower()
            if "hermes" in lowered:
                violations.append(f"{location}: contiene 'Hermes' -> {msg!r}")
            if "billy" in lowered:
                violations.append(f"{location}: contiene 'Billy' -> {msg!r}")
            if msg.strip().lower().startswith("error"):
                violations.append(f"{location}: empieza por 'Error' -> {msg!r}")
            match = FIRST_PERSON_RE.search(msg)
            if match:
                violations.append(f"{location}: usa primera persona ({match.group(0)}) -> {msg!r}")
            if "reintenta" in lowered:
                violations.append(f"{location}: contiene 'reintenta' -> {msg!r}")

        assert not violations, "Mensajes de WorkshopStepError incumplen AD-11:\n" + "\n".join(
            violations
        )
