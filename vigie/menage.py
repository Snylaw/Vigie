"""Efface les vieux fichiers temporaires et les vieux caches, et vide la corbeille, toujours après confirmation.

Un élément n'est effacé que si tout ce qu'il contient est assez vieux, qu'aucun document n'y traîne et
qu'aucun programme ne s'en sert.
"""

import ctypes
import os
import stat
import time

AGE_S = 7 * 86400
# {cache: (âge, dossiers dans AppData)}. La carte graphique prépare chaque jeu une fois : garder ce qui sert aux jeux du moment.
CACHES = {
    "carte": (60 * 86400, (r"Local\NVIDIA\DXCache", r"Local\NVIDIA\GLCache", r"LocalLow\NVIDIA\DXCache", r"LocalLow\NVIDIA\PerDriverVersion\DXCache", r"Local\AMD\DxCache", r"Local\AMD\DxcCache", r"Local\AMD\GLCache", r"Local\AMD\VkCache", r"Local\Intel\ShaderCache", r"LocalLow\Intel\ShaderCache")),
    "npm": (0, (r"Local\npm-cache\_cacache",)),  # d'un bloc, comme « npm cache clean »
}
GARDER_S = 300  # la liste montrée reste valable ce temps-là
PAUSE_S = 1.2  # un double-clic ne doit pas valoir confirmation
MINIMUM = 100e6  # octets : en dessous, ça ne vaut pas la peine
# Peut-être ouverts depuis un mail ou une archive, puis modifiés : jamais effacés.
DOCUMENTS = frozenset("doc docx docm odt rtf xls xlsx xlsm ods csv ppt pptx odp pdf psd ai kra blend aep prproj jpg jpeg png heic mp4 mov mkv mp3 wav flac zip rar 7z kdbx".split())

_k = ctypes.WinDLL("kernel32")
_k.CreateFileW.restype = ctypes.c_void_p
_k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
_k.CloseHandle.argtypes = [ctypes.c_void_p]
_trouves = {}  # {quoi: (heure, [(octets, chemin)])}


def dossier():
    """Le dossier temporaire de l'utilisateur, ou None s'il a été déplacé à un endroit inattendu."""
    chemin, local = (os.path.realpath(os.environ.get(x, "")) for x in ("TEMP", "LOCALAPPDATA"))
    return chemin if os.environ.get("TEMP") and os.path.normcase(chemin) == os.path.normcase(os.path.join(local, "Temp")) else None


def _peser(chemin, limite):
    """Octets de cet élément s'il peut partir, sinon None."""
    s = os.lstat(chemin)
    if s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or max(s.st_mtime, s.st_birthtime) > limite:
        return None  # un raccourci mène ailleurs : ne pas le suivre
    if not stat.S_ISDIR(s.st_mode):
        return None if chemin.rsplit(".", 1)[-1].lower() in DOCUMENTS else s.st_size
    total = 0
    with os.scandir(chemin) as contenu:
        for x in contenu:
            octets = _peser(x.path, limite)
            if octets is None:
                return None
            total += octets
    return total


def peser(chemin, age=AGE_S):
    try:
        return _peser(chemin, time.time() - age)
    except OSError:
        return None


def reperer(racine, age=AGE_S):
    """[(octets, chemin)] de ce qui peut partir, le plus gros d'abord."""
    try:
        with os.scandir(racine) as contenu:
            chemins = [x.path for x in contenu]
    except OSError:
        return []
    return sorted(((o, c) for c in chemins if (o := peser(c, age)) is not None), reverse=True)


def trouver(quoi):
    """Ce qui peut partir : « temporaires », ou un des CACHES."""
    if time.time() - _trouves.get(quoi, (0,))[0] > GARDER_S:
        age, dossiers = CACHES.get(quoi) or (AGE_S, ())
        appdata = os.path.dirname(os.environ.get("LOCALAPPDATA", ""))
        racines = [os.path.join(appdata, x) for x in dossiers if appdata] if dossiers else [x for x in [dossier()] if x]
        _trouves[quoi] = time.time(), sorted((x for r in racines for x in reperer(r, age)), reverse=True)
    return _trouves[quoi][1]


def _libre(chemin):
    """Aucun fichier n'est ouvert, ni en train de tourner. Le renommage seul ne voit pas un programme lancé."""
    if os.path.isdir(chemin):
        with os.scandir(chemin) as contenu:
            return all([_libre(x.path) for x in contenu])
    os.chmod(chemin, stat.S_IWRITE)
    # Droits d'écrire et de supprimer, sans partage : Windows refuse si quelqu'un d'autre l'utilise. Rien n'est écrit.
    poignee = _k.CreateFileW(chemin, 0x40010000, 0, None, 3, 0, None)
    if poignee in (None, ctypes.c_void_p(-1).value):
        return False
    _k.CloseHandle(poignee)
    return True


