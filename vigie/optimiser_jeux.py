"""Règle l'image des jeux en un clic, dans leurs propres fichiers, et sait tout remettre.

Vigie n'écrit que des valeurs que le menu du jeu propose, quand il est fermé, et seulement pour baisser : ce que
le joueur a déjà mis plus bas ne remonte jamais. Textures, netteté et anticrénelage ne bougent pas.
Une copie du fichier d'avant est gardée à côté des journaux.
"""

import json
import os
import re
import shutil
import time
from collections import namedtuple
from datetime import datetime, timedelta

import reglages_jeux
from jeu import NEUTRE, Ligne, ecrans
from performances import FIL, GPU, PLAFOND, PROCESSEUR
from programmes import chemin_de

EQUILIBRE, IMAGES = "equilibre", "images"
NIVEAUX = {"": "Mes réglages", EQUILIBRE: "Équilibré", IMAGES: "Fluidité max"}
LIGNES = 8
# `lignes` : un jeu chacune, avec ses niveaux ; `ensemble` : ceux qu'on peut passer ensemble en Équilibré ; `ailleurs` : à régler dans leur menu ; `legers` : [phrases] de ceux qui n'ont rien à baisser.
Jeux = namedtuple("Jeux", "lignes ensemble ailleurs legers")
AUCUN = Jeux([], [], [], [])

# Où se trouve la valeur d'un réglage, selon la forme du fichier.
_SOURCE = r'("setting\.{}"\s+")([^"]*)'
FORMES = {
    "unreal": r"(?im)^({}=)([^\r\n]*)",
    "minecraft": r"(?m)^({}:)([^\r\n]*)",
    "gta": r'(<{} value=")([^"]*)',
    "roblox": r'(name="{}">)([^<]*)',
    "robrun": r'("{}":)("[^"]*"|[^,}}]+)',
    **dict.fromkeys(("apex", "cs2", "deadlock"), _SOURCE),
}
# genre : {réglage: (le plus haut permis en Équilibré, en Fluidité max, ce que c'est)}. None : laissé tel quel.
# Sans nom : à changer avec les autres, sinon le jeu reprend un de ses niveaux tout faits.
PLAFONDS = {
    "unreal": {
        "sg.ShadowQuality": (2, 1, "ombres"),
        "sg.GlobalIlluminationQuality": (2, 1, "lumière"),
        "DesiredGlobalIlluminationQuality": (2, 1, "lumière"),
        "sg.ReflectionQuality": (2, 1, "reflets"),
        "DesiredReflectionQuality": (2, 1, "reflets"),
        "sg.EffectsQuality": (2, 1, "effets"),
        "sg.PostProcessQuality": (2, 1, "flous et halos"),
        "sg.FoliageQuality": (2, 1, "herbe"),
        "sg.LandscapeQuality": (2, 1, "décor"),
        "sg.ViewDistanceQuality": (None, 2, "distance d'affichage"),
    },
    "apex": {
        "volumetric_lighting": (0, 0, "rayons de lumière"),
        "ssao_quality": (1, 0, "petites ombres"),
        "csm_coverage": (None, 1, "ombres du soleil"),
        "csm_cascade_res": (None, 512, "ombres du soleil"),
        "particle_cpu_level": (None, 0, "effets"),
    },
    "cs2": {
        "videocfg_shadow_quality": (2, 1, "ombres"),
        "videocfg_particle_detail": (1, 0, "effets"),
        "videocfg_ao_detail": (2, 0, "petites ombres"),
        "msaa_samples": (4, 2, "lissage des bords"),
        "shaderquality": (None, 0, "matières"),
    },
    "deadlock": {
        "r_citadel_shadow_quality": (1, 0, "ombres"),
        "r_citadel_ssao_quality": (1, 0, "petites ombres"),
        "r_citadel_distancefield_ao_quality": (1, 0, "petites ombres"),
        "r_citadel_motion_blur": (0, 0, "flou"),
        "r_depth_of_field": (0, 0, "flou"),
        "r_arealights": (None, 0, "lumières"),
    },
    "minecraft": {
        "renderDistance": (12, 8, "distance d'affichage"),
        "simulationDistance": (8, 5, "distance où le monde vit"),
        "graphicsMode": (1, 0, "feuillages et eau"),
        "entityShadows": (None, 0, "ombres"),
    },
    "gta": {
        "GrassQuality": (1, 0, "herbe"),
        "ShadowQuality": (2, 1, "ombres"),
        "UltraShadows_Enabled": (0, 0, "ombres"),
        "Shadow_LongShadows": (0, 0, "ombres"),
        "ReflectionQuality": (2, 1, "reflets"),
        "ReflectionMSAA": (0, 0, "reflets"),
        "WaterQuality": (1, 0, "eau"),
        "PostFX": (1, 0, "flous et halos"),
        "MSAA": (0, 0, "lissage des bords"),
        "MSAAFragments": (0, 0, "lissage des bords"),
        "MSAAQuality": (0, 0, "lissage des bords"),
    },
    "robrun": {
        "setting_quality": ('"custom"', '"custom"', ""),
        "additional_cast_lights_setting": (0, 0, "ombres des lampes"),
        "screen_space_reflections_setting": (0, 0, "reflets"),
        "motion_blur_setting": (0, 0, "flou"),
        "depth_of_field": (0, 0, "flou"),
        "hbao_setting": (None, 0, "petites ombres"),
        "lod_bias_setting": (None, 1, "détails au loin"),
    },
}
ROBLOX = (60, 120, 144, 240)  # images par seconde proposées dans son menu

