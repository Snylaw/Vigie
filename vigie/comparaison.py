"""Avant / après en jeu : ce qu'un changement de réglage a vraiment donné, d'après les parties notées.

Deux parties ne se ressemblent jamais tout à fait : une différence n'est annoncée que si elle dépasse nettement
celle qu'il y a déjà d'une partie à l'autre, avec les mêmes réglages.
"""

from collections import namedtuple
from math import sqrt

from performances import PLAFOND

PARTIES = 3  # de chaque côté, avant de conclure
PARTIE_S = 300  # plus courte : trop de menus et de chargements
ECART = 0.03  # en dessous, personne ne le voit
SUR = 2.8  # fois l'incertitude : une chance sur vingt de se tromper, avec 3 parties de chaque côté

Cote = namedtuple("Cote", "moyenne pire parties")
Comparaison = namedtuple("Comparaison", "titre detail etat avant apres", defaults=["doux", None, None])

# clé : (phrase quand il vient d'être activé, quand il vient d'être coupé)
INTERRUPTEURS = {
    "priorite": ("priorité au jeu activée", "priorité au jeu coupée"),
    "fenetre": ("jeux en fenêtre plus réactifs", "jeux en fenêtre comme avant"),
    "modejeu": ("Mode Jeu activé", "Mode Jeu coupé"),
    "enregistrement": ("enregistrement permanent coupé", "enregistrement permanent remis"),
    "transparence": ("transparence coupée", "transparence remise"),
    "bar": ("Resizable BAR activé", "Resizable BAR désactivé"),
    "planification": ("carte graphique qui gère ses tâches", "tâches de la carte graphique gérées par Windows"),
}
ENERGIE = {"0": "coupée", "1": "à chaque partie", "auto": "en Auto"}
IMAGE = {"origine": "tes réglages", "equilibre": "Équilibré", "images": "Fluidité max", "taille": "taille de l'écran", "limite": "limite levée", "vsync": "sans synchronisation verticale"}
VALEURS = {"memoire": ("mémoire", ""), "watts": ("puissance de la carte graphique", " W"), "ecran": ("écran", ""), "pilote": ("pilote graphique", "")}
MODE_D_EMPLOI = f"Joue {PARTIES} parties de plus de 5 min, change un réglage dans Optimisation, puis rejoues-en {PARTIES}. Garde les mêmes réglages dans le jeu."


def _reglages(partie):
    # Avant la 3.16, Vigie ne changeait pas l'image des jeux et ne le notait donc pas.
    return {"image": "origine", **dict(x.split("=", 1) for x in (partie.get("réglages") or "").split() if "=" in x)}


def _changes(avant, apres):
    """{clé: (avant, après)} ; une valeur illisible d'un côté n'est pas un changement."""
    return {k: (avant[k], v) for k, v in apres.items() if k in avant and avant[k] != v}


def _dire(cle, avant, apres):
    if cle in INTERRUPTEURS:
        return INTERRUPTEURS[cle][apres != "1"]
    if cle == "energie":
        return f"pleine puissance en jeu {ENERGIE.get(apres, apres)}"
    if cle == "image":
        return f"image du jeu : {', '.join(IMAGE.get(x, x) for x in apres.split('+'))}"
    nom, unite = VALEURS.get(cle, (cle, ""))
    joli = lambda v: v.replace("x", " × ").replace("@", " à ") + (" Hz" if cle == "ecran" else unite)
    return f"{nom} : {joli(avant)} → {joli(apres)}"


def _serie(parties):
    """Les dernières parties jouées avec les mêmes réglages, et celles d'avant."""
    voulu, i = _reglages(parties[-1]), len(parties)
    while i and not _changes(_reglages(parties[i - 1]), voulu):
        i -= 1
    return parties[i:], parties[:i]


def _cote(parties):
    total = sum(int(p["durée (s)"]) for p in parties)
    return Cote(*(round(sum(int(p[x]) * int(p["durée (s)"]) for p in parties) / total) for x in ("images/s", "images/s au pire")), len(parties))


