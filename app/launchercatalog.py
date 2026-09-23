"""Searchable, fixed launch targets. Queries and imported workspaces are data."""
from __future__ import annotations
from dataclasses import dataclass
from core import ACTIONS
from workspaces import validate_workspaces


@dataclass(frozen=True)
class Entry:
    key: str
    title: str
    description: str
    targets: tuple[str, ...]
    icon: str


def catalog(workspaces: object) -> tuple[Entry, ...]:
    groups = validate_workspaces(workspaces)
    entries = [Entry(action.key, action.title, action.description, (action.key,), action.icon) for action in ACTIONS]
    for name in sorted(groups):
        titles = [next(a.title for a in ACTIONS if a.key == key) for key in groups[name]]
        entries.append(Entry("workspace:" + name, "Workspace · " + name, ", ".join(titles), tuple(groups[name]), "view-grid"))
    return tuple(entries)


def search(entries: tuple[Entry, ...], query: str) -> list[Entry]:
    if not isinstance(query, str):
        raise ValueError("Search text must be a string.")
    query = query[:200].strip().casefold()
    words = query.split()
    result = [entry for entry in entries if all(word in (entry.title + " " + entry.description).casefold() for word in words)]
    return sorted(result, key=lambda entry: (entry.title.casefold() != query, not entry.title.casefold().startswith(query), entry.title.casefold()))[:60]
