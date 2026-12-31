import asyncio
import inspect
import json
import re
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, List, Optional, Tuple
import httpx
from postgrest.exceptions import APIError

from services.gemini_service import regenerate_slot_caption
from services.hermes.orchestrator import run_edit_session
from services.hermes.workshops.destination_service import sync_proposal_workshop_session

from database.supabase_client import get_supabase_admin_client
from models.schemas import TelegramMessage, TelegramCallbackQuery, WorkshopType
from utils.timezones import effective_timezone, local_to_utc, to_local, zone_label
from services.scheduler.post_scheduler import (
    PostScheduler,
    PublicationInProgress,
    SchedulingDisabledError,
    scheduling_enabled,
)
from services.post_publish_service import is_publishing
from services.story_sequence_service import delete_draft_post, is_sequence, missing_frames
import config
from services.post_media import (
    FEED_FORMATS,
    apply_slot_image,
    crop_to_feed,
    feed_crop_target,
    image_extension,
    image_size,
    open_image,
    prepare_image_for_instagram,
    to_jpeg,
)

# Lado mayor de la vista previa enviada a Telegram (es lo máximo que muestra)
TELEGRAM_PHOTO_MAX_SIDE = 2560
# Bot API: sendDocument sube archivos de hasta 50 MB
TELEGRAM_DOCUMENT_MAX_BYTES = 50 * 1024 * 1024
# Telegram puede tardar en confirmar un vídeo grande: cortar antes lo enviaría dos veces
TELEGRAM_UPLOAD_TIMEOUT_SECONDS = 120.0
# Bot API: sendPhoto admite hasta 10 MB y ancho + alto ≤ 10000
TELEGRAM_PHOTO_MAX_BYTES = 10 * 1024 * 1024
TELEGRAM_PHOTO_MAX_SUM_SIDES = 10000
# Paso del encuadre al mover el recorte (en % del recorrido sobrante)
CROP_ANCHOR_STEP = 25
MONTHS_ES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
WEEKDAYS_ES = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
_WEEKDAYS_EN = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
# Límite de caption de una foto en Telegram y de fotos de un carrusel de Instagram
TELEGRAM_CAPTION_LIMIT = 1024
MAX_CAROUSEL_PHOTOS = 5
_FORMAT_LABELS_ES = {"post": "Post", "reel": "Reel", "carousel": "Carrusel", "story": "Story"}
_SLIDE_ROLES_ES = {"cover": "Portada", "idea": "Idea clave", "cta": "Acción"}
_STRUCTURE_LINE_MAX = 100


def _md_escape(text: str) -> str:
    """Escapa caracteres de Markdown v1 (_ * ` [) en texto libre para Telegram."""
    return re.sub(r"([_*`\[])", r"\\\1", str(text or ""))


def _day_es(day: str) -> str:
    """Día de la semana en español (el slot puede traerlo en inglés)."""
    index = _WEEKDAYS_EN.get((day or "").strip().lower())
    return WEEKDAYS_ES[index] if index is not None else (day or "")


