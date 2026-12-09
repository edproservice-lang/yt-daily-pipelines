#!/usr/bin/env python3
"""Least-recently-used background track picker for the YouTube pipelines.

Any .mp3 dropped into the library folder becomes a candidate. If the folder is
empty, the caller-supplied fallback path is returned and nothing is logged.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Fortaleza")


def list_mp3(folder: Path) -> list[Path]:
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.glob("*.mp3") if p.is_file())


def pick_track(library: Path, fallback: Path, log_path: Path | None = None, record: bool = True) -> Path:
    """Return the unused or least-recently-used .mp3 in *library*.

    *used.log* is an append-only TSV: `<iso-timestamp>\\t<filename>`.
    Among tracks never listed, the first name in sorted order is chosen.
    """
    library = Path(library)
    fallback = Path(fallback)
    if log_path is None:
        log_path = library / "used.log"
    tracks = list_mp3(library)
    if not tracks:
        return fallback
    last_used: dict[str, int] = {}
    if log_path.exists():
        for i, line in enumerate(log_path.read_text(encoding="utf-8").splitlines()):
            parts = line.rstrip("\n").split("\t")
            if not parts:
                continue
            last_used[Path(parts[-1]).name] = i
    chosen = min(
        tracks,
        key=lambda p: (0 if p.name not in last_used else 1, last_used.get(p.name, -1), p.name),
    )
    if record:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(TZ).isoformat(timespec="seconds")
        with log_path.open("a", encoding="utf-8") as f:
            f.write(f"{ts}\t{chosen.name}\n")
    return chosen


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("library")
    p.add_argument("--fallback", required=True)
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    t = pick_track(a.library, a.fallback, record=not a.dry_run)
    print(t)
