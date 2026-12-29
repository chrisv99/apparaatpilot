"""Terugkerende belastingen die nog bij geen apparaat horen."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

from .herken import Donker, altijd_licht
from .signaal import Blok

MIN_KEREN = 3
MIN_W = 350
MAX_BLOKKEN = 1200  # meer kost te veel rekentijd
MARGE = 0.12
DUUR_FACTOR = 2
ZELFDE_KEER_S = 900


@dataclass(frozen=True)
class Patroon:
    w: int
    duur: int  # typische duur per keer dat het aanstaat, in s
    keren: tuple[float, ...]  # begintijden
    kwh: float


def _lijkt(b: Blok, m: Blok) -> bool:
    return (
        abs(b.w - m.w) <= MARGE * m.w
        and m.duur / DUUR_FACTOR <= b.duur <= m.duur * DUUR_FACTOR
    )


def patronen(
    over: Sequence[Blok],
    min_keren: int = MIN_KEREN,
    donker: Donker = altijd_licht,
) -> list[Patroon]:
    """Groepeer op vermogen; de grootste groep eerst."""
    rest = [b for b in over if b.w >= MIN_W and b.klaar]
    rest = sorted(rest, key=lambda b: b.van)[-MAX_BLOKKEN:]
    uit: list[Patroon] = []
    while rest:
        # Wolken geven van alles door elkaar, een apparaat steeds ongeveer hetzelfde
        groep = max(([b for b in rest if _lijkt(b, m)] for m in rest), key=len)
        ids = {id(b) for b in groep}
        rest = [b for b in rest if id(b) not in ids]
        keren: list[float] = []
        for b in sorted(groep, key=lambda b: b.van):
            if not keren or b.van - keren[-1] > ZELFDE_KEER_S:
                keren.append(b.van)
        dagen = Counter(int(t // 86400) for t in keren)
        # Een dag met wisselende bewolking geeft veel schijnbare apparaten
        verspreid = max(dagen.values()) < 0.6 * len(keren) or all(map(donker, keren))
        if len(keren) >= min_keren and verspreid:
            uit.append(
                Patroon(
                    round(median(b.w for b in groep)),
                    round(median(b.duur for b in groep)),
                    tuple(keren),
                    sum(b.kwh for b in groep),
                )
            )
    return sorted(uit, key=lambda p: -len(p.keren))
