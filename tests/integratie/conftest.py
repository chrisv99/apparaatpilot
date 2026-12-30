"""Home Assistant met nagemaakte fasemetingen."""

from datetime import UTC, datetime, timedelta

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

import custom_components.apparaatpilot

# Eerst laden: de testomgeving heeft een eigen map custom_components.
assert custom_components.apparaatpilot

T0 = datetime(2027, 1, 12, 18, 0, tzinfo=UTC)
CONF = {
    "fase_1": "sensor.f1",
    "fase_2": "sensor.f2",
    "zon_fases": ["1", "2"],
}
VAAT = {
    "soort": "vaatwasser",
    "fase": 1,
    "laag": 1900,
    "hoog": 2250,
    "duur_min": 300,
    "duur_max": 2400,
    "tussen": 9000,
}


@pytest.fixture(autouse=True)
def opzet(recorder_mock, enable_custom_integrations):
    return


class Proef:
    def __init__(self, hass, freezer) -> None:
        self.hass, self.freezer = hass, freezer
        self.nu = T0
        self.entry = None

    def zet(self, naam, w, eenheid="W") -> None:
        self.hass.states.async_set(
            f"sensor.{naam}",
            w,
            {"unit_of_measurement": eenheid, "device_class": "power"},
        )

    async def start(self, apparaten=(), **extra) -> None:
        self.entry = MockConfigEntry(
            domain="apparaatpilot",
            data={**CONF, **extra},
            subentries_data=[
                {
                    "data": d,
                    "subentry_type": "apparaat",
                    "title": naam,
                    "unique_id": None,
                }
                for naam, d in apparaten
            ],
        )
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done(wait_background_tasks=True)

    async def loop(self, minuten, stap=10, **kw) -> None:
        """Vermogen in W per fase, met een beetje ruis."""
        for k in range(int(minuten * 60 / stap)):
            self.nu += timedelta(seconds=stap)
            self.freezer.move_to(self.nu)
            for naam in ("f1", "f2"):
                self.zet(naam, 80 + k % 5 + kw.get(naam, 0))
            if self.nu.second == 30:
                async_fire_time_changed(self.hass, self.nu)
                # De taak van elke minuut loopt op de achtergrond
                await self.hass.async_block_till_done(wait_background_tasks=True)

    async def opgeslagen(self) -> None:
        await async_wait_recording_done(self.hass)

    @property
    def dienst(self):
        return self.entry.runtime_data


@pytest.fixture
async def proef(hass, freezer, hass_storage):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    hass.config.language = "nl"
    hass.config.latitude, hass.config.longitude = 52.0, 5.0
    freezer.move_to(T0)
    p = Proef(hass, freezer)
    p.zet("f1", 80)
    p.zet("f2", 80)
    yield p
    if p.entry is not None and p.entry.state.recoverable:
        await hass.config_entries.async_unload(p.entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