# Un réglage qui ne va pas avec l'écran : {genre: {réglage: valeur}} ; {l}, {h}, {hz} : ceux du bureau.
_LARGEUR, _HAUTEUR = (("ResolutionSize{}", "LastUserConfirmedResolutionSize{}"), ("DesiredScreen{}", "LastUserConfirmedDesiredScreen{}"))
_TAILLE_UNREAL = {motif.format(x): v for motifs, noms in ((_LARGEUR, "XY"), (_HAUTEUR, ("Width", "Height"))) for motif in motifs for x, v in zip(noms, ("{l}", "{h}"))}
_TAILLE_SOURCE = {"defaultres": "{l}", "defaultresheight": "{h}"}
ECRAN = {
    "taille": {"unreal": _TAILLE_UNREAL, "gta": {"ScreenWidth": "{l}", "ScreenHeight": "{h}"}, **dict.fromkeys(("apex", "cs2", "deadlock"), _TAILLE_SOURCE)},
    "limite": {"unreal": {"FrameRateLimit": "{hz}.000000"}, "roblox": {"FramerateCap": "{roblox}"}, "minecraft": {"maxFps": "{minecraft}"}},
    "vsync": {"unreal": {"bUseVSync": "False"}, "minecraft": {"enableVsync": "false"}, "gta": {"VSync": "0"}, "apex": {"mat_vsync_mode": "0"}, "cs2": {"mat_vsync": "0"}, "deadlock": {"mat_vsync": "0"}, "robrun": {"vsync_setting": "false"}},
}
NOMS = {"taille": "à la taille de l'écran", "limite": "sans limite d'images", "vsync": "sans synchro verticale"}  # après le nom du jeu

OUVERT, PROTEGE, ILLISIBLE, FAIT = "ouvert", "lecture seule", "illisible", ""


# ---------------------------------------------------------------- fichiers


class Fichier:
    """Les réglages d'un jeu : on n'y touche qu'aux valeurs, le reste est rendu à l'octet près."""

    def __init__(self, jeu):
        self.chemin, self.forme = jeu.fichier, FORMES[jeu.genre]
        with open(jeu.fichier, "rb") as f:
            octets = f.read()
        self.codage = ("utf-16-le", "surrogatepass") if octets.startswith(b"\xff\xfe") else ("utf-8", "surrogateescape")
        self.texte = octets.decode(*self.codage)

    def _motif(self, reglage):
        return self.forme.format(re.escape(reglage))

    def lire(self, reglage):
        m = re.search(self._motif(reglage), self.texte)
        return m[2].strip() if m else None

    def changer(self, valeurs):
        for reglage, v in valeurs.items():
            self.texte = re.sub(self._motif(reglage), lambda m, v=v: m[1] + v, self.texte, count=1)
        nouveau = f"{self.chemin}.vigie"
        try:
            with open(nouveau, "wb") as f:
                f.write(self.texte.encode(*self.codage))
            os.replace(nouveau, self.chemin)
        except OSError:
            if os.path.exists(nouveau):
                os.remove(nouveau)
            raise


