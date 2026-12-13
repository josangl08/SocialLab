"""La guarda de red de conftest (AD-1) bloquea hosts externos y el doble estricto (AD-2) bloquea Supabase."""

import socket

import pytest

from database.supabase_client import get_supabase_admin_client, get_supabase_client


def test_external_connection_fails_naming_the_host():
    with pytest.raises(
        RuntimeError, match=r"Test sin aislar: intentó conectar con example\.com:443"
    ):
        socket.create_connection(("example.com", 443), timeout=1)


def test_external_ip_connection_fails_naming_the_host():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        with pytest.raises(
            RuntimeError, match=r"Test sin aislar: intentó conectar con 93\.184\.216\.34:80"
        ):
            sock.connect(("93.184.216.34", 80))


def test_local_connection_is_allowed():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with socket.create_connection(server.getsockname(), timeout=1):
            pass


@pytest.mark.parametrize("get_client", [get_supabase_client, get_supabase_admin_client])
def test_unpatched_supabase_client_fails_explicitly(get_client):
    with pytest.raises(RuntimeError, match="Supabase sin parchear"):
        get_client().table("posts").select("*").execute()
