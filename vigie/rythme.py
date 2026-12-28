"""À quelles heures ça bugue ? Compare, heure par heure, les moments surveillés et ceux où il y a eu un incident.

On compte des heures touchées, pas des incidents : dix coupures en dix minutes ne valent qu'une fois. Et une plage
n'est annoncée que si elle revient sur plusieurs jours et que le hasard ne la donnerait presque jamais.
"""

import csv
import math
import random
from collections import Counter, namedtuple
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from moteur import CAUSES, DATE, LOCAL, SERVICE

JOURS = 28
DEBUT_JOUR = 5  # h : une soirée qui finit à 2 h du matin compte pour un seul jour
SURVEILLEE_S = 1200  # une heure compte à partir de 20 min de mesures
SOURCE_MIN = 0.7  # part des heures touchées à partir de laquelle une cause est « la » cause
JOURS_MIN = 5
RETOURS_MIN = 3  # jours différents où la plage doit avoir bugué
HEURES_MIN = 6  # heures de la journée connues, sans quoi il n'y a rien à comparer
PLAGES = range(2, 7)  # heures
TIRAGES, HASARD_MAX = 400, 0.02  # sévère : la question est reposée chaque jour

APPREND, VIDE, PARTOUT, PLAGE = range(4)
WIFI, CABLE, PROGRAMME, LIGNE_INTERNET = "wifi", "câble", "programme", "ligne"
# surveillees et touchees : jours, pour chacune des 24 heures ; plage : (début, fin) ou None ;
# retours : (jours où la plage a bugué, jours où elle a été surveillée) ;
# fois : combien de fois plus qu'aux autres heures, None si jamais ailleurs ; source : la cause principale, ou None
Rythme = namedtuple("Rythme", "etat surveillees touchees jours heures incidents plage retours fois source")

_lus = {}  # un jour passé ne change plus : {fichier: {(heure, liaison): secondes}}


def _temps(chemin, garder):
    """Secondes mesurées pour chaque heure « AAAA-MM-JJ HH » et chaque liaison d'un fichier de mesures."""
    if chemin.name in _lus:
        return _lus[chemin.name]
    temps = Counter()
    try:
        with chemin.open(newline="", encoding="utf-8-sig", errors="replace") as f:
            lignes = csv.reader(f, delimiter=";")
            combien, ou = map(next(lignes).index, ("mesures", "liaison"))
            for x in lignes:
                if len(x) > max(combien, ou) and x[combien].isdecimal() and DATE.fullmatch(x[0]):  # sinon abîmée
                    temps[x[0][:13], x[ou]] += int(x[combien])
    except (OSError, ValueError, StopIteration, csv.Error):
        pass
    if garder:
        _lus[chemin.name] = dict(temps)
    return temps


def surveillance(dossier, maintenant=None):
    """{(heure « AAAA-MM-JJ HH », liaison): secondes mesurées} ces quatre dernières semaines."""
    maintenant = maintenant or datetime.now()
    depuis = _depuis(maintenant)
    aujourdhui = f"{maintenant:%Y-%m-%d}"
    temps, fichiers = Counter(), set()
    for chemin in Path(dossier).glob("mesures-*.csv"):
        jour = chemin.stem[8:]
        if depuis <= jour <= aujourdhui:
            fichiers.add(chemin.name)
            temps.update(_temps(chemin, jour < aujourdhui))
    for nom in set(_lus) - fichiers:
        _lus.pop(nom, None)
    return temps


def _depuis(maintenant):
    return (maintenant - timedelta(days=JOURS)).strftime("%Y-%m-%d")


def _case(heure):
    """(jour, heure) d'une date écrite « AAAA-MM-JJ HH… »."""
    t = datetime.strptime(heure[:13], "%Y-%m-%d %H")
    return (t - timedelta(hours=DEBUT_JOUR)).date().toordinal(), t.hour


def _dedans(debut, longueur):
    return [(debut + k) % 24 for k in range(longueur)]


