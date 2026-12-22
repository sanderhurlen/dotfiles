"""Fleet's tower tab: what lands where, what a row can do, and that nobody's messages reach the state files."""

import datetime
import json
import sqlite3
import urllib.parse

import pytest

from ado import load
from tower import innboks
from tower.db import Db

NOW = datetime.datetime.now(datetime.timezone.utc)


@pytest.fixture
def fleet(tmp_path, monkeypatch):
    f = load("fleet")
    monkeypatch.setenv("TOWER_DATA", str(tmp_path))
    monkeypatch.setattr(f, "OUT", str(tmp_path / "out"))
    monkeypatch.setattr(f.wr, "load_draft", lambda id: None)
    return f


@pytest.fixture
def add(fleet):
    """add("teams", "Kari", category="svar", minutes=90, draft="ja") → a thread in tower.db."""
    db = Db(fleet.tower_db())
    db.puls(NOW, {})

    def add(channel, who, category="svar", minutes=5, draft=None, urgent=False, tidy=False, address=None, link="https://l"):
        id, at = f"{channel}:{who}", (NOW - datetime.timedelta(minutes=minutes)).isoformat()
        with db.con as c:
            c.execute("INSERT INTO trad (id, kanal, status, siste_melding_id, endret, kategori, haster, sammendrag, "
                      "triage_melding_id, rydd) VALUES (?, ?, 'triagert', 'm1', ?, ?, ?, ?, 'm1', ?)",
                      (id, channel, at, category, urgent, f"hemmelig fra {who}", tidy))
            c.execute("INSERT INTO aktiv VALUES (?, ?, ?, 'emne', ?, ?, ?, ?)", (id, channel, who, at, at, link, address))
            if draft:
                c.execute("INSERT INTO utkast (trad, versjon, melding_id, status, tekst, opprettet, endret) "
                          "VALUES (?, 1, 'm1', 'klart', ?, ?, ?)", (id, draft, at, at))
    return add


def turn(fleet, snap=None):
    return fleet.my_turn(snap or fleet.Snapshot(), innboks.les(fleet.tower_db()))


def who(posts):
    return [p.s.hvem for p in posts]


def test_rows_land_by_what_i_have_to_do(fleet, add):
    add("teams", "Fersk", minutes=5)
    add("teams", "Ventet", minutes=90)
    add("teams", "Prat", category="info", minutes=90)
    add("teams", "Brann", minutes=1, urgent=True)
    add("mail", "Klar", draft="hei")
    add("mail", "Uten", minutes=1)
    add("mail", "Brev", category="info", tidy=True)
    t = turn(fleet)
    assert (who(t.urgent), who(t.ready), who(t.waiting)) == (["Brann"], ["Klar"], ["Ventet", "Uten"])
    assert (who(t.info.posts), len(t.info.tidy), t.n) == (["Brev"], 1, 4)


def test_a_draft_tower_wrote_by_itself_waits_the_hour_too_one_i_asked_for_does_not(fleet, add):
    add("teams", "Fersk", minutes=5, draft="ja")
    add("teams", "Ventet", minutes=90, draft="ja")
    add("teams", "Bedt", minutes=5, draft="ja")
    with sqlite3.connect(fleet.tower_db()) as c:
        c.execute("UPDATE utkast SET instruks = 'si ja' WHERE trad = 'teams:Bedt'")
    assert who(turn(fleet).ready) == ["Ventet", "Bedt"]


def test_ordered_row_is_gone_at_once_and_back_when_tower_could_not(fleet, add):
    add("mail", "Klar", draft="hei")
    p, = turn(fleet).ready
    fleet.order([p], "arkiver")
    assert turn(fleet).n == 0
    with sqlite3.connect(fleet.tower_db()) as c:
        c.execute("UPDATE bestilling SET status = 'feilet', feil = 'Graph 500'")
    p, = turn(fleet).ready
    assert "Graph 500" in fleet.plain(fleet.turn_row(p))


