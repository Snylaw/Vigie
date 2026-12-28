"""Les deux petits sons de Vigie : une analyse qui se termine, et chaque trait du cercle de l'écran Connexion que la souris passe.

Fabriqués par outils/bruits.py.
Leur volume se règle dans le mélangeur de Windows, comme celui de toute application.
"""

import winsound

import mouvement
from demarrage import RESSOURCES

_SANS_ATTENDRE = winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT


def _jouer(nom, options=0):
    if mouvement.COUPE:  # pendant les tests
        return
    try:
        winsound.PlaySound(str(RESSOURCES / nom), _SANS_ATTENDRE | options)
    except RuntimeError:  # aucune sortie audio, ou un son déjà en cours
        pass


def fini():
    _jouer("fini.wav")


def cran():
    """Se tait si le précédent dure encore : un geste rapide n'en fait pas un crépitement."""
    _jouer("cran.wav", winsound.SND_NOSTOP)