def _force(touchees, total, a, n):
    """À quel point `a` heures touchées sur `n` tranchent avec le reste (rapport de vraisemblance)."""
    b, m = touchees - a, total - n
    if not n or not m or a * m <= b * n:
        return 0.0

    def v(k, sur):
        return sum(x * math.log(x / sur) for x in (k, sur - k) if x)

    return v(a, n) + v(b, m) - v(touchees, total)


def _meilleure(surveillees, touchees):
    """(force, début, longueur) de la plage qui tranche le plus."""
    total, bugs, mieux = sum(surveillees), sum(touchees), (0.0, 0, 0)
    for debut in range(24):
        n = surveillees[debut]
        a = touchees[debut]
        for k in range(1, PLAGES[-1]):
            n += surveillees[(debut + k) % 24]
            a += touchees[(debut + k) % 24]
            f = _force(bugs, total, a, n)
            if f > mieux[0] + 1e-9:
                mieux = f, debut, k + 1
    return mieux


@lru_cache(maxsize=2)
def _chercher_plage(cases, bugs):
    """Plage (début, longueur) qui se détache vraiment, ou None."""
    surveillees = [0] * 24
    par_jour = {}
    for jour, h in sorted(cases, key=lambda c: (c[0], (c[1] - DEBUT_JOUR) % 24)):
        surveillees[h] += 1
        par_jour.setdefault(jour, []).append(h)

    def compter(decaler):
        touchees = [0] * 24
        for jour, heures in par_jour.items():
            d = decaler(len(heures))
            for i, h in enumerate(heures):
                if (jour, h) in bugs:
                    touchees[heures[(i + d) % len(heures)]] += 1
        return touchees

    touchees = compter(lambda n: 0)
    force, debut, longueur = _meilleure(surveillees, touchees)
    if not force:
        return None
    plage = _dedans(debut, longueur)
    if len({j for j, h in bugs if h in plage}) < RETOURS_MIN:
        return None
    # Le hasard : chaque journée garde ses incidents groupés, mais décalés au sort. Fait-il souvent aussi bien ?
    sort = random.Random(0)
    aussi_bien = sum(_meilleure(surveillees, compter(sort.randrange))[0] >= force - 1e-9 for _ in range(TIRAGES))
    return (debut, longueur) if (aussi_bien + 1) / (TIRAGES + 1) <= HASARD_MAX else None


