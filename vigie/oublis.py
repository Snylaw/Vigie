"""Ce qui freine un PC sans que Windows n'en parle : écran à rythme fixe, navigateur sans carte graphique, puce des Ryzen, mises à jour coincées.

Tout est lu, rien n'est modifié, et rien ne demande les droits d'administrateur.
"""

import ctypes
import glob
import os
import re
import struct
import time
from collections import namedtuple

import _ctypes

RECENT_J = 30  # au-delà, le navigateur ne sert plus et la mise à jour a pu se débloquer
HORLOGES_LENTES = (14318180, 3579545)  # Hz : celles de la carte mère, que Windows n'utilise que si on l'y force
APPLI_NVIDIA = r"%ProgramFiles%\NVIDIA Corporation\NVIDIA App\CEF\NVIDIA App.exe"

Oublis = namedtuple("Oublis", "rythme navigateurs puce sans_correctif_j blocages horloge_lente appli_nvidia communs", defaults=[(None, None)])
RIEN = Oublis("", None, None, None, [], None, "")  # None : illisible, à ne pas annoncer comme bon
ACTIF, COUPE, DOUTE = "actif", "coupé", "doute"


def lire():
    appli = os.path.expandvars(APPLI_NVIDIA)
    return Oublis(rythme_variable(), sans_carte_graphique(), puce_ryzen(), *mises_a_jour(), horloge_lente(), appli if os.path.exists(appli) else "", reglages_communs(GSYNC, LIMITE))


def horloge_lente():
    frequence = ctypes.c_longlong()
    ctypes.WinDLL("kernel32").QueryPerformanceFrequency(ctypes.byref(frequence))
    return frequence.value in HORLOGES_LENTES


# ---------------------------------------------------------------- pilote NVIDIA


class Nvidia:
    """La bibliothèque du pilote (NVAPI), le temps d'une lecture. OSError sans carte NVIDIA."""

    def __enter__(self):
        self._dll = ctypes.WinDLL("nvapi64")
        self._dll.nvapi_QueryInterface.restype = ctypes.c_void_p
        self.appeler(0x0150E828)
        return self

    def __exit__(self, *_):
        self.appeler(0xD22BDD7E)
        _ctypes.FreeLibrary(self._dll._handle)

    def appeler(self, fonction, *arguments):
        """0 : réussi. Un pilote trop ancien, qui ne connaît pas la fonction, est un échec comme un autre."""
        adresse = self._dll.nvapi_QueryInterface(ctypes.c_uint(fonction))
        return ctypes.CFUNCTYPE(ctypes.c_int)(adresse)(*arguments) if adresse else -1

    def fiche(self, fonction, taille, *arguments, suite=b"", apres=()):
        """Les octets que rend une fonction qui remplit une fiche, ou None. `suite` : le début de la fiche, `apres` : les arguments qui la suivent."""
        tampon = ctypes.create_string_buffer(struct.pack("<I", taille | 1 << 16) + suite, taille)
        return tampon.raw if self.appeler(fonction, *arguments, tampon, *apres) == 0 else None


def ecran_principal():
    fiche = ctypes.create_string_buffer(struct.pack("<I", 104), 104)
    u = ctypes.WinDLL("user32")
    u.MonitorFromPoint.restype = ctypes.c_void_p
    u.GetMonitorInfoW(ctypes.c_void_p(u.MonitorFromPoint(ctypes.c_longlong(0), 1)), fiche)
    return fiche.raw[40:].decode("utf-16-le").split("\0")[0]


def rythme_variable():
    """L'écran principal suit-il le rythme du jeu (G-Sync) ? ACTIF, COUPE ou DOUTE ; "" s'il ne sait pas le faire, ou sans carte NVIDIA."""
    try:
        with Nvidia() as n:
            ecran = ctypes.c_uint()
            if n.appeler(0xAE457190, ecran_principal().encode(), ctypes.byref(ecran)) != 0:
                return ""
            capacites = n.fiche(0x3B05C7E1, 68, ecran, suite=struct.pack("<HxxI", 68, 0x1002))
            etat, rythme = n.fiche(0xDF8FDA57, 24, ecran), n.fiche(0xB73D1EE9, 40, ecran)
    except OSError:
        return ""
    if not capacites or not capacites[16] & 1 or not capacites[17] & 1:
        return ""
    if capacites[17] & 0b10000 or etat and etat[4] & 0b10101:  # en service, activé ou demandé
        return ACTIF
    # Coupé seulement si les deux autres indices le confirment : « possible » et « rythme fixe imposé ».
    return COUPE if etat and not etat[4] & 0b10 and rythme and rythme[8] & 1 else DOUTE


