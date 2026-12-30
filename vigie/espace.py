"""La place qui reste sur les disques, et ce qui la prend. Seul le ménage efface, après confirmation (menage.py).

L'analyse lit des centaines de milliers de fichiers : elle tourne dans un programme à part
(python espace.py <fichier>), pour ne gêner ni les mesures du réseau ni la mémoire de l'outil.
"""

import ctypes
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import winreg
from collections import Counter, deque, namedtuple
from ctypes import wintypes

import menage
from acces import annonce
from pilotes import DEBUT, Resultat, executer

GRAVE, A_VOIR, BIEN, NEUTRE = range(4)  # mêmes rangs que dans pilotes : la page est commune
GO = 2**30
FILS = 8
LIMITE_S = 90  # par disque
NETTOYAGE = "ms-settings:storagesense"
APPLIS = "ms-settings:appsfeatures"

Disque = namedtuple("Disque", "lettre nom libre taille")
Ligne = namedtuple("Ligne", "etat titre detail bouton lien", defaults=["", "", ""])  # `etat` None : intertitre

# Dossiers qui ne font que ranger : c'est leur contenu, élément par élément, qui parle.
RANGEMENTS = {
    "program files", "program files (x86)", "programs", "users", "appdata", "local", "locallow", "roaming", "steam", "steamlibrary", "steamapps", "common", "games", "jeux", "mes jeux",
    "epic games", "riot games", "rockstar games", "battle.net", "ea games", "ubisoft", "ubisoft game launcher", "gog galaxy", "xboxgames",
}
VRACS = {"downloads", "téléchargements"}  # jamais découpés, où qu'ils soient
CACHES = {r"local\nvidia": "carte", r"locallow\nvidia": "carte", r"local\amd": "carte", r"locallow\intel": "carte", r"local\npm-cache": "npm"}  # {dans appdata: nom dans le ménage}
IGNORES = {"$recycle.bin", "system volume information", "windows"}  # à la racine
ABIMES = {"53261", "53262", "53263"}  # état d'un disque où Windows a vu des erreurs : à vérifier, ou à réparer
_SCRIPT = DEBUT + """
$sante=@{}; Get-PhysicalDisk | ForEach-Object { $sante["$($_.DeviceId)"]=$_.HealthStatus }
Get-Partition | Where-Object DriveLetter | ForEach-Object { Dire 'sante' $_.DriveLetter $sante["$($_.DiskNumber)"] }
Get-Volume | Where-Object DriveLetter | ForEach-Object { Dire 'volume' $_.DriveLetter ($_.CimInstanceProperties['OperationalStatus'].Value -join ',') }
Dire 'fin'
"""

_k = ctypes.WinDLL("kernel32")
_k.GetCompressedFileSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
_k.GetCompressedFileSizeW.restype = wintypes.DWORD


def lettres():
    """Celles des disques fixes ; ne réveille pas un disque endormi."""
    return [chr(65 + i) for i in range(26) if _k.GetLogicalDrives() >> i & 1 and _k.GetDriveTypeW(f"{chr(65 + i)}:\\") == 3]


def disques():
    trouves = []
    for lettre in lettres():
        racine = f"{lettre}:\\"
        libre, taille = ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if _k.GetDiskFreeSpaceExW(racine, None, ctypes.byref(taille), ctypes.byref(libre)) and taille.value:
            nom = ctypes.create_unicode_buffer(261)
            _k.GetVolumeInformationW(racine, nom, 261, None, None, None, None, 0)
            trouves.append(Disque(lettre, nom.value, libre.value, taille.value))
    return trouves


_k.CreateFileW.restype = ctypes.c_void_p
_k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
_k.CloseHandle.argtypes = [ctypes.c_void_p]
_k.DeviceIoControl.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]


