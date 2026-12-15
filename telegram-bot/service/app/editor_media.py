"""Private, bounded file staging for the local messenger editor."""
from __future__ import annotations

import re
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO, Iterable

from fastapi import HTTPException

MAX_FILES = 10
MAX_VIDEO_BYTES = 48_000_000
MAX_PHOTO_BYTES = 10_000_000
MAX_TOTAL_BYTES = 100_000_000
_FILE_KEY = re.compile(r"[0-9a-f]{64}\.(?:jpg|png|mp4)")


def _file_format(header: bytes) -> tuple[str, str, int]:
    if header.startswith(b"\xff\xd8\xff"):
        return "photo", "jpg", MAX_PHOTO_BYTES
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "photo", "png", MAX_PHOTO_BYTES
    if header[4:8] == b"ftyp":
        return "video", "mp4", MAX_VIDEO_BYTES
    raise HTTPException(422, "Для фото используйте JPG или PNG, для видео — MP4.")


def store(root: Path, chunks: Iterable[bytes], *, source: str = "") -> str:
    root.mkdir(parents=True, exist_ok=True)
    digest = sha256()
    size = 0
    kind = extension = ""
    limit = 0
    temp = None
    try:
        with NamedTemporaryFile(dir=root, suffix=".part", delete=False) as staged:
            temp = Path(staged.name)
            header = bytearray()
            for chunk in chunks:
                if not extension:
                    header.extend(chunk)
                    if len(header) < 16:
                        continue
                    kind, extension, limit = _file_format(header)
                    chunk = bytes(header)
                    header.clear()
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, "Файл слишком большой для пилота.")
                digest.update(chunk)
                staged.write(chunk)
            if not kind:
                raise HTTPException(422, "Не удалось прочитать файл.")
        key = (source or digest.hexdigest()) + "." + extension
        destination = root / key
        if not destination.exists():
            temp.replace(destination)
        return key
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def upload(root: Path, files: list[BinaryIO]) -> list[str]:
    if not 1 <= len(files) <= MAX_FILES:
        raise HTTPException(422, "Загрузите от 1 до 10 файлов.")
    keys = [store(root, iter(lambda: file.read(65536), b"")) for file in files]
    resolve(root, keys)
    return keys


def path_for(root: Path, key: str) -> Path:
    if not _FILE_KEY.fullmatch(key):
        raise HTTPException(404, "Файл не найден.")
    path = root / key
    if not path.is_file():
        raise HTTPException(404, "Файл не найден.")
    return path


def resolve(root: Path, keys: list[str]) -> list[dict]:
    if len(keys) > MAX_FILES:
        raise HTTPException(422, "В галерее может быть до 10 файлов.")
    result = []
    total = 0
    for key in keys:
        path = path_for(root, key)
        total += path.stat().st_size
        if total > MAX_TOTAL_BYTES:
            raise HTTPException(413, "Общий размер файлов превышает лимит пилота.")
        result.append({"key": key, "kind": "video" if path.suffix == ".mp4" else "photo", "path": str(path)})
    return result


def import_telegram(root: Path, telegram, file_id: str) -> str:
    name = sha256(file_id.encode()).hexdigest()
    for extension in ("jpg", "png", "mp4"):
        if (root / f"{name}.{extension}").is_file():
            return f"{name}.{extension}"
    with telegram.download_file(file_id) as chunks:
        return store(root, chunks, source=name)
