"""Lógica pura del horario de las fábricas (sin BD): recibe `now` y datos.

Ver openspec/changes/programacion-fabricas/design.md (AD-1..AD-4, AD-8).
`day`: 0=lunes … 6=domingo (`weekday()`); se ignora si `freq == "daily"`.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

DEFAULT_SCHEDULES: dict[str, dict[str, Any]] = {
    "daily_stories": {"freq": "daily", "day": None, "hour": 7},
    "repurposing_evergreen": {"freq": "weekly", "day": 0, "hour": 6},
    "radar_intelligence": {"freq": "weekly", "day": 0, "hour": 7},
    "editorial_planner": {"freq": "weekly", "day": 6, "hour": 22},
}

ALLOWED_FREQUENCIES: dict[str, tuple[str, ...]] = {
    "editorial_planner": ("weekly", "biweekly"),
    "daily_stories": ("daily", "weekly"),
    "repurposing_evergreen": ("weekly", "biweekly"),
    "radar_intelligence": ("weekly", "biweekly"),
}

BLOCKING_STATUSES = frozenset({"running", "paused", "review", "ready"})
DUE_WINDOW = timedelta(hours=6)
# Margen para que el tick en punto de la sexta hora cuente (igual que misfire_grace_time=300)
DUE_GRACE = timedelta(minutes=5)
BIWEEKLY_MIN_GAP = timedelta(days=13)


def resolve_schedule(
    saved: Optional[dict[str, Any]], workshop_type: str
) -> Optional[dict[str, Any]]:
    """Horario guardado de la fábrica o su default; None si no es programable."""
    default = DEFAULT_SCHEDULES.get(workshop_type)
    if default is None:
        return None
    entry = (saved or {}).get(workshop_type)
    if isinstance(entry, dict) and entry:
        return {**deepcopy(default), **entry}
    return deepcopy(default)


def validate_schedule(
    workshop_type: str, freq: str, day: Optional[int], hour: int
) -> None:
    """Lanza ValueError si el horario no es válido para la fábrica."""
    allowed = ALLOWED_FREQUENCIES.get(workshop_type)
    if allowed is None:
        raise ValueError(f"La fábrica '{workshop_type}' no tiene horario")
    if freq not in allowed:
        raise ValueError(f"Frecuencia '{freq}' no permitida para '{workshop_type}'")
    if freq != "daily":
        if day is None:
            raise ValueError("Falta el día de la semana")
        if not 0 <= day <= 6:
            raise ValueError("El día debe estar entre 0 y 6")
    if not 0 <= hour <= 23:
        raise ValueError("La hora debe estar entre 0 y 23")
    if workshop_type == "editorial_planner" and freq != "daily" and day == 0 and hour > 6:
        raise ValueError("El Editorial en lunes solo admite entre las 00:00 y las 06:00")


def last_occurrence(
    now_local: datetime, freq: str, day: Optional[int], hour: int
) -> datetime:
    """Última (día, hora) <= now_local, en la zona de now_local."""
    tz = now_local.tzinfo
    for back in range(8):
        d = (now_local - timedelta(days=back)).date()
        if freq != "daily" and d.weekday() != day:
            continue
        occ = datetime(d.year, d.month, d.day, hour, tzinfo=tz)
        if occ <= now_local:
            return occ
    raise ValueError("Horario sin ocurrencia")  # inalcanzable con day válido


def next_occurrence(
    now_local: datetime, freq: str, day: Optional[int], hour: int
) -> datetime:
    """Primera (día, hora) > now_local, en la zona de now_local."""
    tz = now_local.tzinfo
    for ahead in range(8):
        d = (now_local + timedelta(days=ahead)).date()
        if freq != "daily" and d.weekday() != day:
            continue
        occ = datetime(d.year, d.month, d.day, hour, tzinfo=tz)
        if occ > now_local:
            return occ
    raise ValueError("Horario sin ocurrencia")  # inalcanzable con day válido


def _parse(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _first_monday(day: date) -> date:
    """Primer lunes >= `day`: la semana que planifica el Editorial (AD-7)."""
    return day + timedelta(days=(7 - day.weekday()) % 7)


def late_start_deadline(occ_local: datetime, workshop_type: str) -> datetime:
    """Última hora anunciada para arrancar tarde (en la zona de `occ_local`), sin el margen."""
    deadline = occ_local + DUE_WINDOW
    if (
        workshop_type == "editorial_planner"
        and _first_monday(deadline.date()) != _first_monday(occ_local.date())
    ):
        # A medianoche cambia la semana que planificaría: último tick en punto, las 23:00
        return occ_local.replace(hour=23, minute=0, second=0, microsecond=0)
    return deadline


def is_due(
    now_local: datetime,
    schedule: dict[str, Any],
    sessions: list[dict[str, Any]],
    workshop_type: Optional[str] = None,
) -> bool:
    """¿Toca lanzar la última ocurrencia? (ventana 6 h + margen, semana del Editorial, handled_occurrence,
    armed_at, sesión, biweekly)."""
    occ = last_occurrence(
        now_local, schedule["freq"], schedule.get("day"), schedule["hour"]
    )
    if now_local - occ >= DUE_WINDOW + DUE_GRACE:
        return False
    if (
        workshop_type == "editorial_planner"
        and _first_monday(occ.date()) != _first_monday(now_local.date())
    ):
        return False
    if _parse(schedule.get("handled_occurrence")) == occ:
        return False
    armed_at = _parse(schedule.get("armed_at"))
    if armed_at is not None and occ <= armed_at:
        return False

    scheduled = [
        created
        for s in sessions
        if s.get("trigger") == "scheduled"
        and (created := _parse(s.get("created_at"))) is not None
    ]
    if any(created >= occ for created in scheduled):
        return False
    if schedule["freq"] == "biweekly" and scheduled:
        if now_local - max(scheduled) <= BIWEEKLY_MIN_GAP:
            return False
    return True


def is_blocked(
    sessions: list[dict[str, Any]],
    pending_proposal: bool,
    workshop_type: Optional[str] = None,
) -> bool:
    """Contrapresión: algo sin revisar de la misma fábrica (o propuesta del Editorial)."""
    if any(s.get("status") in BLOCKING_STATUSES for s in sessions):
        return True
    return bool(pending_proposal and workshop_type == "editorial_planner")
