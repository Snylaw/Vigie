"""Les réglages d'image des jeux installés, lus dans leurs propres fichiers, et les jeux que des images ajoutées aideraient.

Rien ne s'écrit ici : c'est le travail d'optimiser_jeux.py, et seulement pour les jeux dont `genre` est connu.
"""

import glob
import os
import re
import time
import winreg
from collections import namedtuple
from datetime import datetime, timedelta
from pathlib import Path

from performances import FIL, PLAFOND, PROCESSEUR
from programmes import nom_lisible
from services import jeux_connus

RECENT_J = 60  # un jeu absent des listes de Steam, Epic et Riot est encore là si ses réglages ont bougé depuis
PARTIES_J = 30
MARGE_PC = 75  # carte graphique : au-delà, il ne lui reste pas de quoi ajouter des images

# 0 : rien à en dire. `genre` : la forme de ses réglages, si Vigie sait les changer ; `ou` : ce qu'on trouve en minuscules dans le chemin de son programme ;
# `plafond` : la limite d'images que le jeu a et que Vigie ne sait pas lever.
Jeu = namedtuple("Jeu", "nom largeur hauteur vsync limite genre fichier ou plafond", defaults=[0, 0, False, 0, "", "", "", 0])


def _texte(chemin):
    try:
        with open(chemin, encoding="utf-8-sig", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _registre(cle):
    """{nom: valeur} d'une clé de l'utilisateur, {} si elle n'existe pas."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, cle) as c:
            return dict(winreg.EnumValue(c, i)[:2] for i in range(winreg.QueryInfoKey(c)[1]))
    except OSError:
        return {}


def _dernier(*motifs):
    """Le fichier modifié en dernier parmi ceux que désignent ces motifs, ou None."""
    trouves = [x for motif in motifs for x in glob.glob(os.path.expandvars(str(motif)))]
    return max(trouves, key=os.path.getmtime, default=None)


# ---------------------------------------------------------------- jeux installés

RIOT = {"valorant.live": "VALORANT", "league_of_legends.live": "League of Legends"}


def steam():
    return _registre(r"Software\Valve\Steam").get("SteamPath") or "?"


def installes():
    """[(nom, dossier)] des jeux installés par Steam, Epic et Riot."""
    trouves = []

    def ajouter(texte, nom, dossier, sous=""):
        n, d = re.search(nom, texte), re.search(dossier, texte)
        if n and d:
            trouves.append((n[1], Path(sous, d[1].replace("\\\\", "\\"))))

    for racine in re.findall(r'"path"\s+"([^"]+)"', _texte(Path(steam(), "steamapps/libraryfolders.vdf"))):
        for fiche in Path(racine.replace("\\\\", "\\"), "steamapps").glob("appmanifest_*.acf"):
            ajouter(_texte(fiche), r'"name"\s+"([^"]+)"', r'"installdir"\s+"([^"]+)"', fiche.parent / "common")
    donnees = Path(os.environ.get("ProgramData") or "?")
    for fiche in donnees.glob("Epic/EpicGamesLauncher/Data/Manifests/*.item"):
        ajouter(_texte(fiche), r'"DisplayName"\s*:\s*"([^"]+)"', r'"InstallLocation"\s*:\s*"([^"]+)"')
    for cle, nom in RIOT.items():
        for fiche in donnees.glob(f"Riot Games/Metadata/{cle}/*.yaml"):
            ajouter(f"{nom}\n{_texte(fiche)}", r"^(.+)", r'product_install_full_path: "?([^"\r\n]+)')
    return trouves


def programme_de(nom, tous):
    """Chemin du programme qui s'affiche sous ce nom, ou le nom du fichier le plus probable."""
    for _, dossier in sorted(tous, key=lambda x: x[0].casefold() != nom.casefold()):
        for exe in (*dossier.glob("*.exe"), *dossier.glob("*/Binaries/Win64/*.exe")):
            if nom_lisible(str(exe)).casefold() == nom.casefold():
                return str(exe)
    return f"{nom}.exe"


# ---------------------------------------------------------------- leurs réglages


def _cles(texte):
    """{clé en minuscules: valeur} d'un fichier de lignes « clé=valeur » ou « clé:valeur »."""
    return {k.lower(): v.strip() for k, v in re.findall(r"(?m)^\s*(\w+)[=:]([^\r\n]*)", texte)}


def _ailleurs(tous):
    """Les jeux Unreal que Windows connaît sans passer par Steam, Epic ou Riot."""
    connus = [str(dossier).lower() for _, dossier in tous]
    for chemin in jeux_connus():
        if "\\binaries\\win" in chemin and not any(chemin.startswith(d) for d in connus) and os.path.exists(chemin):
            yield nom_lisible(chemin), Path(chemin).parents[3]


def _unreal(nom, dossier):
    for binaires in (*dossier.glob("*/Binaries/Win*"), *dossier.glob("*/*/Binaries/Win*")):
        if binaires.parts[-3] == "Engine":  # celui de tous les jeux Unreal
            continue
        siens = Path(os.environ.get("LOCALAPPDATA") or "?")
        # Certains jeux rangent les leurs à leur nom ; VALORANT, dans un dossier par compte.
        projets = [siens / x / "Saved/Config" for x in ([nom] if nom == "VALORANT" else [binaires.parts[-3], nom])]
        fichier = _dernier(*(p / x / "GameUserSettings.ini" for p in projets for x in ("*", "*/*")))
        if fichier:
            texte = _texte(fichier)
            r = _cles(texte)
            # Sans bordure ou en fenêtre, le jeu prend la taille du bureau : seul le vrai plein écran utilise celle du fichier.
            taille = (int(r.get("resolutionsizex", 0)), int(r.get("resolutionsizey", 0))) if r.get("fullscreenmode") == "0" else (0, 0)
            limite = round(float(r.get("frameratelimit") or 0))
            limite, plafond = (0, limite) if "fpslimitmode" in r else (limite, 0)  # celle de Dead by Daylight ne monte pas plus haut
            genre = "unreal" if "[ScalabilityGroups]" in texte and nom != "VALORANT" else ""  # le sien suit le compte, sous l'œil de son anti-triche
            return Jeu(nom, *taille, r.get("busevsync", "").lower() == "true", limite, genre, fichier, f"{binaires.parent.parent}\\".lower(), plafond)


_VSYNC = re.compile(r'"\w*v_?sync\w*"\s*:\s*(true|false|\d)', re.I)


def _unity(nom, dossier):
    for fiche in dossier.glob("*_Data/app.info"):
        societe, produit = [*_texte(fiche).splitlines(), "", ""][:2]
        r = {re.sub(r"_h\d+$", "", k): v for k, v in _registre(rf"Software\{societe}\{produit}").items()} if societe and produit else {}
        largeur, hauteur, native = (r.get(f"Screenmanager Resolution {x}", 0) for x in ("Width", "Height", "Use Native"))
        choix, fichier = [v for k, v in r.items() if re.search(r"v_?sync", k, re.I) and isinstance(v, int)], ""
        # Beaucoup gardent plutôt leurs réglages en texte dans leur dossier : le plus récent qui en parle.
        siens = Path(os.environ.get("USERPROFILE") or "?", "AppData/LocalLow", societe, produit)
        textes = [x for x in (*siens.glob("*"), *siens.glob("*/*")) if x.suffix in (".json", ".dat", ".cfg", ".ini", ".txt") and x.stat().st_size < 100_000]
        for x in sorted(textes, key=lambda x: -x.stat().st_mtime)[:20]:
            if m := _VSYNC.search(_texte(x)):
                choix, fichier = [m[1].lower() not in ("false", "0")], str(x)
                break
        genre = "robrun" if nom == "ROB RUN" and fichier else ""  # chaque jeu Unity a les siens
        return Jeu(nom, *((0, 0) if native else (largeur, hauteur)), any(choix), genre=genre, fichier=fichier, ou=f"{dossier}\\".lower())


def _riot(nom, dossier):
    r = _cles(_texte(dossier / "Config/game.cfg")) if nom == "League of Legends" else {}
    if r:
        taille = (int(r.get("width", 0)), int(r.get("height", 0))) if r.get("windowmode") == "0" else (0, 0)
        return Jeu(nom, *taille, r.get("waitforverticalsync") == "1")


def _source(nom, texte):
    """Moteur Source : Apex Legends, Counter-Strike 2, Deadlock."""
    r = dict(re.findall(r'"setting\.(\w+)"\s+"([^"]*)"', texte))
    taille = (int(r.get("defaultres", 0)), int(r.get("defaultresheight", 0))) if r.get("fullscreen") == "1" else (0, 0)
    return Jeu(nom, *taille, r.get("mat_vsync_mode", r.get("mat_vsync", "0")) != "0")


def _roblox(nom, texte):
    limite = re.search(r'name="FramerateCap">(-?\d+)<', texte)
    return Jeu(nom, limite={-1: 60}.get(int(limite[1]), int(limite[1])) if limite else 0)  # -1 : « Par défaut (60 FPS) »


def _minecraft(nom, texte):
    r = _cles(texte)
    limite = int(r.get("maxfps", 0))
    return Jeu(nom, vsync=r.get("enablevsync") == "true", limite=limite if limite < 260 else 0)  # 260 : sans limite


def _gta(nom, texte):
    r = dict(re.findall(r'<(\w+) value="([^"]*)"', texte))
    taille = (int(r["ScreenWidth"]), int(r["ScreenHeight"])) if r.get("Windowed") == "0" else (0, 0)
    return Jeu(nom, *taille, r.get("VSync", "0") != "0")


def _documents():
    return _registre(r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders").get("Personal") or r"%USERPROFILE%\Documents"


# Leurs réglages ont une adresse connue d'avance : (nom, lecture, genre, morceau du chemin de leur programme, où chercher).
def _a_part():
    source = rf"{steam()}\userdata\*"
    instances = r"%APPDATA%\ModrinthApp\profiles\*", r"%USERPROFILE%\curseforge\minecraft\Instances\*", *(rf"%APPDATA%\PrismLauncher\instances\*\{x}" for x in ("minecraft", ".minecraft"))
    return (
        ("Apex Legends", _source, "apex", "\\r5apex", r"%USERPROFILE%\Saved Games\Respawn\Apex\local\videoconfig.txt"),
        ("Counter-Strike 2", _source, "cs2", "\\cs2.exe", rf"{source}\730\local\cfg\cs2_video.txt"),
        ("Deadlock", _source, "deadlock", "\\deadlock.exe", rf"{source}\1422450\local\cfg\video.txt"),
        ("Roblox", _roblox, "roblox", "\\robloxplayer", r"%LOCALAPPDATA%\Roblox\GlobalBasicSettings_[0-9][0-9].xml", r"%LOCALAPPDATA%\Packages\ROBLOX*\LocalState\GlobalBasicSettings_[0-9][0-9].xml"),
        ("Minecraft (Java)", _minecraft, "minecraft", "\\javaw.exe", r"%APPDATA%\.minecraft\options.txt", *(rf"{x}\options.txt" for x in instances)),
        ("GTA V", _gta, "gta", "\\gta5", rf"{_documents()}\Rockstar Games\GTA*\settings.xml"),
        ("FiveM", _gta, "gta", "\\fivem", r"%APPDATA%\CitizenFX\gta5_settings.xml"),
    )


def lire():
    """([Jeu] dont on a pu lire les réglages, ce que rend installes())."""
    tous, lus = installes(), []
    demandes = [(lecture, (nom, dossier), {}) for nom, dossier in tous for lecture in (_unreal, _unity, _riot)]
    demandes += [(_unreal, x, {}) for x in _ailleurs(tous)]
    noms = {nom for nom, _ in tous}
    for nom, lecture, genre, ou, *motifs in _a_part():
        fichier = _dernier(*motifs)
        if fichier and (nom in noms or recent(fichier)):
            demandes.append((lecture, (_instance(fichier) or nom, _texte(fichier)), {"genre": genre, "fichier": fichier, "ou": ou}))
    for lecture, demande, suite in demandes:
        try:
            jeu = lecture(*demande)
        except (OSError, ValueError, TypeError, KeyError):
            continue  # fichier d'une autre forme : ne rien en dire
        if jeu and not (jeu.fichier and any(x.fichier == jeu.fichier for x in lus)):
            lus.append(jeu._replace(**suite))
    return lus, tous


def recent(fichier):
    return time.time() - os.path.getmtime(fichier) < RECENT_J * 86400


def _instance(fichier):
    """« Minecraft (Mon modpack) » : chaque instance d'un lanceur a ses propres réglages ; "" pour les autres jeux."""
    *_, avant, dossier, _ = Path(fichier).parts
    if "\\profiles\\" in fichier or "\\Instances\\" in fichier:
        return f"Minecraft ({dossier})"
    return f"Minecraft ({avant})" if "\\instances\\" in fichier else ""


# ---------------------------------------------------------------- images ajoutées

# Chaque image ajoutée retarde un peu l'affichage : à ne pas conseiller là où l'on joue contre les autres.
COMPETITION = re.compile(r"valorant|counter.?strike|league of legends|teamfight|apex|fortnite|overwatch|rocket league|rainbow six|call of duty|warzone|pubg|rivals|deadlock|the finals|dota|battlefield|z1 battle|dead by daylight|arc raiders|tarkov|hunt.? showdown|rust$|osu!", re.I)


def freines(parties, hz, maintenant=None):
    """Noms des jeux où la carte graphique avait de la marge à la dernière partie du mois : le processeur les freinait, ou ils tenaient leur propre limite. `hz` : de l'écran principal."""
    depuis = f"{(maintenant or datetime.now()) - timedelta(days=PARTIES_J):%Y-%m-%d}"
    siennes = {}
    for p in parties:
        if p["début"] >= depuis and not COMPETITION.search(p["jeu"]):
            siennes.setdefault(p["jeu"], []).append(p)
    trouves = []
    for nom, liste in siennes.items():
        images = next((int(p["images/s"]) for p in reversed(liste) if p["images/s"]), None)
        limite = liste[-1]["limite"]
        # Sous 45 images par seconde, les images ajoutées se voient ; près du maximum de l'écran, elles ne servent à rien.
        # Un jeu qui tient sa limite est déjà régulier : il n'y gagne que si l'écran peut montrer le double.
        utile = images is None or 45 <= images <= hz * (0.5 if limite == PLAFOND else 0.9)
        if utile and limite in (FIL, PROCESSEUR, PLAFOND) and int(liste[-1]["carte graphique (%)"] or 100) <= MARGE_PC:
            trouves.append(nom)
    return trouves
