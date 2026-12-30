import os
import tempfile
import unittest
import winreg
from unittest import mock

import bascules
from moteur import Journal

ESSAI = rf"Software\VigieEssai{os.getpid()}"  # deux séries de tests peuvent tourner ensemble


class TestBascules(unittest.TestCase):
    """Dans une clé à part : jamais dans les vrais réglages."""

    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.journal = Journal(dossier.name)
        racine = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, ESSAI)
        self.addCleanup(self._nettoyer)
        self.addCleanup(racine.Close)
        for patch in (mock.patch.object(bascules, "RACINE", racine), mock.patch.object(bascules.ctypes, "WinDLL")):
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def _nettoyer():
        def effacer(chemin):
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, chemin) as cle:
                enfants = [winreg.EnumKey(cle, i) for i in range(winreg.QueryInfoKey(cle)[0])]
            for x in enfants:
                effacer(f"{chemin}\\{x}")
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, chemin)

        effacer(ESSAI)

    def test_valeurs_absentes(self):
        self.assertEqual({x: bascules.bon(x) for x in bascules.TOUTES}, {"modejeu": True, "enregistrement": True, "son": False, "transparence": False, "fenetre": False, "touches": True})

    def test_aller_retour(self):
        for depart in (None, 1, 0):
            for cle, (chemin, nom, voulu, _) in bascules.SIMPLES.items():
                bascules._ecrire(chemin, nom, depart)
                deja = bascules.bon(cle)
                bascules.activer(cle, self.journal)
                self.assertTrue(bascules.bon(cle), cle)
                self.assertEqual(f"avant_{cle}" in self.journal.reglages(), not deja)
                bascules.annuler(cle, self.journal)
                self.assertEqual(bascules._lire(chemin, nom), depart, cle)
        self.assertEqual(self.journal.reglages(), {})

    def test_autres_options_directx_gardees(self):
        for avant in ("VRROptimizeEnable=1;SwapEffectUpgradeEnable=0;", "VRROptimizeEnable=1;", None):
            bascules._ecrire(*bascules._DIRECTX, avant)
            bascules.activer("fenetre", self.journal)
            self.assertTrue(bascules.bon("fenetre"))
            self.assertEqual("VRROptimizeEnable=1;" in bascules._lire(*bascules._DIRECTX), bool(avant))
            bascules.annuler("fenetre", self.journal)
            self.assertEqual(bascules._lire(*bascules._DIRECTX), avant)

    def test_raccourcis_des_aides(self):
        """Seul le raccourci change : l'aide elle-même et ses délais restent comme ils étaient."""
        depart = {0x3A: [8, 0x1FE], 0x34: [8, 0x3A], 0x32: [24, 0x7E, 1000, 500, 0, 0]}  # Maj coupé pour la 2e
        etat = {k: list(v) for k, v in depart.items()}

        def systeme(quoi, taille, valeurs, _):
            if quoi in etat:
                valeurs[:] = etat[quoi]
            else:
                etat[quoi - 1] = list(valeurs)
            return 1

        bascules.ctypes.WinDLL.return_value.SystemParametersInfoW.side_effect = systeme
        self.assertEqual((bascules.bon("touches"), bascules._raccourcis()), (False, "1 0 1"))
        bascules.activer("touches", self.journal)
        self.assertTrue(bascules.bon("touches"))
        self.assertEqual(etat, {0x3A: [8, 0x1FA], 0x34: [8, 0x3A], 0x32: [24, 0x7A, 1000, 500, 0, 0]})
        with mock.patch.object(bascules, "_regler_touches", lambda voulus: None):  # Windows refuse sans le dire
            bascules.annuler("touches", self.journal)
        self.assertEqual(self.journal.reglages(), {"avant_touches": "1 0 1"})
        bascules.annuler("touches", self.journal)
        self.assertEqual((etat, self.journal.reglages()), (depart, {}))


if __name__ == "__main__":
    unittest.main()
