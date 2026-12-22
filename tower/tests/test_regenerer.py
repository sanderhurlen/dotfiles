from __future__ import annotations

import json
from dataclasses import replace

import pytest

from tower.agent import AgentFeil, ClaudeRunner, Resultat, Verktøy, tolk
from tower.config import last
from tower.db import Db
from tower.innboks import les
from tower.tests.conftest import NORDLYS, NÅ, FalskRunner, bare_nordlys, gjør, poll
from tower.tests.test_db import T, tråd
from tower.utkast import INSTRUKS_VERKTØY, SCHEMA_RESEARCH, Research, kilde, skriv_utkast

# --- kilde-validering


@pytest.fixture
def røtter(tmp_path):
    kb, visense = tmp_path / "data" / "kunnskapsbase", tmp_path / "visense"
    (kb / "personer").mkdir(parents=True)
    (kb / "personer" / "kari.md").write_text("x")
    (visense / "docs").mkdir(parents=True)
    (visense / "docs" / "leveranse.md").write_text("x")
    (tmp_path / "hemmelig.txt").write_text("x")
    (visense / "lenke.md").symlink_to(tmp_path / "hemmelig.txt")
    return kb, visense


def test_kilde_normaliseres_under_tillatte_kataloger(røtter, tmp_path):
    kb, visense = røtter
    k = (kb, visense)
    assert kilde(f"{visense}/docs/leveranse.md:12", k) == "visense/docs/leveranse.md:12"
    assert kilde("visense/docs/leveranse.md:3-5", k) == "visense/docs/leveranse.md:3-5"
    assert kilde("docs/leveranse.md", k) == "visense/docs/leveranse.md"
    assert kilde("kunnskapsbase/personer/kari.md", k) == "kunnskapsbase/personer/kari.md"
    assert kilde(f"{kb}/personer/kari.md", k) == "kunnskapsbase/personer/kari.md"


def test_kilde_utenfor_eller_ukjent_avvises(røtter, tmp_path):
    k = røtter
    assert kilde(str(tmp_path / "hemmelig.txt"), k) is None
    assert kilde(f"{røtter[1]}/../hemmelig.txt", k) is None
    assert kilde(f"{røtter[1]}/lenke.md", k) is None  # symlenke ut
    assert kilde("visense/docs/finnes-ikke.md", k) is None
    assert kilde("visense/docs", k) is None  # katalog, ikke fil


# --- skriv_utkast med verktøy


async def test_skriv_utkast_med_verktøy_gir_research_og_ingen_nye_forsøk(røtter):
    kb, visense = røtter
    v = Verktøy((kb, visense))
    kall = []

    class R:
        async def kjør(self, instruks, schema, prompt, verktøy=None):
            kall.append((instruks, schema, prompt, verktøy))
            return Resultat({"tekst": "Hei", "sjekk": [], "research": [
                {"faktum": "Levering uke 46", "kilde": f"{visense}/docs/leveranse.md:4"},
                {"faktum": "Hemmelig", "kilde": "/etc/passwd"}]}, 0.05)

    s = await skriv_utkast(R(), tråd(False), "# kb", "kortere", "Forrige tekst", v)
    assert s.research == (Research("Levering uke 46", "visense/docs/leveranse.md:4"),) and s.forkastet == 1
    instruks, schema, prompt, verktøy = kall[0]
    assert instruks is INSTRUKS_VERKTØY and schema is SCHEMA_RESEARCH and verktøy is v
    assert f"<kataloger>\n{kb}\n{visense}\n</kataloger>" in prompt
    assert "<forrige_utkast>\nForrige tekst\n</forrige_utkast>" in prompt and "<instruks>\nkortere\n</instruks>" in prompt

    class Tak:
        async def kjør(self, *a, **kw):
            kall.append(a)
            raise AgentFeil("tak: budsjett brukt opp", 0.25)

    kall.clear()
    with pytest.raises(AgentFeil):
        await skriv_utkast(Tak(), tråd(False), "", "kortere", None, v)
    assert len(kall) == 1  # et tak som treffes, treffes igjen


# --- runner


