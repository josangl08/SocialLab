"""Tests para credenciales de Google Drive OAuth solo por entorno e higiene Docker."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


def test_build_flow_ignores_credentials_json_when_env_vars_missing(tmp_path, monkeypatch):
    import services.drive_oauth_service as drive_mod

    creds_file = tmp_path / "credentials.json"
    creds_file.write_text(
        json.dumps(
            {
                "web": {
                    "client_id": "file-client-id",
                    "client_secret": "file-client-secret",
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    monkeypatch.setattr(drive_mod, "GOOGLE_CLIENT_ID", "", raising=False)
    monkeypatch.setattr(drive_mod, "GOOGLE_CLIENT_SECRET", "", raising=False)

    svc = drive_mod.DriveOAuthService()
    with patch.object(drive_mod.Flow, "from_client_secrets_file") as from_file:
        with pytest.raises(ValueError, match="(?i)client credentials not configured"):
            svc.build_flow()
        from_file.assert_not_called()


def test_build_flow_succeeds_when_env_credentials_configured(monkeypatch):
    import services.drive_oauth_service as drive_mod

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "env-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "env-client-secret")
    monkeypatch.setattr(drive_mod, "GOOGLE_CLIENT_ID", "env-client-id", raising=False)
    monkeypatch.setattr(drive_mod, "GOOGLE_CLIENT_SECRET", "env-client-secret", raising=False)

    fake_flow = MagicMock()
    svc = drive_mod.DriveOAuthService()
    with (
        patch.object(drive_mod.Flow, "from_client_config", return_value=fake_flow) as from_cfg,
        patch.object(drive_mod.Flow, "from_client_secrets_file") as from_file,
    ):
        flow = svc.build_flow()

    assert flow is fake_flow
    from_cfg.assert_called_once()
    from_file.assert_not_called()


def test_dockerignore_excludes_credential_and_pickle_files():
    dockerignore_path = Path(__file__).resolve().parents[1] / ".dockerignore"
    assert dockerignore_path.exists()

    lines = {
        line.strip()
        for line in dockerignore_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for pattern in ("credentials.json", "*.pickle", "client_secret*.json"):
        assert pattern in lines, f"Falta {pattern} en backend/.dockerignore"
