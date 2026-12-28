import os
import subprocess
import tempfile
import time
import sys
import unittest
from pathlib import Path
from unittest import mock

import demarrage
import moteur


class Raccourci(unittest.TestCase):
    def test_activer_puis_desactiver(self):
        with tempfile.TemporaryDirectory(prefix="l'été ") as d:
            dossier = Path(d)
            self.assertFalse(demarrage.actif(dossier))
            demarrage.activer(dossier)
            self.assertTrue(demarrage.actif(dossier))
            self.assertIn("--reduit".encode("utf-16-le"), (dossier / demarrage.NOM).read_bytes())
            self.assertEqual(self.lire(dossier), "")
            demarrage.desactiver(dossier)
            demarrage.desactiver(dossier)
            self.assertFalse(demarrage.actif(dossier))


    def lire(self, dossier):
        """Identité du raccourci, relue par Windows lui-même."""
        script = "(New-Object -ComObject Shell.Application).NameSpace($env:D).ParseName($env:N).ExtendedProperty('System.AppUserModel.ID')"
        return subprocess.run(
            ["powershell", "-NoProfile", "-Command", script], env={**os.environ, "D": str(dossier), "N": demarrage.NOM}, capture_output=True, text=True
        ).stdout.strip()

    def test_menu_porte_l_identite(self):
        with tempfile.TemporaryDirectory(prefix="l'été ") as d:
            demarrage.ajouter_au_menu(Path(d))
            self.assertEqual(self.lire(Path(d)), demarrage.IDENTITE)
            contenu = (Path(d) / demarrage.NOM).read_bytes()
            self.assertIn("icone.ico".encode("utf-16-le"), contenu)
            self.assertNotIn("--reduit".encode("utf-16-le"), contenu)


    def test_icones_relues(self):
        """Seulement celles des raccourcis qui existent : Windows en recréerait la trace sinon."""
        with tempfile.TemporaryDirectory(prefix="l'été ") as d, mock.patch.object(demarrage.ctypes, "windll") as dll:
            un, deux = Path(d, "un"), Path(d, "deux")
            un.mkdir()
            (un / demarrage.NOM).touch()
            demarrage.rafraichir_icones((un, deux))
            self.assertEqual([x.args[2].value for x in dll.shell32.SHChangeNotify.call_args_list], [str(un / demarrage.NOM)])


class AncienNom(unittest.TestCase):
    def test_reprise(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(demarrage, "INSTALLE", True), mock.patch.object(demarrage, "_creer", lambda r, _="": r.write_text("neuf")), mock.patch.object(demarrage, "_identifier"):
            menu, auto, anciens, journaux = (Path(d) / x for x in ("menu", "auto", "ancien/journaux", "neuf/journaux"))
            for x in (menu, auto, anciens, journaux):
                x.mkdir(parents=True)
            (menu / demarrage.ANCIEN_NOM).write_text("vieux")
            (anciens / "incidents.csv").write_text("mesures")
            (anciens / "lags.csv").write_text("ancien")
            (journaux / "lags.csv").write_text("récent")
            for _ in range(2):
                demarrage.reprendre_ancien_nom(menu, auto, anciens, journaux)
            self.assertEqual([x.name for x in menu.iterdir()], [demarrage.NOM])
            self.assertEqual(list(auto.iterdir()), [])  # pas de lancement automatique : ne pas l'ajouter
            self.assertEqual((journaux / "incidents.csv").read_text(), "mesures")
            # Déjà présent sous le nouveau nom : rien d'écrasé ni d'effacé.
            self.assertEqual(((journaux / "lags.csv").read_text(), (anciens / "lags.csv").read_text()), ("récent", "ancien"))


class Depart(unittest.TestCase):
    """Wi-Fi pas encore prêt à l'ouverture : pas d'incident. Coupure ensuite : incident."""

    def jouer(self, muet):
        debut = time.monotonic()

        def ping(ip, ttl=None):
            return None if muet(time.monotonic() - debut) else 5

        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(
            moteur, ping=ping, tracer=lambda _: None, Services=lambda _: mock.Mock(actuels={}, jeux=set()), test_dns=lambda *_: True, info_wifi=lambda *_: False, voisins_wifi=lambda: []
        ):
            s = moteur.Surveillance(d)
            s.demarrer()
            time.sleep(9)
            incident = s.detecteur.incident
            s.arreter()
        return incident

    def test_wifi_en_retard(self):
        self.assertIsNone(self.jouer(lambda t: t < 5))

    def test_vraie_coupure(self):
        self.assertIsNotNone(self.jouer(lambda t: t > 3))


class TestProgrammeAPart(unittest.TestCase):
    def essayer(self, ranger):
        """Un parent lance un enfant de 20 s puis s'en va ; renvoie ce que l'enfant a écrit et le temps qu'il a tenu."""
        enfant = f"import demarrage, time; demarrage.finir_avec_la_fenetre(lambda: {ranger}); print('la', flush=True); time.sleep(20)"
        parent = f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {enfant!r}]); time.sleep(1)"
        debut = time.monotonic()
        r = subprocess.run([sys.executable, "-c", parent], capture_output=True, text=True, timeout=30, cwd=Path(demarrage.__file__).parent)  # attend aussi l'enfant, qui tient la sortie
        return r.stdout.split(), time.monotonic() - debut

    def test_s_arrete_avec_la_fenetre(self):
        dit, duree = self.essayer("print('fini', flush=True)")
        self.assertEqual(dit, ["la", "fini"])
        self.assertLess(duree, 15)

    def test_s_arrete_meme_si_le_rangement_plante(self):
        self.assertLess(self.essayer("1 / 0")[1], 15)


if __name__ == "__main__":
    unittest.main()