def test_teams_draft_opens_filled_in_only_in_a_one_to_one(fleet, add, monkeypatch):
    ran = []
    monkeypatch.setattr(fleet.subprocess, "run", lambda cmd, **k: ran.append((cmd, k.get("input"))))
    text = "Ja & nei: æøå 100 % #1 + «x»\n\nHilsen"
    add("teams", "En", minutes=90, draft=text, address="en@x.no")
    add("teams", "Gruppe", minutes=90, draft=text)
    add("teams", "Lang", minutes=90, draft="ø" * 2000, address="lang@x.no")
    posts = {p.s.hvem: p for p in turn(fleet).ready}
    posts["En"].open()
    (cmd, _), = ran
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(cmd[1]).query)
    assert q == {"users": ["en@x.no"], "message": [text]}
    for name, body in (("Gruppe", text), ("Lang", "ø" * 2000)):
        ran.clear()
        assert "kopiert" in posts[name].open()
        assert ran == [(["pbcopy"], body.encode()), (["open", "https://l"], None)]


def test_menus_have_the_usual_action_on_top_and_one_key_each(fleet, add):
    add("mail", "Klar", draft="hei")
    add("mail", "Uten")
    add("mail", "Brev", category="info", tidy=True)
    add("teams", "Chat", minutes=90)
    t = turn(fleet)
    rows = {p.s.hvem: fleet.turn_menu(p)[1] for p in t.ready + t.waiting + t.info.posts}
    keys = {n: "".join(o[0] for o in opts) for n, opts in rows.items()}
    assert keys == {"Klar": "owiaux", "Uten": "wioaux", "Brev": "owiaux", "Chat": "owiau"}  # nothing to tidy in Teams
    tidy = next(o for o in fleet.turn_menu(t.info)[1] if o[0] == "x")
    assert tidy[3]  # many at once: asks first


def test_blocked_agents_stay_in_the_fleet_tab_their_drafts_do_not(fleet, monkeypatch):
    r = type("R", (), {"id": 7, "key": "fleet-pr-7", "title": "t", "url": "u"})()
    s = fleet.Snapshot(agents_={"fleet-pr-7-review": "blocked", "fleet-wi-9-go": "blocked", "fleet-wi-8-go": "working"})
    s.mine = [r]
    monkeypatch.setattr(fleet.wr, "load_draft", lambda id: {"vote": "wait", "comments": []})
    t = turn(fleet, s)
    assert [x.id for x in t.ready] == [7] and t.waiting == []


def test_row_says_when_the_draft_is_missing(fleet, add):
    add("mail", "Uten")
    add("mail", "Klar", draft="hei")
    add("mail", "Brev", category="info")
    t = turn(fleet)
    says = lambda p: "mangler utkast" in fleet.plain(fleet.turn_row(p))
    assert [says(p) for p in t.waiting + t.ready + t.info.posts] == [True, False, False]


def test_state_files_say_how_many_never_what(fleet, add, tmp_path):
    add("mail", "Klar", draft="utkasttekst")
    add("teams", "Brann", urgent=True)
    fleet.write_state(fleet.Snapshot(at=1), False, turn=turn(fleet))
    text = "".join(f.read_text() for f in (tmp_path / "out").iterdir())
    assert json.loads((tmp_path / "out" / "state.json").read_text())["myTurn"] == {
        "urgent": 1, "drafts": 1, "waiting": 0, "info": 0}
    assert not any(x in text for x in ("hemmelig", "utkasttekst", "Klar\"", "Brann"))


def test_without_tower_the_tab_has_no_warning_and_a_dead_one_says_so(fleet, add):
    with sqlite3.connect(fleet.tower_db()) as c:
        c.execute("UPDATE puls SET tid = '2020-01-01T00:00:00+00:00'")
    assert turn(fleet).errors == ["tower kjører ikke"]
    with pytest.raises(RuntimeError, match="kjører ikke"):
        fleet.order([], "avvis")
    fleet.tower_db().unlink()
    assert turn(fleet).errors == []


def test_engine_runs_while_fleet_does_and_says_so_when_it_cannot(fleet, tmp_path, monkeypatch):
    import sys
    e = fleet.Engine()
    e.keep()
    assert e.p is None  # tower isn't set up here
    (tmp_path / "config.json").write_text("{}")
    fake = tmp_path / "tower"
    fake.write_text("import time; time.sleep(60)")
    monkeypatch.setattr(fleet, "TOWER", str(fake))
    e.keep()
    first = e.p
    e.keep()
    assert e.p is first and first.poll() is None
    dead = innboks.Innboks(finnes=True)
    assert e.errors(dead) == ("starter tower …",)
    e.at -= 60
    assert "tower kjører ikke" in e.errors(dead)[0]
    assert e.errors(innboks.Innboks()) == ()
    e.stop()
    assert first.poll() is not None
    e.keep()
    assert e.p is not first
    e.stop()
