"""Réglages du casque et du micro : ceux de Vigie, ceux de l'utilisateur, et le code qui en fait tenir un dans une ligne à partager.

Tout se calcule ici, sans son ni fenêtre : apo.py les applique, son.py les fait entendre.
"""

import json
import lzma
import math
import re
import zlib
from collections import namedtuple
from pathlib import Path

from demarrage import RESSOURCES

BANDES = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)  # Hz, une par curseur
PLEIN, PAS, LARGEUR = 12, 0.5, 1.41  # dB d'un curseur au plus, d'un cran à l'autre ; « Q » : comme dans la table des casques
COUPES = (0, 80, 100, 120)  # Hz : le grave que le micro n'a pas besoin d'entendre
MOINS, PLUS = -12, 20  # dB : le volume du micro
CASQUE, MICRO = "casque", "micro"
FICHIER, CASQUES = "son.json", "casques.xz"
A_MOI, SANS_NOM, NOM_LONG = "Mon réglage", "Sans nom", 24  # octets
_GUID = re.compile(r"\{[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\}")  # un appareil, pour Windows

Reglage = namedtuple("Reglage", "nom gains volume coupe", defaults=[0, 0])  # `volume` et `coupe` : pour le micro seulement

PLAT = (0,) * len(BANDES)
PRESETS = {  # rangés par usage
    CASQUE: {
        "Jeux": (
            Reglage("Pas et tirs", (-6, -5, -3, -1, 0, 1.5, 3, 4, 2, 0)),
            Reglage("Bruits de pas", (-12, -10, -7, -3, 0, 2, 5, 6, 3, -1)),
            Reglage("Voix des potes", (-4, -3, -2, 0, 1, 2.5, 3, 2, 0, -1)),
            Reglage("Grand spectacle", (5, 4.5, 2, -1, -2.5, -1, 1.5, 3.5, 4, 3.5)),
        ),
        "Musique": (
            Reglage("Musique", (3, 2, 0.5, -0.5, -1, 0, 0.5, 1, 2, 2.5)),
            Reglage("Basses", (6, 5, 3, 0.5, 0, 0, 0, 0, 0, 0)),
            Reglage("Rap", (5, 5.5, 2.5, -1.5, -1, 1, 2, 1.5, 1, 0.5)),
            Reglage("Rock", (2.5, 3, 2.5, 0.5, -1, 1, 3, 3, 1.5, 0)),
            Reglage("Aigus", (0, 0, 0, 0, 0, 0.5, 1.5, 3, 4.5, 5)),
        ),
        "Autres": (
            Reglage("Neutre", PLAT),
            Reglage("Films et séries", (3, 2, 0, -1.5, 0.5, 2.5, 3, 2, 0.5, 0)),
            Reglage("Doux", (0, 0, 0, 0, 0, 0, -1, -2.5, -3.5, -2.5)),
            Reglage("Petit volume", (6, 4, 1.5, 0, 0, 0, -0.5, 0, 2, 4)),  # écouté doucement, l'oreille perd surtout les graves, puis les aigus
        ),
    },
    MICRO: {
        "Ta voix": (
            Reglage("Naturel", PLAT, 0, 80),
            Reglage("Voix claire", (0, 0, 0, -3, -1, 0, 1, 3, 1, 0), 2, 80),
            Reglage("Voix chaude", (0, 1, 3, 1.5, -1, -0.5, 0, 1, 0, -1), 0, 80),
            Reglage("Radio", (0, 0, 3, -1, -2, 0, 1, 3, 2, 0), 0, 80),
            Reglage("Talkie-walkie", (-12, -12, -10, -4, 2, 5, 5, -2, -12, -12), 0, 120),
        ),
        "Corriger": (
            Reglage("Micro trop faible", (0, 0, 0, -1, 0, 0, 1, 1, 0, 0), 10, 100),
            Reglage("Voix étouffée", (0, 0, -2, -4, -2, 0, 2, 4.5, 4, 2), 1, 80),
            Reglage("Adoucir les « s »", (0, 0, 0, 0, 0, 0, 0, -1, -4.5, -3), 0, 80),
            Reglage("Moins de clavier", (0, 0, 0, 0, 0, 0, -1, -3, -6, -8), 0, 120),
        ),
    },
}
LES_TIENS = "Les tiens"  # la rangée des siens, après celles de Vigie


RENOMMES = {"Pas à fond": "Bruits de pas"}  # anciens noms, gardés dans les fichiers des versions d'avant


def presets(ecran):
    return [r for rangee in PRESETS[ecran].values() for r in rangee]


def preset(ecran, nom):
    return next((r for r in presets(ecran) if r.nom == nom), None)


