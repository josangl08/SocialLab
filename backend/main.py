import os
import sys
import asyncio
import logging
import time
import traceback
from datetime import date, datetime, timedelta
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Optional
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from dotenv import load_dotenv

# Cargar variables de entorno
load_dotenv()

# Configurar logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)

# Import tras basicConfig a propósito: el filtro se instala en los handlers ya creados, antes de
# que cualquier otro módulo registre una URL con el access_token
from utils.redaction import install_log_redaction, redact_secrets

install_log_redaction()

# Reducir verbosidad de httpx
logging.getLogger("httpx").setLevel(logging.WARNING)

# Asegurar que los logs se muestren inmediatamente
sys.stdout.flush()

# Importar cliente de Supabase
import config
from database.supabase_client import (
    ThreadLocalClient,
    get_supabase_client,
    get_supabase_admin_client,
)
from utils.encryption import decrypt_token
from utils.graph_api import InstagramTokenInvalid
from utils.timezones import app_timezone, get_zone_info, local_today, utc_now_naive

supabase = ThreadLocalClient(get_supabase_client)
admin_supabase = ThreadLocalClient(get_supabase_admin_client)

# Límite de concurrencia para la ejecución semanal del agente (rate limits de Gemini/Instagram)
AGENT_CONCURRENCY_LIMIT = 2


