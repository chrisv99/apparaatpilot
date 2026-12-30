"""Instellen, zoeken en onbekende patronen."""

from datetime import timedelta

from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.apparaatpilot.kern.onbekend import Patroon

from .conftest import CONF, T0
from .test_dienst import vaatwasser


async def test_fases_instellen(hass, proef) -> None:
    hass.states.async_set("sensor.kwh", 1, {"unit_of_measurement": "kWh"})
    c = hass.config_entries.flow
    r = await c.async_init("apparaatpilot", context={"source": "user"})
    f = r["flow_id"]
    r = await c.async_configure(f, {"fase_1": "sensor.kwh"})
    assert r["errors"] == {"fase_1": "geen_vermogen"}
    r = await c.async_configure(f, {"fase_1": "sensor.f1", "fase_2": "sensor.f1"})
    assert r["errors"] == {"fase_2": "dubbel"}
    r = await c.async_configure(f, {"fase_1": "sensor.f1", "zon_fases": ["3"]})
    assert r["errors"] == {"zon_fases": "fase_ontbreekt"}
    r = await c.async_configure(f, CONF)
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)


async def begin(hass, proef):
    return await hass.config_entries.subentries.async_init(
        (proef.entry.entry_id, "apparaat"), context={"source": "user"}
    )


