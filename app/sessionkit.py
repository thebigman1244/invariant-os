"""Versioned, bounded data transfer for Invariant Center. No executable payloads."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Any
from uuid import uuid4

from workspaces import validate_workspaces

FORMAT = "invariant-session-kit"
SCHEMA = 1
MAX_BYTES = 1_048_576
MAX_NOTES = 100_000
SETTING_KEYS = {"theme", "show_on_login", "workspaces", "notes"}


def validate_notes(value: object) -> str:
    if not isinstance(value, str) or len(value) > MAX_NOTES:
        raise ValueError("Notes must be text, at most 100,000 characters.")
    if "\x00" in value or any(0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise ValueError("Notes contain invalid text characters.")
    return value


def validate_settings(value: object) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != SETTING_KEYS:
        raise ValueError("The kit must contain only theme, show_on_login, workspaces and notes.")
    if value["theme"] not in ("dark", "light"):
        raise ValueError("Unknown Center theme.")
    if type(value["show_on_login"]) is not bool:
        raise ValueError("show_on_login must be true or false.")
    return {
        "theme": value["theme"],
        "show_on_login": value["show_on_login"],
        "workspaces": validate_workspaces(value["workspaces"]),
        "notes": validate_notes(value["notes"]),
    }


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON keys are not accepted.")
        result[key] = value
    return result


def decode_kit(raw: bytes) -> dict[str, Any]:
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ValueError("Choose a session-kit file smaller than 1 MiB.")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object,
                          parse_constant=lambda _x: (_ for _ in ()).throw(ValueError("Invalid JSON number.")))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("This is not a valid UTF-8 session-kit JSON file.") from error
    required = {"format", "schema", "created_utc", "source_version", "settings"}
    if not isinstance(data, dict) or set(data) != required:
        raise ValueError("This is not a supported Invariant session kit.")
    if data["format"] != FORMAT or type(data["schema"]) is not int or data["schema"] != SCHEMA:
        raise ValueError("Unsupported session-kit format or schema version.")
    if not isinstance(data["source_version"], str) or not re.fullmatch(r"[0-9A-Za-z.~-]{1,60}", data["source_version"]):
        raise ValueError("Invalid source version.")
    if not isinstance(data["created_utc"], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", data["created_utc"]):
        raise ValueError("Invalid creation timestamp.")
    try:
        datetime.strptime(data["created_utc"], "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as error:
        raise ValueError("Invalid creation date.") from error
    data["settings"] = validate_settings(data["settings"])
    return data


def encode_kit(settings: dict[str, Any], version: str) -> bytes:
    data = {
        "format": FORMAT, "schema": SCHEMA,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_version": version, "settings": validate_settings(settings),
    }
    raw = (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    decode_kit(raw)  # One validation contract for imports and exports.
    return raw


def read_kit(path: Path) -> dict[str, Any]:
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Choose a regular JSON file, not a device or pipe.")
        return decode_kit(stream.read(MAX_BYTES + 1))


def atomic_write(path: Path, raw: bytes) -> None:
    """Replace only the user-selected file; never extract paths from imported data."""
    path = Path(path).absolute()
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Refusing to replace a symlink, directory or device.")
    descriptor, temporary = tempfile.mkstemp(prefix=".invariant-write-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def backup_kit(directory: Path, raw: bytes) -> Path:
    decode_kit(raw)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    filename = "before-import-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:12] + ".json"
    path = directory / filename
    atomic_write(path, raw)
    return path
