"""Rester sur le Wi-Fi rapide de la box, quand elle donne un nom différent à chacune de ses deux bandes.

Au démarrage, Windows essaie les réseaux connus dans l'ordre de sa liste : si le 2,4 GHz y est avant le 5 GHz, le PC y
revient presque à chaque fois. Vigie met le 5 GHz devant, puis y retourne quand Windows s'en est éloigné tout seul.
Aucun droit d'administrateur, aucun mot de passe lu : les deux réseaux doivent déjà être connus de Windows.
"""

import threading
import time
from collections import namedtuple

BON_SIGNAL = 60  # % : plus faible, le 5 GHz n'est plus un progrès
MESURE_S = 1.2  # le temps que la mesure en cours se termine
CONNEXION_S = 15  # adresse internet comprise
RECHERCHE_S = 5
TENUE_S = 600  # reparti plus tôt : le 5 GHz ne tient pas ici
ATTENTES_S = (60, 3600, 6 * 3600)  # avant de réessayer, selon le nombre d'échecs de suite
INVISIBLE_S = 1800  # le 5 GHz n'est pas là : le chercher gêne quelques secondes, donc rarement

Bandes = namedtuple("Bandes", "lente rapide signal connues")  # les deux noms, le signal du 5 GHz ; `connues` : Windows sait s'y connecter


def meme_box(a, b):
    """Les émetteurs d'une même box ont des adresses presque identiques."""
    return bool(a["bssid"]) and a["bssid"][:14] == b["bssid"][:14]


def _parents(a, b):
    """« Box-1234 » et « Box-1234_5GHz »."""
    return a != b and (a.startswith(b) or b.startswith(a))


def est_lente(wifi):
    return wifi["bande"].startswith("2")


def trouver(wifi, voisins, profils):
    """Les deux réseaux de la box utilisée, ou None si elle n'en a pas deux."""
    ici = wifi["ssid"]
    autres = [v for v in voisins if v["ssid"] not in ("", ici) and v["bande"] and est_lente(v) != est_lente(wifi)]
    autres = [v for v in autres if meme_box(v, wifi) or (v["ssid"] in profils and _parents(v["ssid"], ici))]
    if est_lente(wifi):
        mieux = max(autres, key=lambda v: (v["ssid"] in profils, _parents(v["ssid"], ici), v["signal"] or 0), default=None)
        return mieux and Bandes(ici, mieux["ssid"], mieux["signal"] or 0, ici in profils and mieux["ssid"] in profils)
    # En 5 GHz, l'autre bande n'est pas toujours captée ; un réseau capté qui n'est pas dans `autres`, lui, n'est pas en 2,4 GHz.
    captes = {v["ssid"] for v in voisins}
    noms = [v["ssid"] for v in autres] + [p for p in profils if _parents(p, ici) and p not in captes]
    lente = next((x for x in noms if x in profils), None)
    return Bandes(lente, ici, wifi["signal"] or 0, True) if lente and ici in profils else None