GSYNC, LIMITE = 0x1194F158, 0x10835002  # G-Sync (0 : interdit partout) et images par seconde à ne pas dépasser


def reglages_communs(*numeros):
    """Ce que vaut chacun de ces réglages pour tous les jeux ; None s'il n'a jamais été choisi, ou sans carte NVIDIA."""
    try:
        with Nvidia() as n:
            session, commun = ctypes.c_void_p(), ctypes.c_void_p()
            if n.appeler(0x0694D52E, ctypes.byref(session)) != 0:
                return (None,) * len(numeros)
            n.appeler(0x375DBD6B, session)
            n.appeler(0xDA8466A0, session, ctypes.byref(commun))
            fiches = [n.fiche(0xEA99498D, 0x3020, session, commun, ctypes.c_uint(x), apres=[ctypes.byref(ctypes.c_uint())]) for x in numeros]
            n.appeler(0xDAD9CFF8, session)
    except OSError:
        return (None,) * len(numeros)
    return tuple(struct.unpack_from("<I", f, 8220)[0] if f else None for f in fiches)


def mouvement_fluide(programme):
    """Le choix fait pour « Mouvement fluide » (Smooth Motion) dans ce programme : 1 activé, 0 refusé, None jamais choisi."""
    try:
        with Nvidia() as n:
            session, sien, commun = (ctypes.c_void_p() for _ in range(3))
            if n.appeler(0x0694D52E, ctypes.byref(session)) != 0:
                return None
            nom = ctypes.create_string_buffer(programme.encode("utf-16-le")[:4094], 4096)
            application = ctypes.create_string_buffer(struct.pack("<I", 0x500C | 4 << 16), 0x500C)
            n.appeler(0x375DBD6B, session)
            n.appeler(0xEEE566B2, session, nom, ctypes.byref(sien), application)
            n.appeler(0x617BFF9F, session, ctypes.byref(commun))
            # 0x73BF8338, la fonction que documente NVIDIA, cache ce réglage : celle-ci le donne.
            fiches = [n.fiche(0xEA99498D, 0x3020, session, p, ctypes.c_uint(0xB0D384C0), apres=[ctypes.byref(ctypes.c_uint())]) for p in (sien, commun) if p]
            n.appeler(0xDAD9CFF8, session)
    except OSError:
        return None
    return next((struct.unpack_from("<I", f, 8220)[0] for f in fiches if f), None)


# ---------------------------------------------------------------- navigateurs

NAVIGATEURS = {
    "Google Chrome": r"%LOCALAPPDATA%\Google\Chrome\User Data\Local State",
    "Microsoft Edge": r"%LOCALAPPDATA%\Microsoft\Edge\User Data\Local State",
    "Brave": r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\User Data\Local State",
    "Vivaldi": r"%LOCALAPPDATA%\Vivaldi\User Data\Local State",
    "Opera": r"%APPDATA%\Opera Software\Opera Stable\Local State",
    "Opera GX": r"%APPDATA%\Opera Software\Opera GX Stable\Local State",
    "Firefox": r"%APPDATA%\Mozilla\Firefox\Profiles\*\prefs.js",
    "Discord": r"%APPDATA%\discord\settings.json",
}
_COUPEE = re.compile(rb'"hardware_acceleration_mode"\s*:\s*\{[^}]*"enabled"\s*:\s*false|"enableHardwareAcceleration"\s*:\s*false|"layers\.acceleration\.disabled"\s*,\s*true')


