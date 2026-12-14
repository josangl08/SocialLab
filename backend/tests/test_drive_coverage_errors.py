# ABOUTME: Un fallo de Drive en el listado real no puede leerse como carpeta vacía.

from unittest.mock import MagicMock, patch

from services.google_drive_connector import GoogleDriveConnector
from services.hermes.workshops import editorial_input_service


def _broken_connector() -> GoogleDriveConnector:
    connector = GoogleDriveConnector.__new__(GoogleDriveConnector)
    connector.service = MagicMock()
    connector.service.files.side_effect = RuntimeError("token caducado")
    return connector


def test_drive_failure_is_unavailable_not_empty() -> None:
    account = {"id": 7, "user_id": "u1", "drive_folder_id": "folder"}
    with patch(
        "services.google_drive_connector.get_drive_connector",
        return_value=_broken_connector(),
    ):
        assert editorial_input_service._drive_free_media(MagicMock(), account) is None


def test_list_files_keeps_returning_empty_for_other_callers() -> None:
    assert _broken_connector().list_files(folder_id="folder") == []
