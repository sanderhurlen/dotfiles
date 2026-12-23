# standup against the fake ADO: one sprint team, an item done since the last workday, a
# PR waiting for review, one stuck in Doing, one blocked, one without an owner.

import datetime
import json

import pytest
from conftest import item

from ado import load

PR_LINK = "vstfs:///Git/PullRequestId/proj-id%2frepo-id%2f{}"


def iso(days_ago):
    t = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def w(id, title, state, who="kari@example.com", changed=0, sprint=True, preds=(), prs=(), type="Issue"):
    raw = item(id, title, state, type, assigned=who)
    raw["fields"].update({"Microsoft.VSTS.Common.StateChangeDate": iso(changed), "System.CreatedDate": iso(changed),
                          "System.AreaPath": "Demo\\Logit",
                          "System.IterationPath": "Demo\\Sprint 9" if sprint else "Demo"})
    if raw["fields"].get("System.AssignedTo"):
        raw["fields"]["System.AssignedTo"]["displayName"] = "Kari Nordmann"
    raw["relations"] = [{"rel": "System.LinkTypes.Dependency-Reverse", "url": f"https://x/_apis/wit/workItems/{p}"}
                        for p in preds] + [{"rel": "ArtifactLink", "url": PR_LINK.format(p)} for p in prs]
    return raw


def team(ado, items):
    today = datetime.date.today()
    ado.on("GET", r"/_apis/teams", {"value": [{"name": "Team Logit", "projectName": "Demo"}]})
    ado.on("GET", r"/Demo/Team%20Logit/_apis/work/teamsettings/teamfieldvalues",
           {"values": [{"value": "Demo\\Logit", "includeChildren": True}]})
    ado.on("GET", r"/Demo/Team%20Logit/_apis/work/teamsettings/iterations", {"value": [{
        "name": "Sprint 9", "path": "Demo\\Sprint 9",
        "attributes": {"startDate": f"{today - datetime.timedelta(days=7)}T00:00:00Z",
                       "finishDate": f"{today + datetime.timedelta(days=7)}T00:00:00Z"}}]})
    ado.on("POST", r"/Demo/_apis/wit/wiql", {"workItems": [{"id": i["id"]} for i in items]})
    ado.on("POST", r"/_apis/wit/workitemsbatch",
           lambda body: {"value": [i for i in items if i["id"] in body["ids"]]})


def test_sprint_team(ado, run):
    team(ado, [w(1, "Eksport ferdig", "Done", changed=0, prs=[50]),
               w(2, "Gammel Doing", "Doing", changed=10, prs=[51]),
               w(3, "Venter på 2", "To Do", preds=[2]),
               w(4, "Ingen tar meg", "To Do", who=None),
               w(5, "Backlog uten eier", "To Do", who=None, sprint=False, changed=30)])
    ado.on("GET", r"/proj-id/_apis/git/pullrequests/51", {
        "pullRequestId": 51, "title": "Gjør ferdig gammel", "status": "active", "isDraft": False,
        "repository": {"name": "app", "id": "repo-id", "project": {"name": "Demo", "id": "proj-id"}},
        "sourceRefName": "refs/heads/feat/x", "targetRefName": "refs/heads/main", "mergeStatus": "succeeded",
        "createdBy": {"uniqueName": "ola@example.com", "displayName": "Ola Hansen"},
        "creationDate": iso(5), "reviewers": []})
    ado.on("GET", r"/Demo/_apis/policy/evaluations", {"value": []})
    r = run("standup", "logit")
    assert r.returncode == 0, r.stderr
    out = r.stdout
    assert "Team Logit · Sprint 9" in out and "1/4" in out  # done/total in the sprint
    assert "#1" in out and "Eksport ferdig" in out and "!50" in out
    assert "!51" in out and "Ola · klar" in out  # no blocking policy left: ready, whoever reviews
    today = datetime.date.today()
    workdays = sum((today - datetime.timedelta(days=i)).weekday() < 5 for i in range(10))
    assert "Gammel Doing" in out and f"Doing {workdays} d (> 2)" in out  # workdays, not days
    assert "blokkert av #2" in out
    assert "Ingen tar meg" in out and "Backlog uten eier" not in out


def test_quiet_team(ado, run):
    team(ado, [w(1, "Rolig", "To Do")])
    r = run("standup", "logit")
    assert r.returncode == 0, r.stderr
    assert "Ingen unntak" in r.stdout


def test_unknown_team(ado, run):
    team(ado, [])
    r = run("standup", "nope")
    assert r.returncode == 1 and "no team matches" in r.stderr


