from unittest.mock import patch, MagicMock, AsyncMock

from main import run_monthly_strategy_for_all_accounts
from services.hermes.monthly_strategy import MonthlyStrategyResult


def test_run_monthly_strategy_for_all_accounts_skips_outside_window():
    """Más de 2 días para fin de mes: no debe tocar ninguna cuenta."""
    with (
        patch("main._days_until_month_end", return_value=5),
        patch("services.hermes.monthly_strategy.run_monthly_strategy_session") as mock_run,
    ):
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
            m.select.return_value.eq.return_value.execute.return_value = MagicMock(
                data=[campaign_row]
            )
        return m

    mock_supabase = MagicMock()
    mock_supabase.table.side_effect = table_side_effect

    mock_telegram = MagicMock()
    mock_telegram.send_campaign_approval_card = AsyncMock()

    with (
        patch("main._days_until_month_end", return_value=1),
        patch("main.admin_supabase", mock_supabase),
        patch(
            "services.hermes.monthly_strategy.run_monthly_strategy_session",
            side_effect=fake_run_session,
        ),
        patch("services.telegram_service.TelegramService", return_value=mock_telegram),
    ):
        # No exception should propagate out of the cron job despite account 2 failing.
        run_monthly_strategy_for_all_accounts()

    # Card sent only for the account whose session actually created a campaign.
    mock_telegram.send_campaign_approval_card.assert_awaited_once_with("111", campaign_row)
