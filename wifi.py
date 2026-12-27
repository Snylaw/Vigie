"""La carte Wi-Fi : quand elle cherche d'autres réseaux, à la demande de qui, et comment l'éviter.

Pendant une recherche complète (environ 4 s), la carte quitte son canal : la box paraît lente ou muette.
Un programme en déclenche une surtout en demandant où se trouve le PC : Windows le devine aux Wi-Fi alentour.
Windows en fait aussi de petites, chaque minute, bien moins gênantes : ce sont les seules qu'un réglage évite.
Les réglages d'ici ne demandent aucun droit, et Windows les oublie dès que Vigie se ferme.
Seul l'ordre des réseaux connus reste : bande.py s'en sert, et sait le remettre.
"""

import ctypes
import time
import winreg
from collections import deque
from ctypes import wintypes

from programmes import nom_lisible

FOND, FLUX = 2, 3  # recherche en arrière-plan ; mode pensé pour la vidéo et les jeux
ETAT, CANAL, FORCE = 6, 8, 0x10000102  # ce que la carte dit d'elle-même, sans nommer son réseau
DECONNECTE = 4
FINIES, COMPLETE = (7, 8), 26  # recherche terminée ou ratée ; liste des réseaux refaite
DEMANDE_S = 12  # une demande de position précède de peu la fin de sa recherche
_ACCORDS = r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"
POSITION, MICRO = _ACCORDS + r"\location", _ACCORDS + r"\microphone"
AVANT_S, APRES_S = 5, 1  # gêne autour de la fin d'une recherche
AUTOMATIQUE = 4  # connexion décidée par Windows, pas par quelqu'un

_Signal = ctypes.WINFUNCTYPE(None, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p)


class _Demande(ctypes.Structure):
    _fields_ = [("mode", ctypes.c_int), ("profil", ctypes.c_wchar_p), ("ssid", ctypes.c_void_p), ("bornes", ctypes.c_void_p), ("genre", ctypes.c_int), ("options", wintypes.DWORD)]


class Carte:
    def __init__(self):
        self.recherches = deque(maxlen=500)  # heure de fin de chacune
        self.completes = deque(maxlen=100)  # celles qui gênent
        self.depuis = time.time()
        self.stable = False  # ce que l'utilisateur a choisi
        self.applique = False
        self.accepte = None  # réponse de Windows au dernier réglage ; None : pas encore demandé
        self._poignee = None
        self._voulue = None  # GUID de la carte qui mène à internet, quand il y en a plusieurs
        self._signal = _Signal(self._recevoir)  # gardé : Windows l'appelle quand il veut

    def _recevoir(self, message, _):
        if message[1] in FINIES:  # (origine, code, ...)
            self.recherches.append(time.time())
        elif message[1] == COMPLETE:
            self.completes.append(time.time())

    def _ouvrir(self):
        try:
            self._w = w = ctypes.WinDLL("wlanapi")
        except OSError:
            return False
        w.WlanFreeMemory.argtypes = [ctypes.c_void_p]
        version, poignee, liste = wintypes.DWORD(), wintypes.HANDLE(), ctypes.c_void_p()
        if w.WlanOpenHandle(2, None, ctypes.byref(version), ctypes.byref(poignee)) != 0:
            return False
        self._poignee = poignee
        nombre = 0
        if w.WlanEnumInterfaces(poignee, None, ctypes.byref(liste)) == 0:
            nombre = wintypes.DWORD.from_address(liste.value).value
            # Après le nombre et l'index (4 + 4 octets), 532 octets par carte, GUID en tête.
            presentes = [ctypes.string_at(liste.value + 8 + 532 * i, 16) for i in range(nombre)]
            self._identifiant = self._voulue if self._voulue in presentes else presentes[0] if presentes else b""
            w.WlanFreeMemory(liste)
        if not nombre or w.WlanRegisterNotification(poignee, 8, False, self._signal, None, None, None) != 0:
            self.fermer()
            return False
        return True

    def fermer(self):
        """Windows remet aussitôt ses réglages."""
        if self._poignee:
            self._w.WlanCloseHandle(self._poignee, None)
        self._poignee, self.applique = None, False

    def _nombre(self, question):
        """None si la carte ne répond pas."""
        taille, valeur = wintypes.DWORD(), ctypes.c_void_p()
        if not self._poignee or self._w.WlanQueryInterface(self._poignee, self._identifiant, question, None, ctypes.byref(taille), ctypes.byref(valeur), None) != 0:
            return None
        lu = ctypes.c_int.from_address(valeur.value).value
        self._w.WlanFreeMemory(valeur)
        return lu

    def lire(self, reglage):
        """Vrai ou faux ; None si la carte ne répond pas."""
        lu = self._nombre(reglage)
        return None if lu is None else bool(lu)

    def radio(self):
        """(canal, force en dBm ou None), que Windows dit même sans la localisation ; None : déconnectée ; False : pas de réponse."""
        if self._nombre(ETAT) == DECONNECTE:
            return None
        canal = self._nombre(CANAL)
        return (canal, self._nombre(FORCE)) if canal else False

    def _mettre(self, reglage, oui):
        return self._w.WlanSetInterface(self._poignee, self._identifiant, reglage, 4, ctypes.byref(wintypes.BOOL(oui)), None) == 0

    def reseau(self):
        """(réseau utilisé, choisi à la main ?) ; None si la carte n'est pas connectée."""
        taille, valeur = wintypes.DWORD(), ctypes.c_void_p()
        if not self._poignee or self._w.WlanQueryInterface(self._poignee, self._identifiant, 7, None, ctypes.byref(taille), ctypes.byref(valeur), None) != 0:
            return None
        etat, mode = (wintypes.DWORD * 2).from_address(valeur.value)
        nom = ctypes.wstring_at(valeur.value + 8)
        self._w.WlanFreeMemory(valeur)
        return (nom, mode != AUTOMATIQUE) if etat == 1 else None

    def profils(self):
        """Les réseaux que Windows connaît, dans l'ordre où il les essaie."""
        liste = ctypes.c_void_p()
        if not self._poignee or self._w.WlanGetProfileList(self._poignee, self._identifiant, None, ctypes.byref(liste)) != 0:
            return []
        # Après le nombre et l'index (4 + 4 octets), 256 caractères et un nombre par réseau.
        noms = [ctypes.wstring_at(liste.value + 8 + 516 * i) for i in range(wintypes.DWORD.from_address(liste.value).value)]
        self._w.WlanFreeMemory(liste)
        return noms

    def placer(self, profil, position):
        return bool(self._poignee) and self._w.WlanSetProfilePosition(self._poignee, self._identifiant, ctypes.c_wchar_p(profil), position, None) == 0

    def connecter(self, profil):
        """Rend la main tout de suite : reseau() dit où ça en est."""
        demande = _Demande(0, profil, None, None, 1, 0)
        return bool(self._poignee) and self._w.WlanConnect(self._poignee, self._identifiant, ctypes.byref(demande), None) == 0

    def chercher(self):
        """Une recherche complète des réseaux : le résultat arrive après environ 4 s."""
        return bool(self._poignee) and self._w.WlanScan(self._poignee, self._identifiant, None, None, None) == 0

    def tenir(self, voulue=None):
        """À appeler régulièrement : une veille ou une carte rebranchée fait oublier le réglage."""
        if voulue and voulue != self._voulue:
            self._voulue = voulue
            if self._poignee and self._identifiant != voulue:
                self.fermer()
        if not self._poignee and not self._ouvrir():
            return
        fond = self.lire(FOND)
        if fond is None:  # carte retirée, service redémarré : tout reprendre au prochain appel
            self.fermer()
        elif self.stable and (fond or not self.applique):
            self.accepte = self._mettre(FOND, False)
            self._mettre(FLUX, True)  # en plus : toutes les cartes ne le connaissent pas
            self.applique = True
        elif not self.stable and self.applique:
            self._mettre(FLUX, False)
            self._mettre(FOND, True)
            self.applique = False

    def cherchait(self, debut, fin):
        """Une recherche complète a-t-elle gêné la carte entre ces deux heures ? Renvoie son heure de fin, ou None."""
        return next((q for q in list(self.completes) if q - AVANT_S <= fin and q + APRES_S >= debut), None)


