"""Det fleet ser av tower, og bestillingene den legger inn."""

from __future__ import annotations

from datetime import timedelta

import pytest

from tower import innboks
from tower.config import last
from tower.innboks import bestill, les
from tower.tests.conftest import NÅ, FalskRunner, mitt_svar, ny_melding, poll, ro


def svar(prompt):
    return {"kategori": "svar", "haster": False, "sammendrag": "vil ha svar", "begrunnelse": "b"}


def info(prompt):
    return {"kategori": "info", "haster": False, "sammendrag": "nyhetsbrev", "begrunnelse": "b", "rydd": True}


def sak(config, kanal=None):
    return next(s for s in les(config.db, NÅ).saker if kanal in (None, s.kanal))


async def test_teams_uten_auto_utkast_får_det_når_jeg_ber(start, config):
    r = FalskRunner(svar)
    a = start(r, kanaler_=("mail", "teams"), auto_utkast=("mail",))
    await poll(a)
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
    await ro(a)
    s = next(x for x in les(config.db, NÅ).saker if x.id == s.id)
    assert s.utkast and s.bedt and not s.bestilt and len(r.utkast_kall) == før + 1
    assert "si ja" in r.utkast_kall[-1]


@pytest.mark.parametrize("handling, arg", [("avvis", ""), ("utsett", (NÅ + timedelta(hours=1)).isoformat()),
                                           ("arkiver", "")])
async def test_håndtert_sak_forsvinner(start, config, handling, arg):
    a = start(FalskRunner(info))
    await poll(a)
    a.pulser()
    s = sak(config)
    assert s.rydd and not s.svar
    bestill(config.db, [s], handling, arg, NÅ)
    await a.utfør_bestillinger()
    assert s.id not in {x.id for x in les(config.db, NÅ).saker}


async def test_ny_melding_stopper_en_bestilling(start, config):
    """Jeg ba om å rydde det jeg hadde sett, ikke meldingen som kom etterpå."""
    a = start(FalskRunner(info))
    await poll(a)
    a.pulser()
    s = next(x for x in les(config.db, NÅ).saker if "azure-newsletter" in x.id)
    bestill(config.db, [s], "arkiver", nå=NÅ)
    sti = config.rot / "mail" / "AAQkADMock-azure-newsletter.json"
    ny_melding(config, s.id, "ny")
    await a.poll()
    await a.utfør_bestillinger()
    assert sti.exists() and s.id in a.tråder
    assert a.db.con.execute("SELECT status, feil FROM bestilling").fetchall() == [
        ("feilet", "det har kommet en ny melding")]


async def test_kuratoren_lærer_ikke_av_kanaler_uten_auto_utkast(start, config):
    a = start(FalskRunner(svar), auto_utkast=())
    await poll(a)
    mitt_svar(config, "mail:AAQkADMock-azure-newsletter")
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


async def test_teams_har_egne_regler_og_tomt_utkast_er_bare_spørsmålet(start, config):
    """Vet agenten ikke svaret, lar den teksten stå tom: raden viser spørsmålet. Ber jeg om utkastet, må den skrive."""
    from tower.utkast import BEDT_TEAMS, INNSPILL_INSTRUKS, INSTRUKS, INSTRUKS_TEAMS

    r = FalskRunner(svar, utkast=lambda p: {"tekst": "jepp" if "<instruks>" in p else "", "sjekk": ["når den går ut"]})
    m = start(r, kanaler_=("mail", "teams"))
    await poll(m)
    assert {i == INSTRUKS_TEAMS for i, p in zip(r.instrukser, r.utkast_kall) if "Kanal: teams" in p} == {True}
    assert {i == INSTRUKS for i, p in zip(r.instrukser, r.utkast_kall) if "Kanal: mail" in p} == {True}
    s = sak(config, "teams")
    assert s.svar and not s.utkast and not s.skriver and not s.feil
    antall = len(r.utkast_kall)
    await poll(m)
    assert len(r.utkast_kall) == antall  # tomt er et svar: ikke på nytt av seg selv

    assert await m.utfør(s.id, s.melding_id, "utkast", "") is None
    await ro(m)
    assert next(x for x in les(config.db, NÅ).saker if x.id == s.id).utkast == "jepp"
    assert BEDT_TEAMS in r.instrukser[-1] and INNSPILL_INSTRUKS in r.utkast_kall[-1] and r.verktøy[-1]
