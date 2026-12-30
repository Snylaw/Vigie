"""D'un évènement à son explication. Tout est inventé : programmes, dates et valeurs."""

import re
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vigie"))

import enquete
import plantages
import reparer
from evenements import Evenement
from incidents import ARRET, BLEU, BLOCAGE, CRITIQUE, ELEVEE, FAMILLES, GRAVITES, MINEURE, PLANTAGE, SERVICE

T = datetime(2026, 3, 4, 12, 0)
MIN = timedelta(minutes=1)


def ev(source, numero, donnees=(), quand=T, niveau=2, journal="System", binaire="", texte=""):
    return Evenement(journal, 1, source, numero, niveau, quand, [str(x) for x in donnees], binaire, 0, texte)


def plantage(quand=T, exe="jeu.exe", module="ntdll.dll", code="c0000005", rapport="r1"):
    chemin = rf"C:\Jeux\{exe}"
    return ev("Application Error", 1000, [exe, "1.0", "0", module, "1", "0", code, "0", "1", "0", chemin, rf"C:\Windows\{module}", rapport, "", ""], quand, journal="Application")


def bleu(quand=T, code=0x139):
    return ev("Microsoft-Windows-WER-SystemErrorReporting", 1001, [f"0x{code:08x} (0x0)", r"C:\Windows\Minidump\030426-1000-01.dmp", "id"], quand)


class TestRegles(unittest.TestCase):
    def test_toutes_les_regles_tiennent(self):
        """Même sans aucune valeur, chaque règle donne une fiche complète, de quoi agir et un type connu des filtres."""
        genres = {x for famille in FAMILLES.values() for x in famille}
        for source, numero in enquete.REGLES:
            c = enquete._evenement(ev(source, numero))
            for champ in ("cle", "composant", "titre", "description", "cause", "solution"):
                self.assertTrue(getattr(c, champ), (source, numero, champ))
                self.assertNotRegex(getattr(c, champ), r"\{\d|\.\.$", (source, numero, champ))
            self.assertIn(c.genre, genres)
            self.assertIn(c.gravite, range(len(GRAVITES)))
            self.assertRegex(c.lien, r"^$|^(faire|ecran|ms-settings|windowsdefender|ms-windows-store):|\.exe$")

    def test_les_reparations_existent(self):
        """Un bouton « faire: » ne lance que ce que reparer.py sait faire."""
        source = Path(enquete.__file__).read_text("utf-8") + Path(enquete.plantages.__file__).read_text("utf-8")
        self.assertLessEqual(set(re.findall(r'"faire:(\w+)', source)), {"windows", "disque"})
        self.assertTrue(callable(reparer.windows) and callable(reparer.disques))

    def test_la_piste_de_la_memoire(self):
        """Trois programmes sans rapport, pas trois fois le même, ni des erreurs d'une autre sorte, ni des vieilles."""
        def fiche(nom, code="c0000005", recents=1, quand=T):
            return SimpleNamespace(genre=PLANTAGE, recents=recents, cause=f"Windows ne sait pas. Code {code}.", composant=nom, derniere=quand)

        c = enquete.piste_memoire([fiche("A"), fiche("B", "c0000374", quand=T + MIN), fiche("C")])
        self.assertEqual((c.cle, c.quand, c.lien, c.marque), ("memoire:piste", T + MIN, plantages._MEMOIRE[2][1], (T + MIN).isoformat()))
        self.assertIn("A, B, C", c.description)
        for autres in ([fiche("A")], [fiche("C", "c0000409")], [fiche("C", recents=0)]):
            self.assertIsNone(enquete.piste_memoire([fiche("A"), fiche("B"), *autres]))

    def test_un_service(self):
        c = enquete._evenement(ev("Service Control Manager", 7034, ["Impression", "3"]))
        self.assertEqual((c.genre, c.composant, c.titre, c.cle), (SERVICE, "Impression", "Le service Impression s'est arrêté", "service:impression:arrêt"))

    def test_une_erreur_inconnue_est_notee_sans_inventer(self):
        """Une accolade dans le texte de Windows ne casse rien."""
        c = enquete._prudent(ev("Truc-Machin", 42, ["{0} {9}"], texte="Échec {abc} de {0}."))
        self.assertEqual((c.gravite, c.titre, c.description), (MINEURE, "Truc Machin : erreur n° 42", "Échec {abc} de {0}."))
        self.assertIn("ne connaît pas", c.cause)

    def test_une_forme_inattendue(self):
        with mock.patch.object(enquete, "_evenement", side_effect=IndexError):
            self.assertIn("erreur n° 20", enquete._prudent(ev("Microsoft-Windows-WindowsUpdateClient", 20, ["x"])).titre)

    def test_mise_a_jour_ratee(self):
        c = enquete._evenement(ev("Microsoft-Windows-WindowsUpdateClient", 20, ["0x80070070", "Correctif (KB1234567)", "{g}", "1"]))
        self.assertIn("plus assez de place", c.cause)
        autre = enquete._evenement(ev("Microsoft-Windows-WindowsUpdateClient", 20, ["0x80070070", "Correctif (KB7654321)", "{g}", "1"]))
        self.assertEqual(c.cle, autre.cle)  # le même problème, d'un mois sur l'autre

    def test_menace(self):
        d = [""] * 24
        d[7], d[21] = "Essai/Test", r"C:\essai.txt"
        c = enquete._evenement(ev("Microsoft-Windows-Windows Defender", 1116, d))
        self.assertEqual((c.titre, c.gravite), ("L'antivirus a trouvé une menace : Essai/Test", ELEVEE))


