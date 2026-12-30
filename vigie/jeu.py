"""Ce qui compte pour jouer : écrans, vitesse de la mémoire, alimentation et programmes ouverts. Sert à l'écran Optimisation.

Pour fermer un programme, Vigie le lui demande comme un clic sur sa croix ; il ne le force jamais.
"""

import ctypes
import os
import re
import struct
import time
from collections import defaultdict, namedtuple
from ctypes import wintypes

from lancements import memoires
from performances import CYCLES_S
from programmes import Programmes, chemin_de, nom_lisible
from services import nom_service

_, A_VOIR, BIEN, NEUTRE = range(4)  # mêmes rangs que dans pilotes : la page est commune
LOURD_MO, LOURD_PC, LOURD_MBITS = 300, 3, 1
ATTENDRE_S = 8

# `choix` : (nom, lien, est-ce lui ?) de boutons côte à côte ; `note` : ce qu'il faut savoir avant de cliquer
Ligne = namedtuple("Ligne", "etat titre detail bouton lien choix note", defaults=["", "", "", (), ""])
Ecran = namedtuple("Ecran", "principal largeur hauteur hz maximum nom", defaults=[""])  # `nom` : \\\\.\\DISPLAY1
Programme = namedtuple("Programme", "chemin mo processeur mbits fenetres")

_u = ctypes.WinDLL("user32")
_u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u.GetWindow.argtypes, _u.GetWindow.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
_u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_u.EnumDisplaySettingsW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]


# ---------------------------------------------------------------- réglages


class _Affichage(ctypes.Structure):
    _fields_ = [("taille", wintypes.DWORD), ("nom", wintypes.WCHAR * 32), ("texte", wintypes.WCHAR * 128), ("etat", wintypes.DWORD), ("id", wintypes.WCHAR * 128), ("cle", wintypes.WCHAR * 128)]


def _mode(nom, numero):
    """(largeur, hauteur, images par seconde) d'un mode ; `numero` 0xFFFFFFFF : le mode actuel."""
    tampon = ctypes.create_string_buffer(220)
    struct.pack_into("<H", tampon, 68, 220)
    if not _u.EnumDisplaySettingsW(nom, numero, tampon):
        return None
    _, largeur, hauteur, options, hz = struct.unpack_from("<5I", tampon, 168)
    return largeur, hauteur, 0 if options & 2 else hz  # une image sur deux (entrelacé) : ne compte pas


def ecrans():
    trouves, i = [], 0
    while True:
        a = _Affichage(taille=ctypes.sizeof(_Affichage))
        if not _u.EnumDisplayDevicesW(None, i, ctypes.byref(a), 0):
            return sorted(trouves, key=lambda e: not e.principal)
        i += 1
        actuel = a.etat & 1 and _mode(a.nom, 0xFFFFFFFF)
        if actuel:
            maximum, j = actuel[2], 0
            while mode := _mode(a.nom, j):
                if mode[:2] == actuel[:2]:
                    maximum = max(maximum, mode[2])
                j += 1
            trouves.append(Ecran(bool(a.etat & 4), *actuel, maximum, a.nom))


def mode_actuel(nom):
    """(largeur, hauteur, images par seconde) de l'écran de ce nom, ou None."""
    return _mode(nom, 0xFFFFFFFF)


def hz_autour(fenetre):
    """Images par seconde de l'écran où se trouve cette fenêtre Windows ; 0 si on ne sait pas."""
    fiche = ctypes.create_string_buffer(104)  # MONITORINFOEXW : son nom vient après 40 octets
    struct.pack_into("<I", fiche, 0, 104)
    _u.MonitorFromWindow.argtypes, _u.MonitorFromWindow.restype = [wintypes.HWND, wintypes.DWORD], wintypes.HANDLE
    _u.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    mode = _u.GetMonitorInfoW(_u.MonitorFromWindow(fenetre, 2), fiche) and _mode(fiche.raw[40:].decode("utf-16-le").split("\0")[0], 0xFFFFFFFF)
    return mode[2] if mode else 0


ECONOMIE = "a1841308-3541-4fab-bc81-f71556f20b4a", "961cc777-2547-4f9d-8174-7d86181b8a7a"  # mode de gestion, puis curseur de Windows 11