class Bande:
    """`voisins()` : ce qui est capté ; `joindre()` : internet répond-il ? ; `prevenir(nom)` : Vigie a changé de réseau d'elle-même."""

    def __init__(self, carte, journal, voisins, joindre, prevenir):
        self.carte, self.journal, self.voisins, self.joindre, self.prevenir = carte, journal, voisins, joindre, prevenir
        self.active = False  # ce que l'utilisateur a choisi
        self.occupee = False
        self.gene_jusqua = 0
        self.verrou = threading.Lock()
        self.echecs, self.prochain = 0, 0
        self.depuis = None  # en 5 GHz depuis cette heure-là
        self.remis = False  # c'est Vigie, pas l'utilisateur, qui a choisi le 2,4 GHz

    @property
    def en_cours(self):
        """La connexion est gênée exprès : ne rien en conclure."""
        return self.occupee or time.monotonic() < self.gene_jusqua

    def voir(self, wifi):
        return trouver(wifi, self.voisins(), self.carte.profils()) if wifi and wifi["bande"] and wifi["ssid"] else None

    def choisie(self):
        """Le réseau utilisé a-t-il été choisi à la main, dans Windows ?"""
        ou = self.carte.reseau()
        return bool(ou and ou[1]) and not self.remis

    # ------------------------------------------------------------ l'ordre des réseaux dans Windows

    def _ranges(self):
        """[(lente, rapide)] : ce que Vigie a changé d'ordre."""
        noms = self.journal.reglages().get("bande_ranges", "").split("\t")
        return list(zip(noms[::2], noms[1::2]))

    def _placer(self, nom, position):
        """Windows cherche ensuite tous les réseaux : la connexion ralentit quelques secondes, sans se couper."""
        fait = self.carte.placer(nom, position)
        if fait:
            self.gene_jusqua = time.monotonic() + RECHERCHE_S
        return fait

    def ranger(self, b):
        """Le 5 GHz juste avant le 2,4 GHz. Refusé par Windows, ce n'est pas grave : tenir() suffit."""
        noms = self.carte.profils()
        if b.lente in noms and b.rapide in noms[noms.index(b.lente) :] and self._placer(b.rapide, noms.index(b.lente)):
            ranges = dict.fromkeys([*self._ranges(), (b.lente, b.rapide)])
            self.journal.regler("bande_ranges", "\t".join(nom for paire in ranges for nom in paire))

    def activer(self, b):
        self.active, self.echecs, self.prochain = True, 0, 0
        self.journal.regler("bande", "1")
        self.ranger(b)

    def annuler(self):
        self.active = False
        refuses = []
        for lente, rapide in self._ranges():
            noms = self.carte.profils()
            if rapide in noms and lente in noms[noms.index(rapide) :] and not self._placer(rapide, noms.index(lente)):
                refuses += [lente, rapide]
        self.journal.regler("bande", "")
        self.journal.regler("bande_ranges", "\t".join(refuses))  # gardés : un autre essai pourra les remettre
        return not refuses

    # ------------------------------------------------------------ changer de réseau

    def passer(self, b):
        """Va sur le 5 GHz et vérifie qu'internet y répond ; sinon, revient. La connexion se coupe une seconde ou deux."""
        with self.verrou:
            self.occupee = True
            try:
                ou = self.carte.reseau()
                if ou and ou[0] == b.rapide:  # déjà fait pendant qu'on attendait son tour
                    return True
                time.sleep(MESURE_S)
                if self.carte.connecter(b.rapide) and self._attendre(b.rapide):
                    self.remis = False
                    return True
                ou = self.carte.reseau()
                if not ou or ou[0] == b.rapide:  # connecté sans internet, ou plus rien
                    self.remis = True
                    self.carte.connecter(b.lente)
                    self._attendre(b.lente)
                return False
            finally:
                self.occupee = False

    def _attendre(self, nom):
        fin, coupee = time.monotonic() + CONNEXION_S, False
        while time.monotonic() < fin:
            ou = self.carte.reseau()
            if ou and ou[0] == nom:
                if self.joindre():
                    return True
            elif ou and coupee:  # Windows a déjà renoncé et repris un autre réseau
                return False
            coupee = coupee or not ou
            time.sleep(0.3)
        return False

    def _chercher(self):
        self.occupee = True
        try:
            if self.carte.chercher():
                time.sleep(RECHERCHE_S)
        finally:
            self.occupee = False

    def _rater(self, t):
        self.echecs += 1
        self.prochain = t + ATTENTES_S[min(self.echecs, len(ATTENTES_S) - 1)]

    def tenir(self, wifi, libre, t):
        """À appeler régulièrement. `libre()` : une coupure d'une seconde ne gênerait personne."""
        if not (self.active and wifi and wifi["bande"] and wifi["ssid"]):
            return
        if not est_lente(wifi):
            self.depuis, self.remis = t if self.depuis is None else self.depuis, False
            if t - self.depuis >= TENUE_S:
                self.echecs = 0
            return
        if self.depuis is not None:
            if t - self.depuis < TENUE_S:
                self._rater(t)
            self.depuis = None
        if t < self.prochain or not libre():
            return
        ou = self.carte.reseau()
        if not ou or (ou[1] and not self.remis):  # choisi à la main dans Windows : c'est voulu
            return
        self.prochain = t + ATTENTES_S[0]
        b = self.voir(wifi)
        if not b and any(_parents(p, wifi["ssid"]) for p in self.carte.profils()):
            # « Wi-Fi plus stable » empêche Windows de voir revenir le 5 GHz : le chercher une fois.
            self.prochain = t + INVISIBLE_S
            self._chercher()
            b = self.voir(wifi)
        if b and b.connues and b.signal >= BON_SIGNAL:
            self.ranger(b)
            if self.passer(b):
                self.prevenir(b.rapide)
            else:
                self._rater(t)
