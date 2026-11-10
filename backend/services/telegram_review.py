"""Revisión por Telegram de las fábricas de Hermes Studio (AD-20).

`notify_review` avisa (o muestra una tarjeta con botones) cuando una fábrica necesita
revisión; los `handle_*` ejecutan los botones con las mismas funciones que la app, tras
comprobar que el chat es dueño de la cuenta y que el estado sigue siendo el avisado.
"""
import asyncio
import inspect
import logging
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx

import config
from database import supabase_client as _db
from models.schemas import TelegramSettings, TelegramSettingsPatch

logger = logging.getLogger(__name__)

ALREADY_RESOLVED = "Ya está resuelto en la app"
MAX_COMMENT_LENGTH = 500
MAX_RECOMMENDATION_CARDS = 3

# Nombres con los que una fábrica puede aparecer en `review_mode` (WorkshopType y claves cortas)
_FACTORY_KEYS: Dict[str, List[str]] = {
    "editorial": ["editorial", "editorial_planner"],
    "quick_reaction": ["quick_reaction", "rapid_reaction"],
    "stories": ["stories", "daily_stories"],
    "recycling": ["recycling", "repurposing_evergreen"],
    "radar": ["radar", "radar_intelligence"],
    "learning": ["learning"],
}
_CANONICAL = {alias: canonical for canonical, aliases in _FACTORY_KEYS.items() for alias in aliases}

# Nombre de cada fábrica en los mensajes (mismo texto que `WORKSHOP_LABELS` del frontend)
WORKSHOP_LABELS: Dict[str, str] = {
    "editorial": "Editorial",
    "quick_reaction": "Reacción Rápida",
    "stories": "Stories Diarias",
    "recycling": "Reciclaje",
    "radar": "Radar",
    "learning": "Aprendizaje",
}

# Tabla del elemento de cada botón (`ws:` / `rec:` / `sug:`), de la que sale su cuenta
_ELEMENT_TABLES = {"ws": "workshop_sessions", "rec": "account_performance_insights", "sug": "agent_decisions"}

_STATION_BY_STATUS = {"paused": "fabrication", "review": "review", "ready": "destination"}
_background_tasks: set = set()


# --- Ajustes ---------------------------------------------------------------

def normalize_settings(raw: Optional[Dict[str, Any]]) -> TelegramSettings:
    """Ajustes guardados (o None) completados con los defaults."""
    stored = raw or {}
    defaults = TelegramSettings()
    return TelegramSettings(
        briefing={**defaults.briefing.model_dump(), **(stored.get("briefing") or {})},
        notify_status=stored.get("notify_status", defaults.notify_status),
        notify_reconnect=stored.get("notify_reconnect", defaults.notify_reconnect),
        review_mode={**defaults.review_mode, **(stored.get("review_mode") or {})},
    )


def merge_settings(raw: Optional[Dict[str, Any]], patch: TelegramSettingsPatch) -> TelegramSettings:
    """Aplica solo los campos enviados y conserva el resto."""
    current = normalize_settings(raw).model_dump()
    changes = patch.model_dump(exclude_none=True)
    briefing = {**current["briefing"], **changes.pop("briefing", {})}
    review_mode = {**current["review_mode"], **changes.pop("review_mode", {})}
    return TelegramSettings(**{**current, **changes, "briefing": briefing, "review_mode": review_mode})


def review_mode_for(raw: Optional[Dict[str, Any]], factory: str) -> str:
    """`none` | `notify` | `review` de esa fábrica; sin ajuste guardado, el default
    (solo el Editorial revisa por Telegram)."""
    stored = (raw or {}).get("review_mode") or {}
    canonical = _CANONICAL.get(factory, factory)
    for key in [factory, *_FACTORY_KEYS.get(canonical, [])]:
        if key in stored:
            return stored[key]
    return "review" if canonical == "editorial" else "none"


