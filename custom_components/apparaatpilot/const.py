"""Vaste namen van Apparaatpilot."""

DOMAIN = "apparaatpilot"
SUB_APPARAAT = "apparaat"

FASES = (1, 2, 3)
ZON_FASES = "zon_fases"
STATUS = "status"
STATUS_AAN = "status_aan"
EXTRA = "extra"  # andere reeksen die ook bij het apparaat horen

VENSTER_S = 6 * 3600  # zo ver kijkt de herkenning steeds terug
RUST_S = 3 * 3600  # daarna verandert een beurt niet meer
ZOEK_DAGEN = 10
BEWAAR_DAGEN = 60
OVERLAP_S = 4 * 3600  # zo ver kijkt een dag door, voor beurten over de grens
AAN_S = 300  # zo lang na het laatste blok geldt een apparaat nog als aan

VERMOGEN_EENHEDEN = {"W": 1.0, "kW": 1000.0}


def fase(n: int) -> str:
    return f"fase_{n}"


def gemeten(n: int) -> str:
    return f"gemeten_{n}"
