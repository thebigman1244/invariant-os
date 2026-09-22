"""Bounded, read-only folder sizes. Does not open file contents or delete data.

Uses descriptor-relative traversal with O_NOFOLLOW on Linux. Symlinks,
other-device mount points and repeated inodes are skipped. Bind mounts on the
same device cannot always be identified as mount boundaries. Apparent sizes
are not allocated disk usage and this is not a backup or forensic inventory.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass, asdict
import heapq
import math
import os
from pathlib import Path
import stat
import time
from typing import Callable

@dataclass(frozen=True)
class ScanResult:
    path: str
    total_bytes: int
    files: int
    folders: int
    entries: int
    skipped: int
    errors: int
    partial: bool
    reason: str
    groups: tuple[tuple[str, int], ...]
    largest: tuple[tuple[str, int], ...]

    def to_dict(self) -> dict:
        return asdict(self)

def scan_folder(folder: Path, *, max_entries: int = 100000,
                max_seconds: float = 20.0,
                cancelled: Callable[[], bool] | None = None,
                include_hidden: bool = False) -> ScanResult:
    if max_entries < 1 or not math.isfinite(max_seconds) or max_seconds <= 0:
        raise ValueError("Scan limits must be positive.")
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
        raise OSError("Folder scanning requires Linux/POSIX no-follow support.")
    # Resolve only the selected root, never descendant symlinks.
    root = folder.expanduser().resolve(strict=True)
    forbidden = (Path("/proc"), Path("/sys"), Path("/dev"), Path("/run"))
    if root == Path("/") or any(root == p or p in root.parents for p in forbidden):
        raise ValueError("Choose a normal data folder, not /, /proc, /sys, /dev or /run.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    rootfd = os.open(root, flags)
    visited: set[tuple[int, int]] = set()
    groups: dict[str, int] = defaultdict(int)
    largest: list[tuple[int, str]] = []
    total = files = folders = entries = skipped = errors = 0
    reason = ""
    started = time.monotonic()
    stop = cancelled or (lambda: False)
    # Each frame owns its fd and scandir iterator. Depth is bounded explicitly.
    stack = []
    try:
        rootstat = os.fstat(rootfd)
        visited.add((rootstat.st_dev, rootstat.st_ino))
        stack.append((rootfd, os.scandir(rootfd), Path("."), 0))
        rootfd = -1  # ownership transferred to stack
        while stack:
            if stop():
                reason = "Cancelled; showing partial results."
                break
            if time.monotonic() - started >= max_seconds:
                reason = "Time limit reached; showing partial results."
                break
            if entries >= max_entries:
                reason = "Entry limit reached; showing partial results."
                break
            fd, iterator, relative, depth = stack[-1]
            try:
                entry = next(iterator)
            except StopIteration:
                iterator.close(); os.close(fd); stack.pop()
                continue
            except OSError:
                errors += 1
                iterator.close(); os.close(fd); stack.pop()
                continue
            entries += 1
            if not include_hidden and entry.name.startswith("."):
                skipped += 1
                continue
            rel = relative / entry.name
            try:
                info = os.stat(entry.name, dir_fd=fd, follow_symlinks=False)
                key = (info.st_dev, info.st_ino)
                if (stat.S_ISLNK(info.st_mode) or info.st_dev != rootstat.st_dev
                        or key in visited):
                    skipped += 1
                    continue
                visited.add(key)
                if stat.S_ISDIR(info.st_mode):
                    if depth >= 48:
                        skipped += 1
                        continue
                    child = os.open(entry.name, flags, dir_fd=fd)
                    try:
                        actual = os.fstat(child)
                        if ((actual.st_dev, actual.st_ino) != key):
                            skipped += 1
                            os.close(child)
                            continue
                        child_iterator = os.scandir(child)
                    except BaseException:
                        os.close(child)
                        raise
                    stack.append((child, child_iterator, rel, depth + 1))
                    folders += 1
                elif stat.S_ISREG(info.st_mode):
                    size = max(0, info.st_size)
                    total += size; files += 1
                    # First component groups immediate directories and root files.
                    group = rel.parts[0] + "/" if len(rel.parts) > 1 else "[files directly in this folder]"
                    groups[group] += size
                    item = (size, str(rel))
                    if len(largest) < 25:
                        heapq.heappush(largest, item)
                    elif item > largest[0]:
                        heapq.heapreplace(largest, item)
                else:
                    skipped += 1
            except OSError:
                errors += 1
    finally:
        if rootfd >= 0:
            os.close(rootfd)
        for fd, iterator, _, _ in reversed(stack):
            iterator.close(); os.close(fd)
    return ScanResult(str(root), total, files, folders, entries, skipped, errors,
                      bool(reason), reason,
                      tuple(sorted(groups.items(), key=lambda x: (-x[1], x[0]))),
                      tuple((p, s) for s, p in sorted(largest, reverse=True)))