class TestProgrammes(unittest.TestCase):
    def test_plantage(self):
        c = enquete._evenement(plantage(module="nvwgf2umx.dll"))
        self.assertEqual((c.genre, c.cle, c.marque), (PLANTAGE, "plantage:jeu.exe", "r1"))
        self.assertIn("nvwgf2umx.dll", c.cause)
        self.assertIn("c0000005", c.cause)

    def test_fige(self):
        c = enquete._evenement(ev("Application Hang", 1002, ["jeu.exe", "1.0", "1", "0", "0", r"C:\Jeux\jeu.exe", "r2"], journal="Application"))
        self.assertEqual((c.genre, c.cle), (BLOCAGE, "figé:jeu.exe"))

    def test_le_rapport_complete(self):
        d = ["", "0", "APPCRASH", "", "0", "jeu.exe", "1", "0", "ntdll.dll", "1", "0", "c0000005", "0", "", "", r"\\?\C:\essai\a.xml", r"\\?\C:\essai\rapport", "", "0", "r1"]
        c = enquete._evenement(ev("Windows Error Reporting", 1001, d, niveau=4, journal="Application"))
        self.assertEqual((c.cle, c.marque, c.ajout, c.rapports), ("plantage:jeu.exe", "r1", True, "C:\\essai\\a.xml\nC:\\essai\\rapport"))

    def test_relie_a_la_carte_graphique(self):
        """Un jeu qui plante pendant que la carte graphique est en erreur : la fiche le dit."""
        constats = enquete.examiner([plantage(), ev("nvlddmkm", 153, quand=T + MIN), plantage(T + 60 * MIN, "note.exe")])
        jeu, note = (next(c for c in constats if c.cle == f"plantage:{x}.exe") for x in ("jeu", "note"))
        self.assertIn("sans doute lié", jeu.cause)
        self.assertNotIn("sans doute lié", note.cause)


class TestArrets(unittest.TestCase):
    def un(self, evenements, **autres):
        arrets = [c for c in enquete.examiner(evenements, **autres) if c.genre in (BLEU, ARRET) or c.cle == "arret:bouton"]
        self.assertEqual(len(arrets), 1)
        return arrets[0]

    def coupure(self, quand=T, bouton="0"):
        return ev("Microsoft-Windows-Kernel-Power", 41, ["0"] * 6 + [bouton], quand, 1)

    def test_ecran_bleu(self):
        """Toutes les lignes du redémarrage ne font qu'un incident, avec son code, son rapport et sa chronologie."""
        c = self.un([ev("Microsoft-Windows-Kernel-Power", 41, [0x139] + ["0"] * 6, T, 1), ev("EventLog", 6008, ["12:00"], T + MIN / 6), bleu(T + MIN / 2)])
        self.assertEqual((c.genre, c.cle, c.titre, c.gravite), (BLEU, "bleu:139", "Écran bleu (139)", CRITIQUE))
        self.assertIn("030426-1000-01.dmp", c.rapports)
        self.assertIn("RECONSTITUTION", c.texte)
        self.assertEqual(c.texte.count("·  n° "), 3)  # les trois lignes de Windows y sont

    def test_le_pilote_en_cause(self):
        c = self.un([bleu()], pilotes={"030426-1000-01.dmp": "essai.sys"})
        self.assertEqual(c.composant, "essai.sys")
        self.assertIn("essai.sys", c.cause)

    def test_coupure_et_boite_noire(self):
        """Ce que Vigie mesurait juste avant est repris, et la surchauffe devient la piste."""
        releves = [(T - 3 * MIN, "carte graphique 97 °C", 97.0, 40), (T - 3 * 60 * MIN, "vieux", 99.0, 40)]
        c = self.un([self.coupure()], releves=releves)
        self.assertEqual((c.genre, c.cle), (ARRET, "arret:coupure"))
        self.assertIn("97 °C", c.cause)
        self.assertIn("carte graphique 97 °C", c.texte)
        self.assertNotIn("vieux", c.texte)
        self.assertIn("aucune mesure", self.un([self.coupure()]).texte)

    def test_ce_qui_precedait(self):
        """Une erreur de disque deux minutes avant, déjà dans la base ou lue en même temps, devient la piste."""
        disque = ev("disk", 153, [r"\Device\Harddisk1\DR1"], T - 2 * MIN, 3)
        self.assertIn("un disque répondait mal", self.un([self.coupure(), disque]).cause)
        autour = mock.Mock(return_value=[(T - 2 * MIN, "Matériel", "Disque 1 : lecture recommencée")])
        self.assertIn("un disque répondait mal", self.un([self.coupure()], autour=autour).cause)

    def test_eteint_avec_le_bouton(self):
        c = self.un([self.coupure(bouton="1")])
        self.assertEqual((c.cle, c.genre, c.gravite), ("arret:bouton", BLOCAGE, ELEVEE))

    def test_deux_arrets(self):
        constats = enquete.examiner([self.coupure(), self.coupure(T + 60 * MIN)])
        self.assertEqual([c.quand for c in constats], [T, T + 60 * MIN])


if __name__ == "__main__":
    unittest.main()
