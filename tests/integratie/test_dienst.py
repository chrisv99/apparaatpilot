"""Meten, tellen, herstarten en onbekende patronen."""

from datetime import timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.components.recorder.tasks import StatisticsTask
import pytest

from .conftest import T0, VAAT

EID = "sensor.vaatwasser_energie"

KWH = (9 * 2100 + 17 * 2100) / 60000


async def vaatwasser(p, rust=5) -> None:
    await p.loop(3)
    await p.loop(9, f1=2100)
    await p.loop(100)
    await p.loop(17, f1=2100)
    await p.loop(rust)


async def test_teller_loopt_en_beurt_is_te_zien(hass, proef) -> None:
    await proef.start([("Vaatwasser", VAAT)])
    s = hass.states.get("sensor.vaatwasser_energie")
    assert s.state == "0.0"
    assert s.attributes["state_class"] == "total_increasing"
    assert s.attributes["unit_of_measurement"] == "kWh"

    await proef.loop(3)
    await proef.loop(7, f1=2100)
    assert hass.states.get("binary_sensor.vaatwasser_aan").state == "on"
    w = float(hass.states.get("sensor.vaatwasser_geschat_vermogen").state)
    assert w == pytest.approx(2100, abs=30)
    # Eén blok is nog twijfel
    assert hass.states.get("sensor.vaatwasser_energie").state == "0.0"
    await proef.loop(2, f1=2100)
    await proef.loop(100)
    assert hass.states.get("binary_sensor.vaatwasser_aan").state == "off"
    await proef.loop(17, f1=2100)
    await proef.loop(5)
    stand = float(hass.states.get("sensor.vaatwasser_energie").state)
    assert stand == pytest.approx(KWH, rel=0.03)
    b = hass.states.get("sensor.vaatwasser_laatste_beurt")
    assert b.attributes["zeker"] is True


