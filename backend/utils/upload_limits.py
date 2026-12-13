"""Límites de tamaño para subidas de medios sin cargar payloads excesivos en RAM."""

from typing import Optional

from fastapi import HTTPException, UploadFile

# MB decimal, como los muestran Finder y el Explorador de Windows
MB = 1_000_000
VIDEO_MAX_BYTES = 150 * MB
IMAGE_MAX_BYTES = 20 * MB
_CHUNK_BYTES = MB


def max_upload_bytes(content_type: Optional[str]) -> int:
    """Devuelve 150 MB para vídeo declarado (`video/*`) y 20 MB en el resto."""
    if (content_type or "").strip().lower().startswith("video/"):
        return VIDEO_MAX_BYTES
    return IMAGE_MAX_BYTES


def _too_large_error(max_bytes: int) -> HTTPException:
    limit_mb = max_bytes // MB
    return HTTPException(
        status_code=413,
        detail=f"El archivo supera el tamaño máximo permitido ({limit_mb} MB).",
    )


def ensure_upload_size(file: UploadFile, max_bytes: int) -> None:
    """Lanza 413 si Starlette ya conoce `file.size` y supera `max_bytes`."""
    if file.size is not None and file.size > max_bytes:
        raise _too_large_error(max_bytes)


def read_upload_bounded_sync(file: UploadFile, max_bytes: int) -> bytes:
    """Lee un `UploadFile` de forma síncrona sin superar `max_bytes` (+1 byte de corte)."""
    ensure_upload_size(file, max_bytes)
    if file.size is not None:
        return file.file.read()
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = file.file.read(min(_CHUNK_BYTES, max_bytes + 1 - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if total > max_bytes:
            raise _too_large_error(max_bytes)
    return b"".join(chunks)


async def read_upload_bounded(file: UploadFile, max_bytes: int) -> bytes:
    """Lee un `UploadFile` de forma asíncrona sin superar `max_bytes` (+1 byte de corte)."""
    ensure_upload_size(file, max_bytes)
    if file.size is not None:
        return await file.read()
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(min(_CHUNK_BYTES, max_bytes + 1 - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if total > max_bytes:
            raise _too_large_error(max_bytes)
    return b"".join(chunks)
