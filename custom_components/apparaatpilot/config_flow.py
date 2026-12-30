"""Instellen: de fases, en per apparaat zoeken en bevestigen."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import selector as sel
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import (
    DOMAIN,
    EXTRA,
    FASES,
    STATUS,
    STATUS_AAN,
    SUB_APPARAAT,
    VERMOGEN_EENHEDEN,
    ZON_FASES,
    fase,
    gemeten,
)
from .kern.herken import Beurt
from .kern.onbekend import Patroon
from .kern.soorten import KORT, SOORTEN, Profiel, standaard
from .kern.zoek import Voorstel

_LOGGER = logging.getLogger(__name__)

ONBEKEND = "onbekend"
ZELF = "zelf"
MAX_VOORSTELLEN = 5

_VERMOGEN = sel.EntitySelectorConfig(domain="sensor", device_class="power")
_vermogen = sel.EntitySelector(_VERMOGEN)
_vermogens = sel.EntitySelector({**_VERMOGEN, "multiple": True})
_tekst = sel.TextSelector()


def _keuze(opties: list, **extra: Any) -> sel.SelectSelector:
    return sel.SelectSelector(
        sel.SelectSelectorConfig(
            options=opties, mode=sel.SelectSelectorMode.LIST, **extra
        )
    )


def _getal(eenheid: str, hoogste: float) -> sel.NumberSelector:
    return sel.NumberSelector(
        sel.NumberSelectorConfig(
            min=0,
            max=hoogste,
            step="any",
            unit_of_measurement=eenheid,
            mode=sel.NumberSelectorMode.BOX,
        )
    )


GRENZEN = ("laag", "hoog", "duur_min", "duur_max", "tussen")

FASE_SCHEMA = vol.Schema(
    {
        vol.Required(fase(1)): _vermogen,
        vol.Optional(fase(2)): _vermogen,
        vol.Optional(fase(3)): _vermogen,
        vol.Optional(ZON_FASES): _keuze(
            [str(n) for n in FASES], multiple=True, translation_key="fase"
        ),
        **{vol.Optional(gemeten(n)): _vermogens for n in FASES},
    }
)

GRENZEN_SCHEMA = vol.Schema(
    {
        vol.Required("naam"): _tekst,
        vol.Required("fase"): _keuze([str(n) for n in FASES], translation_key="fase"),
        vol.Required("laag"): _getal("W", 20000),
        vol.Required("hoog"): _getal("W", 20000),
        vol.Required("duur_min"): _getal("min", 600),
        vol.Required("duur_max"): _getal("min", 600),
        vol.Required("tussen"): _getal("min", 600),
    }
)
WIJZIG_SCHEMA = GRENZEN_SCHEMA.extend({vol.Optional(STATUS): sel.EntitySelector()})


class ApparaatpilotFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, _entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUB_APPARAAT: ApparaatFlow}

    async def async_step_user(self, invoer: Any = None) -> ConfigFlowResult:
        return self._toon("user", invoer, None)

    async def async_step_reconfigure(self, invoer: Any = None) -> ConfigFlowResult:
        return self._toon("reconfigure", invoer, self._get_reconfigure_entry())

    def _fouten(self, invoer: dict[str, Any]) -> dict[str, str]:
        fouten = {}
        gezien: set[str] = set()
        for n in FASES:
            for veld in (fase(n), gemeten(n)):
                x = invoer.get(veld) or []
                for eid in [x] if isinstance(x, str) else x:
                    st = self.hass.states.get(eid)
                    if st is None:
                        fouten[veld] = "bestaat_niet"
                    elif (
                        st.attributes.get("unit_of_measurement")
                        not in VERMOGEN_EENHEDEN
                    ):
                        fouten[veld] = "geen_vermogen"
                    elif eid in gezien:
                        fouten[veld] = "dubbel"
                    gezien.add(eid)
            if invoer.get(gemeten(n)) and not invoer.get(fase(n)):
                fouten[gemeten(n)] = "fase_ontbreekt"
        if any(not invoer.get(fase(int(n))) for n in invoer.get(ZON_FASES, [])):
            fouten[ZON_FASES] = "fase_ontbreekt"
        return fouten

    @callback
    def _toon(
        self, stap: str, invoer: Any, entry: ConfigEntry | None
    ) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if invoer is not None and not (fouten := self._fouten(invoer)):
            if entry is not None:
                # De integratie herlaadt zelf als de gegevens wijzigen.
                self.hass.config_entries.async_update_entry(entry, data=invoer)
                return self.async_abort(reason="reconfigure_successful")
            return self.async_create_entry(title="Apparaatpilot", data=invoer)
        voor = invoer if invoer is not None else (entry.data if entry else None)
        return self.async_show_form(
            step_id=stap,
            data_schema=self.add_suggested_values_to_schema(FASE_SCHEMA, voor),
            errors=fouten,
        )


def _moment(ts: float) -> str:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).strftime("%d-%m %H:%M")


def _regel(b: Beurt) -> str:
    kwh = f"{b.kwh:.2f}".replace(".", ",")
    twijfel = "" if b.zeker else " (?)"
    return (
        f"  - {_moment(b.van)}, {round((b.tot - b.van) / 60)} min, {kwh} kWh{twijfel}"
    )


def _duur(s: float) -> str:
    return f"{s:.0f} s" if s < 90 else f"{round(s / 60)} min"


def _van_patroon(n: int, p: Patroon) -> dict[str, Any]:
    return _gegevens(
        standaard("", KORT, n).met(
            laag=p.w * 0.86,
            hoog=p.w * 1.14,
            duur_min=max(p.duur / 2, 10),
            duur_max=p.duur * 2,
        )
    )


def _gegevens(p: Profiel) -> dict[str, Any]:
    return {
        "soort": p.soort,
        "fase": p.fase,
        **{k: round(getattr(p, k)) for k in GRENZEN},
    }


def _opties(reeksen: dict[str, tuple[str, Any]]) -> list[sel.SelectOptionDict]:
    return [
        sel.SelectOptionDict(value=k, label=label) for k, (label, _) in reeksen.items()
    ]


def _extra_veld(reeksen: dict[str, tuple[str, Any]]) -> dict[Any, Any]:
    if not reeksen:
        return {}
    return {vol.Optional(EXTRA): _keuze(_opties(reeksen), multiple=True)}


class ApparaatFlow(ConfigSubentryFlow):
    """Soort kiezen, zoeken in de laatste dagen en het resultaat bevestigen."""

    def __init__(self) -> None:
        self._soort = ""
        self._naam = ""
        self._status: dict[str, Any] = {}
        self._taak: asyncio.Task[list[Voorstel]] | None = None
        self._voorstellen: list[Voorstel] = []
        self._profiel: Profiel | None = None
        self._extra: list[dict[str, Any]] = []
        self._sub: Any = None  # het apparaat dat gewijzigd wordt

    @property
    def _dienst(self):
        return self._get_entry().runtime_data

    @property
    def _fase(self) -> str:
        return "Fase" if self.hass.config.language == "nl" else "Phase"

    def _patronen(self) -> dict[str, tuple[str, dict[str, Any]]]:
        """Per onbekend patroon een sleutel, een omschrijving en de grenzen."""
        uit = {}
        for n, p in self._dienst.patronen:
            laatst = ", ".join(_moment(t) for t in p.keren[-3:])
            uit[f"{n}-{p.w}-{p.duur}"] = (
                f"{self._fase} {n}, {p.w} W, {_duur(p.duur)}, "
                f"{len(p.keren)}x ({laatst})",
                _van_patroon(n, p),
            )
        return uit

    def _reeksen(self, al: Any = ()) -> dict[str, tuple[str, dict[str, Any]]]:
        """Wat bij een apparaat kan horen: wat er al bij zit, en de patronen."""
        uit = {
            "al-" + "-".join(str(d[k]) for k in ("fase", *GRENZEN)): (
                f"{self._fase} {d['fase']}, {d['laag']}-{d['hoog']} W, "
                f"{_duur(d['duur_min'])} - {_duur(d['duur_max'])}",
                dict(d),
            )
            for d in al
        }
        return uit | self._patronen()

    def _naam_bezet(self, naam: str, behalve: Any = None) -> bool:
        return not naam or any(
            s.title.lower() == naam.lower()
            for s in self._get_entry().subentries.values()
            if s is not behalve
        )

    async def async_step_user(self, invoer: Any = None) -> SubentryFlowResult:
        if self._get_entry().state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="niet_geladen")
        fouten: dict[str, str] = {}
        if invoer is not None:
            self._soort = invoer["soort"]
            self._naam = invoer.get("naam", "").strip()
            if self._soort == ONBEKEND:
                return await self.async_step_patroon()
            self._status = {}
            if self._naam_bezet(self._naam):
                fouten["naam"] = "naam_bezet"
            elif invoer.get(STATUS):
                self._status = {STATUS: invoer[STATUS]}
                return await self.async_step_status()
            else:
                return await self.async_step_zoeken()
        soorten = [s for s in SOORTEN if s != KORT]
        if self._dienst.patronen:
            soorten.append(ONBEKEND)
        schema = vol.Schema(
            {
                vol.Required("soort"): _keuze(soorten, translation_key="soort"),
                vol.Optional("naam"): _tekst,
                vol.Optional(STATUS): sel.EntitySelector(),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, invoer),
            errors=fouten,
        )

    async def async_step_status(self, invoer: Any = None) -> SubentryFlowResult:
        """Kies uit de standen van de sensor zelf.

        Op het scherm staat vaak een vertaling; bewaard wordt wat de sensor meldt.
        """
        eid = self._status[STATUS]
        fouten: dict[str, str] = {}
        if invoer is not None:
            aan = invoer[STATUS_AAN]
            st = self.hass.states.get(eid)
            opties = st.attributes.get("options") if st else None
            if not aan:
                fouten[STATUS_AAN] = "status_leeg"
            elif opties and not set(aan) <= set(opties):
                fouten[STATUS_AAN] = "status_onbekend"
            else:
                self._status[STATUS_AAN] = aan
                if self._sub is not None:
                    return self._bewaar(self._sub)
                return await self.async_step_zoeken()
        return self._toon_status(invoer, fouten)

    @callback
    def _toon_status(self, invoer: Any = None, fouten: Any = None):
        schema = vol.Schema(
            {
                vol.Required(STATUS_AAN): sel.StateSelector(
                    sel.StateSelectorConfig(
                        entity_id=self._status[STATUS], multiple=True
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="status",
            data_schema=self.add_suggested_values_to_schema(
                schema, invoer or self._status
            ),
            errors=fouten or {},
        )

    # ── zoeken ──
    async def async_step_zoeken(self, _invoer: Any = None) -> SubentryFlowResult:
        # Ook als het zoeken meteen klaar is eerst de voortgang tonen; anders krijgt
        # de volgende stap de invoer van de vorige
        if nieuw := self._taak is None:
            self._taak = self.hass.async_create_task(
                self._dienst.async_zoek(self._soort)
            )
        if nieuw or not self._taak.done():
            return self.async_show_progress(
                step_id="zoeken", progress_action="zoeken", progress_task=self._taak
            )
        try:
            self._voorstellen = self._taak.result()[:MAX_VOORSTELLEN]
        except Exception:
            _LOGGER.exception("Zoeken is mislukt")
            self._voorstellen = []
        return self.async_show_progress_done(
            next_step_id="kiezen" if self._voorstellen else "niets"
        )

    async def async_step_kiezen(self, invoer: Any = None) -> SubentryFlowResult:
        reeksen = self._reeksen()
        if invoer is not None:
            gekozen = invoer.get(EXTRA, [])
            if not set(gekozen) <= set(reeksen):
                return self.async_abort(reason="patroon_weg")
            self._extra = [reeksen[k][1] for k in gekozen]
            if invoer["voorstel"] == ZELF:
                self._profiel = self._voorstellen[0].profiel
                return await self.async_step_grenzen()
            return self._maak(self._voorstellen[int(invoer["voorstel"])].profiel)
        opties, tekst = [], []
        for i, v in enumerate(self._voorstellen):
            w = round((v.profiel.laag + v.profiel.hoog) / 2, -1)
            kop = f"{self._fase} {v.profiel.fase}, {w:.0f} W, {len(v.beurten)}x"
            opties.append(sel.SelectOptionDict(value=str(i), label=kop))
            tekst.append(f"**{kop}**\n" + "\n".join(map(_regel, v.beurten[-8:])))
        opties.append(sel.SelectOptionDict(value=ZELF, label=ZELF))
        return self.async_show_form(
            step_id="kiezen",
            data_schema=vol.Schema(
                {
                    vol.Required("voorstel", default="0"): _keuze(
                        opties, translation_key="voorstel"
                    ),
                    **_extra_veld(reeksen),
                }
            ),
            description_placeholders={
                "naam": self._naam,
                "beurten": "\n\n".join(tekst),
            },
        )

    async def async_step_niets(self, invoer: Any = None) -> SubentryFlowResult:
        """Niets gevonden: laat de grenzen zelf invullen."""
        if invoer is None:
            return self.async_show_form(step_id="niets", data_schema=vol.Schema({}))
        self._profiel = standaard("", self._soort, 1)
        return await self.async_step_grenzen()

    async def async_step_grenzen(self, invoer: Any = None) -> SubentryFlowResult:
        return self._grenzen("grenzen", invoer, None)

    async def async_step_reconfigure(self, invoer: Any = None) -> SubentryFlowResult:
        sub = self._get_reconfigure_subentry()
        d = sub.data
        self._soort, self._naam = d["soort"], sub.title
        self._status = {k: d[k] for k in (STATUS, STATUS_AAN) if d.get(k)}
        self._profiel = Profiel(
            "",
            d["soort"],
            int(d["fase"]),
            *(d[k] for k in GRENZEN),
        )
        self._extra = list(d.get(EXTRA, ()))
        return self._grenzen("reconfigure", invoer, sub)

    @callback
    def _grenzen(self, stap: str, invoer: Any, sub: Any) -> SubentryFlowResult:
        fouten: dict[str, str] = {}
        fases = [str(n) for n in FASES if self._get_entry().data.get(fase(n))]
        reeksen = {}  # bij toevoegen zijn de reeksen al gekozen
        if sub is not None:
            if self._get_entry().state is not ConfigEntryState.LOADED:
                return self.async_abort(reason="niet_geladen")
            reeksen = self._reeksen(self._extra)
        if invoer is not None:
            naam = invoer["naam"].strip()
            if self._naam_bezet(naam, sub):
                fouten["naam"] = "naam_bezet"
            elif invoer["fase"] not in fases:
                fouten["fase"] = "fase_ontbreekt"
            elif invoer["laag"] >= invoer["hoog"]:
                fouten["hoog"] = "volgorde"
            elif invoer["duur_min"] >= invoer["duur_max"]:
                fouten["duur_max"] = "volgorde"
            elif not set(invoer.get(EXTRA, [])) <= set(reeksen):
                return self.async_abort(reason="patroon_weg")
            else:
                self._naam = naam
                self._profiel = p = Profiel(
                    "",
                    self._soort,
                    int(invoer["fase"]),
                    invoer["laag"],
                    invoer["hoog"],
                    *(invoer[k] * 60 for k in ("duur_min", "duur_max", "tussen")),
                )
                if sub is None:
                    return self._maak(p)
                self._sub = sub
                self._extra = [reeksen[k][1] for k in invoer.get(EXTRA, [])]
                if (eid := invoer.get(STATUS)) is None:
                    self._status = {}
                    return self._bewaar(sub)
                if eid != self._status.get(STATUS):
                    self._status = {STATUS: eid}
                return self._toon_status()
        p = self._profiel
        voor = invoer or {
            "naam": self._naam,
            "fase": str(p.fase),
            "laag": round(p.laag),
            "hoog": round(p.hoog),
            **{
                k: round(getattr(p, k) / 60, 2)
                for k in ("duur_min", "duur_max", "tussen")
            },
            **self._status,
            EXTRA: [k for k in reeksen if k.startswith("al-")],
        }
        schema = GRENZEN_SCHEMA
        if sub is not None:
            schema = WIJZIG_SCHEMA.extend(_extra_veld(reeksen))
        return self.async_show_form(
            step_id=stap,
            data_schema=self.add_suggested_values_to_schema(schema, voor),
            errors=fouten,
        )

    def _bewaar(self, sub: Any) -> SubentryFlowResult:
        return self.async_update_and_abort(
            self._get_entry(), sub, title=self._naam, data=self._data(self._profiel)
        )

    def _data(self, p: Profiel) -> dict[str, Any]:
        extra = {EXTRA: self._extra} if self._extra else {}
        return {**_gegevens(p), **self._status, **extra}

    def _maak(self, p: Profiel) -> SubentryFlowResult:
        return self.async_create_entry(title=self._naam, data=self._data(p))

    # ── onbekend patroon ──
    async def async_step_patroon(self, invoer: Any = None) -> SubentryFlowResult:
        """Een of meer patronen worden samen één apparaat."""
        fouten: dict[str, str] = {}
        patronen = self._patronen()
        if invoer is not None:
            keuze = invoer["patroon"]
            naam = invoer.get("naam", "").strip()
            if not set(keuze) <= set(patronen):
                return self.async_abort(reason="patroon_weg")
            if not keuze:
                fouten["patroon"] = "patroon_leeg"
            elif invoer.get("negeren"):
                for n, p in list(self._dienst.patronen):
                    if f"{n}-{p.w}-{p.duur}" in keuze:
                        await self._dienst.async_negeer(n, p)
                return self.async_abort(reason="genegeerd")
            elif self._naam_bezet(naam):
                fouten["naam"] = "naam_bezet"
            else:
                eerste, *rest = (d for k, (_, d) in patronen.items() if k in keuze)
                extra = {EXTRA: rest} if rest else {}
                return self.async_create_entry(title=naam, data={**eerste, **extra})
        schema = vol.Schema(
            {
                vol.Required("patroon"): _keuze(_opties(patronen), multiple=True),
                vol.Optional("naam"): _tekst,
                vol.Optional("negeren", default=False): sel.BooleanSelector(),
            }
        )
        voor = invoer if invoer is not None else {"naam": self._naam}
        return self.async_show_form(
            step_id="patroon",
            data_schema=self.add_suggested_values_to_schema(schema, voor),
            errors=fouten,
        )
