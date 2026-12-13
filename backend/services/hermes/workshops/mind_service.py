"""Hermes Mind en las fábricas (AD-17): a qué fábrica pertenece cada decisión, el
resumen por fábrica que pinta la Planta y la lista filtrada de la pestaña Mente.

`factory_of` es determinista: con subpaso, el taller de su sesión; sin él, por
origen (Telegram, referentes, sugerencias/ajustes de Aprendizaje) y, si no, el
Editorial (las decisiones de la antigua sesión semanal)."""

import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from models.schemas import WorkshopType
from services.hermes.workshops.workshop_service import WorkshopConflict, WorkshopNotFound
from utils.timezones import effective_timezone, to_local

FACTORIES: List[str] = [w.value for w in WorkshopType] + ["learning", "telegram"]
LEARNING_TYPES = {"suggest_schedule_change", "suggest_mix_change"}
INFLUENCE_KINDS = {"directive": "directives", "lesson": "lessons", "rule": "rules"}
MIND_WINDOW_DAYS = 30
# Decisiones recientes que se leen para filtrar por fábrica (la fábrica no es columna)
LIST_SCAN_LIMIT = 200
# Decisiones recientes que se leen para las estadísticas de contexto
STATS_SCAN_LIMIT = 1000

# Mismo mapa que `verbFor` del frontend; el resto muestra su decision_type
DECISION_VERBS = {
    "supabase_create_post": "Creó un post",
    "supabase_create_proposal": "Creó una propuesta",
    "suggest_schedule_change": "Sugirió un horario",
    "suggest_mix_change": "Sugirió una mezcla",
    "suggest_pillars_change": "Sugirió pilares",
    "rapid_reaction_angle": "Eligió el ángulo",
    "daily_stories_angle": "Eligió el enfoque",
    "repurposing_evergreen_concept": "Seleccionó el concepto",
    "rapid_panel": "Consultó al panel",
    "stories_sequence": "Creó la secuencia",
    "repurposing_piece": "Reformuló la pieza",
}


def _substep_factories(db_client: Any, substep_ids: Iterable[Any]) -> Dict[str, str]:
    """subpaso → tipo de taller de su sesión, con dos consultas en lote."""
    ids = list({s for s in substep_ids if s is not None})
    if not ids:
        return {}
    substeps = (
        db_client.table("workshop_substeps").select("id, session_id").in_("id", ids).execute().data
        or []
    )
    session_ids = list({s["session_id"] for s in substeps if s.get("session_id")})
    if not session_ids:
        return {}
    sessions = (
        db_client.table("workshop_sessions")
        .select("id, workshop_type")
        .in_("id", session_ids)
        .execute()
        .data
        or []
    )
    type_by_session = {str(s["id"]): s.get("workshop_type") for s in sessions}
    return {
        str(s["id"]): type_by_session[str(s["session_id"])]
        for s in substeps
        if type_by_session.get(str(s["session_id"]))
    }


def factory_of(
    decision: Dict[str, Any],
    db_client: Any = None,
    substep_factories: Optional[Dict[str, str]] = None,
) -> str:
    """Fábrica de la Planta a la que pertenece una decisión (exactamente una)."""
    substep_id = decision.get("substep_id")
    if substep_id is not None:
        if substep_factories is None and db_client is not None:
            substep_factories = _substep_factories(db_client, [substep_id])
        workshop_type = (substep_factories or {}).get(str(substep_id))
        if workshop_type:
            return workshop_type

    tool_args = decision.get("tool_args") or {}
    if tool_args.get("origin") == "telegram":
        return "telegram"
    if tool_args.get("source") in ("reference_accounts", "radar_recommendations"):
        return WorkshopType.RADAR_INTELLIGENCE.value
    if decision.get("decision_type") in LEARNING_TYPES or decision.get("status") == "auto_applied":
        return "learning"
    return WorkshopType.EDITORIAL_PLANNER.value


