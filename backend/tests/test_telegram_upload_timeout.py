"""Tests adversariales para el límite de 120 s al subir ficheros a Telegram (bloque 22.1a, W1).

Contrato desde `specs/story-sequences/spec.md` («Telegram tarda en responder»):
- Un envío con fichero usa un límite de 120 s.
- Un envío sin fichero conserva el límite actual (no sube a 120 s).
- Si Telegram tarda 10 s en responder a un envío de vídeo, la pantalla queda en `sent`
  y no se reenvía dos veces.
"""

from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest

from services.story_sequence_service import deliver
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase

USER_ID = "user-tg-timeout"
ACCOUNT_ID = 12
POST_ID = 901
CHAT_ID = "999001"


def _extract_timeout_seconds(init_kwargs: dict[str, Any], post_kwargs: dict[str, Any]) -> float:
    """Timeout efectivo (en segundos) que recibiría httpx para la petición POST."""
    raw = post_kwargs.get("timeout", init_kwargs.get("timeout"))
    if raw is None:
        # httpx.AsyncClient() sin timeout explícito usa 5.0 s por defecto
        return 5.0
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, httpx.Timeout):
        values = [v for v in (raw.read, raw.write, raw.connect, raw.pool) if v is not None]
        return float(max(values)) if values else 5.0
    raise AssertionError(f"Tipo de timeout inesperado: {raw!r}")


def _video_sequence_post(state: str = "pending") -> dict[str, Any]:
    return {
        "id": POST_ID,
        "user_id": USER_ID,
        "instagram_account_id": ACCOUNT_ID,
        "content": "Secuencia con vídeo grande",
        "post_type": "STORIES",
        "content_format": "story",
        "status": "scheduled",
        "media_url": f"https://cdn.example.test/stories/{POST_ID}/1.mp4",
        "content_structure": {
            "topic": "Mercado",
            "delivery": "telegram",
            "frames": [
                {
                    "index": 1,
                    "role": "hook",
                    "text": "Vídeo largo",
                    "sticker": None,
                    "media_type": "video",
                    "rendered_url": f"https://cdn.example.test/stories/{POST_ID}/1.mp4",
                    "state": state,
                },
            ],
        },
    }


@pytest.mark.asyncio
async def test_make_request_with_files_uses_120s_timeout():
    """Un envío con fichero (`files=...`) fija el límite de espera en 120 s."""
    captured: list[tuple[dict[str, Any], dict[str, Any]]] = []

    class _FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any):
            self._init_kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc: Any):
            return None

        async def post(self, _url: str, **kwargs: Any):
            captured.append((self._init_kwargs, kwargs))
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"ok": True, "result": {"message_id": 1}}
            return resp

    svc = TelegramService()
    with (
        patch("services.telegram_service.httpx.AsyncClient", _FakeAsyncClient),
        patch.object(svc, "_bot_url", side_effect=lambda m: f"https://api.telegram.test/{m}"),
    ):
        result = await svc._make_request(
            "sendDocument",
            {"chat_id": CHAT_ID, "caption": "1 de 1"},
            files={"document": ("video.mp4", b"ftypmp42", "video/mp4")},
        )

    assert result["ok"] is True
    assert len(captured) == 1
    timeout = _extract_timeout_seconds(*captured[0])
    assert timeout == 120.0, f"Con fichero el timeout debe ser 120 s, recibido {timeout} s"


