"""fleet's ops tab: where the meeting stands, the tiltak by due date, and what a row can do. Data is made up."""

import datetime
import types

import pytest

from ado import load

D = datetime.date
WED = D(2026, 12, 16)


@pytest.fixture
def fleet(monkeypatch):
    f = load("fleet")
    monkeypatch.setattr(f.ops, "today", lambda: WED)
    return f


def ctx(pages=(), closed=(), next_=D(2026, 12, 18), err=""):
    ref = [(f"1:{i}", f"Referat {d}", d) for i, d in enumerate(pages)]
    return types.SimpleNamespace(referat=ref, closed=set(closed), next=next_, board_err=err,
                                 page_for=lambda d: next(((i, n) for i, n, pd in ref if pd == d), None))


def tiltak(fleet, id, due, who="Kari", state="To Do", mine=False):
    return fleet.Tiltak({"id": id, "title": f"Tiltak {id}", "state": state, "who": who, "due": due}, mine)


@pytest.mark.parametrize("c, step, late, first", [
    (ctx(), "neste", False, "n"),                                          # no page for the next meeting
    (ctx([D(2026, 12, 18)]), None, False, "o"),                            # page is there: nothing to do yet
    (ctx([D(2026, 12, 11)]), "lukk", True, "l"),                           # was held, never closed
    (ctx([WED], next_=WED), "lukk", False, "l"),                           # today
    (ctx([D(2026, 12, 11)], [D(2026, 12, 11)]), "neste", False, "n"),      # closed: on to the next
    (ctx([D(2026, 9, 18), D(2026, 12, 11)], [D(2026, 12, 11)]), "neste", False, "n"),  # an old one without a wiki page
    (ctx(err="Figma 403"), None, False, "o")])
def test_the_meetings_next_step_is_on_top(fleet, c, step, late, first):
    m = fleet.Meeting(c)
    assert (m.step, m.late) == (step, late)
    keys = [k for k, *_ in fleet.ops_menu(m, m)[1]]
    assert keys[0] == first and sorted(keys) == ["l", "n", "o"]


def test_tiltak_by_due_date(fleet):
    m = fleet.Meeting(ctx())
    ts = [tiltak(fleet, 1, D(2026, 12, 11)), tiltak(fleet, 2, D(2026, 12, 20), who="Ikke satt"), tiltak(fleet, 3, D(2026, 12, 21)),
          tiltak(fleet, 4, None), tiltak(fleet, 5, D(2026, 12, 1), state="Done")]
    text = "\n".join(fleet.plain(p) for p, _ in fleet.ops_lines(m, ts, 1.0))
    late, week, later = text.split("━━ ")[2:]
    assert "Forfalt  1" in late and "#1" in late
    assert "#2" in week and "ingen eier" in week and "#3" not in week
    assert "#3" in later and "uten frist" in later and "#5" not in text
    assert fleet.ops_attention(m, ts) == 1 and fleet.ops_attention(None, []) == 0
    assert "ingen åpne tiltak" in "\n".join(fleet.plain(p) for p, _ in fleet.ops_lines(m, [], 1.0))
    assert "ops" not in fleet.TABS and fleet.ALL_TABS[5] == "ops"


def test_a_tiltak_is_changed_through_ops(fleet, monkeypatch):
    m, calls = fleet.Meeting(ctx()), []
    monkeypatch.setattr(fleet.ops, "set_state", lambda *a: calls.append(a))
    monkeypatch.setattr(fleet.ops, "set_due", lambda *a: calls.append(a))
    do = lambda x, key: next(fn for k, _, fn, _ in fleet.ops_menu(x, m)[1] if k == key)()
    do(tiltak(fleet, 1, D(2026, 12, 11)), "u")  # a week on
    do(tiltak(fleet, 2, D(2026, 11, 20)), "u")  # a week on is past too: the next meeting
    do(tiltak(fleet, 3, None), "u")
    x = tiltak(fleet, 4, None, state="Doing")
    do(x, "d")
    do(x, "x")
    assert calls == [(1, D(2026, 12, 18)), (2, D(2026, 12, 18)), (3, D(2026, 12, 18)), (4, "To Do"), (4, "Done")]
    assert x.t["state"] == "Done"
