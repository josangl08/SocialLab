import asyncio
import hmac
import uuid
import logging
from typing import Optional
from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException, Depends, Header, status
from pydantic import BaseModel

import config

from database import supabase_client as db_module
from database.supabase_client import ThreadLocalClient, get_supabase_client, get_supabase_admin_client
from models.schemas import User, TelegramUpdate, TelegramLinkTokenResponse, TelegramSettings, TelegramSettingsPatch
from services.telegram_review import merge_settings, normalize_settings
from auth.dependencies import get_current_user
from services.telegram_service import TelegramService
from utils.timezones import utc_now_naive

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/telegram", tags=["Telegram Integration"])
supabase = ThreadLocalClient(get_supabase_client)
admin_supabase = ThreadLocalClient(get_supabase_admin_client)

class LinkAccountRequest(BaseModel):
    link_token: str
    telegram_chat_id: str

@router.post("/webhook")
async def telegram_webhook(
    update: TelegramUpdate,
    x_telegram_bot_api_secret_token: Optional[str] = Header(None),
):
    """
    Webhook endpoint for Telegram bot updates. Telegram sends the secret registered with
    setWebhook in X-Telegram-Bot-Api-Secret-Token; the bot token never travels in the URL.
    """
    secret = config.TELEGRAM_WEBHOOK_SECRET
    received = x_telegram_bot_api_secret_token or ""
    if not secret or not hmac.compare_digest(received.encode(), secret.encode()):
        logger.warning("Unauthorized webhook request: secret token mismatch")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized"
        )

    try:
        telegram_service = TelegramService()
        if update.callback_query:
            await telegram_service.handle_callback_query(update.callback_query)
        elif update.message:
            await telegram_service.handle_message(update.message)
    except Exception as e:
        logger.error(f"Error handling Telegram update: {str(e)}", exc_info=True)
        # Always return 200 to Telegram unless authorization failed
        return {"ok": True}

    return {"ok": True}

@router.post("/generate-link-token", response_model=TelegramLinkTokenResponse)
def generate_link_token(current_user: User = Depends(get_current_user)):
    """
    Generates a temporary UUID link token for the user's active Instagram account.
    """
    try:
        # Find user's active Instagram account
        response = admin_supabase.table('instagram_accounts')\
            .select('id')\
            .eq('user_id', current_user.id)\
            .eq('is_active', True)\
            .limit(1)\
            .execute()
        
        account_data = response.data
        if not account_data:
            # Fallback to the first account if none is marked active
            response = admin_supabase.table('instagram_accounts')\
                .select('id')\
                .eq('user_id', current_user.id)\
                .limit(1)\
                .execute()
            account_data = response.data

        if not account_data:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No se encontró ninguna cuenta de Instagram vinculada para este usuario."
            )

        account_id = account_data[0]['id']
        token = str(uuid.uuid4())
        # Token is valid for 10 minutes
        expires_at = utc_now_naive() + timedelta(minutes=10)

        admin_supabase.table('instagram_accounts')\
            .update({
                'telegram_link_token': token,
                'telegram_link_token_expires_at': expires_at.isoformat()
            })\
            .eq('id', account_id)\
            .execute()

        return TelegramLinkTokenResponse(token=token, expires_at=expires_at)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating link token: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al generar el token de vinculación: {str(e)}"
        )