def _supprimer(chemin):
    if not os.path.isdir(chemin):
        os.chmod(chemin, stat.S_IWRITE)
        os.remove(chemin)
        return
    with os.scandir(chemin) as contenu:
        dedans = [x.path for x in contenu]
    for x in dedans:
        _supprimer(x)
    os.chmod(chemin, stat.S_IWRITE)
    os.rmdir(chemin)


def effacer(liste, age=AGE_S):
    """Supprime pour de bon ; renvoie (octets libérés, éléments gardés)."""
    _trouves.clear()
    libres = gardes = 0
    for _, chemin in liste:
        octets = peser(chemin, age)  # il a pu servir depuis que la liste a été montrée
        if octets is None:
            gardes += os.path.lexists(chemin)
            continue
        depart = f"{chemin}.vigie"
        try:
            libre = _libre(chemin)
            if libre:
                os.rename(chemin, depart)  # plus aucun programme ne peut s'en resservir pendant l'effacement
        except OSError:
            libre = False
        if not libre:
            gardes += 1
            continue
        try:
            _supprimer(depart)
            libres += octets
        except OSError:
            gardes += 1
            try:
                os.rename(depart, chemin)
            except OSError:
                pass
    return libres, gardes


class _Corbeille(ctypes.Structure):
    _fields_ = [("taille_fiche", ctypes.c_uint32), ("octets", ctypes.c_longlong), ("nombre", ctypes.c_longlong)]


def corbeille():
    """(octets, éléments), tous disques confondus."""
    etat = _Corbeille(ctypes.sizeof(_Corbeille))
    ctypes.WinDLL("shell32").SHQueryRecycleBinW(None, ctypes.byref(etat))
    return etat.octets, etat.nombre


def vider_corbeille():
    # Sans question, sans fenêtre et sans bruit : la confirmation est déjà donnée dans Vigie.
    return ctypes.WinDLL("shell32").SHEmptyRecycleBinW(None, None, 7) == 0


def taille(octets):
    if octets < 1e9:
        return f"{round(octets / 1e6)} Mo"
    return f"{octets / 2**30:.1f} Go".replace(".", ",")


# ---------------------------------------------------------------- boutons de l'écran Disques


VOIR = {x: f"faire:{x}\tvoir" for x in ("temporaires", "corbeille", *CACHES)}
_CE_QUE_C_EST = {
    "carte": "Ta carte graphique les avait préparés pour des jeux ou d'anciens pilotes, et ne les a pas touchés depuis deux mois. Si un jeu s'en servait encore, elle les refait : quelques saccades, une seule fois.",
    "npm": "Des paquets déjà téléchargés : tes outils de développement les reprendront sur internet au besoin.",
}


def agir(demande):
    """« corbeille » ou ce que connaît trouver(), tabulation, « voir » ou « oui » : le premier clic décrit, le second efface. Le reste : reparer.py.

    Renvoie (réussi, phrase, bouton suivant).
    """
    quoi, choix = demande.split("\t")
    if quoi in ("disque", "redemarrer"):
        import reparer

        return reparer.agir(demande)
    confirme = choix == "oui"
    if not confirme:
        time.sleep(PAUSE_S)
    if quoi == "corbeille":
        octets, nombre = corbeille()
        if not nombre:
            return True, "Elle est déjà vide."
        if not confirme:
            return False, f"Tu vas supprimer pour de bon {nombre} élément{'s' * (nombre > 1)} ({taille(octets)}), sur tous tes disques. Impossible de revenir en arrière.", ("Vider pour de bon", "faire:corbeille\toui")
        if not vider_corbeille():
            return False, "Windows n'a pas pu tout vider : un fichier sert peut-être encore."
        return True, f"Corbeille vidée : {taille(octets)} libérés."
    liste = trouver(quoi)
    n = len(liste)
    if not n:
        return True, "Il n'y a plus rien à effacer."
    if not confirme:
        gros = ", ".join(f"{os.path.basename(c)} ({taille(o)})" for o, c in liste[:3])
        suite = _CE_QUE_C_EST.get(quoi) or f"Les plus gros : {gros}. Les documents, photos et archives sont gardés, comme tout ce qui sert encore."
        return False, f"Tu vas supprimer pour de bon {n} élément{'s' * (n > 1)} ({taille(sum(o for o, _ in liste))}). {suite}", ("Effacer pour de bon", f"faire:{quoi}\toui")
    libres, gardes = effacer(liste, CACHES.get(quoi, (AGE_S,))[0])
    reste = f" {gardes} élément{'s' * (gardes > 1)} gardé{'s' * (gardes > 1)} : un programme s'en sert encore." if gardes else ""
    return True, f"{taille(libres)} libérés.{reste}"
