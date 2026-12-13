"""Tests adversariales para el manejador de Telegram que sustituye una lámina.

Cubre el camino completo desde `TelegramService.handle_message` ante una respuesta
a `#slot_swap_<propuesta>_<slot>_<lámina>` (con `lámina > 0`), alcanzando la
sustitución de lámina en `telegram_service.py` y el aislamiento por dueño de cuenta:
- Post propio: sustituye solo esa lámina, conserva portada y demás láminas,
  pasa `user_id=<dueño de la cuenta>` a `set_slide_image` y avisa en el chat.
- Post de otro usuario o con `user_id` NULL: no sube nada a Storage, deja
  `content_structure` intacto y responde "No se pudo guardar la imagen".
- Cuenta de la propuesta inexistente (`_account_user_id` devuelve `None`):
  mismo resultado seguro sin excepción sin capturar.
"""

import copy
import io
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

from models.schemas import TelegramMessage
from services.hermes.workshops import review_slot_service
from services.telegram_service import TelegramService
from tests.fake_supabase import FakeSupabase

CHAT_ID = 555111
PROPOSAL_UUID = "4ab20cfc-18f0-4e06-84bc-886fd9d0647c"
OWNER_USER_ID = "user-owner-1"
OTHER_USER_ID = "user-other-2"


class _StorageFakeSupabase(FakeSupabase):
    def __init__(self, tables: Dict[str, List[Dict[str, Any]]]):
        super().__init__({k: copy.deepcopy(v) for k, v in tables.items()})
        self.storage_uploads: List[Tuple[str, bytes, Any]] = []
        self._bucket = MagicMock()
        self._bucket.upload.side_effect = self._record_upload
        self._bucket.get_public_url.side_effect = lambda path: f"https://storage.test/{path}"
        self.storage = MagicMock()
        self.storage.from_.return_value = self._bucket

    def _record_upload(self, path: str, data: bytes, opts: Any = None):
        self.storage_uploads.append((path, data, opts))
        return {"Key": path}


def _jpeg_bytes(w: int = 800, h: int = 1000) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (40, 80, 120)).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _slide_swap_reply(
    proposal_id: str = PROPOSAL_UUID,
    slot_index: int = 0,
    slide: int = 1,
) -> TelegramMessage:
    return TelegramMessage(
        **{
            "message_id": 20,
            "chat": {"id": CHAT_ID, "type": "private"},
            "date": 0,
            "reply_to_message": {
                "message_id": 10,
                "chat": {"id": CHAT_ID, "type": "private"},
                "date": 0,
                "caption": (
                    f"✂️ Recorta la lámina {slide + 1}\n"
                    f"#slot_swap_{proposal_id}_{slot_index}_{slide}"
                ),
            },
            "document": {
                "file_id": "crop-doc-1",
                "file_unique_id": "d",
                "mime_type": "image/jpeg",
            },
        }
    )


def _make_carousel_post(post_id: int, user_id: Optional[str]) -> Dict[str, Any]:
    return {
        "id": post_id,
        "user_id": user_id,
        "instagram_account_id": 10,
        "content_format": "carousel",
        "post_type": "carousel",
        "media_url": "https://storage.test/cover.jpg",
        "content_structure": {
            "slides": [
                {"index": 0, "role": "cover", "media_url": "https://storage.test/s0.jpg"},
                {
                    "index": 1,
                    "role": "photo",
                    "drive_file_id": "drive-s1",
                    "media_url": "https://storage.test/s1.jpg",
                },
                {
                    "index": 2,
                    "role": "photo",
                    "drive_file_id": "drive-s2",
                    "media_url": "https://storage.test/s2.jpg",
                },
            ]
        },
    }


def _make_db(
    *,
    post_user_id: Optional[str],
    include_account: bool = True,
) -> _StorageFakeSupabase:
    accounts = (
        [{"id": 10, "user_id": OWNER_USER_ID, "telegram_chat_id": str(CHAT_ID)}]
        if include_account
        else []
    )
    return _StorageFakeSupabase(
        {
            "instagram_accounts": accounts,
            "posts": [_make_carousel_post(2, post_user_id)],
            "content_proposals": [
                {
                    "id": PROPOSAL_UUID,
                    "account_id": 10,
                    "status": "pending_approval",
                    "slots": [
                        {
                            "day": "Lunes",
                            "post_id": 2,
                            "post_type": "carousel",
                            "media_url": "https://storage.test/cover.jpg",
                        }
                    ],
                }
            ],
        }
    )


def _sent_texts(mock_post: AsyncMock) -> List[str]:
    texts: List[str] = []
    for call in mock_post.call_args_list:
        payload = call.kwargs.get("json") or call.kwargs.get("data") or {}
        if "text" in payload:
            texts.append(payload["text"])
    return texts


