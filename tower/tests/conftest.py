from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tower.config import Config
from tower.kanal import Person

FIXTURES = Path(__file__).parent / "fixtures"
MEG = Person("Sander Hurlen", "sander@visense.no")
# Fixture-tidene er 5.–7. oktober 2026; "nå" er like etter siste Melding.
NÅ = datetime(2026, 10, 7, 11, 0, tzinfo=timezone.utc)


@pytest.fixture
def rot(tmp_path: Path) -> Path:
    shutil.copytree(FIXTURES / "mail", tmp_path / "mail")
    shutil.copytree(FIXTURES / "teams", tmp_path / "teams")
    return tmp_path


@pytest.fixture
def config(rot: Path) -> Config:
    return Config(rot=rot, meg=MEG, kanaler=("mail",), dager=7, poll_sekunder=60)


class FalskRunner:
    """Kannet svar per kall i stedet for `claude -p`. `svar(prompt)` (triage), `utkast(prompt)` og
    `kurator(prompt)` gir dict eller kaster AgentFeil. Agenten velges ut fra schemaet.

    Med `porter=True` blokkerer hvert kall til testen slipper det med `slipp()`; `porter="utkast"` bare utkast.
    """

    def __init__(self, svar=None, porter: bool | str = False, utkast=None, kurator=None) -> None:
        self.svar = svar or (lambda prompt: {"kategori": "svar", "haster": False, "sammendrag": "s",
                                             "begrunnelse": "b"})
        self.utkast = utkast or (lambda prompt: {"tekst": "Hei\n\nDet passer.\n\n--\nSander\nVisense",
                                                 "sjekk": []})
        self.kurator = kurator or (lambda prompt: {"endringer": []})
        self.kurator_kall: list[str] = []
        self.porter = porter
        self.kall: list[str] = []  # triage-prompter
        self.utkast_kall: list[str] = []
        self.verktøy: list = []  # verktøy per utkast-kall (None uten)
        self.instrukser: list[str] = []  # systemprompt per utkast-kall
        self.aktive = 0
        self.maks_aktive = 0
        self.avbrutt = 0
        self._port = None

    def slipp(self) -> None:
        if self._port:
            self._port.set()

    async def kjør(self, instruks, schema, prompt, verktøy=None):
        import asyncio

        from tower.agent import Resultat

        if "endringer" in schema.get("properties", {}):
            self.kurator_kall.append(prompt)
            await asyncio.sleep(0)
            return Resultat(self.kurator(prompt), 0.02)
        er_utkast = "sjekk" in schema.get("properties", {})
        (self.utkast_kall if er_utkast else self.kall).append(prompt)
        if er_utkast:
            self.verktøy.append(verktøy)
            self.instrukser.append(instruks)
        self.aktive += 1
        self.maks_aktive = max(self.maks_aktive, self.aktive)
        try:
            if self.porter is True or self.porter == "utkast" and er_utkast:
                self._port = self._port or asyncio.Event()
                await self._port.wait()
            else:
                await asyncio.sleep(0)
            return Resultat((self.utkast if er_utkast else self.svar)(prompt), 0.01)
        except asyncio.CancelledError:
            self.avbrutt += 1
            raise
        finally:
            self.aktive -= 1


@pytest.fixture
def runner() -> FalskRunner:
    return FalskRunner()


NORDLYS = "mail:AAQkADMock-nordlys-erp"
AZURE = "mail:AAQkADMock-azure-newsletter"


def bare_nordlys(prompt: str) -> dict:
    return {"kategori": "svar" if "ERP" in prompt else "info", "haster": False, "sammendrag": "s", "begrunnelse": "b"}


def endre(config, tråd_id: str, melding: dict) -> None:
    """Legger en Melding til i trådfila, slik synken ville."""
    sti = config.rot / "mail" / f"{tråd_id.removeprefix('mail:')}.json"
    data = json.loads(sti.read_text())
    data["value"].append({**data["value"][-1], "receivedDateTime": "2026-10-07T10:59:00Z",
                          "from": data["value"][0]["from"], **melding})
    sti.write_text(json.dumps(data))
    os.utime(sti, ns=(0, sti.stat().st_mtime_ns + 1_000_000))


def ny_melding(config, tråd_id: str, id: str, tekst: str = "Ny melding") -> None:
    endre(config, tråd_id, {"id": id, "body": {"contentType": "text", "content": tekst}})


def mitt_svar(config, tråd_id: str, tekst: str = "Svarte fra Outlook") -> None:
    endre(config, tråd_id, {"id": "mitt-svar", "body": {"contentType": "text", "content": tekst},
                            "from": {"emailAddress": {"name": MEG.navn, "address": MEG.adresse}}})


@pytest.fixture
async def start(config):
    """start(runner, kanaler=…, **config) → en Motor mot config.db; stoppes etter testen. Tiden er `m.klokke`."""
    from dataclasses import replace

    from tower.config import lag_kanaler
    from tower.db import Db
    from tower.motor import Motor

    motorer = []

    def start(runner=None, kanaler=None, varsle=lambda *_: None, kanaler_=("mail",), **felt) -> Motor:
        c = replace(config, kanaler=kanaler_, **felt)
        m = Motor(c, kanaler or lag_kanaler(c), Db(c.db), runner or FalskRunner(bare_nordlys), nå=lambda: m.klokke,
                  varsle=varsle)
        m.klokke = NÅ
        motorer.append(m)
        return m

    yield start
    for m in motorer:
        await m.stopp()


async def ro(m) -> None:
    """Til agentene er ferdige og kladdene er synket."""
    import asyncio

    while m.agenter.kø or m.agenter.kjørende or m._oppgaver:
        await m.agenter.ferdig()
        await asyncio.gather(*m._oppgaver)
        await asyncio.sleep(0)


async def poll(m) -> None:
    await m.poll()
    await ro(m)


async def gjør(m, tråd_id: str, handling: str, arg: str = "") -> str | None:
    """Det fleet bestiller."""
    feil = await m.utfør(tråd_id, m.rader[tråd_id].siste_melding_id, handling, arg)
    await ro(m)
    return feil
