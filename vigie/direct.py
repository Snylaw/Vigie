"""Discord partage-t-il quelque chose en ce moment ? Windows le montre tout seul : rien n'est demandé à Discord, ni lu chez lui.

Deux signes, vus le 27/12/2026 pendant un vrai partage :
- Windows note le début et la fin des captures d'image de chaque programme (Paramètres, Confidentialité, Captures d'écran) ;
- un programme qui écoute le son des autres apparaît, actif, dans le mélangeur de chaque sortie où il en entend : là où joue l'appli
  partagée, ou toutes à la fois quand c'est l'écran entier.
"""

import ctypes
import re
import winreg
from ctypes import wintypes

import wasapi
from detours import ouverts
from programmes import chemin_de

APPLI, ECRAN = "appli", "ecran"
CAPTURES = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\graphicsCaptureProgrammatic"
_DISCORD = re.compile(r"[\\#]discord(ptb|canary|development)?\.exe$", re.IGNORECASE)

_k = ctypes.WinDLL("kernel32")
_k.OpenProcess.restype = wintypes.HANDLE
_k.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.c_void_p] * 4]
_k.CloseHandle.argtypes = [wintypes.HANDLE]


def est_discord(chemin):
    return bool(_DISCORD.search(chemin))


def voit_les_applis():
    """Ce Windows note-t-il les captures ? Sinon, seul le partage de l'écran entier se voit."""
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, CAPTURES))
        return True
    except OSError:
        return False


def _captures():
    """[(programme, début)] des captures de Discord sans fin notée. Windows en garde une fiche par version de Discord."""
    trouvees = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{CAPTURES}\NonPackaged") as racine:
            for i in range(winreg.QueryInfoKey(racine)[0]):
                nom = winreg.EnumKey(racine, i)
                if est_discord(nom):
                    with winreg.OpenKey(racine, nom) as cle:
                        if winreg.QueryValueEx(cle, "LastUsedTimeStop")[0] == 0:
                            trouvees.append((nom.lower(), winreg.QueryValueEx(cle, "LastUsedTimeStart")[0]))
    except OSError:
        pass
    return trouvees


def _ne_le(numero):
    """Quand ce processus s'est ouvert, dans l'unité de Windows ; None s'il est fermé."""
    poignee = _k.OpenProcess(0x1000, False, numero)
    if not poignee:
        return None
    x = [ctypes.c_uint64() for _ in range(4)]
    _k.GetProcessTimes(poignee, *map(ctypes.byref, x))
    _k.CloseHandle(poignee)
    return x[0].value


def capture(connus=None):
    """Discord prend-il l'image d'une fenêtre ou de l'écran ? S'il a planté pendant, la fin n'a jamais été notée : ça ne compte pas."""
    en_cours = _captures()
    if not en_cours:
        return False
    nes = [(chemin.replace("\\", "#"), _ne_le(n)) for n, chemin in (connus or ouverts({})).items() if est_discord(chemin)]
    return any(nom == chemin and ne and ne <= debut for nom, debut in en_cours for chemin, ne in nes)


def ecoute(ident):
    """Discord entend-il quelque chose sur cette sortie, ou y joue-t-il les voix ? Windows ne fait pas la différence."""
    return any(x.etat == wasapi.ACTIVE and est_discord(chemin_de(x.numero)) for x in wasapi.seances(ident))


def ecran_entier():
    sorties = wasapi.idents()
    return len(sorties) > 1 and all(map(ecoute, sorties))


def en_direct(libre=None, connus=None):
    """ECRAN, APPLI ou None. `libre` : une sortie où Discord n'a que l'appli partagée à écouter ; `connus` : les programmes ouverts, s'ils sont déjà lus."""
    if ecran_entier():
        return ECRAN
    return APPLI if capture(connus) or (libre and ecoute(libre)) else None
