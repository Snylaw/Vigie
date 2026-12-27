"""Pendant une partie, les navigateurs et les synchronisations passent après le jeu.

Rien n'est fermé ni arrêté : Windows les sert en second quand le processeur manque. Seuls les programmes
de la liste sont touchés, jamais le jeu, l'anti-triche, Discord, le son ou les pilotes.
"""

import ctypes
import threading
from collections import Counter, deque
from ctypes import wintypes

from performances import Valeur, au_plafond, cadence
from programmes import chemin_de

NORMALE, BASSE = 0x20, 0x4000
REFAIRE_S = 60  # un programme ouvert pendant la partie est vu au plus tard après ce délai
DERRIERE = tuple(
    "\\" + x
    for x in (
        *("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"),
        *("onedrive.exe", "dropbox.exe", "googledrivefs.exe", "icloudservices.exe", "megasync.exe"),
        *("steamwebhelper.exe", "epicwebhelper.exe", "creative cloud.exe", "qbittorrent.exe", "utorrent.exe", "winget.exe"),
    )
)

_k = ctypes.WinDLL("kernel32")
_k.OpenProcess.restype = wintypes.HANDLE
_k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k.CloseHandle.argtypes = [wintypes.HANDLE]
_k.GetPriorityClass.argtypes = [wintypes.HANDLE]
_k.GetPriorityClass.restype = wintypes.DWORD
_k.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]