def reglages():
    """{"economie", "batterie", "economiseur"} : vrai ou faux."""
    energie, noyau = ctypes.WinDLL("powrprof"), ctypes.WinDLL("kernel32")
    guids = []
    pointeur = ctypes.c_void_p()
    if energie.PowerGetActiveScheme(None, ctypes.byref(pointeur)) == 0:
        guids.append(ctypes.string_at(pointeur, 16))
        noyau.LocalFree(pointeur)
    curseur = ctypes.create_string_buffer(16)
    try:
        if energie.PowerGetEffectiveOverlayScheme(curseur) == 0:
            guids.append(curseur.raw)
    except AttributeError:
        pass  # Windows plus ancien
    alimentation = ctypes.create_string_buffer(12)
    noyau.GetSystemPowerStatus(alimentation)
    return {
        "economie": any(_guid(g) in ECONOMIE for g in guids),
        "batterie": alimentation.raw[0] == 0,
        "economiseur": alimentation.raw[3] == 1,  # celui des dernières versions de Windows 11, même sur un PC fixe
    }


def _guid(octets):
    a, b, c = struct.unpack_from("<IHH", octets)
    fin = octets[8:].hex()
    return f"{a:08x}-{b:04x}-{c:04x}-{fin[:4]}-{fin[4:]}"


def vitesse_vendue(reference):
    """Vitesse annoncée par la référence d'une barrette (CMH32GX4M2D3600C18 : 3600), ou None."""
    r = reference.upper()
    m = re.match(r"AX[45]U(\d{4})|TEAMGROUP-UD[45]-(\d{4})|(\d{4}) C\d\d SERIES", r)  # ADATA, TeamGroup, Patriot
    if m:
        return int(m[m.lastindex])
    m = re.search(r"(?<!\d)([2-9]\d00|2133|2666|2933|3733|4133|4266|\d{4}(?=J))(?=C\d\d|J\d|-?CL)", r)  # Corsair, G.Skill
    if m:
        return int(m[1])
    m = re.match(r"(?:KF|HX)([45])(\d\d)C\d\d", r)  # Kingston : KF436C17, KF560C36
    if m:
        return {21: 2133, 26: 2666, 29: 2933, 37: 3733}.get(int(m[2]), int(m[2]) * 100)
    m = re.match(r"BL\w*?G(\d\d)C\d\d", r)  # Crucial Ballistix : BL8G32C16U4B
    return {26: 2666}.get(int(m[1]), int(m[1]) * 100) if m else None


# ---------------------------------------------------------------- programmes


def _cycles():
    """{processus: cycles de calcul depuis son ouverture}."""
    noyau, tampon, besoin = ctypes.WinDLL("ntdll"), ctypes.create_string_buffer(1 << 20), wintypes.ULONG()
    while noyau.NtQuerySystemInformation(5, tampon, len(tampon), ctypes.byref(besoin)) & 0xFFFFFFFF == 0xC0000004:
        tampon = ctypes.create_string_buffer(max(2 * len(tampon), besoin.value))
    trouves, debut = {}, 0
    while True:
        suivant = struct.unpack_from("<I", tampon, debut)[0]
        trouves[struct.unpack_from("<Q", tampon, debut + 80)[0]] = struct.unpack_from("<Q", tampon, debut + 24)[0]
        if not suivant:
            return trouves
        debut += suivant


def fenetres():
    """{processus: [fenêtres]} de celles qu'on voit dans la barre des tâches, même réduites."""
    trouvees, bureau = defaultdict(list), ctypes.WinDLL("dwmapi")

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def voir(fenetre, _):
        poignee = wintypes.HWND(fenetre)
        if _u.IsWindowVisible(poignee) and _u.GetWindowTextLengthW(poignee) and not _u.GetWindow(poignee, 4):
            masquee, numero = ctypes.c_int(), wintypes.DWORD()
            bureau.DwmGetWindowAttribute(poignee, 14, ctypes.byref(masquee), 4)  # appli du Store en sommeil
            if not masquee.value:
                _u.GetWindowThreadProcessId(poignee, ctypes.byref(numero))
                trouvees[numero.value].append(fenetre)
        return True

    _u.EnumWindows(voir, 0)
    return trouvees


def programmes_ouverts(duree=2):
    reseau = Programmes()
    avant, octets_avant, debut = _cycles(), reseau._compteurs(), time.perf_counter()
    time.sleep(duree)
    apres, octets_apres = _cycles(), reseau._compteurs()
    secondes = time.perf_counter() - debut
    vues, sommes, ecrits = fenetres(), defaultdict(lambda: [0, 0, 0, 0]), {}
    for numero, cycles in apres.items():
        chemin = numero and numero != os.getpid() and chemin_de(numero)
        if not chemin:
            continue
        s = sommes[chemin.lower()]
        ecrits[chemin.lower()] = chemin
        s[1] += (cycles - avant.get(numero, cycles)) / secondes
        s[2] += (octets_apres.get(numero, 0) - octets_avant.get(numero, octets_apres.get(numero, 0))) * 8 / 1e6 / secondes
        s[3] += len(vues.get(numero, ()))
    for chemin, mo in memoires():
        if chemin in sommes:
            sommes[chemin][0] += mo
    possible = CYCLES_S * (os.cpu_count() or 1)
    return [Programme(ecrits[c], mo, 100 * cycles / possible if possible else 0, max(0, mbits), n) for c, (mo, cycles, mbits, n) in sommes.items()]


