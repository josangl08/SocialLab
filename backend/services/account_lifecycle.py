"""
Ciclo de vida de una cuenta de Instagram: desconectar (reversible, conserva los datos),
resumen previo al borrado y borrado definitivo. La propiedad la comprueba la ruta.
"""

import logging
from typing import Dict, Iterator

from apscheduler.jobstores.base import JobLookupError

from database.supabase_client import get_supabase_admin_client
from services.scheduler.post_scheduler import PostScheduler

logger = logging.getLogger(__name__)

# Máximo de filas que PostgREST devuelve por consulta
_PAGE_SIZE = 1000


class AccountActiveError(RuntimeError):
    """La cuenta sigue conectada: hay que desconectarla antes de eliminarla."""


def _account_posts(account_id: int) -> Iterator[Dict]:
    """Todos los posts de la cuenta (id y status), paginando por id."""
    db = get_supabase_admin_client()
    next_id = 0
    while True:
        page = (
            db.table("posts")
            .select("id, status")
            .eq("instagram_account_id", account_id)
            .gte("id", next_id)
            .order("id")
            .limit(_PAGE_SIZE)
            .execute()
            .data
            or []
        )
        yield from page
        if len(page) < _PAGE_SIZE:
            return
        next_id = page[-1]["id"] + 1


def deactivate_account(user_id: str, account_id: int) -> Dict[str, int]:
    """
    Desactiva la cuenta, devuelve sus programados a borrador y deja de vigilar Drive.
    Idempotente. La cuenta se marca primero para que la publicación la rechace desde ya.
    """
    db = get_supabase_admin_client()
    db.table("instagram_accounts").update(
        {
            "is_active": False,
            "token_invalid": True,
            "long_lived_access_token": "",
            "telegram_chat_id": None,
            "telegram_link_token": None,
            "telegram_link_token_expires_at": None,
        }
    ).eq("id", account_id).eq("user_id", user_id).execute()

    scheduled = [p["id"] for p in _account_posts(account_id) if p.get("status") == "scheduled"]
    cancelled = 0
    if scheduled:
        scheduler = PostScheduler()
        cancelled = sum(scheduler.cancel_scheduled_post(post_id) for post_id in scheduled)

    db.table("drive_watch_channels").delete().eq("account_id", account_id).execute()

    return {"cancelled_posts": cancelled, "not_cancelled_posts": len(scheduled) - cancelled}


def get_account_summary(account_id: int) -> Dict[str, int]:
    """Posts de la cuenta por estado; `draft` agrupa todo lo que no está publicado ni programado."""
    summary = {"published": 0, "scheduled": 0, "draft": 0, "total": 0}
    for post in _account_posts(account_id):
        status = post.get("status")
        # Una secuencia de Stories terminada cuenta como publicada
        if status == "sequence_done":
            status = "published"
        summary[status if status in ("published", "scheduled") else "draft"] += 1
        summary["total"] += 1
    return summary


def delete_account(user_id: str, account_id: int) -> None:
    """
    Borra la cuenta y, por cascada, todo lo que cuelga de ella.

    Raises:
        AccountActiveError: si la cuenta no está desconectada
    """
    db = get_supabase_admin_client()
    account = (
        db.table("instagram_accounts")
        .select("is_active")
        .eq("id", account_id)
        .eq("user_id", user_id)
        .execute()
        .data
    )
    # is_active null cuenta como activa, igual que en los jobs
    if not account or account[0].get("is_active") is not False:
        raise AccountActiveError(account_id)

    scheduler = PostScheduler().scheduler
    if scheduler is not None:
        for post in _account_posts(account_id):
            try:
                scheduler.remove_job(f"post_{post['id']}")
            except JobLookupError:
                pass  # el post no tenía job

    db.table("instagram_accounts").delete().eq("id", account_id).eq("user_id", user_id).execute()