def is_notification_enabled(raw: Optional[Dict[str, Any]], flag: str) -> bool:
    """`notify_status` / `notify_reconnect`; activos salvo que se desactiven."""
    return (raw or {}).get(flag) is not False


# --- Acceso a datos (sync) --------------------------------------------------

def _account_row(account_id: Any) -> Optional[Dict[str, Any]]:
    res = _db.get_supabase_admin_client().table("instagram_accounts").select("*").eq("id", account_id).execute()
    return res.data[0] if res.data else None


def _session_row(session_id: str) -> Optional[Dict[str, Any]]:
    res = _db.get_supabase_admin_client().table("workshop_sessions").select("*").eq("id", session_id).execute()
    return res.data[0] if res.data else None


def get_session_status(session_id: str) -> Optional[str]:
    row = _session_row(session_id)
    return row.get("status") if row else None


def account_id_for_element(kind: str, item_id: str) -> Optional[int]:
    """Cuenta dueña del elemento de un botón o de una respuesta (sesión, recomendación o
    decisión), o None si ya no existe. Un chat puede gestionar varias cuentas, así que la
    cuenta nunca se deduce del chat."""
    table = _ELEMENT_TABLES.get(kind)
    if not table or not item_id or (kind != "ws" and not item_id.isdigit()):
        return None
    res = _db.get_supabase_admin_client().table(table).select("account_id")\
        .eq("id", item_id if kind == "ws" else int(item_id)).execute()
    return res.data[0].get("account_id") if res.data else None


def _proposal_slots(proposal_id: Any) -> Optional[List[Dict[str, Any]]]:
    res = _db.get_supabase_admin_client().table("content_proposals").select("*").eq("id", proposal_id).execute()
    return (res.data[0].get("slots") or []) if res.data else None


def _strategy_url(account_id: Any) -> Optional[str]:
    """Enlace a la pestaña Publicación si quedan sugerencias pendientes (AD-7)."""
    res = _db.get_supabase_admin_client().table("agent_decisions").select("id")\
        .eq("account_id", account_id).eq("status", "suggested").limit(1).execute()
    return f"{config.FRONTEND_URL}/strategy?account={account_id}&tab=publicacion" if res.data else None


def _merge_session_metadata(session_id: str, row: Optional[Dict[str, Any]], changes: Dict[str, Any]) -> None:
    metadata = {**((row or {}).get("metadata") or {}), **changes}
    _db.get_supabase_admin_client().table("workshop_sessions").update({"metadata": metadata})\
        .eq("id", session_id).execute()


# --- Mensajes ---------------------------------------------------------------

def _bot_url(method: str) -> str:
    return f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{method}"


async def _post(method: str, payload: Dict[str, Any]) -> Any:
    async with httpx.AsyncClient() as client:
        return await client.post(_bot_url(method), json=payload)


async def _send(chat_id: str, text: str, keyboard: Optional[List[List[Dict[str, str]]]] = None, **extra: Any) -> bool:
    payload: Dict[str, Any] = {"chat_id": chat_id, "text": text, **extra}
    if keyboard:
        payload["reply_markup"] = {"inline_keyboard": keyboard}
    resp = await _post("sendMessage", payload)
    return getattr(resp, "status_code", 200) == 200


def _link(factory: str, station: str, session_id: str) -> str:
    return f"{config.FRONTEND_URL}/studio?workshop={factory}&station={station}&session={session_id}"


def _button(text: str, data: str) -> Dict[str, str]:
    assert len(data.encode("utf-8")) <= 64, data  # límite de Telegram para callback_data
    return {"text": text, "callback_data": data}


def _label(factory: str) -> str:
    canonical = _CANONICAL.get(factory, factory)
    return WORKSHOP_LABELS.get(canonical, canonical)


def _angle_door(ref: Dict[str, Any]) -> bool:
    return ref.get("door") == "angles"


