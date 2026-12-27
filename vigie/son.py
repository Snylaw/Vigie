"""Ce que l'écran Son fait entendre : la démo, et son propre micro. Et les appareils audio du PC.

Tout passe par winmm, fourni avec Windows. Rien n'est écrit sur le disque : ce que dit le micro est oublié dès qu'il a été rejoué.
"""

import ctypes
import math
import random
import threading
from array import array
from collections import namedtuple

import apo
from egaliseur import CASQUE, marge

TAUX, BLOC = 48000, 2400  # échantillons par seconde ; par bloc de 50 ms
FILE = 4  # blocs d'avance : un réglage s'entend 0,2 s après
TOUR = 80  # blocs : la scène de la démo dure 4 s
PAS_TOUS = 10  # blocs entre deux pas
ENREGISTRER = 100  # blocs : 5 s
FAIBLE_DB = -42  # une voix en dessous s'entend à peine

Appareil = namedtuple("Appareil", "guid nom numero")

_mm = ctypes.WinDLL("winmm")
_P, _U = ctypes.c_void_p, ctypes.c_uint


class Muet(Exception):
    """Windows n'a pas voulu ouvrir cet appareil."""


class _Format(ctypes.Structure):  # WAVEFORMATEX
    _pack_ = 1
    _fields_ = [("genre", ctypes.c_ushort), ("canaux", ctypes.c_ushort), ("taux", _U), ("debit", _U), ("cadre", ctypes.c_ushort), ("bits", ctypes.c_ushort), ("suite", ctypes.c_ushort)]


class _Bloc(ctypes.Structure):  # WAVEHDR
    _fields_ = [("octets", _P), ("taille", ctypes.c_ulong), ("recus", ctypes.c_ulong), ("a_nous", _P), ("etat", ctypes.c_ulong), ("tours", ctypes.c_ulong), ("suivant", _P), ("reserve", _P)]


for _sens in ("Out", "In"):
    getattr(_mm, f"wave{_sens}Message").argtypes = _P, _U, _P, _P
    getattr(_mm, f"wave{_sens}Open").argtypes = _P, _P, _P, _P, _P, _U
    for _nom in ("PrepareHeader", "UnprepareHeader", "Write" if _sens == "Out" else "AddBuffer"):
        getattr(_mm, f"wave{_sens}{_nom}").argtypes = _P, _P, _U
    for _nom in ("Reset", "Close", *(("Start",) if _sens == "In" else ())):
        getattr(_mm, f"wave{_sens}{_nom}").argtypes = (_P,)