async def test_zoeken_en_bevestigen(hass, proef) -> None:
    proef.nu = T0 - timedelta(days=1)
    proef.freezer.move_to(proef.nu)
    await vaatwasser(proef, 160)
    await proef.opgeslagen()
    await proef.start()
    c = hass.config_entries.subentries
    r = await begin(hass, proef)
    r = await c.async_configure(
        r["flow_id"], {"soort": "vaatwasser", "naam": "Vaatwasser"}
    )
    assert r["type"] is FlowResultType.SHOW_PROGRESS
    await hass.async_block_till_done(wait_background_tasks=True)
    r = await c.async_configure(r["flow_id"])
    assert r["step_id"] == "kiezen"
    assert "0,91 kWh" in r["description_placeholders"]["beurten"]
    r = await c.async_configure(r["flow_id"], {"voorstel": "0"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)
    (sub,) = proef.entry.subentries.values()
    assert sub.data["fase"] == 1
    assert sub.data["laag"] < 2100 < sub.data["hoog"]
    # De beurt van gisteren zit er al in
    stand = float(hass.states.get("sensor.vaatwasser_energie").state)
    assert stand == pytest.approx(0.91, abs=0.03)

    # Dezelfde naam kan niet nog eens
    r = await begin(hass, proef)
    r = await c.async_configure(r["flow_id"], {"soort": "oven", "naam": "vaatwasser"})
    assert r["errors"] == {"naam": "naam_bezet"}


async def test_niets_gevonden_dan_zelf_invullen(hass, proef) -> None:
    await proef.loop(20)
    await proef.opgeslagen()
    await proef.start()
    c = hass.config_entries.subentries
    r = await begin(hass, proef)
    r = await c.async_configure(r["flow_id"], {"soort": "oven", "naam": "Oven"})
    await hass.async_block_till_done(wait_background_tasks=True)
    r = await c.async_configure(r["flow_id"])
    assert r["step_id"] == "niets"
    r = await c.async_configure(r["flow_id"], {})
    assert r["step_id"] == "grenzen"
    voor = {
        "naam": "Oven",
        "fase": "3",
        "laag": 1500,
        "hoog": 1800,
        "duur_min": 0.5,
        "duur_max": 15,
        "tussen": 8,
    }
    r = await c.async_configure(r["flow_id"], voor)
    assert r["errors"] == {"fase": "fase_ontbreekt"}
    r = await c.async_configure(r["flow_id"], {**voor, "fase": "2"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    (sub,) = proef.entry.subentries.values()
    assert (sub.data["fase"], sub.data["duur_min"]) == (2, 30)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize("negeren", [False, True])
async def test_onbekend_patroon(hass, proef, negeren) -> None:
    # Drie avonden een belasting van 480 W
    for dag in (3, 2, 1):
        proef.nu = T0 - timedelta(days=dag)
        proef.freezer.move_to(proef.nu)
        await proef.loop(5)
        await proef.loop(7, f2=480)
        await proef.loop(5)
    proef.nu = T0
    proef.freezer.move_to(T0)
    await proef.loop(1)
    await proef.opgeslagen()
    await proef.start()
    ((n, p),) = proef.dienst.patronen
    assert isinstance(p, Patroon)
    assert n == 2 and p.w == pytest.approx(480, abs=15) and len(p.keren) == 3
    assert hass.states.get("sensor.apparaatpilot_onbekende_patronen").state == "1"

    c = hass.config_entries.subentries
    r = await begin(hass, proef)
    r = await c.async_configure(r["flow_id"], {"soort": "onbekend"})
    assert r["step_id"] == "patroon"
    invoer = {"patroon": [f"{n}-{p.w}-{p.duur}"], "negeren": negeren}
    r = await c.async_configure(r["flow_id"], {**invoer, "naam": "Kruik"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert proef.dienst.patronen == []
    if negeren:
        assert r["reason"] == "genegeerd"
        return
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await proef.loop(5)
    await proef.loop(7, f2=480)
    await proef.loop(3)
    stand = float(hass.states.get("sensor.kruik_energie").state)
    # Drie oude beurten en deze
    assert stand == pytest.approx(4 * 480 * 7 / 60000, rel=0.1)


async def test_vertaalde_status_en_daarna_herstellen(hass, proef) -> None:
    """Met een verkeerde status telt er niets; na herstel alsnog alles."""
    opties = {"device_class": "enum", "options": ["ready", "run", "finished"]}
    proef.nu = T0 - timedelta(days=1)
    proef.freezer.move_to(proef.nu)
    hass.states.async_set("sensor.was", "ready", opties)
    await proef.loop(3)
    hass.states.async_set("sensor.was", "run", opties)
    await proef.loop(5)
    await proef.loop(6, f2=2000)
    await proef.loop(5)
    hass.states.async_set("sensor.was", "finished", opties)
    await proef.loop(3)
    await proef.opgeslagen()
    proef.nu = T0
    proef.freezer.move_to(T0)
    was = {
        "soort": "wasmachine",
        "fase": 2,
        "laag": 1800,
        "hoog": 2250,
        "duur_min": 30,
        "duur_max": 2400,
        "tussen": 2700,
        "status": "sensor.was",
        "status_aan": ["Actief"],
    }
    await proef.start([("Was", was)])
    assert float(hass.states.get("sensor.was_energie").state) == 0
    assert hass.states.get("sensor.was_laatste_beurt").state == "unknown"

    c = hass.config_entries.subentries
    (sub,) = proef.entry.subentries
    r = await c.async_init(
        (proef.entry.entry_id, "apparaat"),
        context={"source": "reconfigure", "subentry_id": sub},
    )
    f = r["flow_id"]
    invoer = {
        "naam": "Was",
        "fase": "2",
        "laag": 1800,
        "hoog": 2250,
        "duur_min": 0.5,
        "duur_max": 40,
        "tussen": 45,
        "status": "sensor.was",
    }
    r = await c.async_configure(f, invoer)
    assert r["step_id"] == "status"
    r = await c.async_configure(f, {"status_aan": ["Actief"]})
    assert r["errors"] == {"status_aan": "status_onbekend"}
    r = await c.async_configure(f, {"status_aan": []})
    assert r["errors"] == {"status_aan": "status_leeg"}
    r = await c.async_configure(f, {"status_aan": ["run"]})
    assert r["reason"] == "reconfigure_successful"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert proef.entry.subentries[sub].data["status_aan"] == ["run"]
    stand = float(hass.states.get("sensor.was_energie").state)
    assert stand == pytest.approx(6 * 2000 / 60000, rel=0.05)


async def test_status_kiezen_bij_toevoegen(hass, proef) -> None:
    hass.states.async_set("sensor.was", "ready")
    await proef.loop(20)
    await proef.opgeslagen()
    await proef.start()
    c = hass.config_entries.subentries
    r = await begin(hass, proef)
    f = r["flow_id"]
    r = await c.async_configure(
        f, {"soort": "wasmachine", "naam": "Was", "status": "sensor.was"}
    )
    assert r["step_id"] == "status"
    r = await c.async_configure(f, {"status_aan": ["run"]})
    assert r["type"] is FlowResultType.SHOW_PROGRESS
    await hass.async_block_till_done(wait_background_tasks=True)
    r = await c.async_configure(f)
    r = await c.async_configure(f, {})
    invoer = {
        "naam": "Was",
        "fase": "2",
        "laag": 1800,
        "hoog": 2250,
        "duur_min": 0.5,
        "duur_max": 40,
        "tussen": 45,
    }
    r = await c.async_configure(f, invoer)
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["data"]["status_aan"] == ["run"]
    await hass.async_block_till_done(wait_background_tasks=True)


OVEN = {
    "naam": "Oven",
    "fase": "2",
    "laag": 2900,
    "hoog": 3400,
    "duur_min": 1,
    "duur_max": 30,
    "tussen": 8,
}


async def avonden(proef, *w) -> None:
    """Drie avonden achter elkaar deze belastingen, elk 3 minuten."""
    for dag in (3, 2, 1):
        proef.nu = T0 - timedelta(days=dag)
        proef.freezer.move_to(proef.nu)
        await proef.loop(5)
        for x in w:
            await proef.loop(3, f2=x)
            await proef.loop(20)
    proef.nu = T0
    proef.freezer.move_to(T0)
    await proef.loop(1)
    await proef.opgeslagen()


def stand(hass, naam) -> float:
    return float(hass.states.get(f"sensor.{naam}_energie").state)


async def test_patronen_samen_een_apparaat(hass, proef) -> None:
    await avonden(proef, 600, 1700)
    await proef.start()
    sleutels = [f"{n}-{p.w}-{p.duur}" for n, p in proef.dienst.patronen]
    assert len(sleutels) == 2
    c = hass.config_entries.subentries
    r = await begin(hass, proef)
    f = r["flow_id"]
    await c.async_configure(f, {"soort": "onbekend", "naam": "Combi"})
    r = await c.async_configure(f, {"patroon": [], "naam": "Combi"})
    assert r["errors"] == {"patroon": "patroon_leeg"}
    r = await c.async_configure(f, {"patroon": sleutels, "naam": "Combi"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert len(r["data"]["extra"]) == 1
    await hass.async_block_till_done(wait_background_tasks=True)
    assert proef.dienst.patronen == []
    assert stand(hass, "combi") == pytest.approx(3 * 3 * 2300 / 60000, rel=0.1)
    assert len(hass.states.async_entity_ids("binary_sensor")) == 1


async def test_reeks_bij_een_nieuw_apparaat(hass, proef) -> None:
    """De oude keren van de magnetron zitten meteen in de teller van de oven."""
    # Eerst een avond met de oven, daarna drie avonden de magnetron
    proef.nu = T0 - timedelta(days=4)
    proef.freezer.move_to(proef.nu)
    await proef.loop(5)
    await proef.loop(6, f2=3300)
    for _ in range(5):
        await proef.loop(1)
        await proef.loop(1, f2=1700)
    await proef.loop(20)
    await avonden(proef, 600)
    await proef.start()
    ((n, p),) = [x for x in proef.dienst.patronen if x[1].w < 700]
    c = hass.config_entries.subentries
    r = await begin(hass, proef)
    f = r["flow_id"]
    await c.async_configure(f, {"soort": "oven", "naam": "Oven"})
    await hass.async_block_till_done(wait_background_tasks=True)
    r = await c.async_configure(f)
    assert r["step_id"] == "kiezen"
    r = await c.async_configure(f, {"voorstel": "0", "extra": [f"{n}-{p.w}-{p.duur}"]})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)
    oven, magnetron = (6 * 3300 + 5 * 1700) / 60000, 3 * 3 * 600 / 60000
    assert stand(hass, "oven") == pytest.approx(oven + magnetron, rel=0.1)


async def test_reeks_toevoegen_en_weghalen_bij_een_apparaat(hass, proef) -> None:
    await avonden(proef, 600)
    oven = {**OVEN, "soort": "kort", "fase": 2, "duur_min": 60, "duur_max": 1800}
    del oven["naam"]
    await proef.start([("Oven", oven)])
    assert stand(hass, "oven") == 0
    # Een teller die al loopt, wordt niet opnieuw gevuld
    await proef.loop(5)
    await proef.loop(5, f2=3200)
    await proef.loop(5)
    eerst = stand(hass, "oven")
    assert eerst == pytest.approx(5 * 3200 / 60000, rel=0.05)
    await proef.opgeslagen()

    c = hass.config_entries.subentries
    (sub,) = proef.entry.subentries
    ((n, p),) = proef.dienst.patronen

    async def wijzig(extra):
        r = await c.async_init(
            (proef.entry.entry_id, "apparaat"),
            context={"source": "reconfigure", "subentry_id": sub},
        )
        veld = next(k for k in r["data_schema"].schema if k == "extra")
        r2 = await c.async_configure(r["flow_id"], {**OVEN, "extra": extra(veld)})
        assert r2["reason"] == "reconfigure_successful"
        await hass.async_block_till_done(wait_background_tasks=True)

    await wijzig(lambda _: [f"{n}-{p.w}-{p.duur}"])
    assert proef.dienst.patronen == []
    assert stand(hass, "oven") == eerst
    # Magnetron terwijl de oven aanstaat, en nog eens los
    await proef.loop(2, f2=3200)
    await proef.loop(3, f2=3800)
    await proef.loop(2, f2=3200)
    await proef.loop(5)
    await proef.loop(3, f2=600)
    await proef.loop(8)
    erbij = (7 * 3200 + 6 * 600) / 60000
    assert stand(hass, "oven") == pytest.approx(eerst + erbij, rel=0.05)
    await proef.opgeslagen()

    # Een andere wijziging laat de reeks staan
    voor = stand(hass, "oven")
    await wijzig(lambda veld: veld.description["suggested_value"])
    assert len(proef.entry.subentries[sub].data["extra"]) == 1
    await wijzig(lambda _: [])
    assert "extra" not in proef.entry.subentries[sub].data
    assert stand(hass, "oven") >= voor
