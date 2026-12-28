"""Le petit catalogue de l'écran Composants : ce que valent les processeurs et les cartes graphiques, ce qui entre dans chaque boîtier, et le prix du neuf.

Il est livré avec Vigie (pieces.xz), et une copie plus fraîche est prise sur internet quand l'écran s'ouvre (maj.py).
Une ligne de texte par pièce, des noms et des nombres, tous vérifiés à la lecture : rien de ce fichier n'est exécuté.
Il est assemblé par catalogue/assembler.py.
"""

import lzma
import re
from collections import namedtuple
from pathlib import Path

import demarrage

FICHIER = "pieces.xz"
FORMAT = "1"
TAILLE_MAX = 4_000_000  # octets une fois déplié : dix fois ce qu'il pèse
TITRE = "vigie-pieces"

Cpu = namedtuple("Cpu", "nom prise coeurs watts livre sortie puissance prix")  # `livre` : avec son ventirad ; `sortie` : « 2024-11 » ; `prix` None : ne se vend plus neuf
Gpu = namedtuple("Gpu", "nom go watts conseille court full_hd qhd prix")  # `go` 0 : intégrée au processeur ; `conseille` : watts de l'alimentation ; `court` : en mm, une sur dix l'est encore plus
Boitier = namedtuple("Boitier", "nom carte ventirad")  # en mm, au plus ; None : inconnu
Piece = namedtuple("Piece", "genre cle nom prix")
Catalogue = namedtuple("Catalogue", "edition releve cpu gpu pieces")  # `releve` : date des prix


class Invalide(ValueError):
    """Ce fichier n'est pas un catalogue que cette version de Vigie sait lire."""


# ---------------------------------------------------------------- noms

_MARQUES = re.compile(r"\((?:r|tm)\)|[®™\ufffd]|\bprocessor\b|\bcpu\b|\bapu\b|\boem/tray\b", re.I)
_INTEL_ULTRA = re.compile(r"core ultra ([3579]) (\d{3}[a-z]*)( plus)?\b", re.I)
_INTEL = re.compile(r"core i([3579])[- ]*(\d{3,5}[a-z0-9]*)", re.I)
_RYZEN = re.compile(r"ryzen ([3579]) (?:pro )?(\d{4}[a-z0-9]*)", re.I)
_THREADRIPPER = re.compile(r"ryzen threadripper (pro )?(\d{4}[a-z0-9]*)", re.I)
_XEON = re.compile(r"xeon (e[357]?)[- ](\d{4}[a-z]*)( v\d)?", re.I)
_FX = re.compile(r"\bfx[- ]*(\d{4}e?)\b", re.I)
_ENTREE = re.compile(r"(pentium|celeron|athlon)(?: (gold|silver|x4))? (g?e?\d{3,5}[a-z]*)", re.I)


def nom_cpu(brut):
    """« 12th Gen Intel(R) Core(TM) i7-12700K » et « Intel Core i7 12700K OEM/Tray » : tous les deux « Core i7-12700K »."""
    x = " ".join(_MARQUES.sub(" ", brut).split())
    if m := _INTEL_ULTRA.search(x):
        return f"Core Ultra {m[1]} {m[2].upper()}{' Plus' if m[3] else ''}"
    if m := _INTEL.search(x):
        return f"Core i{m[1]}-{m[2].upper()}"
    if m := _THREADRIPPER.search(x):
        return f"Ryzen Threadripper {'PRO ' if m[1] else ''}{m[2].upper()}"
    if m := _RYZEN.search(x):
        return f"Ryzen {m[1]} {m[2].upper()}"
    if m := _XEON.search(x):
        return f"Xeon {m[1].upper()}-{m[2].upper()}{(m[3] or '').lower()}"
    if m := _FX.search(x):
        return f"FX-{m[1].upper()}"
    if m := _ENTREE.search(x):
        return " ".join(y for y in (m[1].capitalize(), (m[2] or "").capitalize(), m[3].upper()) if y)
    return re.sub(r"^(?:amd|intel) | with radeon.*$| \d+-core.*$| @.*$", "", x, flags=re.I).strip()


_BRUIT = re.compile(r"\((?:r|tm)\)|[®™\ufffd]|\bnvidia\b|\bamd\b|\bintel\b|\bati\b|\bseries\b|\blhr\b|\bgddr\w+\b|\b2048sp\b|/550\b", re.I)


