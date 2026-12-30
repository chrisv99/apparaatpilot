"""Apparaatpilot: apparaten herkennen in de fasemetingen van de slimme meter."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store

from .const import DOMAIN
from .dienst import Dienst

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]

_LOGGER = logging.getLogger(__name__)

type ApparaatpilotEntry = ConfigEntry[Dienst]


async def async_setup_entry(hass: HomeAssistant, entry: ApparaatpilotEntry) -> bool:
    dienst = entry.runtime_data = Dienst(hass, entry)
    await dienst.async_laad()

    async def begin(hass: HomeAssistant) -> None:
        # Pas nu bestaan de sensoren van andere integraties
        entry.async_on_unload(await dienst.async_start())
        entry.async_on_unload(
            async_track_time_change(hass, dienst.async_minuut, second=20)
        )
        try:
            await dienst.async_haal_in()
        except Exception:
            _LOGGER.exception("Inhalen na een lange stilstand is mislukt")
        await dienst.async_minuut()
        entry.async_create_background_task(hass, vul(), "apparaatpilot historie")

    async def vul() -> None:
        await dienst.async_vul_tellers()
        await dienst.async_vul_onbekend()

    async def afsluiten(_event: Event) -> None:
        await dienst.async_bewaar()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_FINAL_WRITE, afsluiten)
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(async_at_started(hass, begin))
    entry.async_on_unload(entry.add_update_listener(_herlaad))
    return True


async def _herlaad(hass: HomeAssistant, entry: ApparaatpilotEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ApparaatpilotEntry) -> bool:
    if ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_bewaar()
    return ok


async def async_remove_entry(hass: HomeAssistant, _entry: ConfigEntry) -> None:
    await Store(hass, 1, DOMAIN).async_remove()
