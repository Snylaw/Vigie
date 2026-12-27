"""Poser une question à un programme à part (python apart.py <fichier de la réponse> <module> <mots>) : il rend toute sa mémoire en se fermant."""

import importlib
import json
import os
import subprocess
import sys
import tempfile


def demander(module, *mots, delai_s=30):
    """Ce que répond module.repondre(*mots) ; None si rien n'est venu."""
    numero, fichier = tempfile.mkstemp(prefix="vigie-", suffix=".json")
    os.close(numero)
    commande = [sys.executable, "--a-part"] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
    try:
        subprocess.run([*commande, fichier, module, *mots], creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS, timeout=delai_s)
        with open(fichier, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    finally:
        try:
            os.remove(fichier)
        except OSError:
            pass


def servir(fichier, module, *mots):
    """Le programme à part. S'il échoue, il se tait : la fenêtre s'en passe, et Windows n'affiche pas une erreur venue de nulle part."""
    import demarrage

    demarrage.finir_avec_la_fenetre(lambda: os.remove(fichier))
    try:
        reponse = importlib.import_module(module).repondre(*mots)
        with open(fichier, "w", encoding="utf-8") as f:
            json.dump(reponse, f)
    except Exception:
        pass


if __name__ == "__main__":
    servir(*sys.argv[1:])