def _has_chat_review(ref: Dict[str, Any]) -> bool:
    """Si el elemento se puede revisar con botones: recomendaciones, sugerencias y sesiones
    que no están paradas en una puerta sin botones (solo la de ángulos los tiene)."""
    if ref.get("recommendation_id") is not None or ref.get("decision_id") is not None:
        return True
    if not ref.get("session_id"):
        return False
    # En Destino (`ready`) no hay nada que aprobar en el chat: `ws:appr` solo acepta `review`
    if ref.get("status") == "ready":
        return False
    return ref.get("status") != "paused" or _angle_door(ref)


def _session_keyboard(factory: str, ref: Dict[str, Any]) -> List[List[Dict[str, str]]]:
    sid = str(ref["session_id"])
    if _angle_door(ref):
        angles = ref.get("angles") or []
        return [[_button(f"{i + 1}", f"ws:ang:{i}:{sid}") for i, _ in enumerate(angles)]]
    return [[_button("Aprobar ✅", f"ws:appr:{sid}"), _button("Comentar 💬", f"ws:cmt:{sid}")]]


def _card(factory: str, ref: Dict[str, Any]) -> tuple:
    """(texto, teclado) de la tarjeta de revisión según la fábrica (tabla de AD-20)."""
    canonical = _CANONICAL.get(factory, factory)
    if canonical == "radar":
        rid = str(ref["recommendation_id"])
        text = f"📡 Recomendación del Radar: {ref.get('title') or ''}"
        return text, [[_button("Aprobar ✅", f"rec:appr:{rid}"), _button("Descartar ❌", f"rec:disc:{rid}")]]
    if canonical == "learning":
        did = str(ref["decision_id"])
        if ref.get("auto_applied"):
            return f"🧠 Hermes ajustó tu estrategia: {ref.get('title') or ''}", [[_button("Revertir ↩️", f"sug:rev:{did}")]]
        return (
            f"🧠 Sugerencia de Hermes: {ref.get('title') or ''}",
            [[_button("Aceptar ✅", f"sug:acc:{did}"), _button("Descartar ❌", f"sug:dis:{did}")]],
        )
    sid = str(ref["session_id"])
    if _angle_door(ref):
        lines = [f"{i + 1}. {a.get('title') or a.get('angle') or ''}" for i, a in enumerate(ref.get("angles") or [])]
        link = _link(factory, "fabrication", sid)
        text = f"🎯 {_label(factory)}: elige un ángulo.\n" + "\n".join(lines) + f"\n\nO ábrelo en la app: {link}"
        return text, _session_keyboard(factory, ref)
    link = _link(factory, ref.get("station") or _STATION_BY_STATUS.get(ref.get("status") or "", "review"), sid)
    text = (
        f"📝 {_label(factory)}: la pieza está lista para revisar. Apruébala o comenta qué cambiar.\n"
        f"Para editarla, ábrela en la app: {link}"
    )
    return text, _session_keyboard(factory, ref)


def _notice(factory: str, ref: Dict[str, Any]) -> str:
    status = ref.get("status")
    if ref.get("recommendation_id") is not None:
        return f"📡 Nueva recomendación del Radar: {ref.get('title') or ''}\n{config.FRONTEND_URL}/studio?workshop=radar_intelligence&station=review"
    if ref.get("decision_id") is not None:
        return f"🧠 Hermes tiene una sugerencia: {ref.get('title') or ''}\n{config.FRONTEND_URL}/studio?workshop=learning&station=review"
    station = ref.get("station") or _STATION_BY_STATUS.get(status or "", "review")
    link = _link(factory, station, str(ref["session_id"]))
    if ref.get("door") == "plan":
        return f"🗓️ {_label(factory)}: el plan de la semana está listo. Revísalo en la app:\n{link}"
    what = "necesita tu decisión" if status == "paused" else "tiene una pieza lista para revisar" if status == "review" else "ha terminado una pieza"
    return f"🏭 {_label(factory)} {what}.\n{link}"


# --- Avisos -----------------------------------------------------------------

