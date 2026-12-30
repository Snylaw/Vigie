"""Deux volumes pendant un partage Discord, côté fenêtre : attendre qu'un partage commence, lancer renvoi.py, le suivre jusqu'au bout.

Une appli fermée pendant un partage garde la sortie de son partage, que personne n'écoute. Tant qu'il en reste une, le même fil
l'attend ici pour lui rendre la sienne dès qu'elle se rouvre.
"""

import re
import subprocess
import sys
import threading
from collections import namedtuple
from pathlib import Path

import direct
import wasapi
from detours import FICHIER, Detours
from programmes import nom_lisible

GUET_S = 1.5  # un partage commence-t-il ?
VEILLE_S = 0.5  # une appli qui se rouvre n'attend pas longtemps avant de jouer
FERMETURE_S = 4  # le temps laissé à renvoi.py pour tout remettre en place
VOLUME_MINI_DB = -60  # une sortie plus basse ne laisse presque rien à écouter
FORMES = wasapi.OPTIQUE, wasapi.ECRAN, wasapi.LIGNE, wasapi.ENCEINTES  # de la moins gênante à emprunter à la plus gênante
SANS_SORTIE, PANNE = "sans_sortie", "panne"  # les états qui viennent d'ici ; les autres sont ceux de renvoi.py
_VIRTUELLES = re.compile(r"mixline|voicemeeter|sonar|wave link|goxlr|cable|virtual|broadcast|steam", re.IGNORECASE)

# Les sorties libres ; le casque est-il en 5.1 ou en 7.1 ; le volume de Windows, None sans casque ; voit-on le partage d'une seule appli.
Vue = namedtuple("Vue", "libres sept volume applis")


def libres():
    """Les sorties que personne n'écoute, où une appli peut jouer en silence et rester entendue de Vigie."""
    prises, ecran = {wasapi.par_defaut(), wasapi.par_defaut(2)}, direct.ecran_entier()

    def convient(s):
        muette = s.a_part & wasapi.COUPURE_A_PART or (s.forme == wasapi.OPTIQUE and not s.coupee)  # coupée par Windows, elle se tairait aussi pour Vigie
        audible = s.a_part & wasapi.VOLUME_A_PART or s.db > VOLUME_MINI_DB
        return s.ident not in prises and s.canaux == 2 and s.forme in FORMES and muette and audible and not _VIRTUELLES.search(s.nom)

    def occupee(s):  # Discord les écoute toutes pendant le partage de l'écran entier : il n'y joue rien
        return any(x.etat == wasapi.ACTIVE and not (ecran and direct.est_discord(direct.chemin_de(x.numero))) for x in wasapi.seances(s.ident))

    return sorted((s for s in wasapi.sorties() if convient(s) and not occupee(s)), key=lambda s: FORMES.index(s.forme))


def regarder():
    """La Vue du moment. À demander depuis un autre fil que celui de la fenêtre."""
    wasapi.ouvrir_com()
    ici = wasapi.par_defaut()
    try:
        volume = wasapi.volume(ici) if ici else None
    except wasapi.Rate:
        volume = None  # débranché à l'instant
    return Vue(libres(), any(s.ident == ici and s.canaux > 2 for s in wasapi.sorties()), volume, direct.voit_les_applis())


