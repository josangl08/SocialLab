"""
Lecciones de rendimiento deterministas (AD-12): comparan los posts propios ya
maduros con la mediana de interacciones de la cuenta, por formato y por franja
horaria, y guardan las diferencias claras en account_performance_insights. Sin
Gemini: es aritmética sobre métricas ya sincronizadas.
"""

import logging
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database.supabase_client import get_supabase_admin_client
from utils.timezones import effective_timezone, to_local

logger = logging.getLogger(__name__)

MIN_AGE = timedelta(hours=72)
MAX_AGE = timedelta(days=90)
MIN_POSTS = 5
# Un grupo de un solo post es una anécdota, no una lección
MIN_GROUP_POSTS = 2
DELTA_THRESHOLD_PCT = 30.0
INSIGHT_TTL = timedelta(days=14)

# Mismas claves que content_type_mix. Las stories no se comparan: sus métricas
# (respuestas, toques) no son interacciones de feed y siempre saldrían "peor".
_FORMAT_BY_POST_TYPE = {
    "IMAGE": "post",
    "FEED": "post",
    "POST": "post",
    "VIDEO": "reel",
    "REELS": "reel",
    "REEL": "reel",
    "CAROUSEL_ALBUM": "carousel",
    "CAROUSEL": "carousel",
    "STORY": "story",
}
_FORMAT_LABELS = {"post": "posts", "reel": "reels", "carousel": "carruseles"}


def confidence_for(group_posts: int) -> float:
    return round(min(1.0, 0.5 + 0.1 * group_posts), 2)


def normalize_format(raw: Any) -> Optional[str]:
    """IMAGE/VIDEO/CAROUSEL_ALBUM/Reel/reels... → post/reel/carousel/story."""
    return _FORMAT_BY_POST_TYPE.get(str(raw or "").strip().upper())


def post_format(post: Dict[str, Any]) -> Optional[str]:
    return normalize_format(post.get("content_format") or post.get("post_type"))


def _interactions(perf: Dict[str, Any]) -> int:
    # total_interactions no se rellena en la sincronización; se suma a mano
    return int(perf.get("total_interactions") or 0) or sum(
        int(perf.get(k) or 0) for k in ("likes", "comments", "shares", "saves")
    )


