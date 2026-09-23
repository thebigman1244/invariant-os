"""Local workspace definitions. They contain catalog keys, never shell text."""
from __future__ import annotations
import json
from core import ACTIONS

WORKSPACE_KEYS = tuple(a.key for a in ACTIONS if a.category not in ("Settings", "Invariant"))
DEFAULT_WORKSPACES = {
    "Develop": ["terminal", "editor", "browser"],
    "Everyday": ["browser", "files"],
}

def validate_name(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Workspace name must be text.")
    value = value.strip()
    if not 1 <= len(value) <= 40 or any(not c.isprintable() for c in value):
        raise ValueError("Use a workspace name of 1 to 40 printable characters.")
    return value

def validate_workspaces(value: object) -> dict[str, list[str]]:
    if not isinstance(value, dict) or len(value) > 20:
        raise ValueError("Use at most 20 workspaces.")
    result: dict[str, list[str]] = {}
    for name, keys in value.items():
        clean = validate_name(name)
        if clean in result or clean != name:
            raise ValueError("Workspace names must be unique and have no outside spaces.")
        if not isinstance(keys, list) or not 1 <= len(keys) <= 8:
            raise ValueError("Choose between 1 and 8 apps per workspace.")
        if any(not isinstance(k, str) or k not in WORKSPACE_KEYS for k in keys):
            raise ValueError("A workspace refers to an unsupported app.")
        if len(keys) != len(set(keys)):
            raise ValueError("An app can appear only once in a workspace.")
        result[clean] = list(keys)
    return result

def decode_workspaces(text: str) -> dict[str, list[str]]:
    if not isinstance(text, str) or len(text) > 16000:
        raise ValueError("Workspace settings are too large or are not text.")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Workspace settings are not valid JSON.") from exc
    return validate_workspaces(data)

def encode_workspaces(value: dict[str, list[str]]) -> str:
    return json.dumps(validate_workspaces(value), ensure_ascii=False, sort_keys=True)