def test_verktøy_argv(tmp_path):
    argv = ClaudeRunner("sonnet", tmp_path).argv("i", {}, Verktøy((tmp_path / "kb", tmp_path / "v")))
    assert argv[argv.index("--max-turns") + 1] == "12" and argv[argv.index("--max-budget-usd") + 1] == "0.25"
    assert [argv[i + 1] for i, a in enumerate(argv) if a == "--add-dir"] == [str(tmp_path / "kb"), str(tmp_path / "v")]
    assert argv[-2:] == ["--tools", "Read,Grep,Glob"]
    deny = json.loads(argv[argv.index("--settings") + 1])["permissions"]["deny"]
    # Relative mønstre gjelder bare under cwd (målt): alle må være absolutte.
    assert "Read(//**/.env*)" in deny and all(d.startswith("Read(//") for d in deny)
    assert "--setting-sources" in argv  # isolasjonen står


def test_tak_gir_lesbar_feil():
    ut = json.dumps({"subtype": "error_max_budget_usd", "is_error": True, "total_cost_usd": 0.26}).encode()
    with pytest.raises(AgentFeil, match="tak: budsjett") as e:
        tolk(ut, b"", 0)
    assert e.value.usd == 0.26
    with pytest.raises(AgentFeil, match="tak: for mange runder"):
        tolk(json.dumps({"subtype": "error_max_turns", "is_error": True}).encode(), b"", 0)


