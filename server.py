"""De server: beheert de lobby's en leidt de wedstrijden.

Starten:  python server.py
Spelen:   http://localhost:8080
"""
import asyncio
import json
import math
import os
import random
import time
from pathlib import Path

from aiohttp import WSMsgType, web

import spel

DENKTIJD = float(os.environ.get("DENKTIJD", 30))    # daarna kiest de computer voor je
KIJKTIJD = float(os.environ.get("KIJKTIJD", 3.8))   # seconden om het schot te zien
WACHT_WEDSTRIJD = 45      # zo lang mag een speler tijdens het spel offline zijn
WACHT_LOBBY = 600         # en zo lang in de lobby
MAX_EXTRA_RONDES = 10     # bij gelijkspel met twee spelers
EMOTES = ("links", "rechts", "spring", "zwaai", "wiebel")
EMOTE_PAUZE = 0.5         # seconden tussen twee schijnbewegingen
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"         # zonder I, L, O, 0 en 1

spelers = {}      # geheim id -> Speler
lobbys = {}       # code -> Lobby
gebruikt = set()  # alle codes die al eens gebruikt zijn


class Speler:
    def __init__(self, id, naam, computer=False):
        self.id = id
        self.naam = naam
        self.computer = computer
        self.ws = None             # de verbinding, of None als die weg is
        self.lobby = None
        self.opruimtaak = None

    async def stuur(self, soort, **gegevens):
        if self.ws is None:
            return
        try:
            await self.ws.send_json({"soort": soort, **gegevens})
        except (ConnectionError, RuntimeError):
            pass    # verbinding net verbroken, de speler kan terugkomen


class Lobby:
    """Een groep vrienden met een code. De eerste speler is de baas (host)."""

    def __init__(self, host):
        self.code = maak_code()
        self.spelers = [host]
        self.aantal = 2            # met hoeveel spelers je speelt
        self.rondes = spel.standaard_rondes(2)
        self.wedstrijd = None      # blijft na afloop staan voor de uitslag
        host.lobby = self
        lobbys[self.code] = self

    @property
    def bezig(self):
        return self.wedstrijd is not None and self.wedstrijd.fase != "einde"

    def nieuwe_code(self):
        """Na elk spel krijgt de lobby een nieuwe code. De oude werkt niet meer."""
        lobbys.pop(self.code, None)
        self.code = maak_code()
        lobbys[self.code] = self

    async def stuur_toestand(self, speler, tekst=None):
        """Vertel een speler wat er nu gebeurt (ook na opnieuw verbinden)."""
        if self.wedstrijd:
            await self.wedstrijd.stuur_toestand(speler)
            return
        await speler.stuur(
            "lobby", tekst=tekst, code=self.code, aantal=self.aantal,
            rondes=self.rondes, max=spel.MAX_SPELERS, max_rondes=spel.MAX_RONDES, jij=self.spelers.index(speler),
            spelers=[{"naam": s.naam, "offline": s.ws is None} for s in self.spelers])

    async def stuur_iedereen(self, tekst=None):
        for speler in list(self.spelers):
            if speler in self.spelers:
                await self.stuur_toestand(speler, tekst)

    def start(self):
        """Lege plekken worden opgevuld met computerspelers."""
        deelnemers = list(self.spelers)
        for nummer in range(1, self.aantal - len(deelnemers) + 1):
            deelnemers.append(Speler(None, f"Pc {nummer}", computer=True))
        random.shuffle(deelnemers)
        self.wedstrijd = Wedstrijd(self, deelnemers)

    async def verwijder(self, speler):
        was_host = self.spelers[0] is speler
        self.spelers.remove(speler)
        speler.lobby = None
        if not self.spelers:
            if self.bezig:
                self.wedstrijd.taak.cancel()
            lobbys.pop(self.code, None)
        elif self.bezig and len(self.spelers) == 1:
            self.wedstrijd.taak.cancel()
            self.wedstrijd = None
            self.nieuwe_code()
            await self.stuur_iedereen(f"{speler.naam} is weg, dus het spel is gestopt.")
        elif self.bezig:
            if was_host:
                self.wedstrijd.pauze = False    # anders blijft het spel stilstaan
            self.wedstrijd.vervang_door_computer(speler)
            await self.wedstrijd.meld_pauze()
        else:
            await self.stuur_iedereen()


