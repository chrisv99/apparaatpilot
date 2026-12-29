"""Zonnestand, om te weten wanneer panelen niets leveren."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
import math

LAAG = math.sin(math.radians(3))  # daaronder leveren panelen vrijwel niets


def zonnestand(ts: float, breedte: float, lengte: float) -> float:
    """Sinus van de zonshoogte, 0 als de zon onder is. Op een graad nauwkeurig."""
    d = datetime.fromtimestamp(ts, UTC)
    dag = d.timetuple().tm_yday + (d.hour + d.minute / 60) / 24
    g = 2 * math.pi * (dag - 1) / 365.25
    decl = (
        0.006918
        - 0.399912 * math.cos(g)
        + 0.070257 * math.sin(g)
        - 0.006758 * math.cos(2 * g)
        + 0.000907 * math.sin(2 * g)
    )
    tijdsvereffening = 229.18 * (
        0.000075
        + 0.001868 * math.cos(g)
        - 0.032077 * math.sin(g)
        - 0.014615 * math.cos(2 * g)
        - 0.040849 * math.sin(2 * g)
    )
    minuten = d.hour * 60 + d.minute + d.second / 60 + tijdsvereffening + 4 * lengte
    uurhoek = math.radians(minuten / 4 - 180)
    b = math.radians(breedte)
    return max(
        math.sin(b) * math.sin(decl) + math.cos(b) * math.cos(decl) * math.cos(uurhoek),
        0.0,
    )


def donker(breedte: float, lengte: float) -> Callable[[float], bool]:
    return lambda ts: zonnestand(ts, breedte, lengte) < LAAG
