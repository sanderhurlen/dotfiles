"""Tower sett utenfra: det fleet leser fra tower.db, og bestillingene fleet legger inn.
Motoren (tower/motor.py) eier trådene og er den eneste som handler på dem. Fleet leser `aktiv` (trådene som ligger i innboksen nå)
sammen med triage og Utkast, og legger en rad i `bestilling`; tower utfører den og skriver hvordan det gikk.
`puls` sier at tower lever, og hva som eventuelt er galt med hentingen.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

SKJEMA = """
-- Trådene i innboksen nå, slik andre enn tower trenger dem. trad beholder også de som er borte.
CREATE TABLE IF NOT EXISTS aktiv (
    trad TEXT PRIMARY KEY,
    kanal TEXT NOT NULL,
    hvem TEXT NOT NULL,
    emne TEXT NOT NULL,
    tid TEXT NOT NULL,     -- siste Melding
    venter TEXT,           -- første Melding fra andre etter min siste, NULL når jeg har svart
    lenke TEXT,            -- tråden i Outlook/Teams
    adresse TEXT           -- den andre i en 1:1-chat
);
CREATE TABLE IF NOT EXISTS bestilling (
    id INTEGER PRIMARY KEY,
    trad TEXT NOT NULL,
    melding_id TEXT NOT NULL,  -- siste Melding da jeg bestilte: kommer det en ny, utføres den ikke
    handling TEXT NOT NULL,    -- utkast | avvis | utsett | arkiver | triager
    arg TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,      -- venter | utført | feilet
    feil TEXT,
    opprettet TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS puls (id INTEGER PRIMARY KEY CHECK (id = 1), tid TEXT NOT NULL, feil TEXT NOT NULL);
"""
HANDLINGER = ("utkast", "avvis", "utsett", "arkiver", "triager")
VENTER, UTFØRT, FEILET = "venter", "utført", "feilet"
DØD = timedelta(seconds=30)  # uten puls så lenge kjører ikke tower
FEIL_VISES = timedelta(minutes=10)
FERDIG = ("besvart", "gammel", "avvist", "utsatt")


@dataclass(frozen=True)
class Sak:
    """En Tråd i innboksen som ikke er håndtert."""
    id: str
    kanal: str
    hvem: str
    emne: str
    tid: datetime
    venter: datetime | None
    lenke: str | None
    adresse: str | None
    melding_id: str
    triagert: bool  # triagen gjelder siste Melding
    svar: bool
    haster: bool
    rydd: bool
    sammendrag: str
    triage_feil: str | None
    utkast: str | None  # teksten når den er klar for siste Melding, med min redigering
    skriver: bool
    bedt: bool  # jeg har bedt om utkastet for siste Melding, det kom ikke av seg selv
    kladd: str | None  # lenke til Kladden i Outlook
    feil: str | None  # utkastet, eller siste bestilling, feilet
    bestilt: str | None  # handlingen tower ikke har utført ennå


@dataclass(frozen=True)
class Innboks:
    saker: tuple[Sak, ...] = ()
    feil: tuple[str, ...] = ()
    lever: bool = False
    finnes: bool = field(default=False)  # tower er i bruk på denne maskinen


def _tid(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


def les(db: Path, nå: datetime | None = None) -> Innboks:
    """Det som ligger i innboksen nå. Kaster sqlite3.OperationalError når basen er opptatt (prøv igjen)."""
    nå = nå or datetime.now(timezone.utc)
    if not db.exists():
        return Innboks()
    with closing(sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True, timeout=0.2)) as con:
        con.row_factory = sqlite3.Row
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'puls'").fetchone():
            return Innboks(feil=("tower kjører ikke",), finnes=True)
        con.execute("BEGIN")  # alt fra samme øyeblikk
        puls = con.execute("SELECT tid, feil FROM puls").fetchone()
        utkast, bestilt = {}, {}
        for u in con.execute("SELECT u.* FROM utkast u JOIN aktiv a ON a.trad = u.trad ORDER BY u.versjon"):
            utkast.setdefault(u["trad"], []).append(u)
        for b in con.execute("SELECT * FROM bestilling ORDER BY id"):
            bestilt[b["trad"]] = b  # siste per Tråd
        rader = con.execute(f"SELECT t.*, a.hvem, a.emne, a.tid, a.venter, a.lenke, a.adresse FROM aktiv a "
                            f"JOIN trad t ON t.id = a.trad WHERE t.status NOT IN ({', '.join('?' * len(FERDIG))})",
                            FERDIG).fetchall()
    saker = tuple(_sak(r, utkast.get(r["id"], []), bestilt.get(r["id"]), nå) for r in rader)
    lever = bool(puls) and nå - _tid(puls["tid"]) < DØD
    feil = tuple(f"{k}: {v}" for k, v in json.loads(puls["feil"]).items()) if lever else ("tower kjører ikke",)
    return Innboks(saker, feil, lever, True)


def _sak(r: sqlite3.Row, versjoner: list[sqlite3.Row], b: sqlite3.Row | None, nå: datetime) -> Sak:
    siste = r["siste_melding_id"]
    triagert = bool(r["kategori"]) and r["triage_melding_id"] == siste and not r["triage_feil"]
    gjelder = [u for u in versjoner if u["melding_id"] == siste]
    klar = next((u for u in reversed(gjelder) if u["status"] == "klart"), None)
    nyest = gjelder[-1] if gjelder else None
    feil = nyest["feil"] or "utkastet feilet" if nyest and nyest["status"] == "feilet" else None
    if b and b["status"] == FEILET and b["melding_id"] == siste and nå - _tid(b["opprettet"]) < FEIL_VISES:
        feil = b["feil"]
    return Sak(
        id=r["id"], kanal=r["kanal"], hvem=r["hvem"], emne=r["emne"], tid=_tid(r["tid"]), venter=_tid(r["venter"]),
        lenke=r["lenke"], adresse=r["adresse"], melding_id=siste, triagert=triagert,
        svar=triagert and r["kategori"] == "svar", haster=triagert and bool(r["haster"]),
        rydd=triagert and bool(r["rydd"]), sammendrag=(r["sammendrag"] or "") if triagert else "",
        triage_feil=r["triage_feil"] if r["triage_melding_id"] == siste else None,
        utkast=(klar["redigert"] if klar["redigert"] is not None else klar["tekst"]) if klar else None,
        skriver=bool(nyest) and nyest["status"] == "genererer",
        bedt=bool(nyest and nyest["instruks"] or b and b["handling"] == "utkast" and b["melding_id"] == siste),
        kladd=klar["lenke"] if klar else None, feil=feil,
        bestilt=b["handling"] if b and b["status"] == VENTER and b["melding_id"] == siste else None)


def bestill(db: Path, saker: list[Sak], handling: str, arg: str = "", nå: datetime | None = None) -> None:
    """Ber tower gjøre `handling` på hver av `saker`. RuntimeError når ingen tower er der til å gjøre det."""
    if handling not in HANDLINGER:
        raise ValueError(handling)
    nå = nå or datetime.now(timezone.utc)
    try:
        with closing(sqlite3.connect(f"{db.resolve().as_uri()}?mode=rw", uri=True, timeout=3)) as con, con:
            puls = con.execute("SELECT tid FROM puls").fetchone()
            if not puls or nå - _tid(puls[0]) >= DØD:
                raise RuntimeError("tower kjører ikke, ingenting er gjort")
            con.executemany("INSERT INTO bestilling (trad, melding_id, handling, arg, status, opprettet) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            [(s.id, s.melding_id, handling, arg, VENTER, nå.isoformat()) for s in saker])
    except sqlite3.OperationalError as e:
        raise RuntimeError(f"tower.db: {e}") from e
