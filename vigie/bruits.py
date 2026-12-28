"""Les deux petits sons de Vigie : une analyse qui se termine, et chaque trait du cercle de l'écran Connexion que la souris passe.

Fabriqués par outils/bruits.py. L'écran Paramètres les coupe un par un et règle leur volume.
"""

import ctypes
import functools
from array import array

import mouvement
from demarrage import RESSOURCES

_jouer_de_windows = ctypes.WinDLL("winmm").PlaySoundW
_jouer_de_windows.argtypes = ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint
_SANS_ATTENDRE, _SANS_COUPER = 0x4 | 0x1 | 0x2, 0x10  # SND_MEMORY, SND_ASYNC et SND_NODEFAULT ; SND_NOSTOP

VOLUME_DEPART, VOLUME_DU_FICHIER, VOLUME_MAX = 1, 5, 10  # de 1 à 10 ; au deuxième, le son est joué tel quel
FINI = CRAN = True  # au choix de l'utilisateur
VOLUME = VOLUME_DEPART


@functools.lru_cache(maxsize=None)  # Windows lit le son dans cette mémoire pendant qu'il le joue : ne jamais la rendre
def _charger(nom, volume):
    octets = (RESSOURCES / nom).read_bytes()
    if volume == VOLUME_DU_FICHIER:
        return octets
    debut, force = octets.index(b"data") + 8, 2 ** ((volume - VOLUME_DU_FICHIER) / 2.5)  # de trois fois moins fort à quatre fois plus
    points = array("h", octets[debut:])
    return octets[:debut] + array("h", (max(-32768, min(32767, round(v * force))) for v in points)).tobytes()


def _jouer(nom, options=0):
    if not mouvement.COUPE:  # pendant les tests
        _jouer_de_windows(_charger(nom, VOLUME), None, _SANS_ATTENDRE | options)


def fini():
    if FINI:
        _jouer("fini.wav")


def cran():
    """Se tait si le précédent dure encore : un geste rapide n'en fait pas un crépitement."""
    if CRAN:
        _jouer("cran.wav", _SANS_COUPER)


def essayer(nom):
    """« fini » ou « cran », même coupé : pour l'entendre avant de choisir."""
    _jouer(f"{nom}.wav")
