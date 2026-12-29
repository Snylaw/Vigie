"""Désinstaller un logiciel, puis chercher ce qu'il laisse derrière lui : dossiers, clés de registre et raccourcis.

Rien n'est effacé sans un deuxième clic. Les fichiers vont à la corbeille et chaque clé est d'abord copiée dans un fichier .reg.
Un reste n'est proposé que s'il porte exactement le nom du logiciel : mieux vaut en laisser un que d'effacer autre chose.
"""

import base64
import ctypes
import json
import os
import re
import stat
import subprocess
import sys
import time
import winreg
from ctypes import wintypes
from pathlib import Path

import demarrage
import droits
import icones
from logiciels import Ligne, nom_court
from pilotes import Resultat

HKLM, HKCU = winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER
RUCHES = {HKLM: "HKLM", HKCU: "HKCU"}
_SUITE = r"Microsoft\Windows\CurrentVersion\Uninstall"
INSTALLES = ((HKLM, rf"SOFTWARE\{_SUITE}"), (HKLM, rf"SOFTWARE\WOW6432Node\{_SUITE}"), (HKCU, rf"Software\{_SUITE}"))
LOGICIELS = ((HKCU, "Software"), (HKLM, "SOFTWARE"), (HKLM, r"SOFTWARE\WOW6432Node"))
LANCEMENTS = tuple((r, rf"{d}\Microsoft\Windows\CurrentVersion\Run") for r, d in LOGICIELS)
SAUVEGARDES = demarrage.JOURNAUX / "registre"
ATTENTE_S = 90  # beaucoup de désinstallateurs se relancent ailleurs : le premier programme finit avant eux
# Des noms que partagent Windows ou plusieurs logiciels : jamais pris pour le nom d'un reste.
COMMUNS = frozenset("windows microsoft windowsnt classes policies wow6432node clients registeredapplications commonfiles temp packages programs program google mozilla adobe intel amd nvidia apple oracle steam common data app apps application games setup update".split())


def _env(nom):
    return os.environ.get(nom, "")


def dossiers_de_donnees():
    """Là où un logiciel se range : on n'y efface qu'un sous-dossier à son nom."""
    local = _env("LOCALAPPDATA")
    return [x for x in (_env("APPDATA"), local, local and os.path.join(local, "Programs"), _env("PROGRAMDATA"), _env("ProgramW6432"), _env("ProgramFiles(x86)")) if x]


def dossiers_de_raccourcis():
    commun = os.path.join(_env("PROGRAMDATA"), r"Microsoft\Windows\Start Menu\Programs")
    return [str(demarrage.MENU), commun, os.path.join(_env("USERPROFILE"), "Desktop"), os.path.join(_env("PUBLIC"), "Desktop")]


def cle(nom):
    """« 7-Zip 23.01 (x64) » et « 7zip » se valent."""
    return re.sub(r"[\W_]", "", nom_court(nom)).lower()


def _utile(nom):
    return len(nom) >= 3 and nom not in COMMUNS


# ---------------------------------------------------------------- logiciels installés


def _valeurs(ruche, chemin):
    with winreg.OpenKey(ruche, chemin) as k:
        return {n: v for n, v, _ in (winreg.EnumValue(k, i) for i in range(winreg.QueryInfoKey(k)[1]))}


