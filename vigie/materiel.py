"""Ce que Windows sait du matériel, quelle que soit sa marque : cartes graphiques, écrans, processeur, carte mère.

Tout est lu, rien n'est modifié, et rien ne demande les droits d'administrateur.
"""

import ctypes
import os
import re
import struct
import winreg
from collections import namedtuple
from datetime import datetime

CarteGraphique = namedtuple("CarteGraphique", "nom voies voies_max fenetre_mo")  # None : illisible
Processeur = namedtuple("Processeur", "nom famille modele microcode")
CarteMere = namedtuple("CarteMere", "marque modele bios")  # `bios` : date de sa version, ou None

_AFFICHAGE = "{4d36e968-e325-11ce-bfc1-08002be10318}"
_NOM = "a45c254e-df1c-4efd-8020-67d146a850e0", 2
_VOIES, _VOIES_MAX = (("3ab22e31-8264-4b4e-9af5-a8d2d8e33e62", n) for n in (10, 12))


def octets(guid):
    """Un GUID écrit en toutes lettres, comme Windows le range en mémoire."""
    a, b, c, *fin = guid.strip("{}").split("-")
    return struct.pack("<IHH", int(a, 16), int(b, 16), int(c, 16)) + bytes.fromhex("".join(fin))


def _valeurs(chemin):
    """{nom: valeur} d'une clé commune à tout le PC, {} si elle n'existe pas."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, chemin) as cle:
            return dict(winreg.EnumValue(cle, i)[:2] for i in range(winreg.QueryInfoKey(cle)[1]))
    except OSError:
        return {}


# ---------------------------------------------------------------- cartes graphiques


def _propriete(c, appareil, guid, numero):
    genre, tampon, taille = ctypes.c_uint(), ctypes.create_string_buffer(512), ctypes.c_uint(512)
    cle = ctypes.create_string_buffer(octets(guid) + struct.pack("<I", numero), 20)
    return tampon.raw[: taille.value] if c.CM_Get_DevNode_PropertyW(appareil, cle, ctypes.byref(genre), tampon, ctypes.byref(taille), 0) == 0 else None


def _fenetre(c, appareil):
    """Le plus grand morceau de sa mémoire que le processeur voit d'un coup, en Mo ; None si Windows ne le dit pas."""
    plus_grand, fiche = 0, ctypes.c_void_p()
    if c.CM_Get_First_Log_Conf(ctypes.byref(fiche), appareil, 2) != 0:  # ce qui lui est attribué
        return None
    for genre in (1, 7):  # mémoire ordinaire, puis au-delà de 4 Go
        ici = ctypes.c_void_p()
        encore = c.CM_Get_Next_Res_Des(ctypes.byref(ici), fiche, genre, None, 0) == 0
        while encore:
            taille = ctypes.c_uint()
            c.CM_Get_Res_Des_Data_Size(ctypes.byref(taille), ici, 0)
            tampon = ctypes.create_string_buffer(max(taille.value, 24))
            if c.CM_Get_Res_Des_Data(ici, tampon, taille, 0) == 0:
                debut, fin = struct.unpack_from("<QQ", tampon, 8)
                plus_grand = max(plus_grand, fin - debut + 1)
            suivant = ctypes.c_void_p()
            encore = c.CM_Get_Next_Res_Des(ctypes.byref(suivant), ici, genre, None, 0) == 0
            c.CM_Free_Res_Des_Handle(ici)
            ici = suivant
    c.CM_Free_Log_Conf_Handle(fiche)
    return plus_grand >> 20 or None


_AMD, _INTEL = "PCI\\VEN_1002", "PCI\\VEN_8086"


def _bord(c, appareil, identifiant):
    """Le bout de la carte côté carte mère : celles d'AMD ont un aiguillage à l'intérieur, toujours à pleine vitesse, lui."""
    while identifiant.startswith(_AMD):
        parent, nom = ctypes.c_uint(), ctypes.create_unicode_buffer(256)
        if c.CM_Get_Parent(ctypes.byref(parent), appareil, 0) != 0 or c.CM_Get_Device_IDW(parent, nom, 256, 0) != 0 or not nom.value.startswith(_AMD):
            break
        appareil = parent
    return appareil


