"""Lance les tests : python outils/tester.py

    python outils/tester.py test_maj test_garde.TestLecture : seulement ceux-là

Sans rien préciser, tous les tests passent, en plusieurs programmes à la fois. Ne pas les réunir en un seul :
trop de fenêtres tkinter et de fils s'y croisent, et Python s'arrête net à la fin.
"""

import gc
import os
import subprocess
import sys
import unittest
import winreg
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
TESTS = RACINE / "tests"
LONGS = ["test_demarrage"], ["test_bande"], ["test_acces", "test_page_acces"], ["test_page_liste", "test_page_optimiser"], ["test_page_config", "test_atelier"], ["test_page_son"]


def lancer():
    """Lance tous les tests, les plus longs à part ; renvoie les programmes en cours."""
    autres = [x.stem for x in sorted(TESTS.glob("test_*.py")) if not any(x.stem in groupe for groupe in LONGS)]
    return [subprocess.Popen([sys.executable, os.path.abspath(__file__), *groupe], cwd=RACINE) for groupe in (autres, *LONGS)]


class Resultat(unittest.TextTestResult):
    """Entre deux classes de tests, détruit les fenêtres et les images qui traînent. Python le ferait au hasard, parfois depuis un autre fil : Tcl arrête alors tout."""

    classe = None

    def startTest(self, test):
        if type(test) is not self.classe:
            self.classe = type(test)
            gc.collect()
        super().startTest(test)


def main(noms):
    if not noms:
        sys.exit(any([t.wait() for t in lancer()]))
    os.environ["SURVEILLE_PROFIL"] = "Tests"  # jamais l'accès complet de la vraie Vigie : un test corrigerait pour de bon
    sys.path[:0] = [str(TESTS), str(RACINE / "vigie")]  # signer et fabriquer sont à côté de ce fichier
    import apo
    import mouvement

    apo.MACHINE = winreg.HKEY_CURRENT_USER  # Equalizer APO n'y est jamais : aucun test ne touche à celui du PC
    mouvement.COUPE = True  # rien ne glisse : chaque écran arrive tout de suite
    gc.disable()  # voir Resultat
    unittest.main(module=None, argv=["tester.py", *noms], testRunner=unittest.TextTestRunner(resultclass=Resultat))


if __name__ == "__main__":
    main(sys.argv[1:])