_NAVIGATEUR = "Tes onglets reviennent avec Ctrl + Maj + T quand tu le rouvres."
_LANCEUR = "Garde-le si ton jeu passe par lui."
# (fin du chemin, nom, conseil)
CONNUS = (
    ("\\chrome.exe", "Google Chrome", _NAVIGATEUR),
    ("\\msedge.exe", "Microsoft Edge", _NAVIGATEUR),
    ("\\firefox.exe", "Firefox", _NAVIGATEUR),
    ("\\brave.exe", "Brave", _NAVIGATEUR),
    ("\\opera.exe", "Opera", _NAVIGATEUR),
    ("\\discord.exe", "Discord", "Garde-le si tu parles avec tes amis."),
    ("\\steamwebhelper.exe", "Steam", _LANCEUR),
    ("\\steam.exe", "Steam", _LANCEUR),
    ("\\epicgameslauncher.exe", "Epic Games", _LANCEUR),
    ("\\eadesktop.exe", "EA app", _LANCEUR),
    ("\\battle.net.exe", "Battle.net", _LANCEUR),
    ("\\riotclientservices.exe", "Client Riot", _LANCEUR),
)
# Ni à montrer ni à fermer : Windows, anti-triche, pièces communes à plusieurs programmes, Vigie.
_LAISSER = ("\\windows\\", "\\windows defender\\", "vanguard", "easyanticheat", "battleye", "\\msedgewebview2.exe", "\\nvcontainer.exe", "crashhandler", "\\vigie.exe")


def en_go(mo):
    return f"{mo / 1024:.1f} Go".replace(".", ",") if mo >= 1000 else f"{round(mo)} Mo"


def programmes_lourds(ouverts, jeux):
    """([Ligne], Mo en tout, noms des jeux ouverts) ; ceux qui occupent le processeur d'abord."""
    lignes, en_jeu = [], []
    for p in ouverts:
        bas = p.chemin.lower()
        if any(x in bas for x in _LAISSER):
            continue
        connu = next((x for x in CONNUS if bas.endswith(x[0])), None)
        jeu = None if connu else nom_service(p.chemin, jeux)
        if jeu:
            if p.fenetres:  # sans fenêtre : son anti-triche, ou ce qui guette ses plantages
                en_jeu.append(jeu)
            continue
        if p.mo < LOURD_MO and p.processeur < LOURD_PC and p.mbits < LOURD_MBITS:
            continue
        nom, conseil = (connu[1], connu[2]) if connu else (nom_lisible(p.chemin), "Enregistre ton travail avant.")
        prend = [f"{en_go(p.mo)} de mémoire"]
        if p.processeur >= LOURD_PC:
            prend.append(f"{round(p.processeur)} % du processeur")
        if p.mbits >= LOURD_MBITS:
            prend.append(f"{round(p.mbits)} Mbit/s de ta connexion")
        detail = f"Utilise {' et '.join([', '.join(prend[:-1]), prend[-1]]) if len(prend) > 1 else prend[0]}. {conseil}"
        etat = A_VOIR if p.processeur >= LOURD_PC else NEUTRE
        if p.fenetres:
            lignes.append((p.mo, Ligne(etat, nom, detail, "Fermer", f"faire:fermer\t{p.chemin}")))
        else:
            lignes.append((p.mo, Ligne(etat, nom, f"{detail} Il n'a pas de fenêtre : ferme-le depuis son icône près de l'heure.")))
    lignes.sort(key=lambda x: (x[1].etat, -x[0]))
    return [x for _, x in lignes], sum(mo for mo, _ in lignes), sorted(set(en_jeu))


# ---------------------------------------------------------------- réglages du PC


