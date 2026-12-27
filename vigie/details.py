"""Tout ce qu'un disque dit de lui-même, pour qui veut le détail : son identité, son branchement, puis chacun de ses compteurs.

Aucun droit nécessaire : c'est le relevé de `sante`, montré en entier, et ce que le disque répond quand on lui demande qui il est. Seuls manquent
les seuils d'un disque SATA, que Windows réserve à l'administrateur. Le numéro de série désigne ce disque entre tous : il n'est écrit nulle part,
et ne se montre que sur demande.
"""

import ctypes
import struct
from collections import namedtuple

import espace
import materiel
import sante
from sante import DUR, GIO, MIO_32, NVME, USB, _milliers, _quantite

Info = namedtuple("Info", "nom valeur secret", defaults=[False])
# `alerte` : ce qui rend le disque « à surveiller » ; `actuel` et `pire` : ses notes, s'il est en SATA.
Compteur = namedtuple("Compteur", "numero nom valeur alerte actuel pire", defaults=[False, None, None])
Details = namedtuple("Details", "infos compteurs note")  # `note` : de quoi lire les compteurs

INCONNU = "Propre au fabricant"
_DISQUES, _PCI = "53f56307-b6bf-11d0-94f2-00a0c91efb8b", "3ab22e31-8264-4b4e-9af5-a8d2d8e33e62"
_SATA = {1: "1,5 Gb/s", 2: "3 Gb/s", 3: "6 Gb/s"}
_NORMES = {4: "ATA-4", 5: "ATA-5", 6: "ATA-6", 7: "ATA-7", 8: "ATA8-ACS", 9: "ACS-2", 10: "ACS-3", 11: "ACS-4", 12: "ACS-5", 13: "ACS-6"}
_FORMATS = {1: "5,25 pouces", 2: "3,5 pouces", 3: "2,5 pouces", 4: "1,8 pouce", 6: "mSATA", 7: "M.2"}


def _noms(texte):
    """{numéro: nom}, écrits « 05 Blocs remplacés » comme dans les autres logiciels, qui les comptent en hexadécimal."""
    return {int(x[:2], 16): x[3:] for x in texte.split(" ; ")}