def _numeros():
    numeros, recus = (wintypes.DWORD * 4096)(), wintypes.DWORD()
    ctypes.WinDLL("psapi").EnumProcesses(numeros, ctypes.sizeof(numeros), ctypes.byref(recus))
    return numeros[: recus.value // 4]


class Priorites:
    def __init__(self, derriere=DERRIERE):
        self.derriere = derriere
        self.actif = False  # ce que l'utilisateur a choisi
        self.vu = None  # heure du dernier passage pendant ce jeu
        self.a_part = set()  # déjà ralentis par eux-mêmes avant la partie : à ne pas remonter

    def _passer(self, depuis, vers):
        """Change la priorité des programmes de la liste ; renvoie ceux qui en avaient une autre."""
        autres = set()
        for numero in _numeros():
            if not chemin_de(numero).lower().endswith(self.derriere) or numero in self.a_part:
                continue
            poignee = _k.OpenProcess(0x1200, False, numero)
            if poignee:  # sinon : lancé en administrateur, Windows refuse
                if _k.GetPriorityClass(poignee) == depuis:
                    _k.SetPriorityClass(poignee, vers)
                else:
                    autres.add(numero)
                _k.CloseHandle(poignee)
        return autres

    def suivre(self, jeu, t):
        """À chaque mesure ; `jeu` : un jeu est au premier plan."""
        if not (self.actif and jeu):
            self.rendre()
        elif self.vu is None:
            self.a_part = self._passer(NORMALE, BASSE)
            self.vu = t
        elif t - self.vu >= REFAIRE_S:
            self._passer(NORMALE, BASSE)
            self.vu = t

    def rendre(self):
        """Tout redevient comme avant : jeu quitté ou réduit, réglage annulé, Vigie fermée."""
        if self.vu is not None:
            self._passer(BASSE, NORMALE)
            self.vu, self.a_part = None, set()


# ---------------------------------------------------------------- énergie


class _Guid(ctypes.Structure):
    _fields_ = [("octets", ctypes.c_ubyte * 16)]


MEILLEURES = bytes.fromhex("b574d5dea045424f873746345c09c238")  # « Meilleures performances » dans les réglages de Windows


# Ce mode pousse surtout le processeur. Il n'aide donc que si c'est lui qui retient le jeu ; sinon il ne fait que chauffer.
CHARGE, CARTE_PLEINE, TOUT_PLEIN = 85, 95, 90  # % : un cœur du jeu, la carte graphique, le processeur entier
LEGER, TOUT_LEGER = 60, 75  # % : en dessous, le jeu a de la marge
DECIDER_S, PART_CHARGE = 90, 0.5  # assez long pour qu'un écran de chargement ne compte pas
RELACHER_S, PART_LEGERE = 180, 0.8
CHALEUR_S = 10  # secondes de suite, et deux fois de suite pour Windows : une lecture seule peut être fausse
MARGE_PORTABLE_C = 5  # sur un portable, s'arrêter avant la limite de la carte graphique
VERIFIER_CHALEUR_S = 30

COUPE, AUTO, TOUJOURS = "", "1", "toujours"  # tels que gardés sur le disque ; « 1 » date d'avant ce choix

OBSERVE, INUTILE, UTILE, CHAUD, BATTERIE = range(5)
PHRASES = {
    OBSERVE: "{jeu} : pas encore assez de mesures pour choisir.",
    INUTILE: "{jeu} n'en a pas besoin : ton PC est resté sur ton réglage habituel.",
    UTILE: "{jeu} pousse ton processeur à fond : la pleine puissance a été mise.",
    CHAUD: "{jeu} en aurait besoin, mais ton PC chauffait trop : Vigie est revenue à ton réglage habituel.",
    BATTERIE: "{jeu} tournait sur batterie : Vigie n'y a pas touché.",
}


class Energie:
    """Le mode d'alimentation passe à « Meilleures performances » pendant un jeu, à chaque fois ou s'il en a besoin, puis revient."""

    def __init__(self, noter):
        self.choix = COUPE
        self.noter = noter  # garde le mode d'origine sur le disque, si Vigie s'arrête brutalement
        self.avant = None
        self.jeu = None  # (processus, nom) du dernier jeu suivi
        self.etat = OBSERVE
        self.vus = deque(maxlen=RELACHER_S)  # une mesure par seconde : 1 le processeur retient le jeu, -1 le jeu est léger, 0 entre les deux
        self.cadences = deque(maxlen=DECIDER_S)  # images par seconde, si Vigie peut les compter
        self.chaud = 0  # secondes de suite où la carte graphique est trop chaude
        self.bride = 0  # fois de suite où Windows ralentissait le PC parce qu'il chauffe
        self.verifie = None
        self._p = ctypes.WinDLL("powrprof")

    def lire(self):
        """Mode choisi dans Windows, ou None si ce Windows n'en a pas."""
        mode = _Guid()
        try:
            return bytes(mode.octets) if self._p.PowerGetActualOverlayScheme(ctypes.byref(mode)) == 0 else None
        except AttributeError:
            return None

    def _mettre(self, octets):
        try:
            self._p.PowerSetActiveOverlayScheme.argtypes = [_Guid]
            return self._p.PowerSetActiveOverlayScheme(_Guid.from_buffer_copy(octets)) == 0
        except AttributeError:
            return False

    def reprendre(self, avant):
        """Après un arrêt brutal pendant une partie."""
        self.avant = bytes.fromhex(avant)
        self.rendre()

    @staticmethod
    def _courant():
        """(sur batterie, PC portable)."""
        etat = ctypes.create_string_buffer(12)
        _k.GetSystemPowerStatus(etat)
        return etat.raw[0] == 0, not etat.raw[1] & 128  # 128 : pas de batterie, et 255 : inconnu

    def _regarder_la_chaleur(self, t):
        """Dans un fil à part : la première question à Windows prend une demi-seconde."""
        if self.verifie is None or t - self.verifie >= VERIFIER_CHALEUR_S:
            self.verifie = t

            def demander():
                self.bride = self.bride + 1 if bridage() else 0

            threading.Thread(target=demander, daemon=True).start()

    def suivre(self, jeu, pc=None, t=0):
        """À chaque mesure ; `jeu` : (processus, nom) de celui au premier plan, ou None ; `pc` : performances.Etat."""
        if not (self.choix and jeu):
            self.rendre()
            return
        if jeu != self.jeu:
            self.rendre()
            self.jeu, self.etat, self.chaud, self.bride, self.verifie = jeu, OBSERVE, 0, 0, None
            self.vus.clear()
        batterie, portable = self._courant()
        if batterie:
            self.etat = BATTERIE
        elif self.etat == BATTERIE:
            self.etat = OBSERVE
            self.vus.clear()
        if pc and (pc.fil is not None or pc.processeur >= TOUT_PLEIN):
            self.vus.append(retenu(pc))
            self.cadences.append(cadence(pc.images))
        if self.etat == UTILE and portable:
            self._regarder_la_chaleur(t)
        if self.etat not in (BATTERIE, CHAUD):
            self._decider(pc, portable)
        if self.etat == UTILE or (self.choix == TOUJOURS and not batterie):
            self._pousser()
        else:
            self.rendre()

    def _decider(self, pc, portable):
        if self.etat == UTILE:
            brulant = pc and pc.temp and pc.temp >= pc.temp_limite - MARGE_PORTABLE_C * portable
            self.chaud = self.chaud + 1 if brulant else 0
            if self.bride >= 2 or self.chaud >= CHALEUR_S:
                self.etat = CHAUD  # jusqu'à la fin de ce jeu : sinon il chaufferait de nouveau
            elif len(self.vus) == RELACHER_S and self.vus.count(-1) >= PART_LEGERE * RELACHER_S:
                self.etat = INUTILE
        elif len(self.vus) >= DECIDER_S:
            derniers = list(self.vus)[-DECIDER_S:]
            # À sa limite d'images sans la pleine puissance, le jeu n'y gagnerait que de la chaleur.
            self.etat = UTILE if derniers.count(1) >= PART_CHARGE * DECIDER_S and not au_plafond(Counter(filter(None, self.cadences))) else INUTILE

    def _pousser(self):
        if self.avant is None:
            mode = self.lire()
            if mode is not None:
                self.avant = mode
                if mode != MEILLEURES:
                    self.noter(mode.hex())
                    self._mettre(MEILLEURES)

    def rendre(self):
        if self.avant is not None:
            if self.avant != MEILLEURES:
                if self.lire() == MEILLEURES:  # sinon : changé à la main pendant la partie, on n'y touche pas
                    self._mettre(self.avant)
                self.noter("")
            self.avant = None

    def dire(self):
        """Ce que Vigie a décidé pour le dernier jeu, ou rien."""
        decide = self.choix == AUTO or (self.choix == TOUJOURS and self.etat == BATTERIE)
        return PHRASES[self.etat].format(jeu=self.jeu[1]) if decide and self.jeu else ""


def retenu(pc):
    """1 : le processeur retient le jeu ; -1 : le jeu est léger ; 0 : entre les deux."""
    fil = pc.fil or 0
    # Carte graphique à fond : c'est elle qui limite, pousser le processeur n'apporterait que de la chaleur.
    if pc.processeur >= TOUT_PLEIN or (fil >= CHARGE and pc.gpu is not None and pc.gpu < CARTE_PLEINE):
        return 1
    return -1 if fil < LEGER and pc.processeur < TOUT_LEGER else 0


def bridage():
    """Windows ralentit-il le processeur à cause de la chaleur ? Faux si ce PC ne le dit pas."""
    p = ctypes.WinDLL("pdh")
    requete, compteur, nombre, taille = ctypes.c_void_p(), ctypes.c_void_p(), wintypes.DWORD(), wintypes.DWORD()
    if p.PdhOpenQueryW(None, None, ctypes.byref(requete)) != 0:
        return False
    try:
        nom = ctypes.c_wchar_p(r"\Thermal Zone Information(*)\% Passive Limit")  # 100 : aucune limite
        if p.PdhAddEnglishCounterW(requete, nom, None, ctypes.byref(compteur)) != 0 or p.PdhCollectQueryData(requete) != 0:
            return False
        demande = (compteur, 0x200, ctypes.byref(taille), ctypes.byref(nombre))
        p.PdhGetFormattedCounterArrayW(*demande, None)
        tampon = ctypes.create_string_buffer(max(1, taille.value))
        if p.PdhGetFormattedCounterArrayW(*demande, tampon) != 0:
            return False
        return any(x.statut in (0, 1) and 0 < x.valeur < 100 for x in (Valeur * nombre.value).from_buffer(tampon))
    finally:
        p.PdhCloseQuery(requete)
