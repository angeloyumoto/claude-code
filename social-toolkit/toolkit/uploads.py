"""Video and audio files the user uploads from their computer, kept in the app's temp folder until used."""

from __future__ import annotations

import os
import re
import shutil
import uuid
from pathlib import Path

from . import settings

MAX_BYTES = 20 * 1024 ** 3  # 20 GB
_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# Names Windows keeps for devices (Microsoft's "Naming Files, Paths, and Namespaces", and Python's ntpath.isreserved):
# also with the superscript digits ¹ ² ³, and the console's CONIN$ and CONOUT$
_RESERVED = {"con", "prn", "aux", "nul", "conin$", "conout$",
             *(f"{port}{n}" for port in ("com", "lpt") for n in "0123456789¹²³")}


def upload_root() -> Path:
    return settings.TEMP_DIR / "uploads"


def safe_name(name: str, fallback: str = "video") -> str:
    """A file name that is valid on Windows, Mac and Linux (keeps the extension)."""
    name = os.path.basename((name or "").replace("\\", "/"))
    name = _BAD_CHARS.sub("_", name).strip(" .")
    stem, ext = os.path.splitext(name)
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,11}", ext or ""):
        stem, ext = name, ""  # a dot inside a title ("Ep. 5 - The finale") doesn't start an extension
    stem = stem[:120].rstrip(". ")
    if not stem:
        stem = fallback
    if stem.split(".")[0].rstrip(" ").lower() in _RESERVED:  # Windows reserves NUL, NUL.txt, NUL.tar.gz…
        stem = "_" + stem
    return stem + ext


class TooBig(Exception):
    pass


class Writer:
    """Writes one upload into its own folder, piece by piece. Call finish() at the end, or abort()."""

    def __init__(self, filename: str):
        settings.ensure_dirs()
        self.id = uuid.uuid4().hex
        self.folder = upload_root() / self.id
        self.folder.mkdir(parents=True)
        self.name = safe_name(filename)
        self.size = 0
        try:
            self._out = open(self.folder / self.name, "wb")
        except BaseException:
            shutil.rmtree(self.folder, ignore_errors=True)
            raise

    def write(self, data: bytes) -> None:
        self.size += len(data)
        if self.size > MAX_BYTES:
            raise TooBig()
        self._out.write(data)

    def finish(self) -> dict:
        self._out.close()
        if self.size == 0:
            self.abort()
            raise ValueError("The file is empty.")
        return {"id": self.id, "name": self.name, "size": self.size}

    def abort(self) -> None:
        try:
            self._out.close()
        except OSError:
            pass
        shutil.rmtree(self.folder, ignore_errors=True)


def save(fileobj, filename: str) -> dict:
    """Copy an uploaded file object into its own folder. Returns {id, name, size}."""
    writer = Writer(filename)
    try:
        while True:
            chunk = fileobj.read(1024 * 1024)
            if not chunk:
                break
            writer.write(chunk)
        return writer.finish()
    except BaseException:
        writer.abort()
        raise


def path_for(upload_id: str) -> Path | None:
    if not isinstance(upload_id, str) or not _ID_RE.match(upload_id):
        return None
    folder = upload_root() / upload_id
    try:
        files = [p for p in folder.iterdir() if p.is_file()]
    except OSError:
        return None
    return files[0] if len(files) == 1 else None


def remove(upload_id: str) -> None:
    if isinstance(upload_id, str) and _ID_RE.match(upload_id):
        shutil.rmtree(upload_root() / upload_id, ignore_errors=True)


def remove_old(cutoff: float) -> None:
    """Delete uploads nobody has touched since `cutoff` (a failed job keeps its file for "Try again")."""
    try:
        folders = [f for f in upload_root().iterdir() if f.is_dir()]
    except OSError:
        return
    for folder in folders:
        try:
            # The upload's own folder and file times (the shared uploads folder changes with every upload).
            newest = max([folder.stat().st_mtime, *(p.stat().st_mtime for p in folder.iterdir())])
        except OSError:
            continue
        if newest < cutoff:
            shutil.rmtree(folder, ignore_errors=True)