def my_day(ado):
    ado.on("GET", r"/_apis/connectionData", {"authenticatedUser": {
        "id": "me-id", "properties": {"Account": {"$value": "me@example.com"}}}})
    team(ado, [])
    items = [w(1, "Eksport ferdig", "Done", prs=[50]), w(5, "Planlagt", "To Do"), w(2, "Gammel Doing", "Doing", changed=10),
             w(3, "Venter på 9", "Doing", preds=[9]), w(4, "Fersk", "Doing"), w(9, "Ikke min", "To Do")]
    ado.on("POST", r"/demo/_apis/wit/wiql", {"workItems": [{"id": i} for i in (1, 2, 3, 4, 5)]})
    ado.on("POST", r"/_apis/wit/workitemsbatch", lambda body: {"value": [i for i in items if i["id"] in body["ids"]]})
    ado.on("GET", r"/demo/_apis/git/pullrequests", {"value": [{
        "pullRequestId": 51, "title": "Uten item", "isDraft": False, "mergeStatus": "conflicts",
        "repository": {"name": "app", "id": "r", "project": {"name": "Demo", "id": "p"}},
        "creationDate": iso(0), "reviewers": []}]})
    ado.on("GET", r"/Demo/_apis/policy/evaluations", {"value": []})


def fake_claude(tmp_path, answer):
    """A `claude` that counts its calls and answers with this summary (None: fails)."""
    out = {"structured_output": answer} if answer else {"is_error": True, "result": "ikke logget inn"}
    exe = tmp_path / "bin" / "claude"
    exe.write_text(f"#!/bin/sh\ncat >> {tmp_path}/asked\necho >> {tmp_path}/calls\ncat <<'X'\n{json.dumps(out)}\nX\n")
    exe.chmod(0o755)


def test_the_summary_is_on_top_written_once_and_never_in_the_way(ado, run, tmp_path):
    my_day(ado)
    fake_claude(tmp_path, None)
    r = run("standup", "meg")
    assert r.returncode == 0 and "ikke logget inn" in r.stderr and r.stdout.startswith("Ferdig siden")
    fake_claude(tmp_path, {"gjort": "Eksporten er\nferdig.", "gjor": "Venter på en annen.", "skal": ""})
    for _ in range(2):
        r = run("standup", "meg")
        assert r.stdout.startswith("Gjort: Eksporten er ferdig.\nGjør nå: Venter på en annen.\n\nFerdig siden")
    assert len((tmp_path / "calls").read_text()) == 2  # the failed one and one; the same list isn't written again
    assert "#5 Planlagt" in (tmp_path / "asked").read_text()


def test_when_the_summary_is_written_again(tmp_path, monkeypatch):
    st = load("standup")
    monkeypatch.setattr(st, "SUMMARY", str(tmp_path / "s.json"))
    secs = lambda tail: [("I gang", [st.Line("▸", "cyan", "#1", "x", tail, "")])]
    got = {"day": datetime.date.today().isoformat(), "print": st.fingerprint(secs("1 d")), "at": 1.0, "parts": {"gjort": "x"}}
    assert st.summary_due(secs("1 d"), {}) and not st.summary_due([], {})
    assert not st.summary_due(secs("2 d"), got)  # only a day older
    assert st.summary_due(secs("2 d · bygg ✗"), got)
    assert not st.summary_due(secs("bygg ✗"), got | {"at": st.time.time()})
    for day, kept in ((got["day"], True), ("2020-01-01", False)):
        (tmp_path / "s.json").write_text(json.dumps(got | {"day": day}))
        assert bool(st.saved_summary()) is kept


def test_only_mine(ado, run):
    my_day(ado)
    r = run("standup", "meg", "--uten")
    assert r.returncode == 0, r.stderr
    done, almost, stuck, going, planned = r.stdout.strip().split("\n\n")
    assert "✓ #1 Eksport ferdig · !50" in done
    assert "!51 Uten item · app · konflikt" in almost  # my PRs count without a work item too
    assert "#2 Gammel Doing · Doing" in stuck and "#3 Venter på 9 · blokkert av #9" in stuck
    assert "#4 Fersk" in going and "Ikke min" not in r.stdout
    assert "#5 Planlagt" in planned


def test_fleets_tab_is_only_reached_by_its_number(monkeypatch):
    fleet = load("fleet")
    assert "standup" not in fleet.TABS and fleet.ALL_TABS[4] == "standup"
    line = fleet.standup.Line("▶", "yellow", "#2", "Gammel", "Doing 8 d", "https://x/2")
    text = lambda *a: "\n".join(fleet.plain(p) for p, _ in fleet.standup_lines(*a))
    assert "henter" in text([]) and "ingenting å melde" in text([], 1.0)
    assert "Gammel" in text([("Står fast", [line])], 1.0) and "borte" in text([("Står fast", [line])], 1.0, "borte")
    assert [k for k, *_ in fleet.standup_menu(line, [], {}, None)[1]] == ["o", "c", "s", "w"]
    got = {"at": 1.0, "parts": {"gjort": "ord " * 60, "gjor": "", "skal": "Merge."}}
    shown = text([("Står fast", [line])], 1.0, "", got, False, 80)
    assert "Skal gjøre  Merge." in shown and "Gjør nå" not in shown and max(map(len, shown.split("\n\n")[0].split("\n"))) <= 80
    assert "Claude skriver …" in text([("Står fast", [line])], 1.0, "", {}, True)
    with pytest.raises(RuntimeError):
        fleet.standup_copy(fleet.standup.summary_text({}))
