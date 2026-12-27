"""Le son d'une appli à deux volumes : un pour toi, un pour ceux qui regardent ton partage. Un programme à part, le temps du partage.

Discord prend le son d'une appli après son volume dans le mélangeur de Windows : la baisser pour soi la baisse pour tout le monde.
Ici, elle joue sur une sortie que personne n'écoute, au volume des autres ; ce programme l'y entend et la rejoue dans le casque
au volume de l'utilisateur, avec une quinzaine de millisecondes de retard. Mesuré le 27/12/2026 : ce qu'il rejoue est marqué
pour ne pas repartir dans le partage, donc aucun écho.

    renvoi.py <dossier> <chemin de l'appli> <sortie libre> <volume pour soi> <volume pour les autres>

Reçoit « toi 0.4 », « autres 1 » ou « fin » ; quand Vigie se ferme, même par accident, il entend la fin aussi. Répond son état à
chaque changement : un des mots d'ETATS.
"""

import ctypes
import gc
import os
import sys
import threading
import time
from array import array

import wasapi
from detours import Detours

MARCHE, SILENCE, FERMEE, RELANCE, SANS_CASQUE, PANNE = ETATS = "marche", "silence", "fermee", "relance", "sans_casque", "panne"

RYTHME_S = 0.3
MUETTE = 0.001  # le volume des autres à 0 % : inaudible pour eux, et il en reste assez pour toi
ESSAIS = 5  # pannes de suite avant de rendre le son et d'abandonner
OUBLI_S = 600  # une appli fermée depuis plus longtemps : le partage est fini
AILLEURS_S = 3  # une appli qui joue encore sur son ancienne sortie après ça a besoin d'être relancée

_CLIENT, _PRISE, _RENDU, _CADENCE = (
    wasapi.guid(x)
    for x in ("1cb9ad4c-dbfa-4c32-b178-c2f568a703b2", "c8adbd64-e71e-48a0-a4de-185c395cd317", "f294acfc-3146-4483-a7bf-addca7c260e2", "f6e4c0a0-46d9-4fb8-be21-57a3ef2b626c")
)
_ECOUTE, _PREVIENT, _CONVERTIT = 0x20000, 0x40000, 0x88000000  # écouter ce qu'une sortie joue ; être réveillé ; le format de notre choix
_HORS_PARTAGE, _AJUSTABLE, _SANS_TRACE = 0x01000000, 0x100000, 0x80000  # absent des partages ; vitesse réglable ; volume non retenu par Windows
_VIDE = 2  # un paquet de silence
HZ, PAQUET = 48000, 480  # stéréo ; Windows livre 10 ms à la fois
_FORMAT = wasapi.struct.pack("<HHIIHHH", 3, 2, HZ, HZ * 8, 8, 32, 0)

_k = ctypes.WinDLL("kernel32")
_k.CreateEventW.restype, _k.GetCurrentProcess.restype = ctypes.c_void_p, ctypes.c_void_p
_k.WaitForSingleObject.argtypes, _k.CloseHandle.argtypes = (ctypes.c_void_p, ctypes.c_uint32), (ctypes.c_void_p,)
_k.SetPriorityClass.argtypes = ctypes.c_void_p, ctypes.c_uint32


def _flux(ident, options, tampon_ms):
    client = wasapi.activer(wasapi.appareil(ident), _CLIENT)
    client(3, 0, ctypes.c_uint32(options | _CONVERTIT), ctypes.c_int64(tampon_ms * 10000), ctypes.c_int64(0), _FORMAT, None)
    return client