@router.post("/link-account")
def link_account(payload: LinkAccountRequest):
    """
    Links a telegram chat ID to an Instagram account using a valid link token.
    Internal endpoint used by the Telegram bot handler.
    """
    try:
        # Find account by link token
        response = admin_supabase.table('instagram_accounts')\
            .select('id, telegram_link_token_expires_at')\
            .eq('telegram_link_token', payload.link_token)\
            .execute()

        if not response.data:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Token de vinculación no encontrado o no válido."
            )

        account = response.data[0]
        expires_at_str = account.get('telegram_link_token_expires_at')
        if expires_at_str:
            expires_at = datetime.fromisoformat(expires_at_str.replace('Z', '+00:00'))
            if expires_at < datetime.now(expires_at.tzinfo):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="El token de vinculación ha expirado."
                )
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Token no válido o sin fecha de expiración."
            )

        # Update the account with the telegram chat ID and clear the token fields
        admin_supabase.table('instagram_accounts')\
            .update({
                'telegram_chat_id': payload.telegram_chat_id,
                'telegram_link_token': None,
                'telegram_link_token_expires_at': None
            })\
            .eq('id', account['id'])\
            .execute()

        return {"success": True, "message": "Cuenta vinculada correctamente."}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error linking account: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error al vincular la cuenta: {str(e)}"
        )


def _owned_account_settings(account_id: int, current_user: User) -> dict:
    """Fila de la cuenta (404 si no existe, 403 si es de otro usuario)."""
    res = db_module.get_supabase_admin_client().table('instagram_accounts')\
        .select('id, user_id, telegram_chat_id, telegram_settings').eq('id', account_id).execute()
    if not res.data:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cuenta no encontrada")
    if str(res.data[0].get('user_id')) != str(current_user.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No tienes acceso a esta cuenta")
    return res.data[0]


@router.get("/settings/{account_id}", response_model=TelegramSettings)
def get_telegram_settings(account_id: int, current_user: User = Depends(get_current_user)):
    """Ajustes de avisos y revisión por Telegram de la cuenta (defaults si no hay guardados)."""
    return normalize_settings(_owned_account_settings(account_id, current_user).get('telegram_settings'))


@router.patch("/settings/{account_id}", response_model=TelegramSettings)
def patch_telegram_settings(
    account_id: int, patch: TelegramSettingsPatch, current_user: User = Depends(get_current_user)
):
    """Actualización parcial: solo cambia lo enviado."""
    account = _owned_account_settings(account_id, current_user)
    merged = merge_settings(account.get('telegram_settings'), patch)
    db_module.get_supabase_admin_client().table('instagram_accounts')\
        .update({'telegram_settings': merged.model_dump()}).eq('id', account_id).execute()
    return merged


class TelegramTestRequest(BaseModel):
    account_id: Optional[int] = None
    chat_id: Optional[str] = None
    thread_id: Optional[int] = None
    factory: Optional[str] = None


@router.post("/test")
async def send_telegram_test_message(
    payload: TelegramTestRequest,
    current_user: User = Depends(get_current_user),
):
    """Envía un mensaje de prueba al destino indicado o al configurado en la cuenta."""
    def _resolve_target():
        target_chat_id = payload.chat_id
        target_thread_id = payload.thread_id
        if payload.account_id:
            account = _owned_account_settings(payload.account_id, current_user)
            if not target_chat_id:
                if payload.factory:
                    from services.telegram_review import destination_for
                    target_chat_id, target_thread_id = destination_for(
                        account.get("telegram_settings"), account, payload.factory
                    )
                else:
                    target_chat_id = account.get("telegram_chat_id")
        elif not target_chat_id:
            res = db_module.get_supabase_admin_client().table('instagram_accounts')\
                .select('id, user_id, telegram_chat_id, telegram_settings')\
                .eq('user_id', current_user.id).eq('is_active', True).limit(1).execute()
            if res.data and res.data[0].get('telegram_chat_id'):
                target_chat_id = res.data[0]['telegram_chat_id']
        return target_chat_id, target_thread_id

    target_chat_id, target_thread_id = await asyncio.to_thread(_resolve_target)

    if not target_chat_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No hay ningún chat de Telegram configurado para enviar la prueba."
        )

    from services.telegram_review import _send
    text = "🔔 *Billy*: Mensaje de prueba enviado correctamente."
    sent = await _send(chat_id=target_chat_id, text=text, thread_id=target_thread_id)
    return {"success": True, "message": "Mensaje de prueba enviado correctamente."}
