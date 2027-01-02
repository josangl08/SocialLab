import base64
import os
from unittest.mock import MagicMock

# Fusible de la base de datos: evita heredar DATABASE_URL del entorno o de .env.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "")

# Mock supabase create_client to prevent validation exceptions at module load time
import supabase

supabase.create_client = MagicMock()

# Set before any backend module is imported — supabase_client.py raises at module
# level if these are absent.
os.environ.setdefault("SUPABASE_URL", "https://mock.supabase.co")
os.environ.setdefault("SUPABASE_KEY", "mock-anon-key-placeholder-xxxxxxxxxxxxxxxxx")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "mock-service-role-placeholder-xxxxxxxx")
os.environ.setdefault("TOKENS_ENCRYPTION_KEY", base64.urlsafe_b64encode(b"t" * 32).decode("ascii"))
os.environ.setdefault("OAUTH_STATE_KEY", base64.urlsafe_b64encode(b"s" * 32).decode("ascii"))


class _StrictAttr:
    """Falla en cualquier uso: llamada o acceso a atributos."""

    def __init__(self, path: str):
        self._path = path

    def _fail(self):
        raise RuntimeError(
            f"Supabase sin parchear: el test usó {self._path}. "
            "Parchea el cliente (patch) o usa tests/fake_supabase.py"
        )

    def __call__(self, *args, **kwargs):
        self._fail()

    def __getattr__(self, name: str):
        if name.startswith("_"):  # introspección (inspect, mock), no uso real
            raise AttributeError(name)
        self._fail()


class StrictSupabaseDouble:
    """Sustituye a los singletons de Supabase en tests (AD-2): nada llega a la BD real."""

    def __init__(self, name: str):
        for attr in ("table", "from_", "rpc", "schema", "auth", "storage", "postgrest"):
            setattr(self, attr, _StrictAttr(f"{name}.{attr}"))


# Antes de importar `main`/rutas: `admin_supabase = get_supabase_admin_client()` se
# evalúa al importar y debe recibir el doble, no un cliente real.
import database.supabase_client as _supabase_client_module

_supabase_client_module._supabase_client = StrictSupabaseDouble("supabase_client")
_supabase_client_module._supabase_admin_client = StrictSupabaseDouble("supabase_admin_client")

import io
import pytest
from unittest.mock import MagicMock, patch
from PIL import Image

from tests.fake_supabase import FakeSupabase, _Response


# ---------------------------------------------------------------------------
# Mock Supabase storage infrastructure
# ---------------------------------------------------------------------------


class MockStorageClient:
    def from_(self, bucket):
        return self

    def upload(self, path, data, opts=None):
        return _Response([{"Key": path}])

    def get_public_url(self, path):
        return f"https://mock.storage.test/{path}"


# ---------------------------------------------------------------------------
# Test data
# ---------------------------------------------------------------------------

USER_ID = "test-user-uuid-1234"

MOCK_TEMPLATES = [
    {
        "id": "tmpl-1",
        "name": "player_stats_modern_blue.png",
        "user_id": USER_ID,
        "is_active": True,
        "priority": 10,
        "image_url": "https://mock.storage.test/tmpl-1.png",
        "selection_rules": {
            "export_types": ["player"],
            "positions": ["Forward", "Midfielder", "Defender", "Goalkeeper"],
        },
        "template_config": {"graphic_position": "center", "graphic_scale": 0.75, "margin": 80},
        "description": "Template moderno azul para jugadores",
    },
    {
        "id": "tmpl-2",
        "name": "player_stats_dark_elegant.png",
        "user_id": USER_ID,
        "is_active": True,
        "priority": 8,
        "image_url": "https://mock.storage.test/tmpl-2.png",
        "selection_rules": {
            "export_types": ["player"],
            "min_goals": 5,
        },
        "template_config": {"graphic_position": "center", "graphic_scale": 0.7, "margin": 80},
        "description": "Template elegante para jugadores estrella",
    },
    {
        "id": "tmpl-3",
        "name": "team_performance_gradient.png",
        "user_id": USER_ID,
        "is_active": True,
        "priority": 10,
        "image_url": "https://mock.storage.test/tmpl-3.png",
        "selection_rules": {"export_types": ["team"]},
        "template_config": {"graphic_position": "center", "graphic_scale": 0.7, "margin": 100},
        "description": "Template para estadísticas de equipos",
    },
    {
        "id": "tmpl-4",
        "name": "match_result_victory_green.png",
        "user_id": USER_ID,
        "is_active": True,
        "priority": 10,
        "image_url": "https://mock.storage.test/tmpl-4.png",
        "selection_rules": {
            "export_types": ["match"],
            "match_status": ["finished"],
            "winners": ["home"],
        },
        "template_config": {"graphic_position": "center", "graphic_scale": 0.8, "margin": 60},
        "description": "Template verde para victorias en casa",
    },
    {
        "id": "tmpl-5",
        "name": "story_player_highlight.png",
        "user_id": USER_ID,
        "is_active": True,
        "priority": 9,
        "image_url": "https://mock.storage.test/tmpl-5.png",
        "selection_rules": {
            "export_types": ["player"],
            "contexts": ["highlight", "best_moment"],
        },
        "template_config": {"graphic_position": "center", "graphic_scale": 0.6, "margin": 100},
        "description": "Template Story 9:16 para jugadores",
    },
]

MOCK_POSTS = [{"user_id": USER_ID}]


