"""Revisión por Telegram de las fábricas de Hermes Studio (AD-20).

`notify_review` avisa (o muestra una tarjeta con botones) cuando una fábrica necesita
revisión; los `handle_*` ejecutan los botones con las mismas funciones que la app, tras
comprobar que el chat es dueño de la cuenta y que el estado sigue siendo el avisado.
"""

import asyncio
import inspect
import logging
import re
from datetime import datetime
from typing import Any, Awaitable, Callable, Dict, List, Optional

import httpx

import config
from database import supabase_client as _db
from models.schemas import TelegramSettings, TelegramSettingsPatch
from services.hermes.workshops.schedule_service import late_start_deadline
from utils.timezones import effective_timezone, to_local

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
_ELEMENT_TABLES = {
    "ws": "workshop_sessions",
    "rec": "account_performance_insights",
    "sug": "agent_decisions",
}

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
        destinations=stored.get("destinations") or {},
        notify_failures=stored.get("notify_failures") or {},
    )


def merge_settings(raw: Optional[Dict[str, Any]], patch: TelegramSettingsPatch) -> TelegramSettings:
    """Aplica solo los campos enviados y conserva el resto."""
    current = normalize_settings(raw).model_dump()
    changes = patch.model_dump(exclude_none=True)
    briefing = {**current.get("briefing", {}), **changes.pop("briefing", {})}
    review_mode = {**current.get("review_mode", {}), **changes.pop("review_mode", {})}
    destinations = {**current.get("destinations", {}), **changes.pop("destinations", {})}
    notify_failures = {**current.get("notify_failures", {}), **changes.pop("notify_failures", {})}
    return TelegramSettings(
        **{
            **current,
            **changes,
            "briefing": briefing,
            "review_mode": review_mode,
            "destinations": destinations,
            "notify_failures": notify_failures,
        }
    )


def review_mode_for(raw: Optional[Dict[str, Any]], factory: str) -> str:
    """`none` | `notify` | `review` de esa fábrica; sin ajuste guardado, el default
    (solo el Editorial revisa por Telegram)."""
    stored = (raw or {}).get("review_mode") or {}
    canonical = _CANONICAL.get(factory, factory)
    for key in [factory, *_FACTORY_KEYS.get(canonical, [])]:
        if key in stored:
            return stored[key]
    return "review" if canonical == "editorial" else "none"


def destination_for(
    raw: Optional[Dict[str, Any]], account: Optional[Dict[str, Any]], factory: str
) -> tuple:
    """`(chat_id, thread_id)` de la fábrica (AD-4): su destino configurado o, sin él, el chat
    principal de la cuenta (sin tema)."""
    stored = (raw or {}).get("destinations") or {}
    canonical = _CANONICAL.get(factory, factory)
    for key in [factory, *_FACTORY_KEYS.get(canonical, [])]:
        dest = stored.get(key)
        if isinstance(dest, dict) and dest.get("chat_id"):
            return str(dest["chat_id"]), dest.get("thread_id")
    main = (account or {}).get("telegram_chat_id")
    return (str(main) if main else None), None


def notify_failures_for(raw: Optional[Dict[str, Any]], factory: str) -> bool:
    """Si una fábrica silenciada avisa cuando falla."""
    stored = (raw or {}).get("notify_failures") or {}
    canonical = _CANONICAL.get(factory, factory)
    return any(stored.get(key) is True for key in [factory, *_FACTORY_KEYS.get(canonical, [])])


def is_notification_enabled(raw: Optional[Dict[str, Any]], flag: str) -> bool:
    """`notify_status` / `notify_reconnect`; activos salvo que se desactiven."""
    return (raw or {}).get(flag) is not False


# --- Acceso a datos (sync) --------------------------------------------------


def _account_row(account_id: Any) -> Optional[Dict[str, Any]]:
    res = (
        _db.get_supabase_admin_client()
        .table("instagram_accounts")
        .select("*")
        .eq("id", account_id)
        .execute()
    )
    return res.data[0] if res.data else None


def _session_row(session_id: str) -> Optional[Dict[str, Any]]:
    res = (
        _db.get_supabase_admin_client()
        .table("workshop_sessions")
        .select("*")
        .eq("id", session_id)
        .execute()
    )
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
    res = (
        _db.get_supabase_admin_client()
        .table(table)
        .select("account_id")
        .eq("id", item_id if kind == "ws" else int(item_id))
        .execute()
    )
    return res.data[0].get("account_id") if res.data else None


