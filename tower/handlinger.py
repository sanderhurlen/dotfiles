"""Tidspunktene jeg kan utsette en Tråd til."""

from __future__ import annotations

from datetime import datetime, timedelta

UTSETT_VALG = {"1": "1 time", "2": "i morgen 08:00", "3": "mandag 08:00"}


def utsett_til(valg: str, nå: datetime) -> datetime:
    """Tidspunkt for et utsett-valg, regnet i lokal tid. Mandag = neste mandag (om en uke hvis i dag er mandag)."""
    lokal = nå.astimezone()
    if valg == "1":
        return lokal + timedelta(hours=1)
    dager = 1 if valg == "2" else 7 - lokal.weekday()
    dag = lokal.date() + timedelta(days=dager)
    return datetime(dag.year, dag.month, dag.day, 8, tzinfo=lokal.tzinfo)