async def notify_review(account_id: int, factory: str, ref: Dict[str, Any]) -> bool:
    """Avisa por Telegram de que `factory` necesita revisión. Devuelve si envió algo.
    Un aviso por (sesión, estado): `metadata.telegram_notified` impide repetirlo."""
    account = await asyncio.to_thread(_account_row, account_id)
    chat_id = (account or {}).get("telegram_chat_id")
    if not chat_id:
        return False
    mode = review_mode_for(account.get("telegram_settings"), factory)
    if mode == "none":
        return False

    session_id = ref.get("session_id")
    marker = ref.get("marker") or ref.get("status")
    session_row = None
    if session_id:
        session_row = ref.get("session_data") or await asyncio.to_thread(_session_row, str(session_id))
        if ((session_row or {}).get("metadata") or {}).get("telegram_notified") == marker:
            return False

    editorial = _CANONICAL.get(factory, factory) == "editorial"
    if mode == "review" and editorial and ref.get("proposal_id") and ref.get("slots"):
        # La revisión del Editorial en el chat es la tarjeta de propuesta existente
        from services.telegram_service import TelegramService
        strategy_url = await asyncio.to_thread(_strategy_url, account_id)
        await TelegramService().send_proposal_card(
            str(chat_id), ref["proposal_id"], ref["slots"], str(account.get("user_id", "")),
            strategy_url=strategy_url,
        )
        sent = True
    elif mode == "review" and not editorial and _has_chat_review(ref):
        # El Editorial no tiene tarjeta genérica: sin propuesta, solo el aviso con enlace
        text, keyboard = _card(factory, ref)
        sent = await _send(str(chat_id), text, keyboard)
    else:
        sent = await _send(str(chat_id), _notice(factory, ref))

    if sent and session_id:
        await asyncio.to_thread(_merge_session_metadata, str(session_id), session_row, {"telegram_notified": marker})
    return bool(sent)


def notify_review_sync(account_id: int, factory: str, ref: Dict[str, Any]) -> bool:
    """Para hilos sin bucle de eventos (jobs, funciones sync). Nunca lanza: un aviso fallido no rompe el flujo."""
    try:
        return asyncio.run(notify_review(account_id, factory, ref))
    except Exception:
        logger.warning("telegram review notification failed account_id=%s factory=%s", account_id, factory, exc_info=True)
        return False


async def notify_session(session: Dict[str, Any], status: str) -> None:
    """Gancho de la línea: sesión que pasa a puerta (`paused`), `review` o `ready`. Best-effort."""
    try:
        ref: Dict[str, Any] = {"session_id": session["id"], "status": status, "session_data": session}
        metadata = session.get("metadata") or {}
        gate = metadata.get("gate") or {}
        canonical = _CANONICAL.get(session["workshop_type"], session["workshop_type"])
        if status == "paused":
            ref["marker"] = f"paused:{gate.get('step_key')}"
            ref["station"] = "fabrication"
            # La puerta de ángulos solo existe en Reacción Rápida; la del Editorial es el plan
            if gate.get("step_key") == "panel" and canonical == "quick_reaction":
                ref["door"] = "angles"
                ref["angles"] = await asyncio.to_thread(_panel_options, session["id"])
            elif gate.get("step_key") == "panel" and canonical == "editorial":
                ref["door"] = "plan"
        elif status == "review" and canonical == "editorial" and metadata.get("proposal_id"):
            slots = await asyncio.to_thread(_proposal_slots, metadata["proposal_id"])
            if slots:
                ref["proposal_id"] = metadata["proposal_id"]
                ref["slots"] = slots
        await notify_review(session["account_id"], session["workshop_type"], ref)
    except Exception:
        logger.warning("telegram session notification failed session=%s", session.get("id"), exc_info=True)


