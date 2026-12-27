"""La sortie d'une appli : la changer, puis la rendre, quoi qu'il arrive entre les deux.

Windows ne change la sortie que d'une appli ouverte. Fermée pendant qu'elle joue ailleurs, elle y rejouerait la fois suivante,
et personne ne l'entendrait. Deux précautions : ce que Windows en écrit pour ses prochains démarrages est effacé aussitôt,
et detours.json garde de quoi la lui rendre dès qu'elle se rouvre.
"""

import ctypes
import json
import os
import winreg
from ctypes import wintypes
from pathlib import Path

import wasapi
from programmes import chemin_de

FICHIER = "detours.json"
TRACES = r"Software\Microsoft\Multimedia\Audio\DefaultEndpoint"  # une clé par appli dont la sortie a été choisie


def ouverts(connus):
    """{numéro: chemin en minuscules} des programmes ouverts ; `connus` : la réponse d'avant, pour ne lire que les nouveaux."""
    numeros, recus = (wintypes.DWORD * 4096)(), wintypes.DWORD()
    ctypes.WinDLL("psapi").EnumProcesses(numeros, ctypes.sizeof(numeros), ctypes.byref(recus))
    return {n: connus[n] if n in connus else chemin_de(n).lower() for n in numeros[: recus.value // 4]}


def _traces():
    """{appli: {nom: (valeur, genre)}} : ce que Windows a écrit des sorties choisies."""
    trouvees = {}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TRACES) as racine:
            for i in range(winreg.QueryInfoKey(racine)[0]):
                nom = winreg.EnumKey(racine, i)
                with winreg.OpenKey(racine, nom) as cle:
                    trouvees[nom] = {v[0]: v[1:] for v in (winreg.EnumValue(cle, j) for j in range(winreg.QueryInfoKey(cle)[1]))}
    except OSError:
        pass
    return trouvees


def _remettre(avant):
    """Windows a le choix en tête jusqu'à ce qu'il s'éteigne : effacé ici, il ne le retrouvera pas."""
    for appli, valeurs in _traces().items():
        anciennes = avant.get(appli, {})
        if valeurs == anciennes:
            continue
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{TRACES}\{appli}", 0, winreg.KEY_SET_VALUE) as cle:
            for nom in valeurs.keys() - anciennes.keys() - {""}:  # sans nom : le chemin de l'appli, que Windows y laisse toujours
                winreg.DeleteValue(cle, nom)
            for nom, (valeur, genre) in anciennes.items():
                winreg.SetValueEx(cle, nom, 0, genre, valeur)


class Detours:
    """Les applis qui jouent ailleurs, et les sorties coupées pour elles. Un seul programme à la fois s'en sert."""

    def __init__(self, dossier):
        self.fichier = Path(dossier) / FICHIER
        self.applis, self.coupees = {}, []  # {chemin en minuscules: (où elle joue, sa sortie d'avant)}
        self.connus = {}
        try:
            x = json.loads(self.fichier.read_text("utf-8"))
            applis, coupees = {str(chemin): (str(ici), avant and str(avant)) for chemin, (ici, avant) in x["applis"].items()}, [str(i) for i in x["coupees"]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return
        self.applis, self.coupees = {x: y for x, y in applis.items() if os.path.exists(x)}, coupees  # un jeu mis à jour peut changer de dossier

    def noter(self):
        if not self.applis and not self.coupees:
            self.fichier.unlink(missing_ok=True)
            return
        neuf = self.fichier.with_suffix(".tmp")
        neuf.write_text(json.dumps({"applis": self.applis, "coupees": self.coupees}, ensure_ascii=False, indent=1), "utf-8")
        neuf.replace(self.fichier)

    def regarder(self):
        self.connus = ouverts(self.connus)

    def trouver(self, aiguillage, chemin):
        """(numéro, sa sortie) d'un programme ouvert à ce chemin. None s'il est fermé, ou s'il n'a pas encore regardé
        les sorties du PC : Windows refuse d'en parler avant."""
        for numero, x in self.connus.items():
            if x == chemin:
                try:
                    return numero, aiguillage.lire(numero)
                except wasapi.Rate:
                    pass
        return None

    def detourner(self, aiguillage, chemin, ici):
        """Fait jouer cette appli sur `ici` ; False s'il est trop tôt."""
        trouve = self.trouver(aiguillage, chemin)
        if trouve is None:
            return False
        numero, sortie = trouve
        if sortie != ici or chemin not in self.applis:
            self.applis[chemin] = ici, self.applis[chemin][1] if chemin in self.applis else sortie
            self.noter()  # avant d'y toucher : une panne de courant peut tomber entre les deux
        if sortie != ici:
            traces = _traces()
            try:
                aiguillage.poser(numero, ici)
            except wasapi.Rate:
                return False  # fermée à l'instant
            _remettre(traces)
        return True

    def rendre(self, aiguillage, chemin):
        """Rend sa sortie à cette appli ; False s'il faut attendre qu'elle se rouvre."""
        trouve = self.trouver(aiguillage, chemin)
        if trouve is None:
            return False
        ici, avant = self.applis[chemin]
        if trouve[1] == ici:  # sinon, une autre a été choisie entre-temps
            try:
                aiguillage.poser(trouve[0], avant)
            except wasapi.Rate:
                return False  # fermée à l'instant
        del self.applis[chemin]
        self.noter()
        return True

    def rendre_les_autres(self, aiguillage, sauf=None):
        """À celles qui se sont rouvertes."""
        for chemin in [x for x in self.applis if x != sauf]:
            self.rendre(aiguillage, chemin)

    def couper(self, ident):
        """Personne n'écoute cette sortie : elle se tait, et Vigie l'entend quand même."""
        if ident not in self.coupees and not wasapi.coupee(ident):
            self.coupees.append(ident)
            self.noter()
            wasapi.couper(ident, True)

    def rouvrir(self):
        """Les sorties coupées pour elles ; celles qui ne sont plus branchées attendent leur retour."""
        if not self.coupees:
            return
        restent = []
        for ident in self.coupees:
            try:
                wasapi.couper(ident, False)
            except wasapi.Rate:
                restent.append(ident)
        if restent != self.coupees:
            self.coupees = restent
            self.noter()