# --- Inicialización de la Aplicación FastAPI ---
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Arranca y apaga los servicios con la aplicación."""
    await startup_event()
    yield
    await shutdown_event()


_docs_enabled = not config.flag_off(config.API_DOCS_ENABLED)
app = FastAPI(
    title="SocialLab API",
    description="La API para el planificador de publicaciones con IA.",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)


@app.exception_handler(StarletteHTTPException)
async def redacting_http_exception_handler(request: Request, exc: StarletteHTTPException):
    """Los `detail` que incluyen `str(e)` de requests llevan la URL con el access_token."""
    if isinstance(exc.detail, str):
        exc.detail = redact_secrets(exc.detail)
    return await http_exception_handler(request, exc)


# Hora local (APP_TIMEZONE) del sync completo diario: historial y colaboraciones (AD-4)
FULL_SYNC_HOUR = 4


def _mark_token_invalid(account_id: Any) -> None:
    """Instagram rechazó el token (190): la cuenta queda pendiente de reconectar y los jobs la omiten."""
    try:
        admin_supabase.table("instagram_accounts").update({"token_invalid": True}).eq(
            "id", account_id
        ).execute()
        logger.warning(f"🔑 Cuenta {account_id} marcada token_invalid: hay que reconectarla")
    except Exception as e:
        logger.error(f"❌ No se pudo marcar token_invalid en la cuenta {account_id}: {e}")


# --- Función de Sincronización Automática de Métricas ---
def sync_all_accounts_metrics():
    """
    Job que se ejecuta cada hora para sincronizar métricas
    de todas las cuentas de Instagram activas.
    """
    logger.info("⏰ Iniciando sincronización automática de métricas...")

    try:
        from services.instagram_insights import InstagramBudgetPaused, InstagramInsightsService

        all_accounts = (
            admin_supabase.table("instagram_accounts")
            .select(
                "id, user_id, long_lived_access_token, instagram_business_account_id, login_type, is_active, token_invalid"
            )
            .execute()
        )

        # Filtro en Python, no en SQL: neq('token_invalid', True) descartaría también los NULL
        accounts_data = [
            acc
            for acc in (all_accounts.data or [])
            if acc.get("is_active") is not False and acc.get("token_invalid") is not True
        ]

        if not accounts_data:
            logger.info("No hay cuentas activas para sincronizar")
            return

        logger.info(f"📋 Encontradas {len(accounts_data)} cuentas activas para sincronizar")

        synced_count = 0
        failed_count = 0
        full_history = datetime.now(get_zone_info(app_timezone())).hour == FULL_SYNC_HOUR

        for account in accounts_data:
            try:
                instagram_service = InstagramInsightsService(
                    access_token=decrypt_token(account["long_lived_access_token"]),
                    instagram_account_id=account["instagram_business_account_id"],
                    login_type=account["login_type"],
                )

                instagram_service.sync_posts_to_database(
                    db_client=admin_supabase,
                    user_id=account["user_id"],
                    instagram_account_id_db=account["id"],
                    full_history=full_history,
                )

                admin_supabase.table("instagram_accounts").update(
                    {"last_sync_at": utc_now_naive().isoformat()}
                ).eq("id", account["id"]).execute()

                synced_count += 1
                logger.info(f"✅ Cuenta {account['id']} sincronizada correctamente")

            except InstagramTokenInvalid:
                _mark_token_invalid(account["id"])
                failed_count += 1
            except InstagramBudgetPaused as e:
                # Sin datos nuevos: no se toca last_sync_at
                logger.warning(
                    f"⏸️  Cuenta {account['id']} en pausa por límite de Instagram: {e.detail}"
                )
            except Exception as e:
                logger.error(f"❌ Error sincronizando cuenta {account['id']}: {e}")
                failed_count += 1

        logger.info(
            f"📊 Sincronización completada: {synced_count} exitosas, {failed_count} fallidas"
        )

    except Exception as e:
        logger.error(f"❌ Error en sync_all_accounts_metrics: {e}")


def sync_all_accounts_story_insights():
    """
    Job horario (minuto 30): guarda las Stories activas de cada cuenta y sus métricas
    antes de que caduquen (24 h). Un fallo en una cuenta no afecta a las demás.
    """
    try:
        from services.instagram_insights import InstagramInsightsService

        all_accounts = (
            admin_supabase.table("instagram_accounts")
            .select(
                "id, user_id, long_lived_access_token, instagram_business_account_id, login_type, is_active, token_invalid"
            )
            .execute()
        )

        for account in all_accounts.data or []:
            if account.get("is_active") is False or account.get("token_invalid") is True:
                continue
            try:
                service = InstagramInsightsService(
                    access_token=decrypt_token(account["long_lived_access_token"]),
                    instagram_account_id=account["instagram_business_account_id"],
                    login_type=account["login_type"],
                )
                service.sync_story_insights(account=account, db_client=admin_supabase)
            except InstagramTokenInvalid:
                _mark_token_invalid(account["id"])
            except Exception as e:
                logger.error(f"❌ Error sincronizando Stories de la cuenta {account['id']}: {e}")

    except Exception as e:
        logger.error(f"❌ Error en sync_all_accounts_story_insights: {e}")


async def _run_monthly_strategy_for_all_accounts_async(accounts_data):
    """Ejecuta run_monthly_strategy_session para cada cuenta de forma concurrente,
    acotado por AGENT_CONCURRENCY_LIMIT, y envía la tarjeta de aprobación por
    Telegram solo cuando el borrador fue realmente creado (design.md — decisión #6:
    no reenviar tarjeta si ya había una campaña pendiente)."""
    from services.hermes.monthly_strategy import run_monthly_strategy_session
    from services.telegram_service import TelegramService

    semaphore = asyncio.Semaphore(AGENT_CONCURRENCY_LIMIT)

    async def _run_one(account):
        async with semaphore:
            try:
                result = await run_monthly_strategy_session(account["id"])
                if result.created and result.campaign_id and account.get("telegram_chat_id"):
                    campaign_res = (
                        admin_supabase.table("monthly_campaigns")
                        .select("*")
                        .eq("id", result.campaign_id)
                        .execute()
                    )
                    if campaign_res.data:
                        await TelegramService().send_campaign_approval_card(
                            str(account["telegram_chat_id"]), campaign_res.data[0]
                        )
                logger.info(
                    f"✅ Estrategia mensual procesada para cuenta {account['id']} "
                    f"(created={result.created}, error={result.error})"
                )
            except Exception as e:
                logger.error(
                    f"❌ Error ejecutando estrategia mensual para cuenta {account['id']}: {e}"
                )

    await asyncio.gather(*(_run_one(account) for account in accounts_data))


def _days_until_month_end(today: Optional[date] = None) -> int:
    """Días restantes (incluyendo hoy) hasta el último día del mes en curso."""
    today = today or local_today(app_timezone())
    if today.month == 12:
        next_month_first = date(today.year + 1, 1, 1)
    else:
        next_month_first = date(today.year, today.month + 1, 1)
    last_day_of_month = next_month_first - timedelta(days=1)
    return (last_day_of_month - today).days


def run_monthly_strategy_for_all_accounts():
    """
    Cron job diario (08:00). A partir de 2 días antes de fin de mes, dispara para
    cada cuenta activa la sesión de Hermes que redacta el borrador de campaña del
    mes siguiente (idempotente — ver supabase_create_monthly_campaign).
    """
    logger.info("⏰ Iniciando comprobación diaria de estrategia mensual...")
    try:
        days_left = _days_until_month_end()
        if days_left > 2:
            logger.info(
                f"📅 Faltan {days_left} días para fin de mes — aún no toca generar campañas"
            )
            return

        all_accounts = (
            admin_supabase.table("instagram_accounts")
            .select("id, telegram_chat_id, is_active")
            .execute()
        )

        accounts_data = [
            acc for acc in (all_accounts.data or []) if acc.get("is_active") is not False
        ]

        asyncio.run(_run_monthly_strategy_for_all_accounts_async(accounts_data))
    except Exception as e:
        logger.error(f"❌ Error en run_monthly_strategy_for_all_accounts: {e}")


def send_daily_briefings_for_all_accounts():
    """
    Cron job horario: envía por Telegram las publicaciones de hoy a las cuentas cuya hora de
    resumen (`telegram_settings.briefing.hour`, 9 por defecto) coincide en su zona. Una vez al día
    por cuenta (`briefing_last_sent_at`), así que re-ejecutarlo en la misma hora no duplica.
    """
    logger.info("⏰ Enviando resúmenes diarios de publicaciones...")
    try:
        import asyncio
        from datetime import datetime
        from services.telegram_review import normalize_settings
        from services.telegram_service import TelegramService
        from utils.timezones import effective_timezone, to_local

        all_accounts = (
            admin_supabase.table("instagram_accounts")
            .select(
                "id, telegram_chat_id, is_active, primary_timezone, detected_timezone, telegram_settings, briefing_last_sent_at"
            )
            .execute()
        )

        now_utc = utc_now_naive()
        for account in all_accounts.data or []:
            if account.get("is_active") is False or not account.get("telegram_chat_id"):
                continue
            try:
                briefing = normalize_settings(account.get("telegram_settings")).briefing
                tz = effective_timezone(
                    {
                        **account,
                        "primary_timezone": account.get("primary_timezone")
                        or account.get("timezone"),
                    }
                )
                local_now = to_local(now_utc, tz)
                if not briefing.enabled or local_now.hour != briefing.hour:
                    continue
                last_sent = account.get("briefing_last_sent_at")
                if (
                    last_sent
                    and to_local(
                        datetime.fromisoformat(str(last_sent).replace("Z", "+00:00")), tz
                    ).date()
                    == local_now.date()
                ):
                    continue
                asyncio.run(
                    TelegramService().send_daily_briefing(
                        account["id"], str(account["telegram_chat_id"])
                    )
                )
                admin_supabase.table("instagram_accounts").update(
                    {"briefing_last_sent_at": now_utc.isoformat() + "+00:00"}
                ).eq("id", account["id"]).execute()
                logger.info(f"✅ Briefing enviado para cuenta {account['id']}")
            except Exception as e:
                logger.error(f"❌ Error enviando briefing para cuenta {account['id']}: {e}")
    except Exception as e:
        logger.error(f"❌ Error en send_daily_briefings_for_all_accounts: {e}")


def renew_drive_channels():
    """
    Cron job (cada 15 min) que renueva los canales de notificación push de Drive
    próximos a caducar — confirmado empíricamente que Google los expira en ~1h
    para este tipo de recurso, no en 24h/7 días como cabría asumir.
    """
    try:
        from services.drive_webhook_service import renew_expiring_channels

        renewed = renew_expiring_channels()
        if renewed:
            logger.info(f"✅ {renewed} canal(es) de Drive renovado(s)")
    except Exception as e:
        logger.error(f"❌ Error renovando canales de Drive: {e}")


def refresh_niche_insights():
    """
    Cron job mensual que refresca los niche_insights de todos los nichos detectados
    entre las cuentas existentes, para que estén vigentes sin depender de que una
    sesión de Hermes los pida bajo demanda. run_niche_research_skill ya evita la
    llamada real a Gemini si el insight sigue fresco.
    """
    try:
        from services.hermes.skills import resolve_niche, run_niche_research_skill

        supabase = get_supabase_admin_client()
        accounts = (
            supabase.table("instagram_accounts").select("sector,purpose").execute().data or []
        )
        niches = set()
        for account in accounts:
            niches.update(resolve_niche(account))
        for niche in niches:
            run_niche_research_skill(niche)
        logger.info(f"✅ Insights de nicho refrescados: {sorted(niches)}")
    except Exception as e:
        logger.error(f"❌ Error refrescando insights de nicho: {e}")


def refresh_performance_insights_for_all_accounts():
    """
    Cron job diario (05:00) que recalcula las lecciones de rendimiento (AD-12) de
    cada cuenta activa y descarta las recomendaciones del Radar con 14 días sin
    revisar (AD-18). Idempotente: upsert por (cuenta, tipo, clave), sin Gemini.
    """
    try:
        from services.analytics.performance_insights import refresh_performance_insights

        accounts = (
            admin_supabase.table("instagram_accounts").select("id, is_active").execute().data or []
        )
        for account in accounts:
            if account.get("is_active") is False:
                continue
            try:
                rows = refresh_performance_insights(account["id"])
                logger.info(
                    f"✅ {len(rows)} lección(es) de rendimiento para cuenta {account['id']}"
                )
            except Exception as e:
                logger.error(f"❌ Error calculando lecciones de la cuenta {account['id']}: {e}")
    except Exception as e:
        logger.error(f"❌ Error en refresh_performance_insights_for_all_accounts: {e}")
    try:
        from services.hermes.workshops.radar_recommendations import expire_pending_recommendations

        expired = expire_pending_recommendations()
        logger.info(f"✅ {expired} recomendación(es) del Radar caducada(s) sin revisar")
    except Exception as e:
        logger.error(f"❌ Error caducando recomendaciones del Radar: {e}")


def _factory_sessions(account_id: int, workshop_type: str) -> list:
    """Sesiones recientes de la fábrica en la cuenta (estado, trigger y fecha) para `is_due`/`is_blocked`."""
    res = (
        admin_supabase.table("workshop_sessions")
        .select("id, status, trigger, created_at")
        .eq("account_id", account_id)
        .eq("workshop_type", workshop_type)
        .order("created_at", desc=True)
        .limit(500)
        .execute()
    )
    return res.data or []


def _has_pending_proposal(account_id: int) -> bool:
    res = (
        admin_supabase.table("content_proposals")
        .select("id")
        .eq("account_id", account_id)
        .eq("status", "pending_approval")
        .limit(1)
        .execute()
    )
    return bool(res.data)


def _mark_handled_occurrence(account_id: int, workshop_type: str, occurrence_iso: str) -> None:
    """Marca la ocurrencia como resuelta sin sesión. Relee `studio_schedule` para no pisar
    lo escrito en este mismo tick (p. ej. `last_skip_notice` de otra fábrica)."""
    res = (
        admin_supabase.table("instagram_accounts")
        .select("studio_schedule")
        .eq("id", account_id)
        .execute()
    )
    schedule = (res.data[0].get("studio_schedule") if res.data else None) or {}
    entry = {**(schedule.get(workshop_type) or {}), "handled_occurrence": occurrence_iso}
    admin_supabase.table("instagram_accounts").update(
        {"studio_schedule": {**schedule, workshop_type: entry}}
    ).eq("id", account_id).execute()


def run_scheduled_workshops():
    """
    Job horario único (AD-3): por cuenta activa y fábrica con interruptor, lanza la
    ocurrencia programada si toca (ventana 6 h, `armed_at`, sin sesión `scheduled`
    desde ella). Si hay algo sin revisar no lanza y avisa por Telegram (AD-4/AD-5).
    Idempotente y secuencial; un error se aísla por cuenta y fábrica.
    """
    logger.info("⏰ Comprobando fábricas programadas...")
    try:
        from datetime import datetime, timezone as dt_timezone
        from services.hermes.workshops import schedule_service as sched
        from services.hermes.workshops.workshop_service import run_next_in_queue, start_session
        from services.telegram_review import notify_schedule_skipped
        from utils.timezones import effective_timezone, to_local

        accounts = (
            admin_supabase.table("instagram_accounts")
            .select(
                "id, is_active, studio_autorun, studio_schedule, primary_timezone, detected_timezone"
            )
            .execute()
            .data
            or []
        )
        now_utc = datetime.now(dt_timezone.utc)

        for account in accounts:
            if account.get("is_active") is False:
                continue
            autorun = account.get("studio_autorun") or {}
            for workshop_type in sched.DEFAULT_SCHEDULES:
                if not autorun.get(workshop_type):
                    continue
                try:
                    schedule = sched.resolve_schedule(account.get("studio_schedule"), workshop_type)
                    now_local = to_local(now_utc, effective_timezone(account))
                    sessions = _factory_sessions(account["id"], workshop_type)
                    if not sched.is_due(now_local, schedule, sessions, workshop_type):
                        continue
                    occ = sched.last_occurrence(
                        now_local, schedule["freq"], schedule.get("day"), schedule["hour"]
                    )
                    pending = workshop_type == "editorial_planner" and _has_pending_proposal(
                        account["id"]
                    )
                    if sched.is_blocked(sessions, pending, workshop_type):
                        asyncio.run(
                            notify_schedule_skipped(account["id"], workshop_type, occ.isoformat())
                        )
                        logger.info(
                            f"Programación omitida (algo sin revisar): cuenta {account['id']} {workshop_type}"
                        )
                        continue
                    if workshop_type == "repurposing_evergreen":
                        session = asyncio.run(run_next_in_queue(account["id"]))
                        if session is None:
                            _mark_handled_occurrence(account["id"], workshop_type, occ.isoformat())
                            logger.info(f"Sin candidatos de reciclaje para cuenta {account['id']}")
                            continue
                    else:
                        session = asyncio.run(
                            start_session(account["id"], workshop_type, {}, "scheduled")
                        )
                    logger.info(
                        f"✅ {workshop_type} programado para cuenta {account['id']}: estado={session['status']}"
                    )
                except Exception as e:
                    logger.error(
                        f"❌ Error ejecutando {workshop_type} para cuenta {account['id']}: {e}"
                    )
    except Exception as e:
        logger.error(f"❌ Error en run_scheduled_workshops: {e}")


def check_instagram_tokens_daily() -> None:
    """Job diario check_instagram_tokens: tokens y aviso de zona horaria, cada uno con su propio try."""
    try:
        from services.instagram_token import check_account_tokens

        check_account_tokens()
    except Exception as e:
        logger.error(f"❌ Error en check_account_tokens: {e}")
    try:
        from services.timezone_alert import check_timezone_mismatch

        check_timezone_mismatch()
    except Exception as e:
        logger.error(f"❌ Error en check_timezone_mismatch: {e}")


# --- Lifecycle Events ---
# Referencia a la tarea para que el GC no la recoja antes de terminar
_cron_registration_task: Optional[asyncio.Task] = None
_cron_jobs_registered: bool = False


def _register_cron_jobs() -> None:
    """Da de alta los cron jobs en el scheduler persistente (se ejecuta en un hilo)."""
    global _cron_jobs_registered
    t_start = time.perf_counter()
    try:
        from apscheduler.triggers.cron import CronTrigger
        from services.scheduler.post_scheduler import PostScheduler

        # Hora de referencia de todos los cron jobs, independiente del TZ del contenedor
        tz = app_timezone()
        logger.info(f"🕐 Cron jobs registrados en la zona {tz}")
        scheduler = PostScheduler()
        scheduler.scheduler.add_job(
            sync_all_accounts_metrics,
            trigger=CronTrigger(hour="*", timezone=tz),  # Cada hora
            id="sync_instagram_metrics",
            replace_existing=True,
            max_instances=1,
        )
        logger.info("✅ Cron job de sincronización de métricas configurado (ejecuta cada hora)")

        scheduler.scheduler.add_job(
            sync_all_accounts_story_insights,
            trigger=CronTrigger(minute=30, timezone=tz),
            id="sync_story_insights",
            replace_existing=True,
            max_instances=1,
        )
        logger.info("✅ Cron job de métricas de Stories configurado (cada hora, minuto 30)")

        scheduler.scheduler.add_job(
            check_instagram_tokens_daily,
            trigger=CronTrigger(hour=7, timezone=tz),
            id="check_instagram_tokens",
            replace_existing=True,
            max_instances=1,
        )
        logger.info("✅ Cron job de caducidad de tokens y zona horaria configurado (diario 07:00)")

        from services.instagram_token import refresh_expiring_tokens

        scheduler.scheduler.add_job(
            refresh_expiring_tokens,
            trigger=CronTrigger(hour=3, timezone=tz),
            id="refresh_instagram_tokens",
            replace_existing=True,
            max_instances=1,
        )
        logger.info(
            "✅ Cron job de renovación de tokens de Instagram Login configurado (diario 03:00)"
        )

        scheduler.scheduler.add_job(
            run_monthly_strategy_for_all_accounts,
            trigger=CronTrigger(hour=8, timezone=tz),
            id="run_monthly_strategy",
            replace_existing=True,
            max_instances=1,
        )
        logger.info("✅ Cron job de estrategia mensual configurado (diario 08:00)")

        scheduler.scheduler.add_job(
            send_daily_briefings_for_all_accounts,
            trigger=CronTrigger(minute=0, timezone=tz),
            id="send_daily_briefings",
            replace_existing=True,
            max_instances=1,
        )
        logger.info(
            "✅ Cron job de briefing diario configurado (cada hora, a la hora de cada cuenta)"
        )

        scheduler.scheduler.add_job(
            renew_drive_channels,
            trigger=CronTrigger(minute="*/15", timezone=tz),
            id="renew_drive_channels",
            replace_existing=True,
            max_instances=1,
        )
        logger.info("✅ Cron job de renovación de canales Drive configurado (cada 15 min)")

        scheduler.scheduler.add_job(
            refresh_niche_insights,
            trigger=CronTrigger(day=1, hour=6, timezone=tz),
            id="refresh_niche_insights",
            replace_existing=True,
            max_instances=1,
        )
        logger.info(
            "✅ Cron job de refresco de insights de nicho configurado (día 1 de cada mes, 06:00)"
        )

        scheduler.scheduler.add_job(
            refresh_performance_insights_for_all_accounts,
            trigger=CronTrigger(hour=5, timezone=tz),
            id="refresh_performance_insights",
            replace_existing=True,
            max_instances=1,
        )
        logger.info("✅ Cron job de lecciones de rendimiento configurado (diario 05:00)")

        scheduler.scheduler.add_job(
            run_scheduled_workshops,
            trigger=CronTrigger(minute=0, timezone=tz),
            id="run_scheduled_workshops",
            replace_existing=True,
            max_instances=1,
        )
        logger.info(
            "✅ Cron job de fábricas programadas configurado (cada hora, según el horario de cada cuenta)"
        )

        # El jobstore es persistente: los ids retirados no desaparecen solos (AD-6)
        from apscheduler.jobstores.base import JobLookupError

        for legacy_id in (
            "run_weekly_agents",
            "run_daily_stories",
            "run_weekly_recycling",
            "run_weekly_radar",
        ):
            try:
                scheduler.scheduler.remove_job(legacy_id)
            except JobLookupError:
                pass

        from services.thumbnail_store import cleanup_orphan_thumbnails

        scheduler.scheduler.add_job(
            cleanup_orphan_thumbnails,
            trigger=CronTrigger(hour=4, timezone=tz),
            id="cleanup_orphan_thumbnails",
            replace_existing=True,
            max_instances=1,
        )
        logger.info("✅ Cron job de limpieza de miniaturas huérfanas configurado (diario 04:00)")

        from services.scheduler.post_scheduler import sweep_overdue_posts

        scheduler.scheduler.add_job(
            sweep_overdue_posts,
            trigger=CronTrigger(minute="*/15", timezone=tz),
            id="sweep_overdue_posts",
            replace_existing=True,
            max_instances=1,
        )
        logger.info("✅ Cron job de barrido de posts atrasados configurado (cada 15 min)")
        _cron_jobs_registered = True
    except Exception as e:
        logger.error(f"❌ Error configurando cron job de métricas: {e}")
    logger.info(f"⏱️ Cron jobs registrados en segundo plano en {time.perf_counter() - t_start:.2f}s")


def _startup_overdue_sweep(scheduler: Any) -> None:
    """Pasada de arranque del barrido de atrasados, tras restaurar los jobs pendientes."""
    try:
        scheduler.sweep_overdue_posts()
    except Exception as e:
        logger.error(f"❌ Error en la pasada de arranque del barrido de atrasados: {e}")


async def _register_cron_jobs_then_sweep(scheduler: Any) -> None:
    await asyncio.to_thread(_register_cron_jobs)
    if scheduler is not None:
        await asyncio.to_thread(_startup_overdue_sweep, scheduler)


async def startup_event():
    """Inicializa servicios al arrancar la aplicación."""
    logger.info("🚀 Iniciando SocialLab API...")
    # Tiempos de cada paso del arranque para medir las recargas de --reload (AD-6)
    t_start = t_step = time.perf_counter()

    def log_step(step: str) -> None:
        nonlocal t_step
        now = time.perf_counter()
        logger.info(f"⏱️ Arranque: {step} {now - t_step:.2f}s (total {now - t_start:.2f}s)")
        t_step = now

    from utils.graph_api import warn_if_outdated

    warn_if_outdated()

    from services.scheduler.post_scheduler import scheduling_enabled

    scheduler_on = scheduling_enabled()
    scheduler = None
    if scheduler_on:
        try:
            from services.scheduler.post_scheduler import PostScheduler

            # En un hilo: restaurar jobs es I/O síncrono contra Supabase (AD-14.5)
            scheduler = await asyncio.to_thread(PostScheduler)
            logger.info("✅ PostScheduler inicializado correctamente")
        except Exception as e:
            logger.error(f"❌ Error al inicializar PostScheduler: {e}")
    else:
        logger.info("⏸️ Scheduler desactivado (SCHEDULER_ENABLED=false)")
    log_step("PostScheduler")

    webhook_url = os.getenv("TELEGRAM_WEBHOOK_URL")
    try:
        from services.telegram_service import TelegramService

        if not webhook_url:
            logger.info("⏭️ Telegram webhook no registrado: TELEGRAM_WEBHOOK_URL vacía")
        elif await TelegramService().register_webhook(webhook_url):
            logger.info("✅ Telegram webhook registrado correctamente")
        else:
            logger.error("❌ No se pudo registrar el Telegram webhook (ver el error anterior)")
    except Exception as e:
        logger.error(f"❌ Error al registrar Telegram webhook: {e}")
    log_step("webhook de Telegram")

    # En segundo plano: cada add_job contra el jobstore remoto tarda ~3 s y uvicorn no
    # sirve hasta que termina el arranque (AD-6). Es idempotente (replace_existing=True)
    if not scheduler_on:
        log_step("arranque listo; sin cron jobs (modo pasivo)")
        return
    global _cron_registration_task
    _cron_registration_task = asyncio.create_task(_register_cron_jobs_then_sweep(scheduler))
    log_step("arranque listo; cron jobs en segundo plano")


async def shutdown_event():
    """Cierra servicios al apagar la aplicación."""
    logger.info("🛑 Apagando SocialLab API...")

    from services.scheduler.post_scheduler import scheduling_enabled

    if not scheduling_enabled():
        return

    try:
        from services.scheduler.post_scheduler import PostScheduler

        scheduler = PostScheduler()
        scheduler.shutdown(wait=True)
        logger.info("✅ PostScheduler cerrado correctamente")
    except Exception as e:
        logger.error(f"❌ Error al cerrar PostScheduler: {e}")


class UnhandledErrorMiddleware:
    """Convierte las excepciones no controladas en un 500 JSON. Se registra antes que
    CORSMiddleware para quedar dentro de él: así el 500 lleva cabeceras CORS y el
    frontend ve el error real en vez de un fallo CORS (AD-4)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            # La traza va en el mensaje para que pase por redact_secrets (exc_info no se redacta)
            logger.error(
                redact_secrets(
                    f"Excepción no controlada en {scope['method']} {scope['path']}:\n{traceback.format_exc()}"
                )
            )
            if response_started:
                raise
            response = JSONResponse(
                {"detail": "Error interno del servidor", "code": "INTERNAL_ERROR"},
                status_code=500,
            )
            await response(scope, receive, send)


