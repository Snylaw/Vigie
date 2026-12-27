import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import _winapi
import menage

APRES = time.time() + 30 * 86400  # dans un mois, les fichiers d'essai seront vieux


class TestMenage(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(dossier.cleanup)
        self.ailleurs = Path(dossier.name) / "ailleurs"
        self.racine = Path(dossier.name) / "Temp"
        self.racine.mkdir()
        self.ailleurs.mkdir()
        (self.ailleurs / "precieux.txt").write_text("à garder")
        horloge = mock.patch("menage.time.time", lambda: APRES)
        horloge.start()
        self.addCleanup(horloge.stop)

    def creer(self, chemin, octets=100, age_j=None):
        f = self.racine / chemin
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * octets)
        if age_j is not None:
            os.utime(f, (APRES - age_j * 86400,) * 2)
        return f

    def noms(self):
        return sorted(os.path.basename(c) for _, c in menage.reperer(self.racine))

    def test_choix(self):
        self.creer("vieux.tmp")
        self.creer("dossier/a/b.log", 300)
        self.creer("dossier/c.log", 5)
        self.creer("recent.tmp", age_j=1)
        self.creer("melange/vieux.log")
        self.creer("melange/recent.log", age_j=1)
        self.creer("CV.DOCX")
        self.creer("mail/photo.jpg")
        _winapi.CreateJunction(str(self.ailleurs), str(self.racine / "raccourci"))
        (self.racine / "contient").mkdir()
        _winapi.CreateJunction(str(self.ailleurs), str(self.racine / "contient" / "raccourci"))
        self.assertEqual(self.noms(), ["dossier", "vieux.tmp"])
        self.assertEqual(menage.reperer(self.racine)[0], (305, str(self.racine / "dossier")))

    def test_cree_recemment(self):
        """Sorti d'une archive : modifié il y a des années, mais créé à l'instant."""
        f = self.creer("extrait.dat")
        os.utime(f, (0, 0))
        with mock.patch("menage.time.time", lambda: os.lstat(f).st_birthtime + 60):
            self.assertEqual(self.noms(), [])

    def test_effacer(self):
        lecture_seule = self.creer("dossier/fige.dat", 200)
        os.chmod(lecture_seule, 0o444)
        self.creer("seul.tmp")
        self.creer("reste.tmp", age_j=1)
        self.assertEqual(menage.effacer(menage.reperer(self.racine)), (300, 0))
        self.assertEqual(os.listdir(self.racine), ["reste.tmp"])

    def test_garde_ce_qui_sert(self):
        self.creer("dossier/journal.log")
        self.creer("dossier/autre.log")
        self.creer("change.tmp")
        liste = menage.reperer(self.racine)
        os.utime(self.racine / "change.tmp", (APRES, APRES))  # utilisé après l'affichage de la liste
        with open(self.racine / "dossier/journal.log"):
            self.assertEqual(menage.effacer(liste), (0, 2))
        self.assertEqual(len(list(self.racine.rglob("*.*"))), 3)

    def test_garde_un_programme_ouvert(self):
        f = self.racine / "outil" / "faux.exe"
        f.parent.mkdir()
        shutil.copyfile(r"C:\Windows\System32\PING.EXE", f)
        self.creer("outil/a.dat")
        self.creer("outil/z/z.dat")
        p = subprocess.Popen([f, "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            self.assertEqual(menage.effacer(menage.reperer(self.racine)), (0, 1))
            self.assertTrue(f.exists() and (self.racine / "outil/a.dat").exists() and (self.racine / "outil/z/z.dat").exists())
        finally:
            p.kill()
            p.wait()
        self.assertEqual(menage.effacer(menage.reperer(self.racine))[1], 0)  # fermé : il peut partir
        self.assertFalse(f.exists())

    def test_seulement_le_vrai_dossier_temporaire(self):
        local = str(self.racine.parent)
        for temp, voulu in ((str(self.racine), str(self.racine)), (str(self.ailleurs), None), ("C:\\", None), ("", None)):
            with mock.patch.dict(os.environ, {"TEMP": temp, "LOCALAPPDATA": local}):
                trouve = menage.dossier()
                self.assertEqual(trouve and trouve.lower(), voulu and os.path.realpath(voulu).lower())


    def test_caches(self):
        """La carte graphique garde celui des jeux récents ; un fichier ouvert reste aussi. npm part d'un bloc."""
        appdata = self.racine / "AppData"
        for nom, age in ((r"Local/NVIDIA/DXCache/vieux.nvph", 61), (r"Local/NVIDIA/DXCache/ouvert.nvph", 90), (r"Local/NVIDIA/DXCache/recent.nvph", 20), ("LocalLow/Intel/ShaderCache/vieux.bin", 70), ("Local/NVIDIA/autre.log", 99), ("Local/npm-cache/_cacache/content-v2/aa/bb", 0), ("Local/npm-cache/_logs/un.log", 99)):
            self.creer(f"AppData/{nom}", age_j=age)
        loin = mock.patch("menage.time.time", lambda: APRES + 90 * 86400)  # Windows ne laisse pas vieillir la date de création
        restes = lambda: sorted(x.name for x in appdata.rglob("*") if x.is_file())
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(appdata / "Local"), "TEMP": str(self.ailleurs)}), mock.patch.multiple(menage, PAUSE_S=0, _trouves={}):
            with loin:
                for age, noms in ((APRES + 80 * 86400, ("recent.nvph",)), (APRES, ("vieux.nvph", "ouvert.nvph", "vieux.bin"))):
                    for f in (x for n in noms for x in appdata.rglob(n)):
                        os.utime(f, (age, age))
                self.assertEqual(sorted(os.path.basename(c) for _, c in menage.trouver("carte")), ["ouvert.nvph", "vieux.bin", "vieux.nvph"])
                self.assertEqual([os.path.basename(c) for _, c in menage.trouver("npm")], ["content-v2"])
                self.assertEqual(menage.trouver("temporaires"), [])  # un dossier temporaire déplacé n'est pas touché
                self.assertIn("deux mois", menage.agir("carte\tvoir")[1])
                with open(appdata / "Local/NVIDIA/DXCache/ouvert.nvph"):
                    self.assertIn("1 élément gardé", menage.agir("carte\toui")[1])
                self.assertTrue(menage.agir("npm\toui")[0])
        self.assertEqual(restes(), ["autre.log", "ouvert.nvph", "recent.nvph", "un.log"])


    def test_sans_dossier_personnel(self):
        """Windows ne dit pas où il est : ne rien chercher là où Vigie se trouve."""
        self.creer("Local/NVIDIA/DXCache/vieux.nvph")
        avant = os.getcwd()
        self.addCleanup(os.chdir, avant)
        os.chdir(self.racine)
        with mock.patch("menage.time.time", lambda: APRES + 90 * 86400), mock.patch.dict(os.environ, {"LOCALAPPDATA": ""}), mock.patch.object(menage, "_trouves", {}):
            self.assertEqual([menage.trouver(x) for x in (*menage.CACHES, "temporaires")], [[], [], []])
        os.chdir(avant)


