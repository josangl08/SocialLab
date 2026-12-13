import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

from database.supabase_client import get_supabase_admin_client
from models.schemas import AgentLog
from services.hermes.workshops.workshop_service import start_session

logger = logging.getLogger(__name__)


def run_agent(account_id: int) -> AgentLog:
    start = datetime.now(timezone.utc)
    supabase = get_supabase_admin_client()
    images_scanned = 0
    images_analyzed = 0
    posts_drafted = 0
    error_msg = None

    try:
        acc_res = supabase.table("instagram_accounts").select("*").eq("id", account_id).execute()
        if not acc_res.data:
            raise ValueError(f"Account {account_id} not found")
        account = acc_res.data[0]
        logger.info(
            f"[Agent] Started — account_id={account_id}, username={account.get('username', 'unknown')}"
        )

        # AD-10: the weekly cron runs the Editorial workshop as a scheduled run —
        # it skips the plan gate and lands in the Review Room. The line itself sends the
        # Telegram proposal card on reaching `review` (AD-20, once per session).
        result = asyncio.run(start_session(account_id, "editorial_planner", {}, "scheduled"))
        metadata = result.get("metadata") or {}
        produce = next(
            (
                s.get("payload") or {}
                for s in result.get("substeps") or []
                if s.get("step_key") == "produce"
            ),
            {},
        )
        posts_drafted = produce.get("posts_drafted") or 0
        proposal_id = metadata.get("proposal_id")
        error_msg = (metadata.get("failure") or {}).get("message")
        logger.info(
            f"[Agent] Hermes session complete — account_id={account_id}, "
            f"posts_drafted={posts_drafted}, proposal_id={proposal_id}, error={error_msg}"
        )

    except Exception as e:
        error_msg = str(e)
        logger.error(f"Agent error for account {account_id}: {e}")

    duration = int((datetime.now(timezone.utc) - start).total_seconds() * 1000)
    logger.info(
        f"[Agent] Complete — account_id={account_id}, images_scanned={images_scanned}, posts_drafted={posts_drafted}, duration_ms={duration}"
    )
    _write_agent_log(
        supabase, account_id, images_scanned, images_analyzed, posts_drafted, error_msg, duration
    )

    return AgentLog(
        account_id=str(account_id),
        images_scanned=images_scanned,
        images_analyzed=images_analyzed,
        posts_drafted=posts_drafted,
        error=error_msg,
        duration_ms=duration,
    )


def _write_agent_log(
    supabase,
    account_id: int,
    images_scanned: int,
    images_analyzed: int,
    posts_drafted: int,
    error: Optional[str],
    duration_ms: int,
) -> None:
    try:
        supabase.table("agent_logs").insert(
            {
                "account_id": account_id,
                "images_scanned": images_scanned,
                "images_analyzed": images_analyzed,
                "posts_drafted": posts_drafted,
                "error": error,
                "duration_ms": duration_ms,
            }
        ).execute()
    except Exception as e:
        logger.error(f"Failed to write agent log: {e}")
