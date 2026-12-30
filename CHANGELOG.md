# Changelog

## 0.3.0 (30 december 2026)

- Verbruik dat pas achteraf wordt geteld, zoals van een droger, komt in de statistieken op de tijd waarop het apparaat draaide
- Een herstart van hooguit 10 minuten tijdens een beurt wordt overbrugd; eerder viel zo'n beurt vaak weg
- Stond Home Assistant langer uit, dan worden ook beurten van meer dan 6 uur geleden nog verwerkt
- De tellers worden direct bewaard als er iets geteld is, zodat er bij stroomuitval niets verloren gaat

## 0.2.0 (30 december 2026)

- Meerdere reeksen samen als één apparaat, zoals de oven en de magnetron van een combi-oven: bij het toevoegen en wijzigen te kiezen onder **Hoort er ook bij**
- Bij *Onbekend patroon* zijn meer patronen tegelijk te kiezen; ze worden samen één apparaat, of worden samen genegeerd
- Opgelost: was het zoeken meteen klaar, dan werd het volgende scherm soms overgeslagen

## 0.1.1 (30 december 2026)

- De status waarbij een apparaat draait kies je uit de lijst van de sensor; een vertaalde of onbekende status wordt niet meer geaccepteerd
- Een teller die nog op nul staat, wordt na een wijziging van het apparaat alsnog gevuld met de laatste 10 dagen
- **Laatste beurt** is meteen gevuld en blijft bewaard na een herstart

## 0.1.0 (30 december 2026)

Eerste versie.

- Herkent vaatwasser, wasmachine, droger, oven en fornuis in het vermogen per fase
- Instellen door te zoeken in de laatste 10 dagen en het juiste voorstel te kiezen
- Per apparaat een kWh-teller, die begint met de beurten van de laatste 10 dagen
- Onbekende patronen, met een naam om te zetten in een apparaat
