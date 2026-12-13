"""Normalización única de los colaboradores de un post (usernames de Instagram)."""

import re
from typing import List

MAX_COLLABORATORS = 3
_USERNAME = re.compile(r"^[a-z0-9._]{1,30}$")


def normalize_collaborators(raw: List[str]) -> List[str]:
    """Quita `@`, pasa a minúsculas, valida y deduplica conservando el orden.

    Raises:
        ValueError: username no válido o más de MAX_COLLABORATORS cuentas distintas.
    """
    result: List[str] = []
    for item in raw:
        name = str(item).strip().lstrip("@").lower()
        if not _USERNAME.match(name):
            raise ValueError(f"Username de colaborador no válido: {item!r}")
        if name not in result:
            result.append(name)
    if len(result) > MAX_COLLABORATORS:
        raise ValueError(f"Máximo {MAX_COLLABORATORS} colaboradores por publicación")
    return result
