"""chores' audits, what a run on some repos does to the saved state, and fleet's chores tab."""

import json
import subprocess
import time

import pytest

from ado import load


@pytest.fixture
def chores(tmp_path, monkeypatch):
    c = load("chores")
    monkeypatch.setattr(c, "OUT", str(tmp_path / "out"))
    monkeypatch.setattr(c, "STATE", str(tmp_path / "out" / "chores.json"))
    monkeypatch.setattr(c, "ROOTS", [str(tmp_path / "root")])
    return c


@pytest.fixture
def repo(tmp_path):
    """repo("a", {"README.md": "x"}) → its path, one commit with those files."""
    def make(name, files):
        d = tmp_path / "root" / name
        d.mkdir(parents=True)
        for f, text in files.items():
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_text(text)
        for args in (["init", "-q", "-b", "main"], ["config", "user.email", "me@x.no"], ["config", "user.name", "me"],
                     ["add", "-A", "-f"], ["-c", "commit.gpgsign=false", "commit", "-q", "-m", "x"]):
            subprocess.run(["git", "-C", str(d), *args], check=True)
        return str(d)
    return make


def test_a_run_on_one_repo_replaces_its_row_and_keeps_when_the_full_run_was(chores):
    row = lambda n, st: {"repo": n, "path": f"/{n}", "status": st, "text": "\033[31mx\033[0m"}
    chores.save("mise", [row("a", "warn")], part=True)
    assert chores.load_state() == {}  # no full run to put it in
    chores.save("mise", [row("a", "warn"), row("b", "ok")])
    at = chores.load_state()["mise"]["at"] = "2026-01-01T00:00:00+01:00"
    state = chores.load_state()
    state["mise"]["at"] = at
    with open(chores.STATE, "w") as f:
        json.dump(state, f)
    chores.save("mise", [row("a", "ok")], part=True)
    got = chores.load_state()["mise"]
    assert got["at"] == at and [(r["repo"], r["status"], r["text"]) for r in got["repos"]] == [("a", "ok", "x"), ("b", "ok", "x")]


def test_hygiene_finds_env_files_and_a_checkout_without_its_files(chores, repo):
    d = repo("a", {"README.md": "", "CLAUDE.md": "", "app/.env.prod": "", "app/.env.example": ""})
    r = chores.hygiene_one(("a", d))
    assert (r["status"], r["findings"]) == ("bad", ["i git: app/.env.prod"])
    d = repo("b", {"README.md": "", "CLAUDE.md": "", "x": ""})
    assert chores.hygiene_one(("b", d))["status"] == "ok"
    subprocess.run("rm README.md CLAUDE.md x", shell=True, cwd=d, check=True)
    assert "3 av 3 slettet" in chores.hygiene_one(("b", d))["findings"][0]


def test_vuln_counts_an_advisory_once_and_never_calls_a_failed_check_ok(chores, repo, monkeypatch):
    d = repo("a", {"pnpm-lock.yaml": "", "src/x.sln": ""})
    adv = lambda sev, pkg, id: {"severity": sev, "module_name": pkg, "github_advisory_id": id, "id": 1}
    hit = {"id": "Json", "vulnerabilities": [{"severity": "High", "advisoryurl": "https://x/G3"}]}
    answers = {"pnpm": {"advisories": {"1": adv("low", "a", "G1"), "2": adv("critical", "b", "G2")}},
               "dotnet": {"projects": [{"frameworks": [{"transitivePackages": [hit]}]}] * 2}}
    monkeypatch.setattr(chores, "run_json", lambda argv, cwd: answers[argv[0]])
    r = chores.vuln_one(("a", d))
    assert (r["status"], r["counts"], r["packages"]) == ("bad", {"critical": 1, "high": 1, "low": 1}, ["b", "Json", "a"])
    answers.update(pnpm={"advisories": {}}, dotnet={"problems": [{"level": "error", "text": "no assets"}]})
    r = chores.vuln_one(("a", d))
    assert r["status"] == "fail" and "no assets" in r["text"]
    answers["pnpm"] = {"error": {"message": "offline"}}
    assert "offline" in chores.vuln_one(("a", d))["text"]


def test_stats_and_urls(chores, repo):
    r = chores.stats_one(("a", repo("a", {"x": ""})))
    assert (r["weeks"], r["commits30"], r["mine30"], r["branches"], r["worktrees"]) == ([0] * 11 + [1], 1, 1, 1, 0)
    assert chores.spark([0, 1, 8]) == "·▁█"
    assert chores.web_url("https://org@dev.azure.com/org/P/_git/r") == "https://dev.azure.com/org/P/_git/r"
    assert chores.web_url("git@github.com:me/r.git") == "https://github.com/me/r"


def test_the_tab_shows_findings_and_runs_an_audit_in_the_background(chores, repo, tmp_path, monkeypatch):
    fleet = load("fleet")
    monkeypatch.setattr(fleet, "chores", chores)
    monkeypatch.setattr(fleet, "OUT", chores.OUT)
    monkeypatch.setattr(chores, "status", lambda: [])
    d = repo("visense-a", {"README.md": "", ".env": ""})
    repo("new", {"x": ""})
    chores.save("stats", [chores.stats_one(("visense-a", d))])
    chores.save("hygiene", [chores.hygiene_one(("visense-a", d))])
    chores.save("vuln", [{"repo": "visense-a", "path": d, "status": "bad", "counts": {"high": 2}, "text": "2 høy · x"}])
    got = fleet.read_chores()
    text = lambda open_=(): "\n".join(fleet.plain(p) for p, _ in fleet.chores_lines(*got, open_, 1.0))
    assert "☣ 2 høy" in text() and "i git: .env" not in text()
    a = next(r for r in got[2] if r.name == "visense-a")
    assert "i git: .env" in text({a.key})
    assert [k for k, *_ in fleet.chores_menu(a)[1]] == ["a", "v", "h", "p", "s", "c"]  # no origin: nothing to open

    fake = tmp_path / "fake"
    fake.write_text("#!/bin/sh\nsleep 0.3\necho \"az: borte $*\"\nexit 3\n")
    fake.chmod(0o755)
    monkeypatch.setattr(fleet, "CHORES_BIN", str(fake))
    fleet.chores_menu(got[1][0])[1][0][2]()
    assert "kjører …" in text() and fleet.audits_done() == (0, [])
    with pytest.raises(RuntimeError):
        fleet.audit("vuln", "visense-a")  # the full run has it
    for _ in range(100):
        n, bad = fleet.audits_done()
        if n:
            break
        time.sleep(0.05)
    assert bad == ["✗ chores vuln: az: borte vuln"] and "kjører …" not in text()


def test_a_run_that_is_not_about_repos_says_how_it_went(chores, tmp_path, monkeypatch):
    launch = tmp_path / "launch"
    launch.mkdir()
    with open(launch / f"{chores.LABEL}chores-pipelines.plist", "wb") as f:
        chores.plistlib.dump({"Label": f"{chores.LABEL}chores-pipelines", "StartCalendarInterval": {"Hour": 11, "Minute": 0}}, f)
    monkeypatch.setattr(chores, "LAUNCH", str(launch))
    monkeypatch.setattr(chores, "launchctl", lambda label: {"running": False, "exit": 0})
    chores.save("pipelines", [], text="2 forslag")
    j, = chores.status()
    assert (j["status"], j["text"]) == ("ok", "2 forslag")
