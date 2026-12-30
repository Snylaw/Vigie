"""Les journaux de Windows, lus sans PowerShell : seulement ce qui est nouveau, et sans rien consommer en attendant.

Lecture seule et sans privilège. Un journal réservé à l'administrateur est sauté, jamais forcé.
"""

import ctypes
import re
import xml.etree.ElementTree as ET
from collections import namedtuple
from ctypes import wintypes
from datetime import datetime

CRITIQUE, ERREUR, AVERTISSEMENT = 1, 2, 3
_GRAVES = "Level=1 or Level=2 or Level=3"
# Ce qu'on lit de chaque journal. Le rapport d'un plantage est noté « information » : son numéro s'ajoute aux niveaux.
JOURNAUX = {
    "System": _GRAVES,
    "Application": f"{_GRAVES} or (Provider[@Name='Windows Error Reporting'] and EventID=1001)",
    "Setup": _GRAVES,
    "Microsoft-Windows-WLAN-AutoConfig/Operational": "EventID=8002",  # un Wi-Fi qui refuse la connexion
    "Microsoft-Windows-Kernel-PnP/Configuration": "EventID=411",  # un appareil qui ne démarre pas
    "Microsoft-Windows-Windows Defender/Operational": _GRAVES,
    "Microsoft-Windows-Diagnostics-Performance/Operational": _GRAVES,  # démarrage et arrêt lents ; souvent réservé
}
SUIVIS = ("System", "Application")  # les plus utiles : ils réveillent Vigie
TEXTE_MAX = 6000

# `donnees` : les valeurs jointes, dans l'ordre ; `binaire` : des octets en hexadécimal ; `texte` : la phrase de Windows, dans sa langue.
Evenement = namedtuple("Evenement", "journal numero source id niveau quand donnees binaire processus texte", defaults=["", 0, ""])

_e = None


def _api():
    """wevtapi, chargée au premier besoin."""
    global _e
    if _e is None:
        e = ctypes.WinDLL("wevtapi", use_last_error=True)
        H, D, P, W = wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR
        for fonction, retour, *arguments in (
            (e.EvtQuery, H, H, W, W, D),
            (e.EvtNext, wintypes.BOOL, H, D, P, D, D, P),
            (e.EvtRender, wintypes.BOOL, H, H, D, D, P, P, P),
            (e.EvtOpenPublisherMetadata, H, H, W, W, D, D),
            (e.EvtFormatMessage, wintypes.BOOL, H, H, D, D, P, D, D, P, P),
            (e.EvtSubscribe, H, H, H, W, W, H, P, P, D),
            (e.EvtClose, wintypes.BOOL, H),
        ):
            fonction.restype, fonction.argtypes = retour, arguments
        _e = e
    return _e


# ---------------------------------------------------------------- lire un évènement


def _nu(balise):
    return balise.rpartition("}")[2]


def comprendre(xml, journal="", texte=""):
    """Un évènement, d'après le XML que donne Windows. Sa date passe à l'heure du PC."""
    racine = ET.fromstring(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]|&#x?[01]?[0-9a-fA-F];", "", xml))
    systeme, donnees, binaire = {}, [], ""
    for bloc in racine:
        if _nu(bloc.tag) == "System":
            systeme = {_nu(x.tag): x for x in bloc}
        elif _nu(bloc.tag) in ("EventData", "UserData"):
            for x in bloc.iter():
                if _nu(x.tag) == "Binary":
                    binaire = x.text or ""
                elif not len(x) and x is not bloc:
                    donnees.append((x.text or "").strip())
    quand = systeme["TimeCreated"].get("SystemTime").rstrip("Z")
    quand = datetime.fromisoformat(quand[:26] + "+00:00").astimezone().replace(tzinfo=None, microsecond=0)
    execution = systeme.get("Execution")
    return Evenement(
        journal or systeme["Channel"].text,
        int(systeme["EventRecordID"].text),
        systeme["Provider"].get("Name") or systeme["Provider"].get("EventSourceName") or "",
        int(systeme["EventID"].text),
        int(systeme["Level"].text) if "Level" in systeme else 0,
        quand,
        donnees,
        binaire,
        int(execution.get("ProcessID") or 0) if execution is not None else 0,
        texte,
    )


def _rendre(e, evenement):
    taille = wintypes.DWORD()
    e.EvtRender(None, evenement, 1, 0, None, ctypes.byref(taille), ctypes.byref(wintypes.DWORD()))
    tampon = ctypes.create_string_buffer(taille.value + 2)
    if not e.EvtRender(None, evenement, 1, taille.value, tampon, ctypes.byref(taille), ctypes.byref(wintypes.DWORD())):
        raise ctypes.WinError(ctypes.get_last_error())
    return tampon.raw[: taille.value].decode("utf-16-le", "replace").rstrip("\0")