def nom_gpu(brut):
    """« Radeon (TM) RX 480 Graphics » : « Radeon RX 480 » ; « NVIDIA GeForce GTX 1060 6GB » : « GeForce GTX 1060 »."""
    x = " ".join(_BRUIT.sub(" ", brut).split())
    x = re.sub(r"\s+\d+ ?gb?\b", "", x, flags=re.I)
    x = re.sub(r"\bRX(?=\d)", "RX ", x)  # « RX550 »
    if re.search(r"\b(?:RTX|GTX|RX \d|R9 \d|Arc [AB]\d|TITAN|RX Vega \d)", x, re.I):  # « Radeon Graphics » et « UHD Graphics 630 » gardent le leur
        x = re.sub(r"\s+graphics\b.*$", "", x, flags=re.I)
    x = re.sub(r"^radeon rx vega$", "Radeon RX Vega 56", x, flags=re.I)  # Windows ne dit pas laquelle : la plus lente des deux
    return re.sub(r"\bsuper\b", "SUPER", x, flags=re.I)


def _simple(texte):
    return re.sub(r"[^a-z0-9]+", " ", texte.lower()).strip()


# ---------------------------------------------------------------- lecture


def _nom(x):
    if not 1 <= len(x) <= 70 or not x.isprintable():
        raise Invalide(x[:80])
    return x


def _entier(mini, maxi):
    def lire(x):
        n = int(x)
        if not mini <= n <= maxi:
            raise Invalide(x[:20])
        return n

    return lire


def _nombre(x):
    n = float(x)
    if not 0 < n <= 1000:
        raise Invalide(x[:20])
    return n


def _mois(x):
    if not re.fullmatch(r"20\d\d-(?:0[1-9]|1[0-2])", x):
        raise Invalide(x[:20])
    return x


def _ou_rien(lire):
    return lambda x: lire(x) if x else None


_PRIX = _ou_rien(_entier(1, 50000))
# genre de la ligne : (ce qu'elle décrit, comment lire chaque colonne)
LIGNES = {
    "c": (Cpu, (_nom, _nom, _entier(1, 128), _entier(1, 1000), lambda x: _entier(0, 1)(x) == 1, _ou_rien(_mois), _ou_rien(_nombre), _PRIX)),
    "g": (Gpu, (_nom, _entier(0, 512), _ou_rien(_entier(1, 2000)), _ou_rien(_entier(100, 3000)), _ou_rien(_entier(50, 900)), _ou_rien(_nombre), _ou_rien(_nombre), _PRIX)),
    "b": (Boitier, (_nom, _ou_rien(_entier(50, 1500)), _ou_rien(_entier(20, 500)))),
    "p": (Piece, (_nom, _nom, _nom, _entier(1, 50000))),
}


# Ce qu'il faut toujours pouvoir ajouter à un PC : un catalogue sans l'une de ces pièces est refusé.
INDISPENSABLES = [("memoire", f"{sorte} {go}") for sorte in ("DDR4", "DDR5") for go in (16, 32, 64)] + [("carte", x) for x in ("AM4 DDR4", "AM5 DDR5", "LGA1700 DDR4", "LGA1700 DDR5", "LGA1851 DDR5")]


def deplier(octets):
    """Le texte du catalogue, sans jamais déplier plus que prévu."""
    try:
        fichier = lzma.LZMADecompressor(memlimit=8_000_000)
        x = fichier.decompress(octets, TAILLE_MAX)
        if not fichier.eof:
            raise Invalide("coupé, ou trop gros")
        return x.decode("utf-8")
    except (lzma.LZMAError, EOFError, UnicodeDecodeError) as e:
        raise Invalide(str(e)) from None


def entete(texte):
    """(édition, date des prix) : deux dates qui se comparent comme du texte."""
    titre, format_, edition, releve, *_ = [*texte[:200].split("\n", 1)[0].split("|"), "", "", "", ""]
    if (titre, format_) != (TITRE, FORMAT) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", edition) or not re.fullmatch(r"\d{4}-\d\d-\d\d", releve):
        raise Invalide("en-tête")
    return edition, releve