class Wedstrijd:
    def __init__(self, lobby, deelnemers):
        self.lobby = lobby
        self.deelnemers = deelnemers
        self.punten = [0] * len(deelnemers)
        self.rondes = lobby.rondes
        self.max_rondes = lobby.rondes + MAX_EXTRA_RONDES
        self.laatste_emote = 0
        self.pauze = False
        self.gestopt = False       # True als de host het spel beëindigd heeft
        self.over = 0              # seconden die deze beurt nog duurt
        self.ronde = 0
        self.fase = "start"
        self.keuzes = {}
        self.resultaat = {}
        self.klaar_met_kiezen = asyncio.Event()
        self.taak = asyncio.create_task(self.speel())

    async def stuur_toestand(self, speler):
        if self.fase == "start":
            return
        jij = self.deelnemers.index(speler)
        gegevens = {
            "jij": jij,
            "spelers": [{"naam": d.naam, "punten": p}
                        for d, p in zip(self.deelnemers, self.punten)],
            "ronde": self.ronde + 1,
            "rondes": self.rondes,
            "pauze": self.pauze,
            "host": self.lobby.spelers[0].naam,
            "ben_host": self.lobby.spelers[0] is speler,
        }
        if self.fase in ("beurt", "resultaat"):
            gegevens["keeper"] = self.keeper
            gegevens["schutter"] = self.schutter
        if self.fase == "beurt":
            gegevens["seconden"] = max(0, self.over)
            gegevens["denktijd"] = DENKTIJD
            gegevens["klaar"] = list(self.keuzes)
        elif self.fase == "resultaat":
            gegevens.update(self.resultaat)
        elif self.fase == "einde":
            gegevens["gestopt"] = self.gestopt
        await speler.stuur(self.fase, **gegevens)

    async def speel(self):
        while self.ronde < self.rondes:
            self.keeper, schutters = spel.verdeel_ronde(self.ronde, len(self.deelnemers))
            for self.schutter in schutters:
                await self.speel_schot()
            self.ronde += 1
            # Met z'n tweeën en gelijk? Dan gaan we nog een keer om en om,
            # tot max_rondes. Daarna is het gewoon gelijkspel.
            if (self.ronde == self.rondes < self.max_rondes and len(self.deelnemers) == 2
                    and self.punten[0] == self.punten[1]):
                self.rondes += 2
        self.fase = "einde"
        self.lobby.nieuwe_code()
        await self.lobby.stuur_iedereen()

    async def speel_schot(self):
        # 1. Schutter en keeper kiezen tegelijk, zonder elkaars keuze te zien.
        self.keuzes = {}
        self.klaar_met_kiezen.clear()
        self.over = DENKTIJD
        self.fase = "beurt"
        self.laat_computers_kiezen()
        await self.lobby.stuur_iedereen()
        await self.wacht_tot(max(0, DENKTIJD - 1))    # even zien wie er aan de beurt is
        if self.deelnemers[self.keeper].computer:
            await self.doe_emote(self.keeper, random.choice(EMOTES))

        # 2. Er wordt pas geschoten als ze allebei gekozen hebben.
        await self.wacht_tot(0, self.klaar_met_kiezen)
        if not self.klaar_met_kiezen.is_set():
            for nummer in (self.keeper, self.schutter):
                self.kies(nummer, spel.keuze_computer())

        # 3. Reken het schot uit. Een doelpunt of een redding is 1 punt.
        duik = self.keuzes[self.keeper]
        bal = spel.neem_penalty(self.keuzes[self.schutter], duik)
        if bal["uitkomst"] == "goal":
            self.punten[self.schutter] += 1
        elif bal["uitkomst"] == "gered":
            self.punten[self.keeper] += 1

        # 4. Laat het aan iedereen zien.
        self.resultaat = {"bal": bal, "duik": duik}
        self.fase = "resultaat"
        await self.lobby.stuur_iedereen()
        self.over = KIJKTIJD
        await self.wacht_tot(0)

    async def wacht_tot(self, seconden, klaar=None):
        """Laat de klok lopen tot er nog zoveel seconden over zijn.

        Tijdens een pauze staat de klok stil. Met klaar kan het eerder stoppen.
        """
        vorige = time.monotonic()
        while self.pauze or (self.over > seconden and not (klaar and klaar.is_set())):
            await asyncio.sleep(0.05)
            nu = time.monotonic()
            if not self.pauze:
                self.over -= nu - vorige
            vorige = nu

    async def meld_pauze(self):
        """Vertel iedereen of het spel stilstaat, en wie de host is."""
        host = self.lobby.spelers[0]
        for speler in list(self.lobby.spelers):
            await speler.stuur("pauze", pauze=self.pauze, seconden=max(0, self.over),
                               klaar=list(self.keuzes), host=host.naam, ben_host=speler is host)

    async def beeindig(self):
        """De host stopt het spel: iedereen ziet de stand van dit moment."""
        self.taak.cancel()
        self.gestopt = True
        self.pauze = False
        self.fase = "einde"
        self.lobby.nieuwe_code()
        await self.lobby.stuur_iedereen()

    def kies(self, nummer, plek):
        if self.fase != "beurt" or nummer in self.keuzes:
            return
        if nummer not in (self.keeper, self.schutter):
            return
        self.keuzes[nummer] = plek
        if len(self.keuzes) == 2:
            self.klaar_met_kiezen.set()

    async def meld_klaar(self):
        """Vertel iedereen wie er gekozen heeft, maar niet wat."""
        for speler in list(self.lobby.spelers):
            await speler.stuur("klaar", klaar=list(self.keuzes))

    async def doe_emote(self, nummer, emote):
        """De keeper maakt een schijnbeweging die iedereen ziet."""
        nu = time.monotonic()
        if self.fase != "beurt" or nummer != self.keeper or emote not in EMOTES:
            return
        if nu - self.laatste_emote < EMOTE_PAUZE:
            return
        self.laatste_emote = nu
        for speler in list(self.lobby.spelers):
            await speler.stuur("emote", emote=emote)

    def laat_computers_kiezen(self):
        for nummer in (self.keeper, self.schutter):
            if self.deelnemers[nummer].computer:
                self.kies(nummer, spel.keuze_computer())

    def vervang_door_computer(self, speler):
        nummer = self.deelnemers.index(speler)
        self.deelnemers[nummer] = Speler(None, speler.naam + " (pc)", computer=True)
        if self.fase == "beurt":
            self.laat_computers_kiezen()


