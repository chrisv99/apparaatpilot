"""Verbruik dat pas later geteld is, terugzetten op de tijd waarop het was.

De teller loopt gewoon door. Alleen de standen die Home Assistant tussendoor
bewaarde, worden vervangen. De laatste stand verandert niet, dus wat daarna komt
telt gewoon verder. Elke stand wordt vanaf de eindstand teruggerekend: twee keer
uitvoeren, bijvoorbeeld na een herstart, geeft hetzelfde.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from .herken import Beurt, Deel

LAAT_S = 300  # wat langer geleden verbruikt is dan dit, is laat geteld
LAAT_KWH = 0.03
RUST_S = 600  # zo lang bij: dan staat de eindstand ook in de statistieken


def verbruikt(stukken: Sequence[Deel], t: float) -> float:
    """Hoeveel er op tijdstip `t` al verbruikt was."""
    return sum(
        k if t >= tot else k * (t - van) / (tot - van)
        for van, tot, k in stukken
        if t > van
    )


@dataclass
class Correctie:
    """Vanaf `vanaf` kloppen de bewaarde standen nog niet."""

    vanaf: float
    stukken: list[Deel] = field(default_factory=list)
    bij: float | None = None  # sinds wanneer de teller niets meer inhaalt

    def naar_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def uit_dict(cls, d: dict[str, Any]) -> Correctie:
        # Na een herstart opnieuw wachten tot de eindstand bewaard is
        return cls(d["vanaf"], [tuple(x) for x in d["stukken"]])

    def ververs(self, beurten: Sequence[Beurt]) -> None:
        """Neem over wat er nu van deze beurten bekend is."""
        for b in beurten:
            if b.tot <= self.vanaf:
                continue
            self.stukken = [
                x for x in self.stukken if x[1] <= b.van or x[0] >= b.tot
            ] + b.delen()
        self.stukken.sort()

    def klaar(self, nu: float, wacht: float) -> bool:
        if wacht > 0.0005:
            self.bij = None
        elif self.bij is None:
            self.bij = nu
        return self.bij is not None and nu - self.bij >= RUST_S

    def standen(self, stand: float, nu: float, stap: int) -> list[tuple[int, float]]:
        """(begin van het tijdvak, stand aan het einde ervan) tot vlak voor nu."""
        totaal = sum(k for _, _, k in self.stukken)
        uit = []
        t = int(self.vanaf // stap) * stap
        while t + stap <= nu - LAAT_S:
            uit.append((t, stand - totaal + verbruikt(self.stukken, t + stap)))
            t += stap
        return uit
