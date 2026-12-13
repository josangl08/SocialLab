"""
Aviso de zona horaria desajustada: los cron jobs corren en APP_TIMEZONE y, si una cuenta vive en
otra hora, sus tareas diarias llegan desplazadas. Se compara el desfase actual con UTC, no el
nombre, para que dos nombres de la misma hora (Asia/Kuching, Asia/Kuala_Lumpur) no avisen.
"""

import asyncio
import logging
from datetime import datetime, timezone

from database.supabase_client import get_supabase_admin_client
from utils.redaction import redact_secrets
from utils.timezones import app_timezone, effective_timezone, get_zone_info

logger = logging.getLogger(__name__)


def _utc_offset(tz: str, now: datetime):
    return now.astimezone(get_zone_info(tz)).utcoffset()


def check_timezone_mismatch() -> None:
    """Parte del job diario check_instagram_tokens: avisa por Telegram a cada cuenta activa con chat
    cuya zona tenga otro desfase que APP_TIMEZONE. Se repite cada día mientras dure el desajuste;
    un fallo en una cuenta no corta las demás."""
    from services.telegram_service import TelegramService

    db = get_supabase_admin_client()
    accounts = (
        db.table("instagram_accounts")
        .select("id, username, is_active, telegram_chat_id, primary_timezone, detected_timezone")
        .execute()
        .data
        or []
    )
    app_tz = app_timezone()
    now = datetime.now(timezone.utc)

    for account in accounts:
        if account.get("is_active") is False or not account.get("telegram_chat_id"):
            continue
        # Sin zona configurada, effective_timezone caería a UTC: no hay con qué comparar
        if not any(
            (account.get(k) or "").strip() for k in ("primary_timezone", "detected_timezone")
        ):
            continue
        try:
            account_tz = effective_timezone(account)
            if _utc_offset(account_tz, now) == _utc_offset(app_tz, now):
                continue
            logger.warning(
                f"⚠️ La cuenta {account.get('id')} está en {account_tz} y los cron jobs en {app_tz}"
            )
            asyncio.run(
                TelegramService().send_timezone_mismatch_alert(
                    account["telegram_chat_id"], account.get("username") or "", account_tz, app_tz
                )
            )
        except Exception as e:
            logger.error(
                f"❌ Error comprobando la zona horaria de la cuenta {account.get('id')}: {redact_secrets(str(e))}"
            )