def _influence_ids(decision: Dict[str, Any]) -> Dict[str, List[Any]]:
    """Ids de directivas y lecciones (`tool_args.influences`, `{id, title}` o id suelto)
    y de reglas (`applied_rule_ids`)."""
    influences = (decision.get("tool_args") or {}).get("influences") or {}
    result: Dict[str, List[Any]] = {}
    for key in ("directives", "lessons"):
        items = influences.get(key) or []
        result[key] = [i.get("id") if isinstance(i, dict) else i for i in items]
        result[key] = [i for i in result[key] if i is not None]
    result["rules"] = list(decision.get("applied_rule_ids") or [])
    return result


def _influence_items(decision: Dict[str, Any]) -> Dict[str, List[Any]]:
    """Directivas y lecciones de una decisión tal como se guardaron: `{id, title}`
    para que la UI pinte títulos, o el id suelto de las decisiones antiguas."""
    influences = (decision.get("tool_args") or {}).get("influences") or {}
    result: Dict[str, List[Any]] = {}
    for key in ("directives", "lessons"):
        result[key] = [
            {"id": i["id"], "title": i.get("title")} if isinstance(i, dict) else i
            for i in (influences.get(key) or [])
            if (i.get("id") if isinstance(i, dict) else i) is not None
        ]
    return result


def _item_id(item: Any) -> Any:
    return item["id"] if isinstance(item, dict) else item


def _decisions_since(db_client: Any, account_id: int, cutoff: datetime) -> List[Dict[str, Any]]:
    rows = (
        db_client.table("agent_decisions")
        .select("*")
        .eq("account_id", account_id)
        .gte("created_at", cutoff.isoformat())
        .execute()
        .data
        or []
    )
    return [
        r
        for r in rows
        if _parse_ts(r.get("created_at")) and _parse_ts(r.get("created_at")) >= cutoff
    ]