_COMMUNS = _noms("01 Taux d'erreurs de lecture ; 09 Heures allumé ; 0C Démarrages ; B8 Erreurs de transfert internes ; BB Erreurs non corrigées ; BC Délais dépassés ; BE Température ; C2 Température ; C3 Corrections d'erreurs ; C4 Opérations de remplacement ; C5 Secteurs en attente ; C6 Secteurs illisibles ; C7 Erreurs de câble ; F1 Total écrit ; F2 Total lu ; FA Lectures recommencées")
_DUR = _COMMUNS | _noms("02 Débit ; 03 Temps de lancement ; 04 Démarrages du moteur ; 05 Secteurs remplacés ; 07 Taux d'erreurs de positionnement ; 08 Temps de positionnement ; 0A Lancements ratés ; 0B Réglages recommencés ; 0D Erreurs de lecture passagères ; 16 Niveau d'hélium ; BD Écritures têtes trop hautes ; BF Chocs ressentis ; C0 Têtes rangées en urgence ; C1 Rangements des têtes ; C8 Taux d'erreurs d'écriture ; C9 Erreurs de lecture passagères ; CA Erreurs de repérage des données ; DE Heures têtes sorties ; DF Chargements des têtes ratés ; E1 Rangements des têtes ; F0 Heures têtes sorties ; FE Chutes détectées")
_SSD = _COMMUNS | _noms("05 Blocs remplacés ; AB Échecs d'écriture ; AC Échecs d'effacement ; AD Effacements en moyenne ; AE Coupures brutales ; AF Échecs d'écriture, pire puce ; B0 Échecs d'effacement, pire puce ; B1 Usure de la mémoire ; B2 Réserve utilisée, pire puce ; B3 Réserve utilisée ; B4 Réserve restante ; B5 Échecs d'écriture ; B6 Échecs d'effacement ; C0 Coupures brutales ; E7 Vie restante ; E8 Réserve restante")
# Le même numéro change de sens d'une marque à l'autre. Ceux qui manquent ici n'ont pas de sens sûr : mieux vaut le dire.
_PROPRES = {
    "silicon": "94 Effacements rapides au total ; 95 Effacements rapides au maximum ; 96 Effacements rapides au minimum ; 97 Effacements rapides en moyenne ; 9F Erreurs de mémoire vive corrigées ; A0 Secteurs illisibles ; A1 Blocs de réserve ; A3 Blocs défectueux d'origine ; A4 Effacements au total ; A5 Effacements au maximum ; A6 Effacements au minimum ; A7 Effacements en moyenne ; A8 Effacements prévus par bloc ; A9 Vie restante ; B2 Blocs devenus défectueux ; F5 Écrit dans la mémoire",
    "phison": "A7 Protection en écriture ; A8 Erreurs de liaison SATA ; AA Blocs défectueux ; DA Erreurs de câble ; E9 Écrit dans la mémoire ; F4 Effacements en moyenne ; F5 Effacements au maximum ; F6 Effacements au total",
    "sandforce": "B1 Écart d'usure entre blocs ; BD Température ; C3 Erreurs non corrigées ; C9 Erreurs de lecture non corrigées ; CC Corrections d'erreurs",
    "crucial": "AA Blocs devenus défectueux ; B4 Blocs de réserve ; B5 Écritures mal alignées ; B7 Baisses de vitesse du câble ; B8 Corrections d'erreurs ; BD Blocs défectueux d'origine ; CA Vie restante ; CE Taux d'erreurs d'écriture ; D2 Données reconstruites ; F6 Total écrit ; F7 Pages écrites par le PC ; F8 Pages écrites par le SSD lui-même",
    "samsung": "AA Réserve restante, pire puce ; B1 Effacements en moyenne ; B7 Blocs défectueux ; EB Coupures brutales ; F3 Baisses de vitesse du câble ; F9 Écrit dans la mémoire",
    "intel": "AA Réserve restante ; AF Condensateur de secours ; B7 Baisses de vitesse du câble ; E1 Total écrit ; E9 Vie restante ; EA Ralentissements dus à la chaleur ; F3 Écrit dans la mémoire ; F9 Écrit dans la mémoire",
    "hynix": "64 Effacements au total ; A8 Effacements au minimum ; A9 Effacements au maximum ; B1 Effacements en moyenne ; B4 Blocs de réserve ; CC Corrections d'erreurs ; D4 Erreurs de liaison SATA",
    "kingston": "AA Blocs de réserve ; C9 Erreurs de lecture non corrigées ; CC Corrections d'erreurs",
    "sandisk": "A5 Effacements au total ; A6 Effacements au minimum ; A7 Blocs défectueux d'origine, par puce ; A8 Effacements au maximum ; A9 Blocs défectueux ; AA Blocs devenus défectueux ; AD Effacements en moyenne ; D4 Erreurs de liaison SATA ; E6 Vie restante ; E9 Écrit dans la mémoire ; F4 Ralentissements dus à la chaleur",
    "toshiba": "A7 Protection en écriture ; A8 Erreurs de liaison SATA ; A9 Blocs défectueux ; AD Vie restante",
    "apple": "AE Total lu ; AF Total écrit",
}
_VOLUMES = {("silicon", 245): MIO_32, ("phison", 233): GIO, ("samsung", 249): GIO, ("intel", 243): MIO_32, ("intel", 249): GIO, ("sandisk", 233): GIO, ("apple", 174): 2**20, ("apple", 175): 2**20}


# ---------------------------------------------------------------- qui il est


def _texte(x):
    return " ".join("".join(chr(c) if 32 < c < 127 else " " for c in x).split())


