"""Fleet's solar tab: when a merged PR is out, which run it stands under, and what the row says."""

import datetime

import pytest

from ado import load, solar

T0 = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=5)
iso = lambda m: (T0 + datetime.timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%S.0000000Z")
DEV, STAGING, PROD = "Deploy to Development", "Deploy to Staging", "Deploy to Production"


class Fake:
    """A main branch: merge(id) adds a commit, run(id, upto, …) a run built from the commits so far."""
    def __init__(self):
        self.prs, self.runs, self.recs, self.asked = [], [], {}, []

    def merge(self, id, at):
        self.prs.append({"pullRequestId": id, "title": f"PR {id}", "closedDate": iso(at), "targetRefName": "refs/heads/main",
                         "repository": {"id": "r", "name": "visense-app", "project": {"name": "Demo"}},
                         "lastMergeCommit": {"commitId": f"c{id}"}})

    def run(self, id, commit, at, status="completed", approval=None, **stages):
        result = "failed" if "failed" in stages.values() else "succeeded"
        self.runs.insert(0, {"id": id, "sourceVersion": f"c{commit}", "queueTime": iso(at), "status": status,
                             "result": result if status == "completed" else None, "definition": {"id": 1, "name": "app"},
                             "finishTime": iso(at + 5) if status == "completed" else None})
        names = {"build": "Build and test", "dev": DEV, "staging": STAGING, "prod": PROD}
        recs = [{"id": k, "type": "Stage", "name": names[k], "order": n, "state": v if v in ("pending", "inProgress") else "completed",
                 "result": None if v in ("pending", "inProgress") else v} for n, (k, v) in enumerate(stages.items())]
        if approval:
            recs += [{"id": "cp", "type": "Checkpoint", "parentId": approval, "state": "inProgress"},
                     {"id": "ap", "type": "Checkpoint.Approval", "parentId": "cp", "state": "inProgress"}]
        self.recs[id] = recs

    def rest(self, path, project=None):
        self.asked.append(path)
        if path.startswith("git/pullrequests"):
            return {"value": self.prs}
        if path.startswith("build/builds?"):
            return {"value": self.runs}
        if "/timeline" in path:
            return {"records": self.recs[int(path.split("/")[2])]}
        old, new = (path.split(f"{k}Version=c")[1].split("&")[0] for k in ("base", "target"))
        return {"behindCount": 0 if int(old) <= int(new) else 1}  # commits are numbered in order

    def read(self):
        out, errors = solar.Solar(self.rest, "https://x", "me").read()
        assert not errors
        return [(b.state, b.run and b.run.id, sorted(p.id for p in b.prs), b.reached) for b in out]


OK = dict(build="succeeded", dev="succeeded", staging="succeeded")


def test_a_later_run_in_prod_takes_the_earlier_prs_along():
    f = Fake()
    f.merge(1, 0), f.run(11, 1, 1, build="succeeded", dev="succeeded", staging="skipped", prod="skipped")
    f.merge(2, 10), f.run(12, 2, 11, **OK, prod="succeeded")
    assert f.read() == []


def test_an_old_commit_deployed_again_does_not_take_a_newer_pr_out():
    f = Fake()
    f.merge(1, 0), f.merge(2, 10)
    f.run(12, 2, 11, "inProgress", "staging", build="succeeded", dev="succeeded", staging="pending", prod="pending")
    f.run(13, 1, 20, **OK, prod="succeeded")
    assert f.read() == [("waiting", 12, [2], "dev")]


def test_two_merges_right_after_each_other():
    f = Fake()
    f.merge(1, 0), f.run(11, 1, 1, "inProgress", "staging", build="succeeded", dev="succeeded", staging="pending", prod="pending")
    f.merge(2, 5), f.run(12, 2, 6, "inProgress", build="inProgress", dev="pending", staging="pending", prod="pending")
    assert f.read() == [("waiting", 11, [1], "dev"), ("running", 12, [2], None)]
    f.run(12, 2, 6, "inProgress", "staging", build="succeeded", dev="succeeded", staging="pending", prod="pending")
    f.runs.pop(1)
    assert f.read() == [("waiting", 12, [1, 2], "dev")]  # as far as the first: one row, the newest run
    f.run(12, 2, 6, build="failed", dev="skipped", staging="skipped", prod="skipped")
    f.runs.pop(1)
    assert f.read() == [("failed", 12, [2], None), ("waiting", 11, [1], "dev")]


def test_an_expired_approval_leaves_it_in_dev_and_an_idle_scheduled_run_says_nothing():
    f = Fake()
    f.merge(1, 0), f.run(11, 1, 1, build="succeeded", dev="succeeded", staging="skipped", prod="skipped")
    f.run(12, 1, 60, build="succeeded", dev="skipped", staging="skipped", prod="skipped")
    assert f.read() == [("stopped", 11, [1], "dev")]


def test_a_pr_without_a_run_yet_shows_only_where_something_deploys():
    f = Fake()
    f.run(10, 0, -60, **OK, prod="succeeded")
    f.merge(1, 0)
    assert f.read() == [("none", None, [1], None)]
    f.recs[10] = [{"id": "s", "type": "Stage", "name": "__default", "state": "completed", "result": "succeeded"}]
    assert f.read() == []


def test_finished_runs_are_read_once():
    f = Fake()
    f.merge(1, 0), f.run(11, 1, 1, build="failed", dev="skipped", staging="skipped", prod="skipped")
    s = solar.Solar(f.rest, "https://x", "me")
    s.read(), s.read()
    assert sum("/timeline" in p for p in f.asked) == 1


@pytest.mark.parametrize("stage, env", [
    (PROD, "prod"), ("Publish to Test2", "staging"), ("Presisio — Publish to Live Theme", "prod"),
    ("Deploy to Dev + smoke test (desktop + mobile)", "dev"), ("Preview Production", None), ("Build and test", None),
    ("Read-only tests on production environment", None), ("Upload policies to staging", "staging")])
def test_the_environment_is_read_from_the_stage(stage, env):
    assert solar.env(stage) == env


def test_infra_in_prod_is_not_the_app_in_prod():
    recs = [{"id": n, "type": "Stage", "name": n, "state": "completed", "result": r}
            for n, r in (("Deploy to Dev", "succeeded"), ("Deploy Infra to Prod", "succeeded"), ("Deploy to Staging", "skipped"))]
    assert solar.Run({"id": 1, "definition": {"name": "x"}}, recs, "o", "p").done == {"dev"}


def test_the_tab_groups_by_repo_and_offers_a_fix_only_on_a_failed_run(monkeypatch):
    fleet = load("fleet")
    ado = type("A", (), {"project": "Demo", "org": "https://x", "where": "x/Demo"})()
    monkeypatch.setattr(fleet, "A", lambda: ado)
    monkeypatch.setattr(fleet.wp, "A", lambda: ado)
    monkeypatch.setattr(fleet.wp, "follows", lambda: {})
    f = Fake()
    f.merge(1, 0), f.run(11, 1, 1, "inProgress", "prod", **OK, prod="pending")
    f.merge(2, 5), f.run(12, 2, 6, build="failed", dev="skipped", staging="skipped", prod="skipped")
    bs, _ = fleet.so.Solar(f.rest, "https://x", "me").read()
    ls = fleet.solar_lines(bs, (), 1.0)
    text = "\n".join(fleet.plain(p) for p, _ in ls)
    assert text.index("På vei ut") < text.index("prod venter på godkjenning") < text.index("!1") \
        < text.index("Ikke i prod") < text.index("Build and test feilet") < text.index("!2")
    menus = {b.state: [o[0] for o in fleet.solar_menu(b, bs, {})[1]] for b in bs}
    assert menus == {"failed": ["f", "o"], "waiting": ["a", "f", "o"]}
    failed = next(b for b in bs if b.state == "failed")
    assert "finnes allerede" in fleet.solar_menu(failed, bs, {"fleet-run-12": "running"})[1][0][3]
    assert "alt du har merget" in fleet.plain(fleet.solar_lines([], (), 1.0)[0][0])


def test_approving_takes_one_stage_and_always_asks(monkeypatch):
    fleet = load("fleet")
    monkeypatch.setattr(fleet, "A", lambda: type("A", (), {"project": "Other"})())
    f = Fake()
    f.merge(1, 0), f.run(11, 1, 1, "inProgress", "staging", build="succeeded", dev="succeeded", staging="pending", prod="pending")
    f.recs[11] += [{"id": "cp2", "type": "Checkpoint", "parentId": "prod", "state": "inProgress"},
                   {"id": "ap2", "type": "Checkpoint.Approval", "parentId": "cp2", "state": "inProgress"}]
    b, = fleet.so.Solar(f.rest, "https://x", "me").read()[0]
    sent, answer = [], ["approved"]
    monkeypatch.setattr(fleet, "rest", lambda path, body=None, method=None, project=None:
                        sent.append((path, method, project, [x["approvalId"] for x in body])) or {"value": [{"status": answer[0]}]})
    opts = fleet.solar_menu(b)[1]
    assert [(k, l) for k, l, _, _ in opts] == [("a", f"godkjenn {PROD}"), ("2", f"godkjenn {STAGING}"), ("o", "åpne kjøringen")]
    assert all(ask for _, _, _, ask in opts[:2]) and not sent
    assert "godkjent" in opts[1][2]()
    assert sent == [("pipelines/approvals", "PATCH", "Demo", ["ap"])]
    answer[0] = "pending"
    assert "venter på flere" in opts[0][2]()
    answer[0] = "rejected"
    with pytest.raises(RuntimeError):
        opts[0][2]()


def test_what_is_out_is_remembered_with_the_run_that_took_it():
    f = Fake()
    f.merge(1, 0), f.run(11, 1, 1, **OK, prod="succeeded")
    f.merge(2, 10), f.run(12, 2, 11, **OK, prod="succeeded")
    s = solar.Solar(f.rest, "https://x", "me")
    s.read(), s.read()
    assert [(p.id, r.id) for p, r in s.shipped] == [(1, 11), (2, 12)] and all(r.prod_at for _, r in s.shipped)