def appareils(ecran):
    """Ceux qui sont branchés, celui dont Windows se sert d'abord."""
    sens = "Out" if ecran == CASQUE else "In"
    message, prefere, _ = getattr(_mm, f"wave{sens}Message"), _U(), _U()
    message(0xFFFFFFFF, 0x2015, ctypes.byref(prefere), ctypes.byref(_))
    trouves = []
    for i in range(getattr(_mm, f"wave{sens}GetNumDevs")()):
        taille = _U()
        if message(i, 0x0812, ctypes.byref(taille), None) or not 0 < taille.value < 2000:
            continue
        nom = ctypes.create_unicode_buffer(taille.value // 2 + 1)
        message(i, 0x0811, nom, taille.value)
        guid = nom.value.rpartition(".")[2]
        fiche = rf"{apo.APPAREILS}\{apo.SENS[ecran]}\{guid}\Properties"
        prise, modele = (apo.lire(fiche, x) or "" for x in ("{a45c254e-df1c-4efd-8020-67d146a850e0},2", "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"))
        trouves.append((i != prefere.value, i, guid, str(prise), str(modele)))
    modeles = [x[4] for x in trouves]
    # « Haut-parleurs » ne dit pas lequel ; deux écrans sur la même carte ne se distinguent que par leur prise.
    return [Appareil(guid, (modele if modeles.count(modele) == 1 else f"{prise} ({modele})") if modele else prise or "Appareil audio", i) for _, i, guid, prise, modele in sorted(trouves)]


# ---------------------------------------------------------------- filtres


class Chaine:
    """Des filtres à la suite, qui gardent leur mémoire d'un bloc à l'autre."""

    def __init__(self, filtres):
        self.filtres = [[f, 0.0, 0.0] for f in filtres]

    def __call__(self, x):
        for f in self.filtres:
            (b0, b1, b2, a1, a2), z1, z2 = f
            y = []
            garder = y.append
            for v in x:
                s = b0 * v + z1
                z1 = b1 * v - a1 * s + z2
                z2 = b2 * v - a2 * s
                garder(s)
            x, f[1], f[2] = y, z1, z2
        return x


def _entiers(x, force=1.0):
    return array("h", [max(-32768, min(32767, int(v * force * 32767))) for v in x])


class _Flux:
    """Un appareil ouvert, et les blocs qui passent par lui."""

    def __init__(self, sens, numero, canaux, combien):
        self.sens = sens
        self.poignee = _P()
        if self._faire("Open", ctypes.byref(self.poignee), numero, ctypes.byref(_Format(1, canaux, TAUX, TAUX * 2 * canaux, 2 * canaux, 16)), None, None, 0):
            raise Muet
        self.blocs = []
        for _ in range(combien):
            memoire = ctypes.create_string_buffer(BLOC * 2 * canaux)
            bloc = _Bloc(octets=ctypes.addressof(memoire), taille=len(memoire))
            self._faire("PrepareHeader", self.poignee, ctypes.byref(bloc), ctypes.sizeof(bloc))
            self.blocs.append((memoire, bloc))

    def _faire(self, quoi, *a):
        return getattr(_mm, f"wave{self.sens}{quoi}")(*a)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._faire("Reset", self.poignee)
        for _, bloc in self.blocs:
            self._faire("UnprepareHeader", self.poignee, ctypes.byref(bloc), ctypes.sizeof(bloc))
        self._faire("Close", self.poignee)

    def envoyer(self, i):
        bloc = self.blocs[i][1]
        if self._faire("Write" if self.sens == "Out" else "AddBuffer", self.poignee, ctypes.byref(bloc), ctypes.sizeof(bloc)):
            raise Muet

    def attendre(self, i, fin):
        """Que ce bloc soit passé ; False si on a demandé d'arrêter. Un appareil débranché ne répond plus jamais."""
        for _ in range(300):
            if self.blocs[i][1].etat & 1:  # WHDR_DONE
                return True
            if fin.wait(0.01):
                return False
        raise Muet


def _jouer(numero, canaux, blocs, fin):
    """Joue ces blocs à la suite, chacun préparé juste avant d'être entendu."""
    with _Flux("Out", numero, canaux, FILE) as flux:
        passes = 0
        for octets in blocs:
            i = passes % FILE
            if passes >= FILE and not flux.attendre(i, fin) or fin.is_set():
                return
            ctypes.memmove(flux.blocs[i][0], octets, len(octets))
            flux.envoyer(i)
            passes += 1
        for k in range(max(0, passes - FILE), passes):
            if not flux.attendre(k % FILE, fin):
                return


class _Ecoute(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.fin, self.rate = threading.Event(), False

    def run(self):
        try:
            self._faire()
        except Muet:
            self.rate = True

    def arreter(self):
        self.fin.set()


# ---------------------------------------------------------------- démo


def un_pas(hasard):
    """Un pas dans un jeu : un frottement bref, et un petit claquement aigu."""
    e = [math.exp(-70 * i / TAUX) for i in range(int(0.07 * TAUX))]
    return [x * ((hasard() * 2 - 1) * 0.1 + math.sin(math.tau * 2600 * i / TAUX) * 0.05) for i, x in enumerate(e)] + [0.0] * (TAUX // 20)


class Demo(_Ecoute):
    """Des pas derrière un grondement, qui passent de gauche à droite, tels que les donne le réglage du moment."""

    def __init__(self, numero, filtres):
        super().__init__()
        self.numero, self.voulu = numero, filtres
        self.hasard = random.Random(4).random
        self.graves = 0.0, 0.0
        self.chaine = self.pas = None

    def regler(self, filtres):
        self.voulu = filtres

    def _faire(self):
        _jouer(self.numero, 2, self.blocs(), self.fin)

    def _gronder(self, rang):
        """Du bruit dont il ne reste que les graves, qui enfle et retombe."""
        (r1, r2), hasard, x = self.graves, self.hasard, []
        for _ in range(BLOC):
            r1 += 0.012 * (hasard() * 2 - 1 - r1)
            r2 += 0.012 * (r1 - r2)
            x.append(r2)
        self.graves = r1, r2
        force = [9 * (0.55 + 0.45 * math.sin(math.tau * (rang + k) / TOUR)) for k in (0, 1)]
        return [v * (force[0] + (force[1] - force[0]) * i / BLOC) for i, v in enumerate(x)]

    def _preparer(self, filtres):
        self.chaine, self.force = Chaine(filtres), 0.3 * 10 ** (-max(0, marge(filtres) - 9) / 20)
        self.pas = [Chaine(filtres)(un_pas(random.Random(pied).random)) for pied in (1, 2)]
        self.entendu = filtres

    def blocs(self):
        self._preparer(self.voulu)
        rang = 0
        while True:
            brut, avant = self._gronder(rang), None
            if self.voulu is not self.entendu:
                avant = self.chaine, self.force
                self._preparer(self.voulu)
            grave = [v * self.force for v in self.chaine(brut)]
            if avant:  # d'un réglage à l'autre en un bloc, sans craquement
                grave = [a * avant[1] + (b - a * avant[1]) * i / BLOC for i, (a, b) in enumerate(zip(avant[0](brut), grave))]
            depuis = rang % PAS_TOUS * BLOC
            pas = self.pas[rang // PAS_TOUS % 2][depuis : depuis + BLOC]
            cotes = []
            for part in (1 - rang / TOUR, rang / TOUR):
                k = self.force * part
                cotes.append(_entiers([g + p * k for g, p in zip(grave, pas)] + grave[len(pas) :]))
            sortie = array("h", bytes(4 * BLOC))
            sortie[0::2], sortie[1::2] = cotes
            yield sortie.tobytes()
            rang = (rang + 1) % TOUR


# ---------------------------------------------------------------- micro

PARLE, REJOUE, FINI = "parle", "rejoue", "fini"


def juger(blocs):
    """(niveau de la voix en dB, part des échantillons écrasés) de ces blocs d'entiers."""
    forces = sorted(math.sqrt(sum(v * v for v in b) / len(b)) / 32768 for b in blocs)
    haut = forces[int(0.9 * (len(forces) - 1))]
    return 20 * math.log10(max(haut, 1e-6)), sum(abs(v) >= 32767 for b in blocs for v in b) / sum(map(len, blocs))


class Essai(_Ecoute):
    """Cinq secondes de micro, rejouées telles que les autres les entendent, puis oubliées."""

    def __init__(self, micro, casque, filtres, volume):
        super().__init__()
        self.micro, self.casque, self.chaine, self.force = micro, casque, Chaine(filtres), 10 ** (volume / 20)
        self.etape, self.reste, self.niveau = PARLE, 5, None

    def _faire(self):
        entendus = []
        with _Flux("In", self.micro, 1, 8) as flux:
            for i in range(8):
                flux.envoyer(i)
            flux._faire("Start", flux.poignee)
            for n in range(ENREGISTRER):
                i = n % 8
                if not flux.attendre(i, self.fin):
                    return
                memoire, bloc = flux.blocs[i]
                x = array("h", memoire.raw[: bloc.recus // 2 * 2])
                flux.envoyer(i)
                entendus.append(_entiers(self.chaine([v / 32768 for v in x]), self.force))
                self.reste = 5 - (n + 1) // (TAUX // BLOC)
        entendus = [b for b in entendus if b]
        if not entendus:
            raise Muet
        self.niveau = juger(entendus)
        self.etape = REJOUE
        _jouer(self.casque, 1, (b.tobytes() for b in entendus), self.fin)
        self.etape = FINI