def lire_nvme(x):
    """[Info] d'après l'identité d'un SSD NVMe, 4096 octets."""
    if len(x) < 528 or not any(x):
        return []
    version = struct.unpack_from("<I", x, 80)[0]
    fonctions = ("S.M.A.R.T.", "TRIM" if x[520] & 4 else "", "cache d'écriture" if x[525] & 1 else "")
    chaud, critique = (n - 273 if 300 < n < 473 else None for n in struct.unpack_from("<2H", x, 266))
    return [
        Info("Micrologiciel", _texte(x[64:72])),
        Info("Numéro de série", _texte(x[4:24]), True),
        Info("Norme", f"NVMe {version >> 16}.{version >> 8 & 255}" if version else "NVMe"),
        Info("Fonctions", ", ".join(filter(None, fonctions))),
        Info("Trop chaud", chaud and f"à partir de {chaud} °C{f', critique à {critique} °C' if critique else ''}"),
    ]


def _vitesse(mots):
    """« SATA 6 Gb/s », et ce qu'il saurait faire si le câble ou la prise le freine."""
    sait, actuelle = mots[76], _SATA.get(mots[77] >> 1 & 7)
    au_mieux = _SATA.get(max((n for n in _SATA if sait >> n & 1), default=0)) if sait != 0xFFFF else None
    if not au_mieux:
        return ""
    return f"SATA {au_mieux}{' au maximum' if not actuelle else ''}" if actuelle in (None, au_mieux) else f"SATA {actuelle} (il sait aller à {au_mieux})"


def lire_sata(x):
    """[Info] d'après l'identité d'un disque SATA, 512 octets."""
    if len(x) != 512 or not any(x):
        return []
    mots = struct.unpack("<256H", x)
    envers = struct.pack(">256H", *mots)  # les textes y sont écrits deux lettres à l'envers
    dits = mots[83] >> 14 == 1  # sinon, la liste de ses fonctions n'est pas remplie
    fonctions = (
        ("S.M.A.R.T.", dits and mots[82] & 1), ("NCQ", mots[76] not in (0, 0xFFFF) and mots[76] & 0x100), ("TRIM", mots[169] != 0xFFFF and mots[169] & 1), ("DevSleep", mots[78] != 0xFFFF and mots[78] & 0x100),
        ("cache d'écriture", dits and mots[82] & 0x20), ("économie d'énergie", dits and mots[83] & 8), ("réglage du bruit", dits and mots[83] & 0x200),
    )  # fmt: skip
    norme = max((n for n in _NORMES if mots[80] >> n & 1), default=0) if mots[80] != 0xFFFF else 0
    return [
        Info("Micrologiciel", _texte(envers[46:54])),
        Info("Numéro de série", _texte(envers[20:40]), True),
        Info("Branchement", _vitesse(mots)),
        Info("Norme", _NORMES.get(norme, "")),
        Info("Fonctions", ", ".join(nom for nom, oui in fonctions if oui)),
        Info("Format", _FORMATS.get(mots[168] & 15, "")),
        Info("Vitesse de rotation", f"{_milliers(mots[217])} tours par minute" if 0x400 < mots[217] < 0xFFFF else ""),
    ]


def _lien(numero):
    """Le branchement d'un SSD NVMe : « PCIe 4.0 ×4 », et ce qu'il saurait faire si sa place le freine. Rien derrière un contrôleur RAID, qui le cache."""
    c, guid, n = ctypes.WinDLL("cfgmgr32"), ctypes.create_string_buffer(materiel.octets(_DISQUES), 16), ctypes.c_uint()
    c.CM_Get_Device_Interface_List_SizeW(ctypes.byref(n), guid, None, 0)
    liste = ctypes.create_unicode_buffer(max(n.value, 1))
    if c.CM_Get_Device_Interface_ListW(guid, None, liste, n, 0) != 0:
        return ""
    for chemin in filter(None, liste[:].split("\0")):
        x = espace._interroger(chemin, 0x2D1080, b"", 12)
        if x and struct.unpack_from("<I", x, 4)[0] == numero:
            break
    else:
        return ""
    disque, controleur = ctypes.c_uint(), ctypes.c_uint()
    nom = chemin[4:].rsplit("#", 1)[0].replace("#", "\\")  # « \\?\scsi#disk…#5&…#{…} »
    if c.CM_Locate_DevNodeW(ctypes.byref(disque), nom, 0) != 0 or c.CM_Get_Parent(ctypes.byref(controleur), disque, 0) != 0:
        return ""
    genre, sorte, va, voies, sait, au_mieux = (int.from_bytes(materiel._propriete(c, controleur, _PCI, k) or b"", "little") for k in (3, 4, 9, 10, 11, 12))
    return dire_lien(va, voies, sait, au_mieux) if (genre, sorte) == (1, 8) else ""


