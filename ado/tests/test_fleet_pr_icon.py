"""The icon of my PRs: a draft is ◌ whatever else it is, a published one says how it stands."""

import pytest

from ado import load


@pytest.fixture
def fleet():
    return load("fleet")


def mine(fleet, build="approved", draft=False, conflicts=False, votes=(), threads=0):
    pr = object.__new__(fleet.wr.PR)
    pr.draft, pr.conflicts = draft, conflicts
    pr.policies, pr.builds = [("build", build, True), ("reviewer", "approved", True)], {"build"}
    m = type("M", (), {})()
    m.pr, m.votes, m.threads, m.failing = pr, list(votes), threads, []
    return m


@pytest.mark.parametrize("kw, icon, tone", [
    (dict(draft=True), "◌", "dim"),
    (dict(draft=True, build="running"), "◌", "dim"),
    (dict(draft=True, conflicts=True), "◌", "red"),
    (dict(draft=True, threads=2), "◌", "yellow"),
    (dict(build="running"), "◐", "cyan"),
    (dict(build="queued"), "◐", "cyan"),
    (dict(build="rejected"), "○", "dim"),
    (dict(build="running", conflicts=True), "✗", "red"),
    (dict(build="running", threads=1), "⏸", "yellow"),
    (dict(), "✓", "green"),
])
def test_icon(fleet, kw, icon, tone):
    assert fleet.mine_status(mine(fleet, **kw))[:2] == (icon, tone)


def test_a_reviewer_policy_that_waits_is_no_build(fleet):
    m = mine(fleet)
    m.pr.policies[1] = ("reviewer", "queued", True)
    assert fleet.mine_status(m)[0] == "○"
