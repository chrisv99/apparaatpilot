"""Laat geteld verbruik komt op de juiste tijd, ook met een herstart ertussen."""

from datetime import timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.components.recorder.tasks import StatisticsTask
import pytest

from .conftest import T0

EID = "sensor.droger_energie"
DROGER = {
    "soort": "droger",
    "fase": 2,
    "laag": 300,
    "hoog": 1000,
    "duur_min": 1800,
    "duur_max": 14400,
    "tussen": 750,
}
MINUTEN = 70


def w(minuut) -> float:
    return 400 + 350 * minuut / MINUTEN


def echt(minuut) -> float:
    """kWh na zoveel minuten drogen."""
    return sum(w(k) for k in range(max(0, min(int(minuut), MINUTEN)))) / 60000


async def loop(proef, minuten, statistiek=True, **kw) -> None:
    """Zoals `proef.loop`, met de statistieken die Home Assistant zelf maakt."""
    for _ in range(minuten):
        await proef.loop(1, **kw)
        if statistiek and proef.nu.minute % 5 == 0:
            await proef.opgeslagen()
            start = proef.nu.replace(second=0) - timedelta(minutes=5)
            get_instance(proef.hass).queue_task(StatisticsTask(start, False))
            await proef.opgeslagen()


async def drogen(proef, van=0, tot=MINUTEN) -> None:
    for k in range(van, tot):
        await loop(proef, 1, f2=w(k))


async def rijen(hass, periode):
    def lees():
        return statistics_during_period(
            hass, T0 - timedelta(days=9), None, {EID}, periode, None, {"state", "sum"}
        ).get(EID, [])

    return await get_instance(hass).async_add_executor_job(lees)


async def herstart(hass, proef, minuten=0) -> None:
    """Home Assistant ligt eruit; het vermogen wordt dan ook niet bewaard."""
    await proef.opgeslagen()
    await hass.config_entries.async_unload(proef.entry.entry_id)
    proef.nu += timedelta(minutes=minuten)
    proef.freezer.move_to(proef.nu)
    assert await hass.config_entries.async_setup(proef.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def controleer(hass, begin, marge=0.03) -> None:
    """Elke stand hoort bij wat er op dat moment verbruikt was."""
    stand = float(hass.states.get(EID).state)
    assert stand == pytest.approx(echt(MINUTEN), abs=marge)
    for periode, stap in (("5minute", 300), ("hour", 3600)):
        r = await rijen(hass, periode)
        assert len(r) >= 2
        for veld in ("state", "sum"):
            reeks = [x[veld] for x in r]
            assert reeks == sorted(reeks)
            for x in r:
                m = (x["start"] + stap - begin.timestamp()) / 60
                assert x[veld] == pytest.approx(echt(m), abs=marge), (periode, m)


@pytest.mark.parametrize(
    "wanneer", ["nooit", "tijdens", "bijlopen", "voor", "opnieuw", "na"]
)
async def test_late_droger(hass, proef, hass_storage, wanneer) -> None:
    await proef.start([("Droger", DROGER)])
    await loop(proef, 13)
    begin = proef.nu
    if wanneer == "tijdens":
        await drogen(proef, 0, 30)
        await herstart(hass, proef, 4)
        # Er veranderde intussen ook iets anders in huis
        proef.zet("f1", 900)
        await drogen(proef, 34)
    else:
        await drogen(proef)
    assert float(hass.states.get(EID).state) == 0
    await loop(proef, 5)
    if wanneer == "bijlopen":
        assert 0 < float(hass.states.get(EID).state) < echt(MINUTEN) - 0.05
        await herstart(hass, proef, 3)
    await loop(proef, 14)
    if wanneer == "voor":
        assert next(iter(proef.dienst.apparaten.values())).correctie
        await herstart(hass, proef, 2)
    if wanneer == "opnieuw":
        # Uitgevallen na het schrijven en voor het bewaren: hij doet het nog eens
        apparaat = next(iter(proef.dienst.apparaten.values()))
        open_ = apparaat.correctie.naar_dict()
        await loop(proef, 20)
        assert next(iter(proef.dienst.apparaten.values())).correctie is None
        await controleer(hass, begin)
        await hass.config_entries.async_unload(proef.entry.entry_id)
        hass_storage["apparaatpilot"]["data"]["correcties"] = {apparaat.id: open_}
        assert await hass.config_entries.async_setup(proef.entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert next(iter(proef.dienst.apparaten.values())).correctie
    await loop(proef, 30)
    if wanneer == "na":
        await herstart(hass, proef, 2)
        await loop(proef, 10)
    assert next(iter(proef.dienst.apparaten.values())).correctie is None
    await controleer(hass, begin, 0.05 if wanneer == "tijdens" else 0.03)


async def test_beurt_terwijl_apparaatpilot_lang_uit_stond(hass, proef) -> None:
    await proef.start([("Droger", DROGER)])
    await loop(proef, 13)
    await hass.config_entries.async_unload(proef.entry.entry_id)
    await loop(proef, 5, statistiek=False)
    begin = proef.nu
    for k in range(MINUTEN):
        await loop(proef, 1, statistiek=False, f2=w(k))
    # Ruim buiten het gewone tijdvak van zes uur
    for _ in range(9):
        await loop(proef, 1, statistiek=False)
        proef.nu += timedelta(minutes=59)
        proef.freezer.move_to(proef.nu)
    await proef.opgeslagen()
    assert await hass.config_entries.async_setup(proef.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await loop(proef, 25)
    await controleer(hass, begin)
