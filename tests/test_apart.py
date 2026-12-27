import ctypes
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import apart
import photo
from test_annonce_maj import surveille


class TestApart(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.dossier = Path(dossier.name)
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(apart.tempfile, "tempdir", dossier.name).start()

    def demander(self, corps, *mots, **options):
        """`corps` : le module interrogé."""
        (self.dossier / "essai.py").write_text(corps, "utf-8")
        (self.dossier / "faux.py").write_text(f"import sys\nsys.path[:0] = {[str(Path(apart.__file__).parent), str(self.dossier)]!r}\nsys.dont_write_bytecode = True\nimport apart\napart.servir(*sys.argv[1:])\n", "utf-8")
        with mock.patch.object(apart, "__file__", str(self.dossier / "faux.py")):
            return apart.demander("essai", *mots, **options)

    def restes(self):
        return [x.name for x in self.dossier.glob("vigie-*")]

    def test_reponse(self):
        self.assertEqual(self.demander("def repondre(a, b): return [a, b, {'é': 10**30}]", "un mot", "ça"), ["un mot", "ça", {"é": 10**30}])
        self.assertEqual(self.restes(), [])

    def test_rien_ne_vient(self):
        """Il plante, il répond n'importe quoi, ou il n'existe pas : jamais d'erreur, jamais de fichier oublié."""
        for corps in ("def repondre(): 1 / 0", "import absent", "def repondre(): return {1, 2}", "import os\ndef repondre(): os._exit(3)"):
            self.assertIsNone(self.demander(corps), corps)
        with mock.patch.object(apart.sys, "executable", str(self.dossier / "absent.exe")):
            self.assertIsNone(self.demander("def repondre(): return 1"))
        self.assertEqual(self.restes(), [])

    def test_trop_long(self):
        debut = time.monotonic()
        self.assertIsNone(self.demander("import time\ndef repondre(): time.sleep(20)", delai_s=0.5))
        self.assertLess(time.monotonic() - debut, 10)
        self.assertEqual(self.restes(), [])

    def test_programme_installe(self):
        with mock.patch.object(apart.sys, "frozen", True, create=True), mock.patch.object(apart.subprocess, "run") as lancer:
            self.assertIsNone(apart.demander("garde", "C:\\un dossier"))
        commande = lancer.call_args.args[0]
        self.assertEqual((commande[0], commande[1], commande[3:]), (sys.executable, "--a-part", ["garde", "C:\\un dossier"]))
        self.assertTrue(lancer.call_args.kwargs["creationflags"] & subprocess.CREATE_NO_WINDOW)
        with mock.patch.object(surveille.sys, "argv", commande), mock.patch.object(apart, "servir") as servir:
            surveille.main()
        servir.assert_called_once_with(*commande[2:])

    def test_ferme_avec_la_fenetre(self):
        """La fenêtre se ferme pendant la lecture : il s'arrête aussi, sinon il garderait les fichiers de Vigie occupés pendant une mise à jour."""
        (self.dossier / "essai.py").write_text(f"import os, time\ndef repondre():\n    open({str(self.dossier / 'pid')!r}, 'w').write(str(os.getpid()))\n    time.sleep(30)", "utf-8")
        parent = f"import sys\nsys.path[:0] = {[str(Path(apart.__file__).parent), str(self.dossier)]!r}\nsys.dont_write_bytecode = True\nimport apart, os, threading, time\napart.__file__ = {str(self.dossier / 'faux.py')!r}\nthreading.Thread(target=apart.demander, args=('essai',), daemon=True).start()\nwhile not (os.path.exists({str(self.dossier / 'pid')!r}) and open({str(self.dossier / 'pid')!r}).read()): time.sleep(.01)\nos._exit(0)"
        (self.dossier / "faux.py").write_text(f"import sys\nsys.path[:0] = {[str(Path(apart.__file__).parent), str(self.dossier)]!r}\nsys.dont_write_bytecode = True\nimport apart\napart.servir(*sys.argv[1:])\n", "utf-8")
        subprocess.run([sys.executable, "-c", parent], timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
        noyau = ctypes.WinDLL("kernel32")
        noyau.OpenProcess.restype = ctypes.c_void_p
        enfant = noyau.OpenProcess(0x100000, False, int((self.dossier / "pid").read_text()))
        if enfant:  # encore là : le temps qu'il s'en aperçoive
            self.assertEqual(noyau.WaitForSingleObject(ctypes.c_void_p(enfant), 5000), 0)
            noyau.CloseHandle(ctypes.c_void_p(enfant))


class TestCarteNvidia(unittest.TestCase):
    def test_lue_a_part(self):
        """Son composant resterait en mémoire jusqu'à la fin de Vigie."""
        with mock.patch.object(photo.os.path, "exists", return_value=True), mock.patch.object(apart, "demander", return_value={"voies": 16}) as demander:
            self.assertEqual(photo.nvidia(), {"voies": 16})
            demander.return_value = None
            self.assertEqual(photo.nvidia(), {})
        self.assertEqual(demander.call_args.args, ("photo",))

    def test_sans_carte_nvidia(self):
        with mock.patch.object(photo, "NVML", "C:\\absent\\nvml.dll"), mock.patch.object(apart, "demander") as demander:
            self.assertEqual(photo.nvidia(), {})
        self.assertFalse(demander.called)

    def test_ce_pc(self):
        lu = photo.nvidia()
        self.assertEqual(bool(lu), "NVIDIA" in (photo.carte()["nom"] or "").upper())
        if lu:
            json.dumps(lu)
            self.assertTrue(lu["memoire_mo"] > 500 and lu["fenetre_mo"] > 0 and lu["voies"] in (1, 2, 4, 8, 16) and 0 <= lu["film"] <= 100, lu)
        self.assertFalse(ctypes.WinDLL("kernel32").GetModuleHandleW("nvml.dll"))


if __name__ == "__main__":
    unittest.main()
