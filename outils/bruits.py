"""Refait ressources/fini.wav et ressources/cran.wav, les deux petits sons de Vigie : python outils/bruits.py

Des notes pures, presque sans harmoniques, qui arrivent et repartent en douceur : rien ne claque.
"""

import math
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


def ecrire(nom, duree, crete_db, notes):
    n = round(duree * TAUX)
    points = [sum(x(i / TAUX) for x in notes) * min(1.0, 4 * (1 - i / n)) ** 2 for i in range(n)]  # le dernier quart s'éteint jusqu'au silence
    gain = 32767 * 10 ** (crete_db / 20) / max(map(abs, points))
    with wave.open(str(RESSOURCES / nom), "wb") as f:
        f.setparams((1, 2, TAUX, 0, "NONE", ""))
        f.writeframes(array("h", [round(v * gain) for v in points]).tobytes())


if __name__ == "__main__":
    # Une quinte qui monte, la seconde note posée sur la première ; l'octave du dessous, à peine, lui donne du corps.
    ecrire("fini.wav", 1.3, -21, [note(392, 0, 0.045, 0.28), note(196, 0, 0.06, 0.3, 0.3), note(587.3, 0.13, 0.06, 0.34, 0.8)])
    ecrire("cran.wav", 0.07, -27, [note(440, 0, 0.012, 0.016)])