def _clip(text, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _structure_lines(fmt: str, structure) -> list:
    """Líneas con la estructura propia del formato: frames (story), láminas con su rol
    (carrusel) o gancho y beats (reel)."""
    if not isinstance(structure, dict):
        return []
    lines: list = []
    if fmt == "story" and structure.get("frames"):
        lines.append("🎞 Frames:")
        lines += [
            f"{n}. {_clip(f.get('text') if isinstance(f, dict) else f, _STRUCTURE_LINE_MAX)}"
            for n, f in enumerate(structure["frames"], 1)
        ]
    elif fmt == "carousel" and structure.get("slides"):
        lines.append("🖼 Láminas:")
        for n, sl in enumerate(structure["slides"], 1):
            sl = sl if isinstance(sl, dict) else {"text": sl}
            role = _SLIDE_ROLES_ES.get(sl.get("role") or "", "")
            text = _clip(sl.get("text"), _STRUCTURE_LINE_MAX)
            lines.append(
                f"{n}. {role + ': ' if role and text else role}{text}"
                if (role or text)
                else f"{n}. Foto {n}"
            )
    elif fmt == "reel":
        hooks = structure.get("hooks")
        hook = structure.get("hook") or (
            hooks[0].get("text") if hooks and isinstance(hooks[0], dict) else None
        )
        if hook:
            lines.append(f"🪝 Gancho: {_clip(hook, _STRUCTURE_LINE_MAX)}")
        if structure.get("beats"):
            lines.append("🎬 Beats:")
            for n, b in enumerate(structure["beats"], 1):
                b = b if isinstance(b, dict) else {"label": b}
                lines.append(
                    f"{n}. {_clip(b.get('label') or b.get('action') or b.get('text'), _STRUCTURE_LINE_MAX)}"
                )
    return lines


def format_slot_caption(slot, structure, date, header: str = "") -> str:
    """Caption (≤ 1024) de un día de la propuesta, en español. Si no cabe, se acorta primero
    el texto y se conserva la estructura del formato (AD-2)."""
    get = TelegramService._slot_get
    fmt = get(slot, "content_format") or get(slot, "post_type") or "post"
    if date is not None:
        when = (
            f"{WEEKDAYS_ES[date.weekday()]} {date.day} {MONTHS_ES[date.month - 1]} · {date:%H:%M}"
        )
    else:
        when = _day_es(get(slot, "day", "") or "")
    head = "\n".join(
        filter(
            None,
            [
                header,
                f"📅 {when} — {_FORMAT_LABELS_ES.get(fmt, fmt)}".strip(),
                get(slot, "theme") or "",
            ],
        )
    )
    struct = "\n".join(_structure_lines(fmt, structure))
    body = " ".join(str(get(slot, "caption", "") or "").split())

    fixed = head + (f"\n\n{struct}" if struct else "")
    room = TELEGRAM_CAPTION_LIMIT - len(fixed) - 2
    if room >= 20 and body:
        text = fixed + "\n\n" + (body if len(body) <= room else body[: room - 1].rstrip() + "…")
    else:
        text = fixed
    return text if len(text) <= TELEGRAM_CAPTION_LIMIT else text[: TELEGRAM_CAPTION_LIMIT - 1] + "…"


logger = logging.getLogger(__name__)

# AD-2: aviso en un entorno pasivo (SCHEDULER_ENABLED=false)
SCHEDULING_DISABLED_TEXT = "⏸️ La programación está desactivada en este entorno."

TELEGRAM_API_BASE = "https://api.telegram.org/bot"

# Etiquetas en español para los eventos de progreso de run_edit_session — nombre de
# tool MCP -> gerundio corto mostrado en el mensaje editado progresivamente.
_PROGRESS_LABELS = {
    "drive_list_files": "Buscando imágenes en Drive",
    "supabase_update_post_image": "Actualizando la imagen",
    "supabase_update_post_schedule": "Actualizando la fecha/hora",
    "supabase_update_campaign_focus": "Actualizando el enfoque semanal",
    "supabase_update_campaign_milestones": "Actualizando los hitos",
    "supabase_update_campaign_details": "Actualizando el título/descripción",
}

# Margen defensivo entre ediciones de un mismo mensaje — Telegram no publica un
# límite oficial para editMessageText repetido, pero HERMES_EDIT_MAX_TURNS acota
# esto a un puñado de eventos por sesión de todos modos.
_PROGRESS_EDIT_MIN_INTERVAL = 0.7


def link_telegram_chat(token: str, chat_id: str) -> bool:
    """Vincula `chat_id` a la cuenta cuyo token de vinculación es válido y no ha caducado.

    Síncrona (supabase-py): llamarla con `asyncio.to_thread` desde código async.
    Devuelve True si vinculó; False si el token no existe, caducó o no tiene fecha.
    """
    if not token:
        return False
    supabase = get_supabase_admin_client()
    try:
        response = (
            supabase.table("instagram_accounts")
            .select("id, telegram_link_token_expires_at")
            .eq("telegram_link_token", token)
            .execute()
        )
    except APIError as e:
        # La columna es uuid: un texto que no es UUID es un código inválido, no un fallo.
        if e.code == "22P02":
            logger.warning("Telegram link token is not a valid UUID")
            return False
        raise
    if not response.data:
        return False

    account = response.data[0]
    expires_at_str = account.get("telegram_link_token_expires_at")
    if not expires_at_str:
        return False
    expires_at = datetime.fromisoformat(expires_at_str.replace("Z", "+00:00"))
    if expires_at < datetime.now(expires_at.tzinfo):
        return False

    supabase.table("instagram_accounts").update(
        {
            "telegram_chat_id": chat_id,
            "telegram_link_token": None,
            "telegram_link_token_expires_at": None,
        }
    ).eq("id", account["id"]).execute()
    return True


class TelegramService:
    _instance = None
    _inflight_pv: set = set()

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(TelegramService, cls).__new__(cls, *args, **kwargs)
            cls._instance._inflight_pv = set()
        return cls._instance

    def _bot_url(self, method: str) -> str:
        token = config.TELEGRAM_BOT_TOKEN
        return f"{TELEGRAM_API_BASE}{token}/{method}"

    async def register_webhook(self, base_url: Optional[str]) -> bool:
        """Registra el webhook sin el token del bot en la URL; True solo si Telegram responde ok."""
        if not base_url:
            logger.info("TELEGRAM_WEBHOOK_URL not set — skipping webhook registration")
            return False
        secret = config.TELEGRAM_WEBHOOK_SECRET
        if not secret:
            logger.error("TELEGRAM_WEBHOOK_SECRET not set — Telegram webhook not registered")
            return False
        token = config.TELEGRAM_BOT_TOKEN

        def redact(text: str) -> str:
            return text.replace(token, "<REDACTED>") if token else text

        webhook_url = f"{base_url}/api/telegram/webhook"
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    self._bot_url("setWebhook"),
                    json={"url": webhook_url, "secret_token": secret},
                )
        except httpx.HTTPError as e:
            logger.error(f"Failed to register Telegram webhook: {redact(str(e))}")
            return False
        if resp.status_code == 200 and resp.json().get("ok"):
            logger.info(f"Telegram webhook registered: {webhook_url}")
            return True
        logger.error(f"Failed to register Telegram webhook: {redact(resp.text)}")
        return False

    async def _chat_owns_account(self, account_id: str, chat_id: str) -> bool:
        if not account_id or not chat_id:
            return False
        try:
            supabase = get_supabase_admin_client()
            acc_res = (
                supabase.table("instagram_accounts")
                .select("telegram_chat_id, telegram_settings")
                .eq("id", account_id)
                .execute()
            )
            if not acc_res.data:
                return False
            row = acc_res.data[0]
            allowed = (
                {str(row["telegram_chat_id"])} if row.get("telegram_chat_id") is not None else set()
            )
            for dest in ((row.get("telegram_settings") or {}).get("destinations") or {}).values():
                if isinstance(dest, dict) and dest.get("chat_id"):
                    allowed.add(str(dest["chat_id"]))
            return str(chat_id) in allowed
        except Exception as e:
            logger.error(f"Error checking chat ownership of account {account_id}: {e}")
            return False

    async def _verify_post_owner(self, post_id: int, chat_id: str) -> bool:
        if not post_id or not chat_id:
            return False
        try:
            supabase = get_supabase_admin_client()
            post_res = (
                supabase.table("posts").select("instagram_account_id").eq("id", post_id).execute()
            )
            if not post_res.data:
                logger.warning(f"Post {post_id} not found when verifying owner")
                return False
            account_id = post_res.data[0].get("instagram_account_id")
            if not account_id:
                logger.warning(f"Post {post_id} has no instagram_account_id")
                return False

            is_owner = await self._chat_owns_account(account_id, chat_id)
            if not is_owner:
                logger.warning(
                    f"Unauthorized access attempt: chat {chat_id} does not own post {post_id} (account {account_id})"
                )
            return is_owner
        except Exception as e:
            logger.error(f"Error verifying post owner for post {post_id}: {e}")
            return False

    async def _verify_campaign_owner(self, campaign_id: str, chat_id: str) -> bool:
        if not campaign_id or not chat_id:
            return False
        try:
            supabase = get_supabase_admin_client()
            camp_res = (
                supabase.table("monthly_campaigns")
                .select("account_id")
                .eq("id", campaign_id)
                .execute()
            )
            if not camp_res.data:
                logger.warning(f"Campaign {campaign_id} not found when verifying owner")
                return False
            account_id = camp_res.data[0].get("account_id")
            if not account_id:
                logger.warning(f"Campaign {campaign_id} has no account_id")
                return False

            is_owner = await self._chat_owns_account(account_id, chat_id)
            if not is_owner:
                logger.warning(
                    f"Unauthorized access attempt: chat {chat_id} does not own campaign {campaign_id} (account {account_id})"
                )
            return is_owner
        except Exception as e:
            logger.error(f"Error verifying campaign owner for campaign {campaign_id}: {e}")
            return False

    async def _verify_proposal_owner(self, proposal_id: str, chat_id: str) -> bool:
        if not proposal_id or not chat_id:
            return False
        try:
            supabase = get_supabase_admin_client()
            prop_res = (
                supabase.table("content_proposals")
                .select("account_id")
                .eq("id", proposal_id)
                .execute()
            )
            if not prop_res.data:
                logger.warning(f"Proposal {proposal_id} not found when verifying owner")
                return False
            account_id = prop_res.data[0].get("account_id")
            if not account_id:
                logger.warning(f"Proposal {proposal_id} has no account_id")
                return False

            is_owner = await self._chat_owns_account(account_id, chat_id)
            if not is_owner:
                logger.warning(
                    f"Unauthorized access attempt: chat {chat_id} does not own proposal {proposal_id} (account {account_id})"
                )
            return is_owner
        except Exception as e:
            logger.error(f"Error verifying proposal owner for proposal {proposal_id}: {e}")
            return False

    async def send_approval_message(self, post_id: int, chat_id: str, post_data: dict) -> None:
        caption = post_data.get("content", "")
        media_url = post_data.get("media_url")

        inline_keyboard = {
            "inline_keyboard": [
                [
                    {"text": "Approve ✅", "callback_data": f"approve:{post_id}"},
                    {"text": "Reject ❌", "callback_data": f"reject:{post_id}"},
                    {"text": "Edit 📝", "callback_data": f"edit:{post_id}"},
                ]
            ]
        }

        async with httpx.AsyncClient() as client:
            sent = False
            if media_url:
                resp = await client.post(
                    self._bot_url("sendPhoto"),
                    json={
                        "chat_id": chat_id,
                        "photo": media_url,
                        "caption": caption,
                        "reply_markup": inline_keyboard,
                    },
                )
                if resp.status_code == 200:
                    sent = True

            if not sent:
                await client.post(
                    self._bot_url("sendMessage"),
                    json={
                        "chat_id": chat_id,
                        "text": caption or "New post for review:",
                        "reply_markup": inline_keyboard,
                    },
                )

    async def handle_callback_query(self, callback_query: TelegramCallbackQuery) -> None:
        data = callback_query.data or ""
        # El chat es el del mensaje (puede ser un grupo o un tema); sin mensaje, el privado del usuario
        chat_id = str(
            callback_query.message.chat.id
            if callback_query.message
            else callback_query.from_user.id
        )
        message_id = callback_query.message.message_id if callback_query.message else None
        thread_kw = self._thread_kwargs(callback_query.message)

        async with httpx.AsyncClient() as client:
            answer_payload: dict = {"callback_query_id": callback_query.id}
            if data.startswith("pv:"):
                answer_payload["text"] = "Cargando…"
            await client.post(self._bot_url("answerCallbackQuery"), json=answer_payload)

            if data.startswith("proposal:"):
                parts = data.split(":")
                if len(parts) >= 3:
                    proposal_id = parts[2]
                    if not await self._verify_proposal_owner(proposal_id, chat_id):
                        return
                await self._handle_proposal_callback(callback_query)
            elif data.startswith("pv:"):
                parts = data.split(":")
                if len(parts) == 3:
                    if not await self._verify_proposal_owner(parts[1], chat_id):
                        return
                    pv_key = (chat_id, data)
                    if not hasattr(self, "_inflight_pv"):
                        self._inflight_pv = set()
                    if pv_key in self._inflight_pv:
                        return
                    self._inflight_pv.add(pv_key)
                    try:
                        res = await self._handle_preview_callback(callback_query)
                        if inspect.isawaitable(res):
                            await res
                    finally:
                        self._inflight_pv.discard(pv_key)
            elif data.startswith("slot_type:"):
                parts = data.split(":", 3)
                if len(parts) == 4:
                    if not await self._verify_proposal_owner(parts[1], chat_id):
                        return
                    await self._handle_slot_type(
                        client, parts[1], int(parts[2]), parts[3], chat_id, message_id, **thread_kw
                    )
            elif data.startswith("slot:"):
                parts = data.split(":", 3)
                if len(parts) == 4:
                    if not await self._verify_proposal_owner(parts[1], chat_id):
                        return
                    await self._handle_slot_callback(
                        client, parts[1], int(parts[2]), parts[3], chat_id, message_id, **thread_kw
                    )
            elif data.startswith("lt:"):
                parts = data.split(":")
                if len(parts) >= 4:
                    if not await self._verify_proposal_owner(parts[1], chat_id):
                        return
                    await self._handle_late_slot(
                        client,
                        parts[1],
                        int(parts[2]),
                        parts[3],
                        parts[4] if len(parts) > 4 else None,
                        chat_id,
                        message_id,
                        **thread_kw,
                    )
            elif data.startswith("lp:"):
                parts = data.split(":")
                if len(parts) >= 3:
                    post_id = int(parts[1])
                    if not await self._verify_post_owner(post_id, chat_id):
                        return
                    await self._handle_late_post(
                        client,
                        post_id,
                        parts[2],
                        parts[3] if len(parts) > 3 else None,
                        chat_id,
                        message_id,
                        **thread_kw,
                    )
            elif data.startswith("ov:"):
                parts = data.split(":")
                if len(parts) == 3 and parts[1].isdigit():
                    post_id = int(parts[1])
                    if not await self._verify_post_owner(post_id, chat_id):
                        return
                    await self._handle_overdue_post(
                        client, post_id, parts[2], chat_id, message_id, **thread_kw
                    )
            elif data.startswith("st:"):
                parts = data.split(":")
                if len(parts) == 3 and parts[1].isdigit() and parts[2] == "done":
                    post_id = int(parts[1])
                    if not await self._verify_post_owner(post_id, chat_id):
                        return
                    await self._handle_sequence_done(client, post_id, message_id, chat_id)
            elif data.startswith("approve:"):
                post_id = int(data.split(":", 1)[1])
                if not await self._verify_post_owner(post_id, chat_id):
                    return
                await self._handle_approve(client, post_id, chat_id, message_id, **thread_kw)
            elif data.startswith("reject:"):
                post_id = int(data.split(":", 1)[1])
                if not await self._verify_post_owner(post_id, chat_id):
                    return
                await self._handle_reject(client, post_id, chat_id, message_id)
            elif data.startswith("edit:"):
                post_id = int(data.split(":", 1)[1])
                if not await self._verify_post_owner(post_id, chat_id):
                    return
                await self._handle_edit(client, post_id, chat_id)
            elif data.startswith("edit_text:"):
                post_id = int(data.split(":", 1)[1])
                if not await self._verify_post_owner(post_id, chat_id):
                    return
                await self._handle_edit_text(client, post_id, chat_id)
            elif data.startswith("edit_date:"):
                post_id = int(data.split(":", 1)[1])
                if not await self._verify_post_owner(post_id, chat_id):
                    return
                await self._handle_edit_date(client, post_id, chat_id)
            elif data.startswith(("ws:", "rec:", "sug:")):
                from services import telegram_review

                # La cuenta sale del elemento del botón, no del chat (varias cuentas por chat)
                account_id = await asyncio.to_thread(
                    telegram_review.account_id_for_element,
                    data.split(":", 1)[0],
                    data.rsplit(":", 1)[-1],
                )
                if account_id is None:
                    await telegram_review.send_already_resolved(str(chat_id))
                    return
                payload = callback_query.model_dump(by_alias=True)
                if data.startswith("ws:"):
                    await telegram_review.handle_workshop_callback(payload, account_id)
                else:
                    await telegram_review.handle_insight_callback(payload, account_id)
            elif data.startswith("campaign:"):
                parts = data.split(":", 2)
                if len(parts) >= 3:
                    campaign_id = parts[2]
                    if not await self._verify_campaign_owner(campaign_id, chat_id):
                        return
                    await self._handle_campaign_callback(callback_query)

    @staticmethod
    def _sequence_gap_text(post: dict) -> Optional[str]:
        """Texto para el usuario si el post es una secuencia con pantallas sin imagen; así no se
        escribe `scheduled` en una fila que `schedule_post` va a rechazar (AD-13)."""
        if not is_sequence(post):
            return None
        missing = missing_frames(post)
        if not missing:
            return None
        noun = "foto" if len(missing) == 1 else "fotos"
        return f"Faltan {len(missing)} {noun}: complétala en el Planner."

    async def _handle_sequence_done(
        self,
        client: httpx.AsyncClient,
        post_id: int,
        message_id: Optional[int],
        chat_id: str,
    ) -> None:
        """«Ya las he subido»: la secuencia enviada por Telegram pasa a `sequence_done` (AD-10).
        Condicionado al estado: pulsarlo dos veces no cambia nada."""
        supabase = get_supabase_admin_client()
        updated = await asyncio.to_thread(
            lambda: (
                supabase.table("posts")
                .update(
                    {
                        "status": "sequence_done",
                        "publication_date": datetime.now(timezone.utc).isoformat(),
                    }
                )
                .eq("id", post_id)
                .eq("status", "sent_to_telegram")
                .execute()
                .data
            )
        )
        if updated and message_id:
            await client.post(
                self._bot_url("editMessageText"),
                json={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": "Hecho: la secuencia queda registrada como publicada.",
                },
            )

    async def _handle_approve(
        self,
        client: httpx.AsyncClient,
        post_id: int,
        chat_id: str,
        message_id: Optional[int],
        thread_id: Optional[int] = None,
    ) -> None:
        from services.hermes.workshops.approval_service import is_late, parse_when

        supabase = get_supabase_admin_client()
        post_result = (
            supabase.table("posts")
            .select(
                "id, status, scheduled_at, instagram_account_id, content_format, post_type, content_structure"
            )
            .eq("id", post_id)
            .execute()
        )

        if not post_result.data:
            logger.error(f"Post {post_id} not found for approval")
            return
        gap = self._sequence_gap_text(post_result.data[0])
        if gap:
            await self._late_done(client, chat_id, message_id, thread_id, gap)
            return
        if not scheduling_enabled():
            await self._late_done(client, chat_id, message_id, thread_id, SCHEDULING_DISABLED_TEXT)
            return

        scheduled_at_raw = post_result.data[0].get("scheduled_at")
        if scheduled_at_raw and is_late(scheduled_at_raw, datetime.now(timezone.utc)):
            # Hora pasada: no se programa nada sin que el usuario elija (AD-15); sin fecha
            # se publica al momento, como antes (solo en una propuesta cuenta como pasada)
            account = await asyncio.to_thread(
                self._account_row, supabase, post_result.data[0].get("instagram_account_id")
            )
            suggested = await asyncio.to_thread(self._safe_suggestion, account, [])
            await self._send_late_decision(
                client,
                chat_id,
                thread_id,
                f"lp:{post_id}",
                "Esta publicación",
                scheduled_at_raw,
                suggested,
                effective_timezone(account),
            )
            return

        if is_sequence(post_result.data[0]):
            await asyncio.to_thread(
                lambda: (
                    supabase.table("posts")
                    .update({"status": "scheduled"})
                    .eq("id", post_id)
                    .execute()
                )
            )
        try:
            await asyncio.to_thread(
                PostScheduler().schedule_post,
                post_id,
                parse_when(scheduled_at_raw) or datetime.now(timezone.utc),
            )
        except Exception:
            if is_sequence(post_result.data[0]):
                # Sin job no queda «programada»: vuelve a su estado anterior
                await asyncio.to_thread(
                    lambda: (
                        supabase.table("posts")
                        .update({"status": post_result.data[0].get("status") or "draft"})
                        .eq("id", post_id)
                        .execute()
                    )
                )
            raise

        if message_id:
            await client.post(
                self._bot_url("editMessageText"),
                json={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": "✅ Approved — post scheduled.",
                },
            )

    async def _handle_reject(
        self, client: httpx.AsyncClient, post_id: int, chat_id: str, message_id: Optional[int]
    ) -> None:
        supabase = get_supabase_admin_client()
        supabase.table("posts").update({"status": "failed"}).eq("id", post_id).execute()

        if message_id:
            await client.post(
                self._bot_url("editMessageText"),
                json={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": "❌ Rejected — post cancelled.",
                },
            )

    async def _handle_edit(self, client: httpx.AsyncClient, post_id: int, chat_id: str) -> None:
        await client.post(
            self._bot_url("sendMessage"),
            json={
                "chat_id": chat_id,
                "text": f"What would you like to edit for post #{post_id}?",
                "reply_markup": {
                    "inline_keyboard": [
                        [
                            {"text": "Edit text ✏️", "callback_data": f"edit_text:{post_id}"},
                            {"text": "Edit date 📅", "callback_data": f"edit_date:{post_id}"},
                        ]
                    ]
                },
            },
        )

    async def _handle_edit_text(
        self, client: httpx.AsyncClient, post_id: int, chat_id: str
    ) -> None:
        await client.post(
            self._bot_url("sendMessage"),
            json={
                "chat_id": chat_id,
                "text": f"Send the new text for #post_{post_id}:",
                "reply_markup": {"force_reply": True, "selective": True},
            },
        )

    async def _handle_edit_date(
        self, client: httpx.AsyncClient, post_id: int, chat_id: str
    ) -> None:
        await client.post(
            self._bot_url("sendMessage"),
            json={
                "chat_id": chat_id,
                "text": f"Send the new date for #post_{post_id}_date:\nFormat: YYYY-MM-DD HH:MM (local time)",
                "reply_markup": {"force_reply": True, "selective": True},
            },
        )

    async def handle_message(self, message: TelegramMessage) -> None:
        text = message.text or ""
        chat_id = str(message.chat.id)

        if text.startswith("/start "):
            token = text.split(" ", 1)[1].strip()
            await self._handle_link_account(chat_id, token)
            return

        if message.reply_to_message:
            reply_text = message.reply_to_message.text or message.reply_to_message.caption or ""
            # Ids de propuesta con guiones (UUID), sin "_": el sufijo opcional es la lámina
            swap_match = re.search(r"#slot_swap_([A-Za-z0-9-]+)_(\d+)(?:_(\d+))?", reply_text)
            timeedit_match = re.search(r"#timeedit_([\w-]+)_(\d+)", reply_text)
            latedate_match = re.search(r"#latedate_(\d+)", reply_text)
            ovdate_match = re.search(r"#ovdate_(\d+)", reply_text)
            date_match = re.search(r"#post_(\d+)_date", reply_text)
            text_match = re.search(r"#post_(\d+)(?!_date)", reply_text)

            imgselect_match = re.search(r"#imgselect_([\w-]+)_(\d+)", reply_text)
            campaignchat_match = re.search(r"#campaignchat_([\w-]+)", reply_text)

            from services import telegram_review

            session_match = telegram_review.SESSION_REPLY_PATTERN.search(reply_text)
            if session_match:
                account_id = await asyncio.to_thread(
                    telegram_review.account_id_for_element, "ws", session_match.group(1)
                )
                if account_id is None:
                    await telegram_review.send_already_resolved(str(chat_id))
                    return
                await telegram_review.handle_workshop_comment_reply(
                    message.model_dump(by_alias=True), account_id, session_match.group(1)
                )
                return

            attachment = self._image_attachment(message)
            thread_kw = self._thread_kwargs(message)
            if swap_match and attachment:
                proposal_id = swap_match.group(1)
                slot_index = int(swap_match.group(2))
                if not await self._verify_proposal_owner(proposal_id, chat_id):
                    return
                slide_kw = (
                    {"slide": int(swap_match.group(3))}
                    if swap_match.group(3) and int(swap_match.group(3)) > 0
                    else {}
                )
                await self._handle_photo_swap_reply(
                    chat_id, proposal_id, slot_index, *attachment, **slide_kw, **thread_kw
                )
            elif campaignchat_match:
                campaign_id = campaignchat_match.group(1)
                if not await self._verify_campaign_owner(campaign_id, chat_id):
                    return
                await self._handle_campaign_chat_reply(chat_id, campaign_id, text)
            elif imgselect_match:
                proposal_id = imgselect_match.group(1)
                slot_index = int(imgselect_match.group(2))
                if not await self._verify_proposal_owner(proposal_id, chat_id):
                    return
                await self._handle_imgselect_reply(
                    chat_id, proposal_id, slot_index, text, **thread_kw
                )
            elif ovdate_match:
                post_id = int(ovdate_match.group(1))
                if not await self._verify_post_owner(post_id, chat_id):
                    return
                await self._handle_overdue_date_reply(chat_id, post_id, text, **thread_kw)
            elif latedate_match:
                post_id = int(latedate_match.group(1))
                if not await self._verify_post_owner(post_id, chat_id):
                    return
                await self._handle_late_date_reply(chat_id, post_id, text, **thread_kw)
            elif timeedit_match:
                proposal_id = timeedit_match.group(1)
                slot_index = int(timeedit_match.group(2))
                if not await self._verify_proposal_owner(proposal_id, chat_id):
                    return
                await self._handle_timeedit_reply(
                    chat_id, proposal_id, slot_index, text, **thread_kw
                )
            elif date_match:
                post_id = int(date_match.group(1))
                if not await self._verify_post_owner(post_id, chat_id):
                    return
                await self._handle_date_reply(chat_id, post_id, text)
            elif text_match:
                post_id = int(text_match.group(1))
                if not await self._verify_post_owner(post_id, chat_id):
                    return
                await self._handle_edit_reply(chat_id, post_id, text)

    async def _handle_link_account(self, chat_id: str, token: str) -> None:
        try:
            linked = await asyncio.to_thread(link_telegram_chat, token, chat_id)
        except Exception as e:
            logger.error(f"Error linking Telegram chat: {e}", exc_info=True)
            linked = False
        confirmation = (
            "✅ Account linked successfully." if linked else "❌ Invalid or expired token."
        )
        async with httpx.AsyncClient() as client:
            await client.post(
                self._bot_url("sendMessage"), json={"chat_id": chat_id, "text": confirmation}
            )

    async def _run_edit_session_with_progress(
        self,
        chat_id: str,
        account_id: int,
        edit_type: str,
        context: dict,
        user_message: str,
        thread_id: Optional[int] = None,
    ):
        """Wraps run_edit_session with a placeholder message that gets edited
        progressively as Hermes calls tools, so the user isn't staring at silence
        for the 15-30s the reasoning loop can take. Mirrors the on_progress pattern
        already used by the web chat's NDJSON stream, adapted to editMessageText."""
        placeholder_id: Optional[int] = None
        steps: list = []
        last_edit_at = 0.0
        last_sent_text: Optional[str] = None

        async with httpx.AsyncClient() as client:
            resp = await self._post_in_thread(
                client,
                "sendMessage",
                thread_id,
                json={
                    "chat_id": chat_id,
                    "text": "🤖 Procesando…",
                },
            )
            if resp.status_code == 200:
                placeholder_id = resp.json().get("result", {}).get("message_id")

        async def on_progress(event: dict) -> None:
            nonlocal last_edit_at, last_sent_text
            if placeholder_id is None:
                return
            label = _PROGRESS_LABELS.get(event.get("tool"), event.get("tool", ""))
            if event.get("type") == "tool_call":
                steps.append(f"🔎 {label}…")
            elif event.get("type") == "tool_result":
                icon = "✅" if event.get("ok") else "⚠️"
                if steps:
                    steps[-1] = f"{icon} {label}"
                else:
                    steps.append(f"{icon} {label}")
            else:
                return

            text = "\n".join(steps)
            if text == last_sent_text:
                return
            now = asyncio.get_event_loop().time()
            if now - last_edit_at < _PROGRESS_EDIT_MIN_INTERVAL:
                return
            async with httpx.AsyncClient() as client:
                resp = await client.post(
                    self._bot_url("editMessageText"),
                    json={
                        "chat_id": chat_id,
                        "message_id": placeholder_id,
                        "text": text,
                    },
                )
                if resp.status_code == 200:
                    last_edit_at = now
                    last_sent_text = text

        result = await run_edit_session(
            account_id=account_id,
            edit_type=edit_type,
            context=context,
            user_message=user_message,
            on_progress=on_progress,
        )

        if placeholder_id is not None:
            final_text = "✅ Listo" if result.resolved else "⚠️ No pude completarlo"
            async with httpx.AsyncClient() as client:
                await client.post(
                    self._bot_url("editMessageText"),
                    json={
                        "chat_id": chat_id,
                        "message_id": placeholder_id,
                        "text": final_text,
                    },
                )

        return result

    async def _reply_edit_session_result(
        self, chat_id: str, result, thread_id: Optional[int] = None
    ) -> None:
        icon = "✅" if result.resolved else "❌"
        async with httpx.AsyncClient() as client:
            await self._post_in_thread(
                client,
                "sendMessage",
                thread_id,
                json={
                    "chat_id": chat_id,
                    "text": f"{icon} {result.message}",
                },
            )

    async def _handle_imgselect_reply(
        self,
        chat_id: str,
        proposal_id: str,
        slot_index: int,
        text: str,
        thread_id: Optional[int] = None,
    ) -> None:
        """Pasa la descripción de imagen del usuario a Hermes, que la resuelve contra la
        lista real de Drive y actualiza el post."""
        supabase = get_supabase_admin_client()
        proposal_res = (
            supabase.table("content_proposals").select("account_id").eq("id", proposal_id).execute()
        )
        account_id = proposal_res.data[0].get("account_id") if proposal_res.data else None

        result = await self._run_edit_session_with_progress(
            chat_id=chat_id,
            account_id=account_id,
            edit_type="IMAGE_SELECT",
            context={"proposal_id": proposal_id, "slot_index": slot_index},
            user_message=text,
            **({"thread_id": thread_id} if thread_id else {}),
        )
        await self._reply_edit_session_result(
            chat_id, result, **({"thread_id": thread_id} if thread_id else {})
        )

    async def _handle_timeedit_reply(
        self,
        chat_id: str,
        proposal_id: str,
        slot_index: int,
        text: str,
        thread_id: Optional[int] = None,
    ) -> None:
        """Pasa la fecha/hora en lenguaje natural del usuario a Hermes, que la interpreta
        y actualiza scheduled_at para el post del slot."""
        supabase = get_supabase_admin_client()
        proposal_res = (
            supabase.table("content_proposals").select("account_id").eq("id", proposal_id).execute()
        )
        account_id = proposal_res.data[0].get("account_id") if proposal_res.data else None

        result = await self._run_edit_session_with_progress(
            chat_id=chat_id,
            account_id=account_id,
            edit_type="TIME",
            context={"proposal_id": proposal_id, "slot_index": slot_index},
            user_message=text,
            **({"thread_id": thread_id} if thread_id else {}),
        )
        await self._reply_edit_session_result(
            chat_id, result, **({"thread_id": thread_id} if thread_id else {})
        )

    async def _handle_edit_reply(self, chat_id: str, post_id: int, new_content: str) -> None:
        supabase = get_supabase_admin_client()
        supabase.table("posts").update({"content": new_content, "status": "draft"}).eq(
            "id", post_id
        ).execute()

        post_result = supabase.table("posts").select("*").eq("id", post_id).execute()
        if post_result.data:
            await self.send_approval_message(post_id, chat_id, post_result.data[0])

    async def send_campaign_approval_card(self, chat_id, campaign: dict) -> None:
        """Sends a single Telegram message with the drafted campaign summary and
        Approve/Reject/Chat inline buttons, mirroring send_proposal_card's header."""
        campaign_id = campaign.get("id")
        title = campaign.get("title", "")
        description = campaign.get("description") or ""
        milestones = campaign.get("milestones") or []
        weekly_focus = campaign.get("weekly_focus") or {}

        lines = [f"🗓 *Propuesta de campaña — {title}*"]
        if description:
            lines.append(description)

        focus_lines = "\n".join(f"  Semana {k}: {v}" for k, v in sorted(weekly_focus.items()) if v)
        if focus_lines:
            lines.append(f"*Enfoque semanal:*\n{focus_lines}")

        if milestones:
            milestone_lines = "\n".join(f"  {m.get('date')}: {m.get('event')}" for m in milestones)
            lines.append(f"*Hitos:*\n{milestone_lines}")

        shot_list = campaign.get("shot_list") or {}
        if isinstance(shot_list, dict):
            shot_lines = []
            for week_key in sorted(
                shot_list.keys(), key=lambda k: (0, int(k)) if str(k).isdigit() else (1, str(k))
            ):
                items = shot_list.get(week_key)
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    fmt = str(item.get("format") or "")
                    fmt_label = _FORMAT_LABELS_ES.get(fmt, fmt).lower() if fmt else ""
                    brief = _md_escape(str(item.get("brief") or ""))
                    shot_lines.append(f"  Semana {week_key}: {fmt_label} — {brief}")
            if shot_lines:
                lines.append("*Fotos que pide Billy:*\n" + "\n".join(shot_lines))

        lines.append("Revísala y decide antes de que empiece el mes.")
        text = "\n\n".join(lines)

        async with httpx.AsyncClient() as client:
            await client.post(
                self._bot_url("sendMessage"),
                json={
                    "chat_id": chat_id,
                    "text": text,
                    "parse_mode": "Markdown",
                    "reply_markup": {
                        "inline_keyboard": [
                            [
                                {
                                    "text": "Aprobar ✅",
                                    "callback_data": f"campaign:approve:{campaign_id}",
                                },
                                {
                                    "text": "Rechazar ❌",
                                    "callback_data": f"campaign:reject:{campaign_id}",
                                },
                                {
                                    "text": "Chat 💬",
                                    "callback_data": f"campaign:chat:{campaign_id}",
                                },
                            ]
                        ]
                    },
                },
            )

    async def _handle_campaign_callback(self, callback_query) -> None:
        data = callback_query.data or ""
        chat_id = str(callback_query.from_user.id)
        message_id = callback_query.message.message_id if callback_query.message else None

        parts = data.split(":", 2)
        if len(parts) < 3:
            return
        action, campaign_id = parts[1], parts[2]

        supabase = get_supabase_admin_client()

        async with httpx.AsyncClient() as client:
            if action == "approve":
                supabase.table("monthly_campaigns").update(
                    {"status": "approved", "resolved_at": datetime.now(timezone.utc).isoformat()}
                ).eq("id", campaign_id).execute()

                if message_id:
                    await client.post(
                        self._bot_url("editMessageText"),
                        json={
                            "chat_id": chat_id,
                            "message_id": message_id,
                            "text": "✅ Campaña aprobada.",
                        },
                    )

            elif action == "reject":
                supabase.table("monthly_campaigns").update(
                    {"status": "rejected", "resolved_at": datetime.now(timezone.utc).isoformat()}
                ).eq("id", campaign_id).execute()

                if message_id:
                    await client.post(
                        self._bot_url("editMessageText"),
                        json={
                            "chat_id": chat_id,
                            "message_id": message_id,
                            "text": "❌ Campaña rechazada — se generará un nuevo borrador.",
                        },
                    )

            elif action == "chat":
                await client.post(
                    self._bot_url("sendMessage"),
                    json={
                        "chat_id": chat_id,
                        "text": f"¿Qué te gustaría ajustar de la campaña?\n#campaignchat_{campaign_id}",
                        "reply_markup": {"force_reply": True, "selective": True},
                    },
                )

    async def _handle_campaign_chat_reply(self, chat_id: str, campaign_id: str, text: str) -> None:
        """Passes the user's natural-language adjustment to Hermes (CAMPAIGN_CHAT edit
        type), replies with the result, and re-sends the force_reply prompt so the
        conversation stays open for further tweaks."""
        supabase = get_supabase_admin_client()
        campaign_res = (
            supabase.table("monthly_campaigns").select("account_id").eq("id", campaign_id).execute()
        )
        account_id = campaign_res.data[0].get("account_id") if campaign_res.data else None

        result = await self._run_edit_session_with_progress(
            chat_id=chat_id,
            account_id=account_id,
            edit_type="CAMPAIGN_CHAT",
            context={"campaign_id": campaign_id},
            user_message=text,
        )
        await self._reply_edit_session_result(chat_id, result)

        async with httpx.AsyncClient() as client:
            await client.post(
                self._bot_url("sendMessage"),
                json={
                    "chat_id": chat_id,
                    "text": f"¿Algo más que ajustar?\n#campaignchat_{campaign_id}",
                    "reply_markup": {"force_reply": True, "selective": True},
                },
            )

    async def _handle_date_reply(self, chat_id: str, post_id: int, date_text: str) -> None:
        """Pasa la fecha en lenguaje natural del usuario a Hermes, que la interpreta y
        actualiza scheduled_at para el post."""
        supabase = get_supabase_admin_client()
        post_res = (
            supabase.table("posts").select("instagram_account_id").eq("id", post_id).execute()
        )
        account_id = post_res.data[0].get("instagram_account_id") if post_res.data else None

        result = await self._run_edit_session_with_progress(
            chat_id=chat_id,
            account_id=account_id,
            edit_type="DATE",
            context={"post_id": post_id},
            user_message=date_text,
        )
        await self._reply_edit_session_result(chat_id, result)

    @staticmethod
    def _status_settings(chat_id: str, post_id: int) -> Optional[dict]:
        """Ajustes de Telegram de la cuenta del post (un chat puede tener varias cuentas);
        sin cuenta en el post, los de la cuenta del chat."""
        supabase = get_supabase_admin_client()
        post_res = (
            supabase.table("posts").select("instagram_account_id").eq("id", post_id).execute()
        )
        owner = (post_res.data[0] if post_res.data else {}).get("instagram_account_id")
        if owner is not None:
            account_res = (
                supabase.table("instagram_accounts")
                .select("id, telegram_settings")
                .eq("id", owner)
                .execute()
            )
        else:
            account_res = (
                supabase.table("instagram_accounts")
                .select("id, telegram_settings")
                .eq("telegram_chat_id", str(chat_id))
                .execute()
            )
        return account_res.data[0].get("telegram_settings") if account_res.data else None

    async def send_status_notification(
        self, chat_id: str, post_id: int, status: str, detail: Optional[str] = None
    ) -> None:
        from services.telegram_review import is_notification_enabled

        settings = await asyncio.to_thread(self._status_settings, chat_id, post_id)
        if not is_notification_enabled(settings, "notify_status"):
            return
        if status == "published":
            text = f"✅ Post #{post_id} published successfully."
            if detail:
                text += f"\n🔗 {detail}"
        elif status == "publish_uncertain":
            text = (
                f"⚠️ Post #{post_id}: Instagram did not answer after receiving it, so it may or may "
                f"not be published. Check Instagram and confirm it in the Planner."
            )
        elif status == "deferred_quota":
            text = (
                f"⏳ Post #{post_id} postponed: Instagram's 24h publishing limit reached. "
                f"It will be retried every hour."
            )
        elif status == "token_invalid":
            text = (
                f"🔑 Post #{post_id} was not published: Instagram rejected the account's token. "
                f"Reconnect the account in SocialLab and reschedule the post."
            )
        else:
            text = f"❌ Post #{post_id} failed to publish."
            if detail:
                text += f"\nDetail: {detail}"

        async with httpx.AsyncClient() as client:
            await client.post(self._bot_url("sendMessage"), json={"chat_id": chat_id, "text": text})

    async def send_overdue_notification(
        self,
        chat_id: str,
        post_id: int,
        when_label: str,
        hours_late: float,
        reason: Optional[str] = None,
    ) -> None:
        """Aviso de un post programado que no se publicó y lleva demasiado retraso (AD-6).
        Lanza si Telegram no lo acepta, para que el barrido lo reintente (AD-13.5)."""
        from services.telegram_review import is_notification_enabled

        settings = await asyncio.to_thread(self._status_settings, chat_id, post_id)
        if not is_notification_enabled(settings, "notify_status"):
            return
        text = (
            f"⏰ Post #{post_id} programado para {when_label} no se publicó y lleva "
            f"{hours_late:.0f} h de retraso. ¿Qué hago con él?"
        )
        if reason:
            text += f"\nMotivo: {reason}."
        keyboard = {
            "inline_keyboard": [
                [
                    {"text": "🚀 Publicar", "callback_data": f"ov:{post_id}:pn"},
                    {"text": "✂️ Omitir", "callback_data": f"ov:{post_id}:sk"},
                    {"text": "📅 Reprogramar", "callback_data": f"ov:{post_id}:rs"},
                ]
            ]
        }
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self._bot_url("sendMessage"),
                json={"chat_id": chat_id, "text": text, "reply_markup": keyboard},
            )
            if response.status_code >= 400:
                raise RuntimeError(f"Telegram respondió {response.status_code} en sendMessage")
            if response.json().get("ok") is False:
                raise RuntimeError(f"Telegram rechazó el aviso del post {post_id}")

    async def send_reconnect_reminder(self, chat_id: str, username: str, days_left: int) -> None:
        account = f"@{username}" if username else "your Instagram account"
        text = (
            f"🔑 Reconnect {account} in SocialLab within {days_left} "
            f"day{'s' if days_left != 1 else ''}: Instagram stops sharing its data after that "
            f"and scheduled posts, sync and metrics will stop working."
        )
        async with httpx.AsyncClient() as client:
            await client.post(self._bot_url("sendMessage"), json={"chat_id": chat_id, "text": text})

    async def send_timezone_mismatch_alert(
        self, chat_id: str, username: str, account_tz: str, app_tz: str
    ) -> None:
        account = f"@{username}" if username else "Your Instagram account"
        text = (
            f"🕐 {account} is on {account_tz}, but SocialLab runs its daily tasks on {app_tz}, "
            f"so they arrive at the wrong hour. Change APP_TIMEZONE on the server to {account_tz}."
        )
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self._bot_url("sendMessage"), json={"chat_id": chat_id, "text": text}
            )
            if response.status_code >= 400:
                raise RuntimeError(f"Telegram respondió {response.status_code} en sendMessage")

    async def _download_drive_image(self, user_id: str, file_id: str) -> Optional[bytes]:
        """Downloads a Google Drive file as bytes. Runs the sync Drive API in a thread executor."""
        import io
        from googleapiclient.http import MediaIoBaseDownload

        def _sync() -> Optional[bytes]:
            try:
                from services.google_drive_connector import get_drive_connector

                drive = get_drive_connector(user_id)
                fh = io.BytesIO()
                dl = MediaIoBaseDownload(fh, drive.service.files().get_media(fileId=file_id))
                done = False
                while not done:
                    _, done = dl.next_chunk()
                return fh.getvalue()
            except Exception as e:
                logger.error(f"Drive image download failed for {file_id}: {e}")
                return None

        return await asyncio.get_event_loop().run_in_executor(None, _sync)

    @staticmethod
    def _prepare_telegram_photo(image_bytes: bytes) -> Optional[bytes]:
        """Copia reducida solo para la vista previa de Telegram (sendPhoto: ≤ 10 MB y
        ancho + alto ≤ 10000). El original de Drive no se toca: es el que se publica."""
        import io
        from services.post_media import open_image

        try:
            img = open_image(image_bytes)
            img.thumbnail((TELEGRAM_PHOTO_MAX_SIDE, TELEGRAM_PHOTO_MAX_SIDE))
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=85)
            return out.getvalue()
        except Exception as e:
            logger.warning(f"No se pudo preparar la imagen para Telegram: {e}")
            return None

    async def _make_request(self, method: str, payload: dict, files: Optional[dict] = None) -> dict:
        """Llamada al Bot API. Devuelve el JSON de Telegram, o `{"ok": False, ...}` si falla
        (nunca lanza: un aviso fallido no debe romper el resto del flujo)."""
        try:
            async with httpx.AsyncClient() as client:
                if files:
                    data = {
                        k: json.dumps(v) if isinstance(v, (dict, list)) else v
                        for k, v in payload.items()
                    }
                    resp = await client.post(
                        self._bot_url(method),
                        data=data,
                        files=files,
                        timeout=TELEGRAM_UPLOAD_TIMEOUT_SECONDS,
                    )
                else:
                    resp = await client.post(self._bot_url(method), json=payload)
            body = resp.json() if resp.status_code == 200 else {}
            if resp.status_code != 200:
                logger.warning(f"Telegram {method} HTTP {resp.status_code}: {resp.text[:200]}")
                return {"ok": False, "status": resp.status_code}
            return body if isinstance(body, dict) else {"ok": True}
        except Exception as e:
            logger.warning(f"Telegram {method} falló: {e}")
            return {"ok": False, "error": str(e)}

    async def _send_card_message(
        self,
        method: str,
        payload: dict,
        files: Optional[dict] = None,
        thread_id: Optional[int] = None,
        fallback_chat_id: Optional[str] = None,
    ) -> dict:
        """Envío a un destino con tema; si Telegram lo rechaza reintenta en el chat principal (AD-5)."""
        if thread_id:
            payload = {**payload, "message_thread_id": thread_id}
        result = await self._make_request(method, payload, files)
        if not result.get("ok") and thread_id and result.get("status") == 400:
            logger.warning(f"Tema {thread_id} rechazado; se reenvía {method} al chat principal")
            retry = {k: v for k, v in payload.items() if k != "message_thread_id"}
            if fallback_chat_id:
                retry["chat_id"] = fallback_chat_id
            result = await self._make_request(method, retry, files)
        return result

    @staticmethod
    def _thread_kwargs(message) -> dict:
        """{"thread_id": n} si el mensaje está en un tema de supergrupo; {} si no (o si es un mock)."""
        raw = getattr(message, "message_thread_id", None) if message is not None else None
        return (
            {"thread_id": raw}
            if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0
            else {}
        )

    @staticmethod
    def _slot_get(slot, key: str, default=None):
        return (
            getattr(slot, key, default)
            if hasattr(slot, key)
            else (slot.get(key, default) if isinstance(slot, dict) else default)
        )

    @staticmethod
    def _slot_structures(supabase, slots: list) -> dict:
        """(estructura, formato) de cada slot: la del propio slot o la del post (`content_structure`)."""
        get = TelegramService._slot_get
        result: dict = {}
        missing: dict = {}
        for i, s in enumerate(slots):
            fmt = get(s, "content_format") or get(s, "post_type") or "post"
            inline = get(s, "content_structure")
            if inline:
                result[i] = (inline, fmt)
            elif get(s, "post_id"):
                missing[i] = get(s, "post_id")
            else:
                result[i] = (None, fmt)
        if missing:
            try:
                rows = (
                    supabase.table("posts")
                    .select("id, content_structure, content_format")
                    .in_("id", list(missing.values()))
                    .execute()
                    .data
                    or []
                )
                by_id = {r["id"]: r for r in rows}
            except Exception as e:
                logger.warning(f"No se pudo leer la estructura de los posts de la propuesta: {e}")
                by_id = {}
            for i, pid in missing.items():
                row = by_id.get(pid) or {}
                fmt = row.get("content_format") or get(slots[i], "post_type") or "post"
                result[i] = (row.get("content_structure"), fmt)
        return result

    async def _fetch_photo(
        self, user_id: Optional[str], drive_id: Optional[str], url: Optional[str]
    ):
        """Foto lista para Telegram: `bytes` (Drive, reducida), `str` (URL) o None. Si ya hay URL
        (recorte guardado o media_url) se usa directamente sin descargar de Drive; si no, descarga de Drive."""
        if url:
            return url, None
        if drive_id and user_id:
            try:
                original = await asyncio.wait_for(
                    self._download_drive_image(user_id, drive_id), timeout=30
                )
            except Exception as e:
                logger.warning(f"Descarga de Drive {drive_id} fallida: {e}")
                original = None
            if original:
                prepared = await asyncio.to_thread(self._prepare_telegram_photo, original)
                if prepared:
                    return prepared, original
        return (url, None) if url else (None, None)

    async def _slot_photos(self, slot, structure, fmt: str, user_id: Optional[str]) -> tuple:
        """(fotos, original, originals): lista de fotos del día (varias solo en un carrusel con ≥2 láminas
        con imagen) y los originales de Drive de la portada y láminas (para el recorte del feed)."""
        get = self._slot_get
        slides = (
            (structure or {}).get("slides")
            if fmt == "carousel" and isinstance(structure, dict)
            else None
        )
        if slides and len(slides) >= 2:

            async def _fetch_slide(i: int, sl: Any) -> tuple:
                if not isinstance(sl, dict):
                    return i, None, None
                photo, orig = await self._fetch_photo(
                    user_id, sl.get("drive_file_id"), sl.get("media_url")
                )
                return i, photo, orig

            fetched = await asyncio.gather(
                *[_fetch_slide(i, sl) for i, sl in enumerate(slides[:MAX_CAROUSEL_PHOTOS])]
            )
            photos = [photo for _, photo, _ in fetched if photo]
            originals = [(i, orig) for i, _, orig in fetched if orig]
            if len(photos) >= 2:
                first_orig = fetched[0][2] if fetched else None
                return photos, first_orig, originals
        photo, original = await self._fetch_photo(
            user_id, get(slot, "image_id"), get(slot, "media_url")
        )
        return ([photo] if photo else []), original, ([original] if original else [])

    def _slot_keyboard_es(
        self, proposal_id: str, slots: list, index: int, local_times: dict, approved: bool = False
    ) -> dict:
        """Selector de días (el activo con •) + acciones del día + acciones de la semana, en español."""
        days = []
        for i, s in enumerate(slots):
            local = local_times.get(i)
            if local:
                wday = WEEKDAYS_ES[local.weekday()][:3].title()
                time_str = local.strftime("%H:%M")
                label = f"{wday} {local.day} · {time_str}"
            else:
                label = _day_es(self._slot_get(s, "day", ""))[:3].title()
            days.append(
                {
                    "text": f"• {label}" if i == index else label,
                    "callback_data": f"pv:{proposal_id}:{i}",
                }
            )

        day_rows = [days[j : j + 3] for j in range(0, len(days), 3)]
        base = f"slot:{proposal_id}:{index}"
        if approved:
            # Día ya aprobado: solo se puede navegar o deshacer la aprobación
            return {
                "inline_keyboard": [
                    *day_rows,
                    [{"text": "↩️ Deshacer aprobación", "callback_data": f"{base}:unapprove"}],
                ]
            }
        return {
            "inline_keyboard": [
                *day_rows,
                [
                    {"text": "🔄 Regenerar", "callback_data": f"{base}:regen"},
                    {"text": "✂️ Omitir", "callback_data": f"{base}:skip"},
                ],
                [
                    {"text": "🖼 Cambiar foto", "callback_data": f"{base}:change_image"},
                    {"text": "📎 Adjuntar foto", "callback_data": f"{base}:swap"},
                ],
                [{"text": "🕐 Cambiar fecha/hora", "callback_data": f"{base}:request_time"}],
                [
                    {"text": "🎬 Formato", "callback_data": f"{base}:change_type"},
                    {"text": "✅ Aprobar día", "callback_data": f"{base}:approve"},
                ],
                [
                    {
                        "text": "Aprobar semana completa ✅",
                        "callback_data": f"proposal:approve:{proposal_id}",
                    },
                    {"text": "Rechazar ❌", "callback_data": f"proposal:reject:{proposal_id}"},
                ],
            ]
        }

    @staticmethod
    def _slot_is_approved(supabase, slots: list, index: int) -> bool:
        """El día está aprobado si su post ya está programado o publicado."""
        post_id = TelegramService._slot_get(slots[index], "post_id")
        if not post_id or supabase is None:
            return False
        try:
            rows = supabase.table("posts").select("status").eq("id", post_id).execute().data or []
        except Exception as e:
            logger.warning(f"No se pudo leer el estado del post {post_id}: {e}")
            return False
        return bool(rows) and rows[0].get("status") in ("scheduled", "published")

    @staticmethod
    def _proposal_conflict_warning(supabase, proposal_id: str, slots: list) -> Optional[str]:
        if not supabase or not proposal_id:
            return None
        try:
            # El aviso guardado por el Editorial ya incluye el de días fijos y el del
            # hueco movido por fecha pasada (AD-10)
            sessions = (
                supabase.table("workshop_sessions")
                .select("metadata")
                .eq("workshop_type", WorkshopType.EDITORIAL_PLANNER.value)
                .eq("metadata->>proposal_id", str(proposal_id))
                .execute()
                .data
                or []
            )
            saved = next(
                (
                    w
                    for w in (
                        (r.get("metadata") or {}).get("schedule_conflict_warning") for r in sessions
                    )
                    if w
                ),
                None,
            )
            if saved:
                return saved
        except Exception as e:
            logger.warning(
                f"No se pudo leer el aviso de la sesión Editorial de la propuesta {proposal_id}: {e}"
            )
        try:
            prop_row = (
                supabase.table("content_proposals")
                .select("account_id")
                .eq("id", proposal_id)
                .execute()
            )
            if prop_row.data and prop_row.data[0].get("account_id"):
                acc_row = (
                    supabase.table("instagram_accounts")
                    .select("*")
                    .eq("id", prop_row.data[0]["account_id"])
                    .execute()
                )
                if acc_row.data:
                    from services.hermes.prompts import schedule_conflict_warning

                    return schedule_conflict_warning(acc_row.data[0], len(slots))
        except Exception as e:
            logger.warning(
                f"No se pudo verificar conflicto de horario para propuesta {proposal_id}: {e}"
            )
        return None

    async def _render_slot(
        self,
        supabase,
        proposal_id: str,
        slots: list,
        index: int,
        user_id: Optional[str],
        local_times: dict,
        structures: dict,
        with_photos: bool = True,
    ) -> dict:
        structure, fmt = structures.get(index, (None, "post"))
        approved = await asyncio.to_thread(self._slot_is_approved, supabase, slots, index)
        conflict_warning = await asyncio.to_thread(
            self._proposal_conflict_warning, supabase, proposal_id, slots
        )
        total = len(slots)
        banner = (
            f"🔔 {total} días para revisar · pulsa un día para ver sus fotos y recortes"
            if total > 1
            else "🔔 1 día para revisar"
        )
        if approved:
            banner = f"✅ Aprobado y programado\n{banner}"
        if conflict_warning:
            banner = f"⚠️ {conflict_warning}\n{banner}"
        header = f"{banner}\n━━━━━━━━━━━━━━\n📅 Propuesta semanal de contenido"
        if local_times:
            header += f" ({self._week_range([t.date() for t in local_times.values()])})"
        caption = format_slot_caption(
            {
                **(slots[index] if isinstance(slots[index], dict) else slots[index].model_dump()),
                "content_format": fmt,
            },
            structure,
            local_times.get(index),
            header=header,
        )
        photos, original, originals = (
            await self._slot_photos(slots[index], structure, fmt, user_id)
            if with_photos
            else ([], None, [])
        )
        total_slides = (
            len((structure or {}).get("slides") or [])
            if fmt == "carousel" and isinstance(structure, dict)
            else 1
        )
        return {
            "caption": caption,
            "photos": photos,
            "original": original,
            "originals": originals,
            "format": fmt,
            "approved": approved,
            "total_slides": total_slides,
            "keyboard": self._slot_keyboard_es(proposal_id, slots, index, local_times, approved),
        }

    async def _refresh_card(
        self, supabase, proposal_id: str, index: int, chat_id: str, message_id: Optional[int]
    ) -> None:
        """Reescribe texto y botones de la tarjeta vigente (sin tocar las fotos) para reflejar el estado del día."""
        if not message_id:
            return
        prop = await asyncio.to_thread(
            lambda: (
                supabase.table("content_proposals")
                .select("slots, account_id")
                .eq("id", proposal_id)
                .execute()
            )
        )
        if not prop.data:
            return
        slots = prop.data[0].get("slots") or []
        if index >= len(slots):
            return
        local_times = await asyncio.to_thread(self._slot_datetimes, supabase, proposal_id, slots)
        structures = await asyncio.to_thread(self._slot_structures, supabase, slots)
        view = await self._render_slot(
            supabase, proposal_id, slots, index, None, local_times, structures, with_photos=False
        )
        kb = {"inline_keyboard": view["keyboard"]["inline_keyboard"]}
        res = await self._make_request(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": view["caption"],
                "reply_markup": kb,
            },
        )
        if not res.get("ok"):
            await self._make_request(
                "editMessageCaption",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "caption": view["caption"],
                    "reply_markup": kb,
                },
            )

    @staticmethod
    def _photo_files(photo, name: str = "photo") -> tuple:
        """(valor `photo`/`media`, files) para una foto en bytes o URL."""
        if isinstance(photo, bytes):
            return f"attach://{name}", {name: (f"{name}.jpg", photo, "image/jpeg")}
        return photo, None

    async def _deliver_slot(
        self,
        chat_id: str,
        proposal_id: str,
        view: dict,
        thread_id: Optional[int] = None,
        fallback_chat_id: Optional[str] = None,
    ) -> Optional[str]:
        """Envía el día como mensaje nuevo: foto + botones, álbum + mensaje de control, o texto.
        Devuelve el message_id del mensaje con botones."""
        base = {"chat_id": chat_id}
        kb = {"inline_keyboard": view["keyboard"]["inline_keyboard"]}
        photos = view["photos"]
        album_ids: List[int] = []
        if len(photos) >= 2:
            media, files = [], {}
            for n, photo in enumerate(photos):
                ref, f = self._photo_files(photo, f"photo{n}")
                media.append({"type": "photo", "media": ref})
                files.update(f or {})
            send_kwargs = (
                (files or None, thread_id, fallback_chat_id)
                if (thread_id or fallback_chat_id)
                else (files or None,)
            )
            album = await self._send_card_message(
                "sendMediaGroup", {**base, "media": media}, *send_kwargs
            )
            if not album.get("ok"):
                logger.warning(f"Telegram rechazó el álbum de la propuesta {proposal_id}")
            else:
                res = album.get("result")
                if isinstance(res, list):
                    for m in res:
                        mid = (
                            m.get("message_id")
                            if isinstance(m, dict)
                            else getattr(m, "message_id", None)
                        )
                        if mid is not None:
                            album_ids.append(mid)
            send_msg_kwargs = (
                (None, thread_id, fallback_chat_id) if (thread_id or fallback_chat_id) else (None,)
            )
            result = await self._send_card_message(
                "sendMessage",
                {**base, "text": view["caption"], "reply_markup": kb},
                *send_msg_kwargs,
            )
        else:
            result = {"ok": False}
            if photos:
                ref, files = self._photo_files(photos[0])
                send_photo_kwargs = (
                    (files, thread_id, fallback_chat_id)
                    if (thread_id or fallback_chat_id)
                    else (files,)
                )
                result = await self._send_card_message(
                    "sendPhoto",
                    {**base, "photo": ref, "caption": view["caption"], "reply_markup": kb},
                    *send_photo_kwargs,
                )
            if not result.get("ok"):
                send_msg_kwargs = (
                    (None, thread_id, fallback_chat_id)
                    if (thread_id or fallback_chat_id)
                    else (None,)
                )
                result = await self._send_card_message(
                    "sendMessage",
                    {**base, "text": view["caption"], "reply_markup": kb},
                    *send_msg_kwargs,
                )
        view["album_message_ids"] = album_ids
        msg_id = (result.get("result") or {}).get("message_id") if result.get("ok") else None
        return str(msg_id) if msg_id else None

    async def send_proposal_card(
        self,
        chat_id: str,
        proposal_id: str,
        slots: list,
        user_id: str = None,
        strategy_url: Optional[str] = None,
        thread_id: Optional[int] = None,
        fallback_chat_id: Optional[str] = None,
    ) -> None:
        """Un solo mensaje con el primer día (AD-1); el resto se ve con los botones `pv:`."""
        if not slots:
            return
        supabase = get_supabase_admin_client()
        local_times = await asyncio.to_thread(self._slot_datetimes, supabase, proposal_id, slots)
        structures = await asyncio.to_thread(self._slot_structures, supabase, slots)
        view = await self._render_slot(
            supabase, proposal_id, slots, 0, user_id, local_times, structures
        )
        msg_id = await self._deliver_slot(chat_id, proposal_id, view, thread_id, fallback_chat_id)
        if msg_id:
            update_payload = {"telegram_message_id": msg_id}
            if view.get("album_message_ids"):
                update_payload["album_message_ids"] = view["album_message_ids"]
            await asyncio.to_thread(
                lambda: (
                    supabase.table("content_proposals")
                    .update(update_payload)
                    .eq("id", proposal_id)
                    .execute()
                )
            )
        if strategy_url:
            await self._send_card_message(
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": f"💡 Billy tiene sugerencias para tu estrategia: {strategy_url}",
                },
                None,
                thread_id,
                fallback_chat_id,
            )
        if view.get("format") in FEED_FORMATS:
            async with httpx.AsyncClient() as client:
                day_name = _day_es(self._slot_get(slots[0], "day", ""))
                originals = view.get("originals") or (
                    [view["original"]] if view.get("original") else []
                )
                for slide_idx, item in enumerate(originals):
                    real_idx, orig = item if isinstance(item, tuple) else (slide_idx, item)
                    if orig:
                        await self._request_feed_crop(
                            client,
                            chat_id,
                            proposal_id,
                            0,
                            day_name,
                            orig,
                            slide=real_idx,
                            total=view.get("total_slides"),
                            thread_id=thread_id,
                        )

    async def _handle_preview_callback(self, callback_query) -> None:
        """`pv:<propuesta>:<i>`: muestra otro día en el mismo mensaje (AD-1)."""
        parts = (callback_query.data or "").split(":")
        if len(parts) != 3 or not parts[2].isdigit():
            return
        proposal_id, index = parts[1], int(parts[2])
        message = callback_query.message
        chat_id = str(message.chat.id) if message else str(callback_query.from_user.id)
        message_id = message.message_id if message else None
        # Tema de supergrupo de la tarjeta: los reenvíos y recortes van al mismo tema
        thread_id = self._thread_kwargs(message).get("thread_id")

        # Ignorar si el usuario pulsó el día que ya está seleccionado
        markup = getattr(message, "reply_markup", None) if message else None
        rows = (
            markup.get("inline_keyboard")
            if isinstance(markup, dict)
            else getattr(markup, "inline_keyboard", None)
        )
        if rows:
            for row in rows:
                for btn in row:
                    btn_cb = getattr(btn, "callback_data", None) or (
                        btn.get("callback_data") if isinstance(btn, dict) else None
                    )
                    btn_txt = getattr(btn, "text", None) or (
                        btn.get("text") if isinstance(btn, dict) else ""
                    )
                    if btn_cb == callback_query.data and btn_txt.startswith("•"):
                        return

        supabase = get_supabase_admin_client()
        prop = await asyncio.to_thread(
            lambda: supabase.table("content_proposals").select("*").eq("id", proposal_id).execute()
        )
        if not prop.data:
            return
        slots = prop.data[0].get("slots") or []
        if index >= len(slots):
            return
        stored_id = prop.data[0].get("telegram_message_id")
        if message_id and stored_id and str(message_id) != str(stored_id):
            # Tarjeta antigua: la vigente es otra; ignorar evita reenviar el día por cada pulsación
            return
        user_id = await asyncio.to_thread(
            self._account_user_id, supabase, prop.data[0].get("account_id")
        )
        local_times = await asyncio.to_thread(self._slot_datetimes, supabase, proposal_id, slots)
        structures = await asyncio.to_thread(self._slot_structures, supabase, slots)
        view = await self._render_slot(
            supabase, proposal_id, slots, index, user_id, local_times, structures
        )

        kb = {"inline_keyboard": view["keyboard"]["inline_keyboard"]}
        photos = view["photos"]
        edited = False
        old_album_ids = prop.data[0].get("album_message_ids") or []
        if not old_album_ids:
            if message_id and len(photos) == 1:
                ref, files = self._photo_files(photos[0])
                res = await self._make_request(
                    "editMessageMedia",
                    {
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "media": {"type": "photo", "media": ref, "caption": view["caption"]},
                        "reply_markup": kb,
                    },
                    files,
                )
                edited = bool(res.get("ok"))
            elif message_id and not photos:
                res = await self._make_request(
                    "editMessageText",
                    {
                        "chat_id": chat_id,
                        "message_id": message_id,
                        "text": view["caption"],
                        "reply_markup": kb,
                    },
                )
                edited = bool(res.get("ok"))
        if not edited:
            # Álbum (no editable) o mensaje de otro tipo: se envía el día completo de nuevo
            new_msg_id = await self._deliver_slot(chat_id, proposal_id, view, thread_id)
            if new_msg_id:
                update_payload = {"telegram_message_id": new_msg_id}
                if view.get("album_message_ids"):
                    update_payload["album_message_ids"] = view["album_message_ids"]
                elif old_album_ids:
                    update_payload["album_message_ids"] = []
                await asyncio.to_thread(
                    lambda: (
                        supabase.table("content_proposals")
                        .update(update_payload)
                        .eq("id", proposal_id)
                        .execute()
                    )
                )
                if message_id:
                    try:
                        await self._make_request(
                            "deleteMessage", {"chat_id": chat_id, "message_id": message_id}
                        )
                    except Exception:
                        pass
                for album_mid in old_album_ids:
                    try:
                        await self._make_request(
                            "deleteMessage", {"chat_id": chat_id, "message_id": album_mid}
                        )
                    except Exception:
                        pass
        if view.get("format") in FEED_FORMATS:
            async with httpx.AsyncClient() as client:
                day_name = _day_es(self._slot_get(slots[index], "day", ""))
                originals = view.get("originals") or (
                    [view["original"]] if view.get("original") else []
                )
                for slide_idx, item in enumerate(originals):
                    real_idx, orig = item if isinstance(item, tuple) else (slide_idx, item)
                    if orig:
                        await self._request_feed_crop(
                            client,
                            chat_id,
                            proposal_id,
                            index,
                            day_name,
                            orig,
                            slide=real_idx,
                            total=view.get("total_slides"),
                            thread_id=thread_id,
                        )

    @staticmethod
    def _slot_datetimes(supabase, proposal_id: str, slots: list) -> dict:
        """Fecha y hora local (zona efectiva de la cuenta) de cada slot, por índice."""
        try:
            get = TelegramService._slot_get
            post_ids = {i: get(s, "post_id") for i, s in enumerate(slots)}
            ids = [p for p in post_ids.values() if p]
            tz = None
            by_id: dict = {}
            if ids:
                prop = (
                    supabase.table("content_proposals")
                    .select("account_id")
                    .eq("id", proposal_id)
                    .execute()
                )
                account = {}
                if prop.data:
                    acc = (
                        supabase.table("instagram_accounts")
                        .select("primary_timezone, detected_timezone")
                        .eq("id", prop.data[0].get("account_id"))
                        .execute()
                    )
                    account = acc.data[0] if acc.data else {}
                tz = effective_timezone(account)
                posts = supabase.table("posts").select("id, scheduled_at").in_("id", ids).execute()
                by_id = {p["id"]: p.get("scheduled_at") for p in (posts.data or [])}
            result = {}
            for i, s in enumerate(slots):
                raw = by_id.get(post_ids[i]) or get(s, "scheduled_at")
                if raw:
                    parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                    result[i] = to_local(parsed, tz) if tz else parsed
            return result
        except Exception as e:
            logger.warning(f"No se pudieron calcular las fechas de la propuesta {proposal_id}: {e}")
            return {}

    @staticmethod
    def _week_range(dates) -> str:
        first, last = min(dates), max(dates)
        if first == last:
            return f"{first.day} {MONTHS_ES[first.month - 1]}"
        if first.month == last.month:
            return f"{first.day}–{last.day} {MONTHS_ES[first.month - 1]}"
        return f"{first.day} {MONTHS_ES[first.month - 1]} – {last.day} {MONTHS_ES[last.month - 1]}"

    @staticmethod
    def _parse_crop_action(action: str) -> Tuple[str, int, int]:
        """Parsea la acción de recorte: name:anchor:slide, name:anchor, o name.
        Devuelve (name, anchor, slide). Anchor por defecto 50, slide por defecto 0."""
        parts = action.split(":")
        name = parts[0]
        anchor = 50
        slide = 0
        if len(parts) >= 2 and parts[1] != "":
            try:
                anchor = int(parts[1])
            except ValueError:
                anchor = 50
        if len(parts) >= 3 and parts[2] != "":
            try:
                slide = int(parts[2])
            except ValueError:
                slide = 0
        return name, anchor, slide

    @staticmethod
    def _crop_keyboard(
        proposal_id: str, slot_index: int, anchor: int, horizontal: bool, slide: int = 0
    ) -> dict:
        """Botones del recorte propuesto: el encuadre que se ve viaja en el callback_data."""
        base = f"slot:{proposal_id}:{slot_index}"
        less_label, more_label = (
            ("⬅️ Más a la izquierda", "➡️ Más a la derecha")
            if horizontal
            else ("⬆️ Más arriba", "⬇️ Más abajo")
        )
        move_row = []
        if anchor > 0:
            move_row.append(
                {
                    "text": less_label,
                    "callback_data": f"{base}:crop_view:{max(0, anchor - CROP_ANCHOR_STEP)}:{slide}",
                }
            )
        if anchor < 100:
            move_row.append(
                {
                    "text": more_label,
                    "callback_data": f"{base}:crop_view:{min(100, anchor + CROP_ANCHOR_STEP)}:{slide}",
                }
            )
        rows = [
            [{"text": "✅ Usar este recorte", "callback_data": f"{base}:crop_ok:{anchor}:{slide}"}]
        ]
        if move_row:
            rows.append(move_row)
        rows.append([{"text": "✂️ Recortaré yo", "callback_data": f"{base}:crop_manual::{slide}"}])
        return {"inline_keyboard": rows}

    @staticmethod
    def _crop_preview(original: bytes, anchor: int) -> Optional[bytes]:
        """Recorte para el feed listo para sendPhoto (reducido solo si Telegram no lo admite)."""
        cropped = crop_to_feed(original, anchor / 100)
        if cropped is None:
            return None
        width, height = image_size(cropped)
        if len(cropped) > TELEGRAM_PHOTO_MAX_BYTES or width + height > TELEGRAM_PHOTO_MAX_SUM_SIDES:
            return TelegramService._prepare_telegram_photo(cropped)
        return cropped

    @staticmethod
    def _crop_caption(
        day: str,
        width: int,
        height: int,
        ratio: str,
        crop_w: int,
        crop_h: int,
        slide: int = 0,
        total: Optional[int] = None,
    ) -> str:
        if total and total > 1:
            slide_suffix = f" (Lámina {slide + 1} de {total})"
        elif slide > 0:
            slide_suffix = f" (Lámina {slide + 1} de {total if total else 'N'})"
        else:
            slide_suffix = ""
        return (
            f"✂️ La foto de {day}{slide_suffix} mide {width}x{height} px y no cabe en el feed de Instagram "
            f"(admite de 4:5 a 1.91:1).\n"
            f"Te propongo este recorte a {ratio} ({crop_w}x{crop_h} px, máxima resolución)."
        )

    async def _request_feed_crop(
        self,
        client: httpx.AsyncClient,
        chat_id: str,
        proposal_id: str,
        slot_index: int,
        day: str,
        original: bytes,
        slide: int = 0,
        total: Optional[int] = None,
        thread_id: Optional[int] = None,
    ) -> None:
        """Si la foto no cabe en el feed (4:5 a 1.91:1), envía el recorte propuesto (centrado) con
        botones para usarlo, mover el encuadre o recortar a mano."""
        try:
            width, height = image_size(original)
            target = feed_crop_target(width, height)
            if not target:
                return
            preview = await asyncio.to_thread(self._crop_preview, original, 50)
        except Exception as e:
            logger.warning(
                f"No se pudo comprobar la proporción del slot {slot_index} de {proposal_id}: {e}"
            )
            return

        ratio, crop_w, crop_h = target
        if preview:
            horizontal = width / height > 1
            resp = await self._post_in_thread(
                client,
                "sendPhoto",
                thread_id,
                data={
                    "chat_id": chat_id,
                    "caption": self._crop_caption(
                        day, width, height, ratio, crop_w, crop_h, slide=slide, total=total
                    ),
                    "reply_markup": json.dumps(
                        self._crop_keyboard(proposal_id, slot_index, 50, horizontal, slide=slide)
                    ),
                },
                files={"photo": (f"recorte_{day}_{slide}.jpg", preview, "image/jpeg")},
            )
            if resp.status_code == 200:
                return
            logger.warning(
                f"Telegram rechazó el recorte del slot {slot_index} de {proposal_id} (HTTP {resp.status_code}): {resp.text[:200]}"
            )
        # Sin vista previa: el usuario recorta él mismo el original
        await self._send_original_for_manual_crop(
            client,
            chat_id,
            proposal_id,
            slot_index,
            day,
            original,
            slide=slide,
            total=total,
            thread_id=thread_id,
        )

    async def _post_in_thread(
        self, client: httpx.AsyncClient, method: str, thread_id: Optional[int], **kwargs
    ):
        """POST a Telegram en el tema indicado; si Telegram rechaza el tema (400) se reintenta sin él (AD-5)."""
        if not thread_id:
            return await client.post(self._bot_url(method), **kwargs)
        key = "json" if "json" in kwargs else "data"
        with_thread = {**kwargs, key: {**kwargs[key], "message_thread_id": thread_id}}
        resp = await client.post(self._bot_url(method), **with_thread)
        if resp.status_code == 400:
            logger.warning(f"Tema {thread_id} rechazado; se reenvía {method} sin tema")
            resp = await client.post(self._bot_url(method), **kwargs)
        return resp

    async def _send_original_for_manual_crop(
        self,
        client: httpx.AsyncClient,
        chat_id: str,
        proposal_id: str,
        slot_index: int,
        day: str,
        original: bytes,
        slide: int = 0,
        total: Optional[int] = None,
        thread_id: Optional[int] = None,
    ) -> None:
        """Original como archivo visible en Telegram (.jpg) para que el usuario lo recorte y responda."""
        width, height = image_size(original)
        target = feed_crop_target(width, height)
        ext = image_extension(original)
        if ext not in ("jpg", "png"):
            # HEIC y otros formatos no se previsualizan en Telegram: se envía el mismo contenido como JPEG
            original = await asyncio.to_thread(
                to_jpeg, open_image(original), TELEGRAM_DOCUMENT_MAX_BYTES
            )
            ext = "jpg"
        ratio_hint = (
            f"Recórtala a {target[0]}: {target[1]}x{target[2]} px para conservar la máxima resolución, "
            if target
            else ""
        )
        if total and total > 1:
            slide_suffix = f" (Lámina {slide + 1} de {total})"
        elif slide > 0:
            slide_suffix = f" (Lámina {slide + 1} de {total if total else 'N'})"
        else:
            slide_suffix = ""
        slide_tag = f"_{slide}" if slide > 0 else ""
        text = (
            f"✂️ La foto de {day}{slide_suffix} mide {width}x{height} px y no cabe en el feed de Instagram "
            f"(admite de 4:5 a 1.91:1).\n"
            f"{ratio_hint}y responde a este mensaje con la foto recortada enviada como archivo.\n"
            f"#slot_swap_{proposal_id}_{slot_index}{slide_tag}"
        )
        reply_markup = {"force_reply": True, "selective": True}
        if len(original) <= TELEGRAM_DOCUMENT_MAX_BYTES:
            resp = await self._post_in_thread(
                client,
                "sendDocument",
                thread_id,
                data={
                    "chat_id": chat_id,
                    "caption": text,
                    "reply_markup": json.dumps(reply_markup),
                },
                files={
                    "document": (
                        f"original_{day}{slide_tag}.{ext}",
                        original,
                        "image/jpeg" if ext == "jpg" else "image/png",
                    )
                },
            )
            if resp.status_code == 200:
                return
            logger.warning(
                f"Telegram rechazó el original del slot {slot_index} de {proposal_id} (HTTP {resp.status_code}): {resp.text[:200]}"
            )
        # Sin el archivo adjunto: el usuario recorta la foto desde su carpeta de Drive
        await self._post_in_thread(
            client,
            "sendMessage",
            thread_id,
            json={
                "chat_id": chat_id,
                "text": text,
                "reply_markup": reply_markup,
            },
        )

    @staticmethod
    def _slot_drive_lookup(
        supabase, proposal: dict, slot: dict, slide_index: int
    ) -> Tuple[Any, Optional[str]]:
        """Lecturas síncronas de `_slot_drive_original`: id de Drive del slot/lámina y user_id de la cuenta (None si no existe)."""
        image_id = slot.get("image_id")
        if slide_index > 0:
            post_id = slot.get("post_id")
            if post_id:
                post_res = (
                    supabase.table("posts").select("content_structure").eq("id", post_id).execute()
                )
                if post_res.data:
                    slides = (post_res.data[0].get("content_structure") or {}).get("slides") or []
                    if 0 <= slide_index < len(slides):
                        sl = slides[slide_index]
                        image_id = (
                            sl.get("drive_file_id")
                            or sl.get("image_id")
                            or sl.get("source_drive_id")
                            or image_id
                        )
        acc_res = (
            supabase.table("instagram_accounts")
            .select("user_id")
            .eq("id", proposal.get("account_id"))
            .execute()
        )
        user_id = str(acc_res.data[0].get("user_id", "")) if acc_res.data else None
        return image_id, user_id

    @staticmethod
    def _account_user_id(supabase, account_id) -> Optional[str]:
        acc_res = (
            supabase.table("instagram_accounts").select("user_id").eq("id", account_id).execute()
        )
        return str(acc_res.data[0].get("user_id", "")) if acc_res.data else None

    @staticmethod
    def _post_slide_count(supabase, post_id) -> Optional[int]:
        """Número de láminas del post (None si no tiene o la lectura falla)."""
        try:
            post_res = (
                supabase.table("posts").select("content_structure").eq("id", post_id).execute()
            )
            if post_res.data:
                slides_data = (post_res.data[0].get("content_structure") or {}).get("slides") or []
                return len(slides_data) if slides_data else None
        except Exception:
            pass
        return None

    async def _slot_drive_original(
        self, supabase, proposal: dict, slot: dict, slide_index: int = 0
    ) -> bytes:
        """Original de Drive del slot (o de una lámina); lanza si no hay imagen, la cuenta no existe o la descarga falla."""
        image_id, user_id = await asyncio.to_thread(
            self._slot_drive_lookup, supabase, proposal, slot, slide_index
        )
        if not image_id or user_id is None:
            raise ValueError("el slot no tiene una foto de Drive")
        data = await self._download_drive_image(user_id, image_id)
        if not data:
            raise ValueError("no se pudo descargar la foto de Drive")
        return data

    async def _apply_slot_image(
        self, supabase, proposal_id: str, slot_index: int, slots: list, post_id, data: bytes
    ) -> str:
        """Sube el JPEG a Storage y lo deja como imagen del post y del slot (sustituye a la de Drive).
        Idempotente: la ruta de Storage es fija por propuesta y post."""
        return await asyncio.to_thread(
            apply_slot_image, supabase, proposal_id, slot_index, slots, post_id, data
        )

    async def _handle_crop_action(
        self,
        client: httpx.AsyncClient,
        supabase,
        proposal: dict,
        proposal_id: str,
        slot_index: int,
        action: str,
        chat_id: str,
        message_id: Optional[int],
        thread_id: Optional[int] = None,
    ) -> None:
        name, anchor, slide = self._parse_crop_action(action)
        slots = proposal.get("slots", [])
        slot = slots[slot_index]
        day = _day_es(slot.get("day", ""))

        async def fail(text: str) -> None:
            await self._post_in_thread(
                client, "sendMessage", thread_id, json={"chat_id": chat_id, "text": text}
            )

        if name == "crop_ok" and slide == 0 and not slot.get("image_id") and slot.get("media_url"):
            await fail(f"✅ Recorte ya aplicado en {day}: no hay nada más que hacer.")
            return

        try:
            original = await self._slot_drive_original(supabase, proposal, slot, slide_index=slide)
        except Exception as e:
            logger.error(
                f"Recorte {name} del slot {slot_index} (slide {slide}) de {proposal_id}: sin foto de Drive: {e}"
            )
            await fail(
                "❌ No se pudo leer la foto de Drive. Comprueba la conexión de Drive en Settings e inténtalo de nuevo."
            )
            return

        post_id = slot.get("post_id")
        total_slides = (
            await asyncio.to_thread(self._post_slide_count, supabase, post_id) if post_id else None
        )

        if name == "crop_manual":
            await self._send_original_for_manual_crop(
                client,
                chat_id,
                proposal_id,
                slot_index,
                day,
                original,
                slide=slide,
                total=total_slides,
                thread_id=thread_id,
            )
            return

        if name == "crop_view":
            try:
                width, height = image_size(original)
                target = feed_crop_target(width, height)
                preview = await asyncio.to_thread(self._crop_preview, original, anchor)
            except Exception as e:
                logger.error(
                    f"Vista previa del recorte del slot {slot_index} de {proposal_id}: {e}"
                )
                preview = None
            if not preview or not target:
                await fail("❌ No se pudo preparar el recorte. Inténtalo de nuevo.")
                return
            await client.post(
                self._bot_url("editMessageMedia"),
                data={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "media": json.dumps(
                        {
                            "type": "photo",
                            "media": "attach://photo",
                            "caption": self._crop_caption(
                                day, width, height, *target, slide=slide, total=total_slides
                            ),
                        }
                    ),
                    "reply_markup": json.dumps(
                        self._crop_keyboard(
                            proposal_id, slot_index, anchor, width / height > 1, slide=slide
                        )
                    ),
                },
                files={"photo": (f"recorte_{day}_{slide}.jpg", preview, "image/jpeg")},
            )
            return

        # crop_ok
        try:
            cropped = await asyncio.to_thread(crop_to_feed, original, anchor / 100)
            if cropped is None:
                await fail(f"La foto de {day} ya cabe en el feed: no necesita recorte.")
                return
            if slide > 0:
                from services.hermes.workshops import review_slot_service

                post_id = slot.get("post_id")
                user_id = await asyncio.to_thread(
                    self._account_user_id, supabase, proposal.get("account_id")
                )
                await review_slot_service.crop_post(
                    supabase,
                    "",
                    proposal_id,
                    post_id,
                    anchor / 100,
                    user_id=user_id,
                    slide_index=slide,
                )
            else:
                await self._apply_slot_image(
                    supabase, proposal_id, slot_index, slots, slot.get("post_id"), cropped
                )
        except Exception as e:
            logger.error(f"Recorte del slot {slot_index} de {proposal_id} no se pudo aplicar: {e}")
            await fail("❌ No se pudo guardar el recorte. Inténtalo de nuevo.")
            return
        slide_msg = f" (lámina {slide + 1})" if slide > 0 else ""
        text = f"📸 Imagen del slot {day}{slide_msg} actualizada con el recorte."
        edited = False
        if message_id:
            # La propia tarjeta del recorte pasa a confirmar; un único botón permite volver a las opciones
            res = await self._make_request(
                "editMessageCaption",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "caption": text,
                    "reply_markup": {
                        "inline_keyboard": [
                            [
                                {
                                    "text": "↩️ Cambiar recorte",
                                    "callback_data": f"slot:{proposal_id}:{slot_index}:crop_view:50:{slide}",
                                }
                            ]
                        ]
                    },
                },
            )
            edited = bool(res.get("ok"))
        if not edited:
            await self._post_in_thread(
                client, "sendMessage", thread_id, json={"chat_id": chat_id, "text": text}
            )

    @staticmethod
    def _unschedule_post(supabase, post_id) -> None:
        """Cancela el job del post y lo deja en borrador (idempotente: sin job, solo fija el estado)."""
        try:
            PostScheduler().cancel_scheduled_post(post_id)
        except Exception as e:
            logger.warning(f"No se pudo cancelar el job del post {post_id}: {e}")
        supabase.table("posts").update({"status": "draft"}).eq("id", post_id).eq(
            "status", "scheduled"
        ).execute()

    async def _handle_proposal_callback(self, callback_query) -> None:
        data = callback_query.data or ""
        message = callback_query.message
        # El destino es el chat de la tarjeta (grupo/tema), no el privado de quien pulsa (AD-6)
        chat_id = str(message.chat.id) if message else str(callback_query.from_user.id)
        message_id = message.message_id if message else None
        thread_id = self._thread_kwargs(message).get("thread_id")

        parts = data.split(":", 2)
        if len(parts) < 3:
            return
        action, proposal_id = parts[1], parts[2]

        supabase = get_supabase_admin_client()
        proposal_res = (
            supabase.table("content_proposals").select("*").eq("id", proposal_id).execute()
        )
        if not proposal_res.data:
            logger.error(f"Proposal {proposal_id} not found")
            return

        proposal = proposal_res.data[0]
        slots = proposal.get("slots", [])

        async with httpx.AsyncClient() as client:
            if action == "approve":
                from services.hermes.workshops.approval_service import (
                    LatePostsPending,
                    ProposalAlreadyResolved,
                    apply_approval,
                    parse_when,
                    plan_approval,
                )

                account = await asyncio.to_thread(
                    self._account_row, supabase, proposal.get("account_id")
                )
                tz = effective_timezone(account)
                try:
                    plan = await asyncio.to_thread(plan_approval, supabase, proposal, account)
                    result = await asyncio.to_thread(apply_approval, supabase, plan, PostScheduler)
                except LatePostsPending as late:
                    # Nada se aprueba: cada publicación pasada pide su decisión (AD-15)
                    index_of = {
                        s.get("post_id"): i for i, s in enumerate(slots) if isinstance(s, dict)
                    }
                    for item in late.posts:
                        i = index_of.get(item["post_id"])
                        if i is None:
                            continue
                        await self._send_late_decision(
                            client,
                            chat_id,
                            thread_id,
                            f"lt:{proposal_id}:{i}",
                            _day_es(slots[i].get("day", "")),
                            item.get("scheduled_at"),
                            parse_when(item.get("suggested_at")),
                            tz,
                        )
                    return
                except ProposalAlreadyResolved:
                    await self._post_in_thread(
                        client,
                        "sendMessage",
                        thread_id,
                        json={
                            "chat_id": chat_id,
                            "text": "Esta propuesta ya está resuelta: no he programado nada.",
                        },
                    )
                    return
                except SchedulingDisabledError:
                    await self._post_in_thread(
                        client,
                        "sendMessage",
                        thread_id,
                        json={
                            "chat_id": chat_id,
                            "text": SCHEDULING_DISABLED_TEXT,
                        },
                    )
                    return

                if result["status"] == "rejected":
                    # Omitidas todas: la propuesta queda resuelta y la semana libre
                    await asyncio.to_thread(
                        sync_proposal_workshop_session,
                        proposal_id,
                        "reject",
                        proposal.get("account_id"),
                        client=supabase,
                    )
                    if message_id:
                        await client.post(
                            self._bot_url("editMessageText"),
                            json={
                                "chat_id": chat_id,
                                "message_id": message_id,
                                "text": "❌ Propuesta rechazada: omitiste todas las publicaciones.",
                            },
                        )
                    return

                await asyncio.to_thread(
                    sync_proposal_workshop_session,
                    proposal_id,
                    "approve",
                    proposal.get("account_id"),
                    client=supabase,
                )
                post_ids = list(plan.schedule)
                failed = [f"• Post {f['post_id']}: {f['error']}" for f in result["failed"]]

                if message_id:
                    undo_kb = {
                        "inline_keyboard": [
                            [
                                {
                                    "text": "↩️ Deshacer aprobación",
                                    "callback_data": f"proposal:unapprove:{proposal_id}",
                                }
                            ]
                        ]
                    }
                    approved_text = f"✅ Calendario aprobado — {len(post_ids) - len(failed)} publicaciones programadas."
                    res = await self._make_request(
                        "editMessageText",
                        {
                            "chat_id": chat_id,
                            "message_id": message_id,
                            "text": approved_text,
                            "reply_markup": undo_kb,
                        },
                    )
                    if not res.get("ok"):
                        await self._make_request(
                            "editMessageCaption",
                            {
                                "chat_id": chat_id,
                                "message_id": message_id,
                                "caption": approved_text,
                                "reply_markup": undo_kb,
                            },
                        )
                if failed:
                    await self._post_in_thread(
                        client,
                        "sendMessage",
                        thread_id,
                        json={
                            "chat_id": chat_id,
                            "text": "⚠️ Sin programar (no se publicarán hasta corregirlos):\n"
                            + "\n".join(failed),
                        },
                    )

            elif action == "unapprove":
                if proposal.get("status") != "approved":
                    return
                post_ids = [s["post_id"] for s in slots if s.get("post_id")]
                for pid in post_ids:
                    await asyncio.to_thread(self._unschedule_post, supabase, pid)
                await asyncio.to_thread(
                    lambda: (
                        supabase.table("content_proposals")
                        .update(
                            {
                                "status": "pending_approval",
                                "resolved_at": None,
                            }
                        )
                        .eq("id", proposal_id)
                        .execute()
                    )
                )
                await asyncio.to_thread(
                    sync_proposal_workshop_session,
                    proposal_id,
                    "unapprove",
                    proposal.get("account_id"),
                    client=supabase,
                )
                # La tarjeta resumen se sustituye por la tarjeta del primer día con sus botones
                local_times = await asyncio.to_thread(
                    self._slot_datetimes, supabase, proposal_id, slots
                )
                structures = await asyncio.to_thread(self._slot_structures, supabase, slots)
                view = await self._render_slot(
                    supabase,
                    proposal_id,
                    slots,
                    0,
                    None,
                    local_times,
                    structures,
                    with_photos=False,
                )
                new_msg_id = await self._deliver_slot(chat_id, proposal_id, view, thread_id)
                if new_msg_id:
                    await asyncio.to_thread(
                        lambda: (
                            supabase.table("content_proposals")
                            .update({"telegram_message_id": new_msg_id})
                            .eq("id", proposal_id)
                            .execute()
                        )
                    )
                    if message_id:
                        await self._make_request(
                            "deleteMessage", {"chat_id": chat_id, "message_id": message_id}
                        )

            elif action == "reject":
                supabase.table("content_proposals").update(
                    {"status": "rejected", "resolved_at": datetime.now(timezone.utc).isoformat()}
                ).eq("id", proposal_id).execute()

                await asyncio.to_thread(
                    sync_proposal_workshop_session,
                    proposal_id,
                    "reject",
                    proposal.get("account_id"),
                    client=supabase,
                )

                post_ids = [s["post_id"] for s in slots if s.get("post_id")]
                if post_ids:
                    for pid in post_ids:
                        supabase.table("posts").delete().eq("id", pid).eq(
                            "status", "draft"
                        ).execute()

                if message_id:
                    await client.post(
                        self._bot_url("editMessageText"),
                        json={
                            "chat_id": chat_id,
                            "message_id": message_id,
                            "text": "❌ Propuesta rechazada — borradores eliminados.",
                        },
                    )

    # --- Publicaciones pasadas al aprobar (AD-15) ---

    _LATE_DATE_TAG = "#latedate_"

    @staticmethod
    def _account_row(supabase, account_id) -> dict:
        rows = (
            supabase.table("instagram_accounts").select("*").eq("id", account_id).execute().data
            or []
        )
        return rows[0] if rows else {}

    @staticmethod
    def _late_when_label(when: Optional[datetime], tz: str) -> str:
        if when is None:
            return "sin fecha"
        local = to_local(when, tz)
        return f"{WEEKDAYS_ES[local.weekday()].lower()} {local:%d/%m %H:%M}"

    @staticmethod
    def _late_keyboard(prefix: str, suggested: Optional[datetime], tz: str) -> dict:
        """Cuatro opciones por publicación pasada; `prefix` es `lt:<propuesta>:<hueco>` o
        `lp:<post>`. El siguiente hueco viaja en el botón (minutos desde epoch) para
        aplicar justo la fecha que se ve. Todo `callback_data` cabe en 64 bytes."""
        if suggested is not None:
            local = to_local(suggested, tz)
            next_btn = {
                "text": f"📅 {WEEKDAYS_ES[local.weekday()][:3].lower()} {local:%d/%m %H:%M}",
                "callback_data": f"{prefix}:nx:{int(suggested.timestamp() // 60)}",
            }
        else:
            next_btn = {"text": "📅 Siguiente hueco", "callback_data": f"{prefix}:nx"}
        return {
            "inline_keyboard": [
                [{"text": "✂️ Omitir", "callback_data": f"{prefix}:sk"}, next_btn],
                [
                    {"text": "✍️ Escribir fecha", "callback_data": f"{prefix}:mf"},
                    {"text": "🚀 Publicar ahora", "callback_data": f"{prefix}:pn"},
                ],
            ]
        }

    @staticmethod
    def _safe_suggestion(account: dict, taken: list) -> Optional[datetime]:
        from services.hermes.workshops.approval_service import suggest_slots

        try:
            return next(iter(suggest_slots(account, 1, taken)), None)
        except Exception as e:
            logger.warning(f"No se pudo calcular el siguiente hueco libre: {e}")
            return None

    async def _send_late_decision(
        self,
        client: httpx.AsyncClient,
        chat_id: str,
        thread_id: Optional[int],
        prefix: str,
        title: str,
        scheduled_at: Any,
        suggested: Optional[datetime],
        tz: str,
    ) -> None:
        from services.hermes.workshops.approval_service import parse_when

        when = self._late_when_label(parse_when(scheduled_at), tz)
        await self._post_in_thread(
            client,
            "sendMessage",
            thread_id,
            json={
                "chat_id": chat_id,
                "text": (
                    f"⏰ {title} tenía fecha {when} y esa hora ya ha pasado. No he programado nada: "
                    "elige qué hago con ella y vuelve a pulsar Aprobar."
                ),
                "reply_markup": self._late_keyboard(prefix, suggested, tz),
            },
        )

    async def _ask_late_date(
        self,
        client: httpx.AsyncClient,
        chat_id: str,
        thread_id: Optional[int],
        post_id: int,
        tz: str,
        again: str = "",
        tag: Optional[str] = None,
    ) -> None:
        await self._post_in_thread(
            client,
            "sendMessage",
            thread_id,
            json={
                "chat_id": chat_id,
                "text": (
                    f"{again}✍️ Escribe la nueva fecha y hora como DD/MM HH:MM (p. ej. 18/12 19:30), "
                    f"en hora de {zone_label(tz)}.\n\n{tag or self._LATE_DATE_TAG}{post_id}"
                ),
                "reply_markup": {"force_reply": True, "selective": True},
            },
        )

    @staticmethod
    def _parse_late_date(text: str, tz: str) -> Optional[datetime]:
        """`DD/MM HH:MM` en la zona de la cuenta → UTC, sin Gemini. None si no se
        entiende o si ya ha pasado (+5 min). Una fecha de hace meses se lee como del año que viene."""
        from services.hermes.workshops.approval_service import LATE_MARGIN

        match = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})\s*", text or "")
        if not match:
            return None
        day, month, hour, minute = (int(g) for g in match.groups())
        now = datetime.now(timezone.utc)
        year = to_local(now, tz).year
        try:
            when = local_to_utc(datetime(year, month, day, hour, minute), tz)
            if now - when > timedelta(days=180):
                when = local_to_utc(datetime(year + 1, month, day, hour, minute), tz)
        except ValueError:
            return None
        return when if when > now + LATE_MARGIN else None

    async def _handle_late_date_reply(
        self, chat_id: str, post_id: int, text: str, thread_id: Optional[int] = None
    ) -> None:
        supabase = get_supabase_admin_client()
        rows = await asyncio.to_thread(
            lambda: (
                supabase.table("posts")
                .select("id, instagram_account_id")
                .eq("id", post_id)
                .execute()
                .data
                or []
            )
        )
        if not rows:
            return
        account = await asyncio.to_thread(
            self._account_row, supabase, rows[0].get("instagram_account_id")
        )
        tz = effective_timezone(account)
        when = self._parse_late_date(text, tz)
        async with httpx.AsyncClient() as client:
            if when is None:
                await self._ask_late_date(
                    client,
                    chat_id,
                    thread_id,
                    post_id,
                    tz,
                    again="No he cambiado la fecha: no la entiendo o ya ha pasado.\n",
                )
                return
            await asyncio.to_thread(
                self._set_late_date, supabase, post_id, when, rows[0].get("instagram_account_id")
            )
            await self._post_in_thread(
                client,
                "sendMessage",
                thread_id,
                json={
                    "chat_id": chat_id,
                    "text": f"📅 Nueva fecha: {self._late_when_label(when, tz)}. Vuelve a pulsar Aprobar.",
                },
            )

    @staticmethod
    def _set_late_date(supabase, post_id: int, when: datetime, account_id: Any) -> None:
        """Reprograma el borrador al momento (sigue en borrador hasta aprobar) y quita
        «publicar ahora» si estaba marcado en su hueco."""
        supabase.table("posts").update({"scheduled_at": when.isoformat()}).eq(
            "id", post_id
        ).execute()
        TelegramService._clear_late_action(supabase, post_id, account_id)

    @staticmethod
    def _clear_late_action(supabase, post_id: int, account_id: Any) -> None:
        rows = (
            supabase.table("content_proposals")
            .select("id, slots")
            .eq("account_id", account_id)
            .eq("status", "pending_approval")
            .execute()
            .data
            or []
        )
        for row in rows:
            slots = row.get("slots") or []
            hit = [
                s
                for s in slots
                if isinstance(s, dict) and s.get("post_id") == post_id and s.get("late_action")
            ]
            if hit:
                for s in hit:
                    s.pop("late_action", None)
                supabase.table("content_proposals").update({"slots": slots}).eq(
                    "id", row["id"]
                ).execute()

    async def _late_done(
        self,
        client: httpx.AsyncClient,
        chat_id: str,
        message_id: Optional[int],
        thread_id: Optional[int],
        text: str,
    ) -> None:
        """Sustituye la pregunta por lo que se hizo; si no se puede editar, lo envía."""
        if message_id:
            resp = await client.post(
                self._bot_url("editMessageText"),
                json={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": text,
                },
            )
            if getattr(resp, "status_code", 200) == 200:
                return
        await self._post_in_thread(
            client, "sendMessage", thread_id, json={"chat_id": chat_id, "text": text}
        )

    async def _handle_late_slot(
        self,
        client: httpx.AsyncClient,
        proposal_id: str,
        slot_index: int,
        action: str,
        arg: Optional[str],
        chat_id: str,
        message_id: Optional[int],
        thread_id: Optional[int] = None,
    ) -> None:
        """Decisión sobre un hueco pasado de una propuesta: omitir y reprogramar se
        aplican al momento; «publicar ahora» queda marcado en `slots[i].late_action`."""
        from services.hermes.workshops.approval_service import skip_slot_post

        supabase = get_supabase_admin_client()
        rows = await asyncio.to_thread(
            lambda: (
                supabase.table("content_proposals").select("*").eq("id", proposal_id).execute().data
                or []
            )
        )
        if not rows:
            return
        proposal = rows[0]
        slots = proposal.get("slots") or []
        if proposal.get("status") != "pending_approval":
            await self._late_done(
                client,
                chat_id,
                message_id,
                thread_id,
                "Esta propuesta ya está resuelta: no he cambiado nada.",
            )
            return
        if not 0 <= slot_index < len(slots) or not slots[slot_index].get("post_id"):
            await self._late_done(
                client,
                chat_id,
                message_id,
                thread_id,
                "Esa publicación ya no está en la propuesta.",
            )
            return
        slot = slots[slot_index]
        post_id = int(slot["post_id"])
        day = _day_es(slot.get("day", ""))
        account = await asyncio.to_thread(self._account_row, supabase, proposal.get("account_id"))
        tz = effective_timezone(account)

        def save_slots() -> None:
            supabase.table("content_proposals").update({"slots": slots}).eq(
                "id", proposal_id
            ).execute()

        if action == "sk":
            await asyncio.to_thread(skip_slot_post, supabase, slots, slot_index)
            await asyncio.to_thread(save_slots)
            await self._late_done(
                client,
                chat_id,
                message_id,
                thread_id,
                f"✂️ {day} omitido: borrador borrado y foto libre. Vuelve a pulsar Aprobar.",
            )
        elif action == "nx":
            when = await asyncio.to_thread(self._late_next_slot, account, slots, slot_index, arg)
            if when is None:
                await self._late_done(
                    client,
                    chat_id,
                    message_id,
                    thread_id,
                    f"No he movido {day}: no encuentro un hueco libre. Escribe una fecha.",
                )
                return
            await asyncio.to_thread(
                self._set_late_date, supabase, post_id, when, proposal.get("account_id")
            )
            await self._late_done(
                client,
                chat_id,
                message_id,
                thread_id,
                f"📅 {day} pasa al {self._late_when_label(when, tz)}. Vuelve a pulsar Aprobar.",
            )
        elif action == "mf":
            await self._ask_late_date(client, chat_id, thread_id, post_id, tz)
        elif action == "pn":
            slot["late_action"] = "publish_now"
            await asyncio.to_thread(save_slots)
            pending_now = sum(
                1
                for s in slots
                if isinstance(s, dict)
                and s.get("post_id")
                and s.get("late_action") == "publish_now"
            )
            text = f"🚀 {day} saldrá en cuanto apruebes."
            if pending_now >= 2:
                text += (
                    f"\n⚠️ {pending_now} publicaciones saldrán a la vez. Instagram permite 100 al día; "
                    "si se supera el límite, se aplazan solas."
                )
            await self._late_done(client, chat_id, message_id, thread_id, text)

    @staticmethod
    def _late_next_slot(
        account: dict, slots: list, slot_index: int, arg: Optional[str]
    ) -> Optional[datetime]:
        """La fecha del botón si sigue siendo futura; si no, el siguiente hueco libre."""
        from services.hermes.workshops.approval_service import LATE_MARGIN, parse_when

        now = datetime.now(timezone.utc)
        if arg and arg.isdigit():
            when = datetime.fromtimestamp(int(arg) * 60, tz=timezone.utc)
            if when > now + LATE_MARGIN:
                return when
        supabase = get_supabase_admin_client()
        others = [
            s["post_id"]
            for i, s in enumerate(slots)
            if i != slot_index and isinstance(s, dict) and s.get("post_id")
        ]
        taken = []
        if others:
            rows = (
                supabase.table("posts").select("scheduled_at").in_("id", others).execute().data
                or []
            )
            taken = [w for w in (parse_when(r.get("scheduled_at")) for r in rows) if w and w > now]
        return TelegramService._safe_suggestion(account, taken)

    async def _handle_late_post(
        self,
        client: httpx.AsyncClient,
        post_id: int,
        action: str,
        arg: Optional[str],
        chat_id: str,
        message_id: Optional[int],
        thread_id: Optional[int] = None,
    ) -> None:
        """Publicación suelta pasada: omitir borra el borrador y publicar ahora la programa ya."""
        supabase = get_supabase_admin_client()
        rows = await asyncio.to_thread(
            lambda: (
                supabase.table("posts")
                .select(
                    "id, instagram_account_id, status, content_format, post_type, content_structure"
                )
                .eq("id", post_id)
                .execute()
                .data
                or []
            )
        )
        if not rows:
            await self._late_done(
                client, chat_id, message_id, thread_id, "Esa publicación ya no existe."
            )
            return
        if rows[0].get("status") != "draft":
            # Ya programada o publicada (otro canal o un botón viejo): no se toca
            await self._late_done(
                client,
                chat_id,
                message_id,
                thread_id,
                "Esta publicación ya está resuelta: no he cambiado nada.",
            )
            return
        account = await asyncio.to_thread(
            self._account_row, supabase, rows[0].get("instagram_account_id")
        )
        tz = effective_timezone(account)
        if action == "sk":
            try:
                deleted = await asyncio.to_thread(delete_draft_post, supabase, rows[0])
            except Exception:
                logger.exception(f"Post {post_id}: no se pudo omitir el borrador")
                # Sin `message_id`: mensaje nuevo, para que los botones sigan y se reintente
                await self._late_done(
                    client,
                    chat_id,
                    None,
                    thread_id,
                    "No he podido borrar el borrador. Vuelve a pulsar Omitir.",
                )
                return
            await self._late_done(
                client,
                chat_id,
                message_id,
                thread_id,
                "✂️ Publicación omitida: borrador borrado."
                if deleted
                else "Esta publicación ya está resuelta: no he cambiado nada.",
            )
        elif action == "nx":
            when = await asyncio.to_thread(self._late_next_slot, account, [], -1, arg)
            if when is None:
                await self._late_done(
                    client,
                    chat_id,
                    message_id,
                    thread_id,
                    "No la he movido: no encuentro un hueco libre. Escribe una fecha.",
                )
                return
            await asyncio.to_thread(
                self._set_late_date, supabase, post_id, when, rows[0].get("instagram_account_id")
            )
            await self._late_done(
                client,
                chat_id,
                message_id,
                thread_id,
                f"📅 Pasa al {self._late_when_label(when, tz)}. Vuelve a pulsar Aprobar.",
            )
        elif action == "mf":
            await self._ask_late_date(client, chat_id, thread_id, post_id, tz)
        elif action == "pn":
            if not scheduling_enabled():
                await self._late_done(
                    client, chat_id, message_id, thread_id, SCHEDULING_DISABLED_TEXT
                )
                return
            gap = self._sequence_gap_text(rows[0])
            if gap:
                await self._late_done(client, chat_id, message_id, thread_id, gap)
                return
            now = datetime.now(timezone.utc)
            await asyncio.to_thread(
                lambda: (
                    supabase.table("posts")
                    .update({"status": "scheduled", "scheduled_at": now.isoformat()})
                    .eq("id", post_id)
                    .execute()
                )
            )
            try:
                await asyncio.to_thread(PostScheduler().schedule_post, post_id, now)
            except Exception as e:
                logger.error(f"Could not schedule late post {post_id}: {e}")
                await self._late_done(
                    client, chat_id, message_id, thread_id, f"⚠️ No se ha programado: {e}"
                )
                return
            await self._late_done(client, chat_id, message_id, thread_id, "🚀 Publicando ahora.")

    # --- Posts atrasados que el barrido marcó como failed (AD-6) ---

    _OVERDUE_DATE_TAG = "#ovdate_"
    _OVERDUE_RESOLVED_TEXT = "Este post ya está resuelto: no he cambiado nada."
    _OVERDUE_PUBLISHING_TEXT = "⏳ Este post se está publicando ahora mismo: no he cambiado nada."

    @staticmethod
    def _overdue_transition(supabase, post_id: int, new_values: dict) -> bool:
        """`failed → …` condicionado: True solo si esta llamada cambió la fila."""
        res = (
            supabase.table("posts")
            .update(new_values)
            .eq("id", post_id)
            .eq("status", "failed")
            .execute()
        )
        return bool(res.data)

    async def _handle_overdue_post(
        self,
        client: httpx.AsyncClient,
        post_id: int,
        action: str,
        chat_id: str,
        message_id: Optional[int],
        thread_id: Optional[int] = None,
    ) -> None:
        supabase = get_supabase_admin_client()
        rows = await asyncio.to_thread(
            lambda: (
                supabase.table("posts")
                .select(
                    "id, instagram_account_id, status, content_format, post_type, content_structure"
                )
                .eq("id", post_id)
                .execute()
                .data
                or []
            )
        )
        if not rows or rows[0].get("status") != "failed":
            await self._late_done(
                client, chat_id, message_id, thread_id, self._OVERDUE_RESOLVED_TEXT
            )
            return

        if action == "sk":
            changed = await asyncio.to_thread(
                self._overdue_transition, supabase, post_id, {"status": "draft"}
            )
            text = "✂️ Post omitido: vuelve a borrador." if changed else self._OVERDUE_RESOLVED_TEXT
            await self._late_done(client, chat_id, message_id, thread_id, text)
        elif action == "rs":
            account = await asyncio.to_thread(
                self._account_row, supabase, rows[0].get("instagram_account_id")
            )
            # Sin teclado: los otros botones no deben seguir vivos mientras se pide la fecha
            await self._late_done(
                client, chat_id, message_id, thread_id, f"📅 Reprogramando el post #{post_id}."
            )
            await self._ask_late_date(
                client,
                chat_id,
                thread_id,
                post_id,
                effective_timezone(account),
                tag=self._OVERDUE_DATE_TAG,
            )
        elif action == "pn":
            if not scheduling_enabled():
                await self._late_done(
                    client, chat_id, message_id, thread_id, SCHEDULING_DISABLED_TEXT
                )
                return
            gap = self._sequence_gap_text(rows[0])
            if gap:
                await self._late_done(client, chat_id, message_id, thread_id, gap)
                return
            now = datetime.now(timezone.utc)
            text = await self._overdue_reschedule(supabase, post_id, now)
            await self._late_done(
                client, chat_id, message_id, thread_id, text or "🚀 Publicando ahora."
            )

    async def _overdue_reschedule(self, supabase, post_id: int, when: datetime) -> Optional[str]:
        """`failed → scheduled` para `when` y alta del job. Devuelve un texto solo si no se pudo."""
        # Antes de la transición: no se toca un post que se está publicando (AD-14.9)
        if await asyncio.to_thread(is_publishing, supabase, post_id):
            return self._OVERDUE_PUBLISHING_TEXT
        changed = await asyncio.to_thread(
            self._overdue_transition,
            supabase,
            post_id,
            {"status": "scheduled", "scheduled_at": when.isoformat()},
        )
        if not changed:
            return self._OVERDUE_RESOLVED_TEXT
        try:
            await asyncio.to_thread(PostScheduler().schedule_post, post_id, when)
        except Exception as e:
            logger.error(f"Could not schedule overdue post {post_id}: {e}")
            await asyncio.to_thread(
                lambda: (
                    supabase.table("posts")
                    .update({"status": "failed"})
                    .eq("id", post_id)
                    .eq("status", "scheduled")
                    .execute()
                )
            )
            if isinstance(e, PublicationInProgress):
                return self._OVERDUE_PUBLISHING_TEXT
            return f"⚠️ No se ha programado: {e}"
        return None

    async def _handle_overdue_date_reply(
        self, chat_id: str, post_id: int, text: str, thread_id: Optional[int] = None
    ) -> None:
        supabase = get_supabase_admin_client()
        rows = await asyncio.to_thread(
            lambda: (
                supabase.table("posts")
                .select("id, instagram_account_id, status")
                .eq("id", post_id)
                .execute()
                .data
                or []
            )
        )
        if not rows:
            return
        async with httpx.AsyncClient() as client:
            if rows[0].get("status") != "failed":
                await self._post_in_thread(
                    client,
                    "sendMessage",
                    thread_id,
                    json={
                        "chat_id": chat_id,
                        "text": self._OVERDUE_RESOLVED_TEXT,
                    },
                )
                return
            account = await asyncio.to_thread(
                self._account_row, supabase, rows[0].get("instagram_account_id")
            )
            tz = effective_timezone(account)
            when = self._parse_late_date(text, tz)
            if when is None:
                await self._ask_late_date(
                    client,
                    chat_id,
                    thread_id,
                    post_id,
                    tz,
                    tag=self._OVERDUE_DATE_TAG,
                    again="No he cambiado la fecha: no la entiendo o ya ha pasado.\n",
                )
                return
            if not scheduling_enabled():
                reply = SCHEDULING_DISABLED_TEXT
            else:
                reply = (
                    await self._overdue_reschedule(supabase, post_id, when)
                    or f"📅 Post reprogramado para {self._late_when_label(when, tz)}."
                )
            await self._post_in_thread(
                client, "sendMessage", thread_id, json={"chat_id": chat_id, "text": reply}
            )

    async def _handle_slot_callback(
        self,
        client: httpx.AsyncClient,
        proposal_id: str,
        slot_index: int,
        action: str,
        chat_id: str,
        message_id: Optional[int],
        thread_id: Optional[int] = None,
    ) -> None:
        supabase = get_supabase_admin_client()
        proposal_res = (
            supabase.table("content_proposals").select("*").eq("id", proposal_id).execute()
        )
        if not proposal_res.data:
            return
        proposal = proposal_res.data[0]
        slots = proposal.get("slots", [])
        if slot_index >= len(slots):
            return
        slot = slots[slot_index]
        post_id = slot.get("post_id")

        if action == "regen":
            if not post_id:
                return

            image_id = slot.get("image_id")
            description_context = ""
            if image_id:
                va_res = (
                    supabase.table("visual_analyses")
                    .select("gemini_description")
                    .eq("drive_file_id", image_id)
                    .execute()
                )
                if va_res.data:
                    description_context = str(va_res.data[0].get("gemini_description", ""))
            theme = slot.get("theme", "")

            acc_res = (
                supabase.table("instagram_accounts")
                .select("default_language")
                .eq("id", proposal["account_id"])
                .execute()
            )
            language = acc_res.data[0].get("default_language", "es") if acc_res.data else "es"

            try:
                new_caption = await regenerate_slot_caption(
                    theme=theme, visual_context=description_context, language=language
                )
            except Exception as e:
                logger.error(f"Gemini regen failed for slot {slot_index}: {e}")
                return
            supabase.table("posts").update({"content": new_caption}).eq("id", post_id).execute()
            slots[slot_index]["caption"] = new_caption
            supabase.table("content_proposals").update({"slots": slots}).eq(
                "id", proposal_id
            ).execute()
            if message_id:
                day = _day_es(slot.get("day", ""))
                await self._post_in_thread(
                    client,
                    "sendMessage",
                    thread_id,
                    json={
                        "chat_id": chat_id,
                        "text": f"🔄 Texto de *{day}* regenerado:\n\n_{new_caption[:300]}_",
                        "parse_mode": "Markdown",
                    },
                )

        elif action == "skip":
            from services.hermes.workshops.approval_service import skip_slot_post

            def _skip() -> None:
                # Omitir (AD-12): borrador borrado y foto libre, igual que en el Planner
                skip_slot_post(supabase, slots, slot_index)
                supabase.table("content_proposals").update({"slots": slots}).eq(
                    "id", proposal_id
                ).execute()

            await asyncio.to_thread(_skip)
            day = _day_es(slot.get("day", ""))
            await self._post_in_thread(
                client,
                "sendMessage",
                thread_id,
                json={
                    "chat_id": chat_id,
                    "text": f"✂️ Día *{day}* omitido.",
                    "parse_mode": "Markdown",
                },
            )

        elif action == "change_type":
            day = _day_es(slot.get("day", ""))
            await self._post_in_thread(
                client,
                "sendMessage",
                thread_id,
                json={
                    "chat_id": chat_id,
                    "text": f"🎬 Cambia el formato de *{day}*:",
                    "parse_mode": "Markdown",
                    "reply_markup": {
                        "inline_keyboard": [
                            [
                                {
                                    "text": "📱 Post",
                                    "callback_data": f"slot_type:{proposal_id}:{slot_index}:post",
                                },
                                {
                                    "text": "🎬 Reel",
                                    "callback_data": f"slot_type:{proposal_id}:{slot_index}:reel",
                                },
                                {
                                    "text": "📸 Carrusel",
                                    "callback_data": f"slot_type:{proposal_id}:{slot_index}:carousel",
                                },
                                {
                                    "text": "⭕ Story",
                                    "callback_data": f"slot_type:{proposal_id}:{slot_index}:story",
                                },
                            ]
                        ]
                    },
                },
            )

        elif action == "request_time":
            day = _day_es(slot.get("day", ""))
            await self._post_in_thread(
                client,
                "sendMessage",
                thread_id,
                json={
                    "chat_id": chat_id,
                    "text": (
                        f"🕐 Nueva fecha y hora para *{day}*\n\n"
                        f"Formato: `DD/MM HH:MM` (p. ej. `18/07 14:30`)\n\n"
                        f"#timeedit_{proposal_id}_{slot_index}"
                    ),
                    "parse_mode": "Markdown",
                    "reply_markup": {"force_reply": True, "selective": True},
                },
            )

        elif action == "change_image":
            day = _day_es(slot.get("day", ""))
            # Resolve user_id and folder_id from the proposal's account
            account_id = proposal.get("account_id")
            acc_res = (
                supabase.table("instagram_accounts")
                .select("user_id, drive_folder_id")
                .eq("id", account_id)
                .execute()
            )
            if not acc_res.data:
                await self._post_in_thread(
                    client,
                    "sendMessage",
                    thread_id,
                    json={"chat_id": chat_id, "text": "❌ Cuenta no encontrada."},
                )
                return
            acc = acc_res.data[0]
            uid = str(acc.get("user_id", ""))
            folder_id = acc.get("drive_folder_id")
            if not folder_id:
                await self._post_in_thread(
                    client,
                    "sendMessage",
                    thread_id,
                    json={
                        "chat_id": chat_id,
                        "text": "❌ Esta cuenta no tiene carpeta de Drive configurada. Configúrala en Ajustes.",
                    },
                )
                return
            try:

                def _list_images():
                    from services.google_drive_connector import get_drive_connector

                    drive = get_drive_connector(uid)
                    return drive.list_files(folder_id=folder_id)

                files = await asyncio.get_event_loop().run_in_executor(None, _list_images)
                images = [f for f in files if f.get("mimeType", "").startswith("image/")][:15]
            except Exception as e:
                logger.error(f"Drive list images failed for Telegram change_image: {e}")
                await self._post_in_thread(
                    client,
                    "sendMessage",
                    thread_id,
                    json={
                        "chat_id": chat_id,
                        "text": "❌ No se pudieron obtener las fotos de Drive. Revisa la conexión con Drive.",
                    },
                )
                return
            if not images:
                await self._post_in_thread(
                    client,
                    "sendMessage",
                    thread_id,
                    json={"chat_id": chat_id, "text": "📂 No hay imágenes en tu carpeta de Drive."},
                )
                return
            lines = [f"{i + 1}. {f['name']}" for i, f in enumerate(images)]
            await self._post_in_thread(
                client,
                "sendMessage",
                thread_id,
                json={
                    "chat_id": chat_id,
                    "text": (
                        f"🖼 Fotos disponibles para *{day}*:\n\n"
                        + "\n".join(lines)
                        + "\n\nResponde con el número de la foto que quieres usar.\n"
                        + f"#imgselect_{proposal_id}_{slot_index}"
                    ),
                    "parse_mode": "Markdown",
                    "reply_markup": {"force_reply": True, "selective": True},
                },
            )

        elif action == "approve":
            if not post_id:
                return
            if not scheduling_enabled():
                await self._post_in_thread(
                    client,
                    "sendMessage",
                    thread_id,
                    json={
                        "chat_id": chat_id,
                        "text": SCHEDULING_DISABLED_TEXT,
                    },
                )
                return
            from services.hermes.workshops.approval_service import is_late

            post_res = supabase.table("posts").select("scheduled_at").eq("id", post_id).execute()
            if post_res.data:
                raw_ts = post_res.data[0].get("scheduled_at")
                now = datetime.now(timezone.utc)
                scheduled_time = now
                if slot.get("late_action") == "publish_now":
                    slots[slot_index].pop("late_action", None)
                    supabase.table("content_proposals").update({"slots": slots}).eq(
                        "id", proposal_id
                    ).execute()
                elif is_late(raw_ts, now):
                    # Hora pasada: se pide qué hacer y no se programa nada (AD-15)
                    account = await asyncio.to_thread(
                        self._account_row, supabase, proposal.get("account_id")
                    )
                    suggested = await asyncio.to_thread(
                        self._late_next_slot, account, slots, slot_index, None
                    )
                    await self._send_late_decision(
                        client,
                        chat_id,
                        thread_id,
                        f"lt:{proposal_id}:{slot_index}",
                        _day_es(slot.get("day", "")),
                        raw_ts,
                        suggested,
                        effective_timezone(account),
                    )
                    return
                else:
                    import re as _re

                    s2 = str(raw_ts).replace("Z", "+00:00")
                    s2 = _re.sub(r"\.(\d+)", lambda m: "." + m.group(1)[:6].ljust(6, "0"), s2)
                    parsed = datetime.fromisoformat(s2)
                    scheduled_time = (
                        parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
                    )
                supabase.table("posts").update(
                    {"status": "scheduled", "scheduled_at": scheduled_time.isoformat()}
                ).eq("id", post_id).execute()
                try:
                    await asyncio.to_thread(PostScheduler().schedule_post, post_id, scheduled_time)
                except Exception as e:
                    logger.error(
                        f"Could not schedule post {post_id} from proposal {proposal_id}: {e}"
                    )
                    await self._post_in_thread(
                        client,
                        "sendMessage",
                        thread_id,
                        json={
                            "chat_id": chat_id,
                            "text": f"⚠️ {_day_es(slot.get('day', ''))} no se ha programado: {e}",
                        },
                    )
                    return
            await self._refresh_card(supabase, proposal_id, slot_index, chat_id, message_id)

        elif action == "unapprove":
            if not post_id:
                return
            await asyncio.to_thread(self._unschedule_post, supabase, post_id)
            await self._refresh_card(supabase, proposal_id, slot_index, chat_id, message_id)

        elif action.split(":", 1)[0] in ("crop_ok", "crop_view", "crop_manual"):
            await self._handle_crop_action(
                client,
                supabase,
                proposal,
                proposal_id,
                slot_index,
                action,
                chat_id,
                message_id,
                thread_id=thread_id,
            )

        elif action == "swap":
            day = _day_es(slot.get("day", ""))
            await self._post_in_thread(
                client,
                "sendMessage",
                thread_id,
                json={
                    "chat_id": chat_id,
                    "text": (
                        f"📸 Responde a este mensaje con la nueva foto para {day}. "
                        "Envíala como archivo para conservar la calidad original (máx. 20 MB).\n"
                        f"#slot_swap_{proposal_id}_{slot_index}"
                    ),
                    "reply_markup": {"force_reply": True, "selective": True},
                },
            )

    async def _handle_slot_type(
        self,
        client: httpx.AsyncClient,
        proposal_id: str,
        slot_index: int,
        new_type: str,
        chat_id: str,
        message_id: Optional[int],
        thread_id: Optional[int] = None,
    ) -> None:
        supabase = get_supabase_admin_client()
        proposal_res = (
            supabase.table("content_proposals").select("*").eq("id", proposal_id).execute()
        )
        if not proposal_res.data:
            return
        slots = proposal_res.data[0].get("slots", [])
        if slot_index >= len(slots):
            return
        slot = slots[slot_index]
        post_id = slot.get("post_id")
        if post_id:
            supabase.table("posts").update({"post_type": new_type}).eq("id", post_id).execute()
        slots[slot_index]["post_type"] = new_type
        supabase.table("content_proposals").update({"slots": slots}).eq("id", proposal_id).execute()
        day = _day_es(slot.get("day", ""))
        await self._post_in_thread(
            client,
            "sendMessage",
            thread_id,
            json={
                "chat_id": chat_id,
                "text": f"✅ Formato de *{day}* cambiado a *{new_type}*.",
                "parse_mode": "Markdown",
            },
        )

    @staticmethod
    def _image_attachment(message: TelegramMessage) -> Optional[tuple]:
        """(file_id, mime_type, comprimida) de la imagen adjunta: foto (Telegram la comprime
        a JPEG y reduce su resolución) o archivo de imagen (original, cualquier formato)."""
        if message.photo:
            largest = max(message.photo, key=lambda p: p.file_size or 0)
            return largest.file_id, "image/jpeg", True
        doc = message.document
        if doc and (doc.mime_type or "").startswith("image/"):
            return doc.file_id, doc.mime_type, False
        return None

    async def _handle_photo_swap_reply(
        self,
        chat_id: str,
        proposal_id: str,
        slot_index: int,
        file_id: str,
        mime_type: str,
        compressed: bool = False,
        slide: int = 0,
        thread_id: Optional[int] = None,
    ) -> None:
        supabase = get_supabase_admin_client()
        proposal_res = (
            supabase.table("content_proposals").select("*").eq("id", proposal_id).execute()
        )
        if not proposal_res.data:
            return
        slots = proposal_res.data[0].get("slots", [])
        if slot_index >= len(slots):
            return
        slot = slots[slot_index]
        post_id = slot.get("post_id")
        if not post_id:
            return

        token = config.TELEGRAM_BOT_TOKEN
        async with httpx.AsyncClient() as client:
            try:
                # Get file path from Telegram (la Bot API solo descarga archivos de hasta 20 MB)
                file_resp = await client.get(self._bot_url(f"getFile?file_id={file_id}"))
                file_path = (
                    file_resp.json().get("result", {}).get("file_path", "")
                    if file_resp.status_code == 200
                    else ""
                )
                if not file_path:
                    raise ValueError(f"getFile HTTP {file_resp.status_code}")

                img_resp = await client.get(f"https://api.telegram.org/file/bot{token}/{file_path}")
                if img_resp.status_code != 200:
                    raise ValueError(f"download HTTP {img_resp.status_code}")
                width, height = image_size(img_resp.content)
            except Exception as e:
                logger.error(f"Photo swap failed for proposal {proposal_id} slot {slot_index}: {e}")
                await self._post_in_thread(
                    client,
                    "sendMessage",
                    thread_id,
                    json={
                        "chat_id": chat_id,
                        "text": "❌ No se pudo usar esa imagen. Si pesa más de 20 MB, envíala más pequeña.",
                    },
                )
                return

            # El feed solo admite de 4:5 a 1.91:1: se pide de nuevo el recorte exacto
            target = (
                feed_crop_target(width, height)
                if (slot.get("post_type") or "post").lower() in FEED_FORMATS
                else None
            )
            if target:
                await self._post_in_thread(
                    client,
                    "sendMessage",
                    thread_id,
                    json={
                        "chat_id": chat_id,
                        "text": (
                            f"✂️ La foto mide {width}x{height} px y sigue sin caber en el feed. "
                            f"Recórtala a {target[0]}: {target[1]}x{target[2]} px y responde a este mensaje "
                            "con la foto enviada como archivo.\n"
                            f"#slot_swap_{proposal_id}_{slot_index}{f'_{slide}' if slide > 0 else ''}"
                        ),
                        "reply_markup": {"force_reply": True, "selective": True},
                    },
                )
                return

            try:
                # Instagram solo publica JPEG ≤ 8 MB: original si ya cumple, si no a máxima resolución
                data = await asyncio.to_thread(
                    prepare_image_for_instagram, img_resp.content, mime_type
                )
                if slide > 0:
                    # Recorte manual de una lámina: solo cambia esa lámina (portada y slot intactos)
                    from services.hermes.workshops import review_slot_service

                    owner_id = await asyncio.to_thread(
                        self._account_user_id, supabase, proposal_res.data[0].get("account_id")
                    )
                    await review_slot_service.set_slide_image(
                        supabase, post_id, slide, data, user_id=owner_id
                    )
                else:
                    # La foto adjunta sustituye a la de Drive: el post se publicará con ella
                    await self._apply_slot_image(
                        supabase, proposal_id, slot_index, slots, post_id, data
                    )
            except Exception as e:
                logger.error(
                    f"Photo swap upload failed for proposal {proposal_id} slot {slot_index}: {e}"
                )
                await self._post_in_thread(
                    client,
                    "sendMessage",
                    thread_id,
                    json={
                        "chat_id": chat_id,
                        "text": "❌ No se pudo guardar la imagen. Inténtalo de nuevo.",
                    },
                )
                return

            note = (
                f" Telegram la comprimió a {width}x{height} px: para publicarla a máxima resolución "
                "envíala como archivo."
                if compressed
                else ""
            )
            slide_msg = f" (lámina {slide + 1})" if slide > 0 else ""
            await self._post_in_thread(
                client,
                "sendMessage",
                thread_id,
                json={
                    "chat_id": chat_id,
                    "text": f"📸 Imagen del slot {slot.get('day', '')}{slide_msg} actualizada.{note}",
                },
            )

    @staticmethod
    def _format_deficit_block(cov_data: dict) -> str:
        """Bloque de déficit para el resumen diario en la víspera del Editorial."""
        cov = cov_data.get("coverage")
        if not cov:
            return ""
        ws: date = cov_data["week_start"]
        week_label = f"{ws.day} {MONTHS_ES[ws.month - 1]}."
        if cov.get("photos_available") is None:
            return (
                f"📷 *Mañana planifico la semana del {week_label}* "
                "Drive está desconectado: conéctalo para que pueda usar tus fotos."
            )
        missing_photos = cov.get("missing_photos") or 0
        missing_videos = cov.get("missing_videos") or 0
        if missing_photos <= 0 and missing_videos <= 0:
            return ""
        parts = []
        if missing_photos > 0:
            parts.append(f"{missing_photos} {'foto' if missing_photos == 1 else 'fotos'}")
        if missing_videos > 0:
            parts.append(f"{missing_videos} {'vídeo' if missing_videos == 1 else 'vídeos'}")
        verb = "Falta" if (missing_photos + missing_videos == 1) else "Faltan"
        lines = [
            f"📷 *Mañana planifico la semana del {week_label}* "
            f"{verb} {' y '.join(parts)} para la mezcla."
        ]
        shots = cov_data.get("shot_list") or []
        if shots:
            lines.append("La campaña pide:")
            for item in shots:
                if not isinstance(item, dict):
                    continue
                raw_fmt = str(item.get("format") or "")
                fmt = _md_escape(_FORMAT_LABELS_ES.get(raw_fmt, raw_fmt).lower())
                brief = _md_escape(str(item.get("brief") or ""))
                lines.append(f"  {fmt} — {brief}")
        return "\n".join(lines)

    async def send_daily_briefing(self, account_id: int, chat_id: str) -> None:
        supabase = get_supabase_admin_client()
        # "Hoy" y las horas en la zona efectiva de la cuenta, + la secundaria (AD-12)
        acc_res = (
            supabase.table("instagram_accounts")
            .select(
                "id, user_id, primary_timezone, secondary_timezone, detected_timezone, "
                "studio_autorun, studio_schedule, drive_folder_id, content_type_mix, posts_per_week"
            )
            .eq("id", account_id)
            .execute()
        )
        account = acc_res.data[0] if acc_res.data else {}
        tz = effective_timezone(account)
        secondary_tz = account.get("secondary_timezone")
        now_local = to_local(datetime.now(timezone.utc), tz)
        local_today = now_local.date()
        today = local_today.isoformat()
        day_start = local_to_utc(datetime.combine(local_today, datetime.min.time()), tz)
        day_end = local_to_utc(datetime.combine(local_today, datetime.max.time()), tz)
        posts_res = (
            supabase.table("posts")
            .select("id, content, post_type, scheduled_at")
            .eq("instagram_account_id", account_id)
            .eq("status", "scheduled")
            .gte("scheduled_at", day_start.isoformat())
            .lte("scheduled_at", day_end.isoformat())
            .order("scheduled_at")
            .execute()
        )

        posts = posts_res.data or []
        if not posts:
            text = "📋 Sin publicaciones programadas para hoy."
        else:
            lines = []
            for p in posts:
                scheduled_at = p.get("scheduled_at", "")
                try:
                    dt = datetime.fromisoformat(scheduled_at.replace("Z", "+00:00"))
                    time_str = to_local(dt, tz).strftime("%H:%M")
                    if secondary_tz and secondary_tz != tz:
                        time_str += f" ({to_local(dt, secondary_tz).strftime('%H:%M')} {zone_label(secondary_tz)})"
                except Exception:
                    time_str = "??:??"
                ptype = p.get("post_type", "post")
                caption_preview = (p.get("content", "") or "")[:60]
                lines.append(
                    f"• *{time_str}* [{ptype}] — {caption_preview}{'…' if len(p.get('content', '')) > 60 else ''}"
                )
            text = f"📋 *Publicaciones de hoy ({today}):*\n\n" + "\n".join(lines)

        autorun_editorial = bool((account.get("studio_autorun") or {}).get("editorial_planner"))
        if autorun_editorial and account.get("drive_folder_id"):
            from services.hermes.workshops import editorial_input_service
            from services.hermes.workshops.schedule_service import next_occurrence, resolve_schedule

            sched = resolve_schedule(account.get("studio_schedule"), "editorial_planner")
            if sched:
                next_occ = next_occurrence(
                    now_local, sched["freq"], sched.get("day"), sched["hour"]
                )
                tomorrow = local_today + timedelta(days=1)
                if next_occ.date() == tomorrow:
                    try:
                        cov_data = await asyncio.to_thread(
                            editorial_input_service.weekly_coverage_for_account,
                            supabase,
                            account,
                            tomorrow,
                        )
                        deficit_block = self._format_deficit_block(cov_data)
                        if deficit_block:
                            text = f"{text}\n\n{deficit_block}"
                    except Exception as e:  # noqa: BLE001 - el resumen sale aunque falle (AD-8)
                        logger.warning(
                            "No se pudo calcular la cobertura para el resumen de la cuenta %s: %s",
                            account_id,
                            e,
                        )

        async with httpx.AsyncClient() as client:
            await client.post(
                self._bot_url("sendMessage"),
                json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"},
            )