def test_config_kilder(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    c = last(tmp_path / "data")
    assert c.kilder == (tmp_path / "visense",)
    (tmp_path / "visense").mkdir()
    assert c.verktøy().kataloger == (c.kunnskapsbase, tmp_path / "visense") and c.kunnskapsbase.is_dir()
    assert replace(c, kilder=(tmp_path / "borte",)).verktøy().kataloger == (c.kunnskapsbase,)


def test_config_dager_felles_eller_per_kanal(tmp_path):
    c = last(tmp_path)
    assert (c.dager_for("mail"), c.dager_for("teams")) == (7, 3)
    (tmp_path / "config.json").write_text('{"dager": 5}')
    assert last(tmp_path).dager_for("teams") == 5
    (tmp_path / "config.json").write_text('{"dager": {"teams": 2}}')
    assert (last(tmp_path).dager_for("mail"), last(tmp_path).dager_for("teams")) == (7, 2)


# --- db


def test_research_lagres_og_regenerering_erstatter_forrige(tmp_path):
    db = Db(tmp_path / "tower.db")
    db.registrer(tråd(False), NÅ, 7)
    db.lagre_triage("mail:x", "m0", T, NÅ)
    db.lagre_utkast(db.nytt_utkast("mail:x", "m0", NÅ), "v1", (), NÅ)
    v2 = db.nytt_utkast("mail:x", "m0", NÅ, "kortere")
    assert db.rad("mail:x").utkast == v2 and db.rad("mail:x").trenger_utkast
    v2 = db.lagre_utkast(v2, "v2", (), NÅ, (Research("Uke 46", "visense/docs/a.md:1"),))
    assert v2.research == (Research("Uke 46", "visense/docs/a.md:1"),) and v2.instruks == "kortere"
    assert [v.status for v in db.versjoner("mail:x")] == ["forkastet", "klart"]
    db.lukk()
    assert Db(tmp_path / "tower.db").alle()["mail:x"].utkast.research == v2.research


def test_mislykket_regenerering_lar_forrige_versjon_stå(tmp_path):
    db = Db(tmp_path / "tower.db")
    db.registrer(tråd(False), NÅ, 7)
    db.lagre_triage("mail:x", "m0", T, NÅ)
    v1 = db.lagre_utkast(db.nytt_utkast("mail:x", "m0", NÅ), "v1", (), NÅ)
    db.lagre_utkast_feil(db.nytt_utkast("mail:x", "m0", NÅ, "x"), "tak: budsjett brukt opp", NÅ)
    rad = db.rad("mail:x")
    assert rad.utkast == v1 and rad.regenerering_feil == "tak: budsjett brukt opp" and not rad.trenger_utkast
    assert db.alle()["mail:x"] == rad
    rad = db.registrer(tråd(False, False), NÅ, 7)  # ny Melding: begge utdatert, siste vises
    assert rad.utkast.versjon == 2 and rad.utkast.status == "utdatert" and rad.regenerering_feil is None


# --- i motoren


def svar_med_research(kilde_: str):
    def utkast(prompt):
        if "<instruks>" not in prompt:
            return {"tekst": "Hei Kari\n\nFørste.\n\n--\nSander\nVisense", "sjekk": []}
        return {"tekst": "Hei Kari\n\nLevering uke 46.\n\n--\nSander\nVisense", "sjekk": [],
                "research": [{"faktum": "Levering uke 46", "kilde": kilde_}, {"faktum": "x", "kilde": "/etc/hosts"}]}
    return utkast


@pytest.fixture
def med_kilder(config, tmp_path):
    visense = tmp_path / "visense"
    (visense / "docs").mkdir(parents=True)
    (visense / "docs" / "leveranse.md").write_text("Levering uke 46\n")
    return replace(config, kilder=(visense,))


async def test_med_instruks_får_agenten_verktøy_og_kildene_lagres(start, med_kilder):
    visense = med_kilder.kilder[0]
    r = FalskRunner(bare_nordlys, utkast=svar_med_research(f"{visense}/docs/leveranse.md:1"))
    m = start(r, kilder=med_kilder.kilder)
    await poll(m)
    m.db.kladd_endret(m.rader[NORDLYS].utkast, "Hei Kari\n\nMin versjon.", NÅ)
    await gjør(m, NORDLYS, "utkast", "sjekk leveranse")
    assert r.verktøy[0] is None and r.verktøy[-1].kataloger == (med_kilder.kunnskapsbase, visense)
    assert r.instrukser[-1] == INSTRUKS_VERKTØY
    p = r.utkast_kall[-1]
    assert "<instruks>\nsjekk leveranse\n</instruks>" in p and "Min versjon." in p  # min redigering er forrige
    v1, v2 = m.db.versjoner(NORDLYS)
    assert (v1.status, v2.status, v2.instruks) == ("forkastet", "klart", "sjekk leveranse")
    assert v2.research == (Research("Levering uke 46", "visense/docs/leveranse.md:1"),)
    assert any("1 kilde utenfor" in s for s in v2.sjekk)
    assert m.db.con.execute("SELECT jobb FROM kjoring ORDER BY rowid DESC LIMIT 1").fetchone() == ("regenerer",)


async def test_uten_instruks_prøver_den_igjen_uten_verktøy(start):
    r = FalskRunner(bare_nordlys)
    m = start(r)
    await poll(m)
    await gjør(m, NORDLYS, "utkast")
    assert r.verktøy == [None, None] and "<instruks>" not in r.utkast_kall[-1]
    assert [(v.status, v.instruks) for v in m.db.versjoner(NORDLYS)] == [("forkastet", None), ("klart", None)]


async def test_regenerering_som_feiler_lar_forrige_stå(start):
    def utkast(prompt):
        if "<instruks>" in prompt:
            raise AgentFeil("tak: budsjett brukt opp", 0.25)
        return {"tekst": "Hei\n\nFredag passer.", "sjekk": []}

    r = FalskRunner(bare_nordlys, utkast=utkast)
    m = start(r)
    await poll(m)
    await gjør(m, NORDLYS, "utkast", "lengre")
    assert len(r.utkast_kall) == 2  # ingen nye forsøk med verktøy
    rad = m.rader[NORDLYS]
    assert rad.utkast.versjon == 1 and rad.regenerering_feil == "tak: budsjett brukt opp"
    s = next(s for s in les(m.config.db, NÅ).saker if s.id == NORDLYS)
    assert s.utkast == "Hei\n\nFredag passer." and s.feil == "tak: budsjett brukt opp"


async def test_feilet_utkast_kan_skrives_på_nytt(start):
    feil = [True]

    def utkast(prompt):
        if feil[0]:
            raise AgentFeil("timeout")
        return {"tekst": "Hei", "sjekk": []}

    m = start(FalskRunner(bare_nordlys, utkast=utkast))
    await poll(m)
    assert m.rader[NORDLYS].utkast.status == "feilet"
    feil[0] = False
    await gjør(m, NORDLYS, "utkast")
    assert m.rader[NORDLYS].utkast.status == "klart" and m.rader[NORDLYS].regenerering_feil is None