def dire(g):
    """« +1,5 », « −6 » ou « 0 »."""
    return f"{'+' if g > 0 else '−' if g < 0 else ''}{abs(g):g}".replace(".", ",")


def frequence(f):
    return f"{f // 1000}k" if f >= 1000 else str(f)


# ---------------------------------------------------------------- code à partager

LETTRES = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # ni I, ni L, ni O, ni U : se recopie à la main sans se tromper
_CONFONDUES = str.maketrans("OIL", "011")
VERSION = 1


class Refus(ValueError):
    """Ce code ne se lit pas ; son texte dit pourquoi."""


ABIME, PLUS_RECENT = "Ce code est incomplet ou abîmé : recopie-le en entier.", "Ce code vient d'une Vigie plus récente : mets la tienne à jour."


def _controle(lettres):
    n = zlib.crc32(lettres.encode()) & 0xFFFFF
    return "".join(LETTRES[n >> d & 31] for d in (15, 10, 5, 0))


def propre(nom):
    """Un nom sans caractère invisible, et pas trop long pour le code."""
    visible = "".join(c for c in nom if c.isprintable()).strip()
    return visible.encode()[:NOM_LONG].decode(errors="ignore").strip()


def coder(ecran, r):
    bits = f"{VERSION:03b}{ecran == CASQUE:b}{ecran == MICRO:b}" + "".join(f"{round(g / PAS) + 24:06b}" for g in r.gains)
    if ecran == MICRO:
        bits += f"{r.volume - MOINS:06b}{COUPES.index(r.coupe):02b}"
    nom = propre(r.nom).encode()
    bits += f"{len(nom):05b}" + "".join(f"{o:08b}" for o in nom)
    bits += "0" * (-len(bits) % 5)
    lettres = "".join(LETTRES[int(bits[i : i + 5], 2)] for i in range(0, len(bits), 5))
    lettres += _controle(lettres)
    return "-".join(("VIGIE", *(lettres[i : i + 5] for i in range(0, len(lettres), 5))))