def _proposal_slots(proposal_id: Any) -> Optional[List[Dict[str, Any]]]:
    res = (
        _db.get_supabase_admin_client()
        .table("content_proposals")
        .select("*")
        .eq("id", proposal_id)
        .execute()
    )
    return (res.data[0].get("slots") or []) if res.data else None


def _strategy_url(account_id: Any) -> Optional[str]:
    """Enlace a la pestaña Publicación si quedan sugerencias pendientes (AD-7)."""
    res = (
        _db.get_supabase_admin_client()
        .table("agent_decisions")
        .select("id")
        .eq("account_id", account_id)
        .eq("status", "suggested")
        .limit(1)
        .execute()
    )
    return (
        f"{config.FRONTEND_URL}/strategy?account={account_id}&tab=publicacion" if res.data else None
    )


def _merge_session_metadata(
    session_id: str, row: Optional[Dict[str, Any]], changes: Dict[str, Any]
) -> None:
    metadata = {**((row or {}).get("metadata") or {}), **changes}
    _db.get_supabase_admin_client().table("workshop_sessions").update({"metadata": metadata}).eq(
        "id", session_id
    ).execute()


# --- Mensajes ---------------------------------------------------------------


def _bot_url(method: str) -> str:
    return f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{method}"


async def _post(method: str, payload: Dict[str, Any]) -> Any:
    async with httpx.AsyncClient() as client:
        return await client.post(_bot_url(method), json=payload)


async def _send(
    chat_id: str,
    text: str,
    keyboard: Optional[List[List[Dict[str, str]]]] = None,
    thread_id: Optional[int] = None,
    fallback_chat_id: Optional[str] = None,
    **extra: Any,
) -> bool:
    """Envía un mensaje. Con `thread_id`, si Telegram responde 400 (tema borrado o inválido)
    reintenta una vez en `fallback_chat_id` sin tema (AD-5): el aviso nunca se descarta."""
    payload: Dict[str, Any] = {"chat_id": chat_id, "text": text, **extra}
    if keyboard:
        payload["reply_markup"] = {"inline_keyboard": keyboard}
    if thread_id:
        payload["message_thread_id"] = thread_id
    resp = await _post("sendMessage", payload)
    status = getattr(resp, "status_code", 200)
    if status == 400 and thread_id:
        logger.warning(
            "telegram topic %s rejected in chat %s; falling back to main chat", thread_id, chat_id
        )
        retry = {k: v for k, v in payload.items() if k != "message_thread_id"}
        retry["chat_id"] = fallback_chat_id or chat_id
        resp = await _post("sendMessage", retry)
        status = getattr(resp, "status_code", 200)
    return status == 200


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


def _plan_door(ref: Dict[str, Any]) -> bool:
    return ref.get("door") == "plan"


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
    return ref.get("status") != "paused" or _angle_door(ref) or _plan_door(ref)


def _session_keyboard(factory: str, ref: Dict[str, Any]) -> List[List[Dict[str, str]]]:
    sid = str(ref["session_id"])
    if _angle_door(ref):
        angles = ref.get("angles") or []
        return [[_button(f"{i + 1}", f"ws:ang:{i}:{sid}") for i, _ in enumerate(angles)]]
    if _plan_door(ref):
        return [[_button("Aprobar plan ✅", f"ws:appr:{sid}")]]
    return [[_button("Aprobar ✅", f"ws:appr:{sid}"), _button("Comentar 💬", f"ws:cmt:{sid}")]]