def _lignes(texte, genres):
    for x in texte.split("\n")[1:]:
        genre, _, reste = x.partition("|")
        if genre in genres:  # une autre lettre : pour une version de Vigie plus récente
            fiche, colonnes = LIGNES[genre]
            valeurs = reste.split("|")
            if len(valeurs) != len(colonnes):
                raise Invalide(x[:80])
            try:
                yield genre, fiche(*(lire(v) for lire, v in zip(colonnes, valeurs)))
            except ValueError as e:
                raise Invalide(str(e)) from None


def lire(texte):
    """Le Catalogue, sans les boîtiers : ils ne servent qu'à chercher(), et sont les plus nombreux."""
    edition, releve = entete(texte)
    cpu, gpu, pieces = {}, {}, {}
    for genre, x in _lignes(texte, "cgp"):
        if genre == "c":
            cpu[x.nom] = x
        elif genre == "g":
            gpu[x.nom, x.go] = x
        else:
            pieces[x.genre, x.cle] = x
    if not cpu or not gpu or any(x not in pieces for x in INDISPENSABLES) or not {"alimentation", "ventirad", "disque"} <= {genre for genre, _ in pieces}:
        raise Invalide("incomplet")
    return Catalogue(edition, releve, cpu, gpu, pieces)


def verifier(octets):
    """L'édition de ce catalogue ; Invalide si une seule de ses lignes ne se lit pas."""
    texte = deplier(octets)
    for _ in _lignes(texte, "b"):
        pass
    return lire(texte).edition


def _texte(dossier):
    """Le plus récent des deux : celui livré avec Vigie, celui pris sur internet."""
    trouves = []
    for chemin in (demarrage.RESSOURCES / FICHIER, Path(dossier) / FICHIER):
        try:
            texte = deplier(chemin.read_bytes())
            trouves.append((entete(texte), texte))
        except (OSError, Invalide):
            pass  # pas encore téléchargé, ou d'un autre format
    if not trouves:
        raise Invalide("absent")
    return max(trouves)[1]


def charger(dossier):
    """`dossier` : où Vigie range ce qu'elle a noté."""
    return lire(_texte(dossier))


def edition(dossier):
    return entete(_texte(dossier))[0]


def chercher_boitiers(dossier, demande, combien=6):
    """Les Boitier dont le nom contient tous les mots demandés, les plus courts d'abord."""
    mots = _simple(demande).split()
    if not mots:
        return []
    trouves = []
    for _, x in _lignes(_texte(dossier), "b"):
        nom = f" {_simple(x.nom)}"
        if all(m in nom for m in mots) or "".join(mots) in nom.replace(" ", ""):
            milieux = sum(f" {m}" not in nom for m in mots)  # « h510 » : le NZXT H510 avant le Deepcool CH510
            trouves.append((milieux, len(x.nom), x.nom, x))
    return [x[-1] for x in sorted(trouves, key=lambda y: y[:3])[:combien]]


# ---------------------------------------------------------------- retrouver


_NUMERO = re.compile(r"(.*?)(\d{3,5})([A-Z0-9]*)( Plus| v\d)?")
_DE_PORTABLE = re.compile(r"(?:H|U|P|M|Y)[A-Z]*|G\d")


def trouver_cpu(catalogue, brut):
    """Ce processeur, ou à défaut le plus proche de la même génération : un i5-10505 vaut un i5-10500."""
    nom = nom_cpu(brut)
    if exact := catalogue.cpu.get(nom):
        return exact
    m = _NUMERO.fullmatch(nom)
    if not m or _DE_PORTABLE.fullmatch(m[3]):
        return None
    numero, saut, proches = int(m[2]), 100 if len(m[2]) == 3 or "Xeon" in nom else 1000, []
    for x in catalogue.cpu.values():
        y = _NUMERO.fullmatch(x.nom)
        if y and x.puissance and (y[1], y[4]) == (m[1], m[4]) and int(y[2]) // saut == numero // saut and "X3D" not in x.nom:
            proches.append((abs(int(y[2]) - numero), y[3] != m[3], x))
    return min(proches, key=lambda x: x[:2])[2]._replace(nom=nom, prix=None) if proches else None


def trouver_gpu(catalogue, brut, go):
    """La carte de ce nom dont la mémoire est la plus proche de `go`."""
    nom = nom_gpu(brut).lower()
    siennes = [x for (n, _), x in catalogue.gpu.items() if n.lower() == nom]
    return min(siennes, key=lambda x: abs(x.go - (go or 0)), default=None)
