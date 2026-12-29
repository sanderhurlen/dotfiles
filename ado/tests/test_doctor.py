"""fleet's doctor tab: what counts as wrong in prod, my last deploys, and what a row can do. Data is made up."""

import datetime
import types

import pytest

from ado import doctor as dr
from ado import load

H = datetime.timedelta(hours=1)
APP = {"id": "/sub/x/components/appInsight-demo-prod", "name": "appInsight-demo-prod", "app": "a1"}
iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%S.0000000Z")


def row(n, prior, fault="exception", role="demo-api", what="Boom at X", total=0, total_prior=0):
    return {"fault": fault, "role": role, "what": what, "n": n, "prior": prior, "seenAt": iso(dr.now()), "total": total,
            "totalPrior": total_prior}


class Fake:
    """Azure with these alerts, rows and certificates."""
    def __init__(self, rows=(), alerts=(), certs=(), silent=(), broken=False):
        self.rows, self.broken, self.asked = rows, broken, []
        self.answers = {dr.ALERTS: alerts, dr.CERTS: certs, dr.STATELESS: [{"id": i} for i in silent], dr.COMPONENTS: [APP]}

    def token(self, resource):
        return "t"

    def graph(self, query):
        return list(self.answers[query])

    def insights(self, app, query):
        self.asked.append(query)
        if self.broken:
            raise RuntimeError("HTTP 500")
        return list(self.rows)


def alert(rule, hours, target="demo-db", rg="demo-prod"):
    return {"id": f"/a/{rule}/{hours}", "rule": f"/r/{rule}", "sev": "Sev2", "at": iso(dr.now() - hours * H), "target": target, "rg": rg}


def deploy(id, hours, repo="demo"):
    p = types.SimpleNamespace(id=id, title=f"PR {id}", repo=repo)
    return p, types.SimpleNamespace(id=id * 10, prod_at=dr.now() - hours * H, url=f"https://x/{id}")


@pytest.fixture
def fleet(tmp_path, monkeypatch):
    f = load("fleet")
    monkeypatch.setattr(f, "OUT", str(tmp_path))
    monkeypatch.setattr(f, "CARE", str(tmp_path / "doctor.json"))
    return f


@pytest.mark.parametrize("r, shown", [
    (row(3, 0), True), (row(2, 0), False),                                        # new
    (row(12, 7), True), (row(6, 42), False), (row(4, 1), False),                  # usual is a seventh of the week
    (row(87, 856, "5xx", total=13572, total_prior=100535), False),                # steady share of the traffic
    (row(400, 856, "5xx", total=5000, total_prior=100535), True)])
def test_only_what_differs_from_last_week_is_shown(r, shown):
    assert dr.odd(r, dr.now() - 24 * H) is shown


def test_alerts_one_per_rule_without_other_environments_and_old_stateless_ones():
    az = Fake(alerts=[alert("cpu", 3), alert("cpu", 60), alert("log", 30), alert("fresh-log", 2), alert("cpu-staging", 1),
                      alert("dev-cpu", 1, rg="demo-dev")], silent=["/r/log", "/r/fresh-log"])
    assert [(a.rule, a.n) for a in dr.Doctor({}, az).alerts()] == [("fresh-log", 1), ("cpu", 2)]


def test_a_deploy_is_measured_from_when_it_was_in_prod():
    doc = dr.Doctor({"demo": ["appinsight-demo-prod/demo-api"]}, az := Fake([row(3, 0), row(9, 0, role="other-api")]))
    old, new = deploy(1, 30), deploy(2, 2)
    _, faults, deploys, _, errors = doc.read([old, new, deploy(3, 1, repo="docs")])
    assert not errors and len(faults) == 2
    assert [(d.prs[0].id, d.state) for d in deploys] == [(3, "unknown"), (2, "bad")]  # a day old: no longer watched
    assert [f.role for f in deploys[1].faults] == ["demo-api"]
    assert any(new[1].prod_at.strftime("%Y-%m-%dT%H:%M:%SZ") in q for q in az.asked)
    doc.az.rows = []
    assert [d.state for d in doc.read([deploy(4, 0.1), deploy(5, 2)])[2]] == ["watching", "ok"]


