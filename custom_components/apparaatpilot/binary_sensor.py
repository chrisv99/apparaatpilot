"""Staat het apparaat nu aan?"""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ApparaatpilotEntry
from .entiteit import ApparaatEntiteit
from .kern.soorten import DROGER


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ApparaatpilotEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    d = entry.runtime_data
    for a in d.apparaten.values():
        # Een droger is pas aan het einde te herkennen
        if a.profiel.soort != DROGER:
            async_add_entities([Aan(d, a)], config_subentry_id=a.id)


class Aan(ApparaatEntiteit, BinarySensorEntity):
    _attr_translation_key = "aan"
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    @property
    def is_on(self) -> bool:
        return self.apparaat.aan