@pytest.mark.asyncio
async def test_make_request_without_files_keeps_default_timeout():
    """Un envío sin fichero conserva el timeout actual (no se sube a 120 s)."""
    captured: list[tuple[dict[str, Any], dict[str, Any]]] = []

    class _FakeAsyncClient:
        def __init__(self, *args: Any, **kwargs: Any):
            self._init_kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc: Any):
            return None

        async def post(self, _url: str, **kwargs: Any):
            captured.append((self._init_kwargs, kwargs))
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"ok": True, "result": {"message_id": 2}}
            return resp

    svc = TelegramService()
    with (
        patch("services.telegram_service.httpx.AsyncClient", _FakeAsyncClient),
        patch.object(svc, "_bot_url", side_effect=lambda m: f"https://api.telegram.test/{m}"),
    ):
        result = await svc._make_request(
            "sendMessage",
            {"chat_id": CHAT_ID, "text": "Hola"},
        )

    assert result["ok"] is True
    assert len(captured) == 1
    timeout = _extract_timeout_seconds(*captured[0])
    assert timeout < 120.0, f"Sin fichero el timeout no debe subir a 120 s, recibido {timeout} s"
    assert timeout == 5.0, (
        f"Sin fichero debe conservar el límite actual (5 s), recibido {timeout} s"
    )


def test_slow_telegram_response_at_10s_marks_frame_sent_without_resend():
    """Si Telegram tarda 10 s en responder a un vídeo, la pantalla queda en `sent` y no se reenvía."""
    post = _video_sequence_post(state="pending")
    db = FakeSupabase(
        {
            "posts": [post],
            "instagram_accounts": [
                {"id": ACCOUNT_ID, "user_id": USER_ID, "telegram_chat_id": CHAT_ID}
            ],
        }
    )
    methods_called: list[str] = []

    class _SlowServerClient:
        def __init__(self, *args: Any, **kwargs: Any):
            self._init_kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc: Any):
            return None

        async def post(self, url: str, **kwargs: Any):
            method = url.rsplit("/", 1)[-1]
            methods_called.append(method)
            timeout = _extract_timeout_seconds(self._init_kwargs, kwargs)
            if method == "sendDocument" and timeout < 10.0:
                raise httpx.ReadTimeout(f"Telegram tardó 10 s (timeout={timeout}s)")
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"ok": True, "result": {"message_id": 100}}
            return resp

    fake_download = MagicMock()
    fake_download.status_code = 200
    fake_download.content = b"\x00\x00\x00\x18ftypmp42"
    fake_download.raise_for_status.return_value = None

    with (
        patch(
            "services.story_sequence_service._remote_size", return_value=len(fake_download.content)
        ),
        patch("services.story_sequence_service.httpx.get", return_value=fake_download),
        patch("services.telegram_service.httpx.AsyncClient", _SlowServerClient),
        patch(
            "services.telegram_service.TelegramService._bot_url",
            side_effect=lambda m: f"https://api.telegram.test/{m}",
        ),
    ):
        deliver(db, MagicMock(), post)
        # Segunda ejecución (reintento/job repetido): nunca debe reenviar
        stored_post = db.store["posts"][0]
        deliver(db, MagicMock(), stored_post)

    stored_post = db.store["posts"][0]
    frame_state = stored_post["content_structure"]["frames"][0]["state"]
    assert frame_state == "sent"
    assert stored_post["status"] == "sent_to_telegram"
    assert methods_called.count("sendDocument") == 1


@pytest.mark.asyncio
async def test_make_request_read_timeout_returns_not_ok():
    """Si Telegram supera incluso el límite ampliado, `_make_request` devuelve `ok=False` sin lanzar."""

    class _TimeoutClient:
        def __init__(self, *args: Any, **kwargs: Any):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc: Any):
            return None

        async def post(self, _url: str, **_kwargs: Any):
            raise httpx.ReadTimeout("exceeded 120s")

    svc = TelegramService()
    with (
        patch("services.telegram_service.httpx.AsyncClient", _TimeoutClient),
        patch.object(svc, "_bot_url", side_effect=lambda m: f"https://api.telegram.test/{m}"),
    ):
        result = await svc._make_request(
            "sendDocument",
            {"chat_id": CHAT_ID},
            files={"document": ("big.mp4", b"data", "video/mp4")},
        )

    assert result.get("ok") is False
