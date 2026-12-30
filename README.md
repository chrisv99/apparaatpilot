<p align="center"><img src="custom_components/apparaatpilot/brand/logo@2x.png" alt="Apparaatpilot" width="420"></p>

# Apparaatpilot

Home Assistant-integratie die grote verbruikers herkent in het vermogen per
fase van je slimme meter, en per apparaat een kWh-teller bijhoudt. Zonder extra
meters.

[Installeren](#installeren) · [Werking](#werking) · [Sensoren](#sensoren) · [Beperkingen](#beperkingen) · [Gegevens](#gegevens) · [Licentie](#licentie)

## Installeren

### Wat je nodig hebt

- Home Assistant 2026.10 of nieuwer
- de Marketplace (voorheen HACS)
- een slimme meter met het vermogen per fase, bij voorkeur elke 5 tot 10 seconden een meting

### Stappen

1. Voeg in de Marketplace `https://github.com/chrisv99/apparaatpilot` toe als eigen repository (type *Integratie*), download **Apparaatpilot** en herstart Home Assistant.
2. Voeg bij *Apparaten en diensten* de integratie **Apparaatpilot** toe en kies de sensoren per fase.
3. Kies **Apparaat toevoegen**, de soort en een naam. Apparaatpilot zoekt in de laatste 10 dagen en toont de gevonden beurten met tijd en verbruik.
4. Kies het voorstel dat klopt. Is er niets gevonden, dan vul je de grenzen zelf in.

### Bronnen

| Bron | Eenheid | Verplicht |
|---|---|---|
| Vermogen per fase, een of drie sensoren | W of kW | ja |
| Fases met zonnepanelen | – | nee, helpt om wolken te herkennen |
| Verbruikers met een eigen meter, zoals een airco of batterij | W of kW | nee, die gaan eraf voordat er gezocht wordt |
| Status van een apparaat dat zelf meldt dat het draait | – | nee, maakt de herkenning zekerder |

## Werking

- Soorten: vaatwasser, wasmachine, droger, oven, en fornuis of kookplaat.
- Een apparaat wordt herkend aan het vermogen dat in één keer aan- of uitgaat, de duur en het verloop.
- Een nieuwe teller begint met de beurten van de laatste 10 dagen, op de tijd waarop ze waren.
- Bij twijfel telt een beurt niet mee. Verbruik dat pas later zeker is, wordt gespreid bijgeteld. De teller loopt nooit terug.
- Verbruik dat later is bijgeteld, komt daarna in de statistieken op de tijd waarop het apparaat draaide. Ook na een herstart.
- Een onderbreking van hooguit 10 minuten, zoals een herstart, wordt overbrugd. Het verbruik in die tijd is een schatting.
- Belasting die vaker terugkomt en bij geen apparaat hoort, verschijnt als **onbekend patroon**. Via *Apparaat toevoegen* geef je die een naam of negeer je hem.
- Een apparaat kan uit meer reeksen bestaan, zoals de oven en de magnetron van een combi-oven. Kies de andere reeksen onder **Hoort er ook bij**; ze tellen mee in dezelfde teller. Bij een nieuw apparaat gaan ook de laatste 10 dagen mee, bij een bestaand apparaat telt een extra reeks vanaf dat moment.
- De teller is te kiezen in het Energie-dashboard en als los apparaat in [Energiepilot](https://github.com/chrisv99/energiepilot).

## Sensoren

| Per apparaat | |
|---|---|
| Energie | oplopende teller in kWh |
| Geschat vermogen | in W, niet bij een droger |
| Laatste beurt | begin, einde, kWh en of het zeker is |
| Aan | niet bij een droger |

Daarnaast is er een sensor met het aantal onbekende patronen. In
[`dashboard.yaml`](custom_components/apparaatpilot/dashboard.yaml) staat een
eenvoudig dashboard met alle apparaten.

## Beperkingen

- Alle waarden zijn geschat. Voor precies meten blijft een eigen meter nodig.
- De herkenning is tot nu toe met metingen uit één huis getest.
- Een droger is pas aan het einde van de beurt te herkennen; het verbruik komt er dan achteraf bij en staat ongeveer een halfuur later op de juiste tijd.
- Ligt de meting langer dan 10 minuten stil terwijl het verbruik verandert, dan telt een beurt in die tijd niet mee.
- Bij een wasmachine telt alleen het verwarmen mee, niet de motor.
- Apparaten met hetzelfde vermogen op dezelfde fase zijn moeilijk uit elkaar te houden, zeker als ze tegelijk draaien.

## Gegevens

- Tellerstanden en onbekende patronen staan in de opslag van Home Assistant en gaan mee in de back-up.
- De metingen zelf komen uit de recorder en worden niet nog eens bewaard.
- Er gaat niets naar buiten.

## Licentie

Deze integratie is gratis voor persoonlijk, niet-commercieel gebruik. Zie [LICENSE](LICENSE).
