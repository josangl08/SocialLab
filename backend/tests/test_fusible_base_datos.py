"""
Tests del fusible de base de datos y de la configuración de cobertura.

Cubren:
- openspec/changes/cierre-reutilizable/specs/dobles-supabase/spec.md
- openspec/changes/cierre-reutilizable/specs/ci-guardias/spec.md
  («Cobertura medida solo donde se exige»)

Seguridad (D1):
- Ningún test lanza `-m integration` ni abre conexiones de red o base de datos.
- Todos los subprocesos sustituyen `dotenv.load_dotenv` antes de importar
  `tests.conftest` o `config` para no leer `backend/.env`.
- Solo se usan URLs centinela hacia `127.0.0.1:1` (puerto cerrado) y el
  subproceso imprime únicamente etiquetas, nunca valores.
"""

from __future__ import annotations

import configparser
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
PYTEST_INI = BACKEND_DIR / "pytest.ini"
BACKEND_CI_YML = REPO_ROOT / ".github" / "workflows" / "backend-ci.yml"

CENTINELA_URL = "postgresql://centinela:centinela@127.0.0.1:1/centinela"
PERMITIDA_URL = "postgresql://pruebas:pruebas@127.0.0.1:1/pruebas"

_SONDA_SUBPROCESO = """
import io
import json
import os
import sys

import dotenv

dotenv_texto = json.loads(sys.argv[1])
centinela = sys.argv[2]
permitida = sys.argv[3]
recargar_despues = sys.argv[4] == "1"

_real_load_dotenv = dotenv.load_dotenv

if dotenv_texto is None:
    def _fake_load_dotenv(*args, **kwargs):
        return False
else:
    def _fake_load_dotenv(*args, **kwargs):
        kwargs.pop("dotenv_path", None)
        kwargs["stream"] = io.StringIO(dotenv_texto)
        return _real_load_dotenv(*args, **kwargs)

dotenv.load_dotenv = _fake_load_dotenv

import tests.conftest  # noqa: E402, F401
import config  # noqa: E402, F401

if recargar_despues:
    dotenv.load_dotenv()

valor = os.environ.get("DATABASE_URL")
if not valor:
    etiqueta = "vacia"
elif valor == centinela:
    etiqueta = "centinela"
elif valor == permitida:
    etiqueta = "permitida"
else:
    etiqueta = "otra"

print(etiqueta)
"""