def dire_lien(va, voies, sait, au_mieux):
    if not 1 <= va <= 9 or not voies:
        return ""
    freine = (sait, au_mieux) != (va, voies) and sait >= va and au_mieux >= voies
    return f"PCIe {va}.0 ×{voies}{f' (il sait aller en PCIe {sait}.0 ×{au_mieux})' if freine else ''}"


def _infos(s):
    dites = []
    if s.genre == NVME:
        dites = lire_nvme(sante.demander(s.numero, 3, 1, 1, combien=4096, a_qui=49))
    elif s.genre != USB:
        dites = lire_sata(sante.demander(s.numero, 2, 1, 0))
    if not dites and (x := sante.fiche_windows(s.numero)):  # il ne répond pas à cette question : ce que Windows en a retenu
        dites = [Info("Micrologiciel", " ".join(sante.texte(x, 20).split())), Info("Numéro de série", " ".join(sante.texte(x, 24).split()), True)]
    if s.genre == NVME:
        dites.insert(2, Info("Branchement", _lien(s.numero)))
    return [x for x in (Info("Modèle", s.modele), *dites) if x.valeur]


# ---------------------------------------------------------------- ses compteurs

_CRITIQUE = ("réserve épuisée", "trop chaud", "mémoire abîmée", "écriture bloquée", "secours en panne", "mémoire protégée en panne")


def _duree(minutes):
    return f"{minutes} min" if minutes < 120 else f"{_milliers(round(minutes / 60))} h"


