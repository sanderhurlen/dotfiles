"""Fleet's work queue: what may go in, what starts and when, and what its agents are refused (fleet/guard.py)."""

import importlib.util
import json
import types
from pathlib import Path

import pytest

from ado import load
from ado.tracker import Item

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("guard", ROOT / "fleet" / "guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


@pytest.fixture
def fleet(tmp_path, monkeypatch):
    f = load("fleet")
    f.launched, f.answers = [], {}
    monkeypatch.setattr(f, "OUT", str(tmp_path))
    monkeypatch.setattr(f, "CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.setattr(f.Pilot, "PATH", str(tmp_path / "autopilot.json"))
    monkeypatch.setattr(f.Pilot, "open_", lambda self, now=None: True)
    monkeypatch.setattr(f.Pilot, "check", lambda self, w: self.checks.update({w.key: (Done(), w)}))
    monkeypatch.setattr(f, "clones", lambda: {("demo", "app"): "/src/app"})
    monkeypatch.setattr(f, "launch", lambda x, prompt=None, role=None, where=None: f.launched.append((x.id, prompt, where)))
    monkeypatch.setattr(f.wi, "solo_record", lambda id: {"answer": f.answers[id]} if id in f.answers else None)
    return f


class Done:
    returncode, stderr = 0, types.SimpleNamespace(read=lambda: "", close=lambda: None)
    poll = lambda self: 0


YES = {"solo": True, "repo": "demo/app", "verify": "test for ukjent rute", "why": ""}
NO = {"solo": False, "repo": "", "verify": "", "why": "krever innlogging i Stripe prod"}


def work(f, id, status=None, tags=(), type="Bug"):
    return f.Work(Item(id, f"Sak {id}", "To Do", False, list(tags), None, "", f"https://x/{id}", [], type), None, status)


def pr(ready=True):
    return types.SimpleNamespace(pr=types.SimpleNamespace(ready=ready, draft=False), items=set())


def tick(p, f, items, free=2, mine=(), agents=None):
    s, chips = f.Snapshot(items, agents_=agents or {}, mine_=mine), {}
    p.run_queue(s, chips, free)
    return {k: c for k, (c, _) in chips.items()}


def test_only_what_can_be_done_alone_starts(fleet):
    p, a, b = fleet.Pilot(), work(fleet, 1), work(fleet, 2)
    fleet.answers = {1: NO, 2: YES}
    p.enqueue(a, {}), p.enqueue(b, {})
    assert all("alene?" in c for c in tick(p, fleet, [a, b]).values()) and not fleet.launched
    chips = tick(p, fleet, [a, b])
    assert chips["fleet-wi-1"] == "✋ ikke alene: krever innlogging i Stripe prod"
    assert fleet.launched == [(2, "/solo-ticket 2 https://x/2 — test for ukjent rute", ("/src/app", "fleet-2"))]
    tick(p, fleet, [a, b])
    assert len(fleet.launched) == 1  # once


def test_one_at_a_time_in_order_and_the_next_when_the_first_is_done(fleet):
    p, items = fleet.Pilot(), [work(fleet, 9), work(fleet, 3)]
    fleet.answers = {9: YES, 3: YES}
    for w in items:
        p.enqueue(w, {})
    tick(p, fleet, items)
    assert tick(p, fleet, items)["fleet-wi-3"] == "⏳ 1 i kø"
    assert [i for i, *_ in fleet.launched] == [9]
    p.pending.clear()
    tick(p, fleet, items, agents={"fleet-wi-9-go": "done"})
    assert [i for i, *_ in fleet.launched] == [9, 3]


@pytest.mark.parametrize("kw, says", [({"free": 0}, "1 i kø"), ({"mine": [pr()] * 3}, "3 PRer venter på deg")])
def test_waits_for_a_slot_and_for_me(fleet, kw, says):
    p, w = fleet.Pilot(), work(fleet, 1)
    fleet.answers = {1: YES}
    p.enqueue(w, {})
    tick(p, fleet, [w])
    assert says in tick(p, fleet, [w], **kw)["fleet-wi-1"] and not fleet.launched
    tick(p, fleet, [w], mine=[pr()] * 2)
    assert fleet.launched


def test_a_blocked_ticket_waits_and_does_not_hold_up_the_next(fleet):
    p, a, b = fleet.Pilot(), work(fleet, 1, "blokkert"), work(fleet, 2, "ledig")
    fleet.answers = {1: YES, 2: YES}
    p.enqueue(a, {}), p.enqueue(b, {})
    tick(p, fleet, [a, b])
    assert tick(p, fleet, [a, b])["fleet-wi-1"] == "⏳ i kø, blokkert" and [i for i, *_ in fleet.launched] == [2]


def test_what_cannot_go_in(fleet):
    p = fleet.Pilot()
    for w, agents, why in ((work(fleet, 1, tags=["hitl"]), {}, "HITL"), (work(fleet, 2, "tatt"), {}, "tatt"),
                           (work(fleet, 3), {"fleet-wi-3-go": "blocked"}, "agent")):
        with pytest.raises(RuntimeError, match=why):
            p.enqueue(w, agents)
    assert not fleet.queueable(work(fleet, 4, tags=["wayfinder:map"])) and not fleet.queueable(work(fleet, 5, tags=["spec"]))
    assert p.work.read() == {}


def test_k_again_takes_it_out_and_a_gone_row_is_forgotten(fleet):
    p, w = fleet.Pilot(), work(fleet, 1)
    p.enqueue(w, {})
    assert "ute av køen" in p.enqueue(w, {}) and p.work.read() == {}
    p.work.note(w.key, checked=True)
    assert p.work.read() == {}
    p.enqueue(w, {})
    tick(p, fleet, [])
    assert p.work.read() == {}


def test_a_start_that_fails_is_shown_and_not_retried(fleet, monkeypatch):
    p, w = fleet.Pilot(), work(fleet, 1)
    fleet.answers = {1: {**YES, "repo": "demo/borte"}}
    p.enqueue(w, {})
    tick(p, fleet, [w])
    assert "ingen lokal klone" in tick(p, fleet, [w])["fleet-wi-1"]
    assert "ingen lokal klone" in tick(p, fleet, [w])["fleet-wi-1"]


def test_the_view_shows_the_order_it_starts_in_and_can_change_it(fleet):
    p, items = fleet.Pilot(), [work(fleet, 1), work(fleet, 2), work(fleet, 3)]
    fleet.answers = {1: YES, 2: NO, 3: YES}
    with pytest.raises(RuntimeError, match="tom"):
        fleet.queue_menu(p, fleet.Snapshot(items))
    for w in items:
        p.enqueue(w, {})
    s = fleet.Snapshot(items, mine_=[pr()] * 3)
    p.run_queue(s, s.auto, 2), p.run_queue(s, s.auto, 2)
    title, opts = fleet.queue_menu(p, s)
    assert title == "arbeidskø · 3" and [o[0] for o in opts] == ["1", "2", "3"]
    assert "3 PRer venter på deg" in opts[0][1] and "ikke alene" in opts[1][1]
    acts = {o[0]: o[2] for o in opts[2][2]()[1]}
    acts["f"]()
    assert [w.id for w, *_ in fleet.queue_rows(p.work.read(), s)] == [3, 1, 2]
    acts["x"]()
    assert [w.id for w, *_ in fleet.queue_rows(p.work.read(), s)] == [1, 2]


def test_the_view_says_how_a_started_one_stands(fleet):
    p, w = fleet.Pilot(), work(fleet, 1)
    p.work.put(w.key, at=1, started=1)
    how = lambda st: fleet.queue_rows(p.work.read(), fleet.Snapshot([w], agents_={"fleet-wi-1-go": st} if st else {}))[0][2]
    assert how("working") == "▶ jobber" and how("blocked") == "⏸ venter på deg" and how(None) == "agenten er borte"
    _, opts = fleet.queue_menu(p, fleet.Snapshot([w]))
    assert [o[0] for o in opts[0][2]()[1]] == ["o"]  # started: no longer something to move or take out


def test_only_the_queues_agents_get_the_guard(monkeypatch):
    f = load("fleet")
    monkeypatch.setattr(f, "where_work", lambda w: ("/src", None))
    w = work(f, 1)
    hooks = lambda cmd: json.loads(cmd[cmd.index("--settings") + 1])["hooks"]
    assert "PreToolUse" not in hooks(f.plan(w)[1])
    cwd, cmd = f.plan(w, "p", None, ("/src/app", "fleet-1"))
    assert "guard.py" in json.dumps(hooks(cmd)["PreToolUse"]) and cwd == "/src/app" and cmd[-3:] == ["-w", "fleet-1", "p"]


def why(text, on="fix/1-x"):
    return next((r for c in guard.commands(text) if (r := guard.refuse(c, lambda: on))), "")


@pytest.mark.parametrize("text", [
    "git push --force", "git push -f origin fix/1-x", "git push --force-with-lease", "git push origin +fix/1-x",
    "git push origin HEAD:main", "git add . && git push origin main", "git -C /src push origin HEAD:refs/heads/master",
    "git push origin --delete fix/1-x", "wr complete 12", "wr post 12", "fleet pr 12 complete",
    "az pipelines run --id 3", "az repos pr update --id 1 --status completed", "az repos pr set-vote --id 1 --vote approve",
    "az repos pr create --auto-complete true", "az deployment group create -g x", "az keyvault secret set -n a",
    "az rest --method patch --url x", "X=1 az webapp restart -n a", "bash -c 'git push -f'", "x=$(az group delete -n a)",
    "terraform apply", "func azure functionapp publish a", "wp approve 3"])
def test_the_guard_refuses(text):
    assert why(text)


@pytest.mark.parametrize("text", [
    "git push", "git push -u origin fix/1-x", "git push origin HEAD", "git commit -m 'fix: git push --force main (AB#1)'",
    "git fetch origin main", "git branch -m fix/1-x", "wr new -d", "wr threads 12", "wi show 1", "az repos pr create --draft true",
    "az repos pr show --id 1", "az boards work-item show --id 1", "az account get-access-token", "az rest --url x",
    "pnpm test && dotnet test", "terraform plan", "git commit -F - <<'EOF'\nfix: don't crash (AB#1)\nEOF"])
def test_the_guard_lets_through(text):
    assert not why(text)


def test_a_plain_push_on_the_default_branch_is_refused():
    assert why("git push", on="main") and why("git push origin HEAD", on="main")
