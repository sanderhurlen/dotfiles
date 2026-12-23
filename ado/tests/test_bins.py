# The bins end to end against the fake ADO in conftest: right requests, readable output,
# and an ADO error that ends the command with ADO's message instead of a traceback.

import pytest

from conftest import item

BINS = ["wf", "wi", "wp", "wr", "fleet", "ops", "chores", "entra", "standup"]


@pytest.mark.parametrize("name", BINS)
def test_help(run, name):
    r = run(name, "--help")
    assert r.returncode == 0, r.stderr
    assert "usage" in r.stdout.lower()


@pytest.mark.parametrize("name", BINS)
def test_loads_as_a_module(name):
    from ado import load
    assert load(name).main


def items(ado, *its):
    ado.on("POST", r"/Demo/_apis/wit/wiql", {"workItems": [{"id": i["id"]} for i in its]})
    ado.on("POST", r"/_apis/wit/workitemsbatch",
           lambda body: {"value": [i for i in its if i["id"] in body["ids"]]})


def test_wi_ls(ado, run):
    items(ado, item(11, "Fiks innlogging", "Doing", "Bug"), item(12, "Ny rapport"))
    r = run("wi", "ls")
    assert r.returncode == 0, r.stderr
    assert "Fiks innlogging" in r.stdout and "Ny rapport" in r.stdout
    assert r.stdout.index("Ny rapport") < r.stdout.index("Fiks innlogging")  # To Do before Doing


def test_wi_tree(ado, run):
    items(ado, item(1, "Kart", tags="wayfinder:map", rels=[("System.LinkTypes.Hierarchy-Forward", 2),
                                                          ("System.LinkTypes.Hierarchy-Forward", 3)]),
          item(2, "Barn", "Doing", "Task"), item(3, "Ferdig barn", "Done", "Task"))
    r = run("wi", "tree", "1")
    assert r.returncode == 0, r.stderr
    assert "Kart" in r.stdout and "Barn" in r.stdout
    assert "Ferdig barn" not in r.stdout  # done children only with -a


def test_wf_show(ado, run):
    items(ado, item(7, "Et kart", tags="wayfinder:map"))
    ado.on("GET", r"/Demo/_apis/wit/workItems/7/comments", {"comments": [
        {"createdBy": {"displayName": "Kari"}, "createdDate": "2026-10-02T08:00:00Z", "text": "<p>ser bra ut</p>"}]})
    r = run("wf", "show", "7")
    assert r.returncode == 0, r.stderr
    assert "Et kart" in r.stdout and "ser bra ut" in r.stdout


def test_ado_error_ends_with_its_message(ado, run):
    r = run("wf", "show", "7")  # no routes: every call is a 404 with a message
    assert r.returncode == 1
    assert "no route for POST" in r.stderr and "Traceback" not in r.stderr


def test_wr_ls(ado, run):
    ado.on("GET", r"/_apis/connectionData", {"authenticatedUser": {"id": "me-id", "properties": {}}})
    ado.on("GET", r"/Demo/_apis/git/pullrequests", {"value": [{
        "pullRequestId": 41, "title": "Legg til eksport", "status": "active", "isDraft": False,
        "repository": {"name": "app", "id": "r1", "project": {"name": "Demo", "id": "p1"}},
        "sourceRefName": "refs/heads/feat/eksport", "targetRefName": "refs/heads/main",
        "createdBy": {"uniqueName": "kari@example.com", "id": "k"}, "creationDate": "2026-10-20T08:00:00Z",
        "mergeStatus": "succeeded", "reviewers": []}]})
    r = run("wr", "ls", "-A")
    assert r.returncode == 0, r.stderr
    assert "!41" in r.stdout and "Legg til eksport" in r.stdout


def test_wp_ls(ado, run):
    ado.on("GET", r"/Demo/_apis/build/builds", {"value": [{
        "id": 900, "buildNumber": "20261024.1", "definition": {"name": "app-ci"}, "status": "completed",
        "result": "failed", "sourceBranch": "refs/heads/main", "sourceVersion": "abc",
        "requestedFor": {"uniqueName": "kari@example.com"}, "queueTime": "2026-10-24T08:00:00Z",
        "startTime": "2026-10-24T08:00:10Z", "finishTime": "2026-10-24T08:05:10Z",
        "repository": {"name": "app"}}]})
    ado.on("GET", r"/Demo/_apis/pipelines/approvals", {"value": []})
    ado.on("GET", r"/Demo/_apis/build/builds/900/timeline", {"records": []})
    r = run("wp", "ls", "-A")
    assert r.returncode == 0, r.stderr
    assert "app-ci" in r.stdout and "20261024.1" not in r.stderr


