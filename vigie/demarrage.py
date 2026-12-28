"""Emplacements et raccourcis Windows : lancement automatique, menu Démarrer.

L'outil tourne soit depuis ses sources, soit en version installée (« gelée » par PyInstaller).

En ligne de commande : python vigie/demarrage.py activer | desactiver | menu
"""

import ctypes
import os
import subprocess
import sys
import threading
from pathlib import Path

INSTALLE = getattr(sys, "frozen", False)
_SOURCES = Path(__file__).resolve().parent.parent  # le dossier du projet ; ne sert pas à la version installée
RESSOURCES = Path(sys._MEIPASS) if INSTALLE else _SOURCES / "ressources"
PROGRAMME = Path(sys.executable) if INSTALLE else _SOURCES / "surveille.pyw"
ICONE, ICONE_PANNE = RESSOURCES / "icone.ico", RESSOURCES / "icone-panne.ico"
# Sert aux essais : un autre profil a ses propres journaux, raccourcis et icône.
PROFIL = os.environ.get("SURVEILLE_PROFIL", "")
JOURNAUX = (Path(os.environ["LOCALAPPDATA"]) / f"Vigie{PROFIL}" if INSTALLE else _SOURCES) / "journaux"
MENU = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs"
DOSSIER = MENU / "Startup"
# La fenêtre et le raccourci du menu portent le même nom interne : sans lui, la
# barre des tâches épinglerait « Python » au lieu de l'outil.
IDENTITE = f"Vigie{PROFIL}"
NOM = f"Vigie{PROFIL}.lnk"
# Jusqu'à la version 2.0.0, l'outil s'appelait « Surveille ma connexion ».
ANCIENNE_IDENTITE = f"SurveilleMaConnexion{PROFIL}"
ANCIEN_NOM = f"Surveille ma connexion{PROFIL}.lnk"
ANCIENS_JOURNAUX = Path(os.environ["LOCALAPPDATA"]) / ANCIENNE_IDENTITE / "journaux"

# Les chemins passent par l'environnement : aucun souci d'apostrophe ou d'accent.
_SCRIPT = """
$r = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SC_RACCOURCI)
$r.TargetPath = $env:SC_PYTHON
$r.Arguments = $env:SC_ARGUMENTS
$r.IconLocation = $env:SC_ICONE
$r.WorkingDirectory = $env:SC_DOSSIER
$r.Save()
"""


def finir_avec_la_fenetre(ranger=lambda: None):
    """Pour un programme à part : s'arrête dès que la fenêtre qui l'a lancé n'est plus là, sinon il garderait les fichiers de Vigie occupés."""
    noyau = ctypes.WinDLL("kernel32")
    noyau.OpenProcess.restype = ctypes.c_void_p
    parent = ctypes.c_void_p(noyau.OpenProcess(0x100000, False, os.getppid()))

    def attendre():
        if parent and noyau.WaitForSingleObject(parent, ctypes.c_uint(0xFFFFFFFF)) == 0:
            try:
                ranger()
            finally:
                os._exit(0)

    threading.Thread(target=attendre, daemon=True).start()


def actif(dossier=DOSSIER):
    return (dossier / NOM).exists()


def _creer(raccourci, options=""):
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
        env={
            **os.environ,
            "SC_RACCOURCI": str(raccourci),
            "SC_PYTHON": str(PROGRAMME if INSTALLE else Path(sys.executable).with_name("pythonw.exe")),
            "SC_ARGUMENTS": options.strip() if INSTALLE else f'"{PROGRAMME}"{options}',
            "SC_ICONE": str(ICONE),
            "SC_DOSSIER": str(PROGRAMME.parent),
        },
        creationflags=subprocess.CREATE_NO_WINDOW,
        capture_output=True,
        timeout=30,
        check=True,
    )
    if not raccourci.exists():
        raise OSError("le raccourci n'a pas été créé")


def activer(dossier=DOSSIER):
    _creer(dossier / NOM, " --reduit")


def ajouter_au_menu(dossier=MENU):
    _creer(dossier / NOM)
    _identifier(dossier / NOM)


class _Cle(ctypes.Structure):
    _fields_ = [("format", ctypes.c_ubyte * 16), ("numero", ctypes.c_ulong)]


class _Valeur(ctypes.Structure):
    _fields_ = [("genre", ctypes.c_ushort), ("reserve", ctypes.c_ushort * 3), ("texte", ctypes.c_wchar_p), ("fin", ctypes.c_void_p)]


def _identifier(raccourci):
    """Écrit la propriété System.AppUserModel.ID du raccourci."""
    ole, shell = ctypes.OleDLL("ole32"), ctypes.OleDLL("shell32")

    def guid(texte):
        octets = (ctypes.c_ubyte * 16)()
        ole.CLSIDFromString(ctypes.c_wchar_p(texte), octets)
        return octets

    ole.CoInitialize(None)
    try:
        magasin = ctypes.c_void_p()
        interface = guid("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")  # IPropertyStore
        shell.SHGetPropertyStoreFromParsingName(ctypes.c_wchar_p(str(raccourci)), None, 2, interface, ctypes.byref(magasin))
        table = ctypes.cast(ctypes.cast(magasin, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))

        def methode(rang, *arguments):
            return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *arguments)(table[rang])

        try:
            cle = _Cle(guid("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"), 5)
            valeur = _Valeur(genre=31, texte=IDENTITE)  # 31 : texte Unicode
            methode(6, ctypes.POINTER(_Cle), ctypes.POINTER(_Valeur))(magasin, cle, valeur)  # SetValue
            methode(7)(magasin)  # Commit
        finally:
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(magasin)  # Release
    finally:
        ctypes.WinDLL("ole32").CoUninitialize()


def rafraichir_icones(dossiers=(MENU, DOSSIER)):
    """Dit à Windows de relire l'icône des raccourcis : après une mise à jour, il montrerait l'ancienne, gardée en mémoire."""
    for x in dossiers:
        if actif(x):
            ctypes.windll.shell32.SHChangeNotify(0x2000, 0x5, ctypes.c_wchar_p(str(x / NOM)), None)  # SHCNE_UPDATEITEM, par son chemin


def desactiver(dossier=DOSSIER):
    (dossier / NOM).unlink(missing_ok=True)


def reprendre_ancien_nom(menu=MENU, dossier=DOSSIER, anciens=ANCIENS_JOURNAUX, journaux=JOURNAUX):
    """Passe les mesures et les raccourcis de l'ancien nom au nouveau. Sans effet ensuite."""
    if INSTALLE and anciens.is_dir():
        journaux.mkdir(parents=True, exist_ok=True)
        for fichier in anciens.glob("*.csv"):
            if not (journaux / fichier.name).exists():
                try:
                    fichier.replace(journaux / fichier.name)
                except OSError:
                    pass  # ouvert dans Excel : repris au prochain lancement
        for vide in (anciens, anciens.parent):
            try:
                vide.rmdir()
            except OSError:
                break  # il y reste quelque chose : ne rien effacer
    for ou, creer in ((menu, ajouter_au_menu), (dossier, activer)):
        ancien = ou / ANCIEN_NOM
        if ancien.exists():
            try:
                creer(ou)
                ancien.unlink()
            except (OSError, subprocess.SubprocessError):
                pass  # l'ancien raccourci marche encore : réessayé au prochain lancement


if __name__ == "__main__":
    {"activer": activer, "desactiver": desactiver, "menu": ajouter_au_menu}[sys.argv[1]]()
    print("Lancement avec Windows :", "activé" if actif() else "désactivé")
    print("Menu Démarrer :", "présent" if actif(MENU) else "absent")
