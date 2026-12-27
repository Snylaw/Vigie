"""Quelle liaison bugue le moins : une bande du Wi-Fi, l'autre, ou le câble ?

On compare aux mêmes heures de la journée, parce que le soir est souvent plus chargé que le matin. Et il faut un écart que
le hasard ne donnerait presque jamais : dix bugs pendant une seule mauvaise heure ne prouvent rien.
"""

import random
from collections import Counter, defaultdict, namedtuple
from itertools import combinations

import rythme
from moteur import CAUSES, LOCAL, nombre

LENTE, RAPIDE, CABLE = "2,4 GHz", "5 GHz", "câble"
_NOMS = {"2,4": LENTE, "5 GHz": RAPIDE, "6 GHz": "6 GHz", "Câble": CABLE}
HEURES_MIN = 5  # heures de la journée surveillées sur les deux
ECART_MIN = 2  # fois plus de bugs
TIRAGES, HASARD_MAX = 2000, 0.05


class Duel(namedtuple("Duel", "mieux pire peu beaucoup sur")):
    """`peu` et `beaucoup` : bugs par heure sur `mieux` et sur `pire` ; `sur` : le hasard ne donnerait presque jamais un tel écart."""

    __slots__ = ()

    @property
    def net(self):
        return self.sur and self.beaucoup >= ECART_MIN * self.peu


def nommer(liaison):
    return next((nom for cle, nom in _NOMS.items() if cle in liaison), None)


def _moyenne(x):
    return sum(x) / len(x)


def comparer(temps, bugs, a, b):
    """Un Duel, ou None sans assez d'heures en commun. `temps` et `bugs` : {(heure « AAAA-MM-JJ HH », liaison): secondes, ou nombre}."""
    par = {a: defaultdict(list), b: defaultdict(list)}
    for (heure, nom), s in temps.items():
        if nom in par and s >= rythme.SURVEILLEE_S:
            par[nom][heure[11:]].append(bugs[heure, nom] * 3600 / s)
    communes = sorted(par[a].keys() & par[b].keys())
    if len(communes) < HEURES_MIN:
        return None
    (peu, a, siens), (beaucoup, b, autres) = sorted((_moyenne(x), nom, x) for nom in par for x in [[_moyenne(par[nom][h]) for h in communes]])
    ecarts = [y - x for x, y in zip(siens, autres)]
    # Le hasard : si les deux se valaient, chaque heure pencherait d'un côté ou de l'autre au sort. Fait-il souvent aussi bien ?
    sort = random.Random(0)
    aussi_bien = sum(sum(sort.choice((-e, e)) for e in ecarts) >= sum(ecarts) - 1e-9 for _ in range(TIRAGES))
    return Duel(a, b, peu, beaucoup, aussi_bien <= HASARD_MAX * TIRAGES)


def comparer_tout(dossier, incidents, maintenant=None):
    """[Duel] entre les liaisons utilisées ces quatre dernières semaines, les écarts nets d'abord. `incidents` : lignes d'incidents.csv."""
    temps, bugs = Counter(), Counter()
    for (heure, liaison), s in rythme.surveillance(dossier, maintenant).items():
        temps[heure, nommer(liaison)] += s
    for i in incidents:
        if i["cause"] == CAUSES[LOCAL]:  # la ligne internet, elle, est la même sur toutes
            bugs[i["début"][:13], nommer(i["liaison"])] += 1
    noms = sorted({nom for _, nom in temps if nom})
    duels = [d for a, b in combinations(noms, 2) if (d := comparer(temps, bugs, a, b))]
    return sorted(duels, key=lambda d: (not d.net, d.peu - d.beaucoup))


def entre(duels, a, b):
    return next((d for d in duels if {a, b} == {d.mieux, d.pire}), None)


def _souvent(taux, unite=" par heure"):
    heures = round(1 / taux)
    return f"une fois toutes les {heures} heures" if heures > 1 else f"{nombre(max(1, taux)).removesuffix(',0')} fois{unite}"


def dire(d):
    contre = f"contre {_souvent(d.peu, '' if d.beaucoup >= 1 else ' par heure')}" if d.peu else "jamais"
    return f"ça bugue {_souvent(d.beaucoup)} en {d.pire}, {contre} en {d.mieux}"
