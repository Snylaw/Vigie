"""Rend la carte graphique à un navigateur qui s'en passe : il se ferme, puis se rouvre avec ses onglets.

Windows le ferme comme lors d'une mise à jour (« Gestionnaire de redémarrage ») : il a le temps de tout enregistrer.
C'est lui qui a dit d'avance à Windows comment le rouvrir. S'il a une fenêtre et ne l'a pas dit, rien n'est fermé.
"""

import ctypes
import os
import re
import struct
import subprocess
import time
from collections import namedtuple
from ctypes import wintypes

import oublis
from jeu import fenetres
from programmes import chemin_de

# Ceux dont le réglage se change dans un fichier ; Firefox et Discord le gardent autrement.
PROGRAMMES = {"Google Chrome": "chrome.exe", "Microsoft Edge": "msedge.exe", "Brave": "brave.exe", "Vivaldi": "vivaldi.exe", "Opera": "opera.exe", "Opera GX": "opera.exe"}
_REFUS = re.compile(rb'("hardware_acceleration_mode"\s*:\s*\{[^}]*"enabled"\s*:\s*)false')
FERMER_S, ROUVRIR_S = 15, 8

_k = ctypes.WinDLL("kernel32")
_k.OpenProcess.restype, _k.OpenProcess.argtypes = wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.c_void_p] * 4]
_k.CloseHandle.argtypes = [wintypes.HANDLE]
_k.GetApplicationRestartSettings.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p]


def ouverts(nom):
    """{processus: chemin} de ce navigateur."""
    numeros, recus = (wintypes.DWORD * 4096)(), wintypes.DWORD()
    ctypes.WinDLL("psapi").EnumProcesses(numeros, ctypes.sizeof(numeros), ctypes.byref(recus))
    trouves = {}
    for numero in numeros[: recus.value // 4]:
        chemin = chemin_de(numero)
        if os.path.basename(chemin).lower() == PROGRAMMES[nom] and ("opera gx" in chemin.lower()) == (nom == "Opera GX"):
            trouves[numero] = chemin
    return trouves


Fiche = namedtuple("Fiche", "chemin debut rouvrir parent commande")  # `rouvrir` : "" s'il n'a rien dit à Windows


def _fiche(numero):
    debut, base, commande = (ctypes.create_string_buffer(n) for n in (8, 48, 1 << 16))
    ligne, taille = ctypes.create_unicode_buffer(2048), wintypes.DWORD(2048)
    poignee = _k.OpenProcess(0x1010, False, numero)
    if poignee:
        noyau = ctypes.WinDLL("ntdll")
        _k.GetProcessTimes(poignee, debut, *(ctypes.create_string_buffer(8) for _ in range(3)))
        noyau.NtQueryInformationProcess(wintypes.HANDLE(poignee), 0, base, 48, None)
        noyau.NtQueryInformationProcess(wintypes.HANDLE(poignee), 60, commande, len(commande), None)
        if _k.GetApplicationRestartSettings(poignee, ligne, ctypes.byref(taille), ctypes.byref(wintypes.DWORD())) != 0:
            ligne.value = ""
        _k.CloseHandle(poignee)
    longueur = struct.unpack_from("<H", commande)[0]
    return Fiche(chemin_de(numero), debut.raw, ligne.value, struct.unpack_from("<Q", base, 40)[0], commande.raw[16 : 16 + longueur].decode("utf-16-le", "replace"))


def principaux(nom):
    """[processus] qui tiennent ce navigateur : les autres ne sont que leurs morceaux."""
    siens = {p: _fiche(p) for p in ouverts(nom)}
    # Avec son propre dossier de réglages ou sans écran : un autre programme s'en sert, ce n'est pas celui de tous les jours.
    return [p for p, f in siens.items() if f.parent not in siens and "--user-data-dir" not in f.commande and "--headless" not in f.commande]


class Fermes:
    """Ces programmes, fermés le temps du bloc. `reussi` : ont-ils tous accepté ?"""

    def __init__(self, processus):
        self.fiches = {p: _fiche(p) for p in processus}
        vus = fenetres()
        self.avec_fenetre = {p for p in self.fiches if p in vus}
        self.reussi = False

    def fermer(self):
        r, session = ctypes.WinDLL("rstrtmgr"), wintypes.DWORD()
        if any(not self.fiches[p].rouvrir for p in self.avec_fenetre) or r.RmStartSession(ctypes.byref(session), 0, ctypes.create_unicode_buffer(33)) != 0:
            return
        liste = b"".join(struct.pack("<I", p) + f.debut for p, f in self.fiches.items())
        self.reussi = r.RmRegisterResources(session, 0, None, len(self.fiches), liste, 0, None) == 0 and r.RmShutdown(session, 0, None) == 0
        r.RmEndSession(session)
        fin = time.monotonic() + FERMER_S
        while self.reussi and any(chemin_de(p) for p in self.fiches) and time.monotonic() < fin:
            time.sleep(0.2)
        time.sleep(1)  # ses autres morceaux finissent d'écrire

    def rouvrir(self):
        for f in self.fiches.values():
            if f.rouvrir:
                subprocess.Popen(f'"{f.chemin}" {f.rouvrir}', cwd=os.path.dirname(f.chemin), close_fds=True)


def _autoriser(fichier):
    """Écrit dans les réglages du navigateur qu'il peut se servir de la carte graphique."""
    with open(fichier, "rb") as f:
        avant = f.read()
    apres = _REFUS.sub(rb"\1true", avant)
    if apres != avant:
        nouveau = fichier + ".vigie"
        with open(nouveau, "wb") as f:
            f.write(apres)
        os.replace(nouveau, fichier)


def _revenu(nom, deja_la):
    """Une nouvelle fenêtre de ce navigateur s'est-elle ouverte ?"""
    fin = time.monotonic() + ROUVRIR_S
    while time.monotonic() < fin:
        time.sleep(0.4)
        if set(ouverts(nom)) & set(fenetres()) - deja_la:
            return True
    return False


def rendre_la_carte(nom, fichier=None, processus=None):
    """Renvoie (réussi, phrase). `fichier` et `processus` : trouvés tout seuls d'habitude."""
    fichier = fichier or os.path.expandvars(oublis.NAVIGATEURS[nom])
    processus = principaux(nom) if processus is None else processus
    plus_tard = f"C'est fait : {nom} se servira de ta carte graphique à sa prochaine ouverture."
    if not processus:
        _autoriser(fichier)
        return True, plus_tard
    fermes = Fermes(processus)
    deja_la = set(ouverts(nom)) & set(fenetres()) - set(processus)
    fermes.fermer()
    if not fermes.reussi:
        return False, f"{nom} n'a pas voulu se fermer. Quitte-le toi-même, puis réessaie : tes onglets reviennent avec Ctrl + Maj + T."
    try:
        _autoriser(fichier)
    finally:
        fermes.rouvrir()
    if not fermes.avec_fenetre:
        return True, plus_tard
    if not _revenu(nom, deja_la):
        fermes.rouvrir()
        if not _revenu(nom, deja_la):
            return True, f"C'est fait, mais {nom} ne s'est pas rouvert tout seul. Ouvre-le : tes onglets reviennent avec Ctrl + Maj + T."
    return True, f"C'est fait : {nom} s'est rouvert avec tes onglets, et se sert maintenant de ta carte graphique."
