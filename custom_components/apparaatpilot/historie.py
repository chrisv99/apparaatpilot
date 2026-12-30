"""Metingen teruglezen uit de recorder."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
import math
from typing import Any

from homeassistant.components.recorder import Recorder, get_instance
from homeassistant.components.recorder.db_schema import Statistics, StatisticsShortTerm
from homeassistant.components.recorder.history import state_changes_during_period
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    get_last_short_term_statistics,
    statistics_during_period,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import VERMOGEN_EENHEDEN

Reeks = list[tuple[float, float]]


def getal(waarde: Any) -> float | None:
    try:
        x = float(waarde)
    except TypeError, ValueError:
        return None
    return x if math.isfinite(x) else None


def factor(hass: HomeAssistant, eid: str) -> float:
    st = hass.states.get(eid)
    eenheid = st.attributes.get("unit_of_measurement") if st else None
    return VERMOGEN_EENHEDEN.get(eenheid, 1.0)


async def async_lees(
    hass: HomeAssistant, eid: str, van: datetime, tot: datetime
) -> list[tuple[float, str]]:
    def lees() -> list[tuple[float, str]]:
        r = state_changes_during_period(hass, van, tot, eid, no_attributes=True)
        return [(s.last_updated.timestamp(), s.state) for s in r.get(eid, [])]

    return await get_instance(hass).async_add_executor_job(lees)


async def async_vermogen(
    hass: HomeAssistant, eid: str, van: datetime, tot: datetime
) -> Reeks:
    k = factor(hass, eid)
    return [
        (t, x * k)
        for t, s in await async_lees(hass, eid, van, tot)
        if (x := getal(s)) is not None
    ]


async def async_herschrijf(
    hass: HomeAssistant,
    eid: str,
    per_uur: Sequence[tuple[int, float]],
    per_5min: Sequence[tuple[int, float]],
) -> bool:
    """Vervang standen in de statistieken; de laatste stand en som blijven gelijk.

    Onwaar als de recorder nog geen statistieken van deze sensor heeft.
    """
    instantie = get_instance(hass)

    def verschil() -> float | None:
        """Hoeveel de som van Home Assistant voorloopt op de stand."""
        r = get_last_short_term_statistics(hass, 1, eid, False, {"state", "sum"})
        if not (rijen := r.get(eid)):
            return None
        som, stand = rijen[0].get("sum"), rijen[0].get("state")
        return None if som is None or stand is None else som - stand

    erbij = await instantie.async_add_executor_job(verschil)
    if erbij is None:
        return False
    _schrijf(instantie, eid, per_uur, per_5min, erbij)
    await instantie.async_block_till_done()
    return True


def _schrijf(
    instantie: Recorder,
    eid: str,
    per_uur: Sequence[tuple[int, float]],
    per_5min: Sequence[tuple[int, float]],
    erbij: float,
) -> None:
    meta = StatisticMetaData(
        mean_type=StatisticMeanType.NONE,
        has_sum=True,
        name=None,
        source="recorder",
        statistic_id=eid,
        unit_class="energy",
        unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    )
    for rijen, tabel in ((per_uur, Statistics), (per_5min, StatisticsShortTerm)):
        if rijen:
            instantie.async_import_statistics(
                meta,
                [
                    StatisticData(
                        start=dt_util.utc_from_timestamp(t),
                        state=round(x, 3),
                        sum=round(erbij + x, 3),
                    )
                    for t, x in rijen
                ],
                tabel,
            )


async def async_schrijf_standen(
    hass: HomeAssistant,
    eid: str,
    per_uur: Sequence[tuple[int, float]],
    per_5min: Sequence[tuple[int, float]],
) -> None:
    """Zet meterstanden van vroeger in de statistieken van deze sensor.

    De korte statistieken horen erbij: Home Assistant telt vanaf de laatste
    daarvan verder. Zonder die stand zou de som terugvallen naar nul.
    """
    instantie = get_instance(hass)
    begin = min(r[0][0] for r in (per_uur, per_5min) if r)

    def vorige_som() -> float:
        """Bestond er eerder een sensor met deze naam, dan loopt zijn som door."""
        rijen = statistics_during_period(
            hass,
            dt_util.utc_from_timestamp(0),
            dt_util.utc_from_timestamp(begin),
            {eid},
            "day",
            None,
            {"sum"},
        ).get(eid)
        return (rijen[-1].get("sum") or 0.0) if rijen else 0.0

    som = await instantie.async_add_executor_job(vorige_som)
    _schrijf(instantie, eid, per_uur, per_5min, som)
    await instantie.async_block_till_done()