def _card(factory: str, ref: Dict[str, Any]) -> tuple:
    """(texto, teclado) de la tarjeta de revisión según la fábrica (tabla de AD-20)."""
    canonical = _CANONICAL.get(factory, factory)
    if canonical == "radar":
        rid = str(ref["recommendation_id"])
        text = f"📡 Recomendación del Radar: {ref.get('title') or ''}"
        return text, [
            [_button("Aprobar ✅", f"rec:appr:{rid}"), _button("Descartar ❌", f"rec:disc:{rid}")]
        ]
    if canonical == "learning":
        did = str(ref["decision_id"])
        if ref.get("auto_applied"):
            return f"🧠 Billy ajustó tu estrategia: {ref.get('title') or ''}", [
                [_button("Revertir ↩️", f"sug:rev:{did}")]
            ]
        return (
            f"🧠 Sugerencia de Billy: {ref.get('title') or ''}",
            [[_button("Aceptar ✅", f"sug:acc:{did}"), _button("Descartar ❌", f"sug:dis:{did}")]],
        )
    sid = str(ref["session_id"])
    if _angle_door(ref):
        lines = [
            f"{i + 1}. {a.get('title') or a.get('angle') or ''}"
            for i, a in enumerate(ref.get("angles") or [])
        ]
        link = _link(factory, "fabrication", sid)
        text = (
            f"🎯 {_label(factory)}: elige un ángulo.\n"
            + "\n".join(lines)
            + f"\n\nO ábrelo en la app: {link}"
        )
        return text, _session_keyboard(factory, ref)
    link = _link(
        factory,
        ref.get("station") or _STATION_BY_STATUS.get(ref.get("status") or "", "review"),
        sid,
    )
    if _plan_door(ref):
        lines = [f"🗓️ {_label(factory)}: el plan de la semana está listo."]
        if ref.get("plan_summary"):
            lines.append(str(ref["plan_summary"]))
        if ref.get("panel_score") is not None:
            lines.append(f"Puntuación del panel: {ref['panel_score']}")
        lines.append(f"Para revisarlo en detalle, ábrelo en la app: {link}")
        return "\n".join(lines), _session_keyboard(factory, ref)
    text = (
        f"📝 {_label(factory)}: la pieza está lista para revisar. Apruébala o comenta qué cambiar.\n"
        f"Para editarla, ábrela en la app: {link}"
    )
    return text, _session_keyboard(factory, ref)


_GAP_SINGULAR = {"post": "post", "carousel": "carrusel", "story": "story", "reel": "reel"}
_GAP_PLURAL = {"post": "posts", "carousel": "carruseles", "story": "stories", "reel": "reels"}
_GAP_ORDER = ("carousel", "post", "story", "reel")


def _gaps_line(gaps: List[Dict[str, Any]]) -> str:
    """Resumen en una línea de los huecos sin foto del plan."""
    if not gaps:
        return ""
    counts: Dict[str, int] = {}
    for g in gaps:
        ct = str((g or {}).get("content_type") or "").lower()
        if ct:
            counts[ct] = counts.get(ct, 0) + 1
    if not counts:
        return ""
    ordered = [k for k in _GAP_ORDER if k in counts] + [k for k in counts if k not in _GAP_ORDER]
    parts = [
        f"{counts[k]} {(_GAP_SINGULAR if counts[k] == 1 else _GAP_PLURAL).get(k, k)}"
        for k in ordered
    ]
    detail = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " y " + parts[-1]
    total = sum(counts.values())
    verb = "Se queda 1 hueco sin foto" if total == 1 else f"Se quedan {total} huecos sin foto"
    return f"{verb}: {detail}."


def _notice(factory: str, ref: Dict[str, Any]) -> str:
    status = ref.get("status")
    if ref.get("recommendation_id") is not None:
        return f"📡 Nueva recomendación del Radar: {ref.get('title') or ''}\n{config.FRONTEND_URL}/studio?workshop=radar_intelligence&station=review"
    if ref.get("decision_id") is not None:
        return f"🧠 Billy tiene una sugerencia: {ref.get('title') or ''}\n{config.FRONTEND_URL}/studio?workshop=learning&station=review"
    station = ref.get("station") or _STATION_BY_STATUS.get(status or "", "review")
    link = _link(factory, station, str(ref["session_id"]))
    if status == "failed":
        return f"⚠️ {_label(factory)} ha fallado: {ref.get('error') or 'error desconocido'}\n{link}"
    if ref.get("door") == "plan":
        text = f"🗓️ {_label(factory)}: el plan de la semana está listo. Revísalo en la app:\n{link}"
    else:
        what = (
            "necesita tu decisión"
            if status == "paused"
            else "tiene una pieza lista para revisar"
            if status == "review"
            else "ha terminado una pieza"
        )
        text = f"🏭 {_label(factory)} {what}.\n{link}"
    gaps_text = _gaps_line(ref.get("gaps") or [])
    return f"{text}\n{gaps_text}" if gaps_text else text


# --- Avisos -----------------------------------------------------------------