def _parse_ts(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def _attributed(db_client: Any, decisions: List[Dict[str, Any]]) -> List[tuple]:
    substep_map = _substep_factories(db_client, (d.get("substep_id") for d in decisions))
    return [(factory_of(d, substep_factories=substep_map), d) for d in decisions]


def _post_factories(
    db_client: Any, account_id: int, post_ids: List[Any], attributed: List[tuple]
) -> Dict[str, str]:
    """post → fábrica que lo creó: la sesión cuyo `metadata.post_ids` lo contiene o,
    si no, la decisión (no de Telegram) que lo creó."""
    wanted = {str(p) for p in post_ids if p is not None}
    if not wanted:
        return {}
    result: Dict[str, str] = {}
    sessions = (
        db_client.table("workshop_sessions")
        .select("id, workshop_type, metadata")
        .eq("account_id", account_id)
        .execute()
        .data
        or []
    )
    for session in sessions:
        for post_id in (session.get("metadata") or {}).get("post_ids") or []:
            if str(post_id) in wanted and session.get("workshop_type"):
                result.setdefault(str(post_id), session["workshop_type"])
    for factory, decision in attributed:
        post_id = decision.get("related_post_id")
        if factory != "telegram" and post_id is not None and str(post_id) in wanted:
            result.setdefault(str(post_id), factory)
    return result


def mind_summary(db_client: Any, account_id: int) -> Dict[str, Dict[str, Any]]:
    """Por fábrica: última decisión de los últimos 30 días, sus influencias, cuántas
    decisiones usó cada tipo, reglas activas del taller y (Telegram) qué posts editó."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=MIND_WINDOW_DAYS)
    attributed = _attributed(db_client, _decisions_since(db_client, account_id, cutoff))

    rules = (
        db_client.table("account_brand_rules")
        .select("id, workshop_type, is_active")
        .eq("account_id", account_id)
        .eq("is_active", True)
        .execute()
        .data
        or []
    )
    rule_counts = Counter(r.get("workshop_type") for r in rules if r.get("workshop_type"))

    telegram_posts = [d.get("related_post_id") for f, d in attributed if f == "telegram"]
    post_factories = _post_factories(db_client, account_id, telegram_posts, attributed)

    summary: Dict[str, Dict[str, Any]] = {}
    for factory in FACTORIES:
        own = [d for f, d in attributed if f == factory]
        latest = max(own, key=lambda d: _parse_ts(d.get("created_at"))) if own else None
        influences: Dict[str, List[Any]] = {"directives": [], "lessons": [], "rules": []}
        counts: Counter = Counter()
        for decision in own:
            for kind, ids in _influence_ids(decision).items():
                if ids:
                    counts[kind] += 1
            for i in decision.get("applied_rule_ids") or []:
                if i not in influences["rules"]:
                    influences["rules"].append(i)
            for kind, items in _influence_items(decision).items():
                for item in items:
                    idx = next(
                        (
                            n
                            for n, x in enumerate(influences[kind])
                            if _item_id(x) == _item_id(item)
                        ),
                        None,
                    )
                    if idx is None:
                        influences[kind].append(item)
                    elif isinstance(item, dict) and not isinstance(influences[kind][idx], dict):
                        influences[kind][idx] = item  # el título gana al id suelto
        edited = Counter(
            post_factories[str(d["related_post_id"])]
            for d in own
            if factory == "telegram"
            and d.get("related_post_id") is not None
            and str(d["related_post_id"]) in post_factories
        )
        summary[factory] = {
            "latest": None
            if latest is None
            else {
                "decision_id": latest["id"],
                "verb": DECISION_VERBS.get(
                    latest.get("decision_type"), latest.get("decision_type") or ""
                ),
                "decision_type": latest.get("decision_type") or "",
                "confidence": latest.get("confidence_score"),
                "created_at": latest.get("created_at"),
            },
            "influences": influences,
            "influence_counts": dict(counts),
            "rule_count": rule_counts.get(factory, 0),
            "edited_posts_of": list(edited),
            "edited_counts": dict(edited),
        }
    return summary


def _uses_influence(decision: Dict[str, Any], influence: str) -> bool:
    kind, _, influence_id = influence.partition(":")
    ids = _influence_ids(decision).get(INFLUENCE_KINDS.get(kind, ""), [])
    return any(str(i) == influence_id for i in ids)


def list_decisions(
    db_client: Any,
    account_id: int,
    factory: str,
    influence: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Decisiones recientes de una fábrica (opcionalmente las que usaron una
    influencia `directive:id | lesson:id | rule:id`), de la más nueva a la más antigua."""
    rows = (
        db_client.table("agent_decisions")
        .select("*")
        .eq("account_id", account_id)
        .order("created_at", desc=True)
        .limit(LIST_SCAN_LIMIT)
        .execute()
        .data
        or []
    )
    rows.sort(
        key=lambda d: _parse_ts(d.get("created_at")) or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    selected = [
        d
        for f, d in _attributed(db_client, rows)
        if f == factory and (not influence or _uses_influence(d, influence))
    ][:limit]
    for d in selected:
        d["influences"] = {**_influence_items(d), "rules": list(d.get("applied_rule_ids") or [])}
    return enrich_decisions(db_client, selected)


def list_workshop_rules(
    db_client: Any, account_id: int, workshop_type: Optional[str]
) -> List[Dict[str, Any]]:
    """Reglas activas de la pestaña Mente: las globales (workshop_type NULL) más las
    de ese taller, nunca las de otro (AD-5)."""
    rows = (
        db_client.table("account_brand_rules")
        .select("*")
        .eq("account_id", account_id)
        .eq("is_active", True)
        .execute()
        .data
        or []
    )
    rules = [r for r in rows if r.get("workshop_type") in (None, workshop_type)]
    conflicts = _rule_conflicts(db_client, account_id, [r["id"] for r in rules])
    return [{**r, **conflicts.get(r["id"], {"conflicts_with": None})} for r in rules]


def _rule_conflicts(
    db_client: Any, account_id: int, rule_ids: Iterable[Any]
) -> Dict[Any, Dict[str, Any]]:
    """Para cada regla con `conflicts_with_id`: `{conflicts_with: {id, rule_text}, conflict_status}`.
    Las reglas sin contradicción no aparecen."""
    ids = [i for i in rule_ids if i is not None]
    if not ids:
        return {}
    rules = (
        db_client.table("account_brand_rules")
        .select("*")
        .eq("account_id", account_id)
        .execute()
        .data
        or []
    )
    by_id = {str(r["id"]): r for r in rules}
    out: Dict[Any, Dict[str, Any]] = {}
    for rid in ids:
        rule = by_id.get(str(rid))
        other = (
            by_id.get(str(rule.get("conflicts_with_id")))
            if rule and rule.get("conflicts_with_id")
            else None
        )
        if other:
            out[rid] = {
                "conflicts_with": {"id": other["id"], "rule_text": other.get("rule_text")},
                "conflict_status": rule.get("conflict_status"),
            }
    return out


def resolve_rule_conflict(db_client: Any, rule_id: int, resolution: str) -> Dict[str, Any]:
    """Resuelve una corrección que contradice otra regla. Idempotente: repetir la misma
    resolución devuelve el mismo estado. `replaced` activa la nueva y desactiva la antigua,
    `kept_both` activa la nueva y deja la antigua, `cancelled` borra la nueva."""
    rule = get_rule(db_client, rule_id)
    if rule is None:
        if resolution == "cancelled":
            # Ya cancelada (borrada): repetir devuelve el mismo resultado.
            return {"id": rule_id, "deleted": True}
        raise WorkshopNotFound("Regla no encontrada")
    old_id = rule.get("conflicts_with_id")
    if not old_id:
        raise WorkshopConflict("La regla no tiene ningún conflicto que resolver")
    status = rule.get("conflict_status")
    if status in ("replaced", "kept_both"):
        if status == resolution:
            return rule
        raise WorkshopConflict("El conflicto ya se resolvió de otra forma")
    if resolution == "cancelled":
        db_client.table("account_brand_rules").delete().eq("id", rule_id).execute()
        return {"id": rule_id, "deleted": True}
    now = datetime.now(timezone.utc).isoformat()
    if resolution == "replaced":
        db_client.table("account_brand_rules").update({"is_active": False, "updated_at": now}).eq(
            "id", old_id
        ).execute()
    rows = (
        db_client.table("account_brand_rules")
        .update({"is_active": True, "conflict_status": resolution, "updated_at": now})
        .eq("id", rule_id)
        .execute()
        .data
        or []
    )
    return rows[0] if rows else {**rule, "is_active": True, "conflict_status": resolution}


def get_rule(db_client: Any, rule_id: int) -> Optional[Dict[str, Any]]:
    rows = db_client.table("account_brand_rules").select("*").eq("id", rule_id).execute().data or []
    return rows[0] if rows else None


def deactivate_rule(db_client: Any, rule_id: int) -> Dict[str, Any]:
    """Desactiva una regla (no se borra: las decisiones la siguen citando)."""
    changes = {"is_active": False, "updated_at": datetime.now(timezone.utc).isoformat()}
    rows = (
        db_client.table("account_brand_rules").update(changes).eq("id", rule_id).execute().data
        or []
    )
    return rows[0] if rows else {"id": rule_id, **changes}


def activate_rule(db_client: Any, rule_id: int) -> Dict[str, Any]:
    """Reactiva una regla (por ejemplo una versión anterior al limpiar o restaurar).
    Rechaza con 409 si alguna regla sucesora (previous_version_id = rule_id) sigue activa."""
    active_successors = (
        db_client.table("account_brand_rules")
        .select("id")
        .eq("previous_version_id", rule_id)
        .eq("is_active", True)
        .execute()
        .data
        or []
    )
    if active_successors:
        raise WorkshopConflict(
            "No se puede reactivar una versión anterior mientras su sucesora siga activa"
        )
    changes = {"is_active": True, "updated_at": datetime.now(timezone.utc).isoformat()}
    rows = (
        db_client.table("account_brand_rules").update(changes).eq("id", rule_id).execute().data
        or []
    )
    return rows[0] if rows else {"id": rule_id, **changes}


SPANISH_WEEKDAYS_SHORT = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
SPANISH_MONTHS_SHORT = [
    "ene",
    "feb",
    "mar",
    "abr",
    "may",
    "jun",
    "jul",
    "ago",
    "sep",
    "oct",
    "nov",
    "dic",
]
FORMAT_LABELS = {"post": "Post", "carousel": "Carrusel", "reel": "Reel", "story": "Story"}


def _spanish_day(value: Any, tz: str) -> Optional[str]:
    """`vie, 20 nov` de una fecha ISO en la zona de la cuenta."""
    ts = _parse_ts(value)
    if ts is None:
        return None
    local = to_local(ts, tz)
    return f"{SPANISH_WEEKDAYS_SHORT[local.weekday()]}, {local.day} {SPANISH_MONTHS_SHORT[local.month - 1]}"


def _post_label(post: Dict[str, Any], slot: Optional[Dict[str, Any]], tz: str) -> str:
    """ "vie, 20 nov · Story · Sabores locales": día y fecha locales, formato y título del slot."""
    fmt = str(post.get("content_format") or post.get("post_type") or "post").lower()
    parts = [
        _spanish_day(post.get("scheduled_at"), tz) or f"#{post['id']}",
        FORMAT_LABELS.get(fmt, "Post"),
    ]
    title = (slot or {}).get("theme") or (slot or {}).get("topic")
    if title:
        parts.append(str(title))
    return " · ".join(parts)


def _proposals_by_substep(db_client: Any, substep_ids: List[Any]) -> Dict[Any, Any]:
    """`substep_id` → `proposal_id` de la sesión de ese subpaso (solo los que la tienen)."""
    if not substep_ids:
        return {}
    sub_res = (
        db_client.table("workshop_substeps")
        .select("id, session_id")
        .in_("id", list(set(substep_ids)))
        .execute()
    )
    session_by_substep = {s["id"]: s["session_id"] for s in (sub_res.data or [])}
    if not session_by_substep:
        return {}
    ses_res = (
        db_client.table("workshop_sessions")
        .select("id, metadata")
        .in_("id", list(set(session_by_substep.values())))
        .execute()
    )
    proposal_by_session = {
        s["id"]: (s.get("metadata") or {}).get("proposal_id") for s in (ses_res.data or [])
    }
    return {
        sub_id: proposal_by_session[ses_id]
        for sub_id, ses_id in session_by_substep.items()
        if proposal_by_session.get(ses_id)
    }


# Sesión aún sin resultado: la decisión está pendiente de la revisión del usuario
_PENDING_SESSION_STATUSES = {"queued", "running", "paused", "review", "ready"}
_OVERRIDDEN_RE = re.compile(r"#(\d+)")
THUMBNAIL_BUCKET = "thumbnails"


def _session_status_by_substep(db_client: Any, substep_ids: List[Any]) -> Dict[Any, str]:
    """`substep_id` → estado de la sesión de ese subpaso (dos consultas en lote)."""
    ids = list({s for s in substep_ids if s is not None})
    if not ids:
        return {}
    substeps = (
        db_client.table("workshop_substeps").select("id, session_id").in_("id", ids).execute().data
        or []
    )
    session_ids = list({s["session_id"] for s in substeps if s.get("session_id")})
    if not session_ids:
        return {}
    sessions = (
        db_client.table("workshop_sessions")
        .select("id, status")
        .in_("id", session_ids)
        .execute()
        .data
        or []
    )
    status_by_session = {str(s["id"]): s.get("status") for s in sessions}
    return {
        s["id"]: status_by_session[str(s["session_id"])]
        for s in substeps
        if str(s.get("session_id")) in status_by_session
    }


def _overridden_ids(db_client: Any, account_id: Any) -> set:
    """Ids de decisiones que el usuario corrigió después (`HERMES_MIND_OVERRIDE` cita `#id`)."""
    rows = (
        db_client.table("agent_memory")
        .select("content")
        .eq("account_id", account_id)
        .eq("role", "correction")
        .eq("content->>edit_type", "HERMES_MIND_OVERRIDE")
        .execute()
        .data
        or []
    )
    return {
        m.group(1)
        for row in rows
        for m in [_OVERRIDDEN_RE.search(str((row.get("content") or {}).get("resolution") or ""))]
        if m
    }


def decision_outcome(
    decision: Dict[str, Any],
    session_status: Optional[str],
    proposal: Optional[Dict[str, Any]],
    overridden: set,
) -> str:
    """`bad` (anulada, descartada, pieza descartada o corrección posterior), `pending` (la
    sesión espera revisión o aún no hay resultado) o `good`."""
    if decision.get("status") in ("overridden", "dismissed"):
        return "bad"
    if decision.get("target_label") == "Pieza descartada":
        return "bad"
    if (
        proposal is not None
        and proposal.get("status") == "rejected"
        and decision.get("related_proposal_id")
    ):
        return "bad"
    if str(decision.get("id")) in overridden or session_status == "discarded":
        return "bad"
    if session_status in _PENDING_SESSION_STATUSES:
        return "pending"
    if session_status is None and decision.get("status") == "suggested":
        return "pending"
    return "good"


def _thumbnail_url(db_client: Any, path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    try:
        return db_client.storage.from_(THUMBNAIL_BUCKET).get_public_url(path)
    except Exception:
        return None


def _context_summaries(
    db_client: Any, decisions: List[Dict[str, Any]]
) -> Dict[Any, Dict[str, Any]]:
    """`context_refs` de cada decisión → `{recorded, groups: {grupo: [{id, title}]}}` con una
    sola consulta de bloques (solo ids y títulos)."""
    ids = list(
        {
            i
            for d in decisions
            for group_ids in (d.get("context_refs") or {}).values()
            for i in group_ids
        }
    )
    titles: Dict[Any, str] = {}
    if ids:
        rows = (
            db_client.table("decision_context_blocks")
            .select("id, title")
            .in_("id", ids)
            .execute()
            .data
            or []
        )
        titles = {r["id"]: r.get("title") for r in rows}
    summaries: Dict[Any, Dict[str, Any]] = {}
    for d in decisions:
        refs = d.get("context_refs")
        groups = {
            group: [{"id": i, "title": titles[i]} for i in group_ids if i in titles]
            for group, group_ids in (refs or {}).items()
        }
        summaries[d["id"]] = {
            "recorded": refs is not None,
            "groups": {g: v for g, v in groups.items() if v},
        }
    return summaries


def enrich_decisions(db_client: Any, decisions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Añade a cada decisión una etiqueta corta en español de a qué se refiere (día,
    formato y título de la pieza; "Pieza descartada" si el post ya no existe;
    "Propuesta semanal" o la campaña) y la semana de su propuesta, para que la
    tarjeta lo diga sin otra petición."""
    post_ids = [d["related_post_id"] for d in decisions if d.get("related_post_id")]
    posts_by_id = {}
    if post_ids:
        posts_res = (
            db_client.table("posts")
            .select("id, post_type, content_format, scheduled_at, media_url, drive_file_id")
            .in_("id", post_ids)
            .execute()
        )
        posts_by_id = {p["id"]: p for p in (posts_res.data or [])}
    # Las decisiones de Plan, Panel y Producción del Editorial no traen la propuesta:
    # se resuelve desde su subpaso (substep_id → sesión → metadata.proposal_id)
    proposal_by_substep = _proposals_by_substep(
        db_client,
        [
            d["substep_id"]
            for d in decisions
            if d.get("substep_id") and not d.get("related_proposal_id")
        ],
    )
    for d in decisions:
        if not d.get("related_proposal_id") and d.get("substep_id") in proposal_by_substep:
            d["_resolved_proposal_id"] = proposal_by_substep[d["substep_id"]]
    proposal_ids = list(
        {
            d.get("related_proposal_id") or d.get("_resolved_proposal_id")
            for d in decisions
            if d.get("related_proposal_id") or d.get("_resolved_proposal_id")
        }
    )
    proposals_by_id: Dict[Any, Dict[str, Any]] = {}
    if proposal_ids:
        prop_res = (
            db_client.table("content_proposals")
            .select("id, week_start, slots, status")
            .in_("id", proposal_ids)
            .execute()
        )
        proposals_by_id = {p["id"]: p for p in (prop_res.data or [])}
    account_ids = list({d["account_id"] for d in decisions if d.get("account_id") is not None})
    tz_by_account: Dict[Any, str] = {}
    if account_ids:
        acc_res = (
            db_client.table("instagram_accounts")
            .select("id, primary_timezone, detected_timezone")
            .in_("id", account_ids)
            .execute()
        )
        tz_by_account = {a["id"]: effective_timezone(a) for a in (acc_res.data or [])}
    campaign_ids = list({d["campaign_id"] for d in decisions if d.get("campaign_id")})
    campaigns_by_id = {}
    if campaign_ids:
        camp_res = (
            db_client.table("monthly_campaigns")
            .select("id, title")
            .in_("id", campaign_ids)
            .execute()
        )
        campaigns_by_id = {c["id"]: c for c in (camp_res.data or [])}

    for d in decisions:
        target = None
        d["media_url"] = None
        d["post_type"] = None
        d["drive_file_id"] = None
        resolved_proposal_id = d.pop("_resolved_proposal_id", None)
        proposal_id = d.get("related_proposal_id") or resolved_proposal_id
        proposal = proposals_by_id.get(proposal_id) if proposal_id else None
        if d.get("related_post_id") and d["related_post_id"] in posts_by_id:
            p = posts_by_id[d["related_post_id"]]
            slot = next(
                (s for s in (proposal or {}).get("slots") or [] if s.get("post_id") == p["id"]),
                None,
            )
            target = _post_label(p, slot, tz_by_account.get(d.get("account_id"), "UTC"))
            d["media_url"] = p.get("media_url")
            d["post_type"] = p.get("post_type")
            d["drive_file_id"] = p.get("drive_file_id")
        elif d.get("related_post_id") and d.get("related_proposal_id"):
            target = "Pieza descartada"
        elif d.get("decision_type") == "supabase_create_post" and proposal:
            # El post se borró y la FK dejó `related_post_id` a nulo
            target = "Pieza descartada"
        elif d.get("related_proposal_id"):
            target = "Propuesta semanal"
        d["target_label"] = target
        d["proposal_week_start"] = (proposal or {}).get("week_start")
        d["campaign_label"] = (
            campaigns_by_id.get(d.get("campaign_id"), {}).get("title")
            if d.get("campaign_id")
            else None
        )

    # Bloque K: contexto recibido, confianza honesta, resultado y miniatura
    summaries = _context_summaries(db_client, decisions)
    session_status = _session_status_by_substep(db_client, [d.get("substep_id") for d in decisions])
    overridden = {a: _overridden_ids(db_client, a) for a in account_ids}
    for d in decisions:
        d["context"] = summaries[d["id"]]
        d["confidence"] = (
            None if d.get("confidence_source") == "none" else d.get("confidence_score")
        )
        d["outcome"] = decision_outcome(
            d,
            session_status.get(d.get("substep_id")),
            proposals_by_id.get(d.get("related_proposal_id")),
            overridden.get(d.get("account_id"), set()),
        )
        d["thumbnail_url"] = _thumbnail_url(db_client, d.get("thumbnail_path"))
    return decisions


def _attach_rule_conflicts(db_client: Any, account_id: int, items: List[Dict[str, Any]]) -> None:
    """Añade `conflicts_with` y `conflict_status` a los bloques de corrección cuya regla
    de origen contradice a otra."""
    conflicts = _rule_conflicts(db_client, account_id, [i.get("source_id") for i in items])
    for item in items:
        item.update(conflicts.get(item.get("source_id"), {}))


def get_decision_context(
    db_client: Any, account_id: int, decision_id: int
) -> Optional[Dict[str, Any]]:
    """Bloques completos (texto exacto) que recibió una decisión, por grupo. None si la
    decisión no existe o es de otra cuenta; `recorded=False` si es anterior al registro."""
    rows = (
        db_client.table("agent_decisions")
        .select("*")
        .eq("id", decision_id)
        .eq("account_id", account_id)
        .execute()
        .data
        or []
    )
    if not rows:
        return None
    decision = rows[0]
    refs = decision.get("context_refs")
    groups: Dict[str, List[Dict[str, Any]]] = {}
    ids = list({i for group_ids in (refs or {}).values() for i in group_ids})
    if ids:
        blocks = (
            db_client.table("decision_context_blocks")
            .select("*")
            .eq("account_id", account_id)
            .in_("id", ids)
            .execute()
            .data
            or []
        )
        by_id = {b["id"]: b for b in blocks}
        for group, group_ids in refs.items():
            items = [
                {k: by_id[i].get(k) for k in ("id", "title", "text", "source_kind", "source_id")}
                for i in group_ids
                if i in by_id
            ]
            if items:
                groups[group] = items
        _attach_rule_conflicts(db_client, account_id, groups.get("correccion", []))
    return {"recorded": refs is not None, "sent_at": decision.get("created_at"), "groups": groups}


def context_stats(db_client: Any, account_id: int, factory: str) -> List[Dict[str, Any]]:
    """Por bloque de contexto de una fábrica: en cuántas decisiones entró y cuántas acabaron
    bien o mal (vista «Contexto» de la Mente)."""
    rows = (
        db_client.table("agent_decisions")
        .select("*")
        .eq("account_id", account_id)
        .order("created_at", desc=True)
        .limit(STATS_SCAN_LIMIT)
        .execute()
        .data
        or []
    )
    decisions = [
        d for f, d in _attributed(db_client, rows) if f == factory and d.get("context_refs")
    ]
    enrich_decisions(db_client, decisions)
    usage: Dict[Any, Dict[str, Any]] = {}
    for d in decisions:
        for group, group_ids in d["context_refs"].items():
            for block_id in group_ids:
                entry = usage.setdefault(
                    block_id, {"group": group, "uses": 0, "good": 0, "bad": 0, "decision_ids": []}
                )
                entry["uses"] += 1
                if d["outcome"] in ("good", "bad"):
                    entry[d["outcome"]] += 1
                entry["decision_ids"].append(d["id"])
    if not usage:
        return []
    blocks = (
        db_client.table("decision_context_blocks")
        .select("*")
        .eq("account_id", account_id)
        .in_("id", list(usage))
        .execute()
        .data
        or []
    )
    result = [
        {
            "block_id": b["id"],
            "group": b["group"],
            "title": b.get("title"),
            "text": b.get("text"),
            "source_kind": b.get("source_kind"),
            "source_id": b.get("source_id"),
            **usage[b["id"]],
        }
        for b in blocks
    ]
    _attach_rule_conflicts(db_client, account_id, [r for r in result if r["group"] == "correccion"])
    return result
