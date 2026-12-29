"""Ruime grenzen per soort apparaat; per huis te verfijnen met `zoek`."""

from __future__ import annotations

from dataclasses import dataclass, replace

VAATWASSER = "vaatwasser"
WASMACHINE = "wasmachine"
DROGER = "droger"
OVEN = "oven"
KOOKPLAAT = "kookplaat"
KORT = "kort"
SOORTEN = (VAATWASSER, WASMACHINE, DROGER, OVEN, KOOKPLAAT, KORT)


@dataclass(frozen=True)
class Profiel:
    """Hoe een apparaat te herkennen is. Vermogens in W, tijden in s."""

    id: str
    soort: str
    fase: int
    laag: float
    hoog: float
    duur_min: float
    duur_max: float
    # Zoveel tijd mag er hoogstens tussen twee blokken van één beurt zitten
    tussen: float

    def met(self, **wijziging: float) -> Profiel:
        return replace(self, **wijziging)


_GRENZEN = {
    VAATWASSER: (1500, 2600, 300, 2400, 9000),
    WASMACHINE: (1600, 2500, 30, 2400, 2700),
    DROGER: (300, 1000, 1800, 14400, 750),
    OVEN: (900, 2500, 25, 900, 480),
    KOOKPLAAT: (500, 4000, 10, 900, 420),
    KORT: (300, 3000, 60, 1200, 0),
}


def standaard(id: str, soort: str, fase: int) -> Profiel:
    return Profiel(id, soort, fase, *_GRENZEN[soort])