async def notify_review(account_id: int, factory: str, ref: Dict[str, Any]) -> bool:
    """Avisa por Telegram de que `factory` necesita revisión. Devuelve si envió algo.
    Un aviso por (sesión, estado): `metadata.telegram_notified` impide repetirlo."""
    account = await asyncio.to_thread(_account_row, account_id)
    settings_raw = (account or {}).get("telegram_settings")
    chat_id, thread_id = destination_for(settings_raw, account, factory)
    if not chat_id:
        return False
    main_chat = str(account.get("telegram_chat_id") or chat_id)
    failed = ref.get("status") == "failed"
    mode = review_mode_for(settings_raw, factory)
    if mode == "none" and not (failed and notify_failures_for(settings_raw, factory)):
        return False
    if failed:
        mode = "notify"
    # Solo hay argumentos de enrutamiento si la fábrica tiene tema (sin él, el envío es el de siempre)
    routing: Dict[str, Any] = (
        {"thread_id": thread_id, "fallback_chat_id": main_chat} if thread_id else {}
    )

    session_id = ref.get("session_id")
    marker = ref.get("marker") or ref.get("status")
    session_row = None
    if session_id:
        session_row = ref.get("session_data") or await asyncio.to_thread(
            _session_row, str(session_id)
        )
        if ((session_row or {}).get("metadata") or {}).get("telegram_notified") == marker:
            return False

    editorial = _CANONICAL.get(factory, factory) == "editorial"
    if mode == "review" and editorial and ref.get("proposal_id") and ref.get("slots"):
        # La revisión del Editorial en el chat es la tarjeta de propuesta existente
        from services.telegram_service import TelegramService

        strategy_url = await asyncio.to_thread(_strategy_url, account_id)
        await TelegramService().send_proposal_card(
            str(chat_id),
            ref["proposal_id"],
            ref["slots"],
            str(account.get("user_id", "")),
            strategy_url=strategy_url,
            **routing,
        )
        sent = True
        gaps_text = _gaps_line(ref.get("gaps") or [])
        if gaps_text:
            await _send(str(chat_id), gaps_text, **routing)
    elif mode == "review" and (not editorial or _plan_door(ref)) and _has_chat_review(ref):
        # El Editorial no tiene tarjeta genérica: sin propuesta, solo el aviso con enlace
        text, keyboard = _card(factory, ref)
        sent = await _send(str(chat_id), text, keyboard, **routing)
    else:
        sent = await _send(str(chat_id), _notice(factory, ref), **routing)

    if sent and session_id:
        await asyncio.to_thread(
            _merge_session_metadata, str(session_id), session_row, {"telegram_notified": marker}
        )
    return bool(sent)


def notify_review_sync(account_id: int, factory: str, ref: Dict[str, Any]) -> bool:
    """Para hilos sin bucle de eventos (jobs, funciones sync). Nunca lanza: un aviso fallido no rompe el flujo."""
    try:
        return asyncio.run(notify_review(account_id, factory, ref))
    except Exception:
        logger.warning(
            "telegram review notification failed account_id=%s factory=%s",
            account_id,
            factory,
            exc_info=True,
        )
        return False


async def notify_schedule_skipped(account_id: int, factory: str, occurrence_iso: str) -> bool:
    """Avisa de que la ejecución programada de `factory` no arrancó porque hay algo sin revisar (AD-5).
    Ignora `review_mode`; una vez por ocurrencia (`last_skip_notice`). Best-effort: nunca lanza.
    Sin chat configurado no envía ni marca. Devuelve si envió."""
    try:
        account = await asyncio.to_thread(_account_row, account_id)
        if not account:
            return False
        schedule = account.get("studio_schedule") or {}
        entry = dict(schedule.get(factory) or {})
        if entry.get("last_skip_notice") == occurrence_iso:
            return False
        chat_id, thread_id = destination_for(account.get("telegram_settings"), account, factory)
        if not chat_id:
            return False
        main_chat = str(account.get("telegram_chat_id") or chat_id)
        routing: Dict[str, Any] = (
            {"thread_id": thread_id, "fallback_chat_id": main_chat} if thread_id else {}
        )
        occ_local = to_local(datetime.fromisoformat(occurrence_iso), effective_timezone(account))
        deadline = late_start_deadline(occ_local, factory)
        text = (
            f"🏭 {_label(factory)} no ha arrancado a su hora: aún tienes algo sin revisar. "
            f"Si lo resuelves a tiempo, arrancará sola (hasta las {deadline:%H:%M}); "
            "si no, esperará a la próxima ejecución."
        )
        if not await _send(str(chat_id), text, **routing):
            return False
        entry["last_skip_notice"] = occurrence_iso
        await asyncio.to_thread(_save_schedule_entry, account_id, schedule, factory, entry)
        return True
    except Exception:
        logger.warning(
            "schedule skip notice failed account_id=%s factory=%s",
            account_id,
            factory,
            exc_info=True,
        )
        return False


