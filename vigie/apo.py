"""Equalizer APO : le moteur audio gratuit qui fait passer les réglages de l'écran Son dans tout ce que joue le PC.

Il suit un fichier, config.txt. Quand Vigie prend la main, elle n'y met qu'une ligne, qui renvoie à son fichier à elle,
et range à côté ce qu'il suivait avant pour le lui rendre. Il relit ses réglages tout seul dès qu'ils changent.
"""

import ctypes
import hashlib
import msvcrt
import os
import re
import time
import winreg
from pathlib import Path

import droits
from egaliseur import BANDES, CASQUE, FICHIER, LARGEUR, MICRO, Choix, filtres, marge

MACHINE = winreg.HKEY_LOCAL_MACHINE
CLE = r"SOFTWARE\EqualizerAPO"
APPAREILS = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio"
SENS = {CASQUE: "Render", MICRO: "Capture"}
EFFETS = "{eacd2258-fcac-4ff4-b36d-419e924a6d79}", "{ec1cc9ce-faed-4822-828a-82a81a6f018f}"  # le moteur, avant et après le mélange de Windows
SANS_EFFETS = "{1da5d803-d492-4edd-8c23-e0c0ffee7f0e},5"  # les « améliorations audio » de Windows sont coupées : lui avec

VERSION = "1.4.2"
ADRESSE = f"https://downloads.sourceforge.net/project/equalizerapo/{VERSION}/EqualizerAPO-x64-{VERSION}.exe"
TAILLE, SHA256 = 11_980_366, "7403be7427bbe1936a40dded082829b6e217fc4f5990fee5cba501f0ae055afa"  # ceux que publie SourceForge

PRINCIPAL, A_MOI, AVANT = "config.txt", "Vigie.txt", "config.avant-vigie"
RENVOI = f"# Vigie tient les réglages (écran Son).\nInclude: {A_MOI}\n"
RIEN = "# Aucun réglage, le son d'origine.\n"


