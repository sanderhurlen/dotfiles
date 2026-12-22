"""Trådene på disk: én JSON-fil per Tråd med ordrette Graph-objekter, skrevet av synken og lest av kanalene."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def skriv_atomisk(sti: Path, data: dict) -> None:
    sti.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=sti.parent, prefix=".", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, sti)


class GraphFil:
    def __init__(self, katalog: Path) -> None:
        self.katalog = katalog
        self._mtimes: dict[Path, int] = {}

    def endrede(self) -> list[tuple[Path, dict]]:
        """Trådfiler endret (mtime) siden forrige kall. Halvskrevne filer prøves igjen neste gang."""
        ut = []
        if not self.katalog.is_dir():
            return ut
        for e in sorted(os.scandir(self.katalog), key=lambda e: e.name):
            if not e.name.endswith(".json") or not e.is_file():
                continue
            sti = Path(e.path)
            mtime = e.stat().st_mtime_ns
            if self._mtimes.get(sti) == mtime:
                continue
            try:
                data = json.loads(sti.read_text())
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            self._mtimes[sti] = mtime
            ut.append((sti, data))
        return ut

    def fjernede(self) -> list[Path]:
        """Trådfiler sett av `endrede` som ikke finnes lenger."""
        borte = [sti for sti in self._mtimes if not sti.exists()]
        for sti in borte:
            del self._mtimes[sti]
        return borte
