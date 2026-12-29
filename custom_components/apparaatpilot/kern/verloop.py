"""Van beurten uit het verleden naar meterstanden op vaste tijden."""

from __future__ import annotations

from collections.abc import Sequence

from .herken import Beurt


def standen(
    beurten: Sequence[Beurt], van: int, tot: int, stap: int
) -> list[tuple[int, float]]:
    """(begin van het tijdvak, stand aan het einde ervan), oplopend vanaf 0."""
    n = (tot - van) // stap
    erbij = [0.0] * n
    for b in beurten:
        # Zonder blokken (een droger) gelijkmatig over de beurt
        delen = [(x.van, x.tot, x.kwh) for x in b.blokken] or [(b.van, b.tot, 1.0)]
        totaal = sum(k for _, _, k in delen)
        for a, z, k in delen:
            kwh = b.kwh * k / totaal
            for i in range(max(int((a - van) // stap), 0), n):
                begin = van + i * stap
                if begin >= z:
                    break
                deel = min(z, begin + stap) - max(a, begin)
                erbij[i] += kwh * max(deel, 0) / (z - a)
    uit, stand = [], 0.0
    for i, x in enumerate(erbij):
        stand += x
        uit.append((van + i * stap, stand))
    return uit
