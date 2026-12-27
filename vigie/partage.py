"""Partager le son d'une appli à un autre volume que le sien, côté fenêtre : choisir l'appli et la sortie, lancer renvoi.py, le suivre.

Une appli fermée pendant un partage garde la sortie de son partage, que personne n'écoute. Tant qu'il en reste une, un fil
l'attend ici pour lui rendre la sienne dès qu'elle se rouvre.
"""

import re
import subprocess
import sys
import threading
from collections import namedtuple
from pathlib import Path

import wasapi
from detours import FICHIER, Detours
from programmes import chemin_de, nom_lisible
from services import jeux_connus, nom_service

VEILLE_S = 0.5  # une appli qui se rouvre n'attend pas longtemps avant de jouer
FERMETURE_S = 4  # le temps laissé à renvoi.py pour tout remettre en place
VOLUME_MINI_DB = -60  # une sortie plus basse ne laisse presque rien à écouter
FORMES = wasapi.OPTIQUE, wasapi.ECRAN, wasapi.LIGNE, wasapi.ENCEINTES  # de la moins gênante à emprunter à la plus gênante

# Discord ne se partage pas lui-même ; les mélangeurs font déjà ce travail à leur façon.
_ECARTEES = re.compile(r"\\windows\\|\\(discord\w*|vesktop|mixline\w*|voicemeeter\w*|steelseriessonar|wavelink\w*|equalizerapo)[^\\]*\.exe$")
_VIRTUELLES = re.compile(r"mixline|voicemeeter|sonar|wave link|goxlr|cable|virtual|broadcast|steam", re.IGNORECASE)

Appli = namedtuple("Appli", "chemin nom jeu joue volume")


def nommer(chemin, jeux=()):
    return nom_service(chemin, jeux) or nom_lisible(chemin)


def applis():
    """Celles qui ont ouvert du son, les jeux d'abord. À demander depuis un autre fil que celui de la fenêtre."""
    jeux, vues = jeux_connus(), {}
    for sortie in wasapi.sorties():
        for x in wasapi.seances(sortie.ident):
            chemin = chemin_de(x.numero)
            bas, joue = chemin.lower(), x.etat == wasapi.ACTIVE
            if not chemin or bas == sys.executable.lower() or _ECARTEES.search(bas) or (bas in vues and not (joue and not vues[bas].joue)):
                continue
            try:
                vues[bas] = Appli(chemin, nommer(chemin, jeux), nom_service(chemin, jeux) is not None, joue, x.volume)
            except wasapi.Rate:
                pass  # fermée à l'instant
    return sorted(vues.values(), key=lambda a: (not a.jeu, not a.joue, a.nom.lower()))


def libres():
    """Les sorties que personne n'écoute, où une appli peut jouer en silence et rester entendue de Vigie."""
    prises = {wasapi.par_defaut(), wasapi.par_defaut(2)}

    def convient(s):
        muette = s.a_part & wasapi.COUPURE_A_PART or (s.forme == wasapi.OPTIQUE and not s.coupee)  # coupée par Windows, elle se tairait aussi pour Vigie
        audible = s.a_part & wasapi.VOLUME_A_PART or s.db > VOLUME_MINI_DB
        return s.ident not in prises and s.canaux == 2 and s.forme in FORMES and muette and audible and not _VIRTUELLES.search(s.nom)

    trouvees = [s for s in wasapi.sorties() if convient(s) and not any(x.etat == wasapi.ACTIVE for x in wasapi.seances(s.ident))]
    return sorted(trouvees, key=lambda s: FORMES.index(s.forme))


def regarder():
    """(applis, sorties libres, le casque est-il en 5.1 ou en 7.1) : tout ce que l'écran montre."""
    wasapi.ouvrir_com()
    ici = wasapi.par_defaut()
    return applis(), libres(), any(s.ident == ici and s.canaux > 2 for s in wasapi.sorties())


class Partage:
    """`change()` est appelé d'un autre fil, à chaque nouvel état."""

    def __init__(self, dossier, change):
        self.dossier, self.change = Path(dossier), change
        self.programme = self.fil = self.garde = None
        self.etat, self.chemin = "", ""
        self.stop = threading.Event()
        self._veiller()

    @property
    def en_cours(self):
        return self.programme is not None

    def commencer(self, chemin, libre, toi, autres):
        self.arreter()
        self._relever()
        moi = [sys.executable, "--renvoi"] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).with_name("renvoi.py"))]
        self.chemin, self.etat = chemin, ""
        try:
            self.programme = subprocess.Popen(
                [*moi, str(self.dossier), chemin, libre, f"{toi:.3f}", f"{autres:.3f}"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
            )  # fmt: skip
        except OSError:
            self.etat = "panne"
            self._veiller()
            return
        self.fil = threading.Thread(target=self._suivre, args=(self.programme,), daemon=True)
        self.fil.start()

    def _suivre(self, programme):
        for x in programme.stdout:
            self.etat = x.decode().strip()
            self.change()
        if programme.wait():
            self.etat = "panne"
        programme.stdout.close()
        self._veiller()
        self.programme = None
        self.change()

    def _ordonner(self, *ordres):
        try:
            self.programme.stdin.write("".join(f"{x}\n" for x in ordres).encode())
            self.programme.stdin.flush()
        except (AttributeError, OSError, ValueError):
            pass  # il vient de se fermer

    def regler(self, toi, autres):
        self._ordonner(f"toi {toi:.3f}", f"autres {autres:.3f}")

    def arreter(self):
        """Rend le son comme il était. Les applis fermées, qui attendent encore le leur, sont dans `en_attente`."""
        programme = self.programme
        if programme:
            self._ordonner("fin")
            try:
                programme.wait(FERMETURE_S)
            except subprocess.TimeoutExpired:
                programme.kill()  # ce qu'il n'a pas rendu, le veilleur le rendra
        if self.fil:
            self.fil.join(2)
            self.fil = None
        self.etat = ""

    @property
    def en_attente(self):
        """Les noms des applis dont la sortie est encore à rendre."""
        return sorted({nommer(x) for x in Detours(self.dossier).applis})

    def fermer(self):
        self.arreter()
        self._relever()

    # ------------------------------------------------------------ le veilleur

    def _veiller(self):
        if (self.dossier / FICHIER).exists():
            self.stop = threading.Event()
            self.garde = threading.Thread(target=self._rendre, args=(self.stop,), daemon=True)
            self.garde.start()

    def _relever(self):
        """Un seul programme à la fois se sert du fichier."""
        self.stop.set()
        if self.garde:
            self.garde.join(2)
            self.garde = None

    def _rendre(self, stop):
        wasapi.ouvrir_com()
        detours, aiguillage = Detours(self.dossier), wasapi.Aiguillage()
        detours.noter()
        while detours.applis or detours.coupees:
            detours.regarder()
            detours.rendre_les_autres(aiguillage)
            detours.rouvrir()
            if stop.wait(VEILLE_S if detours.applis else 10 * VEILLE_S):
                return
        self.change()