def _ejecutar_sonda(
    *,
    env_database_url: str | None = None,
    env_test_database_url: str | None = None,
    dotenv_texto: str | None = None,
    recargar_despues: bool = False,
) -> str:
    """Importa `tests.conftest` y `config` en un subproceso aislado y devuelve la etiqueta."""
    env = dict(os.environ)
    env.pop("DATABASE_URL", None)
    env.pop("TEST_DATABASE_URL", None)

    if env_database_url is not None:
        env["DATABASE_URL"] = env_database_url
    if env_test_database_url is not None:
        env["TEST_DATABASE_URL"] = env_test_database_url

    import json

    resultado = subprocess.run(
        [
            sys.executable,
            "-c",
            _SONDA_SUBPROCESO,
            json.dumps(dotenv_texto),
            CENTINELA_URL,
            PERMITIDA_URL,
            "1" if recargar_despues else "0",
        ],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert resultado.returncode == 0, (
        f"El subproceso falló con código {resultado.returncode}: {resultado.stderr}"
    )
    etiqueta = resultado.stdout.strip().splitlines()[-1]
    assert etiqueta in {"vacia", "centinela", "permitida", "otra"}, (
        f"Etiqueta inesperada del subproceso: {etiqueta!r}"
    )
    return etiqueta


# ---------------------------------------------------------------------------
# Fusible de base de datos (specs/dobles-supabase/spec.md)
# ---------------------------------------------------------------------------


def test_database_url_en_entorno_queda_vacia() -> None:
    """Scenario: Base configurada en el entorno."""
    etiqueta = _ejecutar_sonda(env_database_url=CENTINELA_URL)
    assert etiqueta == "vacia"


def test_database_url_en_dotenv_queda_vacia_tras_importar_config() -> None:
    """Scenario: Base configurada en el fichero local."""
    etiqueta = _ejecutar_sonda(dotenv_texto=f"DATABASE_URL={CENTINELA_URL}\n")
    assert etiqueta == "vacia"


def test_database_url_en_entorno_y_dotenv_no_se_recarga_tras_importar() -> None:
    """Asigna cadena vacía (no borra) para que llamadas posteriores a load_dotenv no la recarguen."""
    etiqueta = _ejecutar_sonda(
        env_database_url=CENTINELA_URL,
        dotenv_texto=f"DATABASE_URL={CENTINELA_URL}\n",
        recargar_despues=True,
    )
    assert etiqueta == "vacia"


def test_test_database_url_en_entorno_se_usa_en_lugar_de_database_url() -> None:
    """Scenario: Base de pruebas indicada al lanzar (prevalece sobre DATABASE_URL y .env)."""
    etiqueta = _ejecutar_sonda(
        env_database_url=CENTINELA_URL,
        env_test_database_url=PERMITIDA_URL,
        dotenv_texto=f"DATABASE_URL={CENTINELA_URL}\n",
    )
    assert etiqueta == "permitida"


def test_test_database_url_sin_database_url_previa_se_propaga() -> None:
    """Scenario: Base de pruebas indicada al lanzar sin DATABASE_URL en el entorno."""
    etiqueta = _ejecutar_sonda(env_test_database_url=PERMITIDA_URL)
    assert etiqueta == "permitida"


def test_test_database_url_vacia_en_entorno_no_otorga_permiso() -> None:
    """TEST_DATABASE_URL vacía en el entorno equivale a no indicar base de pruebas."""
    etiqueta = _ejecutar_sonda(
        env_database_url=CENTINELA_URL,
        env_test_database_url="",
        dotenv_texto=f"DATABASE_URL={CENTINELA_URL}\n",
    )
    assert etiqueta == "vacia"


def test_test_database_url_solo_en_dotenv_no_otorga_permiso() -> None:
    """Scenario: Base de pruebas escrita en el fichero local."""
    etiqueta = _ejecutar_sonda(dotenv_texto=f"TEST_DATABASE_URL={PERMITIDA_URL}\n")
    assert etiqueta == "vacia"


def test_test_database_url_y_database_url_en_dotenv_sigue_vacia() -> None:
    """Scenario: Base de pruebas escrita en el fichero local junto con DATABASE_URL."""
    etiqueta = _ejecutar_sonda(
        dotenv_texto=f"DATABASE_URL={CENTINELA_URL}\nTEST_DATABASE_URL={PERMITIDA_URL}\n"
    )
    assert etiqueta == "vacia"


# ---------------------------------------------------------------------------
# Cobertura medida solo donde se exige (specs/ci-guardias/spec.md)
# ---------------------------------------------------------------------------


def test_pytest_ini_no_configura_cobertura_por_defecto() -> None:
    """pytest.ini no debe activar --cov* ni --cov-fail-under por defecto, y conserva -m not integration."""
    parser = configparser.ConfigParser()
    parser.read(PYTEST_INI, encoding="utf-8")
    addopts = parser.get("pytest", "addopts", fallback="")
    tokens = shlex.split(addopts, comments=True)

    opciones_cov = [token for token in tokens if token.startswith("--cov")]
    assert opciones_cov == [], f"pytest.ini aún configura cobertura por defecto: {opciones_cov}"
    assert "not integration" in tokens


def test_fichero_suelto_sin_opciones_no_mide_cobertura_ni_falla_por_minimo(
    tmp_path: Path,
) -> None:
    """Scenario: Un fichero de tests suelto lanzado sin opciones no mide cobertura ni falla por mínimo."""
    shutil.copy2(PYTEST_INI, tmp_path / "pytest.ini")
    (tmp_path / "modulo_sin_cubrir.py").write_text(
        "\n".join(f"def fn_{i}() -> int:\n    return {i}\n" for i in range(15)),
        encoding="utf-8",
    )
    test_suelto = tmp_path / "test_suelto.py"
    test_suelto.write_text(
        "def test_trivial() -> None:\n    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )

    env = dict(os.environ)
    env["DATABASE_URL"] = ""
    env.pop("TEST_DATABASE_URL", None)

    resultado = subprocess.run(
        [sys.executable, "-m", "pytest", "test_suelto.py"],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    salida = resultado.stdout + "\n" + resultado.stderr

    assert resultado.returncode == 0, f"Un test suelto no debería fallar sin opciones:\n{salida}"
    assert "Required test coverage" not in salida
    assert not (tmp_path / ".coverage").exists()
    assert not (tmp_path / "coverage.xml").exists()
    assert not (tmp_path / "htmlcov").exists()


def test_backend_ci_exige_cobertura_minima_80() -> None:
    """La CI del backend pide cobertura explícitamente con el mínimo del 80 %."""
    contenido = BACKEND_CI_YML.read_text(encoding="utf-8")
    assert "--cov=." in contenido
    assert "--cov-fail-under=80" in contenido
