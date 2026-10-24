import threading
import time
from unittest.mock import AsyncMock, patch

import pytest

from fastapi.testclient import TestClient

from main import app


def test_lifespan_arranca_y_apaga_los_servicios() -> None:
    with patch("main.startup_event", new_callable=AsyncMock) as startup, \
         patch("main.shutdown_event", new_callable=AsyncMock) as shutdown:
        with TestClient(app):
            startup.assert_awaited_once()
            shutdown.assert_not_awaited()
        shutdown.assert_awaited_once()


@pytest.mark.asyncio
async def test_startup_no_espera_al_alta_de_cron_jobs() -> None:
    """El alta de los cron jobs (~30 s contra el jobstore remoto) no retrasa el arranque (AD-6)."""
    import main

    registered = threading.Event()

    def slow_register() -> None:
        time.sleep(0.5)
        registered.set()

    with patch("services.scheduler.post_scheduler.PostScheduler"), \
         patch("services.telegram_service.TelegramService") as telegram, \
         patch("main._register_cron_jobs", side_effect=slow_register):
        telegram.return_value.register_webhook = AsyncMock()

        t0 = time.perf_counter()
        await main.startup_event()
        elapsed = time.perf_counter() - t0

        await main._cron_registration_task

    assert elapsed < 0.2
    assert registered.is_set()