# ---------------------------------------------------------------- localisation et micro


def _valeur(racine, chemin, nom):
    try:
        with winreg.OpenKey(racine, chemin) as cle:
            return winreg.QueryValueEx(cle, nom)[0]
    except OSError:
        return None


def localisation():
    """Les programmes peuvent-ils demander où se trouve le PC ?"""
    return "Deny" not in [_valeur(racine, POSITION, "Value") for racine in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER)]


def _usages(accord):
    """(programme tel que Windows le note, début, fini ?) : la dernière fois que chacun s'en est servi."""
    for chemin in (accord, accord + r"\NonPackaged"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, chemin) as cle:
                noms = [winreg.EnumKey(cle, i) for i in range(winreg.QueryInfoKey(cle)[0])]
        except OSError:
            continue
        for nom in noms:
            debut, fin = (_valeur(winreg.HKEY_CURRENT_USER, rf"{chemin}\{nom}", f"LastUsedTime{x}") for x in ("Start", "Stop"))
            if debut:  # centaines de nanosecondes depuis 1601
                yield nom, debut / 1e7 - 11644473600, fin != 0


def demandes():
    """[(heure, programme)] : la dernière demande de position de chacun, la plus récente d'abord."""
    return sorted(((debut, _demandeur(nom)) for nom, debut, _ in _usages(POSITION)), reverse=True)


def en_appel():
    """Un programme se sert-il du micro ? Une coupure s'entendrait."""
    noyau = ctypes.WinDLL("kernel32")
    noyau.GetTickCount64.restype = ctypes.c_uint64
    allume = time.time() - noyau.GetTickCount64() / 1000  # d'avant : le PC s'est éteint d'un coup, sans noter la fin
    return any(not fini and debut > allume for _, debut, fini in _usages(MICRO))


def _demandeur(cle):
    if "#" in cle:  # chemin du programme, barres remplacées
        return "Windows" if cle.lower().endswith("explorer.exe") else nom_lisible(cle.replace("#", "\\"))
    if cle.startswith("windows."):
        return "Windows"
    return cle.split("_")[0].split(".")[-1]


def demandeur(fin_recherche):
    """Le programme qui a demandé la position juste avant, ou None."""
    return next((nom for heure, nom in demandes() if -DEMANDE_S <= heure - fin_recherche <= 2), None)