def _parse_date(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def mature_posts(posts: List[Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    """Publicados de verdad en Instagram, con métricas, sin colaboraciones ni stories,
    y con 72 h ≤ edad ≤ 90 d."""
    result = []
    for post in posts:
        published_at = _parse_date(post.get("publication_date"))
        perf = post.get("post_performance")
        if isinstance(perf, list):
            perf = perf[0] if perf else None
        fmt = post_format(post)
        if (
            published_at is None
            or not perf
            or not post.get("instagram_post_id")
            or post.get("is_collaboration")
            or fmt in (None, "story")
            or not (MIN_AGE <= now - published_at <= MAX_AGE)
        ):
            continue
        result.append(
            {"format": fmt, "published_at": published_at, "interactions": _interactions(perf)}
        )
    return result


def _insight_row(
    account_id: int,
    insight_type: str,
    key: str,
    title: str,
    summary: str,
    group: List[int],
    account_median: float,
    sample_size: int,
    delta_pct: float,
    now: datetime,
) -> Dict[str, Any]:
    return {
        "account_id": account_id,
        "insight_type": insight_type,
        "insight_key": key,
        "title": title,
        "summary": summary,
        "metrics_payload": {
            "delta_pct": delta_pct,
            "group_median": statistics.median(group),
            "account_median": account_median,
            "group_posts": len(group),
            "sample_size": sample_size,
        },
        "confidence_score": confidence_for(len(group)),
        "generated_at": now.isoformat(),
        "expires_at": (now + INSIGHT_TTL).isoformat(),
    }


def compute_performance_insights(
    account_id: int, posts: List[Dict[str, Any]], tz: str, now: Optional[datetime] = None
) -> List[Dict[str, Any]]:
    """Filas listas para upsert: `format_traction` por formato y `schedule_peak` por
    hora local ("HH:00", el formato de best_times) cuyo |Δ%| frente a la mediana de
    la cuenta sea ≥ 30 %. Menos de 5 posts maduros → []."""
    now = now or datetime.now(timezone.utc)
    sample = mature_posts(posts, now)
    if len(sample) < MIN_POSTS:
        return []
    account_median = float(statistics.median(p["interactions"] for p in sample))
    if account_median <= 0:
        return []

    by_format: Dict[str, List[int]] = {}
    by_hour: Dict[str, List[int]] = {}
    for p in sample:
        by_format.setdefault(p["format"], []).append(p["interactions"])
        by_hour.setdefault(f"{to_local(p['published_at'], tz).hour:02d}:00", []).append(
            p["interactions"]
        )

    rows = []
    for insight_type, groups in (("format_traction", by_format), ("schedule_peak", by_hour)):
        for key, group in sorted(groups.items()):
            if len(group) < MIN_GROUP_POSTS:
                continue
            delta_pct = round((statistics.median(group) - account_median) / account_median * 100, 1)
            if abs(delta_pct) < DELTA_THRESHOLD_PCT:
                continue
            sign = "+" if delta_pct > 0 else ""
            if insight_type == "format_traction":
                label = _FORMAT_LABELS.get(key, key)
                title = f"Los {label} rinden {sign}{delta_pct:.0f} % frente a tu mediana"
                subject = f"Tus {label}"
            else:
                title = f"Publicar a las {key} rinde {sign}{delta_pct:.0f} % frente a tu mediana"
                subject = f"Lo publicado a las {key} ({tz})"
            summary = (
                f"{subject} logra una mediana de {statistics.median(group):g} interacciones frente a "
                f"{account_median:g} de la cuenta ({len(group)} de {len(sample)} posts maduros)."
            )
            rows.append(
                _insight_row(
                    account_id,
                    insight_type,
                    key,
                    title,
                    summary,
                    group,
                    account_median,
                    len(sample),
                    delta_pct,
                    now,
                )
            )
    return rows


def refresh_performance_insights(
    account_id: int, now: Optional[datetime] = None
) -> List[Dict[str, Any]]:
    """Recalcula y guarda las lecciones de una cuenta. Idempotente: upsert por
    (account_id, insight_type, insight_key); las lecciones que ya no se cumplen no se
    borran, caducan a los 14 días sin renovarse. Las descartadas no se reviven salvo
    que su Δ cambie de signo."""
    now = now or datetime.now(timezone.utc)
    supabase = get_supabase_admin_client()
    acc_res = (
        supabase.table("instagram_accounts")
        .select("primary_timezone, detected_timezone")
        .eq("id", account_id)
        .execute()
    )
    tz = effective_timezone(acc_res.data[0] if acc_res.data else None)

    posts_res = (
        supabase.table("posts")
        .select(
            "id, post_type, content_format, publication_date, instagram_post_id, is_collaboration, "
            "post_performance(likes, comments, shares, saves, total_interactions)"
        )
        .eq("instagram_account_id", account_id)
        .eq("status", "published")
        .eq("is_collaboration", False)
        .gte("publication_date", (now - MAX_AGE).isoformat())
        .execute()
    )

    rows = compute_performance_insights(account_id, posts_res.data or [], tz, now)
    existing_res = (
        supabase.table("account_performance_insights")
        .select("insight_type, insight_key, status, metrics_payload")
        .eq("account_id", account_id)
        .neq("insight_type", "algorithm_directive")
        .execute()
    )
    existing = {(r["insight_type"], r["insight_key"]): r for r in existing_res.data or []}
    for row in rows:
        _apply_status(row, existing.get((row["insight_type"], row["insight_key"])))
        supabase.table("account_performance_insights").upsert(
            row, on_conflict="account_id,insight_type,insight_key"
        ).execute()
    return rows


def delta_sign(delta_pct: Any) -> str:
    return "+" if float(delta_pct or 0) > 0 else "-"


def _apply_status(row: Dict[str, Any], existing: Optional[Dict[str, Any]]) -> None:
    """Una lección nueva nace `approved`. Una descartada sigue descartada mientras su Δ
    conserve el signo con el que se descartó; si los datos pasan a decir lo contrario,
    vuelve a `approved`. Al resto no se le escribe el estado, para no pisar un descarte
    que llegue mientras corre el recálculo."""
    if existing is None:
        row["status"] = "approved"
        return
    if existing.get("status") != "discarded":
        return
    current = delta_sign(row["metrics_payload"]["delta_pct"])
    # Sin signo guardado: el descarte llegó en mitad de un recálculo que pisó el payload
    sign = (existing.get("metrics_payload") or {}).get("dismissed_delta_sign") or current
    if sign == current:
        row["status"] = "discarded"
        row["metrics_payload"]["dismissed_delta_sign"] = sign
    else:
        row["status"] = "approved"


def list_active_insights(account_id: int, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Lecciones vigentes (aprobadas y no caducadas), de mayor a menor confianza. Las
    recomendaciones del Radar no caducan así: ver `get_active_algorithm_directives`."""
    now = now or datetime.now(timezone.utc)
    res = (
        get_supabase_admin_client()
        .table("account_performance_insights")
        .select("*")
        .eq("account_id", account_id)
        .neq("insight_type", "algorithm_directive")
        .eq("status", "approved")
        .gte("expires_at", now.isoformat())
        .order("confidence_score", desc=True)
        .execute()
    )
    return sorted(res.data or [], key=lambda r: r.get("confidence_score") or 0, reverse=True)
