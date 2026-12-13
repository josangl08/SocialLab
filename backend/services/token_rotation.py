"""
Recifrado de los tokens guardados con la clave principal (rotación de claves).

Uso: python -m services.token_rotation [--check]

Con TOKENS_ENCRYPTION_KEY_PREVIOUS configurada, reescribe los tokens cifrados con la clave
anterior. Es idempotente y nunca imprime valores. `--check` no escribe y sale con código 1
si queda algo por rotar; en ambos modos sale con 1 si algún valor no se puede descifrar.
"""

import argparse
import sys
from typing import Dict, Tuple

from supabase import Client

from database import supabase_client
from utils.encryption import (
    EncryptionKeyMissing,
    TokenDecryptionError,
    decrypt_token,
    needs_rotation,
    rotate_token,
)

TOKEN_COLUMNS: Tuple[Tuple[str, str], ...] = (
    ("instagram_accounts", "long_lived_access_token"),
    ("drive_tokens", "access_token"),
    ("drive_tokens", "refresh_token"),
)


def rotate_all(client: Client, check: bool) -> Dict[str, Dict[str, int]]:
    """Recifra los tokens pendientes y devuelve los contadores por `tabla.columna`.

    Con `check=True` no escribe: `rotated` cuenta los valores que quedan por rotar.
    """
    result: Dict[str, Dict[str, int]] = {}
    for table, column in TOKEN_COLUMNS:
        counts = {"rotated": 0, "already_current": 0, "undecryptable": 0}
        result[f"{table}.{column}"] = counts

        for row in client.table(table).select(column).execute().data or []:
            value = row.get(column)
            if not value:
                continue

            if needs_rotation(value):
                if check:
                    counts["rotated"] += 1
                    continue
                # Condicionada al valor leído: si otro proceso renovó el token, no se pisa.
                # El ciphertext lleva un IV aleatorio, así que identifica la fila.
                updated = (
                    client.table(table)
                    .update({column: rotate_token(value)})
                    .eq(column, value)
                    .execute()
                )
                if updated.data:
                    counts["rotated"] += 1
                continue

            try:
                decrypt_token(value)
                counts["already_current"] += 1
            except TokenDecryptionError:
                counts["undecryptable"] += 1

    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Recifra los tokens guardados con la clave principal."
    )
    parser.add_argument(
        "--check", action="store_true", help="no escribe; falla si queda algo pendiente"
    )
    check = parser.parse_args().check

    try:
        result = rotate_all(supabase_client.get_supabase_admin_client(), check=check)
    except EncryptionKeyMissing as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    rotated_label = "pending" if check else "rotated"
    for name, counts in result.items():
        print(
            f"{name}: {rotated_label}={counts['rotated']} "
            f"already_current={counts['already_current']} "
            f"undecryptable={counts['undecryptable']}"
        )

    failed = any(c["undecryptable"] or (check and c["rotated"]) for c in result.values())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
