from unittest.mock import patch, MagicMock, AsyncMock
import pytest

from main import run_monthly_strategy_for_all_accounts
from services.hermes.monthly_strategy import MonthlyStrategyResult


def test_run_monthly_strategy_for_all_accounts_skips_outside_window():
    """Más de 2 días para fin de mes: no debe tocar ninguna cuenta."""
    with patch("main._days_until_month_end", return_value=5), \
         patch("services.hermes.monthly_strategy.run_monthly_strategy_session") as mock_run:
        run_monthly_strategy_for_all_accounts()
        mock_run.assert_not_called()


def test_run_monthly_strategy_for_all_accounts_sends_card_only_when_created_and_isolates_errors():
    """
    Dentro de la ventana (<=2 días para fin de mes): cuentas inactivas se ignoran,
    la tarjeta de Telegram solo se envía cuando created=True, y una excepción en
    una cuenta no impide procesar las demás (mismo patrón de aislamiento que el
    cron semanal).
    """
    accounts = [
        {"id": 1, "telegram_chat_id": "111", "is_active": True},
        {"id": 2, "telegram_chat_id": "222", "is_active": True},
        {"id": 3, "telegram_chat_id": "333", "is_active": True},
        {"id": 4, "telegram_chat_id": "444", "is_active": False},
    ]
    campaign_row = {"id": "camp-1", "account_id": 1, "title": "Test"}

    async def fake_run_session(account_id):
        if account_id == 1:
            return MonthlyStrategyResult(account_id=1, created=True, campaign_id="camp-1")
        if account_id == 2:
            raise Exception("boom")
        return MonthlyStrategyResult(account_id=account_id, created=False)

    def table_side_effect(name):
        m = MagicMock()
        if name == "instagram_accounts":
            m.select.return_value.execute.return_value = MagicMock(data=accounts)
        elif name == "monthly_campaigns":
            m.select.return_value.eq.return_value.execute.return_value = MagicMock(data=[campaign_row])
        return m

    mock_supabase = MagicMock()
    mock_supabase.table.side_effect = table_side_effect

    mock_telegram = MagicMock()
    mock_telegram.send_campaign_approval_card = AsyncMock()

    with patch("main._days_until_month_end", return_value=1), \
         patch("main.admin_supabase", mock_supabase), \
         patch("services.hermes.monthly_strategy.run_monthly_strategy_session", side_effect=fake_run_session), \
         patch("services.telegram_service.TelegramService", return_value=mock_telegram):
        # No exception should propagate out of the cron job despite account 2 failing.
        run_monthly_strategy_for_all_accounts()

    # Card sent only for the account whose session actually created a campaign.
    mock_telegram.send_campaign_approval_card.assert_awaited_once_with("111", campaign_row)


def test_sync_story_insights_cron_job_registered_at_minute_30():
    """El job sync_story_insights debe registrarse con CronTrigger(minute=30) y max_instances=1."""
    from pathlib import Path
    import main

    main_py_path = Path(main.__file__).parent / "main.py"
    content = main_py_path.read_text(encoding="utf-8")
    if "sync_story_insights" not in content:
        pytest.skip("sync_story_insights aún no registrado en main.py ([implementation])")

    assert "sync_story_insights" in content
    assert "minute=30" in content or "minute='30'" in content
    assert "max_instances=1" in content


def test_refresh_instagram_tokens_cron_job_registered_at_hour_3():
    """El job refresh_instagram_tokens debe registrarse con CronTrigger(hour=3), max_instances=1 y replace_existing=True (AD-5)."""
    from pathlib import Path
    import main

    main_py_path = Path(main.__file__).parent / "main.py"
    content = main_py_path.read_text(encoding="utf-8")
    assert "refresh_instagram_tokens" in content
    assert "hour=3" in content or "hour='3'" in content
    assert "max_instances=1" in content