def reglages_du_pc(liste_ecrans, etat, materiel, portable=False, au_bios=()):
    """([Ligne] à corriger, [phrases] déjà bonnes) : écrans, vitesse de la mémoire et alimentation. `au_bios` : (bouton, lien) vers le réglage de la mémoire."""
    a_corriger, bons = [], []
    for i, e in enumerate(liste_ecrans, 1):
        nom = "Écran" if len(liste_ecrans) == 1 else "Écran principal" if e.principal else f"Écran {i}"
        if e.maximum - e.hz > 1:
            detail = f"Réglé sur {e.hz} images par seconde, alors qu'il peut en afficher {e.maximum}. Si l'image ne revient pas au clic, attends : tout redevient comme avant en 15 secondes."
            a_corriger.append(Ligne(A_VOIR if e.principal else NEUTRE, f"{nom} bridé à {e.hz} Hz", detail, f"Passer à {e.maximum} Hz", f"faire:ecran\t{e.nom} {e.maximum}", note="L'image se coupe une seconde, puis tu confirmes."))
        else:
            bons.append(f"{nom} ({e.largeur} × {e.hauteur}) à son maximum ({e.hz} Hz)")
    barrettes = [(int(x[1] or 0), vitesse_vendue(x[2])) for x in materiel or [] if x[0] == "barrette" and len(x) >= 3 and (x[1] or "0").isdigit()]
    if barrettes and all(v and reelle for reelle, v in barrettes) and not portable:  # le BIOS d'un portable ne le propose pas
        reelle, vendue = min(b[0] for b in barrettes), min(b[1] for b in barrettes)
        # Certains PC donnent la moitié de la vitesse (1800 pour 3600).
        if reelle * 1.05 < vendue and abs(2 * reelle - vendue) > 0.05 * vendue:
            detail = f"Elle est vendue pour {vendue}. Ça s'active dans le BIOS, sous le nom XMP, DOCP ou EXPO. Si le PC devient instable ensuite, remets comme avant."
            a_corriger.append(Ligne(A_VOIR, f"Mémoire bridée : {reelle} au lieu de {vendue}", detail, *au_bios))
        else:
            bons.append("mémoire à sa vitesse normale")
    if etat["batterie"]:
        a_corriger.append(Ligne(A_VOIR, "PC sur batterie", "Il se bride pour l'économiser. Branche-le pour jouer."))
    elif etat.get("economiseur"):
        a_corriger.append(Ligne(A_VOIR, "Économiseur d'énergie activé", "Il ralentit le processeur et ce qui tourne derrière. Coupe-le dans la page qui s'ouvre, ou depuis les réglages rapides, près de l'heure.", "Ouvrir", "ms-settings:powersleep"))
    return a_corriger, bons


# ---------------------------------------------------------------- fermer et rouvrir


def _ouvert(chemin):
    """(tourne encore, ses fenêtres)."""
    miens, vues = [], fenetres()
    numeros, recus = (wintypes.DWORD * 4096)(), wintypes.DWORD()
    ctypes.WinDLL("psapi").EnumProcesses(numeros, ctypes.sizeof(numeros), ctypes.byref(recus))
    for numero in numeros[: recus.value // 4]:
        if chemin_de(numero).lower() == chemin.lower():
            miens.append(numero)
    return bool(miens), [f for n in miens for f in vues.get(n, ())]


def agir(demande):
    """« fermer » ou « ouvrir », tabulation, chemin ; renvoie (réussi, phrase, bouton suivant)."""
    action, chemin = demande.split("\t")
    fermer, ouvrir = ("Fermer", f"faire:fermer\t{chemin}"), ("Rouvrir", f"faire:ouvrir\t{chemin}")
    if action == "ouvrir":
        try:
            os.startfile(chemin)
        except OSError as erreur:
            return False, f"Impossible de le rouvrir : {erreur.strerror}.", ouvrir
        return True, "Rouvert.", fermer
    _, siennes = _ouvert(chemin)
    if siennes and not any([_u.PostMessageW(f, 0x0010, 0, 0) for f in siennes]):  # WM_CLOSE, à toutes
        return False, "Windows a refusé : ce programme a été lancé en administrateur. Ferme-le toi-même."
    fin = time.monotonic() + ATTENDRE_S
    tourne, siennes = _ouvert(chemin)
    while tourne and time.monotonic() < fin:
        time.sleep(0.4)
        tourne, siennes = _ouvert(chemin)
    if siennes:
        return False, "Il ne s'est pas fermé : il te demande peut-être d'enregistrer quelque chose.", ("Réessayer", fermer[1])
    # Une appli du Microsoft Store ne se relance pas par son fichier.
    suite = () if "\\windowsapps\\" in chemin.lower() else (ouvrir,)
    if tourne:
        return True, "Sa fenêtre est fermée, mais il tourne encore. Pour l'arrêter vraiment : clic droit sur son icône près de l'heure, puis Quitter.", *suite
    return True, "Fermé.", *suite
