"""Les pièces de ce PC, telles que Windows et le BIOS les décrivent, reconnues dans le petit catalogue (pieces.py).

Tout est lu, rien n'est modifié, et rien ne demande les droits d'administrateur. L'alimentation, le boîtier et le ventirad ne se
voient pas : c'est l'utilisateur qui les indique, dans l'écran Config.
"""

import ctypes
import re
import struct
from collections import namedtuple

import espace
import materiel
import photo
import pieces
from jeu import ecrans
from performances import CarteGraphique

TOUR, PORTABLE, COMPACT = "tour", "portable", "compact"  # `COMPACT` : tout-en-un et mini PC, où ni le processeur ni la carte graphique ne se changent
_PORTABLES, _COMPACTS = {8, 9, 10, 11, 14, 30, 31, 32}, {13, 16, 34, 35, 36}
_SORTES = {0x18: "DDR3", 0x1A: "DDR4", 0x1D: "DDR3", 0x1E: "DDR4", 0x22: "DDR5", 0x23: "DDR5"}
_SOUDEES, _PETITES = {0x1B, 0x1C, 0x1D, 0x1E, 0x23}, 0x0D  # sortes de mémoire toujours soudées ; format des barrettes de portable
_CHIPSET = re.compile(r"(?<![A-Z0-9])(?:GA-?)?(?:A(?=[BX]\d))?((?:[ABHQXZ]|TRX|WRX)\d{2,3}E?)(?![0-9])", re.I)  # « AB350M » : un B350
_PETITE_CARTE = re.compile(r"ITX|(?<![A-Z0-9])[ABHQXZ]\d{2,3}E?-?I(?![A-Z0-9])", re.I)
MARQUES_FERMEES = re.compile(r"^(?:hp|hewlett|dell|alienware|lenovo|acer|medion|fujitsu|packard|huawei|samsung)", re.I)  # leur carte mère, leur alimentation et leur boîtier ne suivent pas les formats courants

Barrettes = namedtuple("Barrettes", "go sorte vitesse places petites soudees")  # `places` : Go de chaque emplacement, 0 s'il est vide
Disque = namedtuple("Disque", "genre taille libre lettres windows")  # `genre` : « SSD NVMe », « SSD » ou « Disque dur »
Mere = namedtuple("Mere", "nom marque chipset mini bios fermee")  # `mini` : format mini-ITX ; `bios` : date, ou None ; `fermee` : d'un PC de grande marque
Pc = namedtuple("Pc", "forme cpu_nom cpu gpu_nom gpu gpu_go mere memoire disques ecran")  # `cpu`, `gpu` : du catalogue, None s'il ne les connaît pas ; `ecran` : (largeur, hauteur, images par seconde)

_COURTS = re.compile(r"\b(?:technology|co\.?|ltd\.?|inc\.?|corp\.?|corporation|computer|international|micro-star|system manufacturer|to be filled by o\.e\.m\.)|[,()]", re.I)
_MARQUES = {"asustek": "ASUS", "asus": "ASUS", "micro-star": "MSI", "msi": "MSI", "gigabyte": "Gigabyte", "asrock": "ASRock", "hewlett": "HP", "hp": "HP", "dell": "Dell", "lenovo": "Lenovo", "acer": "Acer", "biostar": "Biostar", "medion": "Medion"}


# ---------------------------------------------------------------- mémoire et châssis


def lire_barrettes(table):
    places, vitesses, sortes, petites, soudees = [], [], [], False, False
    for x in photo.fiches_du_bios(table, 17):
        if len(x) < 21:
            continue
        (taille,), format_, sorte = struct.unpack_from("<H", x, 12), x[14], x[18]
        if taille == 0x7FFF and len(x) >= 32:
            mo = struct.unpack_from("<I", x, 28)[0] & 0x7FFFFFFF
        else:
            mo = 0 if taille in (0, 0xFFFF) else (taille & 0x7FFF) >> 10 if taille & 0x8000 else taille
        if mo and sorte not in _SORTES:  # la petite mémoire du BIOS lui-même, ou une sorte trop ancienne
            if sorte in (0x09, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11) and mo < 512:
                continue
        places.append(round(mo / 1024) if mo >= 1024 or not mo else mo / 1024)
        if mo:
            sortes.append(_SORTES.get(sorte, ""))
            petites |= format_ == _PETITES
            soudees |= sorte in _SOUDEES or format_ in (0x05, 0x0B, 0x10)  # des puces, pas une barrette
            if len(x) >= 34 and 0 < (v := struct.unpack_from("<H", x, 32)[0]) < 0xFFFF:
                vitesses.append(v)
    return Barrettes(sum(places), next((s for s in sortes if s), ""), min(vitesses, default=None), places, petites, soudees)


