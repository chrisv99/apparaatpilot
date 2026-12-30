"""Blokken en het verloop op één fase verdelen over de apparaten.

`ontleed` bekijkt steeds een heel tijdvak opnieuw. Zo hoeft er niets onthouden te
worden, en geeft live meten hetzelfde antwoord als later terugkijken.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from statistics import median

from .signaal import GAT_KORT_S, STAP_S, Blok, blokken, vlak, zonder
from .soorten import (
    DROGER,
    KOOKPLAAT,
    KORT,
    OVEN,
    VAATWASSER,
    WASMACHINE,
    Profiel,
)

Tijdvak = tuple[float, float]
Deel = tuple[float, float, float]  # (van, tot, kWh)
Donker = Callable[[float], bool]


def altijd_licht(_t: float) -> bool:
    """Zonder zonnestand gaan we ervan uit dat wolken altijd kunnen."""
    return False


OPWARM_W = 2600  # meer dan één element tegelijk: een oven die opwarmt
RUIS_W = 300
STERK_W = 1000
MEE_DEEL = 0.3  # beweegt een andere fase zoveel mee, dan is het de zon
PAUZE_S = 300
ONRUST_ZEKER_W = 25
ONRUST_MAX_W = 45


@dataclass
class Beurt:
    apparaat: str
    van: float
    tot: float
    kwh: float
    zeker: bool
    klaar: bool = True
    blokken: list[Blok] = field(default_factory=list)
    verloop: list[Deel] = field(default_factory=list)  # als er geen blokken zijn

    def delen(self) -> list[Deel]:
        """Het verbruik in stukken, samen precies `kwh`."""
        r = self.verloop or [(x.van, x.tot, x.kwh) for x in self.blokken]
        totaal = sum(k for _, _, k in r)
        if totaal <= 0:
            return [(self.van, self.tot, self.kwh)]
        return [(van, tot, k * self.kwh / totaal) for van, tot, k in r]


@dataclass
class Uitslag:
    beurten: list[Beurt]
    over: list[Blok]  # wat bij geen enkel apparaat past


def beweegt_mee(blok: Blok, begin: float, andere: Sequence[Sequence[float]]) -> bool:
    """Gaat het vermogen op een andere fase met zonnepanelen mee op en neer?

    Een wolk raakt alle fases met panelen tegelijk, een apparaat maar één.
    """
    i, j = int((blok.van - begin) / STAP_S), int((blok.tot - begin) / STAP_S)
    for w in andere:
        buiten = [*w[max(i - 7, 0) : max(i - 1, 0)], *w[j + 1 : j + 7]]
        binnen = w[i + 1 : max(j - 1, i + 2)]
        if not (buiten and binnen):
            continue
        if median(binnen) - median(buiten) > MEE_DEEL * blok.w:
            return True
    return False


def twijfel_bij_gat(beurten: Sequence[Beurt], gaten: Sequence[Tijdvak]) -> None:
    """Een beurt waarvan een flink deel niet gemeten is, telt niet mee."""
    gaten = [g for g in gaten if g[1] - g[0] > GAT_KORT_S]
    for b in beurten:
        if any(van < b.tot and b.van < tot for van, tot in gaten):
            b.zeker = False


def samen(beurten: Sequence[Beurt]) -> list[Beurt]:
    """Eén apparaat met meer onderdelen: wat tegelijk loopt, is één beurt.

    De teller ziet overlap als dezelfde beurt met een nieuwe uitkomst. Zonder
    dit zou de magnetron het verbruik van de oven dus vervangen.
    """
    uit: list[Beurt] = []
    for b in sorted((b for b in beurten if b.zeker), key=lambda b: b.van):
        if not uit or b.van >= uit[-1].tot:
            uit.append(b)
            continue
        a = uit[-1]
        uit[-1] = Beurt(
            a.apparaat,
            a.van,
            max(a.tot, b.tot),
            a.kwh + b.kwh,
            zeker=True,
            klaar=a.klaar and b.klaar,
            blokken=[*a.blokken, *b.blokken],
            verloop=[*a.delen(), *b.delen()],
        )
    twijfel = [
        b
        for b in beurten
        if not b.zeker and all(b.van >= x.tot or x.van >= b.tot for x in uit)
    ]
    return sorted([*uit, *twijfel], key=lambda b: b.van)


def reeksen(blokken_: Sequence[Blok], tussen: float) -> list[list[Blok]]:
    """Groepeer blokken die kort genoeg na elkaar komen."""
    uit: list[list[Blok]] = []
    for b in blokken_:
        if uit and b.van - max(x.tot for x in uit[-1]) <= tussen:
            uit[-1].append(b)
        else:
            uit.append([b])
    return uit


def _beurt(p: Profiel, r: Sequence[Blok], zeker: bool, nu: float) -> Beurt:
    tot = max(b.tot for b in r)
    klaar = all(b.klaar for b in r) and nu - tot > p.tussen
    return Beurt(p.id, r[0].van, tot, sum(b.kwh for b in r), zeker, klaar, _op_tijd(r))


def _op_tijd(r: Sequence[Blok]) -> list[Blok]:
    return sorted(r, key=lambda b: b.van)


def _vaatwasser(p: Profiel, bs: list[Blok], nu: float) -> list[Beurt]:
    """Twee of drie lange, even sterke blokken met een spoelpauze ertussen."""
    uit = []
    vrij = [b for b in bs if p.duur_min <= b.duur <= p.duur_max]
    while vrij:
        r = [vrij.pop(0)]
        for b in list(vrij):
            pauze = b.van - r[-1].tot
            if len(r) < 3 and 1200 <= pauze <= p.tussen and _zelfde(b, r[0]):
                r.append(b)
                vrij.remove(b)
        uit.append(_beurt(p, r, len(r) > 1, nu))
    return uit


def _zelfde(a: Blok, b: Blok, marge: float = 0.15) -> bool:
    return abs(a.w - b.w) <= marge * max(a.w, b.w)


def _wasmachine(
    p: Profiel, bs: list[Blok], nu: float, status: Sequence[Tijdvak] | None
) -> list[Beurt]:
    if status is not None:
        uit = []
        for van, tot in status:
            r = [b for b in bs if van - 60 <= b.van < tot]
            if r:
                x = _beurt(p, r, True, nu)
                x.van, x.tot, x.klaar = van, min(tot, nu), tot < nu
                uit.append(x)
        return uit
    uit = []
    for r in reeksen(bs, p.tussen):
        lang = [b for b in r if b.duur >= 150]
        if lang:
            uit.append(_beurt(p, r, len(r) > 1, nu))
    return uit


def _oven(p: Profiel, bs: list[Blok], alle: list[Blok], nu: float) -> list[Beurt]:
    """Opwarmen met meer elementen, daarna op temperatuur houden met één."""
    warm = [b for b in alle if OPWARM_W <= b.w <= 5000 and 60 <= b.duur <= 1200]
    uit = []
    for r in reeksen(_op_tijd([*bs, *warm]), p.tussen):
        regelt = [b for b in r if b.w < OPWARM_W]
        opwarmen = len(r) > len(regelt)
        if not regelt or median(b.duur for b in r) < p.duur_min:
            continue
        if opwarmen or len(regelt) >= 4:
            uit.append(_beurt(p, r, opwarmen, nu))
    return uit


def _kookplaat(
    p: Profiel,
    bs: list[Blok],
    nu: float,
    rest: Sequence[float],
    begin: float,
    donker: Donker,
    geen_zon: set[int],
) -> list[Beurt]:
    """Veel korte pulsen, van wisselende sterkte.

    Pulsen van een paar metingen lang zijn los niet goed op te tellen. Daarom telt
    binnen een kookbeurt alles boven de basislast. `rest` is het vermogen zonder
    de apparaten die al herkend zijn.
    """
    uit = []
    bs = [b for b in bs if b.duur <= p.duur_max]
    for r in reeksen(bs, p.tussen):
        kort = sum(b.duur <= 90 for b in r)
        if len(r) < 3 or kort < len(r) / 2:
            continue
        b = _beurt(p, r, True, nu)
        # Pas als alles uit is, staat vast welke pulsen erbij horen
        # Wolken geven ook pulsen, maar zelden sterke
        sterk = sum(x.duur <= 90 and x.w >= STERK_W for x in r)
        zonder_zon = donker(b.van) and donker(b.tot)
        zonder_zon = zonder_zon or all(id(x) in geen_zon for x in r)
        b.zeker = b.klaar and (zonder_zon or (len(r) >= 5 and sterk >= 3))
        i = int((b.van - begin) / STAP_S)
        j = int((b.tot - begin) / STAP_S)
        deel = rest[max(i - 12, 0) : j + 12]
        basis = sorted(deel)[len(deel) // 10]
        b.kwh = sum(max(x - basis, 0) for x in rest[i:j]) * STAP_S / 3_600_000
        uit.append(b)
    return uit


def _droger(
    p: Profiel,
    w: Sequence[float],
    bs: list[Blok],
    begin: float,
    donker: Donker = altijd_licht,
    andere: Sequence[Sequence[float]] = (),
) -> list[Beurt]:
    """Langzaam oplopend vermogen dat aan het eind in één keer wegvalt.

    Vanaf het einde terugkijken: zo is bekend waar de basislast ligt.
    """
    rest = vlak(zonder(w, [b for b in bs if b.w > p.hoog], begin))
    n, uit = len(rest), []
    h = 6
    bezet = n
    for i in range(n - h - 1, h, -1):
        if i >= bezet:
            continue
        voor, na = rest[i - h], rest[i + h]
        val = voor - na
        if not p.laag <= val <= p.hoog:
            continue
        grens = na + 0.45 * p.laag
        j, gat = i - h, 0
        while j > 0 and gat * STAP_S <= p.tussen:
            aan = rest[j] > grens + 0.45 * p.laag
            if aan and gat * STAP_S > PAUZE_S:
                # Na een lange pauze moet het wel hetzelfde apparaat zijn
                erna = median(rest[j + gat + 1 : j + gat + 61]) - na
                ervoor = median(rest[max(j - 60, 0) : j + 1]) - na
                if ervoor < 0.8 * erna:
                    break
            gat = 0 if aan else gat + 1
            j -= 1
        start = j + gat + 1
        duur = (i - start) * STAP_S
        if not p.duur_min <= duur <= p.duur_max:
            continue
        deel = rest[start:i]
        # Een droger pauzeert steeds even; kijk naar het verloop daartussen
        draait = [x for x in deel if x > grens + 0.45 * p.laag]
        k = max(len(draait) // 4, 1)
        begin_w, eind_w = median(draait[:k]), median(draait[-k:])
        loopt_op = eind_w - begin_w
        if loopt_op < 50 or max(deel) - na > 1.6 * p.hoog:
            continue
        # Zon en wolken geven soms ook een oplopend vermogen, maar onrustiger
        onrust = _onrust(draait)
        t_van, t_tot = begin + start * STAP_S, begin + i * STAP_S
        zonder_zon = donker(t_van) and donker(t_tot)
        # Valt een andere fase tegelijk weg, dan ging de zon weer schijnen
        if andere and not zonder_zon:
            if any(
                median(v[max(i - 12, 0) : i - 3]) - median(v[i + 3 : i + 12])
                > MEE_DEEL * val
                for v in andere
                if len(v) > i + 3
            ):
                continue
            zonder_zon = True
        if onrust > ONRUST_MAX_W:
            continue
        boven = [max(x - na, 0) * STAP_S / 3_600_000 for x in deel]
        kwh = sum(boven)
        stuk = 300 // STAP_S
        verloop = [
            (
                t_van + k * STAP_S,
                min(t_van + (k + stuk) * STAP_S, t_tot),
                sum(boven[k : k + stuk]),
            )
            for k in range(0, len(boven), stuk)
        ]
        uit.append(
            Beurt(
                p.id,
                begin + start * STAP_S,
                begin + i * STAP_S,
                kwh,
                zeker=zonder_zon or onrust <= ONRUST_ZEKER_W,
                verloop=verloop,
            )
        )
        bezet = start
    return uit[::-1]


def _onrust(deel: Sequence[float]) -> float:
    """Typische afwijking van een rechte lijn per kwartier, in W."""
    stuk = 900 // STAP_S
    fouten: list[float] = []
    for a in range(0, len(deel) - stuk // 2, stuk):
        d = deel[a : a + stuk]
        n = len(d)
        gx, gy = (n - 1) / 2, sum(d) / n
        helling = sum((x - gx) * (y - gy) for x, y in enumerate(d)) / sum(
            (x - gx) ** 2 for x in range(n)
        )
        fouten.append(median(abs(y - gy - helling * (x - gx)) for x, y in enumerate(d)))
    return median(fouten) if fouten else 0.0


def _kort(p: Profiel, bs: list[Blok], nu: float) -> list[Beurt]:
    return [_beurt(p, [b], True, nu) for b in bs if p.duur_min <= b.duur <= p.duur_max]


# Wie het eerst mag kiezen: het fornuis past op bijna alles en komt dus laatst
VOLGORDE = (WASMACHINE, VAATWASSER, OVEN, KORT, KOOKPLAAT)


def ontleed(
    w: Sequence[float],
    begin: float,
    profielen: Sequence[Profiel],
    status: dict[str, Sequence[Tijdvak]] | None = None,
    donker: Donker = altijd_licht,
    andere: Sequence[Sequence[float]] = (),
) -> Uitslag:
    """Herken de beurten van deze apparaten in het vermogen van één fase.

    `donker` zegt of zonnepanelen op dat moment niets leveren. Dan kan een puls
    geen wolk zijn en is minder bewijs nodig. `andere` is het vermogen van de
    andere fases met zonnepanelen; daarmee is ook overdag een wolk te herkennen.
    """
    status = status or {}
    nu = begin + len(w) * STAP_S
    alle = blokken(w, begin)
    over = [b for b in alle if b.w >= RUIS_W and b.duur >= 10]
    geen_zon: set[int] = set()
    if andere:
        mee = {id(b) for b in over if beweegt_mee(b, begin, andere)}
        geen_zon = {id(b) for b in over} - mee
        # Een sterk blok kan toevallig samenvallen met een apparaat elders
        over = [b for b in over if b.w >= STERK_W or id(b) not in mee]
    beurten: list[Beurt] = []
    for p in profielen:
        if p.soort == DROGER:
            beurten += _droger(p, w, alle, begin, donker, andere)
    droog = list(beurten)
    over = [
        b
        for b in over
        if b.w > 1000
        or not any(d.van - 120 <= b.van and b.tot <= d.tot + 120 for d in droog)
    ]
    vaat = {p.id for p in profielen if p.soort == VAATWASSER}
    for soort in VOLGORDE:
        for p in profielen:
            if p.soort != soort:
                continue
            bs = [b for b in over if p.laag <= b.w <= p.hoog]
            if soort == WASMACHINE:
                nieuw = _wasmachine(p, bs, nu, status.get(p.id))
            elif soort == VAATWASSER:
                nieuw = _vaatwasser(p, bs, nu)
            elif soort == OVEN:
                nieuw = _oven(p, bs, over, nu)
            elif soort == KOOKPLAAT:
                al = [x for b in beurten if b.zeker for x in b.blokken]
                nieuw = _kookplaat(
                    p, bs, nu, zonder(w, al, begin), begin, donker, geen_zon
                )
                # Voorverwarmen lijkt op een los blok van een vaatwasser
                kook = {id(x) for b in nieuw for x in b.blokken}
                beurten = [
                    b for b in beurten if not any(id(x) in kook for x in b.blokken)
                ]
            else:
                nieuw = _kort(p, bs, nu)
            gebruikt = {
                id(b)
                for x in nieuw
                for b in x.blokken
                if x.zeker or x.apparaat not in vaat
            }
            over = [b for b in over if id(b) not in gebruikt]
            beurten += nieuw
    van_beurt = {id(x) for b in beurten for x in b.blokken}
    over = [b for b in over if id(b) not in van_beurt]
    return Uitslag(sorted(beurten, key=lambda b: b.van), over)