def _panel_options(session_id: str) -> List[Dict[str, Any]]:
    res = _db.get_supabase_admin_client().table("workshop_substeps").select("*")\
        .eq("session_id", session_id).eq("step_key", "panel").execute()
    best = ((res.data or [{}])[0].get("payload") or {}).get("best") or []
    return [{"title": f"{a.get('format', '')}: {a.get('angle', '')}"[:80]} for a in best]


# --- Botones ----------------------------------------------------------------

async def _maybe_await(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    result = await asyncio.to_thread(fn, *args, **kwargs)
    return await result if inspect.isawaitable(result) else result


def _spawn(coro: Awaitable[None]) -> None:
    task = asyncio.ensure_future(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def _chat_owns(account_id: int, chat_id: str) -> bool:
    row = await asyncio.to_thread(_account_row, account_id)
    stored = (row or {}).get("telegram_chat_id")
    return bool(stored) and bool(chat_id) and str(stored) == str(chat_id)


def _callback_chat(callback_query: Dict[str, Any]) -> str:
    return str((((callback_query.get("message") or {}).get("chat")) or {}).get("id") or "")


async def send_already_resolved(chat_id: str) -> None:
    await _send(chat_id, f"ℹ️ {ALREADY_RESOLVED}.")


async def handle_workshop_callback(callback_query: Dict[str, Any], account_id: int) -> None:
    """`ws:ang:<n>:<sesión>` · `ws:appr|cmt|regen:<sesión>`."""
    chat_id = _callback_chat(callback_query)
    if not await _chat_owns(account_id, chat_id):
        logger.warning("telegram workshop callback from a chat that does not own account %s", account_id)
        return
    parts = (callback_query.get("data") or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    session_id = parts[3] if action == "ang" and len(parts) > 3 else parts[2] if len(parts) > 2 else ""
    if not session_id or action not in ("ang", "appr", "cmt", "regen"):
        return

    row = await asyncio.to_thread(_session_row, session_id)
    if row is None or (row.get("account_id") is not None and row.get("account_id") != account_id):
        await send_already_resolved(chat_id)
        return
    expected = {"ang": ("paused",), "appr": ("review",), "cmt": ("review", "ready"), "regen": ("review",)}[action]
    status = await asyncio.to_thread(get_session_status, session_id)
    if status is not None and status not in expected:
        await send_already_resolved(chat_id)
        return

    from services.hermes.workshops import workshop_service as ws
    try:
        if action == "cmt":
            await _post("sendMessage", {
                "chat_id": chat_id,
                "text": f"✍️ Responde a este mensaje con tu comentario. [session:{session_id}]",
                "reply_markup": {"force_reply": True},
            })
            return
        if action == "regen":
            await _regenerate(ws, row, session_id, chat_id)
            return
        payload = {"chosen": int(parts[2])} if action == "ang" else None
        updated = await _maybe_await(ws.continue_session, session_id, *([payload] if payload else []))
    except (ws.WorkshopConflict, ws.WorkshopNotFound, ws.WorkshopInvalid):
        await send_already_resolved(chat_id)
        return
    if isinstance(updated, dict) and updated.get("status") == "running":
        _spawn(ws.run_line(session_id))
    await _send(chat_id, "✅ Ángulo elegido, Hermes sigue con la pieza." if action == "ang" else "✅ Aprobado.")


async def _regenerate(ws: Any, row: Dict[str, Any], session_id: str, chat_id: str) -> None:
    comment = ((row.get("metadata") or {}).get("telegram_comment") or "")[:MAX_COMMENT_LENGTH]
    piece_step = ws.get_workshop(row["workshop_type"]).PIECE_STEP
    if not piece_step or not comment:
        await send_already_resolved(chat_id)
        return
    key, slot_index = await _maybe_await(ws.request_piece_regeneration, session_id, piece_step)
    _spawn(ws.execute_substep(
        session_id, key, slot_index=slot_index, custom_instructions=comment, refresh_after=True
    ))
    await _send(chat_id, "🔄 Regenerando con tu comentario…")


async def handle_workshop_comment_reply(message: Dict[str, Any], account_id: int, session_id: str) -> None:
    """Respuesta a «Comentar»: el texto enseña al taller y la tarjeta ofrece regenerar."""
    chat_id = str((message.get("chat") or {}).get("id") or "")
    if not await _chat_owns(account_id, chat_id):
        return
    row = await asyncio.to_thread(_session_row, session_id)
    if row is not None and row.get("account_id") is not None and row.get("account_id") != account_id:
        return
    text = (message.get("text") or "").strip()
    from services.hermes.workshops import workshop_service as ws
    workshop_type = row.get("workshop_type") if row else None
    piece_step = None
    if workshop_type:
        try:
            piece_step = ws.get_workshop(workshop_type).PIECE_STEP
        except Exception:
            piece_step = None
    piece_ref = piece_step or "session"
    try:
        await asyncio.to_thread(ws.add_review_comment, session_id, piece_ref, text)
    except (ws.WorkshopConflict, ws.WorkshopNotFound, ws.WorkshopInvalid):
        await send_already_resolved(chat_id)
        return
    await asyncio.to_thread(_merge_session_metadata, session_id, row, {"telegram_comment": text[:MAX_COMMENT_LENGTH]})
    await _send(
        chat_id, "💬 Comentario guardado como regla del taller.",
        [[_button("Regenerar con el comentario 🔄", f"ws:regen:{session_id}")]],
    )


async def handle_insight_callback(callback_query: Dict[str, Any], account_id: int) -> None:
    """`rec:appr|disc:<recomendación>` (Radar) · `sug:acc|dis|rev:<decisión>` (Aprendizaje).
    `account_id` es la cuenta del elemento (`account_id_for_element`)."""
    chat_id = _callback_chat(callback_query)
    if not await _chat_owns(account_id, chat_id):
        return
    parts = (callback_query.get("data") or "").split(":")
    if len(parts) != 3 or not parts[2].isdigit():
        return
    kind, action, item_id = parts[0], parts[1], int(parts[2])
    from services.hermes.workshops.workshop_service import WorkshopConflict, WorkshopInvalid, WorkshopNotFound
    from services.strategy_suggestions import SuggestionConflict, SuggestionInvalid
    try:
        done = await asyncio.to_thread(_apply_insight_action, kind, action, item_id, account_id)
    except (WorkshopConflict, WorkshopNotFound, SuggestionConflict):
        done = None
    except (WorkshopInvalid, SuggestionInvalid) as e:
        await _send(chat_id, f"⚠️ No se pudo aplicar: {e}")
        return
    await _send(chat_id, f"✅ {done}" if done else f"ℹ️ {ALREADY_RESOLVED}.")


def _apply_insight_action(kind: str, action: str, item_id: int, account_id: int) -> Optional[str]:
    """Texto de confirmación, o None si ya no procede (otra cuenta, otra acción). Usa las
    mismas funciones que la app; un estado ya resuelto llega como excepción tipada."""
    if kind == "rec":
        from services.hermes.workshops import radar_recommendations as recs
        rec = recs.get_recommendation(item_id)
        if rec.get("account_id") != account_id:
            return None
        if action == "appr":
            recs.approve(rec)
            return "Recomendación aprobada."
        recs.discard(rec)
        return "Recomendación descartada."

    from services import strategy_suggestions
    db = _db.get_supabase_admin_client()
    res = db.table("agent_decisions").select("*").eq("id", item_id).execute()
    decision = res.data[0] if res.data else None
    if not decision or decision.get("account_id") != account_id:
        return None
    if action == "acc":
        strategy_suggestions.accept(db, decision)
        return "Sugerencia aceptada."
    if action == "dis":
        strategy_suggestions.dismiss(db, decision)
        return "Sugerencia descartada."
    if action == "rev":
        strategy_suggestions.revert(db, decision)
        return "Ajuste revertido."
    return None


SESSION_REPLY_PATTERN = re.compile(r"\[session:([\w-]+)\]")
