import pytest

from custom_components.apparaatpilot.kern.herken import Beurt
from custom_components.apparaatpilot.kern.signaal import Blok
from custom_components.apparaatpilot.kern.verloop import standen


def test_standen_volgen_de_blokken():
    b = Beurt("v", 450, 2100, 1.0, True)
    b.blokken = [Blok(450, 750, 2000), Blok(1800, 2100, 2000)]
    r = standen([b], 0, 3000, 300)
    assert r[0] == (0, 0)
    assert [x for _, x in r[1:4]] == pytest.approx([0.25, 0.5, 0.5])
    assert r[-1] == (2700, pytest.approx(1.0))


def test_zonder_blokken_gelijkmatig():
    r = standen([Beurt("d", 0, 1200, 0.8, True)], 0, 1200, 300)
    assert [x for _, x in r] == pytest.approx([0.2, 0.4, 0.6, 0.8])