app.add_middleware(UnhandledErrorMiddleware)


# --- Configuración de CORS ---
def _cors_origins() -> list[str]:
    """Construye la lista de orígenes CORS permitidos sin duplicados ni comodín."""
    raw: list[str] = ["http://localhost:5173", "http://localhost:5174"]
    if config.FRONTEND_URL:
        raw.append(config.FRONTEND_URL)
    if config.CORS_ORIGINS:
        raw.extend(config.CORS_ORIGINS.split(","))
    origins: list[str] = []
    for item in raw:
        cleaned = item.strip().rstrip("/")
        if not cleaned or cleaned == "*" or cleaned in origins:
            continue
        origins.append(cleaned)
    return origins


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Importar routers core existentes ---
from routes.templates import router as templates_router
from routes.content_generation import router as content_router
from routes.template_sync_routes import router as template_sync_router
from routes.analytics_routes import router as analytics_router
from routes.drive_routes import router as drive_router
from routes.drive_webhook_routes import router as drive_webhook_router
from routes.scheduler_routes import router as scheduler_router
from routes.posts_routes import router as posts_router
from routes.story_routes import router as story_router

# --- Importar nuevos routers segregados ---
from routes.auth_routes import router as auth_router
from routes.ai_routes import router as ai_router
from routes.instagram_routes import router_no_prefix as instagram_router
from routes.telegram_routes import router as telegram_router
from routes.agent_routes import router as agent_router
from routes.drive_oauth_routes import router as drive_oauth_router
from routes.workshop_routes import router as workshop_router

