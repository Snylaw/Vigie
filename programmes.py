"""Quel programme utilise la connexion, sans droits administrateur.

Windows tient pour ses statistiques d'énergie un compteur d'octets réseau par
processus (non documenté, d'où les replis si l'appel échoue). Mesuré le 23/12/2026 :
l'envoi et l'UDP sont comptés en entier, avec ~1 s de retard ; un téléchargement TCP
ne l'est qu'à 6-10 % ; le trafic local n'y est pas. Les services de Windows ne sont
pas lisibles. Avec l'accès complet (droits.py), les téléchargements TCP sont comptés en entier.
"""

import ctypes
import struct
from collections import Counter, deque
from ctypes import wintypes

FENETRE_S = 3  # durée sur laquelle on calcule, pour absorber le retard du compteur
TRAFIC_MIN = 1  # Mbit/s en dessous desquels personne ne « prend » la connexion
PART_SURE = 0.4  # part du trafic à partir de laquelle un programme est désigné sans doute
PART_TCP = 0.03  # part visible minimale d'un téléchargement classique
INCONNU = "non identifié"  # souvent un service de Windows, illisible sans privilège

_k, _n, _p, _v = (ctypes.WinDLL(x) for x in ("kernel32", "ntdll", "psapi", "version"))
_k.OpenProcess.restype = wintypes.HANDLE
_k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k.CloseHandle.argtypes = [wintypes.HANDLE]
_k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
_n.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p]
_v.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]


def fiche_du_fichier(chemin, champ):
    """Une ligne des propriétés d'un fichier (FileDescription, CompanyName…), ou ""."""
    taille = _v.GetFileVersionInfoSizeW(chemin, None)
    if not taille:
        return ""
    fiche = ctypes.create_string_buffer(taille)
    valeur, longueur = ctypes.c_void_p(), wintypes.UINT()
    if not _v.GetFileVersionInfoW(chemin, 0, taille, fiche):
        return ""
    if not _v.VerQueryValueW(fiche, r"\VarFileInfo\Translation", ctypes.byref(valeur), ctypes.byref(longueur)) or longueur.value < 4:
        return ""
    langue, page = struct.unpack("<HH", ctypes.string_at(valeur, 4))
    if not _v.VerQueryValueW(fiche, rf"\StringFileInfo\{langue:04x}{page:04x}\{champ}", ctypes.byref(valeur), ctypes.byref(longueur)) or not longueur.value:
        return ""
    return ctypes.wstring_at(valeur).strip()


def nom_lisible(chemin):
    """« Google Chrome » plutôt que chrome.exe, d'après la fiche du programme."""
    nom = fiche_du_fichier(chemin, "FileDescription")
    return nom if 0 < len(nom) <= 32 else chemin.rsplit("\\", 1)[-1].removesuffix(".exe")


def chemin_de(numero):
    """Chemin d'un processus, ou "" s'il est illisible."""
    poignee = _k.OpenProcess(0x1000, False, numero)
    if not poignee:
        return ""
    texte, taille = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    _k.QueryFullProcessImageNameW(poignee, 0, texte, ctypes.byref(taille))
    _k.CloseHandle(poignee)
    return texte.value


class Programmes:
    def __init__(self):
        self.releves = deque()  # (heure, octets de la carte, {processus: octets}, {processus: (octets TCP, chemin)})
        self.chemins = {}
        self.noms = {}
        self.habituel = Counter()  # débit de chacun hors gros téléchargement
        self.tampon = ctypes.create_string_buffer(432)

    def _compteurs(self):
        numeros, recus = (wintypes.DWORD * 4096)(), wintypes.DWORD()
        _p.EnumProcesses(numeros, ctypes.sizeof(numeros), ctypes.byref(recus))
        compteurs = {}
        for numero in numeros[: recus.value // 4]:
            poignee = _k.OpenProcess(0x1000, False, numero)  # lecture limitée, permise sans privilège
            if not poignee:
                continue
            try:
                if not any(_n.NtQueryInformationProcess(poignee, 76, self.tampon, t, None) == 0 for t in (432, 272)):
                    continue
                compteurs[numero] = struct.unpack_from("<Q", self.tampon, 88)[0]
                if numero not in self.chemins:
                    texte, taille = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
                    _k.QueryFullProcessImageNameW(poignee, 0, texte, ctypes.byref(taille))
                    self.chemins[numero] = texte.value
            finally:
                _k.CloseHandle(poignee)
        self.chemins = {n: c for n, c in self.chemins.items() if n in compteurs}
        return compteurs

    def relever(self, t, octets, tcp=()):
        """À appeler régulièrement ; renvoie (nom, Mbit/s) du plus gourmand, ou None."""
        compteurs = self._compteurs()
        self.releves.append((t, octets, compteurs, dict(tcp)))
        while len(self.releves) > 2 and t - self.releves[1][0] >= FENETRE_S:
            self.releves.popleft()
        debut, avant, anciens, anciens_tcp = self.releves[0]
        secondes = t - debut
        if secondes < 0.5 or secondes > 20 or not avant or not octets or not compteurs:
            if secondes > 20:
                self.releves.popleft()
            return None
        facteur = 8 / 1e6 / secondes
        debits = Counter()
        for numero, total in compteurs.items():
            ecart = total - anciens.get(numero, 0)  # absent : lancé entre les deux relevés
            if ecart > 0 and self.chemins.get(numero):
                debits[self.chemins[numero]] += ecart * facteur
        # Pas de relevé précédent : impossible de savoir depuis quand ces octets s'accumulent.
        for numero, (total, chemin) in (tcp or {}).items() if anciens_tcp else ():
            debits[chemin] += max(0, total - anciens_tcp.get(numero, (0,))[0]) * facteur
        recu, envoye = ((b - a) % 2**32 * facteur for a, b in zip(avant, octets))
        return self.designer(debits, recu, envoye)

    def designer(self, debits, recu, envoye):
        total = recu + envoye
        if recu < 5:
            # Baisse suivie tout de suite, hausse lentement : un gros envoi n'est pas une habitude.
            for chemin in {*debits, *self.habituel}:
                ecart = debits[chemin] - self.habituel[chemin]
                self.habituel[chemin] += ecart if ecart < 0 else ecart * 0.1
        if not TRAFIC_MIN <= total <= 5000:  # au-delà : compteurs remis à zéro
            return None
        if debits:
            chemin, debit = debits.most_common(1)[0]
            if debit >= PART_SURE * total:
                return self._nom(chemin), debit
        if recu <= envoye:
            return INCONNU, envoye
        # Téléchargement classique : presque invisible, mais son auteur dépasse son habitude.
        hausses = Counter({chemin: d - self.habituel[chemin] for chemin, d in debits.items()})
        if hausses:
            chemin, hausse = hausses.most_common(1)[0]
            if hausse >= PART_TCP * recu:
                return f"sans doute {self._nom(chemin)}", recu
        return INCONNU, recu

    def _nom(self, chemin):
        if chemin not in self.noms:
            self.noms[chemin] = "Services de Windows" if chemin.lower().endswith("\\svchost.exe") else nom_lisible(chemin)
        return self.noms[chemin]
