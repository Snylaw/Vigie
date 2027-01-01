"""Désinstaller un logiciel, puis chercher ce qu'il laisse derrière lui : dossiers, clés de registre et raccourcis.

Rien n'est effacé sans une liste à cocher. Les fichiers vont à la corbeille et chaque clé est d'abord copiée dans un fichier .reg.
Un reste est « sûr » (coché) s'il porte exactement le nom du logiciel ou s'il mène dans son dossier. « À vérifier » (décoché) :
son nom ne fait que ressembler. Ce qui contient des sauvegardes de jeu n'est jamais coché, et c'est écrit à côté.

Un programme jamais installé, juste un dossier, n'est connu de Windows que s'il se lance avec lui : voir `non_installes`.
"""

import base64
import ctypes
import hashlib
import html
import json
import os
import re
import stat
import subprocess
import sys
import time
import winreg
import zlib
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path

import demarrage
import droits
import icones
import lancements
from logiciels import nom_court
from pilotes import Resultat
from programmes import fiche_du_fichier

HKLM, HKCU = winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER
RUCHES = {HKLM: "HKLM", HKCU: "HKCU"}
_SUITE = r"Microsoft\Windows\CurrentVersion\Uninstall"
INSTALLES = ((HKLM, rf"SOFTWARE\{_SUITE}"), (HKLM, rf"SOFTWARE\WOW6432Node\{_SUITE}"), (HKCU, rf"Software\{_SUITE}"))
LOGICIELS = ((HKCU, "Software"), (HKLM, "SOFTWARE"), (HKLM, r"SOFTWARE\WOW6432Node"))
LANCEMENTS = tuple((r, rf"{d}\Microsoft\Windows\CurrentVersion\Run") for r, d in LOGICIELS)
_CV = r"Microsoft\Windows\CurrentVersion"
_SHELL = r"Software\Classes\Local Settings\Software\Microsoft\Windows\Shell"
LANCEMENTS += tuple((r, rf"{d}\{_CV}\RunOnce") for r, d in LOGICIELS)
NOTES = (
    (HKLM, rf"SOFTWARE\{_CV}\Installer\Folders"), (HKCU, rf"{_SHELL}\MuiCache"), (HKCU, r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Compatibility Assistant\Store"),
    (HKCU, r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"), (HKLM, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"),
)
CLASSES = ((HKCU, r"Software\Classes"), (HKLM, r"SOFTWARE\Classes"))
FICHES_DE_PROGRAMMES = tuple((r, rf"{d}\{_CV}\App Paths") for r, d in LOGICIELS) + tuple((r, rf"{d}\Applications") for r, d in CLASSES)
COMPOSANTS_COM = tuple((r, rf"{d}\CLSID") for r, d in CLASSES) + ((HKLM, r"SOFTWARE\Classes\WOW6432Node\CLSID"),)
SERVICES = (HKLM, r"SYSTEM\CurrentControlSet\Services")
PARE_FEU = (HKLM, r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules")
_MSI = rf"SOFTWARE\{_CV}\Installer\UserData"
_EN_ATTENTE = r"SYSTEM\CurrentControlSet\Control\Session Manager"
SAUVEGARDES = demarrage.JOURNAUX / "registre"
ATTENTE_S = 90  # beaucoup de désinstallateurs se relancent ailleurs : le premier programme finit avant eux
# Des noms que partagent Windows ou plusieurs logiciels : jamais pris pour le nom d'un reste.
COMMUNS = frozenset("windows microsoft windowsnt classes policies wow6432node clients registeredapplications commonfiles temp packages programs program google mozilla adobe intel amd nvidia apple oracle steam common data app apps application games setup update "
                    "launcher tools tool player manager client helper service studio center hub viewer editor converter installer support engine server agent assistant connect desktop web online cloud sync backup driver".split())


def _env(nom):
    return os.environ.get(nom, "")


def dossiers_de_donnees():
    """Là où un logiciel se range : on n'y efface qu'un sous-dossier à son nom."""
    local = _env("LOCALAPPDATA")
    return [x for x in (_env("APPDATA"), local, local and os.path.join(local, "Programs"), _env("PROGRAMDATA"), _env("ProgramW6432"), _env("ProgramFiles(x86)")) if x]


_EPINGLES = r"Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"  # la barre des tâches


def dossiers_de_raccourcis():
    commun = os.path.join(_env("PROGRAMDATA"), r"Microsoft\Windows\Start Menu\Programs")
    return [str(demarrage.MENU), commun, os.path.join(_env("USERPROFILE"), "Desktop"), os.path.join(_env("PUBLIC"), "Desktop"), os.path.join(_env("APPDATA"), r"Microsoft\Internet Explorer\Quick Launch"), os.path.join(_env("APPDATA"), _EPINGLES)]


def dossiers_de_sauvegardes():
    """Là où les jeux rangent souvent les parties : ce qu'on y trouve n'est jamais coché d'avance."""
    profil = _env("USERPROFILE")
    return [os.path.join(profil, x) for x in ("Documents", "Saved Games", r"AppData\LocalLow")] if profil else []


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


def installes(tous=False):
    """{numéro: fiche} des logiciels que Windows propose de désinstaller. `tous` : aussi ceux inscrits sans désinstallateur, à ne pas abîmer."""
    trouves = {}
    for ruche, racine in INSTALLES:
        for sous in _sous_cles(ruche, racine):
            try:
                x = _valeurs(ruche, rf"{racine}\{sous}")
            except OSError:
                continue
            nom, commande = str(x.get("DisplayName", "")).strip(), str(x.get("UninstallString", "")).strip()
            if not nom or not (commande or tous) or x.get("SystemComponent") == 1 or x.get("ParentKeyName") or cle(nom) == "vigie":  # Vigie a son propre désinstallateur
                continue
            trouves[f"{RUCHES[ruche]}\\{racine}\\{sous}"] = {
                "nom": nom, "editeur": str(x.get("Publisher", "")).strip(), "version": str(x.get("DisplayVersion", "")).strip(),
                "commande": commande, "dossier": _dossier_de(x), "note": bool(str(x.get("InstallLocation", "")).strip('" ')), "icone": re.sub(r",-?\d+$", "", str(x.get("DisplayIcon", ""))).strip('" '),
                "ruche": ruche, "cle": rf"{racine}\{sous}", "date": str(x.get("InstallDate", "")), "site": str(x.get("URLInfoAbout", "")).strip(), "poids": x["EstimatedSize"] * 1024 if isinstance(x.get("EstimatedSize"), int) else 0,
            }
    return trouves


# Chez la personne, ce qui n'est jamais le dossier d'un seul programme.
_PERSONNELS = "Downloads", "Pictures", "Music", "Videos", "OneDrive"


def _a_son_dossier(fiche, connus):
    """Faux si le dossier noté est celui où la personne range tous ses logiciels : certains installateurs s'y posent sans sous-dossier."""
    return _ressemble(fiche) or not _protege(fiche["dossier"], [x for x in connus if cle(x["nom"]) != cle(fiche["nom"])])


def non_installes(connus, lances):
    """{numéro: fiche} des programmes lancés avec Windows qui ne sont qu'un dossier : Windows n'a rien pour les désinstaller.

    `connus` : toutes les fiches de Windows ; `lances` : les Lancement de l'écran Démarrage, arrêtés compris.
    Seulement un dossier qui porte le nom du programme : ailleurs, l'enlever emporterait peut-être autre chose.
    """
    trouves = {}
    for x in lances:
        nom, d = lancements.avis(x)[0], os.path.dirname(x.chemin)
        if not re.match(r"[A-Za-z]:\\", x.chemin) or cle(nom) == "vigie" or ctypes.windll.kernel32.GetDriveTypeW(x.chemin[:3]) != 3 or not os.path.isfile(x.chemin):  # 3 : un disque du PC, qui a une corbeille
            continue
        # Là où les installateurs rangent, c'est un morceau d'un logiciel ou d'un pilote, pas un dossier posé là par la personne.
        if any(_dans(d, r) for r in dossiers_de_donnees()) or _DOSSIERS_DE_JEUX.search(d + "\\") or any(_dans(os.path.join(_env("USERPROFILE"), p), d) for p in _PERSONNELS):
            continue
        if any(cle(y["nom"]) == cle(nom) or y["dossier"] and _dans(d, y["dossier"]) and _a_son_dossier(y, connus) for y in connus):
            continue
        fiche = {
            "nom": nom, "editeur": fiche_du_fichier(x.chemin, "CompanyName"), "version": fiche_du_fichier(x.chemin, "ProductVersion"), "commande": "", "dossier": d, "note": False,
            "icone": x.chemin, "ruche": HKCU, "cle": "", "date": "", "site": "", "poids": 0, "portable": True,
        }
        if _dossier_propre(fiche, connus):
            trouves.setdefault(f"dossier:{os.path.normcase(d)}", fiche)
    return trouves


_fiches = {}  # ceux de la dernière vérification : il faut encore les connaître une fois désinstallés
_trouves = {}  # {numéro: (sûrs, à vérifier)} de la dernière recherche
etape = ""  # ce qui se passe, pour l'écran
abandon = False  # « Arrêter d'attendre » : la file passe à la suite
part = restant = None  # du dossier déjà vidé, de 0 à 1, et les secondes qu'il reste ; None : rien n'a commencé


# ---------------------------------------------------------------- ce que pèse chacun, et ce qu'il coûte

# `etat` 3 et `bouton` : ce que PageListe attend d'une ligne. `taille` et `memoire` en octets, 0 : inconnu ; `demarre` : part avec Windows.
Appli = namedtuple("Appli", "etat titre detail bouton lien icone taille categorie memoire demarre date site dossier", defaults=["", "", ""])

JEUX, LANCEURS, LOGICIELS_, PILOTES, COMPOSANTS = "Jeux", "Lanceurs de jeux", "Logiciels", "Pilotes et matériel", "Composants de Windows et des jeux"
STORE = "Applications du Store"
PORTABLES = "Pas installés, juste un dossier"
CATEGORIES = (JEUX, LOGICIELS_, PORTABLES, STORE, LANCEURS, PILOTES, COMPOSANTS)
CONSEILS = {PILOTES: "Garde-le : ton matériel en a besoin.", COMPOSANTS: "Garde-le : des jeux et des logiciels s'en servent."}
_COMPOSANT = re.compile(r"visual c\+\+|redistributable|(?<!\w)\.net\b|\bruntime\b|webview|directx|\bsdk\b|vulkan|openal|physx|\bxna\b|gameinput", re.I)
_LANCEUR = re.compile(r"^(steam|epic games|battle\.net|riot client|ankama launcher|gog galaxy|ea app|ubisoft connect|rockstar games)", re.I)
_MATERIEL = re.compile(r"nvidia|advanced micro|\bamd\b|intel\b|intel corp|realtek|mediatek|qualcomm", re.I)
_PILOTE = re.compile(r"driver|pilote|chipset", re.I)
_DOSSIERS_DE_JEUX = re.compile(r"\\(steamapps|battle\.net|riot games|epic games|gog games|xboxgames|ubisoft game launcher\\games)\\", re.I)
JEUX_VUS = r"System\GameConfigStore\Children"  # les jeux que Windows a reconnus
LANCE_AU_DEMARRAGE = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
MESURE_S = 25  # pour peser les dossiers que personne n'a pesés


def _jeux_de_windows():
    return [os.path.normcase(str(_lire(HKCU, rf"{JEUX_VUS}\{x}").get("MatchedExeFullPath", ""))) for x in _sous_cles(HKCU, JEUX_VUS)]


def categorie(x, jeux=()):
    nom = x["nom"]
    if x.get("portable"):
        return PORTABLES
    if _COMPOSANT.search(nom):
        return COMPOSANTS
    if _LANCEUR.match(nom):
        return LANCEURS
    if x["commande"].startswith("appx:"):
        return STORE
    d = x["dossier"]
    if "steam://" in x["commande"] or _DOSSIERS_DE_JEUX.search(d + "\\") or d and not _protege(d, []) and any(j and _dans(j, d) for j in jeux):
        return JEUX
    if not _PILOTE.search(nom) and _jeu_hors_boutique(x):
        return JEUX
    if _PILOTE.search(nom) or _MATERIEL.search(x["editeur"]):
        return PILOTES
    return LOGICIELS_


def _peser(dossier, fin):
    """Octets du dossier ; 0 si le temps manque."""
    total, reste = 0, [dossier]
    while reste:
        if time.monotonic() > fin:
            return 0
        try:
            with os.scandir(reste.pop()) as contenu:
                for e in contenu:
                    s = e.stat(follow_symlinks=False)
                    if s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        continue
                    if e.is_dir(follow_symlinks=False):
                        reste.append(e.path)
                    else:
                        total += s.st_size
        except OSError:
            pass
    return total


def _chez_steam(x):
    """Certains jeux Steam notent le dossier de Steam comme le leur : retrouver le vrai par la note que Steam tient, sinon n'en retenir aucun."""
    m, d = re.search(r"steam://uninstall/(\d+)", x["commande"]), x["dossier"]
    if not m or not d or "\\steamapps\\" in d.lower():
        return
    bibliotheques = [d]
    try:
        liste = (Path(d) / "steamapps" / "libraryfolders.vdf").read_text("utf-8", "replace")
        bibliotheques += [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', liste)]
    except OSError:
        pass
    x["dossier"] = ""  # jamais celui de Steam : « Supprimer de force » l'emporterait
    for bibliotheque in bibliotheques:
        try:
            note = (Path(bibliotheque) / "steamapps" / f"appmanifest_{m[1]}.acf").read_text("utf-8", "replace")
        except OSError:
            continue
        nom = re.search(r'"installdir"\s+"([^"]+)"', note)
        if nom and os.path.isdir(dossier := os.path.join(bibliotheque, "steamapps", "common", nom[1])):
            x["dossier"] = dossier
            return


# Les moteurs de jeu laissent leurs fichiers à côté du programme.
_FICHIERS_DE_JEU = "unityplayer.dll", "data.win", "engine\\binaries", "rpg_rt.exe"
_NOM_DE_JEU = re.compile(r"\bTD\b|tower defense|\bthe game\b")


def _jeu_hors_boutique(x):
    d = x["dossier"]
    return bool(_NOM_DE_JEU.search(x["nom"]) or d and not _protege(d, []) and any(os.path.exists(os.path.join(d, f)) for f in _FICHIERS_DE_JEU))


def _taille_steam(x):
    m = re.search(r"steam://uninstall/(\d+)", x["commande"])
    d = x["dossier"]
    if not m or not d:
        return 0
    try:
        note = (Path(d).parent.parent / f"appmanifest_{m[1]}.acf").read_text("utf-8", "replace")
    except OSError:
        return 0
    n = re.search(r'"SizeOnDisk"\s+"(\d+)"', note)
    return int(n[1]) if n else 0


def _processus():
    """(numéro, poignée, chemin) des programmes qui tournent ; la poignée est fermée après usage."""
    noyau = ctypes.WinDLL("kernel32")
    noyau.OpenProcess.restype = ctypes.c_void_p
    numeros, recu = (wintypes.DWORD * 4096)(), wintypes.DWORD()
    ctypes.WinDLL("psapi").EnumProcesses(numeros, ctypes.sizeof(numeros), ctypes.byref(recu))
    for numero in numeros[: recu.value // 4]:
        if numero == os.getpid():
            continue
        poignee = ctypes.c_void_p(noyau.OpenProcess(0x101001, False, numero))  # lire son nom, l'arrêter et attendre qu'il soit parti
        if not poignee:
            continue
        chemin, longueur = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        try:
            if noyau.QueryFullProcessImageNameW(poignee, 0, chemin, ctypes.byref(longueur)):
                yield numero, poignee, chemin.value
        finally:
            noyau.CloseHandle(poignee)


class _Memoire(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS
    _fields_ = [("taille", wintypes.DWORD), ("fautes", wintypes.DWORD)] + [(n, ctypes.c_size_t) for n in ("pic", "utilisee", "a", "b", "c", "d", "e", "f")]


def _en_memoire():
    """[(chemin, octets en mémoire)] des programmes qui tournent."""
    psapi, trouves = ctypes.WinDLL("psapi"), []
    for _, poignee, chemin in _processus():
        m = _Memoire(taille=ctypes.sizeof(_Memoire))
        if psapi.GetProcessMemoryInfo(poignee, ctypes.byref(m), m.taille):
            trouves.append((chemin, m.utilisee))
    return trouves


def _au_demarrage():
    """Les programmes que Windows lance tout seul."""
    trouves = []
    refuses = {n for r in (HKCU, HKLM) for n, v in _lire(r, LANCE_AU_DEMARRAGE).items() if isinstance(v, bytes) and v[:1] and v[0] & 1}  # coupés dans Windows
    for ruche, chemin in LANCEMENTS:
        if chemin.endswith(r"\Run"):
            trouves += [decouper(str(v))[0] for n, v in _lire(ruche, chemin).items() if n not in refuses and str(v).strip()]
    ruche, chemin = SERVICES
    for sous in _sous_cles(ruche, chemin):
        x = _lire(ruche, rf"{chemin}\{sous}")
        if x.get("Start") == 2 and x.get("ImagePath"):
            trouves.append(decouper(os.path.expandvars(str(x["ImagePath"]).replace("\\??\\", "")))[0])
    return trouves


# Ce à quoi sert un pilote ou un composant, d'après son nom : la première ligne qui répond.
_POURQUOI = tuple((re.compile(motif, re.I), phrase) for motif, phrase in (
    (r"visual c\+\+", "beaucoup de jeux et de logiciels en ont besoin pour démarrer."),
    (r"\bsdk\b", "utile seulement si tu programmes : il sert à créer des logiciels."),
    (r"(?<!\w)\.net\b", "des logiciels écrits avec .NET ne démarreraient plus."),
    (r"webview", "des applications affichent leurs fenêtres avec lui."),
    (r"directx", "les jeux s'en servent pour l'image et le son."),
    (r"vulkan", "des jeux s'en servent pour l'image."),
    (r"physx", "des jeux s'en servent pour la physique : objets, débris, tissus."),
    (r"openal", "des jeux s'en servent pour le son."),
    (r"gameinput", "des jeux lisent ta manette avec lui."),
    (r"\bxna\b", "d'anciens jeux ne démarreraient plus."),
    (r"audio", "sans lui, ce matériel n'a plus de son."),
    (r"graphi|display", "c'est lui qui fait marcher ta carte graphique."),
    (r"ethernet|\blan\b", "sans lui, plus d'Internet par câble."),
    (r"wi-?fi|wireless|wlan", "sans lui, plus de Wi-Fi."),
    (r"bluetooth", "sans lui, plus de Bluetooth."),
    (r"chipset", "il fait dialoguer les pièces de ta carte mère."),
))


def pourquoi(nom, categorie):
    """Pourquoi garder ce pilote ou ce composant."""
    phrase = next((phrase for motif, phrase in _POURQUOI if motif.search(nom)), None)
    return f"Garde-le : {phrase}" if phrase else CONSEILS[categorie]


def _gain(x):
    if x.categorie in CONSEILS:
        return pourquoi(x.titre, x.categorie)
    if x.memoire and x.demarre:
        return f"Il tourne en ce moment, même sans fenêtre, et se relance à chaque démarrage du PC. Il occupe {taille(x.memoire)} de mémoire vive (RAM) : l'enlever la libère."
    if x.memoire:
        return f"Il tourne en ce moment, même sans fenêtre : il occupe {taille(x.memoire)} de mémoire vive (RAM). L'enlever la libère."
    if x.demarre:
        return "Il se lance tout seul à chaque démarrage du PC. Sans lui, ton PC démarre avec un programme de moins."
    return "Il ne tourne pas en fond : tu gagnes surtout de la place."


def taille(octets):
    if octets < 1e9:
        return f"{max(1, round(octets / 1e6))} Mo"
    return f"{octets / 2**30:.1f} Go".replace(".", ",")


# Les vraies applications du Store : ni les composants, ni ce que Windows interdit d'enlever. Seules celles du menu Démarrer.
_SCRIPT_STORE = """[Console]::OutputEncoding=[Text.Encoding]::UTF8
$m=@{}; Get-StartApps | ForEach-Object { $m[($_.AppID -split '!')[0]]=$_ }
ConvertTo-Json -Compress @(Get-AppxPackage | Where-Object { -not $_.IsFramework -and -not $_.NonRemovable -and $_.SignatureKind -eq 'Store' -and $_.Name -ne 'Microsoft.WindowsStore' -and $m[$_.PackageFamilyName] } | ForEach-Object { @{ complet=$_.PackageFullName; famille=$_.PackageFamilyName; nom=$m[$_.PackageFamilyName].Name; appid=$m[$_.PackageFamilyName].AppID; version="$($_.Version)"; dossier=$_.InstallLocation } })"""


def _powershell(script, attente=60):
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True, capture_output=True, timeout=attente, creationflags=subprocess.CREATE_NO_WINDOW).stdout


def _du_store():
    """{numéro: fiche} des applications du Microsoft Store."""
    try:
        paquets = json.loads(_powershell(_SCRIPT_STORE).decode("utf-8-sig") or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    fiches = {}
    for p in paquets:
        chemin = rf"{icones._PAQUETS}\{p['complet']}"
        fiches[rf"HKCU\{chemin}"] = {
            "nom": p["nom"], "editeur": "", "version": p["version"], "commande": f"appx:{p['complet']}", "famille": p["famille"], "dossier": p["dossier"] or "", "note": False,
            "icone": rf"shell:AppsFolder\{p['appid']}", "ruche": HKCU, "cle": chemin, "date": "", "site": "", "poids": 0,
        }
    return fiches


def _date(x):
    """« 20261203 » devient « 03/12/2026 »."""
    m = re.fullmatch(r"(\d{4})(\d\d)(\d\d)", x)
    return f"{m[3]}/{m[2]}/{m[1]}" if m else ""


def exporter(lignes):
    """La liste en JSON, à garder avant de réinstaller un PC. Renvoie son chemin."""
    fichier = SAUVEGARDES.parent / "logiciels.json"
    fichier.parent.mkdir(parents=True, exist_ok=True)
    liste = [{"nom": a.titre, "categorie": a.categorie, "octets": a.taille, "taille": taille(a.taille) if a.taille else "", "installe_le": _date(a.date), "dossier": a.dossier} for a in lignes]
    fichier.write_text(json.dumps(liste, ensure_ascii=False, indent=2), "utf-8")
    return fichier


def ouvrir_le_registre(numero):
    """Regedit, sur la fiche de ce logiciel : il rouvre toujours là où on l'avait laissé."""
    x = _fiches.get(numero)
    if not x or x.get("portable"):  # jamais inscrit, ou désinstallé depuis que la liste est affichée
        return
    ruche = "HKEY_LOCAL_MACHINE" if x["ruche"] == HKLM else "HKEY_CURRENT_USER"
    with winreg.CreateKey(HKCU, rf"Software\Microsoft\Windows\CurrentVersion\Applets\Regedit") as k:
        winreg.SetValueEx(k, "LastKey", 0, winreg.REG_SZ, rf"Ordinateur\{ruche}\{x['cle']}")
    os.startfile("regedit.exe")


def titre(lignes):
    hors = sum(a.categorie == PORTABLES for a in lignes)
    n = len(lignes) - hors
    return f"{n} logiciel{'s' * (n > 1)} installé{'s' * (n > 1)}{f' et {hors} juste en dossier' if hors else ''}, {taille(sum(a.taille for a in lignes))}"


def verifier():
    global _fiches
    with ThreadPoolExecutor(1) as a_cote:  # PowerShell met quelques secondes dans les deux cas
        lances = a_cote.submit(lancements.lire)
        fiches = {**installes(), **_du_store()}
        lances, _ = lances.result()
    connus = installes(tous=True)  # aussi ceux sans désinstallateur : Windows les connaît
    for x in (*fiches.values(), *connus.values()):
        _chez_steam(x)
    _fiches = {**fiches, **non_installes([*connus.values(), *fiches.values()], lances)}  # d'un seul coup : l'écran peut les lire pendant ce temps
    jeux, memoire, demarrage_ = _jeux_de_windows(), _en_memoire(), _au_demarrage()
    fin, lignes = time.monotonic() + MESURE_S, []
    for numero, x in _fiches.items():
        d = x["dossier"]
        a_lui = d and not _protege(d, [y for n, y in _fiches.items() if n != numero])
        pese = x.get("poids") or _taille_steam(x) or (_peser(d, fin) if a_lui else 0)
        octets = sum(m for c, m in memoire if a_lui and _dans(c, d))
        a = Appli(3, x["nom"], " · ".join(filter(None, (x["editeur"], x["version"] and f"version {x['version']}", _date(x["date"]) and f"installé le {_date(x['date'])}", "" if x["commande"].startswith("appx:") else d))), "Désinstaller", f"faire:desinstaller\t{numero}",
                  x["icone"] or icones.PAQUET + x["nom"], pese, categorie(x, jeux), octets if octets >= 20e6 else 0, bool(a_lui and any(_dans(c, d) for c in demarrage_)), x["date"], x["site"], d)
        if x.get("portable"):
            a = a._replace(detail=f"{a.detail}\nPas installé, juste un dossier : Windows n'a rien pour le désinstaller. Ce que tu as créé dedans partirait avec lui : mets-le d'abord ailleurs.", bouton="Supprimer…", lien=f"faire:forcer\t{numero}")
        lignes.append(a._replace(detail=f"{a.detail}\n{_gain(a)}" if a.detail else _gain(a)))
    lignes.sort(key=lambda a: (CATEGORIES.index(a.categorie), -a.taille, a.titre.lower()))
    fond = sum(a.demarre or a.memoire > 0 for a in lignes if a.categorie not in CONSEILS)
    return Resultat(titre(lignes), lignes, f"{fond} tourne{'nt' * (fond > 1)} en arrière-plan : les enlever rend ton PC plus léger. Les autres ne prennent que de la place.")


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
    if fiche["commande"].startswith("appx:"):
        paquet = fiche["commande"][5:]
        if not re.fullmatch(r"[\w.~-]+", paquet):
            raise OSError("nom de paquet inattendu")
        try:
            _powershell(f"Remove-AppxPackage -Package '{paquet}'", 300)
        except subprocess.SubprocessError as erreur:
            raise OSError("Windows a refusé") from erreur
        return
    programme, options = decouper(fiche["commande"])
    ctypes.windll.user32.AllowSetForegroundWindow(-1)  # sinon sa fenêtre peut s'ouvrir derrière Vigie, sans qu'on la voie
    x = droits._Lancement(taille=ctypes.sizeof(droits._Lancement), masque=0x40 | 0x100 | 0x400, fichier=programme, options=options, montrer=1)
    if not ctypes.WinDLL("shell32", use_last_error=True).ShellExecuteExW(ctypes.byref(x)):
        raise OSError(ctypes.get_last_error(), "le désinstallateur ne s'est pas ouvert")
    if x.processus:
        noyau = ctypes.WinDLL("kernel32")
        while _present(fiche) and noyau.WaitForSingleObject(x.processus, 500) == 0x102:  # 0x102 : il tourne encore
            pass
        noyau.CloseHandle(x.processus)


def _existe(ruche, chemin):
    try:
        winreg.CloseKey(winreg.OpenKey(ruche, chemin))
        return True
    except OSError:
        return False


def _present(fiche):
    if fiche.get("portable"):
        return os.path.isdir(fiche["dossier"])
    return _existe(fiche["ruche"], fiche["cle"])


def parti(numero):
    """Il n'est plus installé : sa carte n'a plus rien à faire dans la liste."""
    return numero in _fiches and not _present(_fiches[numero])


def _note_de_steam(fiche):
    """Le fichier que Steam tient sur ce jeu tant qu'il est installé, ou None."""
    m, d = re.search(r"steam://uninstall/(\d+)", fiche.get("commande", "")), Path(fiche.get("dossier") or "")
    note = d.parent.parent / f"appmanifest_{m[1]}.acf" if m and d.parent.name.lower() == "common" else None
    return note if note and note.is_file() else None


def _attendre_le_depart(fiche):
    """Jusqu'à ce qu'il ne soit plus là. Aucun désinstallateur ne dit où il en est : le dossier qui se vide le montre."""
    global abandon, part, restant
    abandon, part, restant = False, None, None
    note, dossier = _note_de_steam(fiche), fiche.get("dossier") or ""
    dossier = dossier if os.path.isdir(dossier) and not _protege(dossier, []) else ""
    patience = ATTENTE_S * (3 if "steam://" in fiche.get("commande", "") else 1)  # Steam attend qu'on confirme chez lui
    total = _peser(dossier, time.monotonic() + MESURE_S) if dossier else 0
    fin, debut = time.monotonic() + patience, None
    while _present(fiche):
        if note and not note.is_file():  # Steam l'a enlevé : certains jeux laissent quand même leur fiche Windows
            return True
        if total:
            vide = 1 - _peser(dossier, time.monotonic() + 1) / total
            if vide > (part or 0.01):  # ça avance : on lui laisse le temps
                debut = debut or (time.monotonic(), vide)
                part, fin = min(vide, 1.0), time.monotonic() + patience
                depuis, deja = time.monotonic() - debut[0], vide - debut[1]
                restant = depuis * (1 - part) / deja if deja > 0 else None
        if abandon or time.monotonic() > fin:
            return False
        time.sleep(1)
    return True


def duree(secondes):
    m, s = divmod(int(secondes), 60)
    return f"{m} min {s:02d} s" if m else f"{s} s"


def _dans(chemin, parent):
    chemin, parent = os.path.normcase(os.path.abspath(chemin)), os.path.normcase(os.path.abspath(parent))
    return chemin == parent or chemin.startswith(parent.rstrip("\\") + "\\")


def _protege(chemin, autres):
    """Un dossier de Windows ou partagé, ou qui contient un autre logiciel."""
    proteges = [x for x in (*dossiers_de_donnees(), *dossiers_de_raccourcis(), *dossiers_de_sauvegardes(), _env("USERPROFILE"), _env("WINDIR")) if x]
    if len(Path(chemin).parts) < 2 or any(_dans(p, chemin) for p in proteges) or _env("WINDIR") and _dans(chemin, _env("WINDIR")):
        return True
    return any(x["dossier"] and _dans(x["dossier"], chemin) for x in autres)


def _reserve(chemin):
    """Dans un dossier que seul un administrateur remplit."""
    return any(x and _dans(chemin, x) for x in (_env("ProgramW6432"), _env("ProgramFiles"), _env("ProgramFiles(x86)"), _env("PROGRAMDATA")))


def _effacable(chemin, autres):
    """Ni protégé, ni absent, ni raccourci de dossier."""
    try:
        s = os.lstat(chemin)
    except OSError:
        return False
    return not s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT and not _protege(chemin, autres)


def _enfants(dossier):
    try:
        with os.scandir(dossier) as contenu:
            return list(contenu)
    except OSError:
        return []


def _ressemble(fiche):
    """Son dossier porte son nom."""
    base, nom = cle(os.path.basename(fiche["dossier"])), cle(fiche["nom"])
    return _utile(base) and len(min(base, nom, key=len)) >= 4 and (base in nom or nom in base)


def _dossier_propre(fiche, autres):
    """Le dossier du logiciel, s'il n'est qu'à lui : alors tout ce qui mène dedans est à lui. "" sinon. Il peut ne plus exister."""
    d, editeur = fiche["dossier"], cle(fiche["editeur"])
    if not d or len(Path(d).parts) < 2 or _protege(d, autres):
        return ""
    base = cle(os.path.basename(d))
    # Sinon (« lghub » pour « Logitech G HUB ») : un nom ni partagé ni d'éditeur, noté par l'installateur ou juste sous Program Files.
    range_la = fiche.get("note") and len(Path(d).parts) >= 3 or any(os.path.normcase(os.path.dirname(d)) == os.path.normcase(x) for x in dossiers_de_donnees())
    # N'importe quel programme écrit les fiches HKCU : elles ne désignent pas à elles seules un dossier que seul un administrateur écrit.
    if fiche.get("ruche") == HKCU and _reserve(d):
        range_la = False
    return d if _ressemble(fiche) or range_la and base not in COMMUNS and base != editeur else ""


def _vise(texte, dossiers):
    """Ce texte du registre ou d'un fichier mène-t-il dans un de ces dossiers ?"""
    texte = os.path.expandvars(str(texte)).lower().replace("/", "\\")
    return any(re.search(re.escape(d) + r"""(?=[\\"',|\x00]|$)""", texte) for d in dossiers)


def _par_le_nom(fiche, autres, nom, editeur, sur, doute):
    """Dossiers, raccourcis et clés qui portent son nom."""
    voisins = {cle(x["nom"]) for x in autres}
    exes = {cle(x.rsplit(".", 1)[0]) for x in fiche.get("exes", ())} - COMMUNS

    def proche(autre):
        return autre not in voisins and _utile(autre) and (len(nom) >= 5 and nom in autre or len(autre) >= 5 and autre in exes)

    sauvegardes = dossiers_de_sauvegardes()
    for racine in (*dossiers_de_donnees(), *dossiers_de_raccourcis(), *sauvegardes):
        for x in _enfants(racine):
            dossier = x.is_dir()
            if not dossier and not x.name.lower().endswith(".lnk"):
                continue
            n = cle(x.name.removesuffix(".lnk"))
            if n == nom:
                (doute if racine in sauvegardes else sur).append(("dossier", x.path))
            elif proche(n):
                doute.append(("dossier", x.path))
            elif dossier and _utile(editeur) and n == editeur or dossier and n in ("mygames", "temp"):
                for y in _enfants(x.path):
                    if y.is_dir() and cle(y.name) == nom:
                        (doute if racine in sauvegardes else sur).append(("dossier", y.path))
                    elif y.is_dir() and proche(cle(y.name)):
                        doute.append(("dossier", y.path))
    for ruche, racine in LOGICIELS:
        for sous in _sous_cles(ruche, racine):
            if cle(sous) == nom:
                sur.append(("cle", ruche, rf"{racine}\{sous}"))
            elif proche(cle(sous)):
                doute.append(("cle", ruche, rf"{racine}\{sous}"))
            elif _utile(editeur) and cle(sous) == editeur:
                for x in _sous_cles(ruche, rf"{racine}\{sous}"):
                    if cle(x) == nom:
                        sur.append(("cle", ruche, rf"{racine}\{sous}\{x}"))
                    elif proche(cle(x)):
                        doute.append(("cle", ruche, rf"{racine}\{sous}\{x}"))


def _lire(ruche, chemin):
    try:
        return _valeurs(ruche, chemin)
    except OSError:
        return {}


def _references(dossiers, nom, trouves):
    """Tout ce que Windows a noté et qui mène dans son dossier, quel que soit son nom."""
    for ruche, chemin in LANCEMENTS:
        for valeur, contenu in _lire(ruche, chemin).items():
            if _vise(contenu, dossiers):
                trouves.append(("valeur", ruche, chemin, valeur))
    for ruche, chemin in NOTES:  # le chemin est dans le nom de la valeur
        for valeur in _lire(ruche, chemin):
            if _vise(valeur, dossiers):
                trouves.append(("valeur", ruche, chemin, valeur))
    for ruche, chemin in FICHES_DE_PROGRAMMES:
        for sous in _sous_cles(ruche, chemin):
            entier = rf"{chemin}\{sous}"
            if any(_vise(x, dossiers) for queue in ("", r"\shell\open\command") for x in _lire(ruche, entier + queue).values()):
                trouves.append(("cle", ruche, entier))
    for ruche, chemin in COMPOSANTS_COM:
        for sous in _sous_cles(ruche, chemin):
            if any(_vise(_lire(ruche, rf"{chemin}\{sous}\{x}").get("", ""), dossiers) for x in ("InprocServer32", "LocalServer32")):
                trouves.append(("cle", ruche, rf"{chemin}\{sous}"))
    # Types de fichiers et menus du clic droit : « * », « Directory » ou « txtfile » sont à Windows, on n'y enlève que sa commande.
    for ruche, chemin in CLASSES:
        for sous in _sous_cles(ruche, chemin):
            for parent in (rf"{chemin}\{sous}\shell", rf"{chemin}\{sous}\Background\shell"):
                for verbe in _sous_cles(ruche, parent):
                    if any(_vise(x, dossiers) for x in _lire(ruche, rf"{parent}\{verbe}\command").values()):
                        entier = cle(sous) == nom and not sous.startswith(".")
                        trouves.append(("cle", ruche, rf"{chemin}\{sous}" if entier else rf"{parent}\{verbe}"))
    for ruche, chemin in (SERVICES,):
        for sous in _sous_cles(ruche, chemin):
            image = str(_lire(ruche, rf"{chemin}\{sous}").get("ImagePath", "")).replace("\\??\\", "")
            if _vise(image, dossiers):
                trouves.append(("service", sous))
    ruche, chemin = PARE_FEU
    for valeur, contenu in _lire(ruche, chemin).items():
        if _vise(contenu, dossiers):
            trouves.append(("valeur", ruche, chemin, valeur))
    trouves += [("tache", x) for x, corps in _taches() if _vise(corps, dossiers)]
    for racine in dossiers_de_raccourcis():
        for f in Path(racine).rglob("*.lnk"):
            try:
                octets = f.read_bytes().lower()
            except OSError:
                continue
            if any(d.encode(code, "ignore") + fin in octets for d in dossiers for code, fin in (("mbcs", b"\\"), ("utf-16-le", "\\".encode("utf-16-le")))):
                trouves.append(("dossier", str(f)))


def _compresse(guid):
    """Le numéro d'un produit comme Windows Installer le range : chaque morceau retourné."""
    a, b, c, d, e = guid.strip("{}").split("-")
    return (a[::-1] + b[::-1] + c[::-1] + "".join(x[i : i + 2][::-1] for x in (d, e) for i in range(0, len(x), 2))).upper()


def _traces_msi(fiche):
    guid = fiche["cle"].rpartition("\\")[2]
    if not re.fullmatch(r"\{[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}\}", guid):
        return []
    court = _compresse(guid)
    chemins = [rf"{_MSI}\{sid}\Products\{court}" for sid in _sous_cles(HKLM, _MSI)] + [rf"SOFTWARE\Classes\Installer\Products\{court}"]
    return [("cle", HKLM, c) for c in chemins if _existe(HKLM, c)]


def _taches():
    """[(nom, fiche XML)] des tâches planifiées, hors celles de Windows."""
    try:
        r = subprocess.run(["schtasks", "/query", "/xml", "ONE"], capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return []
    texte = r.stdout.decode("oem", "replace")
    return [(n, c) for n, c in re.findall(r"<!-- (\\.*?) -->(.*?)</Task>", texte, re.S) if not n.startswith("\\Microsoft\\")]


_DOSSIER_DE_PARTIES = re.compile(r"(save|saves|savegames?|savedata|saved games|sauvegardes?|my games)$", re.I)
_PARTIE = re.compile(r".*\.(sav|save|savegame|sl2|ess|fos|rpgsave|rvdata2|srm)$|(save|savegame|savedata)[ _.-]?\d*\.(dat|json|bin|xml)$", re.I)


def sauvegarde(reste, limite=100_000):
    """Ce dossier ou ce fichier contient-il des parties de jeu ? Regarde les noms, sur `limite` éléments au plus ; None : il y en a plus, on ne sait pas."""
    if reste[0] != "dossier":
        return False
    chemin = reste[1]
    if _DOSSIER_DE_PARTIES.match(os.path.basename(chemin)) or _PARTIE.match(os.path.basename(chemin)):
        return True
    if any(_dans(chemin, x) for x in dossiers_de_sauvegardes()[1:2]):  # « Saved Games » de Windows
        return True
    for _, dossiers, fichiers in os.walk(chemin):
        if any(map(_DOSSIER_DE_PARTIES.match, dossiers)) or any(map(_PARTIE.match, fichiers)):
            return True
        limite -= len(dossiers) + len(fichiers)
        if limite < 0:
            return None
    return False


def restes(fiche, autres):
    """(sûrs, à vérifier), faits de (« dossier », chemin) (fichier compris), (« cle », ruche, chemin), (« valeur », ruche, chemin, nom),
    (« service », nom) et (« tache », nom). `autres` : les logiciels qui restent."""
    if fiche["commande"].startswith("appx:"):  # Windows enlève tout lui-même : seules ses données peuvent rester
        donnees = os.path.join(_env("LOCALAPPDATA"), "Packages", fiche["famille"])
        liste = [("dossier", donnees)] if not _present(fiche) and os.path.isdir(donnees) else []
        return _sans_les_parties(liste, [])
    nom, editeur = cle(fiche["nom"]), cle(fiche["editeur"])
    if any(cle(x["nom"]) == nom for x in autres):  # une autre version du même logiciel est là : ses dossiers sont aussi les siens
        nom = ""
    sur, doute = [], []
    propre = _dossier_propre(fiche, autres) if _utile(nom) else ""
    if propre:
        sur.append(("dossier", propre))
    elif _utile(nom) and fiche["dossier"] and cle(os.path.basename(fiche["dossier"])) not in COMMUNS:
        doute.append(("dossier", fiche["dossier"]))
    if _utile(nom):
        _par_le_nom(fiche, autres, nom, editeur, sur, doute)
    sur = [x for x in sur if x[0] != "dossier" or _effacable(x[1], autres)]
    exes = {x.lower() for x in fiche.get("exes", ())}
    sur += [("dossier", x.path) for x in _enfants(os.path.join(_env("LOCALAPPDATA"), "CrashDumps")) if x.name.lower().rsplit(".", 2)[0] in exes]
    dossiers = [os.path.normpath(x[1]).lower() for x in sur if x[0] == "dossier" and not x[1].lower().endswith((".lnk", ".dmp"))]
    if propre:
        dossiers.append(os.path.normpath(propre).lower())
    if dossiers:
        _references(sorted(set(dossiers)), nom, sur)
    sur += _traces_msi(fiche)
    if not fiche.get("portable") and _present(fiche):
        sur.append(("cle", fiche["ruche"], fiche["cle"]))

    vus, listes = set(), ([], [])
    for liste, trouves in zip(listes, (sur, doute)):
        for x in trouves:
            unique = tuple(str(y).lower() for y in x)
            if unique not in vus and (x[0] != "dossier" or _effacable(x[1], autres)):
                vus.add(unique)
                liste.append(x)
    return _sans_les_parties(*listes)


def _sans_les_parties(sur, doute):
    """Ce qui a des parties de jeu, ou trop de fichiers pour le savoir, n'est jamais coché d'avance."""
    parties = [x for x in sur if sauvegarde(x) is not False]
    return [x for x in sur if x not in parties], parties + doute


class _Operation(ctypes.Structure):  # SHFILEOPSTRUCTW
    _fields_ = [("fenetre", wintypes.HWND), ("action", wintypes.UINT), ("de", ctypes.c_void_p), ("vers", ctypes.c_void_p), ("options", ctypes.c_ushort), ("annule", wintypes.BOOL), ("noms", ctypes.c_void_p), ("titre", wintypes.LPCWSTR)]


def _desepingler(raccourci):
    """Retire ce raccourci de la barre des tâches et du menu Démarrer, par la voie que Windows donne aux désinstallateurs.

    Effacer le fichier seul laisse l'icône, devenue morte.
    """
    ole, shell = ctypes.WinDLL("ole32"), ctypes.WinDLL("shell32")

    def guid(texte):
        octets = (ctypes.c_ubyte * 16)()
        ole.CLSIDFromString(ctypes.c_wchar_p(texte), octets)
        return octets

    ici = ole.CoInitialize(None) >= 0
    try:
        element, liste = ctypes.c_void_p(), ctypes.c_void_p()
        if shell.SHCreateItemFromParsingName(ctypes.c_wchar_p(os.path.abspath(raccourci)), None, guid("{43826D1E-E718-42EE-BC55-A1E261C37BFE}"), ctypes.byref(element)) < 0:
            return False
        try:
            if ole.CoCreateInstance(guid("{A2A9545D-A0C2-42B4-9708-A0B2BADD77C8}"), None, 1, guid("{4CD19ADA-25A5-4A32-B3B7-347BEE5BE36B}"), ctypes.byref(liste)) < 0:
                return False
            try:
                return _methode(liste, 3, ctypes.c_void_p)(liste, element) >= 0  # RemoveFromList
            finally:
                _methode(liste, 2)(liste)
        finally:
            _methode(element, 2)(element)
    finally:
        if ici:
            ole.CoUninitialize()


def _methode(objet, rang, *arguments):
    table = ctypes.cast(objet, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *arguments)(table[rang])


def _corbeille(chemin):
    liste = ctypes.create_unicode_buffer(os.path.abspath(chemin) + "\0")  # la liste finit par deux zéros
    # Mettre à la corbeille sans fenêtre ; 0x4000 : Windows demande quand même avant d'effacer pour de bon ce qui n'y tient pas.
    x = _Operation(action=3, de=ctypes.addressof(liste), options=0x40 | 0x10 | 0x4 | 0x400 | 0x4000)
    ctypes.windll.shell32.SHFileOperationW(ctypes.byref(x))


def _sauver(ruche, chemin, faites=None):
    if faites is not None:
        if (ruche, chemin) in faites:  # le pare-feu : une copie suffit pour toutes ses règles
            return
        faites.add((ruche, chemin))
    SAUVEGARDES.mkdir(parents=True, exist_ok=True)
    fichier = SAUVEGARDES / f"{time.strftime('%Y%m%d-%H%M%S')}-{re.sub(r'[^0-9A-Za-z]+', '_', chemin)[-80:]}.reg"
    subprocess.run(["reg", "export", rf"{RUCHES[ruche]}\{chemin}", str(fichier), "/y"], check=True, capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)


def _supprimer_cle(ruche, chemin):
    for sous in _sous_cles(ruche, chemin):
        _supprimer_cle(ruche, rf"{chemin}\{sous}")
    winreg.DeleteKey(ruche, chemin)


def _programmes_de(fiche):
    """Les noms de ses .exe, à relever avant qu'ils disparaissent : Windows range des traces sous ces noms."""
    d = fiche["dossier"]
    if not d or _protege(d, []):
        return []
    return sorted({x.name for x in (*Path(d).glob("*.exe"), *Path(d).glob("*/*.exe"))} - {"uninstall.exe", "unins000.exe", "uninst.exe", "update.exe", "setup.exe"})[:40]


def _arreter(dossiers):
    """Ferme les programmes qui tournent depuis ces dossiers : sans ça, leurs fichiers restent bloqués."""
    noyau = ctypes.WinDLL("kernel32")
    for _, poignee, chemin in _processus():
        if any(_dans(chemin, d) for d in dossiers):
            noyau.TerminateProcess(poignee, 1)
            noyau.WaitForSingleObject(poignee, 3000)


def _commande(*mots):
    subprocess.run(mots, check=True, capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)


def _vide(reste):
    """Le dossier ou la clé de l'éditeur, s'il ne contient plus rien."""
    if reste[0] == "dossier":
        parent = os.path.dirname(reste[1])
        if not _protege(parent, []) and os.path.isdir(parent) and not _enfants(parent):
            os.rmdir(parent)
    elif reste[0] == "cle":
        ruche, parent = reste[1], reste[2].rpartition("\\")[0]
        if any(parent.startswith(d + "\\") and r == ruche and parent.rpartition("\\")[0] == d for r, d in LOGICIELS):
            with winreg.OpenKey(ruche, parent) as k:
                vide = winreg.QueryInfoKey(k)[:2] == (0, 0)
            if vide:
                winreg.DeleteKey(ruche, parent)


def effacer(liste):
    """Renvoie ceux qui sont restés, faute de droits le plus souvent."""
    gardes, faites = [], set()
    dossiers = [x[1] for x in liste if x[0] == "dossier" and os.path.isdir(x[1])]
    if dossiers:
        _arreter(dossiers)
    ordre = {"service": 0, "tache": 1, "valeur": 2, "cle": 3, "dossier": 4}
    for reste in sorted(liste, key=lambda x: ordre[x[0]]):
        genre = reste[0]
        try:
            if genre == "dossier":
                if os.path.lexists(reste[1]):
                    for raccourci in [reste[1]] if reste[1].lower().endswith(".lnk") else map(str, Path(reste[1]).rglob("*.lnk")):
                        _desepingler(raccourci)
                    _corbeille(reste[1])
                    if os.path.lexists(reste[1]):
                        gardes.append(reste)
                        continue
            elif genre == "cle":
                if _existe(*reste[1:]):  # une autre clé effacée la contenait peut-être
                    _sauver(*reste[1:])
                    _supprimer_cle(*reste[1:])
            elif genre == "service":
                _sauver(SERVICES[0], rf"{SERVICES[1]}\{reste[1]}")
                subprocess.run(["sc", "stop", reste[1]], capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
                _commande("sc", "delete", reste[1])
            elif genre == "tache":
                _commande("schtasks", "/delete", "/tn", reste[1], "/f")
            else:
                _, ruche, chemin, valeur = reste
                _sauver(ruche, chemin, faites)
                with winreg.OpenKey(ruche, chemin, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, valeur)
        except (OSError, subprocess.SubprocessError):
            gardes.append(reste)
            continue
        try:
            _vide(reste)
        except OSError:
            pass
    _noter([f"{'gardé ' if x in gardes else 'effacé'} {en_clair(x)}" for x in liste])
    return gardes


def _noter(lignes):
    try:
        SAUVEGARDES.parent.mkdir(parents=True, exist_ok=True)
        with open(SAUVEGARDES.parent / "desinstallation.log", "a", encoding="utf-8") as f:
            f.writelines(f"{time.strftime('%d/%m/%Y %H:%M:%S')} {x}\n" for x in lignes)
    except OSError:
        pass  # le journal ne doit jamais arrêter un nettoyage


def _au_redemarrage(chemin):
    """Ce qu'un programme garde ouvert : Windows l'effacera au prochain démarrage, avant que quiconque s'en serve. Demande l'administrateur.

    Seulement là où un administrateur écrit : ailleurs, un raccourci de dossier glissé avant le redémarrage ferait effacer autre chose.
    """
    if not _reserve(chemin) or not _effacable(chemin, []):
        return
    tout, reste = [chemin], [chemin]
    while reste:
        for e in _enfants(reste.pop()):
            tout.append(e.path)
            if e.is_dir(follow_symlinks=False) and not e.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                reste.append(e.path)  # un raccourci de dossier s'efface, sans toucher à ce qu'il vise
    for x in reversed(tout):  # le contenu avant son dossier
        ctypes.windll.kernel32.MoveFileExW(x, None, 4)


def prevu_au_redemarrage(chemin):
    attente = _lire(HKLM, _EN_ATTENTE).get("PendingFileRenameOperations") or []
    return any(x.lower().endswith(chemin.lower()) for x in attente)


def numeroter(reste):
    """Le nom court d'un reste, pour désigner ceux qui sont cochés."""
    return hashlib.sha1(json.dumps(reste).lower().encode()).hexdigest()[:12]


def en_clair(reste):
    if reste[0] == "dossier":
        return reste[1]
    if reste[0] in ("service", "tache"):
        return f"{'service' if reste[0] == 'service' else 'tâche planifiée'} {reste[1]}"
    return rf"registre {RUCHES[reste[1]]}\{reste[2]}" + (f" : {reste[3]}" if reste[0] == "valeur" else "")


SEPARE = "\x1f"  # entre les numéros de plusieurs logiciels : aucune clé de registre n'en contient


def _autres(numeros):
    hors = {n: x for n, x in _fiches.items() if x.get("portable")}
    return [x for n, x in {**installes(tous=True), **hors}.items() if n not in numeros]


def _tous(fiches, autres):
    """(sûrs, à vérifier) de plusieurs logiciels, sans rien compter deux fois."""
    vus, listes = set(), ([], [])
    for fiche in fiches:
        for liste, trouves in zip(listes, restes(fiche, autres)):
            for x in trouves:
                if numeroter(x) not in vus:
                    vus.add(numeroter(x))
                    liste.append(x)
    return listes


def chercher(numero):
    """(sûrs, à vérifier) du logiciel, ou de plusieurs séparés par SEPARE, tels qu'ils sont maintenant."""
    numeros = numero.split(SEPARE)
    _trouves[numero] = _tous([_fiches[n] for n in numeros], _autres(numeros))
    return _trouves[numero]


def trouves(numero):
    return _trouves.get(numero, ([], []))


def reunir(numeros):
    """Les restes déjà cherchés de plusieurs logiciels, en une seule liste à cocher. Renvoie son numéro."""
    numero, vus, listes = SEPARE.join(numeros), set(), ([], [])
    for n in numeros:
        for liste, restants in zip(listes, trouves(n)):
            for x in restants:
                if numeroter(x) not in vus:
                    vus.add(numeroter(x))
                    liste.append(x)
    _trouves[numero] = listes
    return numero


def noms(numero):
    return ", ".join(_fiches[n]["nom"] for n in numero.split(SEPARE))


def _choisis(fiches, numeros, voulus):
    """La recherche refaite, réduite à ce qui est coché."""
    return [x for liste in _tous(fiches, _autres(numeros)) for x in liste if numeroter(x) in voulus]


def _emballer(numeros, voulus):
    """Compressé : une ligne de commande a une longueur limite."""
    mot = {"numeros": numeros, "voulus": sorted(voulus), "fiches": [_fiches[n] for n in numeros]}
    return base64.urlsafe_b64encode(zlib.compress(json.dumps(mot).encode())).decode()


def _en_administrateur(numeros, voulus):
    """Relance l'effacement avec l'accord de Windows, demandé une fois. La copie refait elle-même la recherche à partir des fiches, et n'efface que ce qu'elle y retrouve."""
    processus, _ = droits.lancer_en_administrateur(*droits._programme(f"--effacer-restes {_emballer(numeros, voulus)}", __file__))
    if processus:
        ctypes.WinDLL("kernel32").WaitForSingleObject(ctypes.c_void_p(processus), 600_000)


def servir(mot):
    """La copie lancée en administrateur."""
    x = json.loads(zlib.decompress(base64.urlsafe_b64decode(mot)))
    if any((f["ruche"], f["cle"].rpartition("\\")[0]) not in INSTALLES for f in x["fiches"]):  # les seules clés prises telles quelles
        return 1
    gardes = effacer(_choisis(x["fiches"], x["numeros"], set(x["voulus"])))
    for reste in gardes:
        if reste[0] == "dossier":
            _au_redemarrage(reste[1])
    return len(gardes)


def _bilan(numero):
    sur, doute = chercher(numero)
    n = len(sur) + len(doute)
    if not n:
        return True, f"{noms(numero)} est désinstallé, sans rien laisser."
    return None, f"{noms(numero)} est désinstallé, mais il reste {n} élément{'s' * (n > 1)} à toi de choisir.", ("Voir les restes", f"voir:{numero}")


def _consigne(fiche):
    """Ce qu'on a à faire pendant que ça désinstalle : il n'y a pas toujours de fenêtre."""
    if fiche["commande"].startswith("appx:"):
        return "Windows le retire, sans ouvrir de fenêtre. Rien à faire."
    if "steam://" in fiche["commande"]:
        return "Clique « Désinstaller » dans la fenêtre de Steam. Rien à l'écran ? Ouvre Steam dans la barre des tâches."
    return "S'il ouvre une fenêtre, suis-la (regarde aussi la barre des tâches). Sinon il travaille sans rien montrer."


def agir(demande):
    """« desinstaller » ou « forcer », tabulation, numéro du logiciel ; ou « effacer », numéro et les restes cochés, séparés par des virgules.

    Renvoie (réussi, phrase, bouton suivant).
    """
    global etape
    action, numero, *suite = demande.split("\t")
    numeros = numero.split(SEPARE)
    if not all(n in _fiches for n in numeros):
        return False, "Relance la vérification, puis réessaie."
    fiche = _fiches[numeros[0]]
    if action == "forcer":
        for n in numeros:
            _fiches[n].setdefault("exes", _programmes_de(_fiches[n]))
        etape = "Recherche des traces…"
        sur, doute = chercher(numero)
        return None, f"{len(sur) + len(doute)} traces trouvées.", ("Voir les traces", f"voir:{numero}")
    if action == "desinstaller":
        if _present(fiche):
            fiche["exes"] = _programmes_de(fiche)
            etape = _consigne(fiche)
            try:
                _lancer(fiche)
            except OSError as erreur:
                if erreur.errno == 1223:
                    return False, "Tu as annulé la désinstallation."
                return False, "Son désinstallateur ne s'ouvre pas : il est peut-être abîmé.", ("Supprimer de force", f"faire:forcer\t{numero}")
            if not _attendre_le_depart(fiche):
                if abandon:
                    return False, "Tu as arrêté d'attendre, et il est toujours installé.", ("Réessayer", f"faire:desinstaller\t{numero}")
                return False, "Toujours installé : la désinstallation n'a pas été confirmée, ou elle n'est pas finie.", ("Réessayer", f"faire:desinstaller\t{numero}")
        if suite:  # plusieurs à la suite : une seule recherche, à la fin, pour tous
            return True, f"{noms(numero)} est désinstallé. Je chercherai les restes de tous à la fin.", ("", "plus_tard")
        etape = "Désinstallé. Recherche des restes…"
        return _bilan(numero)
    voulus = set(suite[0].split(","))
    gardes = effacer(_choisis([_fiches[n] for n in numeros], numeros, voulus))
    inscrits = [n for n in numeros if not _fiches[n].get("portable")]  # la copie administrateur n'obéit qu'aux fiches de Windows
    if gardes and inscrits:
        _en_administrateur(inscrits, voulus)
    encore = [x for liste in chercher(numero) for x in liste if numeroter(x) in voulus]
    if encore and all(x[0] == "dossier" and prevu_au_redemarrage(x[1]) for x in encore):
        return True, f"Effacé. {len(encore)} dossier{'s' * (len(encore) > 1)} encore utilisé{'s' * (len(encore) > 1)} partira au redémarrage du PC."
    if encore:
        return False, f"Il en reste {len(encore)}. Ferme ce qui s'en sert, ou redémarre le PC, puis réessaie."
    n = sum(map(len, trouves(numero)))
    return True, f"Effacé. Nouvelle recherche : {f'il reste {n} élément{chr(115) * (n > 1)} non coché{chr(115) * (n > 1)}.' if n else 'plus aucune trace.'}"


if __name__ == "__main__" and "--effacer-restes" in sys.argv:
    sys.exit(servir(sys.argv[sys.argv.index("--effacer-restes") + 1]))
