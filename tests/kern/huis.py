"""Nagemaakte metingen: een rustig huis waar apparaten bij op te tellen zijn."""

import random

from custom_components.apparaatpilot.kern.signaal import STAP_S

UUR = 3600


class Huis:
    def __init__(self, uren: float, basis: float = 80, ruis: float = 6) -> None:
        r = random.Random(1)
        self.w = [
            basis + r.uniform(-ruis, ruis) for _ in range(int(uren * UUR / STAP_S))
        ]

    def blok(self, van: float, duur: float, w: float) -> Huis:
        for i in range(int(van / STAP_S), int((van + duur) / STAP_S)):
            self.w[i] += w
        return self

    def vaatwasser(self, van: float) -> Huis:
        return self.blok(van, 560, 2100).blok(van + 7020, 1060, 2050)

    def oven(self, van: float, keer: int = 10) -> Huis:
        self.blok(van, 240, 3400)
        for k in range(keer):
            self.blok(van + 330 + k * 120, 60, 1700)
        return self

    def was(self, van: float) -> Huis:
        self.blok(van, 800, 2020)
        for k in range(5):
            self.blok(van + 900 + k * 180, 60, 2000)
        return self

    def droger(self, van: float, duur: float = 4800) -> Huis:
        for i in range(int(duur / STAP_S)):
            t = i * STAP_S
            if t % 1200 < 1050 or t > duur - 300:
                self.w[int(van / STAP_S) + i] += 400 + 300 * t / duur
        return self

    def kook(self, van: float, keer: int = 25) -> Huis:
        self.blok(van, 240, 2200)
        for k in range(keer):
            self.blok(van + 280 + k * 40, 15, 1750 if k % 3 else 2250)
        return self
