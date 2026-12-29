import pytest

from custom_components.apparaatpilot.kern.herken import Beurt, ontleed
from custom_components.apparaatpilot.kern.soorten import DROGER, VAATWASSER, standaard
from custom_components.apparaatpilot.kern.teller import INHAAL_KW, Teller

from .huis import Huis


def loop(t, beurten, tot, vanaf=0.0, stap=60):
    standen = []
    nu = t.ts or 0.0
    while nu < tot:
        nu += stap
        standen.append(t.werk_bij(beurten, nu, vanaf))
    return standen


def test_achterstand_wordt_gespreid():
    t = Teller(ts=10_000)
    standen = loop(t, [Beurt("v", 1000, 9000, 1.0, True)], 14_000)
    assert standen[-1] == pytest.approx(1.0)
    stappen = [b - a for a, b in zip(standen, standen[1:], strict=False)]
    assert min(stappen) >= 0
    assert max(stappen) <= INHAAL_KW / 60 + 1e-9


def test_twijfel_telt_niet_en_later_wel():
    t = Teller(ts=0)
    b = Beurt("v", 1000, 2000, 0.4, False)
    assert loop(t, [b], 5000)[-1] == 0
    b.zeker = True
    assert loop(t, [b], 9000)[-1] == pytest.approx(0.4)


def test_minder_dan_gedacht_loopt_niet_terug():
    t = Teller(ts=0)
    loop(t, [Beurt("v", 1000, 2000, 0.5, True)], 5000)
    b = Beurt("v", 1000, 2000, 0.3, True)
    assert loop(t, [b], 6000)[-1] == pytest.approx(0.5)
    # De volgende beurt telt 0,2 minder
    standen = loop(t, [b, Beurt("v", 7000, 8000, 0.5, True)], 12_000)
    assert standen[-1] == pytest.approx(0.8)


def test_uit_beeld_schuiven_verandert_niets():
    t = Teller(ts=0)
    loop(t, [Beurt("v", 1000, 9000, 1.0, True)], 12_000)
    half = [Beurt("v", 6000, 9000, 0.4, True)]
    assert loop(t, half, 15_000, vanaf=5000)[-1] == pytest.approx(1.0)
    assert t.teveel == 0


@pytest.mark.parametrize("uit", [None, 2000, 9100])
def test_live_is_gelijk_aan_achteraf_ook_met_herstart(uit):
    """`uit`: op dat moment ligt Home Assistant twintig minuten stil."""
    p = [standaard("v", VAATWASSER, 1), standaard("d", DROGER, 1)]
    w = Huis(7).vaatwasser(1800).droger(12_000).w
    tellers = {x.id: Teller() for x in p}
    for nu in range(300, len(w) * 5, 60):
        if uit and uit <= nu < uit + 1200:
            continue
        u = ontleed(w[: nu // 5], 0, p)
        for id_, t in tellers.items():
            t.werk_bij([b for b in u.beurten if b.apparaat == id_], nu, 0)
    einde = ontleed(w, 0, p)
    for id_, t in tellers.items():
        echt = sum(b.kwh for b in einde.beurten if b.apparaat == id_)
        assert echt > 0.4
        assert t.stand == pytest.approx(echt, abs=0.01)


def test_opslaan_en_teruglezen():
    t = Teller(ts=0, begin=500)
    loop(t, [Beurt("v", 1000, 2000, 0.5, True)], 1500)
    assert Teller.uit_dict(t.naar_dict()) == t


def test_wat_voor_het_toevoegen_begon_telt_niet():
    t = Teller(ts=3000, begin=3000)
    assert loop(t, [Beurt("v", 2500, 3500, 0.5, True)], 9000)[-1] == 0
