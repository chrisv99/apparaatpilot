"""Van metingen naar sprongen en van sprongen naar blokken.

Een blok is een belasting die in één keer aan en uit gaat, zoals een
verwarmingselement. Er wordt naar het verschil gekeken en niet naar het niveau,
zodat zonnepanelen en andere apparaten er niet toe doen.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import median

STAP_S = 5
GAT_S = 60
DIP_N = 5  # metingen: een dip van hooguit twintig seconden
GAT_W = 150
GAT_LANG_S = 1800
GAT_KORT_S = 600  # zo lang mag een herstart duren zonder dat een beurt vervalt
RAND_W = 250
MAX_BLOK_S = 5400
SPLITS_W = 1000  # daaronder is een wolk niet van een apparaat te onderscheiden


@dataclass(frozen=True)
class Rand:
    i: int
    w: float


@dataclass
class Blok:
    """Vermogen `w` tussen `van` en `tot` (tijd in seconden)."""

    van: float
    tot: float
    w: float
    klaar: bool = True

    @property
    def duur(self) -> float:
        return self.tot - self.van

    @property
    def kwh(self) -> float:
        return self.w * self.duur / 3_600_000


def raster(
    metingen: Sequence[tuple[float, float]], van: float, tot: float
) -> list[float]:
    """Vaste stappen van 5 s; een waarde geldt tot de volgende."""
    uit: list[float] = []
    k, laatst = 0, None
    t = van
    while t < tot:
        while k < len(metingen) and metingen[k][0] <= t:
            laatst = metingen[k][1]
            k += 1
        if laatst is None:
            laatst = metingen[k][1] if k < len(metingen) else 0.0
        uit.append(laatst)
        t += STAP_S
    return uit


def gaten(
    reeksen: Sequence[Sequence[tuple[float, float]]], van: float, tot: float
) -> list[tuple[float, float]]:
    """Tijdvakken waarin geen enkele fase iets meldde.

    Eén stille fase is gewoon een gelijke waarde; zijn ze allemaal stil, dan lag
    de meting eruit. Is het vermogen daarna nog hetzelfde, dan geeft het niet.
    """
    tijden = sorted({t for r in reeksen for t, _ in r if van <= t <= tot})
    grenzen = [van, *tijden, tot]
    uit = []
    for a, b in zip(grenzen, grenzen[1:], strict=False):
        if b - a <= 2 * GAT_S:
            continue
        voor = [raster(r, a, a + STAP_S)[0] for r in reeksen if r]
        na = [raster(r, b, b + STAP_S)[0] for r in reeksen if r]
        anders = any(abs(x - y) > GAT_W for x, y in zip(voor, na, strict=True))
        if anders or b - a > GAT_LANG_S:
            uit.append((a, b))
    return uit


def overbrug(
    reeks: Sequence[tuple[float, float]], gaten_: Sequence[tuple[float, float]]
) -> Sequence[tuple[float, float]]:
    """Vul een kort gat: tot halverwege de oude waarde, daarna de nieuwe.

    Wat er in het gat aan- of uitging, is niet te zien. Halverwege is de fout
    hoogstens de helft.
    """
    erbij = []
    for a, b in gaten_:
        if b - a > GAT_KORT_S:
            continue
        na = next(((t, x) for t, x in reeks if t > a), None)
        if na and b <= na[0] <= b + GAT_S:
            erbij.append(((a + b) / 2, na[1]))
    return sorted([*reeks, *erbij], key=lambda m: m[0]) if erbij else reeks


def trek_af(w: Sequence[float], bekend: Iterable[Sequence[float]]) -> list[float]:
    """Vermogen zonder verbruikers die al gemeten worden."""
    uit = list(w)
    for reeks in bekend:
        for i, x in enumerate(reeks):
            uit[i] -= x
    return uit


def randen(w: Sequence[float], drempel: float = RAND_W) -> list[Rand]:
    """Scherpe sprongen; een wolk of een regelaar gaat geleidelijk en telt niet."""
    n = len(w)
    uit: list[Rand] = []
    laatst = 0  # vanaf hier geldt het niveau na de vorige sprong

    def sprong(k: int) -> float:
        return median(w[k : k + 3]) - median(w[max(k - 3, laatst) : k])

    i = 1
    while i < n - 1:
        if abs(w[i] - w[i - 1]) < drempel / 3 or abs(sprong(i)) < drempel:
            i += 1
            continue
        teken = 1 if sprong(i) > 0 else -1
        # Alleen dezelfde kant op: een korte puls gaat binnen dit venster weer uit
        j = max(range(i, min(i + 4, n - 1)), key=lambda k: teken * sprong(k))  # noqa: B023
        # De mediaan kan één meting te vroeg omslaan; neem de sprong zelf
        j = max(
            range(max(j - 1, laatst + 1), min(j + 2, n - 1)),
            key=lambda k: teken * (w[k] - w[k - 1]),
        )
        d = sprong(j)
        # Binnen 10 s moet het grootste deel van de sprong er zijn
        scherp = max(
            (w[k + 1] - w[k - 1]) * teken
            for k in range(max(j - 1, 1), min(j + 2, n - 1))
        )
        if d * teken >= drempel and scherp >= 0.75 * abs(d):
            uit.append(Rand(j, d))
            laatst = j
        i = max(i, j) + 1  # altijd vooruit
    return uit


def _past(a: float, b: float) -> bool:
    return abs(a - b) <= max(100, 0.13 * max(a, b))


@dataclass
class _Open:
    i: int
    w: float
    voor: float  # niveau vlak voor de sprong


def blokken(w: Sequence[float], begin: float) -> list[Blok]:
    """Koppel elke sprong omlaag aan de sprong omhoog die erbij hoort.

    Een gemiste sprong omlaag mag geen blok laten doorlopen: zakt het vermogen
    onder wat het blok zelf al vraagt, dan is het voorbij.
    """
    open_: list[_Open] = []
    uit: list[Blok] = []
    sprongen = {r.i: r.w for r in randen(w)}
    vlak3 = [median(w[max(i - 1, 0) : i + 2]) for i in range(len(w))]

    def sluit(o: _Open, i: int, p: float) -> None:
        uit.append(Blok(begin + o.i * STAP_S, begin + i * STAP_S, p))
        # Wat later aanging, stond boven op dit blok
        for x in open_:
            if x.i > o.i:
                x.voor -= p

    def omlaag(i: int, d: float) -> bool:
        """Zoek wat er uitging; onwaar als niets past."""
        een = [o for o in reversed(open_) if _past(o.w, d)]
        if een:
            o = min(een, key=lambda o: abs(o.w - d))
            open_.remove(o)
            sluit(o, i, (o.w + d) / 2)
            return True
        for x, a in enumerate(open_):
            for b in open_[x + 1 :]:
                if _past(a.w + b.w, d):
                    open_.remove(a)
                    open_.remove(b)
                    sluit(b, i, b.w)
                    sluit(a, i, a.w)
                    return True
        # Ging er samen iets aan en nu een deel uit? Splits de sprong omhoog.
        for o in reversed(open_):
            if d >= SPLITS_W and o.w >= d + SPLITS_W:
                o.w -= d
                sluit(_Open(o.i, d, o.voor), i, d)
                return True
        return False

    dip = (-DIP_N, 0.0)  # laatste sprong omlaag waar niets bij paste
    for i in range(len(w)):
        d = sprongen.get(i, 0)
        if d > 0 and i - dip[0] < DIP_N and _past(d, dip[1]):
            pass  # een korte dip, bijvoorbeeld een afgetrokken meter die voorloopt
        elif d > 0:
            open_.append(_Open(i, d, median(w[max(i - 3, 0) : i])))
        elif d < 0 and not omlaag(i, -d):
            # Alleen vanaf een rustig niveau; kookpulsen volgen elkaar ook snel op
            stabiel = min(w[max(i - 8, 0) : i]) > w[i] - 0.5 * d
            dip = (i, -d) if stabiel else (-DIP_N, 0.0)
        for o in list(reversed(open_)):
            if i - o.i < 3:
                continue
            if vlak3[i] < o.voor + 0.45 * o.w or (i - o.i) * STAP_S > MAX_BLOK_S:
                open_.remove(o)
                if (i - o.i) * STAP_S <= MAX_BLOK_S:
                    sluit(o, i, o.w)
    uit += [
        Blok(begin + o.i * STAP_S, begin + len(w) * STAP_S, o.w, klaar=False)
        for o in open_
    ]
    return sorted(uit, key=lambda b: b.van)


def zonder(w: Sequence[float], weg: Iterable[Blok], begin: float) -> list[float]:
    """Wat er overblijft als deze blokken eraf gaan."""
    uit = list(w)
    for b in weg:
        for i in range(
            max(int((b.van - begin) / STAP_S), 0),
            min(int((b.tot - begin) / STAP_S), len(uit)),
        ):
            uit[i] -= b.w
    return uit


def vlak(w: Sequence[float], breedte: int = 13) -> list[float]:
    """Lopende mediaan (ongeveer een minuut), tegen korte pieken en dalen."""
    h = breedte // 2
    return [median(w[max(i - h, 0) : i + h + 1]) for i in range(len(w))]