class TestBoutons(unittest.TestCase):
    def test_rien_n_est_efface_sans_confirmation(self):
        vieux = [(2e8, r"C:\x\gros"), (1e8, r"C:\x\petit")]
        with mock.patch.multiple(menage, PAUSE_S=0, trouver=lambda quoi: vieux, corbeille=lambda: (3e8, 4), effacer=mock.DEFAULT, vider_corbeille=mock.DEFAULT) as faux:
            for quoi in menage.VOIR:
                action = "vider_corbeille" if quoi == "corbeille" else "effacer"
                faux["effacer"].reset_mock()
                faux["effacer"].return_value = (3e8, 1)
                reussi, phrase, (_, lien) = menage.agir(menage.VOIR[quoi].removeprefix("faire:"))
                self.assertEqual((reussi, "pour de bon" in phrase, faux[action].called), (False, True, False))
                reussi, phrase = menage.agir(lien.removeprefix("faire:"))
                self.assertEqual((reussi, "300 Mo libérés" in phrase, faux[action].call_count), (True, True, 1))
                if action == "effacer":
                    faux["effacer"].assert_called_with(vieux, {"temporaires": 7, "carte": 60, "npm": 0}[quoi] * 86400)

    def test_deja_vide(self):
        with mock.patch.multiple(menage, PAUSE_S=0, trouver=lambda quoi: [], corbeille=lambda: (0, 0), effacer=mock.DEFAULT, vider_corbeille=mock.DEFAULT) as faux:
            for quoi in menage.VOIR:
                self.assertEqual([len(menage.agir(f"{quoi}\t{x}")) for x in ("voir", "oui")], [2, 2])
            self.assertFalse(faux["effacer"].called or faux["vider_corbeille"].called)


if __name__ == "__main__":
    unittest.main()
