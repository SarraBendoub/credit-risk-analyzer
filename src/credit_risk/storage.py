"""Saves uploaded files and computes their fingerprint."""

import hashlib
from pathlib import Path


def compute_hash(content: bytes) -> str:
    """Return the SHA-256 fingerprint of a file's content."""
    return hashlib.sha256(content).hexdigest()


def stored_path(path: str) -> Path:
    """The path of a stored file. One saved on Windows ("storage\\reports\\...") is found in
    the Linux containers too, which share the same folder."""
    return Path(path.replace("\\", "/"))


def save_file(content: bytes, file_hash: str, storage_dir: str | Path) -> Path:
    """Save the file under its hash, so each file is stored once."""
    folder = Path(storage_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{file_hash}.pdf"
    path.write_bytes(content)
    return path
