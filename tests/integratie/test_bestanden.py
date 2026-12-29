"""Vertalingen en het meegeleverde dashboard."""

import json
from pathlib import Path

from homeassistant.helpers.template import Template
import yaml

from .conftest import VAAT
from .test_dienst import KWH, vaatwasser

MAP = Path(__file__).parents[2] / "custom_components" / "apparaatpilot"


def sleutels(d, voor=""):
    for k, v in d.items():
        if isinstance(v, dict):
            yield from sleutels(v, f"{voor}{k}.")
        else:
            yield voor + k


def test_vertalingen_zijn_compleet() -> None:
    basis = json.loads((MAP / "strings.json").read_text())
    for taal in ("nl", "en"):
        t = json.loads((MAP / "translations" / f"{taal}.json").read_text())
        assert set(sleutels(t)) == set(sleutels(basis))


async def test_dashboard(hass, proef) -> None:
    d = yaml.safe_load((MAP / "dashboard.yaml").read_text())
    apparaten, onbekend = d["views"][0]["sections"][0]["cards"]
    await proef.start([("Vaatwasser", VAAT)])
    leeg = Template(apparaten["content"], hass).async_render()
    assert "Vaatwasser" not in leeg
    await vaatwasser(proef)
    regels = Template(apparaten["content"], hass).async_render().splitlines()
    assert len(regels) == 3
    assert regels[2].startswith("| Vaatwasser | 0.9 kWh | 12-01 19:")
    assert f"{KWH:.2f}" in regels[2] or "0.9 kWh |" in regels[2]
    assert Template(onbekend["content"], hass).async_render() == "Geen"


async def test_apparaat_verwijderen_ruimt_op(hass, proef) -> None:
    await proef.start([("Vaatwasser", VAAT)])
    (sub,) = proef.entry.subentries
    hass.config_entries.async_remove_subentry(proef.entry, sub)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("sensor.vaatwasser_energie") is None
    assert proef.dienst.apparaten == {}
