import pytest

from custom_components.apparaatpilot.kern.herken import Beurt, ontleed, samen
from custom_components.apparaatpilot.kern.onbekend import patronen
from custom_components.apparaatpilot.kern.signaal import blokken, raster
from custom_components.apparaatpilot.kern.soorten import (
    DROGER,
    KOOKPLAAT,
    KORT,
    OVEN,
    VAATWASSER,
    WASMACHINE,
    standaard,
)
from custom_components.apparaatpilot.kern.zoek import voorstellen

from .huis import UUR, Huis

FASE2 = [
    standaard("oven", OVEN, 2).met(laag=1450, hoog=1800),
    standaard("was", WASMACHINE, 2).met(laag=1850, hoog=2250),
    standaard("droger", DROGER, 2),
]


def zeker(uitslag, id_):
    return [b for b in uitslag.beurten if b.apparaat == id_ and b.zeker]


def test_vaatwasser_is_een_beurt_met_twee_blokken():
    u = ontleed(Huis(4).vaatwasser(1800).w, 0, [standaard("v", VAATWASSER, 1)])
    (b,) = zeker(u, "v")
    assert b.van == pytest.approx(1800, abs=10)
    assert b.kwh == pytest.approx((560 * 2100 + 1060 * 2050) / 3.6e6, rel=0.03)


def test_een_enkel_blok_is_nog_twijfel():
    u = ontleed(Huis(4).blok(1800, 560, 2100).w, 0, [standaard("v", VAATWASSER, 1)])
    assert u.beurten and not zeker(u, "v")


def test_rustig_huis_geeft_niets():
    profielen = [*FASE2, standaard("v", VAATWASSER, 2)]
    assert ontleed(Huis(6).w, 0, profielen).beurten == []


def test_oven_en_droger_tegelijk():
    echt = 4800 * 0.93 * 550 / 3.6e6
    u = ontleed(Huis(4).droger(3000).oven(3600).w, 0, FASE2)
    (oven,) = zeker(u, "oven")
    (droger,) = zeker(u, "droger")
    assert oven.kwh == pytest.approx((240 * 3400 + 600 * 1700) / 3.6e6, rel=0.1)
    assert droger.kwh == pytest.approx(echt, rel=0.15)


def test_niets_telt_dubbel():
    h = Huis(5).was(1800).droger(5400).oven(6000)
    u = ontleed(h.w, 0, FASE2)
    assert len(u.beurten) == 3
    boven_basis = sum(x - 80 for x in h.w) * 5 / 3.6e6
    assert sum(b.kwh for b in u.beurten) <= boven_basis * 1.02


def test_gemiste_sprong_laat_geen_blok_doorlopen():
    h = Huis(2).blok(1800, 300, 2000)
    # Langzaam uit in plaats van in één keer
    for i in range(420, 460):
        h.w[i] += 2000 * (460 - i) / 40
    assert all(b.duur < 900 for b in blokken(h.w, 0))


def test_raster_vult_gaten_met_de_laatste_waarde():
    assert raster([(0, 5.0), (20, 9.0)], 0, 30) == [5, 5, 5, 5, 9, 9]


def test_onbekend_patroon_wordt_een_apparaat():
    dag = 24 * UUR
    vensters = [(Huis(2).blok(1800, 420, 480).w, d * dag) for d in range(4)]
    over = [b for w, t in vensters for b in ontleed(w, t, FASE2).over]
    (p,) = patronen(over)
    assert p.w == pytest.approx(480, abs=15)
    assert len(p.keren) == 4

    kruik = standaard("kruik", KORT, 2).met(laag=p.w * 0.85, hoog=p.w * 1.15)
    u = ontleed(vensters[0][0], 0, [*FASE2, kruik])
    assert len(zeker(u, "kruik")) == 1
    assert u.over == []


def test_schijnbare_apparaten_op_een_dag_zijn_geen_patroon():
    h = Huis(6)
    for k in range(5):
        h.blok(1800 + k * 3000, 200, 480)
    assert patronen(ontleed(h.w, 0, FASE2).over) == []


def test_zoeken_vindt_vermogen_en_beurten():
    dag = 24 * UUR
    stukken = [(Huis(4).vaatwasser(1800).w, d * dag) for d in range(3)]
    beste = voorstellen(stukken, VAATWASSER, 1)[0]
    assert len(beste.beurten) == 3
    assert beste.profiel.laag < 2050 < 2100 < beste.profiel.hoog


FASE1 = [standaard("v", VAATWASSER, 1), standaard("kook", KOOKPLAAT, 1)]