class Dosage:
    """Le volume d'un paquet de son, sans claquement ni sursaut."""

    def __init__(self):
        self.gain, self.plafond = 0.0, 1.0  # ce qu'on veut ; le plus fort qu'on ait le droit de jouer
        self.fait = 0.0

    def appliquer(self, son):
        """`son` : array("f"), gauche et droite à tour de rôle. Le même, au bon volume."""
        crete = max(max(son), -min(son))
        permis = self.plafond * 1.05 / crete if crete else self.gain  # l'appli peut remonter son volume d'un coup, sans prévenir
        avant = min(self.fait, permis)
        self.fait = apres = min(self.gain, permis, avant * 1.3 + 0.01)
        if apres != avant:
            pas = (apres - avant) / (len(son) // 2)
            return array("f", [x * (avant + pas * (i >> 1)) for i, x in enumerate(son)])
        return son if apres == 1 else array("f", [x * apres for x in son])


class Moteur(threading.Thread):
    """Entend tout ce qui joue sur `prise` et le rejoue sur `cible`."""

    def __init__(self, prise, cible):
        super().__init__(daemon=True)
        self.prise, self.cible, self.dosage = prise, cible, Dosage()
        self.pret, self.fin = threading.Event(), threading.Event()
        self.rate = None  # le code de la panne, s'il s'est arrêté tout seul

    def run(self):
        wasapi.ouvrir_com()
        ctypes.WinDLL("avrt").AvSetMmThreadCharacteristicsW("Pro Audio", ctypes.byref(ctypes.c_uint32()))
        reveil = _k.CreateEventW(None, False, False, None)
        try:
            self._renvoyer(reveil)
        except Exception as x:
            self.rate = getattr(x, "code", -1)
        finally:
            _k.CloseHandle(reveil)
            self.pret.set()

    def arreter(self):
        self.fin.set()
        self.join(2)

    def _renvoyer(self, reveil):
        entree = _flux(self.prise, _ECOUTE | _PREVIENT, 20)
        entree(13, ctypes.c_void_p(reveil))
        sortie = _flux(self.cible, _HORS_PARTAGE | _AJUSTABLE | _SANS_TRACE, 60)
        paquets, rendu, cadence = entree.donner(14, _PRISE), sortie.donner(14, _RENDU), sortie.donner(14, _CADENCE)
        taille = sortie.donner(4, genre=ctypes.c_uint32)
        son, place, nombre, genre = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_uint32(), ctypes.c_uint32()
        avance, joue, niveaux, seconde = HZ // 100, False, [], time.perf_counter()

        def ecrire(quantite, contenu=None):
            rendu(3, quantite, ctypes.byref(place))
            if contenu:
                ctypes.memmove(place, contenu, quantite * 8)
            rendu(4, quantite, 0 if contenu else _VIDE)

        entree(10)
        self.pret.set()
        while not self.fin.is_set():
            if _k.WaitForSingleObject(reveil, 200):  # plus rien ne joue
                if joue:
                    joue = False
                    sortie(11)
                    sortie(12)
                continue
            while paquets(3, ctypes.byref(son), ctypes.byref(nombre), ctypes.byref(genre), None, None) == 0 and nombre.value:
                n = nombre.value
                reste = sortie.donner(6, genre=ctypes.c_uint32) if joue else 0
                if not reste:  # au début, ou s'il a pris du retard : un peu de silence d'avance
                    if joue:
                        avance = min(avance + HZ // 500, HZ // 50)
                    ecrire(avance)
                    if not joue:
                        sortie(10)
                        joue = True
                else:
                    niveaux.append(reste)
                if reste <= avance + PAQUET and reste + n <= taille:  # sinon il a trop d'avance : ce paquet saute
                    if genre.value & _VIDE:
                        ecrire(n)
                    else:
                        ecrire(n, self.dosage.appliquer(array("f", ctypes.string_at(son, n * 8))).tobytes())
                paquets(4, n)
            if time.perf_counter() - seconde > 1 and niveaux:  # les deux sorties n'ont pas la même horloge : on suit celle de la première
                ecart = (sum(niveaux) / len(niveaux) - avance + HZ // 250) / HZ
                cadence(3, ctypes.c_float(HZ * (1 + max(-0.002, min(0.002, ecart / 2)))))
                niveaux.clear()
                seconde = time.perf_counter()
        entree(11)
        sortie(11)


class Renvoi:
    """Un partage, du début à la fin : la sortie de l'appli, ses deux volumes, et tout remis en place."""

    def __init__(self, dossier, chemin, libre, toi, autres):
        self.chemin, self.libre, self.toi, self.autres = chemin.lower(), libre, float(toi), float(autres)
        self.detours, self.aiguillage, self.moteur = Detours(dossier), wasapi.Aiguillage(), None
        self.reveil, self.fini = threading.Event(), False
        self.volume_avant = None  # celui de l'appli sur la sortie libre, avant qu'on y touche
        self.pannes, self.essai, self.vue, self.ailleurs = 0, 0.0, time.monotonic(), None

    def recevoir(self, ligne):
        mot, _, valeur = ligne.strip().partition(" ")
        if mot == "fin":
            self.fini = True
        elif mot in ("toi", "autres"):
            setattr(self, mot, max(0.0, min(1.0, float(valeur))))
        self.reveil.set()

    def tourner(self, dire):
        """Jusqu'à la fin ; `dire(état)` à chaque changement."""
        dernier = None
        try:
            while not self.fini:
                self.reveil.clear()
                etat = self.tour()
                if etat != dernier:
                    dire(etat)
                    dernier = etat
                if etat == PANNE or (etat == FERMEE and time.monotonic() - self.vue > OUBLI_S):
                    break
                self.reveil.wait(RYTHME_S)
        finally:
            self.arreter()

    def tour(self):
        self.detours.regarder()
        self.detours.rendre_les_autres(self.aiguillage, self.chemin)
        cible = self._cible()
        if cible in (None, self.libre):  # plus de casque ; ou Windows est passé tout seul sur la sortie libre, et c'est elle qu'on écoute
            self._eteindre()
            self.detours.rouvrir()
            return SANS_CASQUE
        if not self._allumer(cible):
            return PANNE if self.pannes >= ESSAIS else SILENCE
        self._taire()
        self.detours.detourner(self.aiguillage, self.chemin, self.libre)
        seances = self._seances(self.libre)
        self._doser(seances)
        if self.chemin not in self.detours.connus.values():
            return FERMEE
        self.vue = time.monotonic()
        if any(x.etat == wasapi.ACTIVE for x in seances):
            self.ailleurs = None
            return MARCHE
        if not self._joue_ailleurs():
            self.ailleurs = None
            return SILENCE
        self.ailleurs = self.ailleurs or time.monotonic()
        return RELANCE if time.monotonic() - self.ailleurs > AILLEURS_S else SILENCE

    def _cible(self):
        avant = self.detours.applis.get(self.chemin, (None, None))[1]
        return avant if avant and wasapi.branchee(avant) else wasapi.par_defaut()

    def _allumer(self, cible):
        if self.moteur and self.moteur.cible == cible and self.moteur.is_alive():
            if self.pannes and time.monotonic() - self.essai > 5:
                self.pannes = 0
            return True
        if self.moteur and self.moteur.rate:
            self.pannes += 1
        self._eteindre()
        if self.pannes and time.monotonic() - self.essai < 1:
            return False
        self.essai = time.monotonic()
        self.moteur = Moteur(self.libre, cible)
        self.moteur.start()
        self.moteur.pret.wait(3)
        return self.moteur.is_alive()

    def _eteindre(self):
        if self.moteur:
            self.moteur.arreter()
            self.moteur = None

    def _taire(self):
        """La sortie libre se tait ; l'écoute, elle, se fait avant. Une prise optique où rien n'est branché n'en a pas besoin."""
        try:
            if wasapi.a_part(self.libre) & wasapi.COUPURE_A_PART:
                self.detours.couper(self.libre)
        except wasapi.Rate:
            pass

    def _seances(self, ident):
        return [x for x in wasapi.seances(ident) if self.detours.connus.get(x.numero) == self.chemin]

    def _joue_ailleurs(self):
        return any(x.etat == wasapi.ACTIVE for s in wasapi.sorties() if s.ident != self.libre for x in self._seances(s.ident))

    def _doser(self, seances):
        dosage, voulu = self.moteur.dosage, max(self.autres, MUETTE) if seances else 1.0
        try:
            reste = wasapi.attenuation(self.libre)
            volumes = [x.volume for x in seances]
            if any(abs(v - voulu) > 0.0005 for v in volumes):
                dosage.gain = min(dosage.gain, self.toi / (max(voulu, *volumes) * reste))  # jamais trop fort pendant le changement
                time.sleep(0.02)
                if self.volume_avant is None:
                    self.volume_avant = max(volumes)
                for x in seances:
                    x.volume = voulu
                time.sleep(0.03)
        except wasapi.Rate:
            return  # fermée ou débranchée à l'instant
        dosage.gain, dosage.plafond = self.toi / (voulu * reste), self.toi

    def arreter(self):
        """Tout comme avant."""
        self.detours.regarder()
        if self.chemin in self.detours.applis and self.detours.rendre(self.aiguillage, self.chemin):
            time.sleep(0.4)  # le temps que son son change de sortie
        for x in self._seances(self.libre) if self.volume_avant is not None else ():
            try:
                x.volume = self.volume_avant
            except wasapi.Rate:
                pass
        self._eteindre()
        self.detours.rouvrir()


def _ecouter(renvoi):
    """Les ordres de Vigie, sans passer par sys.stdin : un fil qui l'attend empêcherait le programme de se fermer proprement."""
    reste = b""
    try:
        while lu := os.read(0, 4096):
            *lignes, reste = (reste + lu).split(b"\n")
            for x in lignes:
                renvoi.recevoir(x.decode())
    except (OSError, ValueError):
        pass
    renvoi.recevoir("fin")


def _dire(etat):
    try:
        os.write(1, f"{etat}\n".encode())
    except OSError:
        pass  # Vigie n'est plus là : la fin arrive par l'autre tuyau


def servir(*mots):
    sys.setswitchinterval(0.001)  # le moteur doit reprendre la main tout de suite
    gc.disable()
    _k.SetPriorityClass(_k.GetCurrentProcess(), 0x80)  # haute : un jeu qui prend tout le processeur ferait craquer le son
    wasapi.ouvrir_com()
    try:
        renvoi = Renvoi(*mots)
        threading.Thread(target=_ecouter, args=(renvoi,), daemon=True).start()
        renvoi.tourner(_dire)
    except Exception:
        _dire(PANNE)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(servir(*sys.argv[1:]))
