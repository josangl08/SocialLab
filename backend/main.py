import os
import sys
import asyncio
import logging
import time
import traceback
from datetime import date, timedelta
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional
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
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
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
from database.supabase_client import ThreadLocalClient, get_supabase_client, get_supabase_admin_client
from utils.encryption import decrypt_token
from utils.timezones import utc_now_naive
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


app = FastAPI(
    title="SocialLab API",
    description="La API para el planificador de publicaciones con IA.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.exception_handler(StarletteHTTPException)
async def redacting_http_exception_handler(request: Request, exc: StarletteHTTPException):
    """Los `detail` que incluyen `str(e)` de requests llevan la URL con el access_token."""
    if isinstance(exc.detail, str):
        exc.detail = redact_secrets(exc.detail)
    return await http_exception_handler(request, exc)

# --- Función de Sincronización Automática de Métricas ---
def sync_all_accounts_metrics():
    """
    Job que se ejecuta cada hora para sincronizar métricas
    de todas las cuentas de Instagram activas.
    """
    logger.info("⏰ Iniciando sincronización automática de métricas...")

    try:
        from services.instagram_insights import InstagramInsightsService

        all_accounts = admin_supabase.table('instagram_accounts')\
            .select('id, user_id, long_lived_access_token, instagram_business_account_id, login_type, is_active')\
            .execute()

        accounts_data = [
            acc for acc in (all_accounts.data or [])
            if acc.get('is_active') is not False
        ]

        if not accounts_data:
            logger.info("No hay cuentas activas para sincronizar")
            return

        logger.info(f"📋 Encontradas {len(accounts_data)} cuentas activas para sincronizar")

        synced_count = 0
        failed_count = 0

        for account in accounts_data:
            try:
                instagram_service = InstagramInsightsService(
                    access_token=decrypt_token(account['long_lived_access_token']),
                    instagram_account_id=account['instagram_business_account_id'],
                    login_type=account['login_type']
                )

                instagram_service.sync_posts_to_database(
                    db_client=admin_supabase,
                    user_id=account['user_id'],
                    instagram_account_id_db=account['id']
                )

                admin_supabase.table('instagram_accounts')\
                    .update({'last_sync_at': utc_now_naive().isoformat()})\
                    .eq('id', account['id'])\
                    .execute()

                synced_count += 1
                logger.info(f"✅ Cuenta {account['id']} sincronizada correctamente")

            except Exception as e:
                logger.error(f"❌ Error sincronizando cuenta {account['id']}: {e}")
                failed_count += 1

        logger.info(f"📊 Sincronización completada: {synced_count} exitosas, {failed_count} fallidas")

    except Exception as e:
        logger.error(f"❌ Error en sync_all_accounts_metrics: {e}")

def sync_all_accounts_story_insights():
    """
    Job horario (minuto 30): guarda las Stories activas de cada cuenta y sus métricas
    antes de que caduquen (24 h). Un fallo en una cuenta no afecta a las demás.
    """
    try:
        from services.instagram_insights import InstagramInsightsService

        all_accounts = admin_supabase.table('instagram_accounts')\
            .select('id, user_id, long_lived_access_token, instagram_business_account_id, login_type, is_active')\
            .execute()

        for account in all_accounts.data or []:
            if account.get('is_active') is False:
                continue
            try:
                service = InstagramInsightsService(
                    access_token=decrypt_token(account['long_lived_access_token']),
                    instagram_account_id=account['instagram_business_account_id'],
                    login_type=account['login_type']
                )
                service.sync_story_insights(account=account, db_client=admin_supabase)
            except Exception as e:
                logger.error(f"❌ Error sincronizando Stories de la cuenta {account['id']}: {e}")

    except Exception as e:
        logger.error(f"❌ Error en sync_all_accounts_story_insights: {e}")

async def _run_agent_for_all_accounts_async(accounts_data):
    """Ejecuta run_agent para cada cuenta de forma concurrente, acotado por AGENT_CONCURRENCY_LIMIT."""
    from services.agent_service import run_agent

    semaphore = asyncio.Semaphore(AGENT_CONCURRENCY_LIMIT)

    async def _run_one(account):
        async with semaphore:
            try:
                await asyncio.to_thread(run_agent, account['id'])
                logger.info(f"✅ Agente ejecutado con éxito para cuenta {account['id']}")
            except Exception as e:
                logger.error(f"❌ Error ejecutando agente para cuenta {account['id']}: {e}")

    await asyncio.gather(*(_run_one(account) for account in accounts_data))


def run_agent_for_all_accounts():
    """
    Cron job semanal (domingos 22:00) para ejecutar el agente en todas las cuentas.
    Procesa hasta AGENT_CONCURRENCY_LIMIT cuentas en paralelo.
    """
    logger.info("⏰ Iniciando ejecución automática semanal de agentes...")
    try:
        all_accounts = admin_supabase.table('instagram_accounts')\
            .select('id, is_active')\
            .execute()

        accounts_data = [
            acc for acc in (all_accounts.data or [])
            if acc.get('is_active') is not False
        ]

        asyncio.run(_run_agent_for_all_accounts_async(accounts_data))
    except Exception as e:
        logger.error(f"❌ Error en run_agent_for_all_accounts: {e}")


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
                result = await run_monthly_strategy_session(account['id'])
                if result.created and result.campaign_id and account.get('telegram_chat_id'):
                    campaign_res = admin_supabase.table('monthly_campaigns')\
                        .select('*').eq('id', result.campaign_id).execute()
                    if campaign_res.data:
                        await TelegramService().send_campaign_approval_card(
                            str(account['telegram_chat_id']), campaign_res.data[0]
                        )
                logger.info(
                    f"✅ Estrategia mensual procesada para cuenta {account['id']} "
                    f"(created={result.created}, error={result.error})"
                )
            except Exception as e:
                logger.error(f"❌ Error ejecutando estrategia mensual para cuenta {account['id']}: {e}")

    await asyncio.gather(*(_run_one(account) for account in accounts_data))


def _days_until_month_end(today: Optional[date] = None) -> int:
    """Días restantes (incluyendo hoy) hasta el último día del mes en curso."""
    today = today or date.today()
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
            logger.info(f"📅 Faltan {days_left} días para fin de mes — aún no toca generar campañas")
            return

        all_accounts = admin_supabase.table('instagram_accounts')\
            .select('id, telegram_chat_id, is_active')\
            .execute()

        accounts_data = [
            acc for acc in (all_accounts.data or [])
            if acc.get('is_active') is not False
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

        all_accounts = admin_supabase.table('instagram_accounts')\
            .select('id, telegram_chat_id, is_active, primary_timezone, detected_timezone, telegram_settings, briefing_last_sent_at')\
            .execute()

        now_utc = utc_now_naive()
        for account in all_accounts.data or []:
            if account.get('is_active') is False or not account.get('telegram_chat_id'):
                continue
            try:
                briefing = normalize_settings(account.get('telegram_settings')).briefing
                tz = effective_timezone({
                    **account, 'primary_timezone': account.get('primary_timezone') or account.get('timezone')
                })
                local_now = to_local(now_utc, tz)
                if not briefing.enabled or local_now.hour != briefing.hour:
                    continue
                last_sent = account.get('briefing_last_sent_at')
                if last_sent and to_local(datetime.fromisoformat(str(last_sent).replace('Z', '+00:00')), tz).date() == local_now.date():
                    continue
                asyncio.run(TelegramService().send_daily_briefing(
                    account['id'],
                    str(account['telegram_chat_id'])
                ))
                admin_supabase.table('instagram_accounts')\
                    .update({'briefing_last_sent_at': now_utc.isoformat() + '+00:00'})\
                    .eq('id', account['id']).execute()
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
        accounts = supabase.table('instagram_accounts').select('sector,purpose').execute().data or []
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
        accounts = admin_supabase.table('instagram_accounts').select('id, is_active').execute().data or []
        for account in accounts:
            if account.get('is_active') is False:
                continue
            try:
                rows = refresh_performance_insights(account['id'])
                logger.info(f"✅ {len(rows)} lección(es) de rendimiento para cuenta {account['id']}")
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


def _get_studio_autorun(account) -> dict:
    return account.get("studio_autorun") or {}


def _each_autorun_account(workshop_type: str):
    """Yields every active account whose studio_autorun enables `workshop_type` (AD-10),
    with the fields effective_timezone needs."""
    accounts = admin_supabase.table('instagram_accounts')\
        .select('id, is_active, studio_autorun, primary_timezone, detected_timezone')\
        .execute().data or []
    for account in accounts:
        if account.get('is_active') is False:
            continue
        if _get_studio_autorun(account).get(workshop_type):
            yield account


def _has_scheduled_session(supabase, account_id: int, workshop_type: str, since_utc) -> bool:
    """True si esta cuenta ya tiene una sesión programada del taller desde `since_utc`."""
    res = supabase.table('workshop_sessions')\
        .select('id')\
        .eq('account_id', account_id)\
        .eq('workshop_type', workshop_type)\
        .eq('trigger', 'scheduled')\
        .gte('created_at', since_utc.isoformat())\
        .limit(1)\
        .execute()
    return bool(res.data)


def _week_start_utc(now):
    """Lunes 00:00 UTC de la semana ISO de `now` (ventana de idempotencia semanal)."""
    return (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


STORIES_LOCAL_HOUR = 7


def run_daily_stories_for_all_accounts():
    """
    Cron job: Stories Diarias a las 07:00 de la zona horaria de cada cuenta (AD-10).
    Idempotente: como el job corre cada hora, solo crea la sesión cuando aún no
    existe una sesión programada del día local actual para esa cuenta.
    """
    logger.info("⏰ Comprobando Stories Diarias programadas...")
    try:
        import asyncio
        from datetime import datetime, timedelta, timezone as dt_timezone
        from services.hermes.workshops.workshop_service import start_session
        from utils.timezones import effective_timezone, to_local

        for account in _each_autorun_account('daily_stories'):
            try:
                tz = effective_timezone(account)
                now_local = to_local(datetime.now(dt_timezone.utc), tz)
                # El job corre cada hora: antes de las 07:00 locales aún no toca
                if now_local.hour < STORIES_LOCAL_HOUR:
                    continue
                minutes_into_day = now_local.hour * 60 + now_local.minute
                day_start_utc = datetime.now(dt_timezone.utc) - timedelta(minutes=minutes_into_day)

                supabase = get_supabase_admin_client()
                if _has_scheduled_session(supabase, account['id'], 'daily_stories', day_start_utc):
                    logger.info(f"Stories de hoy ya ejecutadas para cuenta {account['id']}")
                    continue

                session = asyncio.run(start_session(account['id'], 'daily_stories', {}, 'scheduled'))
                logger.info(
                    f"✅ Stories programadas para cuenta {account['id']}: estado={session['status']}"
                )
            except Exception as e:
                logger.error(f"❌ Error ejecutando Stories para cuenta {account['id']}: {e}")
    except Exception as e:
        logger.error(f"❌ Error en run_daily_stories_for_all_accounts: {e}")


def run_weekly_recycling_for_all_accounts():
    """
    Cron job semanal (AD-10): refresca la cola de candidatos del taller de
    Reciclaje (0 llamadas a Gemini) y fabrica el primero. Idempotente: solo actúa
    si no existe ya una sesión programada de Reciclaje en la semana ISO actual.
    """
    logger.info("⏰ Comprobando Reciclaje semanal...")
    try:
        import asyncio
        from datetime import datetime, timezone as dt_timezone
        from services.hermes.workshops.workshop_service import run_next_in_queue

        for account in _each_autorun_account('repurposing_evergreen'):
            try:
                week_start_utc = _week_start_utc(datetime.now(dt_timezone.utc))
                supabase = get_supabase_admin_client()
                if _has_scheduled_session(supabase, account['id'], 'repurposing_evergreen', week_start_utc):
                    logger.info(f"Reciclaje de esta semana ya ejecutado para cuenta {account['id']}")
                    continue

                session = asyncio.run(run_next_in_queue(account['id']))
                if session is None:
                    logger.info(f"Sin candidatos de reciclaje para cuenta {account['id']}")
                    continue
                logger.info(
                    f"✅ Reciclaje programado para cuenta {account['id']}: estado={session['status']}"
                )
            except Exception as e:
                logger.error(f"❌ Error ejecutando Reciclaje para cuenta {account['id']}: {e}")
    except Exception as e:
        logger.error(f"❌ Error en run_weekly_recycling_for_all_accounts: {e}")


def run_weekly_radar_for_all_accounts():
    """
    Cron job semanal (AD-10): ejecuta el Radar para cada cuenta con automático
    activado. Idempotente: una sola sesión programada por cuenta y semana ISO.
    """
    logger.info("⏰ Comprobando Radar semanal...")
    try:
        import asyncio
        from datetime import datetime, timezone as dt_timezone
        from services.hermes.workshops.workshop_service import start_session

        for account in _each_autorun_account('radar_intelligence'):
            try:
                week_start_utc = _week_start_utc(datetime.now(dt_timezone.utc))
                supabase = get_supabase_admin_client()
                if _has_scheduled_session(supabase, account['id'], 'radar_intelligence', week_start_utc):
                    logger.info(f"Radar de esta semana ya ejecutado para cuenta {account['id']}")
                    continue

                session = asyncio.run(start_session(account['id'], 'radar_intelligence', {}, 'scheduled'))
                logger.info(
                    f"✅ Radar programado para cuenta {account['id']}: estado={session['status']}"
                )
            except Exception as e:
                logger.error(f"❌ Error ejecutando Radar para cuenta {account['id']}: {e}")
    except Exception as e:
        logger.error(f"❌ Error en run_weekly_radar_for_all_accounts: {e}")

# --- Lifecycle Events ---
# Referencia a la tarea para que el GC no la recoja antes de terminar
_cron_registration_task: Optional[asyncio.Task] = None


def _register_cron_jobs() -> None:
    """Da de alta los cron jobs en el scheduler persistente (se ejecuta en un hilo)."""
    t_start = time.perf_counter()
    try:
        from apscheduler.triggers.cron import CronTrigger
        from services.scheduler.post_scheduler import PostScheduler

        scheduler = PostScheduler()
        scheduler.scheduler.add_job(
            sync_all_accounts_metrics,
            trigger=CronTrigger(hour='*'),  # Cada hora
            id='sync_instagram_metrics',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de sincronización de métricas configurado (ejecuta cada hora)")

        scheduler.scheduler.add_job(
            sync_all_accounts_story_insights,
            trigger=CronTrigger(minute=30),
            id='sync_story_insights',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de métricas de Stories configurado (cada hora, minuto 30)")

        from services.instagram_token import check_account_tokens
        scheduler.scheduler.add_job(
            check_account_tokens,
            trigger=CronTrigger(hour=7),
            id='check_instagram_tokens',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de caducidad de tokens de Instagram configurado (diario 07:00)")

        from services.instagram_token import refresh_expiring_tokens
        scheduler.scheduler.add_job(
            refresh_expiring_tokens,
            trigger=CronTrigger(hour=3),
            id='refresh_instagram_tokens',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de renovación de tokens de Instagram Login configurado (diario 03:00)")
        
        scheduler.scheduler.add_job(
            run_agent_for_all_accounts,
            trigger=CronTrigger(day_of_week='sun', hour=22),
            id='run_weekly_agents',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de agente semanal configurado (domingos 22:00)")

        scheduler.scheduler.add_job(
            run_monthly_strategy_for_all_accounts,
            trigger=CronTrigger(hour=8),
            id='run_monthly_strategy',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de estrategia mensual configurado (diario 08:00)")

        scheduler.scheduler.add_job(
            send_daily_briefings_for_all_accounts,
            trigger=CronTrigger(minute=0),
            id='send_daily_briefings',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de briefing diario configurado (cada hora, a la hora de cada cuenta)")

        scheduler.scheduler.add_job(
            renew_drive_channels,
            trigger=CronTrigger(minute='*/15'),
            id='renew_drive_channels',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de renovación de canales Drive configurado (cada 15 min)")

        scheduler.scheduler.add_job(
            refresh_niche_insights,
            trigger=CronTrigger(day=1, hour=6),
            id='refresh_niche_insights',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de refresco de insights de nicho configurado (día 1 de cada mes, 06:00)")

        scheduler.scheduler.add_job(
            refresh_performance_insights_for_all_accounts,
            trigger=CronTrigger(hour=5),
            id='refresh_performance_insights',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de lecciones de rendimiento configurado (diario 05:00)")

        scheduler.scheduler.add_job(
            run_daily_stories_for_all_accounts,
            trigger=CronTrigger(minute=0),
            id='run_daily_stories',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de Stories Diarias configurado (cada hora; dispara 07:00 local de cada cuenta)")

        scheduler.scheduler.add_job(
            run_weekly_recycling_for_all_accounts,
            trigger=CronTrigger(day_of_week='mon', hour=6),
            id='run_weekly_recycling',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de Reciclaje semanal configurado (lunes 06:00)")

        scheduler.scheduler.add_job(
            run_weekly_radar_for_all_accounts,
            trigger=CronTrigger(day_of_week='mon', hour=7),
            id='run_weekly_radar',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de Radar semanal configurado (lunes 07:00)")

        from services.thumbnail_store import cleanup_orphan_thumbnails
        scheduler.scheduler.add_job(
            cleanup_orphan_thumbnails,
            trigger=CronTrigger(hour=4),
            id='cleanup_orphan_thumbnails',
            replace_existing=True,
            max_instances=1
        )
        logger.info("✅ Cron job de limpieza de miniaturas huérfanas configurado (diario 04:00)")
    except Exception as e:
        logger.error(f"❌ Error configurando cron job de métricas: {e}")
    logger.info(f"⏱️ Cron jobs registrados en segundo plano en {time.perf_counter() - t_start:.2f}s")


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

    try:
        from services.scheduler.post_scheduler import PostScheduler
        scheduler = PostScheduler()
        logger.info("✅ PostScheduler inicializado correctamente")
    except Exception as e:
        logger.error(f"❌ Error al inicializar PostScheduler: {e}")
    log_step("PostScheduler")

    try:
        from services.telegram_service import TelegramService
        await TelegramService().register_webhook(os.getenv("TELEGRAM_WEBHOOK_URL"))
        logger.info("✅ Telegram webhook registrado correctamente")
    except Exception as e:
        logger.error(f"❌ Error al registrar Telegram webhook: {e}")
    log_step("webhook de Telegram")

    # En segundo plano: cada add_job contra el jobstore remoto tarda ~3 s y uvicorn no
    # sirve hasta que termina el arranque (AD-6). Es idempotente (replace_existing=True)
    global _cron_registration_task
    _cron_registration_task = asyncio.create_task(asyncio.to_thread(_register_cron_jobs))
    log_step("arranque listo; cron jobs en segundo plano")

async def shutdown_event():
    """Cierra servicios al apagar la aplicación."""
    logger.info("🛑 Apagando SocialLab API...")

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
            logger.error(redact_secrets(
                f"Excepción no controlada en {scope['method']} {scope['path']}:\n{traceback.format_exc()}"
            ))
            if response_started:
                raise
            response = JSONResponse(
                {"detail": "Error interno del servidor", "code": "INTERNAL_ERROR"},
                status_code=500,
            )
            await response(scope, receive, send)


app.add_middleware(UnhandledErrorMiddleware)

# --- Configuración de CORS ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:5174"],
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
app.include_router(workshop_router)

@app.get("/")
def read_root():
    """Endpoint raíz para verificar que la API está funcionando."""
    return {"status": "ok", "message": "Bienvenido a la API de SocialLab"}
