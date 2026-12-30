import pytest

from custom_components.apparaatpilot.kern.correctie import Correctie
from custom_components.apparaatpilot.kern.herken import Beurt, twijfel_bij_gat
from custom_components.apparaatpilot.kern.signaal import gaten, overbrug


def test_standen_rekenen_terug_vanaf_de_eindstand():
    c = Correctie(1000)
    c.ververs([Beurt("d", 1000, 4600, 1.2, True)])
    r = c.standen(5.0, 7200, 300)
    assert r[0] == (900, pytest.approx(3.8 + 1.2 * 200 / 3600))
    assert r[-1] == (6600, pytest.approx(5.0))
    standen = [x for _, x in r]
    assert standen == sorted(standen)
    # Nog een keer, ook na bewaren en teruglezen, geeft hetzelfde
    assert Correctie.uit_dict(c.naar_dict()).standen(5.0, 7200, 300) == r


def test_een_beurt_die_verandert_vervangt_zichzelf():
    c = Correctie(1000)
    c.ververs([Beurt("d", 1000, 3000, 0.5, True)])
    c.ververs([Beurt("d", 1000, 4000, 0.8, True), Beurt("d", 5000, 6000, 0.1, True)])
    assert sum(k for _, _, k in c.stukken) == pytest.approx(0.9)


def test_pas_klaar_als_de_teller_even_bij_is():
    c = Correctie(0)
    assert not c.klaar(1000, 0.3)
    assert not c.klaar(1100, 0)
    assert not c.klaar(1300, 0.1)  # telt weer in
    assert not c.klaar(1400, 0)
    assert c.klaar(2000, 0)


@pytest.mark.parametrize(("duur", "telt"), [(180, True), (540, True), (1200, False)])
def test_gat_door_een_herstart(duur, telt):
    a = [(t, 2100.0) for t in range(0, 1001, 10)]
    b = [(t, 80.0) for t in range(1000 + duur, 3000, 10)]
    reeks = [*a, *b]
    (gat,) = gaten([reeks], 0, 3000)
    beurt = Beurt("v", 500, 1500, 0.5, True)
    twijfel_bij_gat([beurt], [gat])
    assert beurt.zeker is telt
    vol = dict(overbrug(reeks, [gat]))
    # Halverwege het gat gaat het apparaat uit
    assert vol.get(1000 + duur / 2) == (80.0 if telt else None)