def _net(avant, apres, colonne):
    """Gain (0.12 : +12 %) s'il est certain, sinon 0."""
    a, b = ([int(p[colonne]) for p in x] for x in (avant, apres))
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    doute = sqrt(sum(sum((v - m) ** 2 for v in x) / (len(x) - 1) / len(x) for x, m in ((a, ma), (b, mb))))
    return (mb - ma) / ma if ma and abs(mb - ma) >= max(ECART * ma, SUR * doute) else 0


def _parties(n):
    return f"{n} partie{'s' * (n > 1)}"


def comparer(parties, jeu):
    """`parties` : ce que rend diagnostic.lire_parties, de la plus ancienne à la plus récente."""
    bonnes = [p for p in parties if p["jeu"] == jeu and p.get("images/s") and p.get("images/s au pire") and p.get("réglages") and int(p["durée (s)"]) >= PARTIE_S]
    if not bonnes:
        return Comparaison("Rien à comparer pour l'instant", MODE_D_EMPLOI)
    apres, reste = _serie(bonnes)
    if not reste:
        manque = PARTIES - len(apres)
        suite = f"Encore {_parties(manque)}, puis change un réglage dans Optimisation et rejoue." if manque > 0 else "Change maintenant un réglage dans Optimisation et rejoue : Vigie te dira ce qu'il change."
        if apres[-1]["limite"] == PLAFOND:
            suite = "Il tient déjà sa limite d'images : aucun réglage ne peut lui en donner plus."
        return Comparaison(f"{jeu} : {_parties(len(apres))} avec les mêmes réglages", suite, apres=_cote(apres))
    avant, _ = _serie(reste)
    changes = _changes(_reglages(avant[-1]), _reglages(apres[-1]))
    depuis = f"Depuis : {', '.join(_dire(k, *v) for k, v in changes.items())}. "
    a, b = _cote(avant), _cote(apres)
    manquent = [f"{_parties(PARTIES - n)} {quand}" for n, quand in ((a.parties, "avec les anciens réglages"), (b.parties, "avec les nouveaux réglages")) if n < PARTIES]
    if manquent:
        ecart = round(100 * (b.moyenne / a.moyenne - 1)) if a.moyenne else 0
        return Comparaison(f"{jeu} : {ecart:+} % pour l'instant, trop tôt pour conclure", f"{depuis}Il manque encore {' et '.join(manquent)}.", "doux", a, b)
    if len(changes) > 1:
        depuis += "Tout a changé en même temps : impossible de dire ce qui compte le plus. "
    hz = int(_reglages(apres[-1]).get("ecran", "@0").split("@")[1])
    if hz and all(0.97 * hz <= x.moyenne <= 1.01 * hz for x in (a, b)):
        return Comparaison(f"{jeu} : déjà au maximum de ton écran", f"{depuis}Le jeu est bloqué à {hz} images par seconde : même si un réglage aide, ça ne se verra pas ici.", "ok", a, b)
    if all(p["limite"] == PLAFOND for p in avant + apres) and abs(b.moyenne - a.moyenne) <= ECART * a.moyenne:
        return Comparaison(f"{jeu} : déjà à sa limite d'images", f"{depuis}Le jeu s'arrête de lui-même vers {b.moyenne} images par seconde : même si un réglage aide, ça ne se verra pas ici.", "ok", a, b)
    moyenne, pire = _net(avant, apres, "images/s"), _net(avant, apres, "images/s au pire")
    if moyenne:
        mieux, titre = moyenne > 0, f"{round(100 * moyenne):+} % d'images par seconde"
    elif pire:
        mieux, titre = pire > 0, f"{'moins' if pire > 0 else 'plus'} de saccades ({round(100 * pire):+} % au pire moment)"
    else:
        return Comparaison(f"{jeu} : pas de vraie différence", f"{depuis}L'écart est trop petit : deux parties avec les mêmes réglages varient autant.", "doux", a, b)
    return Comparaison(f"{jeu} : {titre}", depuis + ("" if mieux else "Reviens en arrière dans Optimisation si tu n'as rien changé dans le jeu."), "ok" if mieux else "alerte", a, b)
