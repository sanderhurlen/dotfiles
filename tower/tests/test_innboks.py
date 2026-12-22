"""Det fleet ser av tower, og bestillingene den legger inn."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import timedelta

import pytest

from tower import innboks
from tower.config import last
from tower.innboks import bestill, les
from tower.tests.conftest import NÅ, FalskRunner
from tower.tests.test_app import app


def svar(prompt):
    return {"kategori": "svar", "haster": False, "sammendrag": "vil ha svar", "begrunnelse": "b"}


def info(prompt):
    return {"kategori": "info", "haster": False, "sammendrag": "nyhetsbrev", "begrunnelse": "b", "rydd": True}


async def ro(a, pilot):
    for _ in range(200):
        await pilot.pause()
        if not a.agenter.kjørende and not a.agenter.kø:
            return
    raise AssertionError("agentene ble ikke ferdige")


def sak(config, kanal=None):
    return next(s for s in les(config.db, NÅ).saker if kanal in (None, s.kanal))


async def test_mail_får_utkast_av_seg_selv_teams_bare_når_jeg_ber(config):
    config = replace(config, kanaler=("mail", "teams"), auto_utkast=("mail",))
    r = FalskRunner(svar)
    a = app(config, r)
    async with a.run_test(size=(160, 40)) as pilot:
        await a.poll()
        await ro(a, pilot)
        a.pulser()
        i = les(config.db, NÅ)
        assert i.lever and not i.feil
        assert all(s.utkast and not s.bedt for s in i.saker if s.kanal == "mail")
        teams = [s for s in i.saker if s.kanal == "teams"]
        assert teams and not any(s.utkast or s.skriver for s in teams)
        s, før = teams[0], len(r.utkast_kall)
        assert s.svar and s.sammendrag == "vil ha svar" and s.venter

        bestill(config.db, [s], "utkast", "si ja", NÅ)
        assert next(x for x in les(config.db, NÅ).saker if x.id == s.id).bestilt == "utkast"
        await a.utfør_bestillinger()
        await ro(a, pilot)
        s = next(x for x in les(config.db, NÅ).saker if x.id == s.id)
        assert s.utkast and s.bedt and not s.bestilt and len(r.utkast_kall) == før + 1
        assert "si ja" in r.utkast_kall[-1]


@pytest.mark.parametrize("handling, arg", [("avvis", ""), ("utsett", (NÅ + timedelta(hours=1)).isoformat()),
                                           ("arkiver", "")])
async def test_håndtert_sak_forsvinner(config, handling, arg):
    a = app(config, FalskRunner(info))
    async with a.run_test(size=(160, 40)) as pilot:
        await a.poll()
        await ro(a, pilot)
        a.pulser()
        s = sak(config)
        assert s.rydd and not s.svar
        bestill(config.db, [s], handling, arg, NÅ)
        await a.utfør_bestillinger()
        await pilot.pause()
        assert s.id not in {x.id for x in les(config.db, NÅ).saker}


async def test_ny_melding_stopper_en_bestilling(config):
    """Jeg ba om å rydde det jeg hadde sett, ikke meldingen som kom etterpå."""
    a = app(config, FalskRunner(info))
    async with a.run_test(size=(160, 40)) as pilot:
        await a.poll()
        await ro(a, pilot)
        a.pulser()
        s = next(x for x in les(config.db, NÅ).saker if "azure-newsletter" in x.id)
        bestill(config.db, [s], "arkiver", nå=NÅ)
        sti = config.rot / "mail" / "AAQkADMock-azure-newsletter.json"
        data = json.loads(sti.read_text())
        data["value"].append({**data["value"][0], "id": "ny", "receivedDateTime": "2026-10-07T10:59:00Z"})
        sti.write_text(json.dumps(data))
        os.utime(sti, ns=(0, sti.stat().st_mtime_ns + 1_000_000))
        await a.poll()
        await a.utfør_bestillinger()
        assert sti.exists() and s.id in a.tråder
        assert a.db.con.execute("SELECT status, feil FROM bestilling").fetchall() == [
            ("feilet", "det har kommet en ny melding")]


async def test_kuratoren_lærer_ikke_av_kanaler_uten_auto_utkast(config):
    a = app(replace(config, auto_utkast=()), FalskRunner(svar))
    async with a.run_test(size=(160, 40)) as pilot:
        await a.poll()
        await ro(a, pilot)
        sti = config.rot / "mail" / "AAQkADMock-azure-newsletter.json"
        data = json.loads(sti.read_text())
        data["value"].append({**data["value"][0], "id": "mitt", "receivedDateTime": "2026-10-07T10:59:00Z",
                              "from": {"emailAddress": {"name": "Sander", "address": config.meg.adresse}}})
        sti.write_text(json.dumps(data))
        os.utime(sti, ns=(0, sti.stat().st_mtime_ns + 1_000_000))
        await a.poll()
        assert a.rader["mail:AAQkADMock-azure-newsletter"].status == "besvart"
        assert a.db.con.execute("SELECT COUNT(*) FROM kurator").fetchone() == (0,)


def test_uten_puls_sier_fleet_ifra_og_bestiller_ikke(config):
    from tower.db import Db

    assert les(config.db, NÅ) == innboks.Innboks()  # ingen tower på maskinen
    db = Db(config.db)
    db.puls(NÅ - timedelta(minutes=5), {})
    i = les(config.db, NÅ)
    assert i.finnes and not i.lever and i.feil == ("tower kjører ikke",)
    with pytest.raises(RuntimeError, match="kjører ikke"):
        bestill(config.db, [], "avvis", nå=NÅ)
    db.puls(NÅ, {"mail": "Graph 401"})
    assert les(config.db, NÅ).feil == ("mail: Graph 401",)


def test_auto_utkast_er_begge_kanaler_når_config_ikke_sier_noe(tmp_path):
    (tmp_path / "config.json").write_text("{}")
    assert last(tmp_path).auto_utkast == ("mail", "teams")
