"""While fleet removes a session or a worktree, its row and the session itself say so."""

import json
import os
import types

import pytest

from ado import load

AGENT = {"id": "ab12", "sessionId": "ab12-full", "name": "fleet-pr-7012-review", "state": "blocked", "pid": 1, "cwd": "/w"}


@pytest.fixture
def fleet(tmp_path, monkeypatch):
    f = load("fleet")
    f.TIDYING.clear()
    monkeypatch.setattr(f, "CLOSING", str(tmp_path / "closing"))
    monkeypatch.setattr(f, "log", lambda line: True)
    f.naps = []
    monkeypatch.setattr(f, "time", types.SimpleNamespace(time=f.time.time, sleep=f.naps.append))
    return f


def test_the_session_is_told_before_it_is_stopped_and_the_note_goes(fleet, monkeypatch):
    seen = []

    def run(cmd, **k):
        note = json.load(open(os.path.join(fleet.CLOSING, "ab12-full")))
        seen.append((cmd[:2], note["text"], fleet.plain(fleet.orphan_row(fleet.Orphan(AGENT)))))
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(fleet.subprocess, "run", run)
    fleet.end(fleet.Orphan(AGENT))
    assert [c for c, _, _ in seen] == [["claude", "stop"], ["claude", "rm"]]
    assert all(text == "rydder …" and "rydder …" in row for _, text, row in seen)
    assert os.listdir(fleet.CLOSING) == [] and not fleet.TIDYING and fleet.naps == [fleet.FAREWELL]


def test_a_session_without_a_process_is_not_waited_for(fleet):
    with fleet.tidying([dict(AGENT, pid=None)]):
        assert not os.path.exists(fleet.CLOSING)
    assert fleet.naps == []


def test_the_note_goes_and_the_row_is_itself_again_when_it_fails(fleet):
    with pytest.raises(RuntimeError, match="feilet"):
        with fleet.tidying([AGENT], "/r/wt"):
            assert os.listdir(fleet.CLOSING) == ["ab12-full"]
            raise RuntimeError("feilet")
    assert os.listdir(fleet.CLOSING) == [] and not fleet.TIDYING


def test_two_at_once_are_refused(fleet):
    with fleet.tidying([AGENT]):
        with pytest.raises(RuntimeError, match="ryddes allerede"):
            with fleet.tidying([AGENT]):
                pass
        assert fleet.TIDYING == {"fleet-pr-7012-review"}


def test_the_prs_row_says_which_agent_is_tidied(fleet):
    snap, row = fleet.Snapshot(agents_={"fleet-pr-7012-review": "blocked"}), types.SimpleNamespace(key="fleet-pr-7012")
    assert "⏸ review" in fleet.plain(fleet.agent_chip(snap, row))
    with fleet.tidying([AGENT]):
        assert fleet.plain(fleet.agent_chip(snap, row)).strip() == "🧹 rydder …"
