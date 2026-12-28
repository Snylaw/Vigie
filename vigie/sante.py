"""La santé des disques : ce que chacun dit de lui-même, et ce qu'il faut en penser.

Aucun droit nécessaire : le disque est interrogé sans être ouvert en lecture. Un SSD NVMe répond par son journal de santé, un
disque SATA par sa table « SMART » et ses statistiques, un disque USB par rien. Un disque endormi met quelques secondes à se
réveiller : à lire hors de la fenêtre.
"""

import os
import re
import struct
from collections import namedtuple
from datetime import datetime

import espace
from espace import A_VOIR, BIEN, GRAVE, NEUTRE
from garde import ERREURS, PANNE, SECTEURS, USURE

NVME, SSD, DUR, USB = "SSD NVMe", "SSD", "Disque dur", "Disque USB"
SECTEUR, GIO, MIO_32 = 512, 2**30, 2**25
JOUR = 86400

# `depuis` : quand ses premiers fichiers y ont été mis ; `vie` : % qui reste ; `coupures` : fois où le courant a manqué ; `chaud` : minutes passées
# trop chaud ; `secteurs` : ceux qui sont abîmés ; `alerte` : il signale lui-même un problème. None : il ne le dit pas.
# `numero` : le sien pour Windows ; `releve` : la réponse d'où tout cela vient, que `details` montre en entier ;
# `raid` : il passe par un contrôleur RAID, qui parle à sa place.
Sante = namedtuple("Sante", "genre nom taille lettres depuis vie heures ecrit lu allumages coupures temp chaud reserve erreurs secteurs alerte numero modele releve raid", defaults=[None] * 12 + [False, None, "", b"", False])


def demander(numero, protocole, sorte, valeur, page=0, combien=SECTEUR, a_qui=50):
    """Ce que le disque tient sur lui-même, ou b"" s'il ne le donne pas.

    `protocole` : 2 pour SATA, 3 pour NVMe ; `sorte` : 1 son identité, 2 l'un de ses journaux ; `a_qui` : 50 au disque, 49 à son contrôleur.
    """
    question = struct.pack("<II10I", a_qui, 0, protocole, sorte, valeur, page, 40, combien, 0, 0, 0, 0)
    x = espace._interroger(rf"\\.\PhysicalDrive{numero}", 0x2D1400, question, 48 + combien)
    return x[8 + struct.unpack_from("<I", x, 24)[0] :][:combien] if x else b""


# ---------------------------------------------------------------- SSD NVMe


def lire_nvme(x):
    """{champ: valeur} du journal de santé, ou {} s'il n'a pas de sens."""
    temp = struct.unpack_from("<H", x, 1)[0] - 273 if len(x) >= 200 else 0
    if not 0 < temp < 130:
        return {}
    lu, ecrit, allumages, heures, coupures, erreurs = (int.from_bytes(x[ou : ou + 16], "little") for ou in (32, 48, 112, 128, 144, 160))
    return {
        "vie": max(0, 100 - x[5]), "heures": heures, "ecrit": ecrit * 1000 * SECTEUR, "lu": lu * 1000 * SECTEUR, "allumages": allumages, "coupures": coupures,
        "temp": temp, "chaud": sum(struct.unpack_from("<2I", x, 192)), "reserve": x[3], "erreurs": erreurs, "alerte": bool(x[0] & ~2),  # le bit 1 dit seulement qu'il a chaud
    }  # fmt: skip


# ---------------------------------------------------------------- disques SATA


def lire_table(octets):
    """{numéro: (valeur, brut)} de la table SMART, ou {} si ce n'en est pas une."""
    cases = {}
    for ou in range(2, 362, 12):
        numero, _, valeur, _, brut = struct.unpack_from("<BHBB6s", octets, ou)
        if numero in cases:
            return {}
        if numero:
            cases[numero] = valeur, int.from_bytes(brut, "little")
    return cases if len(cases) >= 4 and cases.keys() & {5, 9, 12} else {}


