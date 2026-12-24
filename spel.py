"""De spelregels: is het een doelpunt, en wie is wanneer aan de beurt?

Alle maten zijn in meters. x = 0 is het midden van het doel, y = 0 is de grond.
Pas de getallen hieronder aan om het spel makkelijker of moeilijker te maken.
"""
import math
import random

HALVE_BREEDTE = 3.66      # een echt doel is 7,32 m breed
HOOGTE = 2.44             # en 2,44 m hoog
BEREIK_KEEPER = 1.5       # zo ver kan de keeper om zijn duikpunt heen reiken
MAX_AFWIJKING = 0.3       # zo ver kan een schot afwijken van waar je mikt
MIN_SPELERS = 2
MAX_SPELERS = 8
MAX_RONDES = 20


def begrens(getal, laagste, hoogste):
    return max(laagste, min(hoogste, getal))


def neem_penalty(schot, duik):
    """schot en duik zijn allebei een plek: {"x": ..., "y": ...}."""
    afwijking = random.uniform(0, MAX_AFWIJKING)
    hoek = random.uniform(0, 2 * math.pi)
    x = schot["x"] + afwijking * math.cos(hoek)
    y = max(0.11, schot["y"] + afwijking * math.sin(hoek))

    if y > HOOGTE:
        uitkomst = "over"
    elif abs(x) > HALVE_BREEDTE:
        uitkomst = "naast"
    elif math.dist((x, y), (duik["x"], duik["y"])) <= BEREIK_KEEPER:
        uitkomst = "gered"
    else:
        uitkomst = "goal"
    return {"x": x, "y": y, "uitkomst": uitkomst}


def standaard_rondes(aantal_spelers):
    """Een goed aantal rondes, waarbij iedereen even vaak keeper is."""
    if aantal_spelers == 2:
        keer_keeper = 5
    else:
        keer_keeper = math.ceil(4 / (aantal_spelers - 1))
    return aantal_spelers * keer_keeper


def verdeel_ronde(ronde, aantal_spelers):
    """Geeft de keeper en de schutters van een ronde (de eerste ronde is 0).

    Bij 3 spelers: ronde 0 -> keeper 0, schutters 1 en 2
                   ronde 1 -> keeper 1, schutters 2 en 0
    """
    keeper = ronde % aantal_spelers
    schutters = [(keeper + stap) % aantal_spelers for stap in range(1, aantal_spelers)]
    return keeper, schutters


def keuze_computer():
    """De computer kiest een willekeurige plek in het doel."""
    return {"x": random.uniform(-3.2, 3.2), "y": random.uniform(0.2, 2.1)}
