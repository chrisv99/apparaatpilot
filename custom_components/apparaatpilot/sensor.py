"""Per apparaat de kWh-teller, het vermogen en de laatste beurt."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import ApparaatpilotEntry
from .const import DOMAIN
from .dienst import Dienst
from .entiteit import ApparaatEntiteit
from .kern.soorten import DROGER


def _tijd(ts: float):
    return dt_util.as_local(dt_util.utc_from_timestamp(ts))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ApparaatpilotEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    d = entry.runtime_data
    async_add_entities([OnbekendePatronen(d)])
    for a in d.apparaten.values():
        soorten = [Energie, LaatsteBeurt]
        if a.profiel.soort != DROGER:
            soorten.append(Vermogen)
        async_add_entities([s(d, a) for s in soorten], config_subentry_id=a.id)


class Energie(ApparaatEntiteit, SensorEntity):
    _attr_translation_key = "energie"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 2

    @property
    def native_value(self) -> float | None:
        # Pas een stand als de oude beurten erin zitten
        if not self.apparaat.gevuld:
            return None
        return round(self.apparaat.teller.stand, 3)


class Vermogen(ApparaatEntiteit, SensorEntity):
    _attr_translation_key = "vermogen"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_suggested_display_precision = 0

    @property
    def native_value(self) -> int:
        return round(self.apparaat.vermogen)


class LaatsteBeurt(ApparaatEntiteit, SensorEntity):
    _attr_translation_key = "laatste_beurt"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self):
        b = self.apparaat.beurt
        return _tijd(b.van) if b else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        b = self.apparaat.beurt
        if b is None:
            return None
        return {
            "einde": _tijd(b.tot) if b.klaar else None,
            "kwh": round(b.kwh, 2),
            "zeker": b.zeker,
        }


class OnbekendePatronen(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "onbekende_patronen"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_unique_id = f"{DOMAIN}_onbekende_patronen"
    _attr_device_info = DeviceInfo(
        identifiers={(DOMAIN, DOMAIN)},
        name="Apparaatpilot",
        entry_type=DeviceEntryType.SERVICE,
    )
    _unrecorded_attributes = frozenset({"patronen"})

    def __init__(self, dienst: Dienst) -> None:
        self.dienst = dienst

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.dienst.luister(self.async_write_ha_state))

    @property
    def native_value(self) -> int:
        return len(self.dienst.patronen)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "patronen": [
                {
                    "fase": n,
                    "vermogen": p.w,
                    "duur": p.duur,
                    "aantal": len(p.keren),
                    "laatste": [_tijd(t) for t in p.keren[-5:]],
                }
                for n, p in self.dienst.patronen
            ]
        }