def _make_png_bytes() -> bytes:
    img = Image.new("RGBA", (200, 200), (100, 150, 200, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# Generated once at import time — reused across all tests.
PNG_BYTES = _make_png_bytes()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Network guard (AD-1)
# ---------------------------------------------------------------------------

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "", None}


def _check_address(address) -> None:
    if not isinstance(address, tuple):  # sockets Unix: str/bytes
        return
    host = address[0].decode() if isinstance(address[0], bytes) else address[0]
    if host in _LOCAL_HOSTS:
        return
    target = f"{host}:{address[1]}" if len(address) > 1 and address[1] else str(host)
    raise RuntimeError(
        f"Test sin aislar: intentó conectar con {target}. "
        "Parchea el cliente o marca el test con @pytest.mark.integration"
    )


@pytest.fixture(autouse=True)
def network_guard(request):
    """Bloquea conexiones a hosts no locales salvo en tests @pytest.mark.integration."""
    if request.node.get_closest_marker("integration"):
        yield
        return
    import socket

    original_getaddrinfo = socket.getaddrinfo
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def getaddrinfo(host, port, *args, **kwargs):
        _check_address((host, port))
        return original_getaddrinfo(host, port, *args, **kwargs)

    def connect(self, address):
        _check_address(address)
        return original_connect(self, address)

    def connect_ex(self, address):
        _check_address(address)
        return original_connect_ex(self, address)

    with (
        patch("socket.getaddrinfo", getaddrinfo),
        patch("socket.socket.connect", connect),
        patch("socket.socket.connect_ex", connect_ex),
    ):
        yield


@pytest.fixture
def mock_supabase_client() -> FakeSupabase:
    db = FakeSupabase({"templates": MOCK_TEMPLATES, "posts": MOCK_POSTS})
    db.storage = MockStorageClient()
    return db


@pytest.fixture
def mock_http():
    """Patches requests.get so tests requesting it never hit the network."""
    mock_resp = MagicMock()
    mock_resp.content = PNG_BYTES
    with patch("requests.get", return_value=mock_resp):
        yield PNG_BYTES


@pytest.fixture(scope="session")
def mock_caption_generator() -> MagicMock:
    gen = MagicMock()
    gen.generate_caption.return_value = "Caption de prueba #futbol #test"
    gen.generate_caption_fallback.return_value = "Caption fallback #test"
    return gen


@pytest.fixture
def client():
    from auth.dependencies import get_current_user
    from fastapi.testclient import TestClient
    from main import app
    from models.schemas import User

    orig_override = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, email="user1@example.com")
    try:
        yield TestClient(app)
    finally:
        if orig_override is not None:
            app.dependency_overrides[get_current_user] = orig_override
        else:
            app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture(autouse=True)
def override_supabase_client(mock_supabase_client):
    from auth.dependencies import get_user_supabase_client
    from main import app
    from fastapi import Request

    def _mock_get_user_supabase_client(request: Request = None):
        if request:
            path = request.url.path
            if path.startswith("/api/posts"):
                try:
                    from routes import posts_routes

                    if hasattr(posts_routes, "supabase"):
                        return posts_routes.supabase
                except ImportError:
                    pass
            elif path.startswith("/api/agent"):
                try:
                    from routes import agent_routes

                    if hasattr(agent_routes, "supabase"):
                        return agent_routes.supabase
                except ImportError:
                    pass
        return mock_supabase_client

    # Se restaura todo: hay ficheros que fijan overrides al importarse, y un `clear()` de otro
    # test se los quitaría
    saved = dict(app.dependency_overrides)
    app.dependency_overrides[get_user_supabase_client] = _mock_get_user_supabase_client
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(saved)


@pytest.fixture(autouse=True)
def no_reference_snapshot_cleanup():
    """Guardar la config limpia snapshots de referentes con el cliente admin real;
    en los tests de rutas se anula (la limpieza se prueba en test_reference_accounts)."""
    with patch("routes.agent_routes.delete_stale_snapshots") as cleanup:
        yield cleanup


@pytest.fixture(autouse=True)
def default_scheduler_enabled(monkeypatch):
    """Fija SCHEDULER_ENABLED=true por defecto para que la suite no dependa del .env local."""
    monkeypatch.setenv("SCHEDULER_ENABLED", "true")


@pytest.fixture(autouse=True)
def reset_telegram_singleton():
    """`TelegramService` es singleton: un test que le asigna métodos (p. ej. `_make_request`)
    no debe contaminar a los siguientes. Cada test parte de una instancia nueva."""
    from services.telegram_service import TelegramService

    TelegramService._instance = None
    yield
    TelegramService._instance = None


@pytest.fixture(autouse=True)
def _reset_scheduler_singleton():
    """`PostScheduler` es singleton: cada test parte sin instancia heredada."""
    from services.scheduler import post_scheduler as _ps_mod

    _ps_mod.PostScheduler._instance = None
    yield
    _ps_mod.PostScheduler._instance = None


@pytest.fixture(autouse=True)
def _clear_oauth_callback_dedupe():
    """Los callbacks OAuth recuerdan cada code unos minutos: sin limpiar, un test vería la respuesta de otro."""
    import routes.drive_oauth_routes as drive_routes
    import routes.instagram_routes as instagram_routes

    drive_routes._oauth_callbacks.clear()
    instagram_routes._oauth_callbacks.clear()
    yield


@pytest.fixture(autouse=True)
def _clear_instagram_insights_paused_until():
    """Vacía la pausa en memoria entre tests para evitar contaminación de estado de módulo."""
    import services.instagram_insights as _ig_insights_mod

    paused = getattr(_ig_insights_mod, "_PAUSED_UNTIL", None)
    if isinstance(paused, dict):
        paused.clear()
    yield
    paused = getattr(_ig_insights_mod, "_PAUSED_UNTIL", None)
    if isinstance(paused, dict):
        paused.clear()