def sans_carte_graphique(fichiers=NAVIGATEURS):
    """Navigateurs utilisés ce mois-ci à qui l'on a interdit la carte graphique."""
    trouves = []
    for nom, motif in fichiers.items():
        for chemin in glob.glob(os.path.expandvars(motif)):
            try:
                if time.time() - os.path.getmtime(chemin) < RECENT_J * 86400:
                    with open(chemin, "rb") as f:
                        if _COUPEE.search(f.read()):
                            trouves.append(nom)
            except OSError:
                pass  # en cours d'écriture
    return list(dict.fromkeys(trouves))


# ---------------------------------------------------------------- puce de sécurité des Ryzen

# Premières versions sans saccades, d'après l'ingénieur d'AMD qui les a écrites dans le noyau Linux (tpm-chip.c, 2023).
CORRIGEES = {3: 0x0003005700000005, 6: 0x0006000000180006}


def puce_ryzen():
    """(version, corrigée ?) de la puce de sécurité logée dans un processeur AMD ; None pour toute autre puce."""
    try:
        t = ctypes.WinDLL("tbs")
    except OSError:
        return None
    contexte = ctypes.c_void_p()
    if t.Tbsi_Context_Create((ctypes.c_uint * 2)(2, 4), ctypes.byref(contexte)) != 0:  # puce éteinte, absente ou trop ancienne
        return None

    def demander(propriete):
        ordre = struct.pack(">HIIIII", 0x8001, 22, 0x17A, 6, propriete, 1)  # TPM2_GetCapability
        reponse, taille = ctypes.create_string_buffer(64), ctypes.c_uint(64)
        echec = t.Tbsip_Submit_Command(contexte, 0, 200, ordre, len(ordre), reponse, ctypes.byref(taille))
        return 0 if echec or reponse.raw[6:10] != bytes(4) else struct.unpack(">I", reponse.raw[taille.value - 4 : taille.value])[0]

    fabricant, haut, bas = demander(0x105), demander(0x10B), demander(0x10C)
    t.Tbsip_Context_Close(contexte)
    return juger_la_puce(fabricant, haut << 32 | bas)


def juger_la_puce(fabricant, version):
    corrigee = CORRIGEES.get(version >> 48)
    if fabricant != 0x414D4400 or not corrigee:  # « AMD »
        return None
    return ".".join(f"{version >> n & 0xFFFF:x}" for n in (48, 32, 16, 0)), version >= corrigee


# ---------------------------------------------------------------- mises à jour de Windows


def mises_a_jour(windows=None, rapports=None):
    """(jours depuis le dernier correctif, [(ce qui empêche la nouvelle version de Windows de s'installer, est-ce du matériel ?)])."""
    windows = windows or os.environ["SystemRoot"]
    rapports = rapports or os.path.join(os.path.splitdrive(windows)[0], r"\$WINDOWS.~BT\Sources\Panther")
    maintenant = time.time()
    try:
        # Chaque correctif mensuel remplace le noyau.
        jours = int((maintenant - os.path.getmtime(os.path.join(windows, r"System32\ntoskrnl.exe"))) / 86400)
    except OSError:
        jours = None
    dates = {}
    for x in glob.glob(os.path.join(glob.escape(rapports), "CompatData_*.xml")):
        try:
            dates[x] = os.path.getmtime(x)
        except OSError:
            pass
    dernier = max(dates.values(), default=0)
    if maintenant - dernier > RECENT_J * 86400:
        return jours, []
    blocages = []
    for x, quand in sorted(dates.items(), key=lambda d: d[1]):
        if dernier - quand < 3600:  # un essai en écrit plusieurs
            try:
                with open(x, encoding="utf-8-sig", errors="replace") as f:
                    blocages += _blocages(f.read())
            except OSError:
                pass
    return jours, list(dict.fromkeys(blocages))


def _blocages(rapport):
    """Le matériel (par son titre) et les programmes (par leur nom) que Windows refuse."""
    trouves = []
    for morceau in re.split(r"<(?=(?:HardwareItem|Program) )", rapport)[1:]:
        nom = re.search(r'\bTitle="([^"]+)"', morceau) or re.search(r'\bName="([^"]+)"', morceau)
        if nom and 'BlockingType="Hard"' in morceau:
            trouves.append((nom[1].replace("&amp;", "&"), morceau.startswith("HardwareItem")))
    return trouves