def _save_schedule_entry(
    account_id: Any, schedule: Dict[str, Any], factory: str, entry: Dict[str, Any]
) -> None:
    _db.get_supabase_admin_client().table("instagram_accounts").update(
        {"studio_schedule": {**schedule, factory: entry}}
    ).eq("id", account_id).execute()


async def notify_session(session: Dict[str, Any], status: str) -> None:
    """Gancho de la línea: sesión que pasa a puerta (`paused`), `review`, `ready` o `failed`. Best-effort."""
    try:
        ref: Dict[str, Any] = {
            "session_id": session["id"],
            "status": status,
            "session_data": session,
        }
        metadata = session.get("metadata") or {}
        if metadata.get("plan_gaps"):
            ref["gaps"] = metadata["plan_gaps"]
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
                ref.update(
                    await asyncio.to_thread(
                        _plan_info, session["id"], metadata.get("plan_gaps") or []
                    )
                )
        elif status == "failed":
            failure = metadata.get("failure") or {}
            ref["error"] = failure.get("message")
            # Un fallo = (paso, momento en que la sesión pasó a failed): reintentar y volver a fallar avisa otra vez
            ref["marker"] = f"failed:{failure.get('step_key')}:{session.get('updated_at')}"
            ref["station"] = "fabrication"
        elif status == "review" and canonical == "editorial" and metadata.get("proposal_id"):
            slots = await asyncio.to_thread(_proposal_slots, metadata["proposal_id"])
            if slots:
                ref["proposal_id"] = metadata["proposal_id"]
                ref["slots"] = slots
        await notify_review(session["account_id"], session["workshop_type"], ref)
    except Exception:
        logger.warning(
            "telegram session notification failed session=%s", session.get("id"), exc_info=True
        )