class Partage:
    """Un seul fil fait tout, à tour de rôle. `change()` est appelé depuis ce fil, à chaque nouvel état."""

    def __init__(self, dossier, change):
        self.dossier, self.change = Path(dossier), change
        self.actif, self.toi, self.autres, self.voulue = False, 1.0, 1.0, None  # `voulue` : la sortie choisie, sinon la première libre
        self.etat, self.appli = "", ""  # l'appli à relancer, s'il y en a une
        self.programme = self.fil = self.detours = self.aiguillage = None
        self.vus = 0  # fois de suite qu'un partage a été vu
        self.reveil, self.ferme = threading.Event(), False
        if (self.dossier / FICHIER).exists():
            self.demarrer()

    @property
    def en_cours(self):
        return self.programme is not None

    @property
    def en_attente(self):
        """Les noms des applis dont la sortie est encore à rendre."""
        return sorted({nom_lisible(x) for x in Detours(self.dossier).applis})

    def activer(self, toi, autres, voulue=None):
        """À partir de maintenant, et à chaque partage."""
        self.toi, self.autres, self.voulue, self.actif = toi, autres, voulue, True
        self.demarrer()

    def couper(self):
        self.actif = False
        self._ordonner("fin")
        self.reveil.set()

    def regler(self, toi, autres):
        self.toi, self.autres = toi, autres
        self._ordonner(f"toi {toi:.3f}", f"autres {autres:.3f}")

    def demarrer(self):
        self.ferme = False
        if not self.fil:
            self.fil = threading.Thread(target=self._tourner, daemon=True)
            self.fil.start()
        self.reveil.set()

    def fermer(self):
        """Rend le son comme il était, avant de revenir. Les applis fermées retrouveront le leur à la prochaine ouverture de Vigie."""
        self.ferme = True
        self.couper()
        if self.fil:
            self.fil.join(FERMETURE_S)
            if self.fil.is_alive() and (programme := self.programme):
                programme.kill()  # ce qu'il n'a pas rendu, le fil le rend juste après
                self.fil.join(2)
            self.fil = None

    def _ordonner(self, *ordres):
        try:
            self.programme.stdin.write("".join(f"{x}\n" for x in ordres).encode())
            self.programme.stdin.flush()
        except (AttributeError, OSError, ValueError):
            pass  # aucun partage, ou il vient de se finir

    # ------------------------------------------------------------ le fil

    def _dire(self, etat, appli=""):
        if (etat, appli) != (self.etat, self.appli):
            self.etat, self.appli = etat, appli
            self.change()

    def _tourner(self):
        wasapi.ouvrir_com()
        while not self.ferme:
            self.reveil.clear()
            if self.actif and self._commence():
                self._suivre()
            try:
                attente = self._rendre()
            except wasapi.Rate:  # le son de Windows redémarre
                attente = 10 * VEILLE_S
            if not self.ferme:
                self.reveil.wait(attente or (GUET_S if self.actif else None))

    def _commence(self):
        """Vu deux fois de suite : le choix de ce qu'on va partager fait déjà de courtes captures. Après une panne, attend le partage suivant."""
        try:
            self.vus = self.vus + 1 if direct.en_direct() else 0
        except wasapi.Rate:
            self.vus = 0
        if not self.vus:
            self._dire("")
        return self.vus > 1 and self.etat != PANNE

    def _suivre(self):
        try:
            sorties = [s.ident for s in libres()]
        except wasapi.Rate:
            return
        if not sorties:
            self._dire(SANS_SORTIE)
            return
        libre = self.voulue if self.voulue in sorties else sorties[0]
        moi = [sys.executable, "--renvoi"] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).with_name("renvoi.py"))]
        self.detours = None  # un seul programme à la fois se sert du fichier
        try:
            programme = subprocess.Popen(
                [*moi, str(self.dossier), libre, f"{self.toi:.3f}", f"{self.autres:.3f}"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
            )  # fmt: skip
        except OSError:
            self._dire(PANNE)
            return
        self.etat, self.programme = "", programme
        self.change()
        self.regler(self.toi, self.autres)  # changés pendant le lancement
        if not self.actif:
            self._ordonner("fin")
        for x in programme.stdout:
            etat, _, appli = x.decode("utf-8", "replace").strip().partition(" ")
            self._dire(etat, appli)
        rate = programme.wait() or self.etat == PANNE
        programme.stdout.close()
        self.programme, self.vus = None, 0
        self.etat, self.appli = PANNE if rate and self.actif else "", ""
        self.change()

    def _rendre(self):
        """Aux applis qui se sont rouvertes. Dans combien de temps recommencer, ou None quand tout est rendu."""
        if not self.detours:
            if not (self.dossier / FICHIER).exists():
                return None
            self.detours, self.aiguillage = Detours(self.dossier), wasapi.Aiguillage()
            self.detours.noter()
        d = self.detours
        d.regarder()
        d.rendre_les_autres(self.aiguillage)
        d.rouvrir()
        if d.applis or d.coupees:
            return VEILLE_S if d.applis else 10 * VEILLE_S
        self.detours = None
        self.change()
        return None
