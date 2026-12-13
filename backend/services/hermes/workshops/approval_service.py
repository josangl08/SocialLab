"""
Aprobación única de propuestas del Editorial (AD-11..AD-13).

Los canales (Planner, Studio y Telegram) pasan por aquí: ninguna publicación pasada
(`scheduled_at <= ahora + 5 min` o sin fecha) se programa sin una decisión del
usuario (`skip`, `reschedule` o `publish_now`). Todo se valida antes de escribir:
con una pasada sin decidir no se aplica nada. El cliente y el programador los
pasa quien llama (cada canal usa el suyo).
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from services.hermes.workshops.destination_service import ProposalAlreadyResolved, next_best_slots
from services.hermes.workshops.workshop_service import WorkshopInvalid
from services.scheduler.post_scheduler import require_scheduling_enabled
from utils.timezones import effective_timezone, to_local

logger = logging.getLogger(__name__)

LATE_MARGIN = timedelta(minutes=5)
_PENDING = ("pending_approval", "pending")
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class LatePostsPending(Exception):
    """Hay publicaciones pasadas sin decisión (409 `late_posts`)."""

    def __init__(self, posts: List[Dict[str, Any]]):
        super().__init__("Hay publicaciones con la hora pasada: decide qué hacer con cada una")
        self.posts = posts


@dataclass
class ApprovalPlan:
    proposal: Dict[str, Any]
    skip_ids: List[int] = field(default_factory=list)
    schedule: Dict[int, datetime] = field(default_factory=dict)

    @property
    def rejects(self) -> bool:
        """Se omiten todas (ahora o antes, p. ej. desde Telegram): la propuesta queda
        rechazada y la semana libre. Una propuesta sin huecos se aprueba como siempre."""
        return not self.schedule and bool(self.skip_ids or self.proposal.get("slots"))


def parse_when(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def is_late(scheduled_at: Any, now: datetime) -> bool:
    when = parse_when(scheduled_at)
    return when is None or when <= now + LATE_MARGIN


def fixed_weekdays(account: Dict[str, Any]) -> Optional[List[int]]:
    """Días permitidos (0=lunes) con `scheduling_mode='fixed'`; None si no hay restricción."""
    if account.get("scheduling_mode") != "fixed":
        return None
    days = [
        _WEEKDAYS.index(str(d).lower())
        for d in account.get("preferred_days") or []
        if str(d).lower() in _WEEKDAYS
    ]
    return days or None


def suggest_slots(account: Dict[str, Any], count: int, taken: List[datetime]) -> List[datetime]:
    """Siguiente hueco libre (AD-13): días sin programar, sin otra publicación de la
    propuesta (`taken`) y sin repetir día entre sugerencias; en modo fijo, solo sus días."""
    tz = effective_timezone(account)
    exclude = {to_local(when, tz).date() for when in taken}
    return next_best_slots(
        account,
        count,
        exclude_days=exclude,
        weekdays=fixed_weekdays(account),
        margin=LATE_MARGIN,
    )


def _decisions_by_post(decisions: Optional[List[Any]]) -> Dict[int, Dict[str, Any]]:
    out: Dict[int, Dict[str, Any]] = {}
    for d in decisions or []:
        item = d.model_dump() if hasattr(d, "model_dump") else dict(d)
        out[int(item["post_id"])] = item
    return out


def load_proposal(client: Any, proposal_id: str) -> Dict[str, Any]:
    rows = client.table("content_proposals").select("*").eq("id", proposal_id).execute().data or []
    if not rows:
        raise WorkshopInvalid("Propuesta no encontrada")
    return rows[0]


def plan_approval(
    client: Any,
    proposal: Dict[str, Any],
    account: Dict[str, Any],
    decisions: Optional[List[Any]] = None,
) -> ApprovalPlan:
    """Valida la aprobación de `proposal` (recién leída) sin escribir nada. Lanza
    `ProposalAlreadyResolved` (409), `LatePostsPending` (409 con sugerencias) o
    `WorkshopInvalid` (422). La aprobación en sí se reclama de forma condicional en
    `apply_approval`, así que un cambio de estado entre medias tampoco aprueba dos veces."""
    if proposal.get("status") not in _PENDING:
        raise ProposalAlreadyResolved(proposal.get("status"))

    slots = proposal.get("slots") or []
    post_ids = [int(s["post_id"]) for s in slots if s.get("post_id")]
    posts = {
        p["id"]: p
        for p in client.table("posts").select("id, scheduled_at").in_("id", post_ids).execute().data
        or []
    }
    by_post = _decisions_by_post(decisions)
    for slot in slots:
        # Telegram marca «publicar ahora» en el hueco y se aplica al volver a aprobar (AD-15)
        if slot.get("post_id") and slot.get("late_action") == "publish_now":
            by_post.setdefault(
                int(slot["post_id"]), {"post_id": int(slot["post_id"]), "action": "publish_now"}
            )
    unknown = set(by_post) - set(posts)
    if unknown:
        raise WorkshopInvalid("Hay decisiones para publicaciones que no son de esta propuesta")

    now = datetime.now(timezone.utc)
    plan = ApprovalPlan(proposal=proposal)
    undecided: List[int] = []
    for post_id in post_ids:
        if post_id not in posts:
            continue
        decision = by_post.get(post_id)
        action = (decision or {}).get("action")
        if action == "skip":
            plan.skip_ids.append(post_id)
        elif action == "publish_now":
            plan.schedule[post_id] = now
        elif action == "reschedule":
            when = parse_when(decision.get("scheduled_at"))
            if when is None or when <= now + LATE_MARGIN:
                raise WorkshopInvalid("La nueva fecha ya ha pasado: elige una fecha y hora futuras")
            plan.schedule[post_id] = when
        elif is_late(posts[post_id].get("scheduled_at"), now):
            undecided.append(post_id)
        else:
            plan.schedule[post_id] = parse_when(posts[post_id]["scheduled_at"])

    if undecided:
        taken = [when for when in plan.schedule.values() if when > now]
        suggestions = suggest_slots(account, len(undecided), taken)
        raise LatePostsPending(
            [
                {
                    "post_id": post_id,
                    "scheduled_at": posts[post_id].get("scheduled_at"),
                    "suggested_at": suggestions[i].isoformat() if i < len(suggestions) else None,
                }
                for i, post_id in enumerate(undecided)
            ]
        )
    return plan


def skip_slot_post(client: Any, slots: List[Dict[str, Any]], index: int) -> None:
    """Omitir (AD-12): borra el borrador y libera la foto del hueco (`post_id` e
    `image_id` a null). No guarda `slots`: lo hace quien llama."""
    slot = slots[index]
    if slot.get("post_id"):
        client.table("posts").delete().eq("id", slot["post_id"]).eq("status", "draft").execute()
    slot["post_id"] = None
    slot["image_id"] = None
    slot.pop("late_action", None)


def apply_approval(
    client: Any,
    plan: ApprovalPlan,
    scheduler_factory: Callable[[], Any],
) -> Dict[str, Any]:
    """Aplica un plan validado. Reclama la propuesta con una actualización condicional
    (otro canal ya la resolvió → 409) y después omite y programa."""
    if plan.schedule:
        # AD-2: todo o nada; en modo pasivo no se escribe ni la propuesta ni los posts
        require_scheduling_enabled()
    proposal = plan.proposal
    status = "rejected" if plan.rejects else "approved"
    claimed = (
        client.table("content_proposals")
        .update(
            {
                "status": status,
                "resolved_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        .eq("id", proposal["id"])
        .in_("status", list(_PENDING))
        .execute()
    )
    if not claimed.data:
        raise ProposalAlreadyResolved("resolved")

    slots = proposal.get("slots") or []
    skip = set(plan.skip_ids)
    for index, slot in enumerate(slots):
        if slot.get("post_id") and int(slot["post_id"]) in skip:
            skip_slot_post(client, slots, index)
        else:
            slot.pop("late_action", None)
    client.table("content_proposals").update({"slots": slots}).eq("id", proposal["id"]).execute()

    scheduled = 0
    failed: List[Dict[str, Any]] = []
    if plan.schedule:
        media = {
            p["id"]: p
            for p in client.table("posts")
            .select("id, media_url, drive_file_id")
            .in_("id", list(plan.schedule))
            .execute()
            .data
            or []
        }
        scheduler = scheduler_factory()
        for post_id, when in plan.schedule.items():
            client.table("posts").update(
                {"status": "scheduled", "scheduled_at": when.isoformat()}
            ).eq("id", post_id).execute()
            post = media.get(post_id) or {}
            if post.get("media_url") or post.get("drive_file_id"):
                try:
                    scheduler.schedule_post(post_id, when)
                    scheduled += 1
                except Exception as e:
                    logger.warning(
                        "Could not schedule post %s from proposal %s",
                        post_id,
                        proposal["id"],
                        exc_info=True,
                    )
                    failed.append({"post_id": post_id, "error": str(e)})
    return {"status": status, "scheduled": scheduled, "failed": failed}
