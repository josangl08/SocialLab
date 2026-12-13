"""
Ejecuta una sola vez una operación por clave y repite su resultado a las peticiones duplicadas.

Caso de uso: los callbacks OAuth. El navegador puede repetir la navegación con el mismo `code`
(Safari lo hace) y el proveedor solo deja canjearlo una vez; sin esto, la segunda petición
falla con «código ya usado» aunque la primera haya conectado la cuenta. Vale con un único
proceso (el backend corre con 1 worker); la clave se guarda como hash, nunca el código.
"""

import hashlib
import threading
import time
from typing import Any, Callable, Dict, Optional, TypeVar

T = TypeVar("T")


class _Entry:
    def __init__(self, created_at: float) -> None:
        self.created_at = created_at
        self.done = threading.Event()
        self.result: Any = None
        self.error: Optional[BaseException] = None


class SingleFlight:
    def __init__(
        self,
        ttl_seconds: float = 300,
        wait_seconds: float = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._wait = wait_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: Dict[str, _Entry] = {}

    def run(self, key: str, fn: Callable[[], T]) -> T:
        digest = hashlib.sha256(key.encode()).hexdigest()
        now = self._clock()
        with self._lock:
            self._entries = {
                k: e for k, e in self._entries.items() if now - e.created_at <= self._ttl
            }
            entry = self._entries.get(digest)
            owner = entry is None
            if owner:
                entry = self._entries[digest] = _Entry(now)

        if owner:
            try:
                entry.result = fn()
            except BaseException as e:
                entry.error = e
            finally:
                entry.done.set()
        elif not entry.done.wait(self._wait):
            raise TimeoutError("La operación original sigue en curso")

        if entry.error is not None:
            raise entry.error
        return entry.result

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
