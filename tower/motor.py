"""Tower: henter mail og Teams, triagerer, skriver Utkast og lærer av svarene. Uten skjerm.

Fleet starter motoren og viser resultatet (se `innboks`); alt den gjør ligger i tower.db. Den stopper når fleet gjør
det, og bare én kjører om gangen.
"""

from __future__ import annotations

import asyncio
import fcntl
import os
import signal
import sqlite3
import subprocess
import sys
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from tower import config as cfg
from tower.agent import AgentFeil, Agenter, ClaudeRunner, Jobb, Runner
from tower.config import Config
from tower.db import AVVIST, BESVART, FEILET as K_FEILET, GAMMEL, UTSATT, VENTER, Db, Rad
from tower.kanal import Kanal, Kladd, Tråd, kladdtekst
from tower.kunnskapsbase import oppslag
from tower.kurator import KuratorJobb, commit_manuelt, kurater, skriv_og_commit
from tower.triage import triager
from tower.utkast import GENERERER, INNSPILL, KLART, Utkast, skriv_utkast

FERDIG = {BESVART, GAMMEL, AVVIST, UTSATT}  # ingen agenter
MAKS_AGENTER = 2


def nå_utc() -> datetime:
    return datetime.now(timezone.utc)


def macos_varsel(tittel: str, undertittel: str, tekst: str) -> None:
    """Notification Center via osascript, uten å vente på det."""
    subprocess.Popen(["osascript", "-e", "on run argv", "-e",
                      "display notification (item 3 of argv) with title (item 1 of argv) subtitle (item 2 of argv)",
                      "-e", "end run", tittel, undertittel, tekst],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def motpart(t: Tråd) -> str:
    m = next((m for m in reversed(t.meldinger) if not m.fra_meg), t.siste)
    return m.fra.navn


def venter_siden(t: Tråd) -> datetime | None:
    """Første Melding fra andre etter min siste, None når jeg har svart."""
    tid = None
    for m in reversed(t.meldinger):
        if m.fra_meg:
            break
        tid = m.tid
    return tid


def emne_kort(t: Tråd) -> str:
    """Chat uten topic: start av siste Melding (hvem det er står allerede)."""
    if t.emne_utledet:
        return " ".join(t.siste.tekst.split())[:60]
    return t.emne


class Motor:
    def __init__(self, config: Config, kanaler: list[Kanal], db: Db, runner: Runner,
                 nå: Callable[[], datetime] = nå_utc,
                 varsle: Callable[[str, str, str], object] = lambda *_: None) -> None:
        self.config, self.kanaler, self.db, self.runner, self.nå = config, kanaler, db, runner, nå
        self.varsle = varsle  # (tittel, undertittel, tekst) når triagen sier haster
        self.tråder: dict[str, Tråd] = {}
        self.rader: dict[str, Rad] = {}
        self.hentfeil: dict[str, str] = {}
        self._hentet: set[str] = set()  # kanaler hentet minst én gang: før det er ingen Kladd uønsket
        self._poll_lås, self._bestilling_lås = asyncio.Lock(), asyncio.Lock()
        self._kladd_lås = asyncio.Lock()  # Outlook-kladdene: én synk av gangen, inn eller ut
        self._kladd_venter = False
        self._savnet: dict[str, int] = {}  # Kladd-id → synker på rad den har vært borte uten at Tråden er besvart
        self._oppgaver: set[asyncio.Task] = set()
        self.agenter = Agenter(MAKS_AGENTER)
        self._triage_for: dict[str, str] = {}  # Tråd-id → Melding-id for køet/kjørende triage
        self._utkast_for: dict[str, int] = {}  # Tråd-id → versjon for køet/kjørende utkast
        self.kurator = Agenter(1)  # egen kø, én om gangen
        self._kurator_igjen = True  # feilede jobber får ett nytt forsøk per oppstart

    async def kjør(self, stopp: asyncio.Event) -> None:
        """Går til `stopp`. Pulsen fjernes til slutt, så fleet ser med en gang at ingen er her."""
        self.pulser()
        løkker = [asyncio.create_task(self.hvert(*l)) for l in (
            ("poll", self.config.poll_sekunder, self.poll), ("bestillinger", 0.5, self.utfør_bestillinger),
            ("puls", 5, self._puls))]
        try:
            await stopp.wait()
        finally:
            for l in løkker:
                l.cancel()
            await asyncio.gather(*løkker, return_exceptions=True)
            await self.stopp()
            self.db.slutt_puls()

    async def _puls(self) -> None:
        self.pulser()

    async def hvert(self, navn: str, sekunder: float, gjør: Callable[[], Awaitable[None]]) -> None:
        while True:
            try:
                await gjør()
                self.hentfeil.pop(navn, None)
            except Exception as e:  # neste runde prøver igjen
                self.hentfeil[navn] = str(e) or type(e).__name__
            await asyncio.sleep(sekunder)

    async def stopp(self) -> None:
        await self.agenter.stopp()
        await self.kurator.stopp()
        while self._oppgaver:  # en halv kladdesynk gir kladder tower ikke kjenner
            await asyncio.gather(*self._oppgaver, return_exceptions=True)
            await asyncio.sleep(0)  # gather av ferdige slipper ikke løkka til, og da tømmes _oppgaver aldri

    async def poll(self) -> None:
        """Henter fra alle kanaler og oppdaterer status i SQLite."""
        async with self._poll_lås:
            endret = False
            for kanal in self.kanaler:
                try:
                    tråder = await kanal.hent()
                except Exception as e:  # neste poll prøver igjen
                    self.hentfeil[kanal.navn] = str(e) or type(e).__name__
                    continue
                self.hentfeil.pop(kanal.navn, None)
                self._hentet.add(kanal.navn)
                for id in kanal.fjernede():  # slettet eller arkivert utenfor tower
                    endret |= self.glem(id)
                nå = self.nå()
                for t in tråder:
                    self.tråder[t.id] = t
                    self.rader[t.id] = self.db.registrer(t, nå, self.config.dager_for(t.kanal),
                                                         t.kanal in self.config.auto_utkast)
                    self.planlegg(t)
                    endret = True
                if self.har_kladder(kanal) and (kladder := kanal.kladder()) is not None:
                    endret |= await self.kladder_inn(kanal, kladder)
            for id in self.db.vekk(self.nå()):  # utsatt-tiden er ute
                self.rader[id] = self.db.rad(id)
                if id in self.tråder:
                    self.planlegg(self.tråder[id])
                endret = True
            if endret:
                self.lagre_aktive()
            self.planlegg_kurator()
            self.utløs_kladder()  # også når ingenting er endret: en feilet synk prøves igjen

    def glem(self, id: str) -> bool:
        """Tråden er borte fra innboksen: ventende agenter avbrytes."""
        if self.tråder.pop(id, None) is None:
            return False
        for nøkkel in (("triage", id), ("utkast", id)):
            if self.agenter.venter(nøkkel):
                self.agenter.avbryt(nøkkel)
        return True

    # Fleet leser `aktiv` og legger inn bestillinger (se `innboks`), motoren utfører dem

    def pulser(self) -> None:
        try:
            self.db.puls(self.nå(), self.hentfeil | ({"agenter": self.agenter.feil} if self.agenter.feil else {}))
        except sqlite3.OperationalError:  # opptatt: neste puls er 5 s unna
            pass

    def lagre_aktive(self) -> None:
        kanaler = {k.navn: k for k in self.kanaler if k.navn in self._hentet}
        rader = []
        for t in self.tråder.values():
            if (kanal := kanaler.get(t.kanal)) is None:
                continue
            lenke = kanal.lenke_til(t.id) if hasattr(kanal, "lenke_til") else None
            adresse = kanal.adresse(t.id) if hasattr(kanal, "adresse") else None
            rader.append((t.id, t.kanal, motpart(t), emne_kort(t), t.siste.tid.isoformat(),
                          v.isoformat() if (v := venter_siden(t)) else None, lenke, adresse))
        self.db.lagre_aktive(set(kanaler), rader)

    async def utfør_bestillinger(self) -> None:
        async with self._bestilling_lås:
            for id, tråd_id, melding_id, handling, arg in self.db.bestillinger():
                try:
                    feil = await self.utfør(tråd_id, melding_id, handling, arg)
                except Exception as e:
                    feil = str(e) or type(e).__name__
                self.db.bestilling_ferdig(id, feil)

    async def utfør(self, tråd_id: str, melding_id: str, handling: str, arg: str) -> str | None:
        """Én bestilling. Gir hvorfor ikke, eller None."""
        t, rad = self.tråder.get(tråd_id), self.rader.get(tråd_id)
        if t is None or rad is None:
            return "tråden er ikke i innboksen lenger"
        if rad.siste_melding_id != melding_id:
            return "det har kommet en ny melding"
        if handling == "arkiver":
            await self.arkiver(t)
            return None
        if rad.status in FERDIG:
            return "tråden er alt håndtert"
        if handling == "utkast":
            if rad.utkast and rad.utkast.status == GENERERER and rad.utkast.melding_id == melding_id:
                return "agenten skriver allerede"
            # Teams: utkastet som kom av seg selv var tomt eller ikke godt nok, så nå skal den lete og skrive noe
            auto = rad.triage and rad.triage.kategori == "svar" and t.kanal != "teams"
            self.regenerer(tråd_id, arg or ("" if auto else INNSPILL))
        elif handling == "triager":
            if not (ny := self.db.ny_triage(tråd_id)):
                return "triagen har ikke feilet"
            self.rader[tråd_id] = ny
            self.planlegg(t)
        elif handling in ("avvis", "utsett"):
            til = datetime.fromisoformat(arg) if handling == "utsett" else None
            self.rader[tråd_id] = self.db.utsett(tråd_id, til, self.nå()) if til else self.db.avvis(tråd_id, self.nå())
            self.planlegg(t)
        else:
            return f"ukjent handling: {handling}"
        self.utløs_kladder()
        return None

    async def arkiver(self, t: Tråd) -> None:
        """Ut av innboksen. Hvem det var fra huskes, så triagen vet hva jeg pleier å rydde."""
        rad = self.rader[t.id]
        await next(k for k in self.kanaler if k.navn == t.kanal).arkiver(t.id)
        avsender = next((m.fra.adresse for m in reversed(t.meldinger) if not m.fra_meg), "")
        foreslått = bool(rad.triage and rad.triage.rydd and rad.triage_melding_id == t.siste.id)
        self.db.arkivert(t.id, avsender, foreslått, self.nå())
        self.glem(t.id)
        self.lagre_aktive()

    def regenerer(self, tråd_id: str, instruks: str) -> None:
        """Ny versjon for siste Melding. Tom instruks = prøv igjen uten verktøy.

        `planlegg` køer den når triagen for siste Melding sier svar (straks, eller når triagen er ferdig).
        """
        t = self.tråder[tråd_id]
        self.db.nytt_utkast(tråd_id, t.siste.id, self.nå(), instruks or None)
        self.rader[tråd_id] = self.db.rad(tråd_id)
        self.planlegg(t)

    def skal_skrives(self, rad: Rad) -> bool:
        """Et Utkast skal lages nå: av seg selv i `auto_utkast`-kanalene, ellers bare når jeg har bedt om det."""
        u = rad.utkast
        return rad.trenger_utkast and (rad.kanal in self.config.auto_utkast or (
            u is not None and u.status == GENERERER and u.melding_id == rad.siste_melding_id))

    # Agentene

    def kunnskap(self, t: Tråd) -> str:
        return oppslag(self.config.kunnskapsbase, t, self.config.meg)

    def planlegg(self, t: Tråd) -> None:
        """Køer triage når Tråden har en ny Melding fra andre, og utkast når triagen sier svar.

        Jobber som ikke lenger trengs (ny Melding, svar utenfra) avbrytes.
        """
        rad = self.rader[t.id]
        nøkkel = ("triage", t.id)
        if not rad.trenger_triage:
            if self.agenter.venter(nøkkel):
                self.agenter.avbryt(nøkkel)
        elif not (self.agenter.venter(nøkkel) and self._triage_for.get(t.id) == t.siste.id):
            self._triage_for[t.id] = t.siste.id
            self.agenter.legg_i_kø(Jobb(nøkkel, f"triage {motpart(t).split()[0]}", lambda: self.kjør_triage(t)))

        nøkkel = ("utkast", t.id)
        if not self.skal_skrives(rad):
            if self.agenter.venter(nøkkel):
                self.agenter.avbryt(nøkkel)
            return
        u = rad.utkast
        if u is None or u.melding_id != t.siste.id:
            u = self.db.nytt_utkast(t.id, t.siste.id, self.nå())
            self.rader[t.id] = rad = self.db.rad(t.id)
        if self.agenter.venter(nøkkel) and self._utkast_for.get(t.id) == u.versjon:
            return
        self._utkast_for[t.id] = u.versjon
        self.agenter.legg_i_kø(Jobb(nøkkel, f"utkast {motpart(t).split()[0]}", lambda: self.kjør_utkast(t, u)))

    async def kjør_utkast(self, t: Tråd, u: Utkast) -> None:
        """Med instruks (regenerering): forrige versjon i prompten og lesetilgang via verktøy."""
        jobb = "regenerer" if u.instruks else "utkast"
        forrige = next((v.gjeldende for v in reversed(self.db.versjoner(t.id)) if v.versjon < u.versjon
                        and v.gjeldende), None) if u.instruks else None
        try:
            s = await skriv_utkast(self.runner, t, self.kunnskap(t), u.instruks, forrige,
                                   self.config.verktøy() if u.instruks else None)
        except AgentFeil as e:
            self.db.logg_kjøring(jobb, t.id, e.usd, self.nå(), feil=str(e))
            ny = self.db.lagre_utkast_feil(u, str(e), self.nå())
        else:
            self.db.logg_kjøring(jobb, t.id, s.usd, self.nå())
            sjekk = s.sjekk + ((f"{s.forkastet} kilde{'r' if s.forkastet > 1 else ''} utenfor tillatte kataloger "
                                "er fjernet fra Research",) if s.forkastet else ())
            ny = self.db.lagre_utkast(u, s.tekst, sjekk, self.nå(), s.research)
        if ny:
            self.rader[t.id] = self.db.rad(t.id)
        if self._utkast_for.get(t.id) == u.versjon:
            del self._utkast_for[t.id]
        self.utløs_kladder()

    async def kjør_triage(self, t: Tråd) -> None:
        try:
            triage, usd = await triager(self.runner, t, self.kunnskap(t),
                                        self.db.ryddet([m.fra.adresse for m in t.meldinger if not m.fra_meg]))
        except AgentFeil as e:
            self.db.logg_kjøring("triage", t.id, e.usd, self.nå(), feil=str(e))
            rad = self.db.lagre_triage_feil(t.id, t.siste.id, str(e), self.nå())
        else:
            self.db.logg_kjøring("triage", t.id, usd, self.nå())
            rad = self.db.lagre_triage(t.id, t.siste.id, triage, self.nå())
        if rad:
            self.rader[t.id] = rad
        if self._triage_for.get(t.id) == t.siste.id:
            del self._triage_for[t.id]
        if rad and rad.triage and rad.triage.haster and rad.status not in FERDIG:
            try:
                self.varsle("tower: haster", f"{motpart(t)} · {t.emne}", rad.triage.sammendrag)
            except Exception:  # varselet er pynt, triagen står uansett
                pass
        if rad:
            self.planlegg(self.tråder.get(t.id, t))  # svar → utkast
        self.utløs_kladder()

    def planlegg_kurator(self) -> None:
        """Køer ventende Kurator-jobber for Tråder vi kjenner (etter omstart: når første poll har hentet dem)."""
        status = (VENTER, K_FEILET) if self._kurator_igjen else (VENTER,)
        jobber = [j for j in self.db.kurator_jobber(*status) if j.tråd_id in self.tråder]
        if self._kurator_igjen and self.tråder:
            self._kurator_igjen = False
        for j in jobber:
            nøkkel = ("kurator", str(j.id))
            if not self.kurator.venter(nøkkel):
                t = self.tråder[j.tråd_id]
                self.kurator.legg_i_kø(Jobb(nøkkel, f"kurator {motpart(t).split()[0]}",
                                            lambda j=j: self.kjør_kurator(j)))

    async def kjør_kurator(self, jobb: KuratorJobb) -> None:
        """Mine endringer committes først, så skriver Kuratoren og committer. Sending påvirkes aldri."""
        t = self.tråder[jobb.tråd_id]
        rot, meg = self.config.kunnskapsbase, self.config.meg
        usd = 0.0
        try:
            await asyncio.to_thread(commit_manuelt, rot, meg)
            endringer, _, usd = await kurater(self.runner, t, jobb, self.db.versjoner(t.id), rot, meg,
                                                      self.nå())
            await asyncio.to_thread(skriv_og_commit, rot, endringer, emne_kort(t), t.id)
        except (AgentFeil, OSError, subprocess.CalledProcessError) as e:
            usd += getattr(e, "usd", 0.0)
            feil = (e.stderr or "").strip()[-200:] or str(e) if isinstance(e, subprocess.CalledProcessError) else str(e)
            self.db.logg_kjøring("kurator", t.id, usd, self.nå(), feil=feil)
            self.db.kurator_feil(jobb, feil, self.nå())
        else:
            self.db.logg_kjøring("kurator", t.id, usd, self.nå())
            self.db.kurator_ferdig(jobb, self.nå())

    # Outlook-kladdene (mail i `config.graph`): ett Utkast klart = én Kladd, begge veier

    def har_kladder(self, kanal: Kanal) -> bool:
        """Ekte Graph med kladder. Teams har ingen."""
        return kanal.navn in self.config.graph and hasattr(kanal, "lag_kladd")

    def ønsket_kladd(self, tråd_id: str) -> Utkast | None:
        """Versjonen som skal ligge i Outlook: siste klare, så lenge Tråden er aktiv eller utsatt.

        Under regenerering står forrige versjon til den nye er klar; utdatert (ny Melding) slettes med en gang.
        """
        rad = self.rader.get(tråd_id)
        if tråd_id not in self.tråder or rad is None or rad.status in (BESVART, GAMMEL, AVVIST):
            return None
        return next((v for v in reversed(self.db.versjoner(tråd_id)) if v.status == KLART), None)

    async def kladder_inn(self, kanal: Kanal, kladder: dict[str, Kladd]) -> bool:
        """Det jeg har gjort i Outlook: redigert (blir min redigering), sendt eller slettet (Tråden avvises).

        Borte uten at svaret synes ennå kan være sending på vei: slettet først når den er borte to synker på rad.
        """
        endret = False
        async with self._kladd_lås:
            for u in self.db.med_kladd(kanal.navn):
                if (k := kladder.get(u.kladd)) is not None:
                    self._savnet.pop(u.kladd, None)
                    if k.tekst != u.kladd_tekst:
                        self.db.kladd_endret(u, k.tekst, self.nå())
                        self.rader[u.tråd_id] = self.db.rad(u.tråd_id)
                        endret = True
                    continue
                rad = self.rader.get(u.tråd_id)
                if rad and rad.status == BESVART:
                    self.db.kladd_sendt(u, self.nå())
                else:
                    self._savnet[u.kladd] = self._savnet.get(u.kladd, 0) + 1
                    if self._savnet[u.kladd] < 2:
                        continue
                    ønsket = self.ønsket_kladd(u.tråd_id)
                    self.db.fjern_kladd(u)
                    if ønsket and ønsket.versjon == u.versjon:
                        self.db.avvis(u.tråd_id, self.nå())
                        if t := self.tråder.get(u.tråd_id):
                            self.rader[t.id] = self.db.rad(t.id)
                            self.planlegg(t)
                self._savnet.pop(u.kladd, None)
                self.rader[u.tråd_id] = self.db.rad(u.tråd_id)
                endret = True
        return endret

    def utløs_kladder(self) -> None:
        if not self._kladd_venter and any(map(self.har_kladder, self.kanaler)):
            self._kladd_venter = True
            oppgave = asyncio.get_running_loop().create_task(self.kladder_ut())
            self._oppgaver.add(oppgave)  # løkka holder bare en svak referanse
            oppgave.add_done_callback(self._oppgaver.discard)

    async def kladder_ut(self) -> None:
        """Outlook følger tower: ønsket Kladd lages, alle andre slettes. Feil følger pulsen til neste forsøk."""
        async with self._kladd_lås:
            self._kladd_venter = False
            endret = False
            for kanal in self.kanaler:
                if not self.har_kladder(kanal) or kanal.navn not in self._hentet:
                    continue
                feil_nøkkel = f"{kanal.navn} kladd"
                try:
                    for u in self.db.med_kladd(kanal.navn):
                        ønsket = self.ønsket_kladd(u.tråd_id)
                        if ønsket and ønsket.versjon == u.versjon and kladdtekst(ønsket.gjeldende) == u.kladd_tekst:
                            continue
                        await kanal.slett_kladd(u.kladd)
                        self.db.fjern_kladd(u)
                        self.rader[u.tråd_id] = self.db.rad(u.tråd_id)
                        endret = True
                    for tråd_id in [id for id, r in self.rader.items() if r.kanal == kanal.navn]:
                        if (ønsket := self.ønsket_kladd(tråd_id)) and ønsket.kladd is None:
                            self.db.lagre_kladd(ønsket, await kanal.lag_kladd(tråd_id, ønsket.gjeldende))
                            self.rader[tråd_id] = self.db.rad(tråd_id)
                            endret = True
                except Exception as e:
                    self.hentfeil[feil_nøkkel] = str(e) or type(e).__name__
                else:
                    self.hentfeil.pop(feil_nøkkel, None)
            if endret:
                self.utløs_kladder()  # det kan ha skjedd noe mens vi ventet på Outlook


async def _kjør(motor: Motor) -> None:
    """Til SIGTERM/SIGINT, eller til den som startet oss er borte (fleet drept, vinduet lukket)."""
    stopp, forelder = asyncio.Event(), os.getppid()
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        asyncio.get_running_loop().add_signal_handler(s, stopp.set)

    async def følg_med() -> None:
        while os.getppid() == forelder:
            await asyncio.sleep(1)
        stopp.set()

    vakt = asyncio.create_task(følg_med())
    try:
        await motor.kjør(stopp)
    finally:
        vakt.cancel()


def kjør_motor() -> None:
    config = cfg.last()
    with open(config.rot / "motor.lock", "w") as lås:
        try:
            fcntl.flock(lås, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            sys.exit("tower kjører alt")
        db = Db(config.db)
        try:
            async def start() -> None:
                await _kjør(Motor(config, cfg.lag_kanaler(config), db,
                                  ClaudeRunner(config.modell, config.agent_cwd), varsle=macos_varsel))
            asyncio.run(start())
        finally:
            db.lukk()


def login(ved_behov: bool) -> None:
    from tower.graph import Graph, GraphFeil

    graph = Graph()
    if ved_behov:  # start-workday: nettleser bare når refresh-tokenet ikke virker lenger
        try:
            graph.token()
            print("allerede logget inn")
            return
        except GraphFeil:
            pass
    graph.login()
    print("logget inn")


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["motor"]:
        kjør_motor()
    elif argv in (["login"], ["login", "--ved-behov"]):
        login(len(argv) > 1)
    else:
        sys.exit("bruk: tower login [--ved-behov]   logg inn på mail og Teams\n"
                 "      tower motor                 det fleet kjører i bakgrunnen: henter, triagerer, skriver utkast")
