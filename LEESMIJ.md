# Penalty's

Een penaltyspel voor 2 tot 8 spelers, in de browser.

## Zo speel je
- Eén speler kiest **Maak lobby aan**, krijgt een code en kiest het aantal spelers en rondes.
  Na elk spel krijgt de lobby een nieuwe code.
- De anderen kiezen **Join vrienden** en vullen de code in.
- In elke ronde is één speler keeper. De anderen schieten om de beurt. Daarna wisselt de keeper.
- Schieten: sleep de bal naar de plek waar je wilt schieten en laat los.
- Keepen: sleep de keeper naar de plek waar je heen duikt en laat los.
  Met de knoppen onderin maak je schijnbewegingen die iedereen ziet.
- Er wordt pas geschoten als de schutter en de keeper allebei gekozen hebben. Doet iemand
  30 seconden niets, dan kiest de computer.
- Met de knop **Menu** verander je het geluid of verlaat je het spel. De host kan daar ook
  pauzeren en het spel beëindigen.
- Een doelpunt is 1 punt voor de schutter, een redding 1 punt voor de keeper.

## Starten op je eigen computer
Open een terminal in deze map en typ:

    pip install -r requirements.txt
    python server.py

Ga daarna naar http://localhost:8080. Alleen testen? Maak een lobby en druk op Start:
de computer vult de lege plekken.

## Online zetten (gratis, via Render)
Maak op https://render.com een Blueprint met deze repository. De instellingen
staan al in `render.yaml`.

Na 15 minuten zonder spelers gaat een gratis server slapen. De eerste bezoeker
wacht dan ongeveer een minuut. Gebruik maar één server tegelijk, want de
lobby's staan in het geheugen.

## De bestanden
- `spel.py`: de spelregels. Begin hier als je iets wilt aanpassen.
- `server.py`: beheert de lobby's en leidt de wedstrijden.
- `index.html`: wat je in de browser ziet.

Verander je `BEREIK_KEEPER` in `spel.py`? Pas dan ook `BEREIK` in `index.html` aan.