def lees_getal(bericht, naam):
    getal = bericht.get(naam, 0)
    if isinstance(getal, (int, float)) and math.isfinite(getal):
        return getal
    return 0


def maak_code():
    while True:
        code = "".join(random.choices(LETTERS, k=4))
        if code not in gebruikt:
            gebruikt.add(code)
            return code


def maak_naam(naam):
    return str(naam or "").strip()[:12] or "Speler"


async def verwerk(speler, bericht):
    """Doe wat een speler vraagt."""
    soort = bericht.get("soort")
    lobby = speler.lobby

    if soort == "maak":
        if lobby:
            await lobby.verwijder(speler)
        speler.naam = maak_naam(bericht.get("naam"))
        await Lobby(speler).stuur_iedereen()

    elif soort == "join":
        doel = lobbys.get(str(bericht.get("code", "")).strip().upper())
        fout = None
        if doel is None:
            fout = "Deze code bestaat niet (meer). Vraag je vriend om een nieuwe."
        elif doel is lobby:
            await lobby.stuur_toestand(speler)
            return
        elif doel.bezig:
            fout = "Dit spel is al begonnen. Wacht tot het klaar is."
        elif len(doel.spelers) >= doel.aantal:
            fout = "Deze lobby is vol. De host kan het aantal spelers hoger zetten."
        if fout:
            await speler.stuur("menu", tekst=fout)
            return
        if lobby:
            await lobby.verwijder(speler)
        speler.naam = maak_naam(bericht.get("naam"))
        doel.wedstrijd = None      # terug van de uitslag naar de lobby
        doel.spelers.append(speler)
        speler.lobby = doel
        await doel.stuur_iedereen()

    elif soort == "weg":
        if lobby:
            await lobby.verwijder(speler)
        await speler.stuur("menu")

    elif soort in ("keuze", "emote") and lobby and lobby.bezig and lobby.wedstrijd.pauze:
        pass    # tijdens een pauze kan er niets

    elif soort == "keuze" and lobby and lobby.bezig:
        # Schieten mag naast of over, de keeper blijft binnen het doel.
        wedstrijd = lobby.wedstrijd
        nummer = wedstrijd.deelnemers.index(speler)
        marge = 0 if wedstrijd.fase == "beurt" and nummer == wedstrijd.keeper else 1
        wedstrijd.kies(nummer, {
            "x": spel.begrens(lees_getal(bericht, "x"), -spel.HALVE_BREEDTE - marge, spel.HALVE_BREEDTE + marge),
            "y": spel.begrens(lees_getal(bericht, "y"), 0, spel.HOOGTE + marge),
        })
        await wedstrijd.meld_klaar()

    elif soort == "emote" and lobby and lobby.bezig:
        wedstrijd = lobby.wedstrijd
        await wedstrijd.doe_emote(wedstrijd.deelnemers.index(speler), bericht.get("emote"))

    # De rest mag alleen de host. Eerst wat tijdens een wedstrijd kan:
    elif soort in ("pauze", "stop"):
        if lobby and lobby.bezig and lobby.spelers[0] is speler:
            if soort == "stop":
                await lobby.wedstrijd.beeindig()
            else:
                lobby.wedstrijd.pauze = bericht.get("aan") is True
                await lobby.wedstrijd.meld_pauze()

    # En wat alleen kan als er geen wedstrijd bezig is:
    elif lobby and lobby.spelers[0] is speler and not lobby.bezig:
        if soort == "aantal":
            laagste = max(spel.MIN_SPELERS, len(lobby.spelers))
            lobby.aantal = int(spel.begrens(lees_getal(bericht, "aantal"), laagste, spel.MAX_SPELERS))
            lobby.rondes = spel.standaard_rondes(lobby.aantal)
            await lobby.stuur_iedereen()
        elif soort == "rondes":
            lobby.rondes = int(spel.begrens(lees_getal(bericht, "rondes"), 1, spel.MAX_RONDES))
            await lobby.stuur_iedereen()
        elif soort == "start":
            lobby.start()
        elif soort == "lobby":
            lobby.wedstrijd = None
            await lobby.stuur_iedereen()