def kook_kwh(keer=25):
    puls = sum(1750 if k % 3 else 2250 for k in range(keer))
    return (240 * 2200 + 15 * puls) / 3.6e6


def test_koken_is_veel_korte_pulsen():
    (b,) = zeker(ontleed(Huis(2).kook(1800).w, 0, FASE1), "kook")
    assert b.kwh == pytest.approx(kook_kwh(), rel=0.05)


def test_koken_terwijl_de_vaatwasser_draait():
    u = ontleed(Huis(4).vaatwasser(1800).kook(8700).w, 0, FASE1)
    (vaat,) = zeker(u, "v")
    (kook,) = zeker(u, "kook")
    assert vaat.kwh == pytest.approx((560 * 2100 + 1060 * 2050) / 3.6e6, rel=0.05)
    assert kook.kwh == pytest.approx(kook_kwh(), rel=0.1)


def test_voorverwarmen_hoort_bij_het_koken():
    h = Huis(2).blok(1800, 330, 2290)
    for k in range(8):
        h.blok(2200 + k * 60, 20, 2150)
    u = ontleed(h.w, 0, FASE1)
    assert [b.apparaat for b in u.beurten] == ["kook"]


def test_zwakke_pulsen_door_wolken_zijn_geen_zeker_koken():
    h = Huis(2)
    for k in range(10):
        h.blok(1800 + k * 120, 40, 650)
    assert not zeker(ontleed(h.w, 0, FASE1), "kook")


def test_in_het_donker_volstaan_een_paar_pulsen():
    w = Huis(2).blok(1800, 200, 1170).blok(2060, 20, 1170).blok(2120, 20, 1170).w
    assert not zeker(ontleed(w, 0, FASE1), "kook")
    assert zeker(ontleed(w, 0, FASE1, donker=lambda t: True), "kook")
    # Een beurt die in het licht begint, blijft twijfel
    assert not zeker(ontleed(w, 0, FASE1, donker=lambda t: t > 2000), "kook")


def test_wolk_op_twee_fases_is_geen_apparaat():
    een, twee = Huis(2, basis=-900), Huis(2, basis=-700)
    for k in range(8):
        een.blok(1800 + k * 120, 40, 800)
        twee.blok(1800 + k * 120, 40, 600)
    u = ontleed(een.w, 0, FASE1, andere=[twee.w])
    assert u.beurten == [] and u.over == []


def test_koken_overdag_is_zeker_als_andere_fase_stil_blijft():
    w = Huis(2, basis=-900)
    w.blok(1800, 200, 1170).blok(2060, 20, 1170).blok(2120, 20, 1170)
    stil = Huis(2, basis=-700).w
    assert not zeker(ontleed(w.w, 0, FASE1), "kook")
    assert zeker(ontleed(w.w, 0, FASE1, andere=[stil]), "kook")


def test_droger_die_eindigt_als_de_zon_doorbreekt_is_een_wolk():
    een, twee = Huis(3).droger(1800), Huis(3).droger(1800)
    assert zeker(ontleed(een.w, 0, FASE2, andere=[Huis(3).w]), "droger")
    assert not ontleed(een.w, 0, FASE2, andere=[twee.w]).beurten


def test_korte_dip_is_geen_apparaat():
    """Een afgetrokken meter die tien seconden voorloopt."""
    assert blokken(Huis(1).blok(1800, 10, -2100).w, 0) == []
    assert blokken(Huis(1).blok(1800, 20, -2100).w, 0) == []


def test_snelle_kookpulsen_na_een_gemiste_sprong_blijven_meetellen():
    h = Huis(2).kook(1800, 12)
    # Twee zones samen uit, daarna meteen verder pulsen
    h.blok(2320, 40, 1100).blok(2360, 15, 1750)
    for k in range(20):
        h.blok(2400 + k * 25, 12, 1750)
    (b,) = zeker(ontleed(h.w, 0, FASE1), "kook")
    assert b.tot > 2850


def test_onderdelen_van_een_apparaat_worden_een_beurt():
    def b(van, tot, kwh, is_zeker=True):
        return Beurt("a", van, tot, kwh, is_zeker)

    # Magnetron tijdens de oven, daarna nog eens los; twijfel valt weg bij overlap
    r = samen(
        [b(0, 3600, 1.0), b(600, 700, 0.1), b(4000, 4100, 0.1), b(50, 90, 5, False)]
    )
    assert [(x.van, x.tot, x.kwh) for x in r] == [
        (0, 3600, pytest.approx(1.1)),
        (4000, 4100, 0.1),
    ]
