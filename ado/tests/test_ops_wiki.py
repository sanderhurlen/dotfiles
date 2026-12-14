# ops: the referat is a wiki page per meeting, and a meeting with a page is closed. Data is made up.

import datetime

from ado import load

ops = load("ops")


class Wiki:
    def __init__(self, pages=None):
        self.pages, self.calls = pages, []

    def __call__(self, path, body=None, method=None, **kw):
        self.calls.append((method, path, body))
        if method is None and body is None:
            if self.pages is None:
                raise RuntimeError("ADO 404: Wiki page ‘/Operations-møter’ could not be found.")
            return {"subPages": [{"path": f"/Operations-møter/{p}"} for p in self.pages]}
        if method == "PUT" and "%2F" in path.split("path=")[1].replace("/", "%2F")[3:]:
            return {"remoteUrl": "https://wiki/" + path.rsplit("%2F", 1)[-1]}
        return {}


def test_held_reads_meeting_dates_from_the_pages(monkeypatch):
    monkeypatch.setattr(ops, "api", Wiki(["2026-12-04", "2026-12-11", "Notater"]))
    assert ops.held() == {datetime.date(2026, 12, 4), datetime.date(2026, 12, 11)}


def test_no_folder_means_no_meetings(monkeypatch):
    monkeypatch.setattr(ops, "api", Wiki(None))
    assert ops.held() == set()


def test_referat_creates_the_folder_then_the_page(monkeypatch):
    w = Wiki(None)
    monkeypatch.setattr(ops, "api", w)
    ops.write_referat(datetime.date(2026, 12, 11), "<p>hei</p>")
    puts = [(c[1], c[2]) for c in w.calls if c[0] == "PUT"]
    assert puts[0][0].endswith("path=/Operations-m%C3%B8ter") and "content" in puts[0][1]
    assert puts[1] == ("wiki/wikis/VisSense.wiki/pages?path=/Operations-m%C3%B8ter/2026-12-11", {"content": "<p>hei</p>"})


def test_igjen_replaces_the_page(monkeypatch):
    w = Wiki([])
    monkeypatch.setattr(ops, "api", w)
    ops.write_referat(datetime.date(2026, 12, 11), "x", again=True)
    assert [c[0] for c in w.calls] == [None, "DELETE", "PUT"]
