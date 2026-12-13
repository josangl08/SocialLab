"""Clientes Supabase por hilo: un cliente compartido entre hilos falla bajo concurrencia."""

import asyncio
import importlib
import threading
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest

import database.supabase_client as supabase_client


@pytest.fixture
def no_override(monkeypatch: pytest.MonkeyPatch) -> None:
    # conftest instala dobles globales; aquí se prueba el camino real (sin override)
    monkeypatch.setattr(supabase_client, "_supabase_client", None)
    monkeypatch.setattr(supabase_client, "_supabase_admin_client", None)
    monkeypatch.setattr(supabase_client, "_thread_local", threading.local())


def _clients_from_two_threads(getter: Any) -> List[Any]:
    clients: List[Any] = []
    threads = [threading.Thread(target=lambda: clients.append(getter())) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return clients


@pytest.mark.parametrize("getter_name", ["get_supabase_client", "get_supabase_admin_client"])
def test_each_thread_gets_its_own_client_and_reuses_it(no_override: None, getter_name: str) -> None:
    getter = getattr(supabase_client, getter_name)
    with patch.object(
        supabase_client, "create_client", side_effect=lambda *a, **k: object()
    ) as create:
        same_thread = (getter(), getter())
        other_threads = _clients_from_two_threads(getter)

    assert same_thread[0] is same_thread[1]
    assert len({id(c) for c in [same_thread[0], *other_threads]}) == 3
    assert create.call_count == 3


def test_global_override_wins_in_every_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    double = object()
    monkeypatch.setattr(supabase_client, "_supabase_admin_client", double)

    clients = _clients_from_two_threads(supabase_client.get_supabase_admin_client)

    assert clients == [double, double]


MODULE_CLIENTS = [
    ("main", "supabase"),
    ("main", "admin_supabase"),
    ("database", "supabase"),
    ("auth.dependencies", "supabase"),
    ("routes.auth_routes", "supabase"),
    ("routes.agent_routes", "admin_supabase"),
    ("routes.instagram_routes", "supabase"),
    ("routes.instagram_routes", "admin_supabase"),
    ("routes.posts_routes", "admin_supabase"),
    ("routes.telegram_routes", "supabase"),
    ("routes.telegram_routes", "admin_supabase"),
    ("routes.workshop_routes", "admin_supabase"),
]


@pytest.mark.parametrize("module_name,attr", MODULE_CLIENTS)
def test_module_level_clients_resolve_per_thread(module_name: str, attr: str) -> None:
    # Una instancia capturada al importar se compartiría entre todos los hilos
    module = importlib.import_module(module_name)
    assert isinstance(getattr(module, attr), supabase_client.ThreadLocalClient)


def test_thread_local_client_resolves_the_current_thread_client_on_each_use() -> None:
    per_thread: Dict[int, MagicMock] = {}

    def getter() -> MagicMock:
        return per_thread.setdefault(threading.get_ident(), MagicMock())

    proxy = supabase_client.ThreadLocalClient(getter)
    tables: List[Any] = []
    threads = [threading.Thread(target=lambda: tables.append(proxy.table)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert proxy.table is per_thread[threading.get_ident()].table
    assert len(per_thread) == 3
    assert {id(t) for t in tables} == {
        id(c.table) for i, c in per_thread.items() if i != threading.get_ident()
    }


def test_token_validation_resolves_the_client_in_the_worker_thread() -> None:
    # supabase.auth evaluado en el hilo del event loop usaría su cliente desde el hilo de to_thread
    import auth.dependencies as deps

    resolved_in: List[int] = []

    def getter() -> MagicMock:
        resolved_in.append(threading.get_ident())
        client = MagicMock()
        client.auth.get_user.return_value = SimpleNamespace(user=None)
        return client

    with patch.object(deps, "supabase", supabase_client.ThreadLocalClient(getter)):
        assert asyncio.run(deps._user_from_token("token-sin-cache")) is None

    assert resolved_in and threading.get_ident() not in resolved_in
