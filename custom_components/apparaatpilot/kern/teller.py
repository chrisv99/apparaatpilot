"""Van herkende beurten naar een kWh-stand die nooit terugloopt.

Beurten worden steeds opnieuw berekend en kunnen dus nog wat veranderen. Wat al
geteld is blijft staan; was het te veel, dan telt een volgende beurt minder.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from .correctie import LAAT_KWH, LAAT_S, verbruikt
from .herken import Beurt

INHAAL_KW = 3.0  # Energiepilot ziet een grotere sprong als meetfout
RAND_S = 120


@dataclass
class Geboekt:
    van: float
    tot: float
    kwh: float


@dataclass
class Teller:
    stand: float = 0.0
    wacht: float = 0.0  # al zeker, nog niet bijgeteld
    teveel: float = 0.0
    ts: float | None = None
    geboekt: list[Geboekt] = field(default_factory=list)
    begin: float = 0.0  # wat eerder begon, telt niet
    # Begin van een beurt waarvan net een ouder deel geteld is; niet bewaard
    laat: float | None = field(default=None, compare=False)

    def naar_dict(self) -> dict[str, Any]:
        d = asdict(self)
        del d["laat"]
        return d

    @classmethod
    def uit_dict(cls, d: dict[str, Any]) -> Teller:
        return cls(**{**d, "geboekt": [Geboekt(**g) for g in d["geboekt"]]})

    def werk_bij(
        self,
        beurten: Sequence[Beurt],
        nu: float,
        vanaf: float,
        vermogen_w: float = 0.0,
    ) -> float:
        """Verwerk de beurten uit het tijdvak dat op `vanaf` begint."""
        self.laat = None
        for b in self.tellend(beurten, vanaf):
            al = self._boek(b)
            if min(verbruikt(b.delen(), nu - LAAT_S), b.kwh) - al > LAAT_KWH:
                self.laat = min(b.van, self.laat or b.van)
        self.geboekt = [g for g in self.geboekt if g.tot > vanaf - 86400]
        if self.ts is not None and nu > self.ts:
            kan = (vermogen_w / 1000 + INHAAL_KW) * (nu - self.ts) / 3600
            erbij = min(self.wacht, kan)
            self.stand += erbij
            self.wacht -= erbij
        self.ts = nu if self.ts is None else max(nu, self.ts)
        return self.stand

    def tellend(self, beurten: Sequence[Beurt], vanaf: float) -> list[Beurt]:
        """De beurten die meetellen, uit het tijdvak dat op `vanaf` begint."""
        return [
            b
            for b in beurten
            if b.zeker
            and b.van >= self.begin
            # Een beurt op de rand van het tijdvak is maar half te zien
            and b.van > vanaf + RAND_S
            and not any(g.van <= vanaf + RAND_S and g.tot > b.van for g in self.geboekt)
        ]

    def _boek(self, b: Beurt) -> float:
        """Boek een beurt; geeft terug hoeveel er al van geteld was."""
        oud = [g for g in self.geboekt if g.van < b.tot and b.van < g.tot]
        al = sum(g.kwh for g in oud)
        verschil = b.kwh - al
        if verschil > 0:
            af = min(self.teveel, verschil)
            self.teveel -= af
            self.wacht += verschil - af
        elif oud:
            # Eerst van wat nog wacht, de rest later verrekenen
            terug = min(self.wacht, -verschil)
            self.wacht -= terug
            self.teveel += -verschil - terug
        if oud:
            self.geboekt = [g for g in self.geboekt if g not in oud]
            b_van, b_tot = min(g.van for g in oud), max(g.tot for g in oud)
            self.geboekt.append(Geboekt(min(b.van, b_van), max(b.tot, b_tot), b.kwh))
        else:
            self.geboekt.append(Geboekt(b.van, b.tot, b.kwh))
        return al