def compteurs_nvme(s):
    """[Compteur] du journal de santé d'un SSD NVMe. Mêmes numéros que CrystalDiskInfo : la norme n'en donne pas."""
    x = s.releve.ljust(232, b"\0")
    grand = lambda ou: int.from_bytes(x[ou : ou + 16], "little")
    petit = lambda ou: struct.unpack_from("<I", x, ou)[0]
    alertes = [nom for i, nom in enumerate(_CRITIQUE) if x[0] >> i & 1]
    lignes = [
        ("Alerte critique", ", ".join(alertes).capitalize() or ("Oui" if x[0] else "Aucune"), x[0]),
        ("Température", f"{s.temp} °C", sante._trop_chaud(s)),
        ("Réserve de secours", f"{x[3]} %", x[3] < x[4]),
        ("Seuil d'alerte de la réserve", f"{x[4]} %"),
        ("Usure", f"{x[5]} %", x[5] >= 90),
        ("Total lu", _quantite(grand(32) * 512_000)),
        ("Total écrit", _quantite(grand(48) * 512_000)),
        ("Lectures demandées", _milliers(grand(64))),
        ("Écritures demandées", _milliers(grand(80))),
        ("Temps passé à travailler", _duree(grand(96))),
        ("Démarrages", _milliers(grand(112))),
        ("Heures allumé", f"{_milliers(grand(128))} h"),
        ("Coupures brutales", _milliers(grand(144))),
        ("Erreurs de données", _milliers(grand(160)), grand(160)),
        ("Entrées du journal d'erreurs", _milliers(grand(176))),
        ("Temps passé trop chaud", _duree(petit(192))),
        ("Temps passé en chaleur critique", _duree(petit(196))),
    ]
    trouves = [Compteur(n, nom, valeur, bool(alerte)) for n, (nom, valeur, *reste) in enumerate(lignes, 1) for alerte in (reste or [0])]
    sondes = struct.unpack_from("<8H", x, 200)
    trouves += [Compteur(0x12 + i, f"Sonde de température {i + 1}", f"{n - 273} °C") for i, n in enumerate(sondes) if n > 273]
    return trouves + [
        Compteur(0x1A, "Ralentissements légers dus à la chaleur", _milliers(petit(216))),
        Compteur(0x1B, "Ralentissements forts dus à la chaleur", _milliers(petit(220))),
        Compteur(0x1C, "Temps ralenti légèrement", _duree(petit(224) // 60)),
        Compteur(0x1D, "Temps ralenti fortement", _duree(petit(228) // 60)),
    ]


def compteurs_sata(s):
    """[Compteur] de la table SMART d'un disque SATA, dans son ordre à lui."""
    x = s.releve[4:]
    cases = sante.lire_table(x) if len(x) >= 362 else {}
    f = sante.famille(s.modele, cases) if s.genre != DUR else None
    marque = f.nom if f else "apple" if s.modele.upper().startswith("APPLE") else ""
    noms = _DUR if s.genre == DUR else _SSD | (_noms(_PROPRES[marque]) if marque else {})
    ecritures = f.ecritures if f and f.ecritures else (241,)

    def valeur(numero, brut):
        if numero == 9 or s.genre == DUR and numero in (222, 240):
            return f"{_milliers(brut & 0xFFFFFF)} h"
        if noms.get(numero) == "Température" and 0 < brut & 0xFF < 130:
            return f"{brut & 0xFF} °C"
        if numero in ecritures and s.ecrit:
            return _quantite(s.ecrit)
        if numero == 242 and s.lu:
            return _quantite(s.lu)
        if noms.get(numero) == "Vie restante" and (s.vie is not None or not brut):  # chaque marque l'écrit à sa façon : `sante` l'a déjà comprise
            return "non rempli" if s.vie is None else f"{s.vie} %"
        if (marque, numero) in _VOLUMES:
            return _quantite(brut * _VOLUMES[marque, numero])
        # Certains fabricants rangent trois nombres dans la même case.
        trois = sorted((brut & 0xFFFF, brut >> 16 & 0xFFFF, brut >> 32))
        if numero == 173 and brut > 0xFFFF:  # le moins usé, la moyenne, le plus usé, dans un ordre qui change
            return _milliers(trois[1])
        if (marque, numero) == ("phison", 170):  # ceux d'origine, ceux venus depuis
            return _milliers(sum(trois))
        if s.genre == DUR and numero in (3, 5, 188, 196):  # le compte d'abord ; au-dessus, des précisions propres à la marque
            return _milliers(brut & 0xFFFF)
        melange = brut > (0xFFFF if s.genre == DUR and numero in (1, 7, 195) else 10**8) and numero not in (241, 242, 247, 248, 250)
        return f"{brut:012X}" if melange else _milliers(brut)

    lignes = []
    for ou in range(2, 362, 12) if cases else ():
        numero, _, note, pire, brut = struct.unpack_from("<BHBB6s", x, ou)
        if numero:
            brut = int.from_bytes(brut, "little")
            abime = s.genre == DUR and (numero == 5 and brut & 0xFFFF or numero in (197, 198) and 0 < brut < 2**31)
            lignes.append(Compteur(numero, noms.get(numero, INCONNU), valeur(numero, brut), bool(abime), note, pire))
    return lignes


def _note(compteurs):
    if not compteurs:
        return ""
    if compteurs[0].actuel is None:
        inconnues = any(x.numero == 0x0F and x.valeur != "0" for x in compteurs)
        return "Les entrées du journal d'erreurs sont presque toujours des demandes que ce modèle ne connaît pas : c'est sans gravité." if inconnues else ""
    code = next((f" Une valeur comme {x.valeur} mélange plusieurs nombres : regarde plutôt sa note." for x in compteurs if len(x.valeur) == 12 and x.valeur.isalnum()), "")
    return f"« Actuel » est une note donnée par le fabricant : elle part de 100, 200 ou 253 et baisse quand ça s'abîme. « Pire » est la plus basse jamais atteinte.{code}"


def lire(s):
    """Les Details d'un disque que `sante` vient de lire."""
    compteurs = compteurs_nvme(s) if s.genre == NVME and s.releve else compteurs_sata(s)
    return Details(_infos(s), compteurs, _note(compteurs))
