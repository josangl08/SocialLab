"""
Ejemplos de referencia (AD-7): hasta 3 outliers propios del formato objetivo,
sin colaboraciones, para inyectarlos en los prompts de los talleres. 0 llamadas.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from database.supabase_client import get_supabase_admin_client
from services.analytics.performance_insights import post_format

WINDOW_DAYS = 90
MIN_OUTLIER_MULTIPLE = 1.5


def get_reference_examples(
    account_id: int, content_format: str, limit: int = 3
) -> List[Dict[str, Any]]:
    """[{id, hook, excerpt, outlier_multiple}] de los últimos 90 días con múltiplo
    ≥ 1.5 frente a la mediana del formato, ordenados por outlier descendente."""
    since = (datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)).isoformat()
    res = (
        get_supabase_admin_client()
        .table("posts")
        .select("id, content, content_format, post_type, post_performance(impressions)")
        .eq("instagram_account_id", account_id)
        .eq("status", "published")
        .eq("is_collaboration", False)
        .gte("publication_date", since)
        .execute()
    )
    # post_type sincronizado es IMAGE/VIDEO/CAROUSEL_ALBUM: se normaliza en Python
    posts = [p for p in res.data or [] if post_format(p) == content_format]
    impressions = [int((p.get("post_performance") or {}).get("impressions") or 0) for p in posts]
    if not impressions:
        return []
    median = (
        sorted(impressions)[len(impressions) // 2]
        if len(impressions) % 2
        else (
            sorted(impressions)[len(impressions) // 2 - 1]
            + sorted(impressions)[len(impressions) // 2]
        )
        / 2
    )
    if median <= 0:
        return []
    examples = []
    for post in posts:
        views = int((post.get("post_performance") or {}).get("impressions") or 0)
        if views / median < MIN_OUTLIER_MULTIPLE:
            continue
        lines = [line.strip() for line in (post.get("content") or "").splitlines() if line.strip()]
        if not lines:
            continue
        examples.append(
            {
                "id": post["id"],
                "hook": lines[0],
                "excerpt": " ".join(lines)[:280],
                "outlier_multiple": round(views / median, 2),
            }
        )
    examples.sort(key=lambda e: e["outlier_multiple"], reverse=True)
    return examples[:limit]