def lire_forme(table, sur_batterie):
    genres = [x[5] & 0x7F for x in photo.fiches_du_bios(table, 3) if len(x) > 5]
    if any(g in _PORTABLES for g in genres):
        return PORTABLE
    if any(g in _COMPACTS for g in genres):
        return COMPACT
    # Un onduleur branché en USB passe pour une batterie : elle ne compte que si le BIOS ne dit pas que c'est une tour.
    return PORTABLE if sur_batterie and not any(g in (3, 4, 5, 6, 7) for g in genres) else TOUR


def _batterie():
    x = ctypes.create_string_buffer(12)
    ctypes.WinDLL("kernel32").GetSystemPowerStatus(x)
    return x.raw[1] not in (128, 255)


# ---------------------------------------------------------------- carte mère


def lire_mere(x, systeme=""):
    """`x` : ce que rend materiel.carte_mere() ; `systeme` : la marque du PC entier."""
    marque = next((nom for debut, nom in _MARQUES.items() if x.marque.lower().startswith(debut)), " ".join(_COURTS.sub(" ", x.marque).split()))
    trouve = _CHIPSET.search(x.modele)
    chipset = trouve[1].upper() if trouve else ""
    fermee = bool(MARQUES_FERMEES.match(x.marque) or MARQUES_FERMEES.match(systeme)) and not chipset
    return Mere(" ".join(x.modele.split()), marque, chipset, bool(_PETITE_CARTE.search(x.modele)), x.bios, fermee)


# ---------------------------------------------------------------- disques


def _numero(lettre):
    """Le disque où se trouve ce lecteur."""
    ou = espace._interroger(rf"\\.\{lettre}:", 0x560000, b"", 64)
    return struct.unpack_from("<I", ou, 8)[0] if ou else None


def _genre(numero):
    """« SSD NVMe », « SSD », « Disque dur », ou None pour un disque branché en USB."""
    chemin = rf"\\.\PhysicalDrive{numero}"
    fiche = espace._interroger(chemin, 0x2D1400, struct.pack("<II4x", 0, 0), 1024)
    branche = struct.unpack_from("<I", fiche, 28)[0] if fiche else 0
    if branche in (7, 12, 13):  # USB, cartes mémoire
        return None
    if branche == 17:
        return "SSD NVMe"
    plateaux = espace._interroger(chemin, 0x2D1400, struct.pack("<II4x", 7, 0), 12)
    return "Disque dur" if plateaux and plateaux[8] else "SSD"


def _taille(numero):
    x = espace._interroger(rf"\\.\PhysicalDrive{numero}", 0x700A0, b"", 256)
    return struct.unpack_from("<Q", x, 24)[0] if x else 0


def lire_disques(volumes, windows, numero=_numero, genre=_genre, taille=_taille):
    """Un Disque par disque interne, celui de Windows d'abord. `volumes` : ce que rend espace.disques()."""
    par_disque = {}
    for v in volumes:
        n = numero(v.lettre)
        if n is not None:
            par_disque.setdefault(n, []).append(v)
    trouves = []
    for n, siens in par_disque.items():
        if sorte := genre(n):
            lettres = "".join(v.lettre for v in siens)
            trouves.append(Disque(sorte, max(taille(n), sum(v.taille for v in siens)), sum(v.libre for v in siens), lettres, windows in lettres))
    return sorted(trouves, key=lambda d: (not d.windows, d.lettres))


# ---------------------------------------------------------------- ensemble


def trop_vieux(nom, memoire):
    """Un processeur d'avant le catalogue, qui commence en 2011 : compté parmi les plus faibles, sur une carte mère qui n'accepte plus rien de neuf."""
    return None if memoire.sorte in ("DDR4", "DDR5") else pieces.Cpu(pieces.nom_cpu(nom), "", 4, 95, False, None, 14.0, None)


def lire(catalogue):
    """Le Pc. Quelques dizaines de millisecondes : à appeler hors de la fenêtre."""
    import os

    table = photo.table_du_bios()
    carte = CarteGraphique()
    carte.fermer()
    go = carte.total / 2**30
    bios = materiel._valeurs(r"HARDWARE\DESCRIPTION\System\BIOS")
    cpu_nom = materiel.processeur().nom
    principal = next(iter(ecrans()), None)
    memoire, forme = lire_barrettes(table), lire_forme(table, _batterie())
    return Pc(
        forme,
        pieces.nom_cpu(cpu_nom),
        pieces.trouver_cpu(catalogue, cpu_nom) or trop_vieux(cpu_nom, memoire),
        pieces.nom_gpu(carte.nom),
        pieces.trouver_gpu(catalogue, carte.nom, go),
        round(go),
        lire_mere(materiel.carte_mere(), str(bios.get("SystemManufacturer", ""))),
        memoire,
        lire_disques(espace.disques(), os.environ["SystemDrive"][0]),
        (principal.largeur, principal.hauteur, principal.hz) if principal else (1920, 1080, 60),
    )