def cartes_graphiques():
    """[CarteGraphique] présentes, de toutes marques."""
    c, taille = ctypes.WinDLL("cfgmgr32"), ctypes.c_uint()
    c.CM_Get_Device_ID_List_SizeW(ctypes.byref(taille), _AFFICHAGE, 0x300)  # de cette classe, présentes
    liste = ctypes.create_unicode_buffer(max(taille.value, 1))
    if c.CM_Get_Device_ID_ListW(_AFFICHAGE, liste, taille, 0x300) != 0:
        return []
    trouvees = []
    for identifiant in filter(None, liste[:].split("\0")):
        appareil = ctypes.c_uint()
        if not identifiant.startswith("PCI") or c.CM_Locate_DevNodeW(ctypes.byref(appareil), identifiant, 0) != 0:
            continue
        nom = (_propriete(c, appareil, *_NOM) or b"").decode("utf-16-le", "replace").strip("\0")
        # Une carte Intel Arc a le même aiguillage, mais porte la marque de la carte mère : impossible de les distinguer.
        bord = None if identifiant.startswith(_INTEL) else _bord(c, appareil, identifiant)
        voies = [struct.unpack("<I", v)[0] if bord is not None and (v := _propriete(c, bord, *x)) and len(v) == 4 else None for x in (_VOIES, _VOIES_MAX)]
        trouvees.append(CarteGraphique(nom, *voies, _fenetre(c, appareil)))
    return trouvees


# ---------------------------------------------------------------- écrans


def _rythmes(x, debut, pas):
    """(largeur, hauteur, images par seconde) des réglages détaillés d'une fiche d'écran, 18 octets chacun."""
    for i in range(debut, len(x) - 17, pas):
        points = struct.unpack_from("<H", x, i)[0] * 10000
        if not points:  # fin de la liste, ou un texte
            continue
        l, h = x[i + 2] | (x[i + 4] & 0xF0) << 4, x[i + 5] | (x[i + 7] & 0xF0) << 4
        total = (l + (x[i + 3] | (x[i + 4] & 0x0F) << 8)) * (h + (x[i + 6] | (x[i + 7] & 0x0F) << 8))
        if total and not x[i + 17] & 0x80:  # ni les images entrelacées
            yield l, h, points / total


def _rythmes_recents(x):
    """Les mêmes, dans le bloc que les écrans rapides ajoutent à leur fiche (DisplayID)."""
    i = 5
    while i + 3 <= len(x) and x[i + 2]:
        genre, longueur = x[i], x[i + 2]
        for j in range(i + 3, min(i + 3 + longueur, len(x)) - 19, 20) if genre in (0x03, 0x22) else ():
            points = (int.from_bytes(x[j : j + 3], "little") + 1) * (10000 if genre == 3 else 1000)
            l, noir_l, h, noir_h = (struct.unpack_from("<H", x, j + n)[0] + 1 for n in (4, 6, 12, 14))
            if not x[j + 3] & 0x10:
                yield l, h, points / ((l + noir_l) * (h + noir_h))
        i += 3 + longueur


def lire_fiche(x):
    """((largeur, hauteur) de l'écran, images par seconde qu'il annonce dans cette taille) d'après sa fiche (EDID)."""
    if len(x) < 128:
        return (0, 0), 0
    trouves = list(_rythmes(x[:126], 54, 18))
    taille = trouves[0][:2] if trouves else (0, 0)
    for i in range(128, len(x) - 127, 128):
        bloc = x[i : i + 127]
        if bloc[0] == 2 and bloc[2] >= 4:
            trouves += _rythmes(bloc, bloc[2], 18)
        elif bloc[0] == 0x70:
            trouves += _rythmes_recents(bloc)
    # Certains écrans mettent leur taille la plus courante en premier, et pas la plus grande.
    taille = max([taille, *(t[:2] for t in trouves)], key=lambda t: t[0] * t[1])
    return taille, round(max((hz for l, h, hz in trouves if (l, h) == taille), default=0))


def fiches_des_ecrans():
    """{nom de l'écran pour Windows (\\\\.\\DISPLAY1): ce que rend lire_fiche()}."""
    from jeu import _Affichage, _u

    fiches, i = {}, 0
    a, ecran = (_Affichage(taille=ctypes.sizeof(_Affichage)) for _ in range(2))
    while _u.EnumDisplayDevicesW(None, i, ctypes.byref(a), 0):
        i += 1
        if a.etat & 1 and _u.EnumDisplayDevicesW(a.nom, 0, ctypes.byref(ecran), 1):  # 1 : son chemin complet
            morceaux = ecran.id.split("#")
            if len(morceaux) > 2:
                fiche = _valeurs(rf"SYSTEM\CurrentControlSet\Enum\DISPLAY\{morceaux[1]}\{morceaux[2]}\Device Parameters").get("EDID")
                if fiche:
                    fiches[a.nom] = lire_fiche(fiche)
    return fiches


# ---------------------------------------------------------------- processeur et carte mère