def _lire(morceau):
    lettres = "".join(c for c in morceau if c.isalnum()).translate(_CONFONDUES)
    lettres = lettres[: next((i for i, c in enumerate(lettres) if c not in LETTRES), None)]
    bits, place = "".join(f"{LETTRES.index(c):05b}" for c in lettres), 0

    def prendre(combien):
        nonlocal place
        place += combien
        if place > len(bits):
            raise Refus(ABIME)
        return int(bits[place - combien : place], 2)

    def gains():
        lus = tuple((prendre(6) - 24) * PAS for _ in BANDES)
        if max(lus) > PLEIN:
            raise Refus(ABIME)
        return lus

    if prendre(3) != VERSION:
        raise Refus(PLUS_RECENT if len(lettres) > 9 and _controle(lettres[:-4]) == lettres[-4:] else ABIME)
    a_casque, a_micro = prendre(1), prendre(1)
    casque = gains() if a_casque else None
    micro = (gains(), prendre(6) + MOINS, COUPES[prendre(2)]) if a_micro else None
    nom = bytes(prendre(8) for _ in range(prendre(5)))
    fin = -(-place // 5)  # ce qui suit n'en fait pas partie : la fin du message où il était
    if not (casque or micro) or micro and micro[1] > PLUS or _controle(lettres[:fin]) != lettres[fin : fin + 4]:
        raise Refus(ABIME)
    try:
        nom = propre(nom.decode()) or SANS_NOM
    except UnicodeDecodeError:
        raise Refus(ABIME) from None
    return [(e, Reglage(nom, *x)) for e, x in ((CASQUE, casque and (casque,)), (MICRO, micro)) if x]


def lire(texte):
    """[(écran, Reglage)] du premier code trouvé, même au milieu d'un message ; Refus s'il n'y en a pas de bon."""
    raison = Refus(ABIME)
    for morceau in texte.upper().split("VIGIE"):
        try:
            return _lire(morceau)
        except Refus as refus:
            if str(refus) == PLUS_RECENT:
                raison = refus
    raise raison


# ---------------------------------------------------------------- courbe


def cloche(f, gain, taux=48000):
    """Le filtre d'un curseur, tel qu'Equalizer APO le calcule : (b0, b1, b2, a1, a2)."""
    a, w = 10 ** (gain / 40), math.tau * f / taux
    alpha, c = math.sin(w) / (2 * LARGEUR), math.cos(w)
    a0 = 1 + alpha / a
    return (1 + alpha * a) / a0, -2 * c / a0, (1 - alpha * a) / a0, -2 * c / a0, (1 - alpha / a) / a0


def passe_haut(f, taux=48000):
    """Celui qui coupe les bruits graves."""
    w = math.tau * f / taux
    alpha, c = math.sin(w) / math.sqrt(2), math.cos(w)
    a0 = 1 + alpha
    return (1 + c) / 2 / a0, -(1 + c) / a0, (1 + c) / 2 / a0, -2 * c / a0, (1 - alpha) / a0


def reponse(filtres, f, taux=48000):
    """Ce que ces filtres changent à cette fréquence, en dB."""
    z = complex(math.cos(math.tau * f / taux), -math.sin(math.tau * f / taux))
    total = 1.0
    for b0, b1, b2, a1, a2 in filtres:
        total *= abs((b0 + b1 * z + b2 * z * z) / (1 + a1 * z + a2 * z * z))
    return 20 * math.log10(max(total, 1e-9))


def filtres(*rangees, taux=48000):
    """Ceux de ces rangées de curseurs, l'une après l'autre ; un curseur à zéro n'en a pas besoin."""
    return [cloche(f, g, taux) for gains in rangees for f, g in zip(BANDES, gains) if g and f < taux / 2.2]


def filtres_micro(r):
    return ([passe_haut(r.coupe)] if r.coupe else []) + filtres(r.gains)


def marge(suite):
    """Le volume à retirer, en dB, pour que rien ne sature."""
    return max(0.0, *(reponse(suite, 20 * 1000 ** (i / 200)) for i in range(201))) if suite else 0.0


# ---------------------------------------------------------------- défauts des casques


def casques():
    """{nom: dix gains} : ce qui corrige chaque casque mesuré en laboratoire."""
    try:
        return json.loads(lzma.decompress((RESSOURCES / CASQUES).read_bytes(), memlimit=2_000_000))
    except (OSError, ValueError, lzma.LZMAError):
        return {}


# Ce que Windows ajoute au nom d'un casque, et les mots que chaque marque a pour dire « sans fil ».
_BRUIT = set("gaming game chat headset headphones headphone earphones earbuds casque ecouteurs micro stereo usb audio device dongle receiver sound hands free ag the g r tm".split())
_PAREILS = {"lightspeed": "wireless", "hyperspeed": "wireless", "bluetooth": "wireless", "bt": "wireless", "mk": "mark"}


def _mots(nom):
    return re.findall(r"[a-z0-9]+\+?", nom.lower())


def _utiles(nom):
    return [_PAREILS.get(m, m) for m in _mots(nom) if m not in _BRUIT]


def reconnaitre(nom, connus):
    """Le casque de la liste qui porte ce nom dans Windows, ou "" au moindre doute."""
    vus = set(_utiles(nom))
    possibles, memes = [], []
    for x in connus:
        marque, *modele = _utiles(x) or [""]
        if vus <= {marque, *modele} and vus - {marque}:
            possibles.append(x)
            if set(modele) <= vus:  # Windows oublie souvent la marque
                memes.append(x)
    return memes[0] if len(memes) == 1 else possibles[0] if len(possibles) == 1 else ""


def chercher(texte, connus, combien=8):
    """Les casques dont le nom contient tous les mots tapés, même à moitié ; ceux qui les ont en entier d'abord."""
    voulus = _mots(texte)
    if not voulus:
        return []
    trouves = []
    for x in connus:
        mots = _mots(x)
        if all(any(m.startswith(v) for m in mots) for v in voulus):
            trouves.append((sum(v not in mots for v in voulus), len(x), x))
    return [x for *_, x in sorted(trouves)[:combien]]


# ---------------------------------------------------------------- ce que l'utilisateur a choisi


def a_jour(ecran, r):
    """Un réglage de Vigie venu d'une version d'avant prend son nom d'aujourd'hui ; un réglage perso qui portait déjà ce nom-là en change, sinon il ne se choisirait plus."""
    neuf = preset(ecran, RENOMMES.get(r.nom, r.nom))
    if not neuf or r[1:] == neuf[1:]:
        return neuf or r
    return r._replace(nom=f"{r.nom} (à toi)") if r.nom in RENOMMES.values() else r


# Les réglages en service, et celui de Vigie qui les remplace au besoin. Pour le micro : ne pas toucher à une voix sans qu'on le demande.
PLACES = {"jeu": (CASQUE, "Pas et tirs"), "reste": (CASQUE, "Musique"), "micro": (MICRO, "Naturel")}


class Choix:
    """Gardé dans son.json ; chaque réglage y est écrit comme son code à partager, donc relu avec les mêmes contrôles."""

    def __init__(self, dossier):
        self.chemin = Path(dossier) / FICHIER
        try:
            x = json.loads(self.chemin.read_text("utf-8"))
        except (OSError, ValueError):
            x = {}
        x = x if isinstance(x, dict) else {}
        miens = x.get("miens")
        miens = {e: [r for c in (miens if isinstance(miens, list) else ()) if (r := self._un(c, e))] for e in (CASQUE, MICRO)}
        self.miens = {e: [a_jour(e, r) for r in siens] for e, siens in miens.items()}
        for place, (ecran, sinon) in PLACES.items():
            r = self._un(x.get(place), ecran)
            r = a_jour(ecran, r) if r in miens[ecran] else r
            setattr(self, place, preset(ecran, RENOMMES.get(r.nom, r.nom) if r else sinon) or r)
        self.auto = x.get("auto") is not False  # changer tout seul en jeu
        self.modele = x["modele"] if isinstance(x.get("modele"), str) else None  # le casque mesuré qui est le sien ; None : pas encore cherché
        self.corriger = x.get("corriger") is not False  # les défauts de ce casque-là
        appareils = x.get("appareils")
        appareils = appareils if isinstance(appareils, dict) else {}
        self.appareils = {e: a for e in (CASQUE, MICRO) if isinstance(a := appareils.get(e), str) and _GUID.fullmatch(a)}  # ceux que Vigie règle
        self.actif = x.get("actif") is not False  # l'interrupteur de l'écran Son
        self.suivait = x.get("suivait") is True  # éteint : Equalizer APO suivait-il Vigie juste avant ?
        self.partage = self._partage(x.get("partage"))  # [actif, volume pour soi, volume pour les autres, sortie choisie ou None] des partages Discord, ou None

    @staticmethod
    def _un(code, ecran):
        try:
            return next((r for e, r in lire(code) if e == ecran), None) if isinstance(code, str) else None
        except Refus:
            return None

    @staticmethod
    def _partage(x):
        bon = isinstance(x, list) and len(x) == 4 and type(x[0]) is bool and all(type(v) in (int, float) and 0 <= v <= 1 for v in x[1:3]) and isinstance(x[3], str | None)
        return x if bon else None

    def garder(self):
        x = {place: coder(ecran, getattr(self, place)) for place, (ecran, _) in PLACES.items()} | {
            "miens": [coder(e, r) for e in (CASQUE, MICRO) for r in self.miens[e]],
            "auto": self.auto, "modele": self.modele, "corriger": self.corriger, "appareils": self.appareils, "partage": self.partage,
            "actif": self.actif, "suivait": self.suivait,
        }  # fmt: skip
        neuf = self.chemin.with_suffix(".tmp")
        neuf.write_text(json.dumps(x, ensure_ascii=False, indent=1), "utf-8")
        neuf.replace(self.chemin)

    def du_casque(self, en_jeu):
        return self.jeu if self.auto and en_jeu else self.reste

    def correction(self, connus=None):
        """Les dix gains qui effacent les défauts du casque, ou aucun."""
        if not self.corriger or not self.modele:
            return PLAT
        return (casques() if connus is None else connus).get(self.modele, PLAT)

    def tous(self, ecran):
        return [*presets(ecran), *self.miens[ecran]]

    def trouver(self, ecran, nom):
        return next((r for r in self.tous(ecran) if r.nom == nom), None)

    def ajouter(self, ecran, r):
        """Remplace celui du même nom, partout où il sert."""
        self.miens[ecran] = [*(x for x in self.miens[ecran] if x.nom != r.nom), r]
        self._remplacer(ecran, lambda x: x.nom == r.nom, lambda _: r)

    def retirer(self, ecran, r):
        """Partout où il sert. Celui des jeux et celui du reste du temps peuvent être deux « Mon réglage » différents : seul celui-ci s'en va."""
        self.miens[ecran] = [x for x in self.miens[ecran] if x.nom != r.nom]
        self._remplacer(ecran, lambda x: x == r if r.nom == A_MOI else x.nom == r.nom, lambda sinon: preset(ecran, sinon))

    def _remplacer(self, ecran, lequel, par):
        for place, (e, sinon) in PLACES.items():
            if e == ecran and lequel(getattr(self, place)):
                setattr(self, place, par(sinon))

    def recevoir(self, ecran, r):
        """Ajoute un réglage reçu sans jamais écraser les siens ; rend celui qui est gardé."""
        r = a_jour(ecran, r)
        if r in self.tous(ecran):
            return r
        nom, n = r.nom, 1
        while nom == A_MOI or self.trouver(ecran, nom):
            suite = " (reçu)" if n == 1 else f" (reçu {n})"
            nom, n = r.nom.encode()[: NOM_LONG - len(suite.encode())].decode(errors="ignore").strip() + suite, n + 1
        r = r._replace(nom=nom)
        self.ajouter(ecran, r)
        return r