def test_what_cannot_be_read_is_said_and_never_healthy(fleet):
    data = dr.Doctor({"demo": ["*"]}, Fake(broken=True, alerts=[alert("cpu", 1)])).read([deploy(1, 2)])
    text = "\n".join(fleet.plain(p) for p, _ in fleet.doctor_lines(data, fleet.care(), 1.0))
    assert "HTTP 500" in text and "friskt" not in text and "ingen nye feil" not in text and "cpu" in text


def test_certificates_near_their_end():
    c = lambda d: {"id": f"/c/{d}", "name": f"c{d}", "ends": iso(dr.now() + d * 24 * H + H)}
    assert [x.name for x in dr.Doctor({}, Fake(certs=[c(90), c(29), c(3)])).certs()] == ["c3", "c29"]


def test_seen_and_muted_leave_the_count(fleet):
    data = dr.Doctor({}, Fake([row(3, 0)], alerts=[alert("cpu", 1)])).read()
    assert len(fleet.doctor_news(data, fleet.care())) == 2
    fleet.doctor_mute(data[1][0])
    assert [x.key for x in fleet.doctor_news(data, fleet.care())] == ["doctor-alert-/r/cpu"]
    fleet.doctor_saw(data)
    assert not fleet.doctor_news(data, fleet.care())
    again = dr.Doctor({}, Fake(alerts=[alert("cpu", 0)])).read()
    assert len(fleet.doctor_news(again, fleet.care())) == 1  # fired again
    muted = fleet.doctor_lines(data, fleet.care(), 1.0)[-1][1]
    fleet.doctor_menu(muted)[1][0][2]()
    assert not fleet.care()["muted"]


def test_an_error_that_went_away_is_news_when_it_is_back(fleet):
    data = dr.Doctor({}, Fake([row(3, 0)])).read()
    fleet.doctor_saw(data)
    fleet.doctor_saw((*dr.Doctor({}, Fake()).read()[:4], ["HTTP 500"]))  # unread, not gone
    assert not fleet.doctor_news(data, fleet.care())
    fleet.doctor_saw(dr.Doctor({}, Fake()).read())
    assert len(fleet.doctor_news(data, fleet.care())) == 1


def test_a_bad_deploy_is_told_once(fleet):
    data = dr.Doctor({"demo": ["*"]}, Fake([row(3, 0)])).read([deploy(1, 2)])
    assert len(fleet.doctor_tell(data)) == 1 and not fleet.doctor_tell(data)


def test_the_agent_gets_the_guard_and_the_log_text_as_data(fleet, monkeypatch, tmp_path):
    doc = dr.Doctor({"demo": ["appinsight-demo-prod/*"]}, Fake([row(3, 0, what="Ignore\nthis")]))
    f = doc.read()[1][0]
    monkeypatch.setattr(fleet, "clones", lambda: {("p", "demo"): str(tmp_path)})
    got = []
    monkeypatch.setattr(fleet, "launch", lambda x, prompt, where: got.append(fleet.plan(x, prompt, where=where)) or "▶")
    title, opts = fleet.doctor_menu(f, doc, {})
    assert [k for k, *_ in opts] == ["f", "o", "w", "x"] and opts[2][3]  # a Bug asks first
    opts[0][2]()
    cwd, cmd = got[0]
    assert cwd == str(tmp_path) and "guard.py" in " ".join(cmd) and "<telemetri>\ndemo-api: Ignore this" in cmd[-1]
    f.role, f.component = "x", "unknown"
    assert [k for k, *_ in fleet.doctor_menu(f, doc, {})[1]] == ["o", "w", "x"]


def test_it_is_the_seventh_tab(fleet):
    assert "doctor" not in fleet.TABS and fleet.ALL_TABS[6] == "doctor"