def test_completions_are_up_to_date():
    import subprocess
    from conftest import ROOT
    r = subprocess.run([str(ROOT / "script" / "completions"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_wi_new(ado, run):
    ado.on("GET", r"/_apis/wit/workitems/8", dict(item(8, "Forelder"), fields={
        "System.AreaPath": "Demo\\Logit", "System.IterationPath": "Demo\\Sprint 3"}))
    ado.on("POST", r"/Demo/_apis/wit/workitems/\$Bug", {"id": 50})
    ado.on("POST", r"/Demo/_apis/wit/workItems/50/comments", {})
    r = run("wi", "new", "Knapp", "virker", "ikke", "-t", "Bug", "-p", "8", "-g", "needs-triage",
            "-d", "Steg:\n\n- trykk\n- ingenting skjer", "-c", "fra support")
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("✓ #50 Bug") and "_workitems/edit/50" in r.stdout
    ops = {o["path"]: o["value"] for o in next(b for m, p, b in ado.seen if "$Bug" in p)}
    assert ops["/fields/System.Title"] == "Knapp virker ikke"
    assert ops["/fields/System.Tags"] == "needs-triage"
    assert ops["/fields/System.Description"] == "<p>Steg:</p><ul><li>trykk</li><li>ingenting skjer</li></ul>"
    assert ops["/relations/-"]["rel"] == "System.LinkTypes.Hierarchy-Reverse"
    assert ops["/relations/-"]["url"].endswith("/workItems/8")
    assert ops["/fields/System.AreaPath"] == "Demo\\Logit"
    assert ops["/fields/System.IterationPath"] == "Demo\\Sprint 3"
    assert any("comments" in p and b == {"text": "<p>fra support</p>"} for m, p, b in ado.seen)


def test_wi_set_keeps_tags_and_replaces_parent(ado, run):
    raw = item(5, "Sak", "Doing", tags="a; needs-triage", rels=[("System.LinkTypes.Related", 9),
                                                                ("System.LinkTypes.Hierarchy-Reverse", 3)])
    raw["rev"] = 7
    ado.on("GET", r"/_apis/wit/workitems/5", raw)
    items(ado, raw)
    ado.on("GET", r"/Demo/_apis/wit/workitemtypes/Issue/states",
           {"value": [{"name": "To Do", "category": "Proposed"}, {"name": "Done", "category": "Completed"}]})
    ado.on("PATCH", r"/_apis/wit/workitems/5", {"id": 5})
    r = run("wi", "set", "5", "-s", "done", "-g", "ready-for-agent", "-G", "needs-triage", "-p", "4", "-b", "6")
    assert r.returncode == 0, r.stderr
    ops = next(b for m, p, b in ado.seen if m == "PATCH")
    assert ops[0] == {"op": "test", "path": "/rev", "value": 7}
    vals = {o["path"]: o.get("value") for o in ops}
    assert vals["/fields/System.State"] == "Done"
    assert vals["/fields/System.Tags"] == "a; ready-for-agent"
    assert {"op": "remove", "path": "/relations/1"} in ops  # the old parent, not the related link
    assert [o["value"]["rel"] for o in ops if o["path"] == "/relations/-"] == [
        "System.LinkTypes.Hierarchy-Reverse", "System.LinkTypes.Dependency-Reverse"]
    assert "+ready-for-agent" in r.stdout and "-needs-triage" in r.stdout


def test_wi_set_needs_something(ado, run):
    ado.on("GET", r"/_apis/wit/workitems/5", dict(item(5, "Sak"), rev=1))
    r = run("wi", "set", "5")
    assert r.returncode == 1 and "ingenting å endre" in r.stderr
    assert not any(m == "PATCH" for m, p, b in ado.seen)


def pr(id=41):
    return {"pullRequestId": id, "title": "Legg til eksport", "status": "active", "isDraft": False,
            "repository": {"name": "app", "id": "r1", "project": {"name": "Demo", "id": "p1"}},
            "sourceRefName": "refs/heads/feat/eksport", "targetRefName": "refs/heads/main",
            "createdBy": {"uniqueName": "kari@example.com", "id": "k"}, "creationDate": "2026-10-20T08:00:00Z"}


def test_wr_post(ado, run, tmp_path):
    import json
    run("wr", "draft", "41", "--path")  # the path is under HOME, which run() sets to tmp_path
    d = tmp_path / ".local/state/wr/review/41.json"
    d.parent.mkdir(parents=True)
    d.write_text(json.dumps({"summary": "ok", "vote": "suggestions", "questions": [],
                             "comments": [{"file": "src/a.cs", "line": 12, "text": "Navnet lyver"},
                                          {"text": "Fint ellers"}]}))
    ado.on("GET", r"/_apis/git/pullrequests/41", pr())
    ado.on("GET", r"/_apis/connectionData", {"authenticatedUser": {"id": "me-id", "properties": {}}})
    ado.on("POST", r"/Demo/_apis/git/repositories/r1/pullRequests/41/threads", {"id": 1})
    ado.on("PUT", r"/Demo/_apis/git/repositories/r1/pullRequests/41/reviewers/me-id", {"vote": 5})
    r = run("wr", "post", "41")
    assert r.returncode == 0, r.stderr
    assert "approve med forslag · 2 kommentarer (1 i koden)" in r.stdout
    threads = [b for m, p, b in ado.seen if p.split("?")[0].endswith("/threads")]
    assert threads[0]["threadContext"]["filePath"] == "/src/a.cs"
    assert threads[0]["threadContext"]["rightFileStart"] == {"line": 12, "offset": 1}
    assert "threadContext" not in threads[1]
    assert [b for m, p, b in ado.seen if m == "PUT"] == [{"vote": 5}]
    assert json.loads(d.read_text())["posted"]
    again = run("wr", "post", "41")
    assert again.returncode == 1 and "--again" in again.stderr


def test_wr_post_refuses_a_bad_draft(ado, run, tmp_path):
    d = tmp_path / ".local/state/wr/review/41.json"
    d.parent.mkdir(parents=True)
    d.write_text('{"vote": "lgtm", "comments": []}')
    r = run("wr", "post", "41")
    assert r.returncode == 1 and "ukjent vote" in r.stderr
    assert not ado.seen


def test_wr_draft_vote_and_skip(run, tmp_path):
    import json
    d = tmp_path / ".local/state/wr/review/41.json"
    d.parent.mkdir(parents=True)
    d.write_text(json.dumps({"vote": "suggestions", "comments": [{"text": "a"}, {"text": "b"}]}))
    assert run("wr", "draft", "41", "--vote", "wait").stdout.startswith("vent på forfatter")
    assert "1 av 2 kommentarer" in run("wr", "draft", "41", "--skip", "2").stdout
    assert json.loads(d.read_text())["comments"][1]["skip"] is True
    assert run("wr", "draft", "41", "--skip", "3").returncode == 1


def test_wr_post_skips_replies_resolves_and_logs(ado, run, tmp_path):
    import json
    d = tmp_path / ".local/state/wr/review/41.json"
    d.parent.mkdir(parents=True)
    d.write_text(json.dumps({"vote": "approve", "comments": [{"text": "med"}, {"text": "uten", "skip": True}],
                             "replies": [{"thread": 7, "text": "holder ikke"}], "resolve": [8]}))
    ado.on("GET", r"/_apis/git/pullrequests/41", dict(pr(), lastMergeSourceCommit={"commitId": "abc123"}))
    ado.on("GET", r"/_apis/connectionData", {"authenticatedUser": {"id": "me-id", "properties": {}}})
    ado.on("POST", r"/Demo/_apis/git/repositories/r1/pullRequests/41/threads", {"id": 9})
    ado.on("POST", r"/Demo/_apis/git/repositories/r1/pullRequests/41/threads/7/comments", {"id": 2})
    ado.on("PATCH", r"/Demo/_apis/git/repositories/r1/pullRequests/41/threads/8", {"id": 8})
    ado.on("PUT", r"/Demo/_apis/git/repositories/r1/pullRequests/41/reviewers/me-id", {"vote": 10})
    r = run("wr", "post", "41")
    assert r.returncode == 0, r.stderr
    new = [b for m, p, b in ado.seen if m == "POST" and p.split("?")[0].endswith("/threads")]
    assert [t["comments"][0]["content"] for t in new] == ["med"]
    assert any(p.split("?")[0].endswith("/threads/7/comments") and b["content"] == "holder ikke" for m, p, b in ado.seen)
    assert [b for m, p, b in ado.seen if m == "PATCH"] == [{"status": 2}]
    log = json.loads((d.parent / "41.log.jsonl").read_text())
    assert log["commit"] == "abc123" and log["threads"] == [9] and log["resolved"] == [8]


def test_wr_draft_answers(ado, run, tmp_path):
    import json
    d = tmp_path / ".local/state/wr/review/41.json"
    d.parent.mkdir(parents=True)
    d.write_text(json.dumps({"vote": "none", "replies": [{"thread": 7, "text": "fikset"}, {"thread": 8, "text": "uenig"}],
                             "resolve": [7]}))
    ado.on("GET", r"/_apis/git/pullrequests/41", pr())
    ado.on("GET", r"/_apis/connectionData", {"authenticatedUser": {"id": "me-id", "properties": {}}})
    ado.on("GET", r"/Demo/_apis/git/repositories/r1/pullRequests/41/threads", {"value": [
        {"id": 7, "status": "active", "threadContext": {"filePath": "/src/a.cs", "rightFileStart": {"line": 3}},
         "comments": [{"author": {"displayName": "Kari"}, "content": "Blir 500"}]}]})
    shown = run("wr", "draft", "41").stdout
    assert "2 svar · 1 lukkes" in shown and "ingen stemme" not in shown
    assert "src/a.cs:3" in shown and "Kari: Blir 500" in shown and "tråd 8" in shown
    assert run("wr", "draft", "41", "--skip-reply", "7").stdout.strip() == "1 av 2 svar"  # skipped: not resolved either
    assert run("wr", "draft", "41", "--resolve", "8").stdout.strip() == "1 av 2 svar · 1 lukkes"
    assert run("wr", "draft", "41", "--skip-reply", "9").returncode == 1
    ado.on("POST", r"/Demo/_apis/git/repositories/r1/pullRequests/41/threads/8/comments", {"id": 2})
    ado.on("PATCH", r"/Demo/_apis/git/repositories/r1/pullRequests/41/threads/8", {"id": 8})
    r = run("wr", "post", "41")
    assert r.returncode == 0, r.stderr
    assert [p.split("?")[0].split("/threads/")[1] for m, p, b in ado.seen if m in ("POST", "PATCH")] == ["8/comments", "8"]


def test_fleet_rereview_after_a_push(tmp_path, monkeypatch):
    import json
    from ado import load
    fleet, wr = load("fleet"), load("wr")
    monkeypatch.setattr(wr, "DRAFTS", str(tmp_path))
    raw = dict(pr(), lastMergeSourceCommit={"commitId": "new456"},
               reviewers=[{"id": "me-id", "vote": -5}])
    monkeypatch.setattr(fleet.wr, "A", lambda: type("A", (), {"org": "https://x", "project": "Demo"})())
    r = fleet.Review(raw, "me-id")
    assert fleet.pushed_since(r) is None  # never posted
    (tmp_path / "41.log.jsonl").write_text(json.dumps({"commit": "old123"}) + "\n")
    assert fleet.pushed_since(r) == ("old123", "new456")
    pilot = fleet.Pilot.__new__(fleet.Pilot)
    pilot.c = {"triggers": ["review", "rereview"]}
    why, fp, _ = pilot.trigger(r)
    assert why == fleet.REREVIEW and fp == "fleet-pr-41@re-new456"
    auto = fleet.Auto(r, why)
    monkeypatch.setattr(fleet.Auto, "clone", lambda self: "/repo")
    assert fleet.agent_name(auto) == "fleet-pr-41-rereview"
    assert auto.prompt.startswith("/rereview-pr 41 ") and "sist old123 → nå new456" in auto.prompt


def stalled_pilot(fleet, tmp_path, monkeypatch, state):
    """A Pilot on a temp autopilot.json, inside working hours, whose launches are recorded instead of run."""
    import json
    import time
    (tmp_path / "autopilot.json").write_text(json.dumps(state))
    pilot = fleet.Pilot.__new__(fleet.Pilot)
    pilot.cfg = fleet.config()[0] | {"notify": {"start": False, "done": False, "blocked": False}}
    pilot.c = dict(fleet.DEFAULTS["autopilot"])
    pilot.on, pilot.queue, pilot.pending, pilot.procs, pilot.lock = True, [], {}, {}, object()
    pilot.work, pilot.checks = fleet.Queue(str(tmp_path / "queue.json")), {}
    pilot.until = time.time() + 3600  # allowed outside working hours, so the test runs any time
    pilot.PATH = str(tmp_path / "autopilot.json")
    started = []
    monkeypatch.setattr(fleet, "launch", lambda a: started.append((a.why, a.key)) or "▶ startet")
    return pilot, started


def red_pr(fleet, now, waiting=()):
    """My PR !7: build red at commit abc, with threads waiting on me."""
    import datetime
    m = fleet.Mine.__new__(fleet.Mine)
    m.id, m.title, m.key, m.role, m.waiting = 7, "t", "fleet-pr-7", "fix", list(waiting)
    m.pr = type("PR", (), {"draft": False, "ready": False, "conflicts": False, "expired": False, "raw": {"lastMergeSourceCommit": {"commitId": "abc"}},
                           "done_at": {"Build": datetime.datetime.fromtimestamp(now, datetime.timezone.utc)},
                           "policies": [("Build", "rejected", True)]})()
    return m


def test_fleet_autopilot_answers_new_comments_after_giving_up_on_the_build(tmp_path, monkeypatch):
    import datetime
    import time
    from ado import load
    fleet = load("fleet")
    now = time.time()
    when = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    pilot, started = stalled_pilot(fleet, tmp_path, monkeypatch,
                                   {"started": {"fleet-pr-7": ["fleet-pr-7@x1", "fleet-pr-7@abc"]}})
    s = fleet.Snapshot(at=now, mine_=[red_pr(fleet, now, [(1, 2, when)])])
    pilot.tick(s)
    assert started == [("1 tråd å svare på", "fleet-pr-7")]  # the build is given up on, the comment isn't
    assert pilot.load()["started"]["fleet-pr-7"][-1].startswith("fleet-pr-7@c-")
    started.clear()
    pilot.tick(fleet.Snapshot(at=now, mine_=[red_pr(fleet, now, [(1, 2, when)])]))
    assert started == []  # once per comment


def test_fleet_autopilot_takes_over_from_a_manual_agent_left_before_the_event(tmp_path, monkeypatch):
    import time
    from ado import load
    fleet = load("fleet")
    now = time.time()
    pilot, started = stalled_pilot(fleet, tmp_path, monkeypatch, {})
    s = fleet.Snapshot(at=now, mine_=[red_pr(fleet, now - 60)], agents_={"fleet-pr-7-fix": "done"})
    s.quiet = {"fleet-pr-7-fix": 10}  # touched after the build went red: I have it in hand
    pilot.tick(s)
    assert started == []
    s = fleet.Snapshot(at=now, mine_=[red_pr(fleet, now - 60)], agents_={"fleet-pr-7-fix": "done"})
    s.quiet = {"fleet-pr-7-fix": 3 * 3600}  # left hours before
    pilot.tick(s)
    assert started == [("Build feiler", "fleet-pr-7")]


def test_fleet_go_session_that_made_my_pr_fixes_it(tmp_path, monkeypatch):
    """A PR made by a work item's go session is fixed by a copy of that session with its own name, in its
    checkout, while it stands on the source branch; autopilot waits while it still works."""
    import subprocess
    import time
    from ado import load
    fleet = load("fleet")
    tree = tmp_path / "tree"
    subprocess.run(["git", "init", "-q", "-b", "feat/9-x", str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "commit", "-q", "--allow-empty", "-m", "i"], check=True,
                   env={**__import__("os").environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b",
                        "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@b"})
    now = time.time()
    m = red_pr(fleet, now - 60)
    m.items, m.source, m.target, m.url = {9}, "feat/9-x", "main", "u"
    m.threads, m.votes, m.project, m.repo = 0, [], "Demo", "r"
    raw = [{"name": "fleet-wi-3-9-go", "sessionId": "old", "startedAt": 1, "cwd": "/nowhere", "state": "done"},
           {"name": "fleet-wi-3-9-go", "sessionId": "sid9", "startedAt": 2, "cwd": str(tree), "state": "done"}]
    m.go = fleet.go_of(m, raw)
    assert (m.go.name, m.go.sid, m.go.cwd) == ("fleet-wi-9-go", "sid9", str(tree))
    m2 = red_pr(fleet, now)
    m2.items, m2.source = {9}, "annen-branch"
    assert fleet.go_of(m2, raw) is None  # the checkout moved on: a fix agent of its own
    cwd, cmd = fleet.plan(fleet.Auto(m, "Build feiler"))
    assert cwd == str(tree) and cmd[cmd.index("--resume") + 1] == "sid9"
    assert "--fork-session" in cmd and cmd[cmd.index("-n") + 1].startswith("fleet-pr-7-fix")
    assert cmd[-1].startswith("/fix-pr 7 ")
    assert ("go", "done") in fleet.owned({"fleet-wi-9-go": "done"}, m)
    pilot, started = stalled_pilot(fleet, tmp_path, monkeypatch, {})
    m.go.state = "working"
    s = fleet.Snapshot(at=now, mine_=[m], agents_={"fleet-wi-9-go": "working"})
    pilot.tick(s)
    assert started == [] and "go" in s.auto["fleet-pr-7"][0]  # the go session still works on the branch
    assert not pilot.load()["started"] and not pilot.load()["failed"]  # waiting isn't an attempt
    m.go.state = "done"
    s = fleet.Snapshot(at=now, mine_=[m], agents_={"fleet-wi-9-go": "done"})
    s.quiet = {"fleet-wi-9-go": 3600}
    pilot.tick(s)
    assert started == [("Build feiler", "fleet-pr-7")]


def test_fleet_autopilot_frees_the_slot_of_a_hung_agent():
    from ado import load
    fleet = load("fleet")
    pilot = fleet.Pilot.__new__(fleet.Pilot)
    pilot.c, pilot.pending = dict(fleet.DEFAULTS["autopilot"]), {}
    s = fleet.Snapshot(agents_={"a": "working", "b": "working", "c": "blocked"})
    s.quiet = {"a": 30, "b": 61 * 60, "c": 31 * 60}
    assert pilot.busy(s) == 1
    assert pilot.parked(s) == (1, 1)


def test_fleet_groups_reviews_by_shared_item_and_author(monkeypatch, tmp_path):
    from ado import load
    fleet = load("fleet")
    monkeypatch.setattr(fleet.wr, "A", lambda: type("A", (), {"org": "https://x", "project": "Demo"})())
    monkeypatch.setattr(fleet.wf, "fetch", lambda ids: None)
    monkeypatch.setattr(fleet.wf, "get", lambda i: type("I", (), {"id": i, "title": f"item {i}",
                                                                   "url": f"https://x/{i}", "project": "Demo"})())

    def review(id, items, who="kari@example.com", repo="app"):
        raw = dict(pr(id), createdBy={"uniqueName": who, "id": who},
                   repository={"name": repo, "id": repo, "project": {"name": "Demo", "id": "p1"}},
                   reviewers=[{"id": "me-id", "vote": 0}])
        r = fleet.Review(raw, "me-id")
        r.items = set(items)
        return r

    epic, core, bff, other, alone = (review(1, {100, 9249}, repo="core"), review(2, {100, 9249}, repo="bff"),
                                     review(3, {100}, repo="web"), review(4, {9249}, who="ola@example.com"),
                                     review(5, {77}))
    gs = fleet.groups([epic, core, bff, other, alone])
    assert [(g.id, [r.id for r in g.prs]) for g in gs] == [(9249, [1, 2])]  # the feature, not the shared epic
    assert bff.group is None and other.group is None and alone.group is None  # left over, other author, alone
    g = gs[0]
    monkeypatch.setattr(fleet, "HOME", str(tmp_path))
    monkeypatch.setattr(fleet, "clones", lambda: {("demo", "core"): "/src/core"})
    auto = fleet.Auto(g)
    assert fleet.agent_name(auto) == "fleet-wi-9249-review"
    cwd, wt = auto.where()
    assert wt is None and cwd.endswith(".claude/worktrees/fleet-wi-9249-review")
    assert '"id": 1' in (tmp_path / ".claude/worktrees/fleet-wi-9249-review/.fleet.json").read_text()
    text = auto.prompt
    assert text.startswith("/review-group 9249 «item 9249» (https://x/9249) av kari: !1 core ")
    assert "i /src/core/.claude/worktrees/fleet-wi-9249-review; !2 bff" in text and text.endswith("ingen klone")
    pilot = fleet.Pilot.__new__(fleet.Pilot)
    pilot.c = {"triggers": ["review", "rereview"]}
    assert pilot.trigger(g)[1] == "fleet-wi-9249@review-1-2"


def test_fleet_old_counts_from_when_i_was_last_assigned(tmp_path, monkeypatch):
    """Over OLD days since I was last assigned, whatever the created date: stale. Taking it back starts over."""
    import datetime
    from ado import load
    fleet = load("fleet")
    day = lambda n: (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%S.5Z")
    me_, other = {"uniqueName": "Me@X.no"}, {"uniqueName": "other@x.no"}
    upd = lambda who, n: {"fields": {"System.AssignedTo": {"newValue": who}, "System.ChangedDate": {"newValue": day(n)}}}
    history = {1: [upd(me_, 90)],                               # mine for 90 days
               2: [upd(me_, 90), upd(other, 60), upd(me_, 5)],  # back to me 5 days ago
               3: [upd(other, 90)]}                             # no sign of me: left alone
    monkeypatch.setattr(fleet, "me", lambda: ("id", "me@x.no"))
    monkeypatch.setattr(fleet, "rest", lambda path, *a, **k: {"value": history[int(path.split("/")[2])]})
    fleet._since.clear()
    assert fleet.overdue([1, 2, 3]) == [1]
    history[1].append(upd(me_, 0))  # fleet wi 1 take
    fleet._since.pop(1)
    assert fleet.overdue([1, 2, 3]) == []
    fleet.overdue([2])
    assert set(fleet._since) == {2}  # left me: forgotten, so a later assignment is read fresh


def test_fleet_event_hook_and_events(tmp_path):
    """fleet/event.sh writes one line per hook event; Events reads only what's new, only whole lines."""
    import json
    import os
    import subprocess
    from ado import load
    fleet = load("fleet")
    sh = os.path.join(os.path.dirname(fleet.EVENT_SH), "event.sh")
    hook = lambda payload: subprocess.run([sh, str(tmp_path)], input=json.dumps(payload), text=True, check=True)
    log = tmp_path / "events.jsonl"
    hook({"session_id": "old", "hook_event_name": "SessionStart", "source": "startup"})
    ev = fleet.Events(str(log))
    assert ev.poll() == [] and "old" in ev.hooked  # what was there at start is history
    hook({"session_id": "s1", "hook_event_name": "Notification", "message": "Claude needs your permission",
          "notification_type": "permission_prompt"})
    hook({"session_id": "s1", "hook_event_name": "Stop", "last_assistant_message": "Bygget er grønt.\nPushet."})
    with open(log, "a") as f:
        f.write('{"t": 1, "sid": "s2", "ev": "St')  # a hook still writing
    new = ev.poll()
    assert [(e["sid"], e["ev"], e["kind"]) for e in new] == [("s1", "Notification", "permission_prompt"), ("s1", "Stop", None)]
    assert fleet.event_note(new[0]) == ("trenger deg", "Claude needs your permission")
    assert fleet.event_note(new[1]) is None  # I may be answering already; idle_prompt a minute later is the news
    with open(log, "a") as f:
        f.write('op"}\n')
    assert [e["sid"] for e in ev.poll()] == ["s2"]
    assert ev.last["s1"]["ev"] == "Stop" and {"old", "s1", "s2"} <= ev.hooked
    idle = {"sid": "s1", "ev": "Notification", "kind": "idle_prompt", "msg": "Claude is waiting for your input"}
    assert fleet.event_note(idle, ev.said["s1"]) == ("venter på deg", "Bygget er grønt. Pushet.")


def test_fleet_does_not_notify_about_the_session_i_am_looking_at(monkeypatch):
    import types
    from ado import load
    fleet = load("fleet")
    front = "Ghostty"
    monkeypatch.setattr(fleet.subprocess, "run", lambda *a, **k: types.SimpleNamespace(
        stdout=f'"LSDisplayName"="{front}"', returncode=0))
    assert fleet.watching("fleet-pr-7012-fix", ["◑ fleet-pr-7012-fix"])
    assert not fleet.watching("fleet-pr-7012-review", ["◑ fleet-pr-7012-fix"])
    front = "Firefox"
    assert not fleet.watching("fleet-pr-7012-fix", ["◑ fleet-pr-7012-fix"])


def test_fleet_starts_agents_with_the_event_hooks(monkeypatch):
    import json
    from ado import load
    fleet = load("fleet")
    hooks = json.loads(fleet.hook_settings())["hooks"]
    assert set(hooks) == {"SessionStart", "Notification", "Stop", "SessionEnd"}
    assert hooks["Stop"][0]["hooks"][0]["command"].startswith(fleet.EVENT_SH)
    raw = [{"name": "fleet-pr-7012-fix", "sessionId": "a", "startedAt": 1},
           {"name": "fleet-pr-7012-fix", "sessionId": "b", "startedAt": 2},
           {"name": "annen", "sessionId": "c", "startedAt": 3}]
    assert fleet.sids(raw) == ({"a": "fleet-pr-7012-fix", "b": "fleet-pr-7012-fix"}, {"fleet-pr-7012-fix": "b"})
    assert fleet.short_ids([dict(r, id=r["sessionId"].upper()) for r in raw]) == {"fleet-pr-7012-fix": "B"}


def test_fleet_worktree_include_lists_env_files_and_keeps_them_out_of_git(tmp_path):
    """Claude copies the .env* files .worktreeinclude names into its worktrees; fleet writes them there."""
    import subprocess
    from ado import load
    fleet = load("fleet")
    repo = tmp_path / "repo"
    (repo / "api").mkdir(parents=True)
    (repo / "node_modules").mkdir()
    for f in (".env", "api/.env.local", "node_modules/.env"):
        (repo / f).write_text("X=1\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    assert fleet.worktree_include(str(repo)) == " · .worktreeinclude +2"
    lines = (repo / ".worktreeinclude").read_text().splitlines()
    assert lines[1:] == ["/.env", "/api/.env.local"]  # not node_modules
    assert "/.worktreeinclude" in (repo / ".git/info/exclude").read_text()
    assert fleet.worktree_include(str(repo)) == ""  # nothing new: left as it is
    assert (repo / ".git/info/exclude").read_text().count("/.worktreeinclude") == 1


def test_fleet_fix_prompts_go_through_the_fix_pr_skill(monkeypatch):
    from ado import load
    fleet = load("fleet")
    m = fleet.Mine.__new__(fleet.Mine)
    m.id, m.url, m.source, m.target, m.key, m.role = 7012, "https://x/pr/7012", "feat/a", "main", "fleet-pr-7012", "fix"
    m.title = "Eksport"
    m.waiting, m.items = [(812, 1, None), (814, 2, None)], set()
    monkeypatch.setattr(fleet.Mine, "todo", property(lambda self: ["merge-konflikter"]))
    assert m.prompt == "/fix-pr 7012 https://x/pr/7012 feat/a → main — merge-konflikter. svar: utkast (tråder 812, 814)"
    assert m.fix("direkte").endswith("svar: direkte")  # only when I pick it in enter's menu
    assert "svar: direkte" in [p for _, _, _, p in fleet.starts(m)][1]
    auto = fleet.Auto(m, f"merge-konflikter; 2 tråder {fleet.COMMENTS}")
    assert auto.prompt.endswith("svar: utkast (tråder 812, 814)") and auto.prompt.startswith("/fix-pr 7012 ")
    assert fleet.Auto(m, "merge-konflikter").prompt.endswith("svar: ingen")


def test_fleet_notification_opens_the_agent_with_terminal_notifier(tmp_path, monkeypatch):
    import os
    from ado import load
    fleet = load("fleet")
    log = tmp_path / "args"
    tn = tmp_path / "terminal-notifier"
    tn.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > {log}\n")
    tn.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    fleet.notify_one("fleet-pr-7012-fix trenger deg", "!7012 Eksport", "ab12cd")
    args = log.read_text().splitlines()
    assert args[args.index("-execute") + 1] == f"{fleet.ATTACH_SH} ab12cd"
    assert args[args.index("-group") + 1] == "fleet-ab12cd"
    assert os.access(fleet.ATTACH_SH, os.X_OK)
    cfg = fleet.config()[0]
    for on in (True, False):
        monkeypatch.setattr(fleet, "config", lambda: ({"notify": cfg["notify"] | {"sound": on}}, ""))
        fleet.notify_one("a", "b")
        assert ("-sound" in log.read_text().splitlines()) is on


def test_fleet_review_prompt_goes_through_the_review_pr_skill(monkeypatch):
    from ado import load
    fleet = load("fleet")
    monkeypatch.setattr(fleet.wr, "A", lambda: type("A", (), {"org": "https://x", "project": "Demo"})())
    monkeypatch.setattr(fleet.Auto, "clone", lambda self: "/repo")
    monkeypatch.setattr(fleet, "pushed_since", lambda r: None)
    r = fleet.Review(dict(pr(41), reviewers=[{"id": "me-id", "vote": 0}]), "me-id")
    assert fleet.Auto(r).prompt == f"/review-pr 41 «{r.title}» av {r.who} ({r.url}), {r.source} → {r.target}, fleet"


def test_fleet_fixes_in_a_worktree_on_the_source_branch_never_in_the_main_checkout(tmp_path, monkeypatch):
    """where_fix makes <clone>/.claude/worktrees/fleet-pr-<id>-fix on the branch itself, reuses a clean
    worktree that has it, and refuses the main checkout and uncommitted changes."""
    import subprocess
    import pytest
    from ado import load
    fleet = load("fleet")
    git = lambda d, *a: subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True).stdout
    origin, clone = tmp_path / "origin", tmp_path / "clone"
    git(tmp_path, "init", "-q", "-b", "main", str(origin))
    git(origin, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "start")
    git(origin, "branch", "feat/a")
    git(tmp_path, "clone", "-q", str(origin), str(clone))
    (clone / ".env").write_text("X=1\n")
    monkeypatch.setattr(fleet, "clones", lambda: {("demo", "app"): str(clone)})
    m = fleet.Mine.__new__(fleet.Mine)
    m.id, m.project, m.repo, m.source = 7012, "Demo", "app", "feat/a"

    cwd, wt = fleet.where_fix(m)
    tree = clone / ".claude/worktrees/fleet-pr-7012-fix"
    assert (cwd, wt) == (str(tree), None)
    assert git(tree, "branch", "--show-current").strip() == "feat/a"  # the source branch, no branch of its own
    assert (tree / ".env").read_text() == "X=1\n"
    assert fleet.where_fix(m) == (str(tree), None)  # clean: used again
    (tree / "wip.txt").write_text("mitt\n")
    with pytest.raises(RuntimeError, match="ucommittede endringer"):
        fleet.where_fix(m)
    (tree / "wip.txt").unlink()
    git(clone, "worktree", "remove", "--force", str(tree))  # .env is untracked
    git(clone, "switch", "-q", "feat/a")
    with pytest.raises(RuntimeError, match="hovedcheckouten"):
        fleet.where_fix(m)


def test_fleet_done_branches_and_reading_roles(tmp_path, monkeypatch):
    """Branches done with: a claude -w branch whose worktree is gone, a branch whose remote is gone with
    everything on the remote; one with commits only here is kept. Repeated cleanup failures log once a day."""
    import os
    import subprocess
    from ado import load
    fleet = load("fleet")
    env = {**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b", "GIT_COMMITTER_NAME": "a",
           "GIT_COMMITTER_EMAIL": "a@b"}
    g = lambda d, *a: subprocess.run(["git", "-C", str(d), *a], check=True, env=env, capture_output=True)
    origin, main = tmp_path / "origin.git", tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(main)], check=True, capture_output=True)
    g(main, "commit", "-q", "--allow-empty", "-m", "i")
    g(main, "push", "-q", "-u", "origin", "main")
    for b in ("feat/1-done", "feat/2-wip"):
        g(main, "switch", "-q", "-c", b)
        if b == "feat/2-wip":
            g(main, "push", "-q", "-u", "origin", b)
            g(main, "commit", "-q", "--allow-empty", "-m", "local")
        else:
            g(main, "push", "-q", "-u", "origin", b)
        g(main, "switch", "-q", "main")
        g(origin, "branch", "-D", b)
    g(main, "fetch", "-q", "--prune")
    g(main, "branch", "worktree-fleet-pr-9-review")
    g(main, "branch", "keep-me")
    monkeypatch.setattr(fleet, "completed_pr", lambda *a: None)
    got = {b.name: b.keep for b in fleet.done_branches(str(main))}
    assert got == {"feat/1-done": False, "feat/2-wip": True, "worktree-fleet-pr-9-review": False}
    assert fleet.role_of("/x/.claude/worktrees/fleet-pr-8077-review") == "review" and fleet.role_of("fleet-pr-1-fix") == "fix"
    monkeypatch.setattr(fleet, "LOG", str(tmp_path / "cleanup.log"))
    monkeypatch.setattr(fleet, "OUT", str(tmp_path))
    monkeypatch.setattr(fleet, "_failed", None)
    for _ in range(3):
        fleet.log("✗ ~/x: låst")
    fleet.log("🧹 fjernet")
    assert len((tmp_path / "cleanup.log").read_text().splitlines()) == 2


def test_fleet_settled_review_agents_go_a_minute_after_they_last_worked():
    import time
    from ado import load
    fleet = load("fleet")
    now = time.time() * 1000
    raw = [{"id": "a", "name": "fleet-pr-5-review", "state": "done", "startedAt": now - 120_000},
           {"id": "b", "name": "fleet-pr-5-rereview", "state": "done", "startedAt": now - 5_000},
           {"id": "c", "name": "fleet-pr-5-explain", "state": "blocked", "startedAt": now - 120_000},
           {"id": "d", "name": "fleet-pr-6-review", "state": "done", "startedAt": now - 120_000}]
    assert [o.sid for o in fleet.settled_agents(raw, {5})] == ["a"]


def test_fleet_tidies_the_agent_at_once_when_its_draft_is_posted(tmp_path, monkeypatch):
    import json
    from ado import load
    fleet = load("fleet")
    at = 1_800_000_000  # when the drafts were posted
    stamp = __import__("datetime").datetime.fromtimestamp(at, __import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    drafts = {1: {"posted": stamp}, 2: {"posted": stamp}, 3: {}}
    monkeypatch.setattr(fleet.wr, "load_draft", drafts.get)
    monkeypatch.setattr(fleet, "linked", lambda: [])
    gone = []
    monkeypatch.setattr(fleet, "end", lambda o: gone.append(o.sid) or "✓")
    monkeypatch.setattr(fleet, "finish_fix", lambda id, posted=False: gone.append(f"fix {id}") or "🧹")
    monkeypatch.setattr(fleet, "log", lambda line: True)

    def group(name, *prs):
        d = tmp_path / name
        d.mkdir()
        (d / ".fleet.json").write_text(json.dumps({"prs": [{"id": i} for i in prs]}))
        return str(d)

    def s(id, name, state="blocked", status="idle", after=-60, cwd="/x"):
        return {"id": id, "name": name, "state": state, "status": status, "startedAt": (at + after) * 1000, "cwd": cwd}
    fleet.tidy_posted([
        s("review", "fleet-pr-1-review"), s("again", "fleet-pr-1-rereview", "done"),
        s("busy", "fleet-pr-1-review", "working", "busy"),
        s("newround", "fleet-pr-1-rereview", after=60),  # started after the post: that was the round before
        s("explain", "fleet-pr-1-explain"), s("unposted", "fleet-pr-3-review"), s("nodraft", "fleet-pr-4-review"),
        s("fix", "fleet-pr-2-fix"), s("go", "fleet-wi-2-go"),
        s("fix1", "fleet-pr-1-fix"), s("fix1b", "fleet-pr-1-fix", after=60),  # a newer fix round is at it
        s("both", "fleet-wi-8-review", cwd=group("a", 1, 2)), s("half", "fleet-wi-9-review", cwd=group("b", 1, 3))])
    assert gone == ["review", "again", "fix 2", "both"]


def test_fleet_finish_fix_removes_session_worktree_and_branch_when_pushed(tmp_path, monkeypatch):
    import os
    import subprocess
    from ado import load
    fleet = load("fleet")
    env = {**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b", "GIT_COMMITTER_NAME": "a",
           "GIT_COMMITTER_EMAIL": "a@b"}
    g = lambda d, *a: subprocess.run(["git", "-C", str(d), *a], check=True, env=env, capture_output=True)
    origin, main = tmp_path / "origin.git", tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(main)], check=True, capture_output=True)
    g(main, "commit", "-q", "--allow-empty", "-m", "i")
    g(main, "push", "-q", "-u", "origin", "main")
    g(main, "branch", "feat/1-x")
    g(main, "push", "-q", "origin", "feat/1-x")
    tree = main / ".claude" / "worktrees" / "fleet-pr-7-fix"
    g(main, "worktree", "add", "-q", str(tree), "feat/1-x")
    monkeypatch.setattr(fleet, "ROOTS", [str(tmp_path)])
    removed = []
    monkeypatch.setattr(fleet, "rm_session", lambda sid, discard=False: removed.append(sid) or (
        subprocess.CompletedProcess([], 0), ""))
    monkeypatch.setattr(fleet, "log", lambda line: None)
    monkeypatch.setattr(fleet, "sessions", lambda: [{"id": "s1", "name": "fleet-pr-7-fix", "state": "working"}])
    try:
        fleet.finish_fix(7)
        assert False, "a working fix agent is left alone"
    except RuntimeError as e:
        assert "jobber" in str(e)
    (tree / "wip.txt").write_text("x")
    monkeypatch.setattr(fleet, "sessions", lambda: [{"id": "s1", "name": "fleet-pr-7-fix", "state": "done",
                                                     "cwd": str(tree)}])
    try:
        fleet.finish_fix(7)
        assert False, "uncommitted changes stay"
    except RuntimeError as e:
        assert "ulagrede endringer" in str(e)
    (tree / "wip.txt").unlink()
    # posted: idle but «working», its worktree locked by its own live process
    g(main, "worktree", "lock", "--reason", f"claude agent (pid {os.getpid()})", str(tree))
    s1 = {"id": "s1", "name": "fleet-pr-7-fix", "state": "working", "status": "busy", "cwd": str(tree), "pid": os.getpid()}
    monkeypatch.setattr(fleet, "sessions", lambda: [s1])
    try:
        fleet.finish_fix(7, posted=True)
        assert False, "in the middle of a turn"
    except RuntimeError as e:
        assert "jobber" in str(e)
    s1["status"] = "idle"
    real, stopped = subprocess.run, []
    monkeypatch.setattr(fleet.subprocess, "run", lambda cmd, **k: stopped.append(cmd[2]) if cmd[0] == "claude" else real(cmd, **k))
    line = fleet.finish_fix(7, posted=True)
    assert stopped == ["s1"]
    assert removed == ["s1"] and not tree.exists() and "lokal branch feat/1-x" in line


def test_fleet_enter_shows_every_action_with_the_rows_agent_on_top(monkeypatch):
    """enter twice starts the row's agent, and no key means two things."""
    from types import SimpleNamespace as N
    from ado import load
    fleet = load("fleet")
    monkeypatch.setattr(fleet.wr, "load_draft", lambda id: {"vote": "wait", "comments": []})
    monkeypatch.setattr(fleet, "pushed_since", lambda r: ("a", "b"))
    monkeypatch.setattr(fleet, "untriaged", lambda x: isinstance(x, fleet.Work))
    started = []
    monkeypatch.setattr(fleet, "launch", lambda x, *a: started.append(x) or "")
    pilot = N(lock=True, load=lambda: {"muted": []}, work=N(read=dict))
    base = dict(id=7, title="t", key="fleet-pr-7", url="u", repo="r", project="P", source="s", target="main", who="x",
                items={9}, threads=0, votes=[], waiting=[], group=None, go=None)

    def row(cls, **kw):
        x = cls.__new__(cls)
        x.__dict__.update(base, **kw)
        return x

    pr = N(expired=True, conflicts=False, done_at={}, builds=[], policies=[], raw={}, draft=False)
    mine, review = row(fleet.Mine, pr=pr, role="fix"), row(fleet.Review, pr=pr, vote=0, role="review")
    work = row(fleet.Work, key="fleet-wi-7", prs=[], trees=[("/a", "/b")], children=[], parent=None, status=None,
               it=N(id=7, title="t", type="Bug", state="To Do", kind=None, tags=[], assignee=None, url="u",
                      is_map=False, is_spec=False, links=lambda rel: []))
    for cls, p in ((fleet.Work, {"kind": "item", "decision": False, "skill": "/implement", "next": None,
                                 "prompt": "/implement 7", "type": "Bug", "state": "To Do"}),
                   (fleet.Mine, {"todo": [], "failing": []})):
        for k, v in p.items():
            monkeypatch.setattr(cls, k, v, raising=False)
    for x, top in ((mine, "f"), (review, "g"), (work, "g")):
        _, opts = fleet.row_menu(x, pilot, {})
        keys = [o[0] for o in opts]
        assert keys[0] == top and len(set(keys)) == len(keys), keys
        assert {"o", "e", "z", "n"} <= set(keys) and ("k" in keys) == (x is work)  # k: the work queue
        assert not opts[0][3]
        opts[0][2]()
        assert started.pop() is x
    assert fleet.row_menu(review, pilot, {"fleet-pr-7-review": "done"})[1][0][3]  # one is there already: asks first


def test_fleet_autopilot_waits_for_the_rest_of_a_group(tmp_path, monkeypatch):
    """A new PR waits group_minutes, each PR that joins restarts it, and a late one gets the group reviewed again."""
    import time
    from ado import load
    fleet = load("fleet")
    monkeypatch.setattr(fleet.wr, "A", lambda: type("A", (), {"org": "https://x", "project": "Demo"})())
    monkeypatch.setattr(fleet.wf, "fetch", lambda ids: None)
    monkeypatch.setattr(fleet.wf, "get", lambda i: type("I", (), {"id": i, "title": "t", "url": "u", "project": "Demo"})())
    monkeypatch.setattr(fleet, "pushed_since", lambda r: None)
    pilot, started = stalled_pilot(fleet, tmp_path, monkeypatch, {})
    clock = [time.time()]
    monkeypatch.setattr(fleet.time, "time", lambda: clock[0])
    pilot.until = clock[0] + 10 ** 6

    def tick(after, *ids, agents=None):
        clock[0] += after
        rs = [fleet.Review(dict(pr(i), reviewers=[{"id": "me-id", "vote": 0}]), "me-id") for i in ids]
        for r in rs:
            r.items = {9}
        s = fleet.Snapshot(at=clock[0], prs=rs, agents_=agents or {})
        s.groups = fleet.groups(rs)
        started.clear()
        pilot.tick(s)
        return [k for _, k in started], s.auto

    assert tick(0, 1) == ([], {"fleet-pr-1": ("⏳ venter på flere PRer", "dim")})
    assert tick(170, 1, 2)[0] == []  # the second PR: a group now, waiting anew
    assert tick(170, 1, 2)[0] == []
    assert tick(20, 1, 2)[0] == ["fleet-wi-9"]
    assert tick(600, 1, 2) == ([], {})
    assert tick(0, 1, 2, 3)[0] == []
    assert tick(200, 1, 2, 3)[0] == ["fleet-wi-9"]  # a late one: again, not «ga opp»
    assert tick(600, 1, 3) == ([], {})  # it shrank: nothing new to review

    (tmp_path / "autopilot.json").write_text("{}")
    assert tick(0, 1)[0] == []
    assert tick(200, 1)[0] == ["fleet-pr-1"]  # alone after the wait
    at_work = {"fleet-pr-1-review": "working"}
    tick(600, 1, 2, agents=at_work)
    got, chips = tick(200, 1, 2, agents=at_work)
    assert got == [] and "!1" in chips["fleet-wi-9"][0]  # both would write !1's draft
    assert tick(15, 1, 2, agents={"fleet-pr-1-review": "done"})[0] == ["fleet-wi-9"]