@pytest.fixture(autouse=True)
def _bot_token(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:mock-bot-token")


@pytest.mark.asyncio
async def test_telegram_slide_swap_own_post_replaces_only_slide_and_passes_owner_user_id():
    svc = TelegramService()
    db = _make_db(post_user_id=OWNER_USER_ID)
    before_post = copy.deepcopy(db.store["posts"][0])
    before_slots = copy.deepcopy(db.store["content_proposals"][0]["slots"])

    get_file = MagicMock(
        status_code=200,
        json=MagicMock(return_value={"result": {"file_path": "documents/slide.jpg"}}),
    )
    download = MagicMock(status_code=200, content=_jpeg_bytes(800, 1000))

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.review_slot_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch(
            "services.hermes.workshops.review_slot_service.set_slide_image",
            wraps=review_slot_service.set_slide_image,
        ) as spy_set_slide,
        patch.object(svc, "_apply_slot_image", new=AsyncMock()) as spy_cover_swap,
        patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=[get_file, download])),
        patch("httpx.AsyncClient.post", new=AsyncMock()) as mock_post,
    ):
        await svc.handle_message(_slide_swap_reply(slide=1))

    spy_cover_swap.assert_not_called()
    spy_set_slide.assert_awaited_once()
    assert spy_set_slide.await_args.kwargs.get("user_id") == OWNER_USER_ID

    assert [path for path, _, _ in db.storage_uploads] == ["posts/2/slide_1.jpg"]
    assert Image.open(io.BytesIO(db.storage_uploads[0][1])).format == "JPEG"

    after_post = db.store["posts"][0]
    after_slides = after_post["content_structure"]["slides"]
    before_slides = before_post["content_structure"]["slides"]
    assert after_post["media_url"] == before_post["media_url"]
    assert after_slides[0] == before_slides[0]
    assert after_slides[2] == before_slides[2]
    assert after_slides[1]["media_url"] == "https://storage.test/posts/2/slide_1.jpg"
    assert db.store["content_proposals"][0]["slots"] == before_slots

    texts = _sent_texts(mock_post)
    assert any("Imagen del slot" in t and "actualizada" in t for t in texts)


@pytest.mark.asyncio
@pytest.mark.parametrize("foreign_user_id", [OTHER_USER_ID, None])
async def test_telegram_slide_swap_rejects_other_or_null_user_post_without_storage_writes(
    foreign_user_id: Optional[str],
):
    svc = TelegramService()
    db = _make_db(post_user_id=foreign_user_id)
    before_structure = copy.deepcopy(db.store["posts"][0]["content_structure"])

    get_file = MagicMock(
        status_code=200,
        json=MagicMock(return_value={"result": {"file_path": "documents/slide.jpg"}}),
    )
    download = MagicMock(status_code=200, content=_jpeg_bytes(800, 1000))

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.review_slot_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=[get_file, download])),
        patch("httpx.AsyncClient.post", new=AsyncMock()) as mock_post,
    ):
        await svc.handle_message(_slide_swap_reply(slide=1))

    assert db.storage_uploads == []
    assert db.store["posts"][0]["content_structure"] == before_structure
    texts = _sent_texts(mock_post)
    assert any("No se pudo guardar la imagen" in t for t in texts)
    assert not any("actualizada" in t for t in texts)


@pytest.mark.asyncio
async def test_telegram_slide_swap_missing_account_returns_none_owner_and_fails_safely():
    svc = TelegramService()
    db = _make_db(post_user_id=OWNER_USER_ID, include_account=False)
    before_structure = copy.deepcopy(db.store["posts"][0]["content_structure"])

    get_file = MagicMock(
        status_code=200,
        json=MagicMock(return_value={"result": {"file_path": "documents/slide.jpg"}}),
    )
    download = MagicMock(status_code=200, content=_jpeg_bytes(800, 1000))

    with (
        patch("services.telegram_service.get_supabase_admin_client", return_value=db),
        patch(
            "services.hermes.workshops.review_slot_service.get_supabase_admin_client",
            return_value=db,
        ),
        patch.object(svc, "_verify_proposal_owner", new=AsyncMock(return_value=True)),
        patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=[get_file, download])),
        patch("httpx.AsyncClient.post", new=AsyncMock()) as mock_post,
    ):
        await svc.handle_message(_slide_swap_reply(slide=1))

    assert db.storage_uploads == []
    assert db.store["posts"][0]["content_structure"] == before_structure
    texts = _sent_texts(mock_post)
    assert any("No se pudo guardar la imagen" in t for t in texts)
    assert not any("actualizada" in t for t in texts)
