import base64
import json
import os
import sys
import tempfile
import unittest
import winreg
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vigie"))

import desinstaller  # noqa: E402

ESSAI = r"Software\VigieTestDesinstaller"
HKCU = desinstaller.HKCU


def creer(chemin, **valeurs):
    with winreg.CreateKey(HKCU, chemin) as k:
        for nom, valeur in valeurs.items():
            winreg.SetValueEx(k, nom, 0, winreg.REG_SZ, valeur)


def vider(chemin):
    for sous in desinstaller._sous_cles(HKCU, chemin):
        vider(rf"{chemin}\{sous}")
    try:
        winreg.DeleteKey(HKCU, chemin)
    except OSError:
        pass


class Restes(unittest.TestCase):
    """Dans des dossiers temporaires et une clé d'essai : les vrais réglages du PC ne sont jamais touchés."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(vider, ESSAI)
        vider(ESSAI)
        self.racine = Path(temp.name)
        self.donnees, self.raccourcis = self.racine / "donnees", self.racine / "raccourcis"
        for x in ("MonJeu", "Editeur/Mon Jeu", "Editeur/Autre", "MonJeuPlus"):
            (self.donnees / x).mkdir(parents=True)
        self.raccourcis.mkdir()
        (self.raccourcis / "Mon Jeu.lnk").touch()
        creer(rf"{ESSAI}\Logiciels\MonJeu")
        creer(rf"{ESSAI}\Logiciels\Editeur\Mon Jeu")
        creer(rf"{ESSAI}\Logiciels\Editeur\Autre")
        creer(rf"{ESSAI}\Run", jeu=f'"{self.donnees / "MonJeu" / "jeu.exe"}" -x', autre=r'"C:\ailleurs\autre.exe"')
        creer(rf"{ESSAI}\Uninstall\MonJeu", DisplayName="Mon Jeu 2.1 (x64)", Publisher="Editeur", UninstallString=r'"C:\x\u.exe"')
        for nom, valeur in (
            ("dossiers_de_donnees", lambda: [str(self.donnees)]), ("dossiers_de_raccourcis", lambda: [str(self.raccourcis)]),
            ("LOGICIELS", ((HKCU, rf"{ESSAI}\Logiciels"),)), ("LANCEMENTS", ((HKCU, rf"{ESSAI}\Run"),)),
            ("INSTALLES", ((HKCU, rf"{ESSAI}\Uninstall"),)), ("SAUVEGARDES", self.racine / "sauvegardes"),
        ):
            p = mock.patch.object(desinstaller, nom, valeur)
            p.start()
            self.addCleanup(p.stop)
        self.fiche = next(iter(desinstaller.installes().values()))

    def noms(self, restes):
        return sorted(os.path.relpath(x[1], self.racine) if x[0] == "dossier" else x[-1].removeprefix(ESSAI + "\\") for x in restes)

    def test_seuls_les_restes_a_son_nom(self):
        attendu = sorted([r"donnees\MonJeu", r"donnees\Editeur\Mon Jeu", r"raccourcis\Mon Jeu.lnk", r"Logiciels\MonJeu", r"Logiciels\Editeur\Mon Jeu", r"Uninstall\MonJeu", "jeu"])
        self.assertEqual(self.noms(desinstaller.restes(self.fiche, [])), attendu)

    def test_rien_de_ce_qui_sert_a_un_autre(self):
        autre = {"nom": "Autre", "dossier": str(self.donnees / "MonJeu" / "dedans")}
        self.assertNotIn(r"donnees\MonJeu", self.noms(desinstaller.restes(self.fiche, [autre])))
        jumeau = {"nom": "Mon Jeu", "dossier": ""}
        self.assertEqual(self.noms(desinstaller.restes(self.fiche, [jumeau])), [r"Uninstall\MonJeu"])

    def test_jamais_un_dossier_partage(self):
        for dossier in (self.donnees, self.racine, Path(os.environ["WINDIR"]) / "System32", Path("C:\\")):
            self.assertFalse(desinstaller._effacable(str(dossier), []), dossier)
        self.fiche["nom"] = "Common"
        self.fiche["editeur"] = ""
        (self.donnees / "Common").mkdir()
        self.assertEqual(self.noms(desinstaller.restes(self.fiche, [])), [r"Uninstall\MonJeu"])

    def test_effacer(self):
        liste = desinstaller.restes(self.fiche, [])
        with mock.patch.object(desinstaller, "_corbeille", lambda c: os.rename(c, self.racine / f"jete-{len(list(self.racine.iterdir()))}")):
            self.assertEqual(desinstaller.effacer(liste), [])
        self.assertEqual(desinstaller.restes(self.fiche, []), [])
        self.assertTrue((self.donnees / "Editeur" / "Autre").exists())
        self.assertIn("autre", desinstaller._valeurs(HKCU, rf"{ESSAI}\Run"))
        self.assertEqual(len(list((self.racine / "sauvegardes").glob("*.reg"))), 4)

    def test_la_copie_administrateur_refuse_une_autre_cle(self):
        fiche = {**self.fiche, "numero": "x", "cle": rf"{ESSAI}\Logiciels\Editeur\Autre"}
        mot = base64.urlsafe_b64encode(json.dumps(fiche).encode()).decode()
        self.assertEqual(desinstaller.servir(mot), 1)
        self.assertIn("Autre", desinstaller._sous_cles(HKCU, rf"{ESSAI}\Logiciels\Editeur"))

    def test_decouper(self):
        self.assertEqual(desinstaller.decouper(r'"C:\A B\u.exe" /S'), (r"C:\A B\u.exe", "/S"))
        self.assertEqual(desinstaller.decouper(r"C:\A B\u.exe /S"), (r"C:\A B\u.exe", "/S"))
        self.assertEqual(desinstaller.decouper("MsiExec.exe /I{1234}"), ("MsiExec.exe", "/X{1234}"))

    def test_deux_clics(self):
        with mock.patch.object(desinstaller, "_lancer") as lancer, mock.patch.object(desinstaller, "_attendre_le_depart", return_value=True):
            desinstaller.verifier()
            numero = next(iter(desinstaller._fiches))
            reussi, phrase, suite = desinstaller.agir(f"desinstaller\t{numero}")
        lancer.assert_called_once()
        self.assertIsNone(reussi)
        self.assertEqual(suite[1], f"faire:effacer\t{numero}")
        self.assertTrue((self.donnees / "MonJeu").exists())  # rien d'effacé avant le deuxième clic

    def test_toujours_installe(self):
        with mock.patch.object(desinstaller, "_lancer"), mock.patch.object(desinstaller, "ATTENTE_S", 0):
            desinstaller.verifier()
            reussi, phrase = desinstaller.agir(f"desinstaller\t{next(iter(desinstaller._fiches))}")
        self.assertFalse(reussi)
        self.assertIn("toujours installé", phrase)


if __name__ == "__main__":
    unittest.main()
