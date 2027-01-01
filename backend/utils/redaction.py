"""
Oculta secretos que viajan en query strings (tokens de Meta, JWT de SocialLab, códigos OAuth)
antes de que lleguen a los logs o a las respuestas de error. requests incluye la URL completa
en sus excepciones, así que `str(e)` de una llamada a la Graph API lleva el access_token.
"""

import logging
import re
import traceback

_SECRET_PARAMS = re.compile(
    r"(?<![\w])(access_token|input_token|fb_exchange_token|client_secret|token|code)=[^&\s'\"]+"
)
_TELEGRAM_BOT_TOKEN = re.compile(r"bot\d+:[\w-]+")


def redact_secrets(text: str) -> str:
    """'...?access_token=IGAA...&limit=5' → '...?access_token=***&limit=5'."""
    masked = _SECRET_PARAMS.sub(r"\1=***", text)
    return _TELEGRAM_BOT_TOKEN.sub("bot***", masked)


def _redact_arg(arg: object) -> object:
    if isinstance(arg, str):
        return redact_secrets(arg)
    if arg is None or isinstance(arg, (int, float, bool)):
        return arg
    return redact_secrets(str(arg))


class RedactSecretsFilter(logging.Filter):
    """Redacta mensaje, argumentos y exc_info sin aplanarlos (el formatter de acceso de uvicorn usa args)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_redact_arg(a) for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: _redact_arg(v) for k, v in record.args.items()}
        if record.exc_text:
            record.exc_text = redact_secrets(record.exc_text)
        elif record.exc_info:
            formatted = "".join(traceback.format_exception(*record.exc_info)).rstrip("\n")
            record.exc_text = redact_secrets(formatted)
        return True


def install_log_redaction() -> None:
    """Añade el filtro a los handlers raíz y de uvicorn (los logs de otros módulos propagan a raíz)."""
    redaction_filter = RedactSecretsFilter()
    for name in (None, "uvicorn", "uvicorn.access", "uvicorn.error"):
        for handler in logging.getLogger(name).handlers:
            handler.addFilter(redaction_filter)


def install_record_redaction() -> None:
    """Redacta cada registro al crearse, haya o no handlers con filtro (scripts, MCP, `lastResort`).
    Solo toca los que llevan un secreto o una traza, para no alterar los `args` del resto."""
    previous = logging.getLogRecordFactory()
    if getattr(previous, "_redacts_secrets", False):
        return
    redaction_filter = RedactSecretsFilter()

    def factory(*args, **kwargs) -> logging.LogRecord:
        record = previous(*args, **kwargs)
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - formato mal hecho: que lo reporte logging al emitir
            message = str(record.msg)
        if record.exc_info or redact_secrets(message) != message:
            redaction_filter.filter(record)
        return record

    factory._redacts_secrets = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(factory)
