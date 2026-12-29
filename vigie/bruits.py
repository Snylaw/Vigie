"""Les petits sons de Vigie : une analyse qui se termine, chaque trait du cercle de l'écran Connexion que la souris passe, et la visite guidée.

Fabriqués par outils/bruits.py. L'écran Paramètres coupe les deux premiers un par un et règle le volume de tous.
"""

import ctypes
import functools
import io
import random
import wave
from array import array

import mouvement
from demarrage import RESSOURCES

_jouer_de_windows = ctypes.WinDLL("winmm").PlaySoundW
_jouer_de_windows.argtypes = ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint
_SANS_ATTENDRE, _SANS_COUPER = 0x4 | 0x1 | 0x2, 0x10  # SND_MEMORY, SND_ASYNC et SND_NODEFAULT ; SND_NOSTOP

VOLUME_DEPART, VOLUME_DU_FICHIER, VOLUME_MAX = 1, 5, 10  # de 1 à 10 ; au deuxième, le son est joué tel quel
FINI = CRAN = True  # au choix de l'utilisateur
VOLUME = VOLUME_DEPART
VISITE = "mot", "clin", "glisse", "fusee"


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


# Les sons du jeu caché, calculés sur place : (durée en secondes, hauteur au début, à la fin, force, part de souffle). Aucun fichier à livrer.
_JEU = {"tir": (0.05, 900, 420, 0.05, 0), "touche": (0.11, 320, 90, 0.16, 0.8), "perdu": (0.35, 330, 80, 0.18, 0), "envol": (0.7, 180, 880, 0.12, 0)}


@functools.lru_cache(maxsize=None)  # même raison que _charger
def _composer(nom, volume):
    duree, debut, fin, force, souffle = _JEU[nom]
    cadence, hasard, phase, points = 22050, random.Random(1), 0.0, array("h")
    force *= min(4.0, 2 ** ((volume - VOLUME_DU_FICHIER) / 2.5))
    n = int(duree * cadence)
    for i in range(n):
        phase += (debut + (fin - debut) * i / n) / cadence
        onde = (1 if phase % 1 < 0.5 else -1) * (1 - souffle) + hasard.uniform(-1, 1) * souffle
        points.append(round(32767 * min(1.0, force) * onde * min(1.0, i / 60) * (1 - i / n)))  # ni claquement au début, ni à la fin
    sortie = io.BytesIO()
    with wave.open(sortie, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(cadence)
        f.writeframes(points.tobytes())
    return sortie.getvalue()


def jeu(nom):
    """« tir », « touche », « perdu » ou « envol ». Le tir, fréquent, ne coupe aucun autre son. Muet si tous les sons de Vigie le sont."""
    if (FINI or CRAN) and not mouvement.COUPE:
        _jouer_de_windows(_composer(nom, VOLUME), None, _SANS_ATTENDRE | (_SANS_COUPER if nom == "tir" else 0))


def fini():
    if FINI:
        _jouer("fini.wav")


def cran():
    """Se tait si le précédent dure encore : un geste rapide n'en fait pas un crépitement."""
    if CRAN:
        _jouer("cran.wav", _SANS_COUPER)


def visite(nom):
    """« mot », « clin », « glisse » ou « fusee ». Qui a coupé tous les sons de Vigie n'entend pas ceux-là non plus."""
    if FINI or CRAN:
        _jouer(f"{nom}.wav")


def preparer_la_visite():
    """Le plus long prend quelques images à charger : pas au milieu d'une animation."""
    if FINI or CRAN:
        for nom in VISITE:
            _charger(f"{nom}.wav", VOLUME)


def taire():
    _jouer_de_windows(None, None, 0)


def essayer(nom):
    """« fini » ou « cran », même coupé : pour l'entendre avant de choisir."""
    _jouer(f"{nom}.wav")