def lire_statistiques(generale, usure):
    """{champ: valeur} de deux pages que la norme SATA remplit pareil pour toutes les marques. None : le disque ne tient pas ce compte."""

    def compte(page, ou, bits):
        brut = int.from_bytes(page[ou : ou + 8], "little")
        return brut & (1 << bits) - 1 if brut >> 62 == 3 else None  # deux bits : il le connaît, et il est à jour

    ecrit, lu = ((compte(generale, ou, 48) or 0) * SECTEUR for ou in (24, 40))
    return {"heures": compte(generale, 16, 32), "allumages": compte(generale, 8, 32), "ecrit": ecrit, "lu": lu, "use": compte(usure, 8, 8)}


def _statistiques(numero, modele):
    """Windows lit les mêmes pages à chaque démarrage. Sauf d'Intel : deux séries se bloquent à cette question, et leur table suffit."""
    if modele.upper().startswith("INTEL") or not any(demander(numero, 2, 2, 0)[8:10]):  # la liste de ses journaux : le nº 4 est vide
        return {}
    liste = demander(numero, 2, 2, 4)
    presentes = liste[9 : 9 + liste[8]] if liste else b""
    return lire_statistiques(*(x if n in presentes and (x := demander(numero, 2, 2, 4, n))[2:3] == bytes([n]) else b"" for n in (1, 7)))


def _valeur(_, valeur, brut):
    if not valeur and brut <= 1:  # case jamais remplie
        return None
    return valeur if valeur <= 100 else 0  # au-delà de la durée prévue, le compteur repart de 255


def _sur_200(_, valeur, brut):
    return valeur - 100 if 100 <= valeur <= 200 else None


def _brut(_, valeur, brut):
    return brut if brut <= 100 and (brut or valeur < 100) else None  # « 100 » et « 0 » à la fois : case jamais remplie