async def stuur_huidig_scherm(speler):
    if speler.lobby:
        await speler.lobby.stuur_toestand(speler)
    else:
        await speler.stuur("menu")


async def ruim_op(speler):
    """Haal een speler weg die te lang offline is."""
    await asyncio.sleep(WACHT_WEDSTRIJD)
    if speler.lobby and not speler.lobby.bezig:
        await asyncio.sleep(WACHT_LOBBY - WACHT_WEDSTRIJD)
    spelers.pop(speler.id, None)
    if speler.lobby:
        await speler.lobby.verwijder(speler)


async def meld_verbinding(speler):
    """Laat in de lobby zien wie er online en offline is."""
    if speler.lobby and speler.lobby.wedstrijd is None:
        await speler.lobby.stuur_iedereen()


async def verbinding(request):
    """Elke browser heeft een open lijn (websocket) met de server."""
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=4096)
    await ws.prepare(request)
    speler = None
    try:
        async for ruw in ws:
            if ruw.type != WSMsgType.TEXT:
                continue
            try:
                bericht = json.loads(ruw.data)
            except ValueError:
                continue
            if not isinstance(bericht, dict):
                continue

            if speler is None:
                # Het eerste bericht zegt wie je bent. Het id is geheim, zodat
                # je na een verbroken verbinding in je eigen lobby terugkomt.
                id = str(bericht.get("id", ""))
                if bericht.get("soort") != "hallo" or not 16 <= len(id) <= 64:
                    break
                speler = spelers.setdefault(id, Speler(id, "Speler"))
                if speler.opruimtaak:
                    speler.opruimtaak.cancel()
                    speler.opruimtaak = None
                oude_ws, speler.ws = speler.ws, ws
                if oude_ws is not None:
                    await oude_ws.close(code=4000)
                await stuur_huidig_scherm(speler)
                await meld_verbinding(speler)
            else:
                await verwerk(speler, bericht)
    finally:
        if speler and speler.ws is ws:
            speler.ws = None
            speler.opruimtaak = asyncio.create_task(ruim_op(speler))
            await meld_verbinding(speler)
    return ws


async def pagina(request):
    return web.FileResponse(Path(__file__).parent / "index.html",
                            headers={"Cache-Control": "no-cache"})


app = web.Application()
app.add_routes([web.get("/", pagina), web.get("/ws", verbinding)])

if __name__ == "__main__":
    web.run_app(app, port=int(os.environ.get("PORT", 8080)))