def _baisser(valeur, plafond):
    """La valeur du plafond, écrite comme le jeu l'écrit ; None s'il n'y a rien à baisser."""
    if plafond is None or valeur is None:
        return None
    if isinstance(plafond, str):
        return plafond if valeur != plafond else None
    if valeur.lower() in ("true", "false"):
        return None if plafond or valeur.lower() == "false" else "False" if valeur[0] == "T" else "false"
    try:
        return str(plafond) if float(valeur) > plafond else None
    except ValueError:
        return None


# ---------------------------------------------------------------- souvenirs


def _souvenir(quoi, jeu, reglages):
    """(choix, {réglage: (valeur d'avant Vigie, valeur de Vigie)}) noté pour ce jeu."""
    choix, _, changes, *_ = json.loads(reglages.get(_cle(quoi, jeu, reglages), '["", "", {}]'))
    return choix, changes


def _cle(quoi, jeu, reglages):
    """Celle de son nom, ou celle déjà notée pour le même fichier : un jeu sans boutique change de nom quand Windows finit par le connaître."""
    debut = f"jeu_{quoi}_"
    cle = debut + re.sub("[;\r\n]", " ", jeu.nom)
    if cle not in reglages:
        for ancienne, note in reglages.items():
            if ancienne.startswith(debut):
                _, ou, _, *fichier = json.loads(note)  # les plus vieilles notes ne le disent pas : le dossier d'un jeu Unreal n'est qu'à lui
                if fichier[0].lower() == jeu.fichier.lower() if fichier else jeu.genre == "unreal" and ou == jeu.ou:
                    return ancienne
    return cle


# `base` : les valeurs du joueur ; `ecrits` : celles de Vigie encore en place ; `remis` : n'en reste-t-il aucune ?
Etat = namedtuple("Etat", "choix base ecrits remis")


def _etat(quoi, jeu, fichier, reglages):
    choix, changes = _souvenir(quoi, jeu, reglages)
    noms = PLAFONDS if quoi == "image" else ECRAN[quoi]
    base = {x: fichier.lire(x) for x in (*noms.get(jeu.genre, ()), *changes)}
    ecrits = {x: apres for x, (_, apres) in changes.items() if base[x] == apres}
    base.update({x: changes[x][0] for x in ecrits})
    return Etat(choix if ecrits else "", base, ecrits, bool(changes and not ecrits))


def _cible(jeu, niveau, base):
    """{réglage: valeur} de ce que ce niveau baisse."""
    if not niveau:
        return {}
    rang = (EQUILIBRE, IMAGES).index(niveau)
    siens = PLAFONDS[jeu.genre]
    baisses = {x: v for x, plafonds in siens.items() if (v := _baisser(base[x], plafonds[rang])) is not None}
    return baisses if any(siens[x][2] for x in baisses) else {}


def _leger(jeu, fichier):
    """Le mode Performance de Fortnite se passe déjà de tout ce que Vigie baisserait."""
    return jeu.genre == "unreal" and (fichier.lire("PreferredFeatureLevel") or "").lower() == "es31"


# ---------------------------------------------------------------- changer


def ouvert(jeu, chemins=None):
    """Ce jeu tourne-t-il ? `chemins` : ceux des programmes ouverts, si on les connaît déjà."""
    if chemins is None:
        from priorites import _numeros

        chemins = map(chemin_de, _numeros())
    return any(jeu.ou in x.lower() for x in chemins)


def _ecrire(quoi, choix, jeu, voulu, journal):
    """`voulu(base)` : ce qu'il faut écrire par-dessus les valeurs du joueur. Renvoie FAIT, OUVERT, PROTEGE ou ILLISIBLE."""
    if ouvert(jeu):
        return OUVERT  # il réécrit ses réglages en se fermant
    if not os.access(jeu.fichier, os.W_OK):
        return PROTEGE  # mis exprès : beaucoup de joueurs d'Apex le font
    try:
        fichier, reglages = Fichier(jeu), journal.reglages()
        etat = _etat(quoi, jeu, fichier, reglages)
        cible = voulu(etat.base)
        nouvelles = {x: v for x, v in {**{x: etat.base[x] for x in etat.ecrits}, **cible}.items() if fichier.lire(x) != v}
        if nouvelles:
            if not etat.ecrits:
                _copier(jeu, journal)
            fichier.changer(nouvelles)
    except (OSError, ValueError):
        return ILLISIBLE
    journal.regler(_cle(quoi, jeu, reglages), json.dumps([choix, jeu.ou, {x: [etat.base[x], v] for x, v in cible.items()}, jeu.fichier]) if cible else "")
    return FAIT