def lire(chemin, nom):
    try:
        with winreg.OpenKey(MACHINE, chemin, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as cle:
            return winreg.QueryValueEx(cle, nom)[0]
    except OSError:
        return None


def dossier():
    """Où sont ses réglages, ou None s'il n'est pas installé."""
    ou = lire(CLE, "ConfigPath")
    return Path(ou) if isinstance(ou, str) and os.path.isdir(ou) else None


def branche(ecran, guid):
    """Est-il posé sur cet appareil ?"""
    chemin = rf"{APPAREILS}\{SENS[ecran]}\{guid}\FxProperties"
    if lire(chemin, SANS_EFFETS):
        return False
    try:
        with winreg.OpenKey(MACHINE, chemin, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as cle:
            valeurs = [winreg.EnumValue(cle, i)[1] for i in range(winreg.QueryInfoKey(cle)[1])]
    except OSError:
        return False
    return any(isinstance(x, str) and x.lower() in EFFETS for v in valeurs for x in (v if isinstance(v, list) else [v]))


# ---------------------------------------------------------------- ses réglages


def _lignes(texte):
    return [x for ligne in texte.splitlines() if (x := " ".join(ligne.split())) and not x.startswith("#")]


def _contenu(fichier):
    try:
        return fichier.read_text("utf-8-sig", "replace")
    except OSError:
        return ""


def en_marche(ou):
    """Suit-il Vigie ?"""
    return _lignes(_contenu(ou / PRINCIPAL)) == [f"Include: {A_MOI}"]


def _d_origine(texte):
    """L'exemple posé par son installateur, ou rien : personne n'y tient."""
    return bool(re.fullmatch(r"(Preamp: -6 dB\nInclude: example\.txt(\nGraphicEQ:( [\d.]+ -?0(\.0+)?;?)+)?)?", "\n".join(_lignes(texte))))


def _poser(fichier, texte):
    """D'un coup : il ne lit jamais un fichier à moitié écrit. Il le tient parfois ouvert un instant."""
    neuf = fichier.with_suffix(".tmp")
    neuf.write_bytes(texte.encode())
    for essai in range(20):
        try:
            return neuf.replace(fichier)
        except PermissionError:
            if essai == 19:
                raise
            time.sleep(0.05)


def _gardes(ou):
    return sorted(ou.glob(f"{AVANT}*.txt"), key=lambda x: (len(x.name), x.name))


def prendre(ou):
    """Il suit désormais Vigie ; ce qu'il suivait est rangé à côté, jamais par-dessus un ancien."""
    if en_marche(ou):
        return
    principal = ou / PRINCIPAL
    if principal.exists() and not _d_origine(_contenu(principal)):
        n = len(_gardes(ou))
        while (garde := ou / f"{AVANT}{f'-{n + 1}' if n else ''}.txt").exists():
            n += 1
        principal.replace(garde)
    _poser(principal, RENVOI)


def rendre(ou=None):
    """Remet ce qu'il suivait avant Vigie, ou le son d'origine."""
    ou = ou or dossier()
    if not ou or not en_marche(ou):
        return
    gardes = _gardes(ou)
    if gardes:
        gardes[-1].replace(ou / PRINCIPAL)
    else:
        _poser(ou / PRINCIPAL, RIEN)
    (ou / A_MOI).unlink(missing_ok=True)


def _cloches(gains):
    return [f"Filter: ON PK Fc {f} Hz Gain {g:.1f} dB Q {LARGEUR}" for f, g in zip(BANDES, gains) if g]


def texte(choix, en_jeu, correction):
    """Ce que Vigie lui demande ; le volume du casque baisse d'autant que les curseurs montent, pour ne jamais grésiller."""
    lignes = ["# Écrit par Vigie (écran Son). Ce que tu changerais ici serait effacé."]
    for ecran, guid in sorted(choix.appareils.items()):
        lignes += ["", f"Device: {guid}"]
        if ecran == CASQUE:
            r = choix.du_casque(en_jeu)
            lignes += [f"Preamp: {0 - marge(filtres(correction, r.gains)):.1f} dB", *_cloches(correction), *_cloches(r.gains)]
        else:
            r = choix.micro
            lignes += [f"Preamp: {r.volume} dB", *([f"Filter: ON HP Fc {r.coupe} Hz"] if r.coupe else []), *_cloches(r.gains)]
    return "\n".join(lignes) + "\n"


def appliquer(choix, en_jeu, correction=None):
    """Le lui fait suivre, s'il suit Vigie. Le même son deux fois de suite n'est pas réécrit."""
    ou = dossier()
    if ou and en_marche(ou):
        neuf = texte(choix, en_jeu, choix.correction() if correction is None else correction)
        if _contenu(ou / A_MOI) != neuf:
            _poser(ou / A_MOI, neuf)


def basculer(journaux, en_jeu):
    """Un jeu commence ou finit. Rien à faire si l'écran Son n'a jamais servi."""
    if (Path(journaux) / FICHIER).exists() and (choix := Choix(journaux)).auto:
        appliquer(choix, en_jeu)


# ---------------------------------------------------------------- l'installer


def _tenir(fichier):
    """Ouvert de façon que personne ne puisse le changer tant qu'il l'est."""
    ouvrir = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    ouvrir.restype = ctypes.c_void_p
    poignee = ouvrir(ctypes.c_wchar_p(str(fichier)), ctypes.c_uint(0x80000000), 1, None, 3, 0, None)
    if poignee in (None, ctypes.c_void_p(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    return os.fdopen(msvcrt.open_osfhandle(poignee, os.O_RDONLY | os.O_BINARY), "rb")


def _officiel(f):
    return hashlib.file_digest(f, "sha256").hexdigest() == SHA256


def telecharger(avance):
    """Prend l'installateur sur le site officiel ; il n'est gardé que s'il est exactement celui qui y est publié. Appelé par maj.servir()."""
    import maj

    source, nom = maj._source(), ADRESSE.rsplit("/", 1)[1]
    fichier = maj.DOSSIER / nom
    recu = maj._telecharger(ADRESSE if source == maj.PAGE else f"{source}/{nom}", TAILLE, lambda n: avance(VERSION, n, TAILLE))
    if hashlib.sha256(recu).hexdigest() != SHA256:
        raise maj.Refus
    fichier.write_bytes(recu)
    return str(fichier)


def installer(fichier, fenetre=None):
    """Lance l'installateur, avec l'accord de Windows, et attend qu'il se ferme. Renvoie "", droits.REFUSE ou droits.ECHEC."""
    try:
        with _tenir(fichier) as f:
            raison = _attendre(fichier, fenetre) if _officiel(f) else droits.ECHEC
        os.remove(fichier)
    except OSError:
        return droits.ECHEC
    return raison


def brancher(fenetre=None):
    """Ouvre sa fenêtre où cocher les appareils, et attend qu'elle se ferme. Même réponse que installer()."""
    ou = lire(CLE, "InstallPath")
    programme = os.path.join(ou, "DeviceSelector.exe") if isinstance(ou, str) else ""
    return _attendre(programme, fenetre) if os.path.isfile(programme) else droits.ECHEC


def _attendre(programme, fenetre):
    processus, raison = droits.lancer_en_administrateur(str(programme), "", fenetre, visible=True)
    if processus:
        noyau = ctypes.WinDLL("kernel32")
        noyau.WaitForSingleObject(ctypes.c_void_p(processus), ctypes.c_uint(0xFFFFFFFF))
        noyau.CloseHandle(ctypes.c_void_p(processus))
    return raison
