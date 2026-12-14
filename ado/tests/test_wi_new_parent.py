# wi new -p: area and sprint come from the parent, as with "+" on the board. Data is made up.

from ado import load

wi = load("wi")


def parent(monkeypatch, fields):
    monkeypatch.setattr(wi, "raw_item", lambda id: {"id": id, "fields": fields})


def test_area_and_sprint_from_parent(monkeypatch):
    parent(monkeypatch, {"System.AreaPath": "P\\Logit", "System.IterationPath": "P\\Sprint 3"})
    ops, did = wi.inherited(7, set())
    assert ops == [wi.field("System.AreaPath", "P\\Logit"),
                   wi.field("System.IterationPath", "P\\Sprint 3")]
    assert did == ["area/sprint fra parent"]


def test_field_flag_wins(monkeypatch):
    parent(monkeypatch, {"System.AreaPath": "P\\Logit", "System.IterationPath": "P\\Sprint 3"})
    ops, _ = wi.inherited(7, {"System.AreaPath"})
    assert ops == [wi.field("System.IterationPath", "P\\Sprint 3")]


def test_nothing_to_copy(monkeypatch):
    parent(monkeypatch, {})
    assert wi.inherited(7, set()) == ([], [])