def _copier(jeu, journal):
    dossier = journal.dossier / "sauvegardes"
    dossier.mkdir(exist_ok=True)
    nom = re.sub(r'[\\/:*?"<>|]', "", jeu.nom)
    shutil.copy2(jeu.fichier, dossier / f"{nom} {time.strftime('%Y-%m-%d %H%M%S')} {os.path.basename(jeu.fichier)}")


def _pour_l_ecran(quoi, jeu, ecran):
    valeurs = {"l": ecran.largeur, "h": ecran.hauteur, "hz": ecran.hz, "roblox": min(ROBLOX, key=lambda x: abs(x - ecran.hz)), "minecraft": -(-ecran.hz // 10) * 10 if ecran.hz <= 250 else 260}
    voulues = {x: v.format(**valeurs) for x, v in ECRAN[quoi].get(jeu.genre, {}).items()}
    return lambda base: {x: v for x, v in voulues.items() if base.get(x) not in (None, "0", "0.000000", v)}


_REFUS = {
    OUVERT: "Ferme d'abord {}, puis réessaie : un jeu remet ses réglages en se fermant.",
    PROTEGE: "Le fichier de réglages de {} est en lecture seule, sans doute exprès : Vigie n'y touche pas.",
    ILLISIBLE: "Vigie n'a pas pu changer les réglages de {}. Rien n'a changé : règle-les dans son menu.",
}


def _dire(refus):
    """`refus` : {nom du jeu: raison}."""
    return " ".join(phrase.format(" et ".join(noms)) for raison, phrase in _REFUS.items() if (noms := [x for x, r in refus.items() if r == raison]))


def _appliquer(noms, faire):
    """{nom: raison} des jeux où `faire` n'a pas pu."""
    jeux = {j.nom: j for j in reglages_jeux.lire()[0] if j.genre}
    return {x: raison for x in noms if (raison := faire(jeux[x]) if x in jeux else ILLISIBLE)}


def regler(nom, niveau, journal):
    """Un jeu passe en Équilibré, en Fluidité max, ou reprend les réglages du joueur. Renvoie (réussi, phrase)."""
    refus = _appliquer([nom], lambda jeu: _ecrire("image", niveau, jeu, lambda base: _cible(jeu, niveau, base), journal))
    if refus:
        return False, _dire(refus)
    return True, "C'est réglé, dès son prochain lancement. Après trois parties, Performances te dira ce que ça change." if niveau else "Tes réglages sont revenus."


def adapter(quoi, noms, journal, annuler=False):
    """Met ces jeux à la taille ou au rythme de l'écran (`quoi` : clé d'ECRAN), ou les remet comme avant. Renvoie (réussi, phrase)."""
    ecran = ecrans()[0]
    refus = _appliquer(noms, lambda j: _ecrire(quoi, quoi, j, (lambda base: {}) if annuler else _pour_l_ecran(quoi, j, ecran), journal))
    return not refus, _dire(refus) if refus else "Annulé : c'est revenu comme avant." if annuler else "Dès son prochain lancement"


# ---------------------------------------------------------------- ce qu'on en montre


def _suivis(jeux, journal):
    """(jeu, réglage d'ECRAN, Etat) de ce que Vigie a accordé à l'écran."""
    reglages = journal.reglages()
    for j in jeux:
        for quoi in ECRAN if j.genre else ():
            if _cle(quoi, j, reglages) in reglages:
                try:
                    yield j, quoi, _etat(quoi, j, Fichier(j), reglages)
                except OSError:
                    pass


def adaptes(jeux, journal):
    """[(jeu, réglage d'ECRAN)] de ce qui peut être remis comme avant."""
    return [(j.nom, quoi) for j, quoi, etat in _suivis(jeux, journal) if etat.ecrits]


def tetus(jeux, journal):
    """{(réglage d'ECRAN, jeu)} dont il ne reste rien, remis par le jeu ou par le joueur : inutile d'insister."""
    return {(quoi, j.nom) for j, quoi, etat in _suivis(jeux, journal) if etat.remis}


def _dernieres(jeux, parties, installes):
    """{jeu: sa dernière partie}."""
    siennes = {p["jeu"]: p for p in parties}
    trouvees = {}
    for nom, p in siennes.items():
        connu = next((j for j in jeux if j.nom.casefold() == nom.casefold() or j.genre == nom == "Minecraft (Java)"), None)
        if not connu:
            chemin = reglages_jeux.programme_de(nom, installes).lower()
            connu = next((j for j in jeux if j.ou and j.ou in chemin), None)
        trouvees[connu.nom if connu else nom] = p
    return trouvees


def _constat(partie, hz, limite):
    """(ce que la dernière partie en dit, l'image n'a-t-elle rien à y gagner ?). `limite` : images par seconde que le jeu s'autorise, 0 si on l'ignore."""
    if not partie:
        return "", False
    images = int(partie.get("images/s") or 0)
    debut = f"À ta dernière partie, {images} images par seconde" if images else "À ta dernière partie"
    if images >= 0.97 * hz:
        return f"{debut} : le maximum de ton écran, inutile d'y toucher. ", True
    if partie["limite"] == PLAFOND or 0 < 0.97 * limite <= images:
        return f"{debut} : c'est la limite du jeu, et ton PC la tient. Baisser l'image n'y changerait rien. ", True
    if partie["limite"] == FIL and not images:  # il était peut-être déjà à sa limite
        return f"{debut}, un cœur du processeur était à fond : si le jeu n'était pas déjà à sa limite d'images, ça aidera un peu. ", False
    if partie["limite"] in (FIL, PROCESSEUR):
        return f"{debut}, le processeur freinait : ça aidera un peu, surtout en Fluidité max. ", False
    if partie["limite"] == GPU:
        return f"{debut}, la carte graphique freinait : c'est là que ça aide le plus. ", False
    return f"{debut}. " if images else "", False


def lignes(jeux, ouverts, parties, installes, journal, ecrans):
    """Un Jeux. `ouverts` : chemins des programmes."""
    reglages, hz = journal.reglages(), ecrans[0].hz if ecrans else 60
    recents = [j for j in jeux if j.fichier and reglages_jeux.recent(j.fichier)]
    limite = f"{datetime.now() - timedelta(days=reglages_jeux.RECENT_J):%Y-%m-%d}"
    dernieres = _dernieres(recents, [p for p in parties if p["début"] >= limite], installes)
    trouvees, legers, ensemble = [], [], []
    for j in sorted((j for j in recents if j.genre in PLAFONDS), key=lambda j: -os.path.getmtime(j.fichier))[:LIGNES]:
        try:
            fichier = Fichier(j)
        except OSError:
            continue
        etat = _etat("image", j, fichier, reglages)
        baisses = {n: _cible(j, n, etat.base) for n in (EQUILIBRE, IMAGES)}
        if not baisses[IMAGES] or _leger(j, fichier):
            legers.append(f"{j.nom} déjà réglé pour les images par seconde")
            continue
        constat, inutile = _constat(dernieres.get(j.nom), hz, j.limite or j.plafond)
        lance = ouvert(j, ouverts)
        detail = constat + ("Ce que Vigie avait baissé n'y est plus : remis par le jeu, ou par toi. " if etat.remis else "")
        detail += f"Ce qui baisse : {', '.join(dict.fromkeys(nom for x in baisses[IMAGES] if (nom := PLAFONDS[j.genre][x][2])))}."
        if (fichier.lire("RTXGIQuality") or "").startswith("Dynamic"):
            detail += " Dans son menu, l'éclairage RTX sur « Statique » rapporte encore plus."
        choix = tuple((NIVEAUX[n], f"faire:jeu\t{j.nom}\t{n}", n == etat.choix) for n in NIVEAUX if not n or baisses[n])
        trouvees.append(Ligne(NEUTRE, j.nom, detail, choix=choix, note="Il est ouvert : ferme-le avant de changer." if lance else ""))
        if not (etat.choix or etat.remis or inutile or lance) and baisses[EQUILIBRE]:
            ensemble.append(j.nom)
    couverts = {j.nom for j in recents if j.genre}
    autres = [x for x in dict.fromkeys([*dernieres, *(j.nom for j in recents)]) if x not in couverts][:4]
    return Jeux(trouvees, ensemble if len(ensemble) > 1 else [], autres, legers)