def _plan_info(session_id: str, gaps: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Resumen del plan y puntuación media del panel de audiencia, para la tarjeta de la puerta del plan."""
    res = (
        _db.get_supabase_admin_client()
        .table("workshop_substeps")
        .select("*")
        .eq("session_id", session_id)
        .eq("step_key", "panel")
        .execute()
    )
    slots = ((res.data or [{}])[0].get("payload") or {}).get("slots") or []
    from services.telegram_service import _FORMAT_LABELS_ES, _day_es

    lines = [
        f"• {_day_es(s.get('day', ''))}: {s.get('topic') or ''} "
        f"({_FORMAT_LABELS_ES.get(s.get('content_type') or '', s.get('content_type') or '—')})"
        for s in slots
    ]
    scores = [(s.get("panel") or {}).get("score") for s in slots]
    scores = [x for x in scores if isinstance(x, (int, float))]
    summary = f"{len(slots)} piezas:\n" + "\n".join(lines) if slots else ""
    gaps_text = _gaps_line(gaps or [])
    if gaps_text:
        summary = f"{summary}\n{gaps_text}" if summary else gaps_text
    info: Dict[str, Any] = {"plan_summary": summary} if summary else {}
    if scores:
        info["panel_score"] = f"{sum(scores) / len(scores):.1f}/10"
    return info


def _panel_options(session_id: str) -> List[Dict[str, Any]]:
    res = (
        _db.get_supabase_admin_client()
        .table("workshop_substeps")
        .select("*")
        .eq("session_id", session_id)
        .eq("step_key", "panel")
        .execute()
    )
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
    """El chat es el principal de la cuenta o uno de sus destinos por fábrica (AD-6)."""
    row = await asyncio.to_thread(_account_row, account_id)
    if not row or not chat_id:
        return False
    allowed = {str(row["telegram_chat_id"])} if row.get("telegram_chat_id") else set()
    for dest in ((row.get("telegram_settings") or {}).get("destinations") or {}).values():
        if isinstance(dest, dict) and dest.get("chat_id"):
            allowed.add(str(dest["chat_id"]))
    return str(chat_id) in allowed


def _callback_chat(callback_query: Dict[str, Any]) -> str:
    return str((((callback_query.get("message") or {}).get("chat")) or {}).get("id") or "")


async def send_already_resolved(chat_id: str) -> None:
    await _send(chat_id, f"ℹ️ {ALREADY_RESOLVED}.")


async def handle_workshop_callback(callback_query: Dict[str, Any], account_id: int) -> None:
    """`ws:ang:<n>:<sesión>` · `ws:appr|cmt|regen:<sesión>`."""
    chat_id = _callback_chat(callback_query)
    if not await _chat_owns(account_id, chat_id):
        logger.warning(
            "telegram workshop callback from a chat that does not own account %s", account_id
        )
        return
    parts = (callback_query.get("data") or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    session_id = (
        parts[3] if action == "ang" and len(parts) > 3 else parts[2] if len(parts) > 2 else ""
    )
    if not session_id or action not in ("ang", "appr", "cmt", "regen"):
        return

    row = await asyncio.to_thread(_session_row, session_id)
    if row is None or (row.get("account_id") is not None and row.get("account_id") != account_id):
        await send_already_resolved(chat_id)
        return
    # La puerta del plan del Editorial (`paused` en el panel) también se aprueba con `ws:appr`
    plan_door = ((row.get("metadata") or {}).get("gate") or {}).get(
        "step_key"
    ) == "panel" and _CANONICAL.get(row.get("workshop_type") or "") == "editorial"
    expected = {
        "ang": ("paused",),
        "appr": ("review", "paused") if plan_door else ("review",),
        "cmt": ("review", "ready"),
        "regen": ("review",),
    }[action]
    status = await asyncio.to_thread(get_session_status, session_id)
    if status is not None and status not in expected:
        await send_already_resolved(chat_id)
        return

    from services.hermes.workshops import workshop_service as ws

    try:
        if action == "cmt":
            await _post(
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": f"✍️ Responde a este mensaje con tu comentario. [session:{session_id}]",
                    "reply_markup": {"force_reply": True},
                },
            )
            return
        if action == "regen":
            await _regenerate(ws, row, session_id, chat_id)
            return
        payload = {"chosen": int(parts[2])} if action == "ang" else None
        updated = await _maybe_await(
            ws.continue_session, session_id, *([payload] if payload else [])
        )
    except (ws.WorkshopConflict, ws.WorkshopNotFound, ws.WorkshopInvalid):
        await send_already_resolved(chat_id)
        return
    if isinstance(updated, dict) and updated.get("status") == "running":
        _spawn(ws.run_line(session_id))
    await _send(
        chat_id,
        "✅ Ángulo elegido, Billy sigue con la pieza." if action == "ang" else "✅ Aprobado.",
    )


async def _regenerate(ws: Any, row: Dict[str, Any], session_id: str, chat_id: str) -> None:
    comment = ((row.get("metadata") or {}).get("telegram_comment") or "")[:MAX_COMMENT_LENGTH]
    piece_step = ws.get_workshop(row["workshop_type"]).PIECE_STEP
    if not piece_step or not comment:
        await send_already_resolved(chat_id)
        return
    key, slot_index = await _maybe_await(ws.request_piece_regeneration, session_id, piece_step)
    _spawn(
        ws.execute_substep(
            session_id, key, slot_index=slot_index, custom_instructions=comment, refresh_after=True
        )
    )
    await _send(chat_id, "🔄 Regenerando con tu comentario…")


async def handle_workshop_comment_reply(
    message: Dict[str, Any], account_id: int, session_id: str
) -> None:
    """Respuesta a «Comentar»: el texto enseña al taller y la tarjeta ofrece regenerar."""
    chat_id = str((message.get("chat") or {}).get("id") or "")
    if not await _chat_owns(account_id, chat_id):
        return
    row = await asyncio.to_thread(_session_row, session_id)
    if (
        row is not None
        and row.get("account_id") is not None
        and row.get("account_id") != account_id
    ):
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
    await asyncio.to_thread(
        _merge_session_metadata, session_id, row, {"telegram_comment": text[:MAX_COMMENT_LENGTH]}
    )
    await _send(
        chat_id,
        "💬 Comentario guardado como regla de la fábrica.",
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
    from services.hermes.workshops.workshop_service import (
        WorkshopConflict,
        WorkshopInvalid,
        WorkshopNotFound,
    )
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
