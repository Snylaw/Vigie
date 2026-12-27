"""Prévenir quand un disque s'abîme, sans attendre que quelqu'un ouvre l'écran Disques.

Un programme à part lit leur santé (apart.py) : la fenêtre cachée n'a rien de plus à garder en mémoire.
"""

import json
import time
from collections import namedtuple
from pathlib import Path

import apart

PANNE, SECTEURS, ERREURS, USURE = "panne", "secteurs", "erreurs", "usure"  # ce qui ne va pas, du plus grave au moins grave
VUS = "disques.json"
DELAI_S = 180  # un disque malade met parfois longtemps à répondre

# `qui` : le disque, sans son numéro de série ; `nombre` : ce qui monte quand ça empire.
Alerte = namedtuple("Alerte", "qui genre nombre titre texte")


def nommer(s):
    return f"{s.nom}|{s.taille}|{s.lettres}"


# ---------------------------------------------------------------- ce que l'utilisateur sait déjà


def _vus(dossier):
    """{disque: {genre: [nombre vu dans l'écran Disques, jour où une bulle l'a dit]}}"""
    try:
        lus = json.loads((Path(dossier) / VUS).read_text("utf-8"))
        return {qui: {genre: [int(nombre), str(jour)] for genre, (nombre, jour) in x.items()} for qui, x in lus.items()}
    except (OSError, ValueError, TypeError, AttributeError):  # aucun, ou abîmé
        return {}


def _garder(dossier, vus):
    neuf = Path(dossier) / f"{VUS}.neuf"
    try:
        neuf.write_text(json.dumps(vus, ensure_ascii=False), "utf-8")
        neuf.replace(Path(dossier) / VUS)
    except OSError:
        pass  # il le redira


def _souvenir(vus, qui, genre):
    return vus.get(qui, {}).get(genre, [0, ""])


def a_voir(dossier, alertes):
    """Celles qu'il n'a pas encore vues, ou qui ont empiré de moitié depuis : un nombre qui monte à peine ne doit pas l'embêter tous les jours."""
    vus = _vus(dossier)
    return [x for x in alertes if x.nombre >= 1.5 * _souvenir(vus, x.qui, x.genre)[0]]


def a_dire(dossier, alertes):
    """Pas plus d'une bulle par jour pour la même chose."""
    vus, jour = _vus(dossier), time.strftime("%Y-%m-%d")
    return [x for x in alertes if _souvenir(vus, x.qui, x.genre)[1] != jour]


def dites(dossier, alertes):
    vus, jour = _vus(dossier), time.strftime("%Y-%m-%d")
    for x in alertes:
        vus.setdefault(x.qui, {})[x.genre] = [_souvenir(vus, x.qui, x.genre)[0], jour]
    _garder(dossier, vus)


def regardes(dossier, fiches):
    """L'écran Disques les a montrés. `fiches` : (Sante, Verdict) de chacun."""
    vus = _vus(dossier)
    avant = json.dumps(vus)
    for s, verdict in fiches:
        if verdict.souci:
            genre, nombre = verdict.souci
            vus.setdefault(nommer(s), {})[genre] = [max(nombre, _souvenir(vus, nommer(s), genre)[0]), ""]
        else:
            vus.pop(nommer(s), None)  # peut-être un neuf, à la place de celui qui lâchait
    if json.dumps(vus) != avant:
        _garder(dossier, vus)


# ---------------------------------------------------------------- lire les disques


def lire(dossier):
    """Les alertes, la plus grave d'abord ; None si la lecture n'a rien donné."""
    alertes = apart.demander("garde", str(dossier), delai_s=DELAI_S)
    return None if alertes is None else [Alerte(*x) for x in alertes]


def repondre(dossier):
    """Le programme à part."""
    import sante

    maintenant, vus, alertes = time.time(), _vus(dossier), []
    for s in sante.lire():
        verdict = sante.juger(s, maintenant)
        if verdict.souci:
            genre, nombre = verdict.souci
            alertes.append(Alerte(nommer(s), genre, nombre, *sante.annoncer(s, verdict, _souvenir(vus, nommer(s), genre)[0])))
    return sorted(alertes, key=lambda x: (PANNE, SECTEURS, ERREURS, USURE).index(x.genre))
