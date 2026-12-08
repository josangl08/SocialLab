"""
Supabase Client Module
Cliente Supabase centralizado para toda la aplicación.
"""

import os
import threading
import time
from pathlib import Path
from typing import Callable, Any
from supabase import create_client, Client, ClientOptions
from dotenv import load_dotenv
import logging

logger = logging.getLogger(__name__)

from config import SUPABASE_URL, SUPABASE_KEY, SUPABASE_SERVICE_ROLE_KEY

# Override global (los tests instalan aquí sus dobles); en ejecución normal es None
_supabase_client: Client = None
_supabase_admin_client: Client = None

# Un cliente por hilo: la conexión httpx de un cliente compartido entre hilos falla con
# "ReadError [Errno 35] Resource temporarily unavailable" bajo concurrencia (polling de
# rutas `def` en el threadpool + tareas en background + jobs de APScheduler)
_thread_local = threading.local()


def get_supabase_client() -> Client:
    """
    Obtiene el cliente Supabase (anon key) del hilo actual.
    Usar para operaciones del frontend/usuario.

    Returns:
        Cliente Supabase configurado con anon key
    """
    if _supabase_client is not None:
        return _supabase_client

    client = getattr(_thread_local, "client", None)
    if client is None:
        # Configurar timeouts más largos y mejor manejo de conexiones
        options = ClientOptions(
            postgrest_client_timeout=30,  # 30 segundos para queries
            storage_client_timeout=30
        )
        client = create_client(
            SUPABASE_URL,
            SUPABASE_KEY,
            options=options
        )
        _thread_local.client = client

    return client


def get_supabase_admin_client() -> Client:
    """
    Obtiene el cliente Supabase (service_role key) del hilo actual.
    Usar SOLO para operaciones administrativas que necesitan bypass RLS.

    IMPORTANTE: Esta key bypasea todas las políticas de seguridad.
    No usar en endpoints públicos.

    Returns:
        Cliente Supabase configurado con service_role key
    """
    if _supabase_admin_client is not None:
        return _supabase_admin_client

    if not SUPABASE_SERVICE_ROLE_KEY:
        raise Exception(
            "Error: SUPABASE_SERVICE_ROLE_KEY no está configurada. "
            "Necesaria para operaciones administrativas."
        )

    client = getattr(_thread_local, "admin_client", None)
    if client is None:
        # Configurar timeouts más largos
        options = ClientOptions(
            postgrest_client_timeout=30,
            storage_client_timeout=30
        )
        client = create_client(
            SUPABASE_URL,
            SUPABASE_SERVICE_ROLE_KEY,
            options=options
        )
        _thread_local.admin_client = client

    return client


class ThreadLocalClient:
    """Referencia a nivel de módulo (`admin_supabase = ThreadLocalClient(...)`) que resuelve
    el cliente del hilo actual en cada uso, en vez de capturar al importar una instancia
    que acabarían compartiendo todos los hilos."""

    def __init__(self, getter: Callable[[], Client]) -> None:
        self._getter = getter

    def __getattr__(self, name: str) -> Any:
        return getattr(self._getter(), name)


def retry_on_network_error(func: Callable, max_retries: int = 3, initial_delay: float = 1.0) -> Any:
    """
    Reintenta una función en caso de errores de red transitorios.

    Args:
        func: Función a ejecutar
        max_retries: Número máximo de reintentos (default: 3)
        initial_delay: Delay inicial en segundos (default: 1.0)

    Returns:
        Resultado de la función

    Raises:
        La última excepción si todos los reintentos fallan
    """
    last_exception = None

    for attempt in range(max_retries):
        try:
            return func()
        except Exception as e:
            last_exception = e
            error_msg = str(e).lower()

            # Solo reintentar en errores de red transitorios
            if any(keyword in error_msg for keyword in [
                'temporarily unavailable',
                'connection reset',
                'connection refused',
                'timeout',
                'timed out'
            ]):
                if attempt < max_retries - 1:
                    delay = initial_delay * (2 ** attempt)  # Exponential backoff
                    logger.warning(
                        f"⚠️  Error de red (intento {attempt + 1}/{max_retries}), "
                        f"reintentando en {delay}s: {str(e)[:100]}"
                    )
                    time.sleep(delay)
                    continue

            # Si no es un error de red o es el último intento, lanzar
            raise

    # Si llegamos aquí, todos los reintentos fallaron
    raise last_exception