def processeur():
    x = _valeurs(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
    numeros = re.search(r"Family (\d+) Model (\d+)", x.get("Identifier", ""))
    revision = x.get("Update Revision")
    microcode = None
    if isinstance(revision, bytes) and len(revision) >= 8:
        microcode = max(struct.unpack_from("<2I", revision))  # chez Intel les 4 derniers octets, chez AMD les 4 premiers
    return Processeur(" ".join(x.get("ProcessorNameString", "").split()), *(map(int, numeros.groups()) if numeros else (0, 0)), microcode)


def carte_mere():
    x = _valeurs(r"HARDWARE\DESCRIPTION\System\BIOS")
    try:
        date = datetime.strptime(x.get("BIOSReleaseDate", ""), "%m/%d/%Y")
    except ValueError:
        date = None
    return CarteMere(x.get("BaseBoardManufacturer", ""), x.get("BaseBoardProduct", ""), date)


def service(nom):
    """Comment ce service démarre (2 : tout seul, 3 : à la demande, 4 : interdit) ; None s'il n'est pas installé."""
    return _valeurs(rf"SYSTEM\CurrentControlSet\Services\{nom}").get("Start")


# ---------------------------------------------------------------- ce qui bride


def vitesse_du_cable(index):
    """Mbit/s de la carte réseau n° `index`, ou None."""
    ligne = ctypes.create_string_buffer(860)
    struct.pack_into("<I", ligne, 512, index or 0)
    if not index or ctypes.WinDLL("iphlpapi").GetIfEntry(ligne) != 0:
        return None
    return struct.unpack_from("<I", ligne, 524)[0] // 1_000_000 or None


RIVATUNER = r"%ProgramFiles(x86)%\RivaTuner Statistics Server\Profiles\Global"


def limite_de_rivatuner(chemin=RIVATUNER):
    """Images par seconde que RivaTuner (livré avec MSI Afterburner) autorise à tous les jeux ; 0 : pas de limite."""
    try:
        with open(os.path.expandvars(chemin), encoding="utf-8", errors="replace") as f:
            trouve = re.search(r"(?mi)^\s*Limit\s*=\s*(\d+)", f.read())
    except OSError:
        return 0
    return int(trouve[1]) if trouve else 0


# ---------------------------------------------------------------- dans le BIOS

MARQUES = {"asus": "ASUS", "micro-star": "MSI", "msi": "MSI", "gigabyte": "Gigabyte", "asrock": "ASRock"}
# Les mêmes réglages, là où chaque marque les range.
ETAPES = {
    "memoire": {
        "ASUS": "F7 pour le mode avancé, puis « Ai Tweaker » (ou « Extreme Tweaker ») : mets « Ai Overclock Tuner » sur XMP, DOCP ou EXPO.",
        "MSI": "en haut à gauche de l'écran, clique sur XMP, A-XMP ou EXPO, et choisis le profil 1.",
        "Gigabyte": "F2 pour le mode avancé, puis « Tweaker » : mets « Extreme Memory Profile (X.M.P.) » ou « XMP/EXPO Profile » sur Profile 1.",
        "ASRock": "F6 pour le mode avancé, puis « OC Tweaker » : mets « Load XMP Setting » (ou « DRAM Profile Setting ») sur XMP ou EXPO.",
    },
    "bar": {
        "ASUS": "F7 pour le mode avancé. Dans « Boot », « CSM » : mets « Launch CSM » sur Disabled. Dans « Advanced », « PCI Subsystem Settings » : mets « Above 4G Decoding » sur Enabled, et « Re-Size BAR Support » sur Auto ou Enabled.",
        "MSI": "F7 pour le mode avancé, puis « Settings », « Advanced », « PCI Subsystem Settings » : mets « Above 4G memory » et « Re-Size BAR Support » sur Enabled.",
        "Gigabyte": "F2 pour le mode avancé. Dans « Boot », mets « CSM Support » sur Disabled. Dans « Settings », « IO Ports » : mets « Above 4G Decoding » sur Enabled, et « Re-Size BAR Support » sur Auto.",
        "ASRock": "F6 pour le mode avancé. Dans « Boot », mets « CSM » sur Disabled. Dans « Advanced », « Chipset Configuration » : mets « Above 4G Decoding », puis « C.A.M. », sur Enabled.",
    },
}


def etapes(quoi, marque):
    """Où trouver ce réglage dans le BIOS de cette marque de carte mère ; "" si on ne sait pas."""
    nom = next((n for debut, n in MARQUES.items() if marque.lower().startswith(debut)), "")
    return ETAPES[quoi].get(nom, "")
