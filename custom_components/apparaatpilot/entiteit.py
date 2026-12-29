"""Gedeelde basis van de sensoren per apparaat."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .dienst import Apparaat, Dienst


class ApparaatEntiteit(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, dienst: Dienst, apparaat: Apparaat) -> None:
        self.dienst, self.apparaat = dienst, apparaat
        self._attr_unique_id = f"{apparaat.id}_{self._attr_translation_key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, apparaat.id)},
            name=apparaat.naam,
            manufacturer="Apparaatpilot",
            model=f"Geschat uit fase {apparaat.profiel.fase}",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.dienst.luister(self.async_write_ha_state))
