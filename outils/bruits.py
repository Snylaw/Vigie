"""Refait les petits sons de Vigie, dans ressources/ : python outils/bruits.py

Des notes pures, presque sans harmoniques, et du souffle, qui arrivent et repartent en douceur : rien ne claque.
"""

import math
import random
import wave
from array import array
from pathlib import Path

TAUX = 44100
RESSOURCES = Path(__file__).resolve().parent.parent / "ressources"


def note(hauteur, debut, montee, chute, force=1.0):
    """`montee` et `chute` en secondes ; la chute divise le son par 2,7 à chaque fois."""

    def valeur(t):
        t -= debut
        if t <= 0:
            return 0.0
        arrivee = 0.5 - 0.5 * math.cos(math.pi * min(1.0, t / montee))
        tour = math.tau * hauteur * t
        return force * arrivee * math.exp(-t / chute) * (math.sin(tour) + 0.08 * math.exp(-t / chute) * math.sin(2 * tour))

    return valeur


def souffle(grave, force):
    """De l'air. `grave(t)` : la hauteur, en hertz, au-dessus de laquelle il s'efface ; `force(t)` : de 0 à 1."""
    hasard, etages = random.Random(7), [0.0] * 3  # toujours le même souffle

    def valeur(t):
        x, k = hasard.uniform(-1, 1), 1 - math.exp(-math.tau * grave(t) / TAUX)
        for i, y in enumerate(etages):
            etages[i] = x = y + k * (x - y)
        return x * force(t)

    return valeur


def glissando(hauteur, force):
    """Une note qui change de hauteur sans s'arrêter ; les deux sont des fonctions du temps."""
    tour = [0.0]

    def valeur(t):
        tour[0] += math.tau * hauteur(t) / TAUX
        return force(t) * math.sin(tour[0])

    return valeur


def ecrire(nom, duree, crete_db, notes, cote=None, garder=1):
    """`cote(t)` : de -1, à gauche, à 1, à droite. `garder` : un point sur combien, pour un fichier plus léger quand rien n'est aigu."""
    n, taux = round(duree * TAUX), TAUX // garder
    points = [sum(x(i / TAUX) for x in notes) * min(1.0, 4 * (1 - i / n)) ** 2 for i in range(n)][::garder]  # le dernier quart s'éteint jusqu'au silence
    if cote:
        points = [v * math.cos(math.pi / 4 * (1 + sens * cote(i / taux))) for i, v in enumerate(points) for sens in (1, -1)]
    gain = 32767 * 10 ** (crete_db / 20) / max(map(abs, points))
    with wave.open(str(RESSOURCES / nom), "wb") as f:
        f.setparams((2 if cote else 1, 2, taux, 0, "NONE", ""))
        f.writeframes(array("h", [round(v * gain) for v in points]).tobytes())


def doux(part):
    """De 0 à 1, en partant et en arrivant doucement."""
    return 0.5 - 0.5 * math.cos(math.pi * min(1.0, max(0.0, part)))


def fusee():
    """Le vol de Vigie dans la visite guidée, tour par tour : mêmes durées que Guide dans vigie/visite.py."""
    duree, tours, depart, arrivee = 3.8, 4, 0.13 * 3.8, 0.83 * 3.8

    def part(t):
        return doux((t - depart) / (arrivee - depart))

    def loin(t):
        return math.sin(math.pi * part(t))

    def tourne(t):
        return math.sin(math.tau * tours * part(t))

    air = souffle(lambda t: 260 + 900 * loin(t) * (1 + 0.25 * tourne(t)), lambda t: loin(t) ** 0.8 * (1 + 0.2 * tourne(t)))
    moteur = glissando(lambda t: 147 + 147 * loin(t) + 6 * tourne(t), lambda t: 0.055 * loin(t))
    elan = glissando(lambda t: 294 - 98 * doux(t / depart), lambda t: 0.03 * math.sin(math.pi * min(1.0, t / depart)) ** 2)  # il se tasse
    pose = glissando(lambda t: 587 - 195 * doux((t - arrivee) / 0.6), lambda t: 0.035 * math.sin(math.pi * min(1.0, max(0.0, (t - arrivee + 0.1) / 0.7))) ** 2)
    ecrire("fusee.wav", duree, -16.5, [air, moteur, elan, pose], lambda t: 0.6 * loin(t) * tourne(t), garder=2)


if __name__ == "__main__":
    # Une quinte qui monte, la seconde note posée sur la première ; l'octave du dessous, à peine, lui donne du corps.
    ecrire("fini.wav", 1.3, -21, [note(392, 0, 0.045, 0.28), note(196, 0, 0.06, 0.3, 0.3), note(587.3, 0.13, 0.06, 0.34, 0.8)])
    ecrire("cran.wav", 0.07, -27, [note(440, 0, 0.012, 0.016)])
    # La visite guidée : Vigie prend la parole, fait un clin d'œil, vole d'un endroit à l'autre, et part en fusée.
    ecrire("mot.wav", 0.42, -24, [note(392, 0, 0.02, 0.05), note(493.9, 0.085, 0.02, 0.05, 0.8), note(587.3, 0.17, 0.02, 0.07, 0.9)])
    ecrire("clin.wav", 0.5, -24, [note(784, 0, 0.012, 0.07), note(1174.7, 0.08, 0.015, 0.12, 0.6)])
    ecrire("glisse.wav", 0.56, -21, [souffle(lambda t: 300 + 700 * math.sin(math.pi * t / 0.56), lambda t: math.sin(math.pi * t / 0.56) ** 2)])
    fusee()
