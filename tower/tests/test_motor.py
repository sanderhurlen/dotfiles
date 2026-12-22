"""Motoren: henting, triage og Utkast mot trådfiler og en falsk agent."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from tower import innboks
from tower.agent import AgentFeil
from tower.handlinger import utsett_til
from tower.tests.conftest import (AZURE, NORDLYS, NÅ, FalskRunner, bare_nordlys, gjør, mitt_svar, ny_melding, poll,
                                  ro)

HARBOR = "mail:AAQkADMock-harbor-outage"


def triage_etter_emne(prompt: str) -> dict:
    emne = prompt.split("Emne: ", 1)[1].split("\n", 1)[0]
    if "Harbor" in prompt and "BRANN" in prompt:
        raise AgentFeil("timeout etter 60 s", 0.001)
    info = emne.startswith(("Azure", "Re: Møtereferat", "Re: Workshop"))
    return {"kategori": "info" if info else "svar", "haster": emne.startswith("URGENT"),
            "sammendrag": f"Om {emne}", "begrunnelse": "fordi", "rydd": emne.startswith("Azure")}


async def til(betingelse) -> None:
    async with asyncio.timeout(5):
        while not betingelse():
            await asyncio.sleep(0)


def versjoner(m, *felt):
    return [tuple(getattr(v, f) for f in felt) for v in m.db.versjoner(NORDLYS)]


async def test_hentfeil_følger_pulsen(start, config):
    class Ødelagt:
        navn = "mail"

        async def hent(self):
            raise OSError("disk borte")

    m = start(kanaler=[Ødelagt()])
    await m.poll()
    m.pulser()
    assert innboks.les(config.db, NÅ).feil == ("mail: disk borte",)


async def test_alt_triageres_og_svar_får_utkast(start):
    r = FalskRunner(triage_etter_emne)
    m = start(r)
    await poll(m)
    assert len(r.kall) == 7 and len(r.utkast_kall) == 4  # bare svar, ikke info
    assert {x.status for x in m.rader.values()} == {"triagert"}
    assert m.rader[HARBOR].triage.haster and m.rader[HARBOR].triage.sammendrag.startswith("Om URGENT")
    assert m.db.con.execute("SELECT round(sum(usd), 3) FROM kjoring").fetchone() == (0.11,)


async def test_kunnskapsbasen_er_med_i_promptene(start, config):
    kb = config.kunnskapsbase
    (kb / "personer").mkdir(parents=True)
    (kb / "stil.md").write_text("- Kort og direkte (2026-10-01)")
    (kb / "personer" / "kari.md").write_text("---\nadresser: [kari.nordby@nordlys-energi.no]\n---\n- Prosjektleder")
    r = FalskRunner(triage_etter_emne)
    await poll(start(r))
    nordlys = next(p for p in r.utkast_kall if "ERP" in p)
    assert "## stil.md" in nordlys and "## personer/kari.md" in nordlys
    assert "## personer/kari.md" in next(p for p in r.kall if "ERP" in p)
    assert "## personer/kari.md" not in next(p for p in r.utkast_kall if "Harbor" in p)


async def test_haster_gir_varsel_én_gang(start):
    varsler = []
    m = start(FalskRunner(triage_etter_emne), varsle=lambda *v: varsler.append(v))
    await poll(m)
    [(tittel, undertittel, tekst)] = varsler
    assert tittel == "tower: haster" and "URGENT: API returning 500" in undertittel
    assert tekst == "Om URGENT: API returning 500 errors since 07:00"
    await poll(m)  # ingen ny Melding
    assert len(varsler) == 1


async def test_besvart_og_gammel_triageres_ikke(start, config):
    mitt_svar(config, "mail:AAQkADMock-takk-passer")
    r = FalskRunner()
    await poll(start(r))
    assert len(r.kall) == 6

    rot = config.rot / "annen"
    shutil.copytree(config.rot / "mail", rot / "mail")
    r = FalskRunner()
    m = start(r, rot=rot, dager=0)
    await poll(m)
    assert r.kall == [] and {x.status for x in m.rader.values()} == {"gammel", "besvart"}


async def test_ny_melding_midt_i_triage_dreper_og_triagerer_på_nytt(start, config):
    r = FalskRunner(triage_etter_emne, porter=True)
    m = start(r)
    await m.poll()
    await til(lambda: r.aktive == 2)
    assert len(m.agenter.kø) == 5
    (_, tråd_id), = list(m.agenter.kjørende)[:1]
    ny_melding(config, tråd_id, "ny-1", "Glem det forrige, nytt spørsmål")
    await m.poll()
    await til(lambda: r.avbrutt == 1)
    r.slipp()
    await ro(m)
    assert len(r.kall) == 8 and any("Glem det forrige" in k for k in r.kall)
    assert (m.rader[tråd_id].triage_melding_id, m.rader[tråd_id].status) == ("ny-1", "triagert")


async def test_svar_utenfra_avbryter_triage(start, config):
    r = FalskRunner(porter=True)
    m = start(r)
    await m.poll()
    await til(lambda: r.aktive == 2)
    (_, tråd_id), = list(m.agenter.kjørende)[:1]
    mitt_svar(config, tråd_id)
    await m.poll()
    await til(lambda: r.avbrutt == 1 and not m.agenter.venter(("triage", tråd_id)))
    r.slipp()
    await ro(m)
    assert m.rader[tråd_id].status == "besvart" and m.rader[tråd_id].triage is None


async def test_triage_feiler_omstart_tar_resten_og_jeg_kan_prøve_igjen(start, config):
    ny_melding(config, HARBOR, "brann", "BRANN")
    r = FalskRunner(triage_etter_emne, porter=True)
    m = start(r)
    await m.poll()
    await til(lambda: r.aktive == 2)
    await m.stopp()  # midt i: kjørende drept, ingen triage lagret
    assert r.avbrutt == 2 and r.aktive == 0

    r = FalskRunner(triage_etter_emne)
    m = start(r)
    await poll(m)
    assert sum("BRANN" in k for k in r.kall) == 2  # ett nytt forsøk
    assert m.rader[HARBOR].triage_feilet

    r = FalskRunner()
    m = start(r)
    await poll(m)
    assert r.kall == []  # alt triagert eller feilet for siste Melding
    assert await gjør(m, HARBOR, "triager") is None
    assert not m.rader[HARBOR].triage_feilet and m.rader[HARBOR].triage.kategori == "svar"
    assert await gjør(m, HARBOR, "triager") == "triagen har ikke feilet"


async def test_ny_melding_gjør_utkast_utdatert_og_lager_v2(start, config):
    r = FalskRunner(bare_nordlys)
    m = start(r)
    await poll(m)
    ny_melding(config, NORDLYS, "ny-1", "Og en ting til")
    await m.poll()
    assert m.rader[NORDLYS].utkast.status == "utdatert"
    await ro(m)
    assert versjoner(m, "versjon", "melding_id", "status") == [
        (1, "AAMkADMock-nordlys-erp-1", "utdatert"), (2, "ny-1", "klart")]
    assert "Og en ting til" in r.utkast_kall[-1]


async def test_ny_melding_midt_i_utkast_dreper_det(start, config):
    r = FalskRunner(bare_nordlys, porter="utkast")
    m = start(r)
    await m.poll()
    await til(lambda: len(r.utkast_kall) == 1)
    ny_melding(config, NORDLYS, "ny-1", "Glem det")
    await m.poll()
    await til(lambda: r.avbrutt == 1)
    r.slipp()
    await ro(m)
    assert versjoner(m, "melding_id", "status") == [("AAMkADMock-nordlys-erp-1", "utdatert"), ("ny-1", "klart")]
    assert len(r.utkast_kall) == 2


async def test_utkast_feiler_og_avbrutt_utkast_tas_opp_ved_omstart(start, config):
    def feiler(prompt):
        raise AgentFeil("timeout etter 60 s", 0.001)

    r = FalskRunner(bare_nordlys, utkast=feiler)
    m = start(r)
    await poll(m)
    assert len(r.utkast_kall) == 2  # ett nytt forsøk
    assert versjoner(m, "status", "feil") == [("feilet", "timeout etter 60 s")]

    ny_melding(config, NORDLYS, "ny-1", "Fortsatt?")
    r = FalskRunner(bare_nordlys, porter="utkast")
    m = start(r)
    await m.poll()
    await til(lambda: len(r.utkast_kall) == 1)
    await m.stopp()
    assert r.avbrutt == 1 and m.db.utkast(NORDLYS).status == "genererer"

    r = FalskRunner(bare_nordlys)
    m = start(r)
    await poll(m)
    assert r.kall == [] and len(r.utkast_kall) == 1
    assert versjoner(m, "versjon", "status") == [(1, "utdatert"), (2, "klart")]


async def test_tråd_borte_fra_innboksen_forsvinner(start, config):
    m = start()
    await poll(m)
    m.pulser()
    assert "mail:AAQkADMock-takk-passer" in {s.id for s in innboks.les(config.db, NÅ).saker}
    (config.rot / "mail" / "AAQkADMock-takk-passer.json").unlink()
    await poll(m)
    assert "mail:AAQkADMock-takk-passer" not in {s.id for s in innboks.les(config.db, NÅ).saker}


async def test_triagen_lærer_hvem_jeg_rydder(start):
    m = start(FalskRunner(triage_etter_emne))
    await poll(m)
    assert await gjør(m, AZURE, "arkiver") is None
    [(avsender, foreslått)] = m.db.con.execute("SELECT avsender, foreslatt FROM arkivert").fetchall()
    assert foreslått == 1 and m.db.ryddet([avsender.upper()]) == {avsender: 1}


async def test_avvis_forkaster_og_ny_melding_gjenåpner(start, config):
    m = start()
    await poll(m)
    assert await gjør(m, NORDLYS, "avvis") is None
    assert (m.rader[NORDLYS].status, m.rader[NORDLYS].utkast.status) == ("avvist", "forkastet")
    assert await gjør(m, NORDLYS, "utkast") == "tråden er alt håndtert"
    ny_melding(config, NORDLYS, "ny-1", "Hallo?")
    await poll(m)
    u = m.rader[NORDLYS].utkast
    assert (m.rader[NORDLYS].status, u.versjon, u.status) == ("triagert", 2, "klart")


async def test_utsatt_vekkes_med_samme_utkast_eller_av_ny_melding(start, config):
    r = FalskRunner(bare_nordlys)
    m = start(r)
    await poll(m)
    tid = utsett_til("2", NÅ)
    await gjør(m, NORDLYS, "utsett", tid.isoformat())
    assert (m.rader[NORDLYS].status, m.rader[NORDLYS].utsatt_til) == ("utsatt", tid)
    m.klokke = tid
    await poll(m)
    assert m.rader[NORDLYS].status == "triagert" and versjoner(m, "status") == [("klart",)]
    assert len(r.utkast_kall) == 1  # gjenbrukt

    await gjør(m, NORDLYS, "utsett", utsett_til("3", tid).isoformat())
    ny_melding(config, NORDLYS, "ny-1", "Hallo?")
    await poll(m)
    assert m.rader[NORDLYS].status == "triagert" and m.rader[NORDLYS].utkast.versjon == 2


async def test_innspill_på_info_tråd(start):
    from tower.utkast import INNSPILL, INNSPILL_INSTRUKS

    r = FalskRunner(bare_nordlys)
    m = start(r)
    await poll(m)
    assert m.rader[AZURE].utkast is None
    await gjør(m, AZURE, "utkast")
    u = m.rader[AZURE].utkast
    assert (u.status, u.instruks) == ("klart", INNSPILL) and INNSPILL_INSTRUKS in r.utkast_kall[-1]


def test_utsett_til():
    onsdag = NÅ.astimezone()
    assert (utsett_til("1", NÅ) - NÅ).total_seconds() == 3600
    i_morgen, mandag = utsett_til("2", NÅ), utsett_til("3", NÅ)
    assert (i_morgen.date() - onsdag.date()).days == 1 and i_morgen.hour == 8
    assert mandag.weekday() == 0 and mandag > i_morgen


def test_prosessen_er_alene_og_stopper_når_den_som_startet_den_er_borte(rot):
    """Den ekte prosessen, uten Graph og med tom innboks: puls, én om gangen, og borte når forelderen er det."""
    for k in ("mail", "teams"):
        shutil.rmtree(rot / k)
    (rot / "config.json").write_text(json.dumps({"graph": [], "poll_sekunder": 0.1}))
    tower = Path(__file__).parents[2] / "bin" / "tower"
    env = {**os.environ, "TOWER_DATA": str(rot)}
    db = rot / "tower.db"

    def vent(betingelse):
        slutt = time.time() + 10
        while time.time() < slutt:
            if betingelse():
                return
            time.sleep(0.05)
        raise AssertionError("tok for lang tid")

    skall = subprocess.Popen([sys.executable, "-c", "import subprocess, sys, time; subprocess.Popen(sys.argv[1:], "
                              "start_new_session=True); time.sleep(60)", sys.executable, str(tower), "motor"], env=env)
    try:
        vent(lambda: innboks.les(db).lever)
        andre = subprocess.run([sys.executable, str(tower), "motor"], env=env, capture_output=True, text=True, timeout=10)
        assert andre.returncode == 1 and "kjører alt" in andre.stderr
        assert innboks.les(db).lever
    finally:
        skall.send_signal(signal.SIGKILL)
        skall.wait()
    vent(lambda: not innboks.les(db).lever)
