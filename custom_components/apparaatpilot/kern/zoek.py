"""Zoek in oude metingen naar een soort apparaat en stel grenzen voor."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

from .herken import VOLGORDE, Beurt, Donker, altijd_licht, ontleed
from .signaal import blokken, zonder
from .soorten import DROGER, KOOKPLAAT, VAATWASSER, Profiel, standaard

MARGE = 0.09
MARGE_VAATWASSER = 0.13  # het element schommelt; de lange blokken vallen al op
KOOK_LAAG = 600


@dataclass
class Voorstel:
    profiel: Profiel
    beurten: list[Beurt]
    score: float


def _niveaus(ws: list[float]) -> list[float]:
    """Vermogens die vaak voorkomen: elk element heeft zijn eigen niveau."""
    uit = []
    while ws:
        groep = max(([x for x in ws if abs(x - m) <= MARGE * m] for m in ws), key=len)
        if len(groep) < 2:
            break
        uit.append(median(groep))
        ws = [x for x in ws if x not in groep]
    return uit


def voorstellen(
    stukken: Sequence[tuple[Sequence[float], float]],
    soort: str,
    fase: int,
    bestaand: Sequence[Profiel] = (),
    donker: Donker = altijd_licht,
    andere: Sequence[Sequence[Sequence[float]]] = (),
) -> list[Voorstel]:
    """`stukken` zijn (vermogen, begintijd); het beste voorstel eerst.

    `andere` geeft per stuk de andere fases met zonnepanelen.
    """
    ander = andere or [()] * len(stukken)

    def zoek(w, begin, p, a):
        return ontleed(w, begin, p, donker=donker, andere=a).beurten

    # Wat al bij een ander apparaat hoort, doet niet mee. Behalve als dat
    # apparaat bij het herkennen toch pas na dit soort aan de beurt is.
    rang = VOLGORDE.index(soort) if soort in VOLGORDE else 0
    bestaand = [p for p in bestaand if p.soort in VOLGORDE[: rang + 1]]
    if bestaand:
        stukken = [
            (zonder(w, [x for b in al if b.zeker for x in b.blokken], begin), begin)
            for (w, begin), a in zip(stukken, ander, strict=True)
            for al in [zoek(w, begin, bestaand, a)]
        ]
    basis = standaard(soort, soort, fase)
    marge = MARGE_VAATWASSER if soort == VAATWASSER else MARGE
    if soort == DROGER:
        kandidaten = [basis]
    elif soort == KOOKPLAAT:
        # Elke zone heeft een eigen vermogen; ze horen allemaal bij elkaar
        kandidaten = [basis.met(laag=KOOK_LAAG)]
    else:
        ws = [
            b.w
            for w, begin in stukken
            for b in blokken(w, begin)
            if basis.laag <= b.w <= basis.hoog
            and basis.duur_min <= b.duur <= basis.duur_max
        ]
        kandidaten = [
            basis.met(laag=m * (1 - marge), hoog=m * (1 + marge)) for m in _niveaus(ws)
        ]
    uit = []
    for p in kandidaten:
        beurten = [
            b
            for (w, begin), a in zip(stukken, ander, strict=True)
            for b in zoek(w, begin, [p], a)
        ]
        score = sum(1.0 if b.zeker else 0.2 for b in beurten)
        if beurten:
            uit.append(Voorstel(p, beurten, score))
    return sorted(uit, key=lambda v: -v.score)