class _Phrases:
    """La phrase de Windows pour un évènement. Chaque source n'est ouverte qu'une fois."""

    def __init__(self, e):
        self.e, self.sources, self.tampon = e, {}, ctypes.create_unicode_buffer(TEXTE_MAX)

    def lire(self, evenement, source):
        if source not in self.sources:
            self.sources[source] = self.e.EvtOpenPublisherMetadata(None, source, None, 0, 0)
        if not self.sources[source]:
            return ""  # le programme qui l'a noté n'est plus là : il n'en reste que les valeurs
        if not self.e.EvtFormatMessage(self.sources[source], evenement, 0, 0, None, 1, TEXTE_MAX, self.tampon, ctypes.byref(wintypes.DWORD())):
            return ""
        return re.sub(r"[ \t]+\n", "\n", self.tampon.value.replace("\r", "").replace("\u200e", "")).strip()

    def fermer(self):
        for x in self.sources.values():
            if x:
                self.e.EvtClose(x)


def lire(journal, depuis=0, filtre=None):
    """(évènements plus récents que le numéro `depuis`, du plus ancien au plus récent ; numéro du dernier). None si Windows nous le refuse."""
    e = _api()
    requete = e.EvtQuery(None, journal, f"*[System[{filtre or JOURNAUX[journal]}]]", 0x1 | 0x200)  # par nom de journal, le plus récent d'abord
    if not requete:
        return None
    lus, dernier, phrases = [], depuis, _Phrases(e)
    lot, combien = (wintypes.HANDLE * 64)(), wintypes.DWORD()
    try:
        fini = False
        while not fini and e.EvtNext(requete, 64, lot, 2000, 0, ctypes.byref(combien)):
            for x in lot[: combien.value]:
                try:
                    if not fini:
                        evenement = comprendre(_rendre(e, x), journal)
                        if not lus and evenement.numero < depuis:
                            depuis = 0  # le journal a été vidé : ses numéros repartent de zéro
                        if evenement.numero <= depuis:
                            fini = True
                        else:
                            lus.append(evenement._replace(texte=phrases.lire(x, evenement.source)))
                except (OSError, ValueError, KeyError, ET.ParseError):
                    pass  # un évènement abîmé ne doit pas cacher les autres
                finally:
                    e.EvtClose(x)
    finally:
        phrases.fermer()
        e.EvtClose(requete)
    if lus:
        dernier = lus[0].numero
    return lus[::-1], dernier


# ---------------------------------------------------------------- attendre le prochain


class Attente:
    """Dort jusqu'à ce que Windows note un problème. Endormie, elle ne consomme rien."""

    def __init__(self, journaux=SUIVIS):
        self.noyau = ctypes.WinDLL("kernel32", use_last_error=True)
        self.noyau.CreateEventW.restype = wintypes.HANDLE
        self.noyau.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        for fonction in (self.noyau.ResetEvent, self.noyau.SetEvent, self.noyau.CloseHandle):
            fonction.argtypes = [wintypes.HANDLE]
        self.noyau.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.signal = self.noyau.CreateEventW(None, True, False, None)
        self.abonnements = [x for x in (_api().EvtSubscribe(None, self.signal, j, f"*[System[{JOURNAUX[j]}]]", None, None, None, 1) for j in journaux) if x]
        self.lot = (wintypes.HANDLE * 64)()
        self._vider()

    def _vider(self):
        """Prend ce qui attend ; True s'il y avait quelque chose. Windows ne signale la suite qu'une fois la file vidée, même la toute première fois."""
        recus = False
        for abonnement in self.abonnements:
            combien = wintypes.DWORD()
            while _api().EvtNext(abonnement, 64, self.lot, 0, 0, ctypes.byref(combien)):
                recus = True
                for x in self.lot[: combien.value]:
                    _api().EvtClose(x)
        return recus

    def attendre(self, secondes):
        """True si quelque chose vient d'être noté."""
        if self.noyau.WaitForSingleObject(self.signal, max(0, round(secondes * 1000))) != 0:
            return False
        self.noyau.ResetEvent(self.signal)  # avant de vider : ce qui arrive entre-temps signale de nouveau
        return self._vider()

    def reveiller(self):
        self.noyau.SetEvent(self.signal)

    def fermer(self):
        for x in self.abonnements:
            _api().EvtClose(x)
        self.abonnements = []
        self.noyau.CloseHandle(self.signal)
