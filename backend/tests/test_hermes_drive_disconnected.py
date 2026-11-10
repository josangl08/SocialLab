"""Tests para el manejo de Google Drive desconectado en Hermes y el taller Editorial.

Spec: openspec/changes/hermes-drive-error-claro/specs/workshop-drive-errors/spec.md
Design: openspec/changes/hermes-drive-error-claro/design.md
Tasks: openspec/changes/hermes-drive-error-claro/tasks.md
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import services.hermes.tool_bridge as tool_bridge_module
from services.hermes.tool_bridge import ToolBridge
from services.drive_oauth_service import DriveOAuthService
from services.hermes.orchestrator import (
    run_session,
    HermesSessionResult,
)
from services.hermes.workshops.editorial_workshop import (
    EditorialWorkshop,
    _SESSION_ERRORS,
)
from services.hermes.workshops.base_workshop import (
    WorkshopContext,
    WorkshopStepError,
)
from tests.fake_supabase import FakeSupabase


class MockTool:
    def __init__(self, name, description="tool", input_schema=None, output_schema=None):
        self.name = name
        self.description = description
        self.input_schema = input_schema or {"properties": {}}
        self.output_schema = output_schema


class MockFunctionCall:
    def __init__(self, name, args):
        self.name = name
        self.args = args


class MockPart:
    def __init__(self, text=None, function_call=None):
        self.text = text
        self.function_call = function_call


class MockContent:
    def __init__(self, parts):
        self.parts = parts


class MockCandidate:
    def __init__(self, content):
        self.content = content


class MockResponse:
    def __init__(self, text=None, function_call=None):
        self.text = text
        part = MockPart(text=text, function_call=function_call)
        content = MockContent(parts=[part])
        self.candidates = [MockCandidate(content=content)]


# ──────────────────────────────────────────────────────────────────────────────
# 1. ToolBridge: Comprobación de credenciales de Drive
# ──────────────────────────────────────────────────────────────────────────────

def test_bridge_defines_drive_disconnected_error_constant():
    """El módulo tool_bridge debe definir la constante DRIVE_DISCONNECTED_ERROR = 'drive_disconnected'."""
    assert getattr(tool_bridge_module, "DRIVE_DISCONNECTED_ERROR", None) == "drive_disconnected"


@pytest.mark.asyncio
async def test_bridge_returns_drive_disconnected_when_credentials_none(monkeypatch):
    """El bridge devuelve drive_disconnected si get_credentials da None y no llama al servidor MCP."""
    tool_drive = MockTool(
        name="drive_list_files",
        description="Lista archivos de Drive",
        input_schema={"properties": {"folder_id": {"type": "string"}}},
    )
    mock_server = MagicMock()
    mock_server.list_tools = AsyncMock(return_value=[tool_drive])
    mock_server.call_tool = AsyncMock()

    bridge = ToolBridge(mcp_servers=[mock_server])
    monkeypatch.setattr(bridge, "_get_drive_scope", lambda acc_id: ("user-123", "folder-123"))
    await bridge.discover_tools()

    with patch.object(DriveOAuthService, "get_credentials", return_value=None) as mock_creds:
        result = await bridge.dispatch("drive_list_files", {}, account_id=7)

        # 1. Devuelve el error estructurado drive_disconnected
        assert result == {"error": "drive_disconnected"}
        # 2. Comprobó las credenciales del usuario de la cuenta
        mock_creds.assert_called_once_with("user-123")
        # 3. Nunca llamó a la herramienta del servidor MCP
        mock_server.call_tool.assert_not_called()


@pytest.mark.asyncio
async def test_bridge_returns_drive_disconnected_for_any_drive_tool(monkeypatch):
    """Cualquier herramienta drive_* aborta tempranamente sin llamar a MCP si Drive está desconectado."""
    tool_search = MockTool(
        name="drive_search_files",
        description="Busca archivos",
        input_schema={"properties": {"query": {"type": "string"}}},
    )
    mock_server = MagicMock()
    mock_server.list_tools = AsyncMock(return_value=[tool_search])
    mock_server.call_tool = AsyncMock()

    bridge = ToolBridge(mcp_servers=[mock_server])
    monkeypatch.setattr(bridge, "_get_drive_scope", lambda acc_id: ("user-999", "folder-999"))
    await bridge.discover_tools()

    with patch.object(DriveOAuthService, "get_credentials", return_value=None):
        result = await bridge.dispatch("drive_search_files", {"query": "test"}, account_id=7)

        assert result == {"error": "drive_disconnected"}
        mock_server.call_tool.assert_not_called()


@pytest.mark.asyncio
async def test_bridge_calls_tool_when_credentials_valid(monkeypatch):
    """Bridge con credenciales válidas llama a la herramienta como hasta ahora."""
    tool_drive = MockTool(
        name="drive_list_files",
        description="Lista archivos",
        input_schema={"properties": {"folder_id": {"type": "string"}}},
    )
    mock_server = MagicMock()
    mock_server.list_tools = AsyncMock(return_value=[tool_drive])
    expected_files = [{"id": "file-101", "name": "imagen.jpg"}]
    mock_server.call_tool = AsyncMock(return_value=expected_files)

    bridge = ToolBridge(mcp_servers=[mock_server])
    monkeypatch.setattr(bridge, "_get_drive_scope", lambda acc_id: ("user-123", "folder-123"))
    await bridge.discover_tools()

    fake_credentials = MagicMock()
    with patch.object(DriveOAuthService, "get_credentials", return_value=fake_credentials) as mock_creds:
        result = await bridge.dispatch("drive_list_files", {}, account_id=7)

        mock_creds.assert_called_once_with("user-123")
        mock_server.call_tool.assert_called_once_with(
            "drive_list_files",
            {"user_id": "user-123", "folder_id": "folder-123"},
        )
        assert result == expected_files
        assert "file-101" in bridge._allowed_file_ids.get(7, set())


@pytest.mark.asyncio
async def test_bridge_non_drive_tools_not_blocked_when_drive_disconnected(monkeypatch):
    """Herramientas no pertenecientes a Drive (p. ej. Supabase) no se ven afectadas si Drive está desconectado."""
    tool_supabase = MockTool(
        name="supabase_get_posts",
        description="Obtiene posts",
        input_schema={"properties": {"limit": {"type": "integer"}}},
    )
    mock_server = MagicMock()
    mock_server.list_tools = AsyncMock(return_value=[tool_supabase])
    mock_server.call_tool = AsyncMock(return_value=[{"id": 1, "caption": "post"}])

    bridge = ToolBridge(mcp_servers=[mock_server])
    await bridge.discover_tools()

    with patch.object(DriveOAuthService, "get_credentials", return_value=None) as mock_creds:
        result = await bridge.dispatch("supabase_get_posts", {"limit": 5}, account_id=7)

        assert result == [{"id": 1, "caption": "post"}]
        mock_creds.assert_not_called()
        mock_server.call_tool.assert_called_once()


# ──────────────────────────────────────────────────────────────────────────────
# 2. Orchestrator: run_session aborta en 1 turno ante drive_disconnected
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@patch("services.hermes.orchestrator.append_turn")
@patch("services.hermes.orchestrator.ToolBridge")
@patch("services.hermes.orchestrator.get_gemini_client")
@patch("services.hermes.orchestrator._maybe_refresh_memory_summary", new_callable=AsyncMock)
@patch("services.hermes.orchestrator.run_niche_research_for_account", return_value=None)
@patch("services.hermes.orchestrator.run_visual_performance_skill", return_value=None)
@patch("services.hermes.orchestrator.reference_summary_for_prompt", return_value=None)
@patch("services.hermes.orchestrator.get_system_prompt", return_value="System prompt")
async def test_run_session_aborts_on_drive_disconnected_in_single_turn(
    mock_prompt, mock_ref, mock_visual, mock_niche, mock_mem,
    mock_get_client, mock_tool_bridge_class, mock_append_turn,
):
    """run_session con Gemini mockeado pidiendo drive_list_files termina en 1 turno con error='drive_disconnected' (no 12)."""
    mock_bridge = MagicMock()
    mock_bridge.discover_tools = AsyncMock(return_value=[])
    mock_bridge.dispatch = AsyncMock(return_value={"error": "drive_disconnected"})
    mock_tool_bridge_class.return_value = mock_bridge

    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = MockResponse(
        function_call=MockFunctionCall("drive_list_files", {})
    )
    mock_get_client.return_value = mock_client

    with patch.dict("os.environ", {"HERMES_MAX_TURNS": "12"}):
        result = await run_session(account_id=42, phase="plan")

        assert isinstance(result, HermesSessionResult)
        assert result.error == "drive_disconnected"
        assert mock_client.models.generate_content.call_count == 1
        assert result.posts_drafted == 0
        assert result.proposal_id is None


@pytest.mark.asyncio
@patch("services.hermes.orchestrator._maybe_record_schedule_mix_suggestions")
@patch("services.hermes.orchestrator.append_turn")
@patch("services.hermes.orchestrator.ToolBridge")
@patch("services.hermes.orchestrator.get_gemini_client")
@patch("services.hermes.orchestrator._maybe_refresh_memory_summary", new_callable=AsyncMock)
@patch("services.hermes.orchestrator.run_niche_research_for_account", return_value=None)
@patch("services.hermes.orchestrator.run_visual_performance_skill", return_value=None)
@patch("services.hermes.orchestrator.reference_summary_for_prompt", return_value=None)
@patch("services.hermes.orchestrator.get_system_prompt", return_value="System prompt")
async def test_run_session_full_phase_aborts_immediately_on_drive_disconnected(
    mock_prompt, mock_ref, mock_visual, mock_niche, mock_mem,
    mock_get_client, mock_tool_bridge_class, mock_append_turn,
    mock_sugg,
):
    """En fase 'full' o 'produce', run_session también aborta de inmediato sin gastar turnos adicionales."""
    mock_bridge = MagicMock()
    mock_bridge.discover_tools = AsyncMock(return_value=[])
    mock_bridge.dispatch = AsyncMock(return_value={"error": "drive_disconnected"})
    mock_tool_bridge_class.return_value = mock_bridge

    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = MockResponse(
        function_call=MockFunctionCall("drive_list_files", {})
    )
    mock_get_client.return_value = mock_client

    with patch.dict("os.environ", {"HERMES_MAX_TURNS": "12"}):
        result = await run_session(account_id=42, phase="full")

        assert isinstance(result, HermesSessionResult)
        assert result.error == "drive_disconnected"
        assert mock_client.models.generate_content.call_count == 1


# ──────────────────────────────────────────────────────────────────────────────
# 3. EditorialWorkshop: Mensaje claro de reconexión
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_step_plan_raises_workshop_step_error_with_reconnection_message():
    """step_plan del Editorial lanza WorkshopStepError con el mensaje de reconexión."""
    assert _SESSION_ERRORS.get("drive_disconnected") == "Drive está desconectado; reconéctalo en Settings y reintenta"

    workshop = EditorialWorkshop()
    ctx = WorkshopContext(
        session_id="session-test",
        account_id=42,
        account={"default_language": "es"},
        trigger="manual",
        input={},
        metadata={},
        payloads={},
    )
    with patch("services.hermes.workshops.editorial_workshop.run_session", new_callable=AsyncMock) as mock_run_session, \
         patch("services.hermes.workshops.editorial_workshop.get_reference_examples", return_value=[]):
        mock_run_session.return_value = HermesSessionResult(error="drive_disconnected")

        with pytest.raises(WorkshopStepError) as exc_info:
            await workshop.step_plan(ctx)

        assert str(exc_info.value) == "Drive está desconectado; reconéctalo en Settings y reintenta"


# ──────────────────────────────────────────────────────────────────────────────
# 4. Idempotencia: Reintento tras reconexión no deja filas huérfanas
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_session_retry_after_reconnecting_drive_leaves_no_orphans():
    """Ejecutar de nuevo la sesión tras reconectar no deja filas huérfanas (idempotencia).

    - Primer intento falla por Drive desconectado.
    - Se verifica que no se insertaron borradores ni propuestas huérfanas.
    - Tras reconectar, el reintento procede limpiamente generando el plan sin duplicados.
    """
    db = FakeSupabase({
        "instagram_accounts": [{"id": 42, "user_id": "u-42", "drive_folder_id": "f-42"}],
        "posts": [],
        "content_proposals": [],
        "workshop_sessions": [],
        "workshop_substeps": [],
    })

    workshop = EditorialWorkshop()
    ctx = WorkshopContext(
        session_id="session-retry-101",
        account_id=42,
        account={"default_language": "es"},
        trigger="manual",
        input={"brief": "Semana temática de otoño"},
        metadata={},
        payloads={},
    )

    with patch("services.hermes.workshops.editorial_workshop.get_supabase_admin_client", return_value=db), \
         patch("services.hermes.workshops.editorial_workshop.get_reference_examples", return_value=[]), \
         patch("services.hermes.workshops.editorial_workshop.run_session", new_callable=AsyncMock) as mock_run_session:

        # Intento 1: Drive desconectado -> Falla con WorkshopStepError
        mock_run_session.return_value = HermesSessionResult(error="drive_disconnected")
        with pytest.raises(WorkshopStepError) as exc_info:
            await workshop.step_plan(ctx)

        assert "Drive está desconectado; reconéctalo en Settings y reintenta" in str(exc_info.value)

        # Invariante: no se crearon posts ni propuestas huérfanas
        assert len(db.store["posts"]) == 0
        assert len(db.store["content_proposals"]) == 0

        # Intento 2: Usuario reconectó Drive -> Reintento de step_plan con éxito
        mock_run_session.return_value = HermesSessionResult(
            plan={
                "slots": [
                    {
                        "day": "Lunes",
                        "time": "18:00",
                        "topic": "Foto de producto otoño",
                        "pillar": "Educativo",
                        "confidence": 0.92,
                        "drive_file_id": "photo-autumn-1",
                    },
                    {
                        "day": "Jueves",
                        "time": "20:00",
                        "topic": "Consejo rápido de marketing",
                        "pillar": "Valor",
                        "confidence": 0.88,
                        "drive_file_id": "photo-autumn-2",
                    },
                ]
            },
            plan_context={
                "drive_files": [{"id": "photo-autumn-1"}, {"id": "photo-autumn-2"}],
            },
            decision_ids=[101, 102],
        )

        result = await workshop.step_plan(ctx)

        # Verificación del estado tras el reintento exitoso
        assert result.payload is not None
        assert len(result.payload["slots"]) == 2
        assert result.payload["slots"][0]["topic"] == "Foto de producto otoño"
        assert result.decision_ids == [101, 102]
        # Sigue sin haber filas huérfanas en la BD (la fase plan no inserta posts)
        assert len(db.store["posts"]) == 0
        assert len(db.store["content_proposals"]) == 0