def _interroger(chemin, code, question, taille):
    """Question à un disque sans l'ouvrir en lecture : permis sans privilège."""
    poignee = _k.CreateFileW(chemin, 0, 3, None, 3, 0, None)
    if poignee in (None, ctypes.c_void_p(-1).value):
        return None
    tampon, recus = ctypes.create_string_buffer(question, taille), wintypes.DWORD()
    ok = _k.DeviceIoControl(poignee, code, tampon, len(question) and taille, tampon, taille, ctypes.byref(recus), None)
    _k.CloseHandle(poignee)
    return tampon.raw if ok else None


# ---------------------------------------------------------------- analyse


def _place(e):
    """Octets réellement occupés : un fichier resté dans le nuage ou « à trous » en prend moins qu'il n'annonce."""
    s = e.stat(follow_symlinks=False)
    attributs = s.st_file_attributes
    if attributs & 0x401000:  # contenu seulement en ligne
        return 0
    if attributs & 0xA00:  # à trous ou compressé
        haut = wintypes.DWORD()
        bas = _k.GetCompressedFileSizeW(e.path, ctypes.byref(haut))
        return s.st_size if bas == 0xFFFFFFFF and _k.GetLastError() else haut.value << 32 | bas
    return s.st_size


def peser(racine, limite_s=LIMITE_S):
    """({dossier: octets}, complet). Les dossiers de rangement sont ouverts, les autres comptés d'un bloc."""
    pile, tailles, verrou = deque([(racine, racine, 0)]), Counter(), threading.Condition()
    actifs, fin = 0, time.monotonic() + limite_s
    complet = True

    def travailler():
        nonlocal actifs, complet
        while True:
            with verrou:
                while not pile and actifs:
                    verrou.wait(0.5)
                if not pile:
                    verrou.notify_all()
                    return
                if time.monotonic() > fin:
                    pile.clear()
                    complet = False
                    continue
                dossier, unite, niveau = pile.pop()
                actifs += 1
            suite, octets = [], 0
            nom = dossier.rstrip("\\").rsplit("\\", 1)[-1].lower()
            parent = dossier.lower().rsplit("\\", 2)[-2] if niveau else ""
            # Premier niveau : découpé d'abord, réuni ensuite si un seul élément y domine.
            decouper = nom not in VRACS and (niveau <= 1 or (unite == dossier and (nom in RANGEMENTS or parent == "users")))
            try:
                with os.scandir(dossier) as contenu:
                    for e in contenu:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                if not e.is_junction() and not (niveau == 0 and e.name.lower() in IGNORES):
                                    suite.append((e.path, e.path if decouper else unite, niveau + 1))
                            elif not e.is_symlink():
                                octets += _place(e)
                        except OSError:
                            pass  # disparu entre-temps
            except OSError:
                pass  # réservé à Windows
            with verrou:
                tailles[unite] += octets
                pile.extend(suite)
                actifs -= 1
                verrou.notify_all()

    fils = [threading.Thread(target=travailler, daemon=True) for _ in range(FILS)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    return reunir(racine, tailles), complet


def reunir(racine, tailles):
    """Un dossier de premier niveau reste entier si l'essentiel est dans un seul de ses éléments, ou en vrac."""
    premiers = {}
    for chemin in tailles:
        if chemin != racine:
            premiers.setdefault(racine + chemin[len(racine) :].split("\\")[0], []).append(chemin)
    sortie = Counter()
    for premier, membres in premiers.items():
        total = sum(tailles[x] for x in membres)
        dedans = [tailles[x] for x in membres if x != premier]
        if premier[len(racine) :].lower() in RANGEMENTS or (dedans and max(dedans) < 0.6 * total and tailles[premier] < 0.25 * total):
            sortie.update({x: tailles[x] for x in membres})
        else:
            sortie[premier] = total
    return sortie


def telechargements():
    """Le dossier Téléchargements, que beaucoup déplacent sur un autre disque."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as cle:
            return os.path.normpath(os.path.expandvars(winreg.QueryValueEx(cle, "{374DE290-123F-4565-9164-39C4925E467B}")[0]))
    except OSError:
        return os.path.join(os.environ["USERPROFILE"], "Downloads")


def jeux_steam(dossiers):
    """{dossier du jeu: (numéro, nom, dernière partie)}, d'après les fiches que Steam range à côté."""
    jeux = {}
    for communs in {x.rsplit("\\", 1)[0] for x in dossiers if "\\steamapps\\common\\" in x.lower()}:
        steamapps = communs.rsplit("\\", 1)[0]
        for fiche in os.scandir(steamapps):
            if fiche.name.startswith("appmanifest_"):
                try:
                    with open(fiche.path, encoding="utf-8", errors="replace") as f:
                        champs = dict(re.findall(r'^\s*"(\w+)"\s+"([^"]*)"', f.read(), re.M))
                    jeux[f"{communs}\\{champs['installdir']}".lower()] = champs["appid"], champs["name"], int(champs.get("LastPlayed") or 0)
                except (OSError, KeyError, ValueError):
                    pass
    return jeux


def analyser_vers(fichier):
    """Le programme à part : écrit une ligne par dossier d'au moins 100 Mo."""
    import demarrage

    def ranger():
        try:
            os.remove(fichier)
        except OSError:
            pass

    demarrage.finir_avec_la_fenetre(ranger)
    lignes = []
    for d in disques():
        tailles, complet = peser(f"{d.lettre}:\\")
        lignes += [f"dossier\t{octets}\t{chemin}\n" for chemin, octets in tailles.most_common() if octets >= 100 * 2**20]
        lignes.append(f"total\t{d.lettre}\t{sum(tailles.values())}\t{int(complet)}\n")
    lignes += [f"vieux\t{x}\t{sum(o for o, _ in menage.trouver(x))}\n" for x in ("temporaires", *menage.CACHES)]
    with open(fichier, "w", encoding="utf-8", errors="replace") as f:
        f.writelines([*lignes, "fin\n"])


def verifier(etats):
    """`etats` : {lettre: ce que son disque dit de sa propre santé}."""
    numero, fichier = tempfile.mkstemp(prefix="vigie-", suffix=".txt")
    os.close(numero)
    commande = [sys.executable, "--analyser-disques", fichier] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__), fichier]
    lignes = []
    try:
        analyse = subprocess.Popen(commande, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        sante = executer(_SCRIPT) or []
        analyse.wait()
        with open(fichier, encoding="utf-8") as f:
            lignes = [x.rstrip("\n").split("\t") for x in f]
    finally:
        try:
            os.remove(fichier)
        except OSError:
            pass
    dossiers = {x[2]: int(x[1]) for x in lignes if x[0] == "dossier"}
    totaux = {x[1]: (int(x[2]), x[3] == "1") for x in lignes if x[0] == "total"}
    abimes = {x[1] for x in sante if x[0] == "volume" and len(x) >= 3 and ABIMES & set(x[2].split(","))}
    return conclure(disques(), {x[1]: x[2] for x in sante if x[0] == "sante" and len(x) >= 3}, dossiers, totaux, jeux_steam(dossiers), menage.corbeille()[0], telechargements(), tempfile.gettempdir(), etats, vieux={x[1]: int(x[2]) for x in lignes if x[0] == "vieux"}, abimes=abimes)


# ---------------------------------------------------------------- conclusions


def _go(octets):
    go = octets / GO
    return f"{go:.1f} Go".replace(".", ",") if go < 10 else f"{round(go)} Go"


PRESQUE_PLEIN, MANQUE = "Il est presque plein", "La place commence à manquer."
SAIN = ("", "Healthy", "Unknown")


def anneaux(liste):
    """Pour l'écran : (nom, part occupée, place libre, taille) de chaque lecteur."""
    return tuple((f"{d.lettre}:  {d.nom}".rstrip(), 1 - d.libre / d.taille, _go(d.libre), _go(d.taille)) for d in liste)


def _souci(d, sante, abime, etat):
    """Ce qui ne va pas sur un lecteur, ou None."""
    part = d.libre / d.taille
    titre = f"Disque {d.lettre}:{f' ({d.nom})' if d.nom else ''} : {_go(d.libre)} libres sur {_go(d.taille)}"
    if etat == GRAVE:
        return None  # sa fiche le dit déjà, et le reste ne compte plus
    if sante not in SAIN:
        return Ligne(GRAVE, titre, "Windows signale que ce disque est en mauvais état. Sauvegarde tes fichiers importants dès maintenant, puis fais-le remplacer.")
    if abime:
        return Ligne(GRAVE, titre, "Windows y a trouvé des erreurs de rangement : des fichiers peuvent devenir illisibles. Sauvegarde ce qui compte, puis laisse-le réparer : quelques minutes, sans rien effacer." + annonce(" Il te demandera ton accord."), "Réparer", f"faire:disque\t{d.lettre}")
    if part < 0.05 or (d.lettre == "C" and d.libre < 10 * GO):
        return Ligne(GRAVE, titre, PRESQUE_PLEIN + " : Windows et les jeux peuvent ralentir, et les mises à jour échouer.")
    return Ligne(A_VOIR, titre, MANQUE) if part < 0.12 else None


def conclure(liste, sante, dossiers, totaux, steam, corbeille_octets, telecharges, temporaires, etats, maintenant=None, vieux=None, abimes=()):
    maintenant, vieux = maintenant or time.time(), Counter(vieux)
    soucis = [x for d in liste if (x := _souci(d, sante.get(d.lettre, ""), d.lettre in abimes, etats.get(d.lettre)))]
    lignes = list(soucis)
    idees, vus = [], set()

    def idee(octets, minimum, titre, detail, bouton, lien, chemin=""):
        if octets >= minimum * GO:
            vus.add(chemin)
            idees.append((octets, Ligne(NEUTRE, f"{titre} : {_go(octets) if octets >= GO else menage.taille(octets)}", detail, bouton, lien)))

    petit = menage.MINIMUM / GO
    idee(corbeille_octets, petit, "Corbeille", "Des fichiers que tu as déjà jetés. Si tu as un doute, ouvre-la d'abord depuis le bureau.", "Vider", menage.VOIR["corbeille"])
    idee(vieux["temporaires"], petit, "Vieux fichiers temporaires", "Des restes d'installations et de programmes, tous de plus de 7 jours. Vigie te dit d'abord ce qui va partir.", "Voir et effacer", menage.VOIR["temporaires"])
    idee(vieux["carte"], 1, "Vieux fichiers de la carte graphique", "Préparés pour d'anciens jeux ou d'anciens pilotes, et pas modifiés depuis deux mois. Ceux de tes jeux récents restent.", "Vider", menage.VOIR["carte"])
    idee(vieux["npm"], 2, "Fichiers gardés par npm", "Des modules déjà téléchargés par tes outils de développement. Ils se recréent tout seuls.", "Vider", menage.VOIR["npm"])
    for chemin, octets in dossiers.items():
        bas = chemin.lower()
        jeu = steam.get(bas)
        if bas.endswith(":\\windows.old"):
            idee(octets, 0.5, "Ancienne version de Windows", "Gardée après une grosse mise à jour. Si tout marche bien, coche « Installation(s) précédente(s) de Windows » dans Fichiers temporaires.", "Nettoyer", NETTOYAGE, chemin)
        elif bas == temporaires.lower():
            vus.add(chemin)
            idee(octets - vieux["temporaires"], 1, "Fichiers temporaires récents", "Vigie n'y touche pas : ils servent peut-être encore. Windows sait les trier, dans Fichiers temporaires.", "Voir", NETTOYAGE, chemin)
        elif bas == telecharges.lower() or bas.rsplit("\\", 1)[-1] in VRACS:
            idee(octets, 5, "Téléchargements", f"{chemin}. À trier toi-même : installateurs, archives et vidéos déjà utilisés.", "Ouvrir", chemin, chemin)
        elif vieux[CACHES.get(bas.rpartition("\\appdata\\")[2])] > octets / 2:
            vus.add(chemin)  # l'essentiel est déjà dans les idées
        elif bas.endswith("\\steamapps\\downloading"):
            idee(octets, 1, "Téléchargements Steam inachevés", "Des jeux ou mises à jour en cours, ou abandonnés. Termine-les ou annule-les dans Steam.", "Ouvrir Steam", "steam://open/downloads", chemin)
        elif jeu and jeu[2] and maintenant - jeu[2] > 182 * 86400:
            mois = round((maintenant - jeu[2]) / (30.4 * 86400))
            idee(octets, 5, jeu[1], f"Pas lancé depuis {f'{mois} mois' if mois < 24 else f'{mois // 12} ans'}. Tu pourras le réinstaller depuis Steam.", "Voir dans Steam", f"steam://nav/games/details/{jeu[0]}", chemin)
    if idees:
        lignes += [Ligne(None, "Idées pour libérer de la place")] + [x for _, x in sorted(idees, key=lambda i: -i[0])]

    for d in sorted(liste, key=lambda d: d.libre / d.taille):
        miens = sorted(((o, c) for c, o in dossiers.items() if c[0] == d.lettre and c not in vus and o >= GO), reverse=True)[:8]
        cartes = []
        for octets, chemin in miens:
            jeu = steam.get(chemin.lower())
            parent, _, nom = chemin.rpartition("\\")
            bas = chemin.lower() + "\\"
            if jeu:
                bouton, lien = "Voir dans Steam", f"steam://nav/games/details/{jeu[0]}"
            elif bas[3:].startswith("program") or "\\appdata\\" in bas or parent.rsplit("\\", 1)[-1].lower() in RANGEMENTS - {"users"}:
                bouton, lien = "Voir les applis", APPLIS  # se désinstalle, ne s'efface pas à la main
            else:
                bouton, lien = "Ouvrir", chemin
            donnees = " Les données de ce programme : elles ne s'effacent pas à la main." if ("\\appdata\\" in bas and "\\programs\\" not in bas) or bas[3:].startswith("programdata") else ""
            cartes.append((octets, Ligne(NEUTRE, f"{jeu[1] if jeu else nom} : {_go(octets)}", f"Dans {parent if len(parent) > 2 else parent + chr(92)}.{donnees}", bouton, lien)))
        total, complet = totaux.get(d.lettre, (0, False))
        reste = d.taille - d.libre - total
        if complet and d.lettre == os.environ.get("SystemDrive", "C:")[0] and reste > GO:
            cartes.append((reste, Ligne(NEUTRE, f"Windows et fichiers protégés : {_go(reste)}", "Le système, ses mises à jour et les applis du Microsoft Store. À laisser.")))
        if cartes:
            lignes += [Ligne(None, f"Ce qui prend le plus de place sur {d.lettre}:")] + [x for _, x in sorted(cartes, key=lambda i: -i[0])]

    malades = [d.lettre for d in liste if etats.get(d.lettre) == GRAVE or sante.get(d.lettre, "") not in SAIN]
    pleins = [x for x in soucis if x.detail.startswith((PRESQUE_PLEIN, MANQUE))]
    if malades:
        titre = f"Le disque {malades[0]}: est en mauvais état"
    elif len(soucis) > len(pleins) or A_VOIR in etats.values():
        titre = "Un disque est à surveiller"
    elif pleins:
        titre = "Un disque est presque plein" if len(pleins) == 1 else f"{len(pleins)} disques sont presque pleins"
    elif BIEN in etats.values():
        titre = "Tes disques vont bien" if len(liste) > 1 else "Ton disque va bien"
    else:
        titre = "Tu as assez de place"
    note = "Rien n'est effacé sans ta confirmation."
    gain = sum(o for o, x in idees if not x.titre.startswith(("Téléchargements :", "Fichiers temporaires récents")))  # à trier : impossible à deviner
    if gain >= GO:
        note = f"Jusqu'à {_go(gain)} à récupérer. {note}"
    if not all(totaux.get(d.lettre, (0, False))[1] for d in liste):
        note += " Analyse incomplète : un disque était trop long à lire."
    return Resultat(titre, lignes, note, anneaux(liste))


if __name__ == "__main__":
    analyser_vers(sys.argv[1])