def _sandisk(nom, _, brut):
    """Trois nombres de 16 bits ; le poids fort de l'un d'eux est le % usé."""
    if not brut:  # case jamais remplie : un quart de ces modèles
        return None
    bas, milieu, haut = brut & 0xFFFF, brut >> 16 & 0xFFFF, brut >> 32
    if re.search(r"SSD [UI]1[01]0|SDSSDP|SDSSDRC", nom):  # en centièmes
        return max(0, 100 - bas // 100)
    if (milieu or haut) and not nom.endswith("-1006"):  # ceux des PC HP les rangent autrement
        return max(0, 100 - (milieu >> 8))
    return max(0, 100 - (bas >> 8)) if bas < 4 or bas > 255 else None  # sinon, un ancien modèle qui compte à l'unité


def _confirmee(_, valeur, brut):
    """D'une marque inconnue : seulement si l'usure et ce qui reste, comptés à part, vont ensemble."""
    return valeur if brut & 0xFF and valeur + (brut & 0xFF) == 100 else None


# Chaque marque range la vie qui reste dans sa propre case, et la compte à sa façon. D'où ce tableau, essayé sur 1 200 relevés réels.
# `qui` : nom du modèle, ou cases qui trahissent la puce ; `vies` : cases où est la vie, que `lire` comprend ; `ecritures` : leurs cases, et leur `unite`.
Famille = namedtuple("Famille", "nom qui vies lire ecritures unite")
_FAMILLES = (
    Famille("silicon", {160, 161, 164, 165, 166, 167}, (169,), _brut, (241,), MIO_32),  # ADATA, Transcend, Kingston KC600…
    Famille("phison", {168, 173, 218, 231}, (231,), _brut, (241,), GIO),  # PNY, Kingston A400, Patriot…
    Famille("sandforce", {171, 172, 177, 181, 182, 230, 231}, (231,), _valeur, (241,), GIO),  # beaucoup de SSD de 2011 à 2014
    Famille("crucial", r"CT\d|CRUCIAL|MICRON|MTFD|M4-CT", (202, 177, 173), _valeur, (246, 241), SECTEUR),
    Famille("samsung", r"SAMSUNG SSD", (177, 173), _valeur, (241,), SECTEUR),
    Famille("samsung", r"SAMSUNG|MZ", (177, 173), _valeur, (), 0),
    Famille("intel", r"INTEL", (233,), _valeur, (241, 225), MIO_32),
    Famille("hynix", r"SK ?HYNIX|HFS|SHGS", (177, 169), _valeur, (241,), GIO),
    Famille("kingston", r"KINGSTON SUV[45]00", (231,), _valeur, (241,), GIO),
    Famille("phison", r"KINGSTON SA400", (231,), _brut, (241,), GIO),
    Famille("sandisk", r"WD|SANDISK|SD[5-9]", (230,), _sandisk, (241,), GIO),
    Famille("toshiba", r"TOSHIBA|THNS|KIOXIA|KSG", (173,), _sur_200, (241,), MIO_32),
    Famille("", {231}, (231,), _confirmee, (), 0),
)


def famille(modele, cases):
    """La ligne du tableau qui convient à ce SSD, ou None."""
    return next((x for x in _FAMILLES if (x.qui <= cases.keys() if isinstance(x.qui, set) else re.match(x.qui, modele.upper()))), None)


def _plausible(use, pleines):
    """Beaucoup de SSD bon marché remplissent cette statistique n'importe comment. Un vrai s'use de 1 % toutes les 2 à 30 écritures complètes."""
    return 2 * use <= pleines <= 30 * (use + 1)


def lire_usure(modele, cases, taille, norme=None):
    """(% de vie qui reste, octets écrits, octets lus) d'un SSD SATA. None pour ce dont on n'est pas sûr. `norme` : ses statistiques."""
    norme = norme or {}
    f, vie, ecrit, lu = famille(modele, cases), None, 0, 0
    if f:
        case = next((i for i in f.vies if i in cases), None)
        vie = case and f.lire(modele.upper(), *cases[case])
        brut = next((cases[i][1] for i in f.ecritures if i in cases), 0)
        unite = f.unite if brut * f.unite < 2e15 else SECTEUR  # plus de 2 000 To : ce modèle compte en secteurs
        if f.unite == MIO_32 and cases.get(167, (0, 0))[1] * taille > 100 * brut * unite:
            unite = GIO  # trop peu pour avoir usé la mémoire à ce point : les puces récentes comptent ainsi
        if f.nom == "sandisk" and modele.endswith("-1006"):
            unite = GIO // 64
        ecrit, lu = brut * unite, cases.get(242, (0, 0))[1] * unite if 241 in f.ecritures else 0
    ecrit, lu, use = ecrit or norme.get("ecrit") or None, lu or norme.get("lu") or None, norme.get("use")
    if use is not None and (f and f.nom == "sandisk" or vie is None and ecrit and taille and _plausible(use, ecrit / taille)):
        vie = max(0, 100 - use)  # chez SanDisk et WD, elle est toujours juste, et leur case ment une fois sur trois
    return vie, ecrit, lu


def lire_sata(genre, modele, taille, x, norme=None):
    """{champ: valeur} d'après la réponse de Windows : 4 octets pour la panne prévue, puis la table. `norme` : ses statistiques, s'il en tient."""
    cases, champs = lire_table(x[4:]), {"alerte": any(x[:4])}
    if not cases:
        return champs
    norme = {k: n for k, n in (norme or {}).items() if k not in ("ecrit", "lu") or n < 20_000 * taille}  # au-delà, il répond n'importe quoi

    def brut(*numeros):
        return next((cases[i][1] for i in numeros if i in cases), 0)

    heures, temp = brut(9) & 0xFFFFFF, brut(194, 190) & 0xFF
    champs |= {"heures": heures if 0 < heures < 150_000 else norme.get("heures"), "allumages": brut(12) or norme.get("allumages"), "temp": temp if 0 < temp < 100 else None}
    if genre == DUR:
        ecrit, lu = (norme.get(k) or brut(i) * SECTEUR or None for k, i in (("ecrit", 241), ("lu", 242)))
        return champs | {"secteurs": (brut(5) & 0xFFFF) + max(n if n < 2**31 else 0 for n in (brut(197), brut(198))), "ecrit": ecrit, "lu": lu}
    vie, ecrit, lu = lire_usure(modele, cases, taille, norme)
    return champs | {"vie": vie, "ecrit": ecrit, "lu": lu, "coupures": brut(174, 235, 192)}


# ---------------------------------------------------------------- interroger


def disques_de(lettre):
    """Les numéros des disques où se trouve ce lecteur : un seul, sauf s'il est réparti. Aucun s'il est dans le nuage."""
    x = espace._interroger(rf"\\.\{lettre}:", 0x560000, b"", 1024)
    return [struct.unpack_from("<I", x, 8 + 24 * i)[0] for i in range(struct.unpack_from("<I", x)[0])] if x else []


def taille_de(numero):
    x = espace._interroger(rf"\\.\PhysicalDrive{numero}", 0x700A0, b"", 256)
    return struct.unpack_from("<Q", x, 24)[0] if x else 0


def fiche_windows(numero):
    """Ce que Windows retient d'un disque, quel que soit son branchement."""
    return espace._interroger(rf"\\.\PhysicalDrive{numero}", 0x2D1400, struct.pack("<II4x", 0, 0), 1024)


def texte(x, ou):
    """Un des textes de cette fiche ; `ou` : 12 la marque, 16 le modèle, 20 le micrologiciel, 24 le numéro de série."""
    debut = struct.unpack_from("<I", x, ou)[0]
    return x[debut:].split(b"\0", 1)[0].decode("ascii", "replace") if debut else ""


def lire_fiche(x):
    """(branchement, modèle) d'après la fiche que Windows tient sur le disque."""
    marque, produit = texte(x, 12), texte(x, 16)
    if marque.strip() in ("", "ATA", "NVMe"):
        marque = ""
    else:  # sur 8 lettres. Pour un disque SATA, ce sont les premières de son modèle : « CT500MX5 », puis « 00SSD1 »
        marque = f"{marque:8}"
    return struct.unpack_from("<I", x, 28)[0], " ".join((marque + produit).split())


# Seagate, Western Digital, Toshiba, Hitachi et Samsung. Leurs SSD ont d'autres noms : ST480FN0021, WDS500G2B0A, THNSNJ256GCSU, SSD 870…
_NOMS_DE_DURS = re.compile(r"ST\d+(?!F[MNP]|HM)[A-Z]{2}|(?:WDC )?(?:WD\d|WUH\d)|(?:TOSHIBA )?(?:DT0\d|HDW[A-Z]\d|M[CDGNQ]0\d)|(?:HGST |HITACHI )?H[DTU][A-Z]\d{5}|SAMSUNG H[DM]\d", re.I)


def a_plateaux(chemin):
    """Un disque dur ? `chemin` : un disque ou un lecteur. Certains contrôleurs RAID, comme celui d'AMD, ne répondent pas à la question : le nom du disque tranche."""
    x = espace._interroger(chemin, 0x2D1400, struct.pack("<II4x", 7, 0), 12)
    if x:
        return bool(x[8])
    x = espace._interroger(chemin, 0x2D1400, struct.pack("<II4x", 0, 0), 1024)
    return bool(x and _NOMS_DE_DURS.match(lire_fiche(x)[1]))


def identite(numero):
    """(genre, modèle, derrière un contrôleur RAID ?), ou None pour une image de disque, qui n'existe pas vraiment."""
    x = fiche_windows(numero)
    branche, modele = lire_fiche(x) if x else (0, "")
    if branche in (14, 15):
        return None
    if branche in (7, 12, 13):  # USB, cartes mémoire
        return USB, modele, False
    if branche == 17:
        return NVME, modele, False
    return DUR if a_plateaux(rf"\\.\PhysicalDrive{numero}") else SSD, modele, branche == 8


_NOMS = (
    (r"(?:Crucial_)?CT\d+([A-Z]+\d+)(P?)SSD.*", lambda m: f"Crucial {m[1]}{' Plus' * len(m[2])}"),
    (r"WDC +(WD[^ -]+).*", r"\1"),
    (r"(ST\d+[^ -]+).*", r"Seagate \1"),
    (r"(?:KINGSTON|SAMSUNG|TOSHIBA|INTEL)(?= )", lambda m: m[0].capitalize()),
    (r"(.+?)[ _-]+[\d.]+ ?[GT]B$", r"\1"),  # la capacité s'affiche à côté
)


def nommer(modele):
    """Un nom qui se reconnaît : « CT500P3SSD8 » ne dit rien à personne."""
    for cherche, remplace in _NOMS:
        if re.match(cherche, modele):
            modele = re.sub(cherche, remplace, modele, count=1)
    return modele


def _premiers_fichiers(lettres):
    """La création du dossier que Windows met d'office sur tout disque qu'il prépare."""
    dates = []
    for lettre in lettres:
        try:
            with os.scandir(f"{lettre}:\\") as contenu:
                dates += [e.stat(follow_symlinks=False).st_birthtime for e in contenu if e.name == "System Volume Information"]
        except OSError:
            pass  # verrouillé, ou débranché entre-temps
    return min((x for x in dates if x > 0), default=None)


def _lire(numero, lettres):
    qui = identite(numero)
    if not qui:
        return None
    (genre, modele, raid), taille, releve = qui, taille_de(numero), demander(numero, 3, 2, 2)
    champs = lire_nvme(releve)
    if champs:  # même derrière un contrôleur RAID, courant sur les portables
        genre = NVME
    elif genre != USB and (releve := espace._interroger(rf"\\.\PhysicalDrive{numero}", 0x2D1100, b"", 4 + SECTEUR)):
        champs = lire_sata(genre, modele, taille, releve, _statistiques(numero, modele))
    return Sante(genre, nommer(modele) or genre, taille, lettres, _premiers_fichiers(lettres), **champs, numero=numero, modele=modele, releve=releve or b"", raid=raid)


def lire():
    """Un Sante par disque, dans l'ordre des lettres."""
    disques = {}
    for lettre in espace.lettres():
        for n in disques_de(lettre):
            if lettre not in disques.setdefault(n, ""):
                disques[n] += lettre
    return [x for n, lettres in disques.items() if (x := _lire(n, lettres))]


# ---------------------------------------------------------------- en penser quelque chose

LONGTEMPS = 10  # ans : au-delà, un chiffre précis serait inventé
RECUL_H = 1000  # avant, ce qu'on y a copié le premier jour compterait trop
SOUTENU = 8  # h par jour : un PC qui sert beaucoup
BEAUCOUP_H = 40_000  # pour un disque dur
COPIE = "garde une copie de tes fichiers importants ailleurs"
MOIS = ("janv.", "févr.", "mars", "avril", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")

# `souci` : ce dont il faut prévenir même sans ouvrir l'écran, (genre, nombre qui monte quand ça empire). Pas la chaleur, qui va et vient.
Verdict = namedtuple("Verdict", "etat phrase souci", defaults=[None])
Case = namedtuple("Case", "nom valeur unite precision alerte", defaults=["", "", False])


def _milliers(n):
    return f"{n:,}".replace(",", "\u202f")


def capacite(octets):
    go = octets / 1e9
    return f"{go / 1000:.2g} To".replace(".", ",") if go >= 995 else f"{round(go)} Go"


def _quantite(octets):
    if octets >= 1e14:
        return f"{_milliers(round(octets / 1e12))} To"
    if octets >= 1e12:
        return f"{octets / 1e12:.1f} To".replace(".", ",")
    return f"{round(octets / 1e9)} Go" if octets >= 1e9 else f"{round(octets / 1e6)} Mo"


def _duree(ans):
    if ans >= LONGTEMPS:
        return f"plus de {LONGTEMPS} ans"
    return f"environ {round(ans)} ans" if ans >= 1.75 else f"environ {max(1, round(ans * 12))} mois"


def par_jour(s, maintenant):
    """Heures d'allumage par jour depuis ses premiers fichiers ; None si la date et le compteur ne vont pas ensemble."""
    jours = (maintenant - s.depuis) / JOUR if s.depuis else 0
    rythme = s.heures / jours if s.heures and jours >= 30 else 0
    return rythme if 0.3 <= rythme <= 24 else None


def annees(s, rythme):
    """Ce qui lui reste à tant d'heures par jour, compté au plus juste ; None s'il est trop tôt pour le dire."""
    if s.vie is None or not s.heures or s.heures < RECUL_H:
        return None
    use = 101 - s.vie  # « 21 % » veut dire « pas encore 22 »
    return s.heures * max(0, 100 - use) / use / rythme / 365


def _reste(s, rythme):
    """La phrase qui le dit. Un rythme faible peut être faux, sur un disque recopié depuis un plus vieux : l'autre calcul suit alors."""
    ans, soutenu = annees(s, rythme), max(rythme, SOUTENU)
    if ans is None:
        return ""
    if annees(s, soutenu) >= LONGTEMPS:
        return f"À {soutenu} h par jour, il en a encore pour {_duree(LONGTEMPS)}."
    return f"À {rythme} h par jour, il en a encore pour {_duree(ans)}{f', et {_duree(annees(s, soutenu))} à {soutenu} h par jour' if rythme < soutenu else ''}."


def _trop_chaud(s):
    return s.temp is not None and s.temp >= (55 if s.genre == DUR else 70)


def juger(s, maintenant):
    copie = COPIE.capitalize()
    if s.alerte:
        return Verdict(GRAVE, "Il signale lui-même un problème grave. Copie tes fichiers importants ailleurs dès maintenant, puis remplace-le.", (PANNE, 1))
    if s.secteurs:
        n = f"{_milliers(s.secteurs)} secteurs abîmés" if s.secteurs > 1 else "Un secteur abîmé"
        return Verdict(A_VOIR, f"{n} : des fichiers peuvent devenir illisibles. {copie}, et remplace-le si ce nombre monte.", (SECTEURS, s.secteurs))
    if s.erreurs:
        return Verdict(A_VOIR, f"Il n'a pas réussi à relire des données, {_milliers(s.erreurs)} fois. {copie}, et remplace-le si ce nombre monte.", (ERREURS, s.erreurs))
    if s.vie == 0:
        return Verdict(A_VOIR, f"Il a dépassé la durée de vie prévue. Il peut encore tenir, mais sans garantie : {COPIE}, et prévois un remplaçant.", (USURE, 4))
    rythme = max(1, round(par_jour(s, maintenant) or SOUTENU))
    ans, reste = annees(s, rythme), _reste(s, rythme)
    if s.vie is not None and (s.vie <= 10 or (ans is not None and ans < 1)):
        debut = "Il arrive au bout de la durée de vie prévue." if s.vie <= 10 else "Il s'use très vite."
        return Verdict(A_VOIR, " ".join(x for x in (debut, reste, f"{copie}, et prévois un remplaçant.") if x), (USURE, 2 if s.vie <= 10 else 1))
    if _trop_chaud(s):
        return Verdict(A_VOIR, "Il est très chaud : ça le ralentit et ça l'use. Vérifie l'aération du boîtier.")
    if s.vie is not None:
        return Verdict(BIEN, f"{'En bonne santé.' if s.vie >= 30 else 'Déjà bien usé, mais il ne signale aucun problème.'} {reste or 'Il est trop récent pour dire combien de temps il tiendra.'}")
    if s.secteurs is not None:
        tourne = ", mais il a déjà beaucoup tourné" if s.heures and s.heures >= BEAUCOUP_H else ""
        return Verdict(BIEN, f"Aucun secteur abîmé{tourne}. Un disque dur ne dit jamais combien de temps il lui reste : {COPIE}.")
    if s.heures:
        return Verdict(BIEN, "Il ne signale aucun problème. Ce modèle ne dit pas combien de vie il lui reste.")
    if s.genre == USB:
        return Verdict(NEUTRE, "Branché en USB, il ne transmet rien de sa santé.")
    return Verdict(NEUTRE, "Il passe par le contrôleur RAID du PC, qui ne transmet pas son état de santé." if s.raid else "Il ne dit rien de sa santé.")


def annoncer(s, verdict, vu):
    """(titre, texte) d'une bulle. `vu` : le nombre que l'utilisateur connaît déjà, 0 s'il ne sait rien."""
    genre, nombre = verdict.souci
    *debut, fin = (f"{x}:" for x in s.lettres)
    disque = f"Le disque de {', '.join(debut)} et {fin}" if debut else f"Ton disque {fin}"
    if genre == PANNE:
        return f"{disque} risque de lâcher", verdict.phrase
    if genre == USURE:  # sa première phrase fait le titre
        titre, _, texte = verdict.phrase.partition(". ")
        return f"{disque} {titre.removeprefix('Il ')}", texte
    if not vu:
        return f"{disque} est à surveiller", verdict.phrase
    quoi = f"{_milliers(nombre)} secteurs abîmés" if genre == SECTEURS else f"Il n'a pas réussi à relire des données {_milliers(nombre)} fois"
    return f"{disque} s'abîme", f"{quoi}, contre {_milliers(vu)} la dernière fois. Copie tes fichiers importants ailleurs dès maintenant, puis remplace-le."


def chiffres(s, maintenant):
    """Ce qui se montre en grand."""
    cases = []
    jours, rythme = (maintenant - s.depuis) / JOUR if s.depuis else 0, par_jour(s, maintenant)
    if s.vie is not None:
        cases.append(Case("Vie restante", str(s.vie), "%", "de la durée prévue", s.vie <= 10))
    if s.secteurs is not None:
        cases.append(Case("Secteurs abîmés", _milliers(s.secteurs), alerte=s.secteurs > 0))
    servi = bool(s.heures) and s.heures > 24 * (jours + 2)  # avant d'être effacé et préparé de nouveau
    if jours > 0 and (rythme or servi or not s.heures or jours < 30):  # sinon, la date vient d'un autre disque, recopié sur celui-ci
        quand = datetime.fromtimestamp(s.depuis)
        cases.append(Case("En service depuis", f"{MOIS[quand.month - 1]} {quand.year}", precision="il avait déjà servi" if servi else "d'après ses fichiers"))
    if s.heures:
        cases.append(Case("Allumé", _milliers(s.heures), "h", f"soit {_milliers(round(s.heures / 24))} jours" if s.heures >= 48 else ""))
    if s.ecrit:
        cases.append(Case("Écrit", *_quantite(s.ecrit).rsplit(" ", 1), f"{_quantite(s.ecrit / jours)} par jour" if rythme else ""))
    if s.temp:
        duree = f"{s.chaud} min" if s.chaud and s.chaud < 120 else f"{_milliers(round((s.chaud or 0) / 60))} h"
        cases.append(Case("Température", str(s.temp), "°C", "" if s.chaud is None else f"trop chaud {duree}" if s.chaud else "jamais trop chaud", _trop_chaud(s)))
    return cases


def precisions(s):
    """Une ligne pour les curieux."""
    dit = []
    if s.allumages:
        brutales = s.coupures and 2 * s.coupures <= s.allumages  # au-delà, il compte aussi les arrêts normaux
        dit.append(f"Démarré {_milliers(s.allumages)} fois" + (f", dont {_milliers(s.coupures)} après une coupure brutale" if brutales else ""))
    if s.lu:
        dit.append(f"{_quantite(s.lu)} lus")
    if s.erreurs == 0:
        dit.append("Aucune erreur de lecture")
    if s.reserve is not None:
        dit.append("Réserve de secours intacte" if s.reserve >= 100 else f"Réserve de secours : {s.reserve} %")
    return " ".join(f"{x}." for x in dit)
