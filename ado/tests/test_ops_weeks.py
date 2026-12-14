# ops: tiltak live in weekly iterations under Visense\Operations. Data is made up.

import datetime

from ado import load

ops = load("ops")
D = datetime.date


def test_week_name_shows_the_week():
    assert ops.week_name(D(2026, 12, 17)) == "Uke 51 2026 (14.–20. des)"
    assert ops.week_name(D(2026, 12, 31)) == "Uke 53 2026 (28. des–3. jan)"
    assert ops.week_name(D(2027, 1, 3)) == "Uke 53 2026 (28. des–3. jan)"  # ISO year
    assert ops.week_name(D(2027, 1, 4)) == "Uke 1 2027 (4.–10. jan)"


def test_week_monday_reads_the_path_back():
    assert ops.week_monday(ops.week_path(D(2026, 12, 17))) == D(2026, 12, 14)
    assert ops.week_monday("Visense\\Sprint 20") is None
    assert ops.week_monday(None) is None


class Fake:
    """api() stand-in: an iteration tree and a list of open tiltak; records writes."""

    def __init__(self, weeks=(), items=()):
        self.weeks, self.items, self.calls = list(weeks), list(items), []

    def __call__(self, path, body=None, method=None, ctype=None, project=ops.PROJECT):
        self.calls.append((method, path, body, project))
        if path.startswith("wit/classificationnodes/Iterations/Operations?"):
            return {"children": [{"name": n} for n in self.weeks]}
        if path == "wit/classificationnodes/Iterations/Operations" and method == "POST":
            self.weeks.append(body["name"])
            return {"identifier": "guid-" + body["name"]}
        if path == "wit/wiql":
            return {"workItems": [{"id": f["System.Id"]} for f in self.items]}
        if path == "wit/workitemsbatch":
            return {"value": [{"fields": f} for f in self.items]}
        return {"id": 99}

    def writes(self, kind):
        return [c for c in self.calls if c[0] in ("POST", "PATCH", None) and kind in c[1] and c[2] is not None]


def setup(monkeypatch, fake, now):
    monkeypatch.setattr(ops, "api", fake)
    monkeypatch.setattr(ops, "today", lambda: now)
    monkeypatch.setattr(ops, "_weeks", set())


def test_new_week_is_created_with_dates_and_given_to_the_team(monkeypatch):
    fake = Fake()
    setup(monkeypatch, fake, D(2026, 12, 14))
    assert ops.ensure_week(D(2026, 12, 18)) == "Visense\\Operations\\Uke 51 2026 (14.–20. des)"
    node = next(c for c in fake.calls if c[1] == "wit/classificationnodes/Iterations/Operations")
    assert node[2]["attributes"] == {"startDate": "2026-12-14T00:00:00Z", "finishDate": "2026-12-20T00:00:00Z"}
    team = next(c for c in fake.calls if c[1] == "work/teamsettings/iterations")
    assert team[2] == {"id": "guid-Uke 51 2026 (14.–20. des)"} and team[3] == "Visense/Operations"
    n = len(fake.calls)
    ops.ensure_week(D(2026, 12, 15))  # same week: cached, no calls
    assert len(fake.calls) == n


def test_existing_week_is_not_created_again(monkeypatch):
    fake = Fake(weeks=["Uke 51 2026 (14.–20. des)"])
    setup(monkeypatch, fake, D(2026, 12, 14))
    ops.ensure_week(D(2026, 12, 18))
    assert [c for c in fake.calls if c[0] == "POST"] == []


def test_tiltak_goes_in_its_due_week_without_parent(monkeypatch):
    fake = Fake()
    setup(monkeypatch, fake, D(2026, 12, 11))
    monkeypatch.setattr(ops, "resolve", lambda *a: None)
    ops.create_issue({"tittel": "Ring Jone", "eier": "", "frist": "Ikke satt"}, "Ring Jone",
                     D(2026, 12, 18), {}, "test")
    body = next(c[2] for c in fake.calls if c[1] == "wit/workitems/$Issue")
    vals = {o["path"]: o["value"] for o in body}
    assert vals["/fields/System.IterationPath"].endswith("Uke 51 2026 (14.–20. des)")
    assert "/relations/-" not in vals


def test_roll_moves_open_tiltak_out_of_weeks_that_are_over(monkeypatch):
    old = ops.week_path(D(2026, 12, 7))
    now = ops.week_path(D(2026, 12, 14))
    fake = Fake(weeks=["Uke 51 2026 (14.–20. des)", "Uke 52 2026 (21.–27. des)"], items=[
        {"System.Id": 1, "System.Title": "gammel uke", "System.IterationPath": old},
        {"System.Id": 2, "System.Title": "ingen uke", "System.IterationPath": "Visense"},
        {"System.Id": 3, "System.Title": "frist senere", "System.IterationPath": old,
         "Microsoft.VSTS.Scheduling.DueDate": "2026-12-23T00:00:00Z"},
        {"System.Id": 4, "System.Title": "denne uken", "System.IterationPath": now},
    ])
    setup(monkeypatch, fake, D(2026, 12, 16))
    assert len(ops.roll(dry=True)) == 3 and not [c for c in fake.calls if c[0] == "PATCH"]
    ops.roll()
    moved = {int(c[1].rsplit("/", 1)[1]): c[2][0]["value"] for c in fake.calls if c[0] == "PATCH"}
    assert moved == {1: now, 2: now, 3: ops.week_path(D(2026, 12, 21))}