async def test_herstart_midden_in_een_beurt(hass, proef) -> None:
    await proef.start([("Vaatwasser", VAAT)])
    await proef.loop(3)
    await proef.loop(9, f1=2100)
    await proef.loop(100)
    await proef.loop(8, f1=2100)
    await proef.opgeslagen()
    voor = float(hass.states.get("sensor.vaatwasser_energie").state)
    assert voor > 0
    await hass.config_entries.async_unload(proef.entry.entry_id)
    await proef.loop(1, f1=2100)
    await proef.opgeslagen()
    assert await hass.config_entries.async_setup(proef.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert float(hass.states.get("sensor.vaatwasser_energie").state) >= voor
    await proef.loop(8, f1=2100)
    await proef.loop(5)
    stand = float(hass.states.get("sensor.vaatwasser_energie").state)
    assert stand == pytest.approx(KWH, rel=0.05)


async def statistieken(hass, periode):
    def lees():
        return statistics_during_period(
            hass, T0 - timedelta(days=30), None, {EID}, periode, None, {"state", "sum"}
        ).get(EID, [])

    return await get_instance(hass).async_add_executor_job(lees)


async def test_oude_beurten_zitten_er_meteen_in(hass, proef) -> None:
    proef.nu = T0 - timedelta(days=2, hours=1)
    proef.freezer.move_to(proef.nu)
    await vaatwasser(proef, 160)
    await proef.opgeslagen()
    proef.nu = T0
    proef.freezer.move_to(T0)
    await proef.start([("Vaatwasser", VAAT)])
    stand = float(hass.states.get(EID).state)
    assert stand == pytest.approx(KWH, rel=0.03)

    uren = await statistieken(hass, "hour")
    standen = [r["state"] for r in uren]
    assert standen == sorted(standen)
    assert standen[:2] == [0, pytest.approx(0.315, abs=0.02)]
    assert standen[-1] == stand
    assert all(r["state"] == r["sum"] for r in uren)
    # Op de goede tijd: het eerste blok in het eerste uur, het tweede twee uur later
    vijf = await statistieken(hass, "5minute")
    eerste = next(r["start"] for r in vijf if r["state"] > 0)
    assert eerste == pytest.approx((T0 - timedelta(days=2, hours=1)).timestamp(), abs=1)
    assert vijf[-1]["state"] == stand

    # Home Assistant telt vanaf deze stand verder
    await proef.loop(3)
    await proef.opgeslagen()
    get_instance(hass).queue_task(
        StatisticsTask(T0.replace(minute=0), fire_events=False)
    )
    await proef.opgeslagen()
    laatste = (await statistieken(hass, "5minute"))[-1]
    assert laatste["start"] == T0.timestamp()
    assert (laatste["state"], laatste["sum"]) == (stand, stand)

    # Een herstart telt ze niet nog eens
    await hass.config_entries.async_reload(proef.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert float(hass.states.get(EID).state) == stand


async def test_beurt_die_loopt_bij_het_toevoegen_telt_een_keer(hass, proef) -> None:
    await proef.loop(3)
    await proef.loop(9, f1=2100)
    await proef.loop(100)
    await proef.loop(8, f1=2100)
    await proef.opgeslagen()
    await proef.start([("Vaatwasser", VAAT)])
    assert hass.states.get(EID).state == "0"
    await proef.loop(9, f1=2100)
    await proef.loop(25)
    assert float(hass.states.get(EID).state) == pytest.approx(KWH, rel=0.04)


async def test_uitval_van_de_meter_telt_niet_mee(hass, proef) -> None:
    await proef.start([("Vaatwasser", VAAT)])
    await proef.loop(3)
    await proef.loop(9, f1=2100)
    await proef.loop(100)
    await proef.loop(10, f1=2100)
    # De meter valt weg en komt pas terug als alles uit is
    for n in ("f1", "f2"):
        hass.states.async_set(f"sensor.{n}", "unavailable")
    proef.nu += timedelta(minutes=20)
    await proef.loop(6)
    na = float(hass.states.get("sensor.vaatwasser_energie").state)
    # Alleen wat tot de uitval gemeten is: 9 en 10 minuten
    assert na <= 19 * 2100 / 60000 + 0.01


async def test_al_gemeten_verbruiker_gaat_eraf(hass, proef) -> None:
    proef.zet("airco", 0.0, "kW")
    await proef.start([("Vaatwasser", VAAT)], gemeten_1=["sensor.airco"])
    await proef.loop(3)
    proef.zet("airco", 2.1, "kW")
    await proef.loop(9, f1=2100)
    assert hass.states.get("binary_sensor.vaatwasser_aan").state == "off"
    assert hass.states.get("sensor.vaatwasser_geschat_vermogen").state == "0"


async def test_statussensor_begrenst_de_beurt(hass, proef) -> None:
    hass.states.async_set("sensor.was", "ready")
    was = {
        "soort": "wasmachine",
        "fase": 2,
        "laag": 1800,
        "hoog": 2250,
        "duur_min": 30,
        "duur_max": 2400,
        "tussen": 2700,
        "status": "sensor.was",
        "status_aan": ["run"],
    }
    await proef.start([("Was", was)])
    await proef.loop(3)
    await proef.loop(5, f2=2000)  # iets anders: de machine meldt niets
    await proef.loop(10)
    assert hass.states.get("sensor.was_energie").state == "0.0"
    hass.states.async_set("sensor.was", "run")
    await proef.loop(5)
    await proef.loop(6, f2=2000)
    await proef.loop(5)
    hass.states.async_set("sensor.was", "finished")
    await proef.loop(3)
    stand = float(hass.states.get("sensor.was_energie").state)
    assert stand == pytest.approx(6 * 2000 / 60000, rel=0.05)


async def test_beurt_over_de_daggrens(hass, proef) -> None:
    """De historie gaat per dag; een beurt eroverheen telt precies een keer."""
    proef.nu = T0 - timedelta(days=2, hours=1)
    proef.freezer.move_to(proef.nu)
    await vaatwasser(proef, 160)
    await proef.opgeslagen()
    # De daggrens valt nu tussen de twee blokken
    proef.nu = T0 - timedelta(minutes=5)
    proef.freezer.move_to(proef.nu)
    await proef.loop(5)
    await proef.start([("Vaatwasser", VAAT)])
    assert float(hass.states.get(EID).state) == pytest.approx(KWH, rel=0.03)


async def test_laatste_beurt_uit_de_historie(hass, proef, hass_storage) -> None:
    proef.nu = T0 - timedelta(days=2, hours=1)
    proef.freezer.move_to(proef.nu)
    await vaatwasser(proef, 160)
    await proef.opgeslagen()
    proef.nu = T0
    proef.freezer.move_to(T0)
    await proef.start([("Vaatwasser", VAAT)])
    e = "sensor.vaatwasser_laatste_beurt"
    b = hass.states.get(e)
    assert b.attributes["kwh"] == pytest.approx(KWH, rel=0.03)
    stand = hass.states.get(EID).state

    async def herlaad() -> None:
        await hass.config_entries.async_reload(proef.entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

    await herlaad()
    assert hass.states.get(e).state == b.state

    # Bijwerken vanaf 0.1.0, dat deze gegevens nog niet bewaarde
    await hass.config_entries.async_unload(proef.entry.entry_id)
    for k in ("beurten", "kenmerken"):
        del hass_storage["apparaatpilot"]["data"][k]
    await hass.config_entries.async_setup(proef.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(e).state == b.state
    assert hass.states.get(EID).state == stand