# --- Registrar todos los routers ---
app.include_router(auth_router)
app.include_router(ai_router)
app.include_router(instagram_router)
app.include_router(telegram_router)
app.include_router(agent_router)
app.include_router(drive_oauth_router)

app.include_router(templates_router)
app.include_router(content_router)
app.include_router(template_sync_router)
app.include_router(analytics_router)
app.include_router(drive_router)
app.include_router(drive_webhook_router)
app.include_router(scheduler_router)
app.include_router(posts_router)
app.include_router(story_router)
app.include_router(workshop_router)


@app.get("/")
def read_root():
    """Endpoint raíz para verificar que la API está funcionando."""
    return {"status": "ok", "message": "Bienvenido a la API de SocialLab"}


@app.get("/health")
def health_check():
    """Comprobación de salud del proceso (sin auth ni I/O)."""
    return {"status": "ok"}


@app.get("/health/scheduler")
def scheduler_health_check() -> JSONResponse:
    """Comprobación de salud del planificador (sin auth, sin I/O y sin arrancarlo)."""
    from services.scheduler.post_scheduler import PostScheduler, scheduling_enabled

    if not scheduling_enabled():
        return JSONResponse({"status": "disabled"})

    instance = PostScheduler._instance
    scheduler = getattr(instance, "scheduler", None)
    if (
        scheduler is not None
        and bool(getattr(scheduler, "running", False))
        and _cron_jobs_registered
    ):
        return JSONResponse({"status": "running"})

    return JSONResponse({"status": "not_running"}, status_code=503)
