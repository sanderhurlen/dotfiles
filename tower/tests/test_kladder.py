"""Outlook-kladdene følger tower, og tower følger det jeg gjør med dem i Outlook."""

from __future__ import annotations

import dataclasses

import pytest

from tower.config import lag_kanaler
from tower.kanal import Kladd, kladdtekst
from tower.tests.conftest import NORDLYS, gjør, mitt_svar, ny_melding, poll, ro

TEKST = "Hei\n\nDet passer.\n\n--\nSander\nVisense"  # FalskRunner sitt utkast


class Outlook:
    """Mock-mailkanalen med kladder i minnet, slik MailKanal med ekte Graph oppfører seg."""

    def __init__(self, ekte) -> None:
        self.ekte, self.navn = ekte, ekte.navn
        self.mappe: dict[str, Kladd] = {}
        self.n = 0

    async def hent(self):
        return await self.ekte.hent()

    def fjernede(self):
        return self.ekte.fjernede()

    def kladder(self):
        return dict(self.mappe)

    async def lag_kladd(self, tråd_id, tekst):
        self.n += 1
        k = Kladd(f"k{self.n}", f"https://owa/k{self.n}", kladdtekst(tekst))
        self.mappe[k.id] = k
        return k

    async def slett_kladd(self, kladd_id):
        self.mappe.pop(kladd_id, None)

    def tekster(self) -> list[str]:
        return [k.tekst for k in self.mappe.values()]


@pytest.fixture
def lag(start, config):
    def lag():
        outlook = Outlook(lag_kanaler(config)[0])
        return start(kanaler=[outlook], graph=("mail",)), outlook
    return lag


async def test_klart_utkast_blir_én_kladd(lag):
    m, outlook = lag()
    await poll(m)
    assert outlook.tekster() == [TEKST] and m.rader[NORDLYS].utkast.lenke == "https://owa/k1"
    await poll(m)
    assert list(outlook.mappe) == ["k1"]  # uendret: ingen ny kladd


async def test_regenerering_erstatter_kladden(lag):
    m, outlook = lag()
    await poll(m)
    await gjør(m, NORDLYS, "utkast", "kortere")
    assert list(outlook.mappe) == ["k2"] and outlook.tekster() == [TEKST]


async def test_avvis_sletter_kladden(lag):
    m, outlook = lag()
    await poll(m)
    await gjør(m, NORDLYS, "avvis")
    assert outlook.mappe == {}


async def test_ny_melding_erstatter_kladden(lag, config):
    m, outlook = lag()
    await poll(m)
    ny_melding(config, NORDLYS, "ny", "ERP: og en ting til")
    await poll(m)
    assert list(outlook.mappe) == ["k2"] and m.db.versjoner(NORDLYS)[-1].kladd == "k2"


async def test_redigert_i_outlook_blir_min_redigering(lag):
    m, outlook = lag()
    await poll(m)
    outlook.mappe["k1"] = dataclasses.replace(outlook.mappe["k1"], tekst="Hei\n\nTorsdag passer.")
    await poll(m)
    u = m.rader[NORDLYS].utkast
    assert (u.tekst, u.gjeldende) == (TEKST, "Hei\n\nTorsdag passer.")
    assert list(outlook.mappe) == ["k1"]  # ikke erstattet av tower


async def test_slettet_i_outlook_avviser_tråden(lag):
    m, outlook = lag()
    await poll(m)
    outlook.mappe.clear()
    await poll(m)
    assert m.rader[NORDLYS].status == "triagert"  # kan være sending på vei
    await poll(m)
    assert m.rader[NORDLYS].status == "avvist" and outlook.mappe == {}


async def test_sendt_fra_outlook_gir_kurator_diff(lag, config):
    m, outlook = lag()
    await poll(m)
    outlook.mappe["k1"] = dataclasses.replace(outlook.mappe["k1"], tekst="Hei\n\nDet passer fint.")
    await poll(m)
    outlook.mappe.clear()
    mitt_svar(config, NORDLYS, "Hei\n\nDet passer fint.")
    await poll(m)
    u = m.db.versjoner(NORDLYS)[0]
    assert (m.rader[NORDLYS].status, u.status, u.gjeldende) == ("besvart", "sendt", "Hei\n\nDet passer fint.")
    assert m.db.con.execute("SELECT sendt_versjon, sendt FROM kurator").fetchall() == [(1, "Hei\n\nDet passer fint.")]
    assert outlook.mappe == {}


async def test_kladder_røres_ikke_før_kanalen_er_hentet(lag):
    m, outlook = lag()
    await poll(m)
    await m.stopp()
    m, outlook2 = lag()  # omstart: Trådene er ikke hentet ennå
    outlook2.mappe = outlook.mappe
    m.utløs_kladder()
    await ro(m)
    assert list(outlook2.mappe) == ["k1"]
    await poll(m)
    assert list(outlook2.mappe) == ["k1"] and m.rader[NORDLYS].utkast.kladd == "k1"
