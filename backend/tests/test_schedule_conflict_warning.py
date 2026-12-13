"""Aviso de contradicción entre la configuración manual de la cuenta y el plan (spec del smoke 2026-11-14).

`schedule_conflict_warning(account, pieces) -> Optional[str]` (services/hermes/prompts.py):
con `scheduling_mode == 'fixed'` y menos días preferidos que piezas, devuelve un aviso en español;
la configuración manual prevalece (no cambia el plan). Sin conflicto devuelve None.
"""

import pytest

from services.hermes.prompts import schedule_conflict_warning


def test_fijo_con_un_dia_y_dos_piezas_avisa():
    msg = schedule_conflict_warning({"scheduling_mode": "fixed", "preferred_days": ["Thursday"]}, 2)
    assert msg and "Jueves" in msg and "2" in msg


@pytest.mark.parametrize(
    "account,pieces",
    [
        ({"scheduling_mode": "fixed", "preferred_days": ["Tuesday", "Thursday"]}, 2),
        ({"scheduling_mode": "flexible", "preferred_days": ["Thursday"]}, 2),
        ({"scheduling_mode": "fixed", "preferred_days": []}, 3),
        ({"scheduling_mode": "fixed", "preferred_days": ["Thursday"]}, 1),
    ],
)
def test_sin_conflicto_no_avisa(account, pieces):
    assert schedule_conflict_warning(account, pieces) is None