def _touchees(i):
    """Toutes les heures traversées par un incident, d'après sa ligne d'incidents.csv."""
    debut, fin = (datetime.strptime(i[k][:13], "%Y-%m-%d %H") for k in ("début", "fin"))
    return {_case(f"{debut + timedelta(hours=k):%Y-%m-%d %H}") for k in range(min(48, int((fin - debut).total_seconds() // 3600) + 1))}


def _source(i):
    """D'où vient un incident, en trois familles ; None pour la panne d'un seul service."""
    if i["cause"] == CAUSES[SERVICE]:
        return None
    if i["cause"] == CAUSES[LOCAL]:
        return PROGRAMME if i["PC chargé"] == "oui" else CABLE if "Câble" in i["liaison"] else WIFI
    return LIGNE_INTERNET


def calculer(dossier, incidents, maintenant=None):
    """`incidents` : lignes d'incidents.csv."""
    maintenant = maintenant or datetime.now()
    depuis, temps = _depuis(maintenant), Counter()
    for (heure, _), s in surveillance(dossier, maintenant).items():
        temps[heure] += s
    cases = frozenset(_case(h) for h, s in temps.items() if s >= SURVEILLEE_S)
    incidents = [(_source(i), _touchees(i) & cases) for i in incidents if i["début"] >= depuis and _source(i)]
    bugs = frozenset().union(*(c for _, c in incidents))
    surveillees, touchees = Counter(h for _, h in cases), Counter(h for _, h in bugs)

    def rendre(etat, plage=None, retours=None, fois=None):
        """La source ne parle que de la plage, s'il y en a une."""
        dedans = set(plage or range(24))
        sources = Counter(s for s, _, _ in {(s, *c) for s, touche in incidents for c in touche if c[1] in dedans})
        source = max(sources, key=sources.get, default=None)
        if source and sources[source] < SOURCE_MIN * sum(sources.values()):
            source = None
        bouts = plage and (plage[0], (plage[-1] + 1) % 24)
        return Rythme(etat, tuple(surveillees[h] for h in range(24)), tuple(touchees[h] for h in range(24)), len({j for j, _ in cases}), sum(temps.values()) / 3600, len(incidents), bouts, retours, fois, source)

    if len({j for j, _ in cases}) < JOURS_MIN or sum(surveillees[h] >= RETOURS_MIN for h in range(24)) < HEURES_MIN:
        return rendre(APPREND)
    if len({j for j, _ in bugs}) < RETOURS_MIN:
        return rendre(VIDE)
    trouvee = _chercher_plage(cases, bugs)
    if not trouvee:
        return rendre(PARTOUT)
    plage = _dedans(*trouvee)
    retours = tuple(len({j for j, h in x if h in plage}) for x in (bugs, cases))
    dedans, dehors = ([c for c in cases if (c[1] in plage) == oui] for oui in (True, False))
    ailleurs = sum(c in bugs for c in dehors) / len(dehors)
    return rendre(PLAGE, plage, retours, sum(c in bugs for c in dedans) / len(dedans) / ailleurs if ailleurs else None)


# ---------------------------------------------------------------- en mots

_FAUTE = {
    WIFI: "Ça vient du Wi-Fi (ou de la box), pas de ta ligne internet.",
    CABLE: "Ça vient du câble ou de la box, pas de ta ligne internet.",
    PROGRAMME: "Un programme de ton PC utilisait beaucoup la connexion à ces moments-là.",
    LIGNE_INTERNET: "Ça vient de plus loin que ta box : ta ligne ou ton opérateur, pas ton Wi-Fi.",
}
_CONSEIL = {
    WIFI: "À heures fixes, c'est souvent le Wi-Fi des voisins. Un câble règle ça. Sinon, essaie l'autre Wi-Fi de ta box (2,4 ou 5 GHz).",
    CABLE: "Regarde ce qui tourne à ces heures-là chez toi : une sauvegarde ou un gros téléchargement peut occuper la box.",
    PROGRAMME: "Décale ses téléchargements à une autre heure : dans Connexion, la carte « 7 derniers jours » dit lequel c'est.",
    LIGNE_INTERNET: "C'est typique d'un réseau trop chargé : dans Conseils, clique sur « Copier un bilan » et envoie-le à ton opérateur.",
}


def _pluriel(n, mot):
    return f"{n} {mot}{'s' if n > 1 else ''}"


def moment(plage):
    return f"entre {plage[0]} h et {plage[1] or 24} h"


def dire(r):
    """(titre, explication, conseil)."""
    faute = _FAUTE.get(r.source, "Les causes sont mélangées : Wi-Fi, ligne et programmes.") if r.incidents else ""
    vu = f"{_pluriel(r.incidents, 'incident') if r.incidents else 'Aucun incident'} en {round(r.heures)} h de mesures."
    if r.etat == APPREND:
        titre = f"Vigie apprend tes heures : jour {r.jours} sur {JOURS_MIN}" if r.jours < JOURS_MIN else "Vigie apprend tes heures"
        reste = "C'est trop tôt pour dire à quelles heures ça revient." if r.jours < JOURS_MIN else "Laisse-la tourner aussi à d'autres heures de la journée, pour pouvoir comparer."
        return titre, " ".join(filter(None, (vu, faute, reste))), ""
    if r.etat == VIDE:
        return "Presque rien à signaler", f"{vu} Pas assez pour parler d'une habitude.", ""
    if r.etat == PARTOUT:
        return "Aucune heure ne ressort", f"{vu} Ils arrivent à n'importe quel moment. {faute}", ""
    bugue, vus = r.retours
    fois = "et jamais aux autres heures" if r.fois is None else f"{round(r.fois)} fois plus qu'aux autres heures" if r.fois < 20 else "et presque jamais aux autres heures"
    return f"Ça rame surtout {moment(r.plage)}", f"{_pluriel(bugue, 'jour')} sur {vus}, {fois}. {faute}", _CONSEIL.get(r.source, "")
