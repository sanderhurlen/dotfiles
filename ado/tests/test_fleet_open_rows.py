"""The fleet rows that are marked because their session is open on screen."""

import subprocess
from types import SimpleNamespace as NS

import pytest

from ado import load


@pytest.fixture
def fleet():
    return load("fleet")


def work(id, children=(), iteration=None):
    return NS(key=f"fleet-wi-{id}", children=list(children), iteration=iteration)


def test_title_with_status_sign_marks_the_agents_row(fleet):
    s = fleet.Snapshot([work(9763), work(9006)])
    s.links = fleet.links([{"name": "fleet-wi-9761-9763-go", "id": "a"}, {"name": "fleet-wi-9006-go", "id": "b"}], [])
    assert fleet.open_rows(s, ["◑ fleet-wi-9761-9763-go", "2 awaiting input · claude agents", "fleet"], s.items) \
        == {"fleet-wi-9763"}


def test_hidden_rows_mark_what_hides_them(fleet):
    it = NS(key="fleet-iter:S2")
    parent, later, pr = work(1, [work(2)]), work(3, iteration=it), NS(key="fleet-pr-7")
    s = fleet.Snapshot([parent, later], [pr])
    s.links = {"a": {"fleet-wi-2"}, "b": {"fleet-wi-3"}, "c": {"fleet-pr-7"}}
    assert fleet.open_rows(s, ["a", "b", "c"], [parent, it, fleet.REVIEW_HEADER]) \
        == {"fleet-wi-1", "fleet-iter:S2", "fleet-review-header"}


def test_orphan_is_marked_by_its_id(fleet):
    s = fleet.Snapshot()
    s.links = fleet.links([{"name": "fleet-pr-5-fix", "id": "abc"}], [])
    assert fleet.open_rows(s, ["fleet-pr-5-fix"], [NS(key="fleet-orphan-abc")]) == {"fleet-orphan-abc"}


@pytest.mark.parametrize("folder, branch, keys", [
    ("bff", "feat/9006-kort", {"fleet-wi-9006", "fleet-pr-70"}),
    ("bff", "release/2026-1200", set()),
    ("fleet-pr-6966-review", "feat/9006-kort", {"fleet-pr-6966"}),
])
def test_other_sessions_go_by_their_checkout(fleet, tmp_path, folder, branch, keys):
    d = tmp_path / folder
    git = lambda *a: subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                    check=True, capture_output=True)
    d.mkdir()
    git("init", "-b", branch)
    git("commit", "--allow-empty", "--no-verify", "-m", "x")
    mine = [NS(key="fleet-pr-70", source="feat/9006-kort", repo="bff"),
            NS(key="fleet-pr-71", source="feat/9006-kort", repo="core")]
    assert fleet.links([{"name": "min økt", "pid": 1, "cwd": str(d)}], mine) == {"min økt": keys}
