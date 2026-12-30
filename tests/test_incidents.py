"""La base des incidents, dans un dossier temporaire."""

import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vigie"))

import incidents
from incidents import BLEU, DE_RETOUR, ELEVEE, EN_COURS, IGNORE, MINEURE, MOYENNE, NOUVEAU, PLANTAGE, RESEAU, RESOLU, Constat, Registre, recurrent, sans_pilote

T = datetime(2026, 3, 4, 12, 0)
JOUR = timedelta(days=1)


def constat(quand=T, cle="plantage:jeu.exe", **autres):
    return Constat(**{**dict(cle=cle, genre=PLANTAGE, composant="Jeu", titre="Jeu a planté", description="Il s'est fermé.", cause="Inconnue.", gravite=MINEURE, solution="Mets-le à jour.", bouton="", lien="", quand=quand, texte="détail"), **autres})


class Base(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dossier, True)
        self.r = Registre(self.dossier)


class TestRegistre(Base):
    def test_une_fiche(self):
        self.assertEqual(self.r.noter([constat()], maintenant=T), [1])
        f = self.r.fiche(1)
        self.assertEqual((incidents.nommer(f.numero), f.titre, f.statut, f.fois, f.premiere, f.derniere, f.gravite), ("INC-0001", "Jeu a planté", NOUVEAU, 1, T, T, MINEURE))
        p = self.r.passages(1)[0]
        self.assertEqual((p.quand, p.texte, p.lignes), (T, "détail", 1))
        self.assertIsNone(self.r.fiche(9))

    def test_une_rafale_ne_compte_qu_une_fois(self):
        self.r.noter([constat(T + timedelta(minutes=i)) for i in range(5)], maintenant=T)
        self.assertEqual((self.r.fiche(1).fois, self.r.passages(1)[0].lignes, self.r.passages(1)[0].fin), (1, 5, T + timedelta(minutes=4)))

    def test_un_rapport_complete_le_plantage(self):
        """Windows écrit le plantage, puis son rapport : une seule fois, avec les deux textes. Lu deux fois, il ne compte pas double."""
        self.r.noter([constat(marque="abc")], maintenant=T)
        rapport = constat(T + timedelta(seconds=5), marque="abc", ajout=True, texte="rapport", rapports=r"C:\essai\a.txt")
        for _ in range(2):
            self.r.noter([rapport], maintenant=T)
        (p,) = self.r.passages(1)
        self.assertEqual((p.texte, p.rapports), ("détail\n\nrapport", r"C:\essai\a.txt"))
        self.r.noter([constat(T + timedelta(minutes=1), marque="def")], maintenant=T)
        self.assertEqual(self.r.fiche(1).fois, 2)  # deux rapports différents : deux plantages

    def test_recidive(self):
        """Trois fois en trente jours : la gravité monte, et la fiche est dite récurrente."""
        for i in range(2):
            self.r.noter([constat(T + i * JOUR, repete=ELEVEE)], maintenant=T + i * JOUR)
        self.assertEqual((self.r.fiche(1).gravite, recurrent(self.r.fiche(1))), (MINEURE, False))
        self.r.noter([constat(T + 2 * JOUR, repete=ELEVEE)], maintenant=T + 2 * JOUR)
        f = self.r.fiche(1)
        self.assertEqual((f.gravite, f.recents, f.jours, recurrent(f)), (ELEVEE, 3, 3, True))
        self.r.entretenir(T + 60 * JOUR)
        f = self.r.fiche(1)
        self.assertEqual((f.gravite, f.recents, f.statut), (MINEURE, 0, RESOLU))
        self.assertIn("pas revenu", self.r.suivi(1)[-1][1])

    def test_de_retour(self):
        self.r.noter([constat()], maintenant=T)
        self.r.decider(1, RESOLU, T + JOUR)
        self.assertEqual((self.r.fiche(1).statut, self.r.fiche(1).retours), (RESOLU, 0))
        self.r.noter([constat(T + 2 * JOUR)], maintenant=T + 2 * JOUR)
        f = self.r.fiche(1)
        self.assertEqual((f.statut, f.retours, f.resolu_le, recurrent(f)), (DE_RETOUR, 1, None, True))
        self.assertEqual([x for _, x in self.r.suivi(1)], ["Marqué comme résolu", "De retour après avoir été résolu"])

    def test_ignore_reste_ignore(self):
        self.r.noter([constat()], maintenant=T)
        self.r.decider(1, IGNORE, T)
        self.r.noter([constat(T + JOUR)], maintenant=T + JOUR)
        self.assertEqual((self.r.fiche(1).statut, self.r.fiche(1).fois), (IGNORE, 2))  # compté, sans revenir dans la liste

    def test_rouvert_a_la_main_ne_se_referme_pas_seul(self):
        self.r.noter([constat()], maintenant=T + 60 * JOUR)
        self.assertEqual(self.r.fiche(1).statut, RESOLU)
        self.r.decider(1, NOUVEAU, T + 60 * JOUR)
        self.r.noter([constat(cle="autre", quand=T + 61 * JOUR)], maintenant=T + 61 * JOUR)
        self.assertEqual(self.r.fiche(1).statut, NOUVEAU)

    def test_ce_qui_dure(self):
        """Noté une fois, en cours, puis résolu quand Vigie ne le voit plus."""
        for i in range(3):
            self.r.noter([constat(T + i * JOUR, cle="place:C", etat=True)], maintenant=T)
        self.assertEqual((self.r.fiche(1).fois, self.r.en_cours("place:"), self.r.en_cours("autre:")), (1, {"place:C"}, set()))
        self.r.finir({"place:C", "inconnu"}, maintenant=T + 3 * JOUR)
        self.assertEqual((self.r.fiche(1).statut, self.r.passages(1)[0].fin, self.r.en_cours()), (RESOLU, T + 3 * JOUR, set()))
        self.r.noter([constat(T + 4 * JOUR, cle="place:C", etat=True)], maintenant=T + 4 * JOUR)
        self.assertEqual((self.r.fiche(1).statut, self.r.fiche(1).retours), (EN_COURS, 1))

    def test_deux_vigie_a_la_fois(self):
        """Si un autre a lu les mêmes journaux entre-temps, rien n'est compté deux fois."""
        self.assertEqual(self.r.noter([constat()], {"System": 10}, {}, T), [1])
        self.assertEqual(self.r.noter([constat(T + JOUR)], {"System": 10}, {}, T), [])
        self.assertEqual((self.r.fiche(1).fois, self.r.journaux()), (1, {"System": 10}))

    def test_les_vieux_textes_s_en_vont(self):
        self.r.noter([constat(T + i * timedelta(hours=1)) for i in range(incidents.TEXTES + 3)], maintenant=T + 3 * JOUR)
        passages = self.r.passages(1)
        self.assertEqual((len(passages), [bool(p.texte) for p in passages[-4:]]), (incidents.TEXTES + 3, [True, False, False, False]))

    def test_autour_et_signature(self):
        avant = self.r.signature()
        self.r.noter([constat(), constat(T + JOUR, cle="b", titre="B", gravite=MOYENNE)], maintenant=T)
        self.assertNotEqual(self.r.signature(), avant)
        self.assertEqual(self.r.autour(T, T + timedelta(minutes=1)), [(T, PLANTAGE, "Jeu a planté")])
        self.assertEqual([f.titre for f in self.r.lister()], ["B", "Jeu a planté"])

    def test_tout_ou_rien(self):
        with self.assertRaises(Exception):
            self.r.noter([constat(), constat(cle="b", titre=object())], {"System": 5}, maintenant=T)
        self.assertEqual((self.r.lister(), self.r.journaux()), ([], {}))

    def test_base_abimee(self):
        """Elle est mise de côté, et Vigie repart au lieu de ne plus rien noter."""
        self.r.fichier.write_bytes(b"ce n'est pas une base" * 100)
        self.r.noter([constat()], maintenant=T)
        self.assertEqual(len(self.r.lister()), 1)
        self.assertTrue((self.dossier / incidents.ABIMEE).exists())

    def test_les_jours_sans_plantage(self):
        """Un par plantage de l'année ; ni les autres erreurs, ni ce qui est ignoré."""
        self.r.noter([constat(), constat(T - 3 * JOUR), constat(T - 400 * JOUR), constat(cle="b", genre=RESEAU), constat(T - JOUR, cle="c")], maintenant=T)
        self.assertEqual(self.r.ages(T), (0, 1, 3))
        self.r.decider(self.r.lister()[-1].numero, IGNORE)
        self.r.decider(next(f.numero for f in self.r.lister() if f.cle == "c"), IGNORE)
        self.assertNotIn(1, self.r.ages(T))

    def test_le_pilote_trouve_apres_coup(self):
        """Le plus récent dont le fichier est lisible ; dit une seule fois, et seulement sur un écran bleu."""
        self.r.noter([constat(T - i * JOUR, cle="bleu:9f", genre=BLEU, marque=f"{i}.dmp") for i in range(3)] + [constat(marque="1.dmp")], maintenant=T)
        f = self.r.lister
        self.assertEqual([sans_pilote(x) for x in f()].count(True), 1)
        for _ in range(2):
            self.r.donner_les_pilotes({"1.dmp": "Essai (essai.sys)", "2.dmp": "Autre"})
        (bleu,), (jeu,) = ([x for x in f() if (x.genre == BLEU) == vrai] for vrai in (True, False))
        self.assertEqual((bleu.cause, bleu.composant, sans_pilote(bleu)), ("Pilote sans doute en cause : Essai (essai.sys). Inconnue.", "Essai (essai.sys)", False))
        self.assertEqual(jeu.cause, "Inconnue.")


if __name__ == "__main__":
    unittest.main()
