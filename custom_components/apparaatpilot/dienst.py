"""Meelopen met de fasemetingen en per apparaat de teller bijhouden.

De metingen van de laatste uren staan in het geheugen. Elke minuut wordt dat
hele tijdvak opnieuw ontleed; na een herstart komt het uit de recorder. Bewaard
worden alleen de tellers en de blokken die bij geen apparaat horen.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    AAN_S,
    BEWAAR_DAGEN,
    DOMAIN,
    EXTRA,
    FASES,
    OVERLAP_S,
    RUST_S,
    STATUS,
    STATUS_AAN,
    VENSTER_S,
    ZOEK_DAGEN,
    ZON_FASES,
    fase,
    gemeten,
)
from .historie import (
    Reeks,
    async_lees,
    async_schrijf_standen,
    async_vermogen,
    factor,
    getal,
)
from .kern.herken import Beurt, Tijdvak, Uitslag, ontleed, samen, twijfel_bij_gat
from .kern.onbekend import Patroon, patronen
from .kern.signaal import STAP_S, Blok, gaten, raster, trek_af
from .kern.soorten import KORT, Profiel
from .kern.teller import Teller
from .kern.verloop import standen
from .kern.zoek import Voorstel, voorstellen
from .kern.zon import donker

_LOGGER = logging.getLogger(__name__)

ONBEKEND_ELKE_S = 3600
GEEN_STATUS = ("unavailable", "unknown")
STATUS_PAUZE_S = 300


@dataclass
class Apparaat:
    id: str
    naam: str
    profiel: Profiel
    status: str | None = None
    status_aan: tuple[str, ...] = ()
    extra: tuple[Profiel, ...] = ()  # telt mee in dezelfde teller
    teller: Teller = field(default_factory=Teller)
    beurt: Beurt | None = None
    vermogen: float = 0.0
    aan: bool = False
    gevuld: bool = True  # onwaar zolang de historie nog verwerkt wordt
    gekeken: bool = True  # onwaar zolang de laatste beurt nog opgezocht wordt

    @property
    def kenmerk(self) -> str:
        """Verandert als het apparaat anders herkend wordt."""
        extra = (self.extra,) if self.extra else ()
        return str((self.profiel, self.status, self.status_aan, *extra))

    @property
    def profielen(self) -> tuple[Profiel, ...]:
        return (self.profiel, *self.extra)

    def eigen(self, beurten: Sequence[Beurt]) -> list[Beurt]:
        r = [b for b in beurten if b.apparaat == self.id]
        return samen(r) if self.extra else r


def profiel(id_: str, d: Mapping[str, Any]) -> Profiel:
    return Profiel(
        id_,
        d["soort"],
        int(d["fase"]),
        *(float(d[k]) for k in ("laag", "hoog", "duur_min", "duur_max", "tussen")),
    )


def apparaat(sub: ConfigSubentry) -> Apparaat:
    d = sub.data
    return Apparaat(
        sub.subentry_id,
        sub.title,
        profiel(sub.subentry_id, d),
        d.get(STATUS),
        tuple(d.get(STATUS_AAN, ())),
        tuple(profiel(sub.subentry_id, x) for x in d.get(EXTRA, ())),
    )


def tijdvakken(
    status: Sequence[tuple[float, str]], aan: Sequence[str], nu: float
) -> list[Tijdvak] | None:
    """Wanneer een apparaat zelf zegt dat het draait. None: het zegt niets."""
    uit: list[list[float]] = []
    bekend = False
    draait = False
    for t, s in status:
        if s in GEEN_STATUS:
            continue
        bekend = True
        if (s in aan) == draait:
            continue
        draait = not draait
        if not draait:
            uit[-1][1] = t
        elif uit and t - uit[-1][1] <= STATUS_PAUZE_S:
            uit[-1][1] = nu + STAP_S
        else:
            uit.append([t, nu + STAP_S])
    return [(a, b) for a, b in uit] if bekend else None


class Dienst:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        d = entry.data
        self.fases = {n: d[fase(n)] for n in FASES if d.get(fase(n))}
        self.gemeten = {n: list(d.get(gemeten(n), [])) for n in self.fases}
        self.zon = {int(n) for n in d.get(ZON_FASES, [])} & set(self.fases)
        self.apparaten = {
            a.id: a for s in entry.subentries.values() for a in [apparaat(s)]
        }
        self.donker = donker(hass.config.latitude, hass.config.longitude)
        self.patronen: list[tuple[int, Patroon]] = []
        self._over: dict[int, list[Blok]] = {n: [] for n in self.fases}
        self._tot: dict[int, float] = dict.fromkeys(self.fases, 0.0)
        self._genegeerd: list[tuple[int, int, int]] = []
        self._gevuld: str | None = None  # profielen waarmee de historie bekeken is
        self._metingen: dict[str, Reeks] = {}
        self._status: dict[str, list[tuple[float, str]]] = {}
        self._factor: dict[str, float] = {}
        self._store: Store[dict[str, Any]] = Store(hass, 1, DOMAIN)
        self._luisteraars: list[Callable[[], None]] = []
        self._bezig = False
        self._onbekend_ts = 0.0

    # ── begin en bewaren ──
    async def async_laad(self) -> None:
        d = await self._store.async_load() or {}
        nu = dt_util.utcnow().timestamp()
        beurten, kenmerken = d.get("beurten", {}), d.get("kenmerken", {})
        for a in self.apparaten.values():
            if t := d.get("tellers", {}).get(a.id):
                a.teller = Teller.uit_dict(t)
                # Nog niets geteld en nu anders ingesteld: opnieuw beginnen
                leeg = not (a.teller.stand or a.teller.wacht or a.teller.geboekt)
                a.gevuld = not leeg or kenmerken.get(a.id) == a.kenmerk
            else:
                a.gevuld = False
            if not a.gevuld:
                a.teller = Teller(ts=nu, begin=nu)
            a.gekeken = a.gevuld and a.id in beurten
            if a.gekeken and beurten[a.id]:
                a.beurt = Beurt(a.id, *beurten[a.id])
        for n in self.fases:
            r = d.get("over", {}).get(str(n), {})
            self._over[n] = [Blok(*b) for b in r.get("blokken", [])]
            self._tot[n] = r.get("tot", 0.0)
        self._genegeerd = [tuple(x) for x in d.get("genegeerd", [])]
        self._gevuld = d.get("gevuld")

    def _te_bewaren(self) -> dict[str, Any]:
        return {
            "tellers": {
                a.id: a.teller.naar_dict() for a in self.apparaten.values() if a.gevuld
            },
            "kenmerken": {a.id: a.kenmerk for a in self.apparaten.values()},
            "beurten": {
                a.id: (b := a.beurt) and [b.van, b.tot, b.kwh, b.zeker, b.klaar]
                for a in self.apparaten.values()
                if a.gekeken
            },
            "over": {
                str(n): {
                    "tot": self._tot[n],
                    "blokken": [[b.van, b.tot, round(b.w)] for b in self._over[n]],
                }
                for n in self.fases
            },
            "genegeerd": self._genegeerd,
            "gevuld": self._gevuld,
        }

    async def async_bewaar(self) -> None:
        await self._store.async_save(self._te_bewaren())

    async def async_start(self) -> Callable[[], None]:
        """Luister mee en haal het laatste tijdvak uit de recorder."""
        eids = [*self.fases.values(), *(e for x in self.gemeten.values() for e in x)]
        statussen = [a.status for a in self.apparaten.values() if a.status]
        for e in eids:
            self._metingen[e] = []
            self._factor[e] = factor(self.hass, e)
        for e in statussen:
            self._status[e] = []
        for e in {*eids, *statussen}:
            # De recorder loopt iets achter; begin met de stand van nu
            if (st := self.hass.states.get(e)) is not None:
                self._meet(e, st)
        stop = async_track_state_change_event(
            self.hass, [*eids, *statussen], self._gewijzigd
        )
        nu = dt_util.utcnow()
        van = nu - timedelta(seconds=VENSTER_S + 600)
        try:
            for e in eids:
                oud = await async_vermogen(self.hass, e, van, nu)
                self._metingen[e] = _samen(oud, self._metingen[e])
            for e in statussen:
                oud = await async_lees(self.hass, e, van, nu)
                self._status[e] = _samen(oud, self._status[e])
        except Exception:
            _LOGGER.exception("Teruglezen uit de recorder is mislukt")
        return stop

    @callback
    def _gewijzigd(self, event: Event[EventStateChangedData]) -> None:
        eid, st = event.data["entity_id"], event.data["new_state"]
        if st is None:
            return
        self._meet(eid, st)

    @callback
    def _meet(self, eid: str, st: State) -> None:
        t = st.last_updated.timestamp()
        if eid in self._status:
            self._status[eid].append((t, st.state))
        if eid in self._metingen and (x := getal(st.state)) is not None:
            self._metingen[eid].append((t, x * self._factor[eid]))

    @callback
    def luister(self, f: Callable[[], None]) -> Callable[[], None]:
        self._luisteraars.append(f)
        return lambda: self._luisteraars.remove(f)

    # ── elke minuut ──
    async def async_minuut(self, _nu: datetime | None = None) -> None:
        if self._bezig:
            return
        self._bezig = True
        try:
            nu = dt_util.utcnow().timestamp()
            self._ruim_op(nu - VENSTER_S - 600)
            begonnen = [
                r[0][0] for e in self.fases.values() if (r := self._metingen[e])
            ]
            if not begonnen:
                return
            van = max(nu - VENSTER_S, min(begonnen))
            van -= van % STAP_S
            metingen = {e: list(r) for e, r in self._metingen.items()}
            status = {
                a.id: s
                for a in self.apparaten.values()
                if a.status
                and (s := tijdvakken(self._status[a.status], a.status_aan, nu))
                is not None
            }
            uit = await self.hass.async_add_executor_job(
                self._ontleed, metingen, status, van, nu
            )
            self._verwerk(uit, van, nu)
            if nu - self._onbekend_ts >= ONBEKEND_ELKE_S:
                self._onbekend_ts = nu
                await self._async_patronen()
        finally:
            self._bezig = False
        self._store.async_delay_save(self._te_bewaren, 60)
        for f in list(self._luisteraars):
            f()

    def _ruim_op(self, grens: float) -> None:
        """Houd één oudere waarde: die geldt nog aan het begin van het tijdvak."""
        for r in [*self._metingen.values(), *self._status.values()]:
            k = 0
            while k + 1 < len(r) and r[k + 1][0] <= grens:
                k += 1
            del r[:k]

    def _reeksen(
        self, metingen: dict[str, Reeks], van: float, tot: float
    ) -> dict[int, list[float]]:
        """Vermogen per fase, zonder wat al een eigen meter heeft."""
        return {
            n: trek_af(
                raster(metingen[e], van, tot),
                [raster(r, van, tot) for g in self.gemeten[n] if (r := metingen[g])],
            )
            for n, e in self.fases.items()
            if metingen[e]
        }

    def _zon(
        self, n: int, w: dict[int, list[float]]
    ) -> tuple[Callable[[float], bool], list[list[float]]]:
        if n not in self.zon:
            return (lambda _t: True), []  # geen panelen, dus ook geen wolken
        return self.donker, [w[m] for m in self.zon if m != n and m in w]

    def _ontleed(
        self,
        metingen: dict[str, Reeks],
        status: dict[str, list[Tijdvak]],
        van: float,
        tot: float,
    ) -> dict[int, Uitslag]:
        w = self._reeksen(metingen, van, tot)
        gat = gaten([metingen[e] for e in self.fases.values()], van, tot)
        uit = {}
        for n, x in w.items():
            is_donker, andere = self._zon(n, w)
            uit[n] = ontleed(x, van, self.profielen(n), status, is_donker, andere)
            twijfel_bij_gat(uit[n].beurten, gat)
        return uit

    def profielen(self, n: int) -> list[Profiel]:
        return [p for a in self.apparaten.values() for p in a.profielen if p.fase == n]

    @callback
    def _verwerk(self, uit: dict[int, Uitslag], van: float, nu: float) -> None:
        for a in self.apparaten.values():
            fases = {p.fase for p in a.profielen} & set(self.fases)
            if not fases or not fases <= set(uit):
                continue
            eigen = a.eigen([b for n in sorted(fases) for b in uit[n].beurten])
            nog_aan = [x for b in eigen for x in b.blokken if not x.klaar]
            a.vermogen = sum(x.w for x in nog_aan)
            a.aan = bool(nog_aan) or any(nu - b.tot <= AAN_S for b in eigen)
            if a.gevuld:
                a.teller.werk_bij(eigen, nu, van, a.vermogen)
            if eigen:
                a.beurt = eigen[-1]
        for n, u in uit.items():
            self._onthoud(n, u.over, nu - RUST_S)

    # ── oude beurten ──
    async def async_vul_tellers(self) -> None:
        """Laat nieuwe tellers beginnen met wat de recorder nog weet."""
        nieuw = [a for a in self.apparaten.values() if not (a.gevuld and a.gekeken)]
        if not nieuw:
            return
        try:
            await self._async_vul_tellers(nieuw)
        except Exception:
            _LOGGER.exception(
                "Oude beurten overnemen is mislukt; de teller begint op 0"
            )
        nu = dt_util.utcnow().timestamp()
        for a in nieuw:
            a.gekeken = True
            if not a.gevuld:
                a.teller = Teller(ts=nu, begin=nu)
                a.gevuld = True
        await self.async_bewaar()
        for f in list(self._luisteraars):
            f()

    async def _async_vul_tellers(self, nieuw: list[Apparaat]) -> None:
        gevonden: dict[str, list[Beurt]] = {a.id: [] for a in nieuw}
        fases = {p.fase for a in nieuw for p in a.profielen}
        statussen = {a.status for a in self.apparaten.values() if a.status}
        nu = dt_util.utcnow()
        meldingen = {
            e: await async_lees(self.hass, e, nu - timedelta(days=ZOEK_DAGEN), nu)
            for e in statussen
        }
        begin = 0.0
        async for w, van, tot, dag_tot, gat in self._dagen(OVERLAP_S):
            begin = begin or van
            status = {
                a.id: s
                for a in self.apparaten.values()
                if a.status
                and (s := tijdvakken(meldingen[a.status], a.status_aan, tot))
                is not None
            }

            def reken(w=w, van=van, gat=gat, status=status) -> list[Beurt]:
                uit = []
                for n in fases & set(w):
                    is_donker, andere = self._zon(n, w)
                    u = ontleed(w[n], van, self.profielen(n), status, is_donker, andere)
                    twijfel_bij_gat(u.beurten, gat)
                    uit += u.beurten
                return uit

            alle = await self.hass.async_add_executor_job(reken)
            for a in nieuw:
                r = gevonden[a.id]
                for b in a.eigen(alle):
                    # Wat de vorige dag al zag, niet nog eens tellen
                    if b.van < dag_tot and all(b.van >= x.tot for x in r):
                        r.append(b)
        if not begin:
            return
        eind = dt_util.utcnow().timestamp()
        register = er.async_get(self.hass)
        for a in nieuw:
            beurten = gevonden[a.id]
            if beurten and (a.beurt is None or a.beurt.van < beurten[-1].van):
                a.beurt = beurten[-1]
            if a.gevuld:
                continue
            # Een beurt die nog loopt, telt de teller straks zelf
            tussen = a.profiel.tussen
            lopend = [b.van for b in beurten if eind - b.tot <= tussen]
            grens = min([eind, *lopend])
            oud = [b for b in beurten if b.zeker and b.van < grens]
            stand = sum(b.kwh for b in oud)
            eid = register.async_get_entity_id("sensor", DOMAIN, f"{a.id}_energie")
            if eid is not None:
                rijen = []
                for stap in (3600, 300):
                    van, tot = (int(t // stap) * stap for t in (begin, eind))
                    r = standen(oud, van, tot, stap)
                    if r and stap == 300:
                        r[-1] = (r[-1][0], stand)
                    # Begin op nul: de eerste stand geldt overal als beginpunt
                    rijen.append([(van - stap, 0.0), *r] if r else [])
                if any(rijen):
                    await async_schrijf_standen(self.hass, eid, *rijen)
            a.teller = Teller(stand=stand, ts=eind, begin=grens)
            a.gevuld = True

    # ── onbekende patronen ──
    def _onthoud(self, n: int, over: Sequence[Blok], rust: float) -> None:
        self._over[n] += [
            b for b in over if b.klaar and b.van > self._tot[n] and b.van <= rust
        ]
        self._tot[n] = max(self._tot[n], rust)
        grens = rust - BEWAAR_DAGEN * 86400
        self._over[n] = [b for b in self._over[n] if b.van > grens]

    async def _async_patronen(self) -> None:
        over = {n: list(r) for n, r in self._over.items()}

        def reken() -> list[tuple[int, Patroon]]:
            uit = []
            for n, blokken in over.items():
                kort = [p for p in self.profielen(n) if p.soort == KORT]
                rest = [b for b in blokken if not any(_hoort_bij(b, p) for p in kort)]
                # Wolken zijn er al uitgehaald als er andere fases met zon zijn
                is_donker = (
                    (lambda _t: True)
                    if n not in self.zon or len(self.zon) > 1
                    else self.donker
                )
                uit += [
                    (n, p)
                    for p in patronen(rest, donker=is_donker)
                    if not self._is_genegeerd(n, p)
                ]
            return uit

        self.patronen = await self.hass.async_add_executor_job(reken)

    def _is_genegeerd(self, n: int, p: Patroon) -> bool:
        return any(
            n == m and abs(p.w - w) <= 0.12 * w and duur / 2 <= p.duur <= duur * 2
            for m, w, duur in self._genegeerd
        )

    async def async_negeer(self, n: int, p: Patroon) -> None:
        self._genegeerd.append((n, p.w, p.duur))
        self.patronen = [x for x in self.patronen if x != (n, p)]
        await self.async_bewaar()
        for f in list(self._luisteraars):
            f()

    async def async_vul_onbekend(self) -> None:
        """Bekijk de hele historie als er een apparaat bij kwam of veranderde."""
        nu = str([sorted(map(str, self.profielen(n))) for n in self.fases])
        if self._gevuld != nu:
            try:
                await self._async_vul(nu)
            except Exception:
                _LOGGER.exception("Zoeken naar onbekende patronen is mislukt")
                return
        await self._async_patronen()
        for f in list(self._luisteraars):
            f()

    async def _async_vul(self, kenmerk: str) -> None:
        nieuw: dict[int, list[Blok]] = {n: [] for n in self.fases}
        begin = rust = 0.0
        async for w, van, tot, _, _ in self._dagen():
            begin = begin or van

            def reken(w=w, van=van) -> dict[int, list[Blok]]:
                uit = {}
                for n, x in w.items():
                    is_donker, andere = self._zon(n, w)
                    u = ontleed(x, van, self.profielen(n), None, is_donker, andere)
                    uit[n] = u.over
                return uit

            for n, r in (await self.hass.async_add_executor_job(reken)).items():
                nieuw[n] += [b for b in r if b.klaar]
            rust = tot - RUST_S
        if not begin:
            return
        for n, r in nieuw.items():
            oud = [b for b in self._over[n] if b.van < begin or b.van > rust]
            self._over[n] = sorted(
                [*oud, *(b for b in r if b.van <= rust)], key=lambda b: b.van
            )
            self._tot[n] = max(self._tot[n], rust)
        self._gevuld = kenmerk

    # ── zoeken ──
    async def _dagen(self, overlap: float = 0):
        """Per dag het vermogen per fase, voor zover de recorder dat nog heeft.

        Geeft ook het einde van de dag zonder `overlap`, en de gaten.
        """
        eids = [*self.fases.values(), *(e for x in self.gemeten.values() for e in x)]
        nu = dt_util.utcnow()
        for k in range(ZOEK_DAGEN, 0, -1):
            van, dag_tot = nu - timedelta(days=k), nu - timedelta(days=k - 1)
            tot = min(dag_tot + timedelta(seconds=overlap), nu)
            metingen = {e: await async_vermogen(self.hass, e, van, tot) for e in eids}
            begonnen = [r[0][0] for e in self.fases.values() if (r := metingen[e])]
            if not begonnen:
                continue
            a = max(van.timestamp(), min(begonnen))
            b = tot.timestamp()
            w = await self.hass.async_add_executor_job(self._reeksen, metingen, a, b)
            if b - a > 600:
                gat = gaten([metingen[e] for e in self.fases.values()], a, b)
                yield w, a, b, dag_tot.timestamp(), gat

    async def async_zoek(self, soort: str) -> list[Voorstel]:
        """Zoek op alle fases naar dit soort apparaat, het beste voorstel eerst."""
        dagen = [x[:3] async for x in self._dagen()]

        def reken() -> list[Voorstel]:
            uit = []
            for n in self.fases:
                stukken = [(w[n], a) for w, a, _ in dagen if n in w]
                andere = [self._zon(n, w)[1] for w, _, _ in dagen if n in w]
                uit += voorstellen(
                    stukken,
                    soort,
                    n,
                    self.profielen(n),
                    self._zon(n, {})[0],
                    andere,
                )
            return sorted(uit, key=lambda v: -v.score)

        return await self.hass.async_add_executor_job(reken)


def _hoort_bij(b: Blok, p: Profiel) -> bool:
    return p.laag <= b.w <= p.hoog and p.duur_min <= b.duur <= p.duur_max


def _samen(oud: list, nieuw: list) -> list:
    """Wat tijdens het teruglezen binnenkwam, sluit erop aan."""
    grens = nieuw[0][0] if nieuw else float("inf")
    return [x for x in oud if x[0] < grens] + nieuw