def _sous_cles(ruche, chemin):
    try:
        with winreg.OpenKey(ruche, chemin) as k:
            return [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
    except OSError:
        return []


def _dossier_de(x):
    """Le dossier noté par l'installateur, sinon celui de son désinstallateur ou de son icône."""
    note = str(x.get("InstallLocation", "")).strip('" ')
    if note:
        return os.path.normpath(note)
    for valeur in (x.get("UninstallString", ""), x.get("DisplayIcon", "")):
        m = re.match(r'\s*"?([A-Za-z]:\\[^"]*?\.(?:exe|ico))', str(valeur), re.I)
        if m:
            return os.path.dirname(m[1])
    return ""


def installes():
    """{numéro: fiche} des logiciels que Windows propose de désinstaller."""
    trouves = {}
    for ruche, racine in INSTALLES:
        for sous in _sous_cles(ruche, racine):
            try:
                x = _valeurs(ruche, rf"{racine}\{sous}")
            except OSError:
                continue
            nom, commande = str(x.get("DisplayName", "")).strip(), str(x.get("UninstallString", "")).strip()
            if not nom or not commande or x.get("SystemComponent") == 1 or x.get("ParentKeyName") or cle(nom) == "vigie":  # Vigie a son propre désinstallateur
                continue
            trouves[f"{RUCHES[ruche]}\\{racine}\\{sous}"] = {
                "nom": nom, "editeur": str(x.get("Publisher", "")).strip(), "version": str(x.get("DisplayVersion", "")).strip(),
                "commande": commande, "dossier": _dossier_de(x), "icone": re.sub(r",-?\d+$", "", str(x.get("DisplayIcon", ""))).strip('" '),
                "ruche": ruche, "cle": rf"{racine}\{sous}",
            }
    return trouves


_fiches = {}  # ceux de la dernière vérification : il faut encore les connaître une fois désinstallés


def verifier():
    _fiches.clear()
    _fiches.update(installes())
    lignes = []
    for numero, x in sorted(_fiches.items(), key=lambda p: p[1]["nom"].lower()):
        detail = " · ".join(filter(None, (x["editeur"], x["version"] and f"version {x['version']}", x["dossier"])))
        lignes.append(Ligne(3, x["nom"], detail, "Désinstaller", f"faire:desinstaller\t{numero}", x["icone"] or icones.PAQUET + x["nom"]))
    n = len(lignes)
    return Resultat(f"{n} logiciel{'s' * (n > 1)} installé{'s' * (n > 1)}", lignes, "Vigie lance le désinstallateur du logiciel, puis cherche ce qu'il a laissé.")


# ---------------------------------------------------------------- désinstallation


def decouper(commande):
    """(programme, options) de la ligne notée par l'installateur."""
    m = re.match(r'\s*"([^"]+)"\s*(.*)$', commande) or re.match(r"\s*(.+?\.(?:exe|bat|cmd))(?=\s|$)\s*(.*)$", commande, re.I) or re.match(r"\s*(\S+)\s*(.*)$", commande)
    programme, options = os.path.expandvars(m[1]), m[2]
    if os.path.basename(programme).lower() in ("msiexec", "msiexec.exe"):
        options = re.sub(r"/i\s*(?=\{)", "/X", options, flags=re.I)  # /I ouvre « modifier ou réparer »
    return programme, options


def _lancer(fiche):
    """Ouvre le désinstallateur et attend qu'il rende la main, ou que le logiciel disparaisse : Steam, lui, reste ouvert.

    Windows demande lui-même son accord s'il en faut un.
    """
    programme, options = decouper(fiche["commande"])
    x = droits._Lancement(taille=ctypes.sizeof(droits._Lancement), masque=0x40 | 0x100 | 0x400, fichier=programme, options=options, montrer=1)
    if not ctypes.WinDLL("shell32", use_last_error=True).ShellExecuteExW(ctypes.byref(x)):
        raise OSError(ctypes.get_last_error(), "le désinstallateur ne s'est pas ouvert")
    if x.processus:
        noyau = ctypes.WinDLL("kernel32")
        while _present(fiche) and noyau.WaitForSingleObject(x.processus, 500) == 0x102:  # 0x102 : il tourne encore
            pass
        noyau.CloseHandle(x.processus)


def _present(fiche):
    try:
        winreg.CloseKey(winreg.OpenKey(fiche["ruche"], fiche["cle"]))
        return True
    except OSError:
        return False


def _attendre_le_depart(fiche):
    fin = time.monotonic() + ATTENTE_S
    while _present(fiche):
        if time.monotonic() > fin:
            return False
        time.sleep(1)
    return True


# ---------------------------------------------------------------- restes


def _dans(chemin, parent):
    chemin, parent = os.path.normcase(os.path.abspath(chemin)), os.path.normcase(os.path.abspath(parent))
    return chemin == parent or chemin.startswith(parent.rstrip("\\") + "\\")


def _effacable(chemin, autres):
    """Jamais un dossier de Windows, un raccourci de dossier, ni ce qui contient un autre logiciel."""
    try:
        s = os.lstat(chemin)
    except OSError:
        return False
    if s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    proteges = [x for x in (*dossiers_de_donnees(), *dossiers_de_raccourcis(), _env("USERPROFILE"), _env("WINDIR")) if x]
    if len(Path(chemin).parts) < 2 or any(_dans(p, chemin) for p in proteges) or _env("WINDIR") and _dans(chemin, _env("WINDIR")):
        return False
    return not any(x["dossier"] and _dans(x["dossier"], chemin) for x in autres)


def _enfants(dossier):
    try:
        with os.scandir(dossier) as contenu:
            return list(contenu)
    except OSError:
        return []


def restes(fiche, autres):
    """[(« dossier », chemin) | (« cle », ruche, chemin) | (« valeur », ruche, chemin, nom)]. `autres` : les logiciels qui restent."""
    nom, editeur = cle(fiche["nom"]), cle(fiche["editeur"])
    if any(cle(x["nom"]) == nom for x in autres):  # une autre version du même logiciel est là : ses dossiers sont aussi les siens
        nom = ""
    dossiers, trouves = [], []
    if nom and _utile(nom):
        installe = fiche["dossier"]
        if installe and len(Path(installe).parts) >= 2:
            base = cle(os.path.basename(installe))
            if _utile(base) and len(min(base, nom, key=len)) >= 4 and (base in nom or nom in base):
                dossiers.append(installe)
        for racine in (*dossiers_de_donnees(), *dossiers_de_raccourcis()):
            for x in _enfants(racine):
                if cle(x.name.removesuffix(".lnk")) == nom and (x.is_dir() or x.name.lower().endswith(".lnk")):
                    dossiers.append(x.path)
                elif _utile(editeur) and x.is_dir() and cle(x.name) == editeur:
                    dossiers += [y.path for y in _enfants(x.path) if y.is_dir() and cle(y.name) == nom]
        for ruche, racine in LOGICIELS:
            for sous in _sous_cles(ruche, racine):
                if cle(sous) == nom:
                    trouves.append(("cle", ruche, rf"{racine}\{sous}"))
                elif _utile(editeur) and cle(sous) == editeur:
                    trouves += [("cle", ruche, rf"{racine}\{sous}\{x}") for x in _sous_cles(ruche, rf"{racine}\{sous}") if cle(x) == nom]
    dossiers = [c for c in {os.path.normcase(os.path.abspath(c)): c for c in dossiers}.values() if _effacable(c, autres)]
    for ruche, chemin in LANCEMENTS:
        try:
            valeurs = _valeurs(ruche, chemin)
        except OSError:
            continue
        for valeur, contenu in valeurs.items():
            programme = decouper(str(contenu))[0] if str(contenu).strip() else ""
            if programme and any(_dans(programme, d) for d in dossiers):
                trouves.append(("valeur", ruche, chemin, valeur))
    if _present(fiche):
        trouves.append(("cle", fiche["ruche"], fiche["cle"]))
    return [("dossier", c) for c in sorted(dossiers)] + trouves


class _Operation(ctypes.Structure):  # SHFILEOPSTRUCTW
    _fields_ = [("fenetre", wintypes.HWND), ("action", wintypes.UINT), ("de", ctypes.c_void_p), ("vers", ctypes.c_void_p), ("options", ctypes.c_ushort), ("annule", wintypes.BOOL), ("noms", ctypes.c_void_p), ("titre", wintypes.LPCWSTR)]


def _corbeille(chemin):
    liste = ctypes.create_unicode_buffer(os.path.abspath(chemin) + "\0")  # la liste finit par deux zéros
    # Mettre à la corbeille, sans question ni fenêtre ; 0x4000 : s'arrêter plutôt qu'effacer pour de bon ce qui n'y tient pas.
    x = _Operation(action=3, de=ctypes.addressof(liste), options=0x40 | 0x10 | 0x4 | 0x400 | 0x4000)
    ctypes.windll.shell32.SHFileOperationW(ctypes.byref(x))


def _sauver(ruche, chemin):
    SAUVEGARDES.mkdir(parents=True, exist_ok=True)
    fichier = SAUVEGARDES / f"{time.strftime('%Y%m%d-%H%M%S')}-{re.sub(r'[^0-9A-Za-z]+', '_', chemin)[-80:]}.reg"
    subprocess.run(["reg", "export", rf"{RUCHES[ruche]}\{chemin}", str(fichier), "/y"], check=True, capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)


def _supprimer_cle(ruche, chemin):
    for sous in _sous_cles(ruche, chemin):
        _supprimer_cle(ruche, rf"{chemin}\{sous}")
    winreg.DeleteKey(ruche, chemin)


def effacer(liste):
    """Renvoie ceux qui sont restés, faute de droits le plus souvent."""
    gardes = []
    for reste in liste:
        genre = reste[0]
        try:
            if genre == "dossier":
                _corbeille(reste[1])
                if os.path.lexists(reste[1]):
                    gardes.append(reste)
            elif genre == "cle":
                _sauver(*reste[1:])
                _supprimer_cle(*reste[1:])
            else:
                _, ruche, chemin, valeur = reste
                _sauver(ruche, chemin)
                with winreg.OpenKey(ruche, chemin, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, valeur)
        except (OSError, subprocess.SubprocessError):
            gardes.append(reste)
    return gardes


def _en_clair(reste):
    if reste[0] == "dossier":
        return reste[1]
    return rf"registre {RUCHES[reste[1]]}\{reste[2]}" + (f" : {reste[3]}" if reste[0] == "valeur" else "")


def _autres(numero):
    return [x for n, x in installes().items() if n != numero]


def _en_administrateur(numero, fiche):
    """Relance l'effacement avec l'accord de Windows. La copie refait elle-même la recherche : on ne lui passe aucun chemin à effacer."""
    mot = base64.urlsafe_b64encode(json.dumps({"numero": numero, **fiche}).encode()).decode()
    processus, _ = droits.lancer_en_administrateur(*droits._programme(f"--effacer-restes {mot}", __file__))
    if processus:
        ctypes.WinDLL("kernel32").WaitForSingleObject(ctypes.c_void_p(processus), 120_000)


def servir(mot):
    """La copie lancée en administrateur."""
    fiche = json.loads(base64.urlsafe_b64decode(mot))
    if (fiche["ruche"], fiche["cle"].rpartition("\\")[0]) not in INSTALLES:  # la seule clé prise telle quelle
        return 1
    return len(effacer(restes(fiche, _autres(fiche["numero"]))))


def agir(demande):
    """« desinstaller » ou « effacer », tabulation, numéro du logiciel. Renvoie (réussi, phrase, bouton suivant)."""
    action, numero = demande.split("\t")
    fiche = _fiches.get(numero)
    if not fiche:
        return False, "Relance la vérification, puis réessaie."
    if action == "desinstaller":
        if _present(fiche):
            try:
                _lancer(fiche)
            except OSError as erreur:
                if erreur.errno == 1223:
                    return False, "Tu as annulé la désinstallation."
                return False, "Son désinstallateur ne s'ouvre pas : il est peut-être abîmé."
            if not _attendre_le_depart(fiche):
                return False, "Il est toujours installé : la désinstallation a été annulée, ou elle n'est pas finie."
        trouves = restes(fiche, _autres(numero))
        if not trouves:
            return True, "Désinstallé. Il n'a rien laissé."
        return None, "Désinstallé, mais il reste : " + " ; ".join(map(_en_clair, trouves)) + ". Les fichiers iront à la corbeille.", ("Effacer les restes", f"faire:effacer\t{numero}")
    gardes = effacer(restes(fiche, _autres(numero)))
    if gardes:
        _en_administrateur(numero, fiche)
        gardes = restes(fiche, _autres(numero))
    if gardes:
        return False, "Il reste : " + " ; ".join(map(_en_clair, gardes)) + ". Ferme ce qui s'en sert, ou redémarre le PC.", ("Réessayer", f"faire:effacer\t{numero}")
    return True, "Tout est nettoyé."


if __name__ == "__main__" and "--effacer-restes" in sys.argv:
    sys.exit(servir(sys.argv[sys.argv.index("--effacer-restes") + 1]))
