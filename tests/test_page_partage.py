import types
from unittest import mock

import egaliseur as e
import page_partage
import partage
import plateau
import surveille
from egaliseur import CASQUE
from page_partage import REMETTRE, SEPARER
from page_son import PARTAGE
from partage import Appli
from test_page_son import Base
from wasapi import ECRAN, OPTIQUE, Sortie

JEU, NAVIGATEUR = Appli(r"D:\Jeux\Essai.exe", "Essai", True, True, 0.4), Appli(r"C:\Web\Web.exe", "Web", False, True, 1.0)
OPT, ECR = Sortie("opt", "Prise optique", 2, OPTIQUE, False, 2, 0.0), Sortie("ecr", "Écran", 2, ECRAN, False, 2, 0.0)


class FauxPartage:
    def __init__(self):
        self.etat, self.en_cours, self.en_attente, self.ordres = "", False, [], []

    def commencer(self, *a):
        self.ordres.append(a)
        self.etat, self.en_cours = "marche", True

    def regler(self, *a):
        self.ordres.append(a)

    def arreter(self):
        self.ordres.append("arreter")
        self.etat, self.en_cours = "", False


class TestPagePartage(Base):
    def setUp(self):
        super().setUp()
        self.faux, self.lu = FauxPartage(), ([JEU, NAVIGATEUR], [OPT, ECR], True)
        self.app.ouvrir_partage = lambda: self.faux
        mock.patch.object(partage, "regarder", lambda: self.lu).start()
        mock.patch.object(partage, "nommer", lambda chemin, jeux=(): chemin.rsplit("\\", 1)[-1].split(".")[0].capitalize()).start()
        mock.patch.multiple(page_partage, SUIVRE_MS=1, GARDER_MS=1).start()

    def partager(self):
        self.ouvrir()
        self.cliquer(self.p.ecrans[PARTAGE])
        self.attendre(lambda: self.p.partage.applis is not None)
        return self.p.partage

    def dit(self, x):
        return x["text"].replace("\xa0", " ")

    def test_ouverture(self):
        """Le jeu ouvert est déjà choisi, à son volume du moment."""
        x = self.partager()
        self.assertEqual(self.rangee(x.choix), (["Essai", "Web"], ["Essai"]))
        self.assertEqual((x.toi, x.autres, self.dit(x.dits["toi"]), self.dit(x.dits["autres"])), (40, 100, "40 %", "100 %"))
        self.assertEqual((x.bouton["text"], x.bouton.actif, self.p.champ.titre["text"]), (SEPARER, True, "Ton partage"))
        self.assertIn("Prise optique", self.dit(x.par))
        self.assertIn("7.1", self.dit(x.savoir))
        self.assertEqual([b.principal for b in self.p.ecrans.values()], [False, False, True])
        self.assertEqual((self.p.zone.winfo_manager(), self.p.moteur.winfo_manager()), ("", ""))

    def test_separer_puis_remettre(self):
        x = self.partager()
        self.cliquer(x.bouton)
        self.attendre(lambda: not x.travail)
        self.assertEqual((self.faux.ordres, x.bouton["text"]), ([(JEU.chemin, "opt", 0.4, 1.0)], REMETTRE))
        self.assertIn("tu entends Essai à 40 %, tes potes à 100 %", self.dit(x.phrase))
        x.glissieres["autres"]._changer(80)
        self.assertEqual((self.faux.ordres[-1], self.dit(x.dits["autres"])), ((0.4, 0.8), "80 %"))
        self.attendre(lambda: e.Choix(self.app.dossier).partage == [JEU.chemin.lower(), 0.4, 0.8])
        self.cliquer(x.bouton)
        self.attendre(lambda: not x.travail)
        self.assertEqual((self.faux.ordres[-1], x.bouton["text"]), ("arreter", SEPARER))

    def test_au_clavier(self):
        x = self.partager()
        self.touche(x.glissieres["toi"], "<Left>")
        self.assertEqual(x.toi, 35)

    def test_changer_d_appli(self):
        """En plein partage, la suivante prend sa place ; chacune garde ses volumes."""
        x = self.partager()
        x._regler("autres", 70)
        x._garder()
        self.cliquer(x.bouton)
        self.attendre(lambda: not x.travail)
        self.cliquer(x.choix, "Web")
        self.attendre(lambda: not x.travail)
        self.assertEqual(self.faux.ordres[-1], (NAVIGATEUR.chemin, "opt", 1.0, 1.0))
        self.assertEqual(self.rangee(x.choix)[1], ["Web"])

    def test_retrouve_le_dernier(self):
        """Même fermé, avec ses deux volumes ; il se partagera dès qu'il s'ouvrira."""
        choix = e.Choix(self.app.dossier)
        choix.partage = [r"d:\jeux\vieux.exe", 0.25, 0.9]
        choix.garder()
        self.lu = ([NAVIGATEUR], [OPT], False)
        x = self.partager()
        self.assertEqual((self.rangee(x.choix), x.toi, x.autres), ((["Vieux", "Web"], ["Vieux"]), 25, 90))
        self.cliquer(x.bouton)
        self.attendre(lambda: not x.travail)
        self.assertEqual(self.faux.ordres, [(r"d:\jeux\vieux.exe", "opt", 0.25, 0.9)])
        self.assertNotIn("7.1", self.dit(x.savoir))

    def test_aucune_sortie_libre(self):
        self.lu = ([JEU], [], True)
        x = self.partager()
        self.assertEqual((x.bouton.actif, self.dit(x.par)), (False, ""))
        self.assertIn("deuxième sortie", self.dit(x.phrase))
        self.assertIn("mélangeur", self.dit(x.savoir))

    def test_rien_ne_joue(self):
        self.lu = ([], [OPT], False)
        x = self.partager()
        self.assertEqual(x.bouton.actif, False)
        self.assertIn("Lance ton jeu", self.dit(x.rien))

    def test_une_autre_sortie(self):
        x = self.partager()
        self.cliquer(x.autre)
        self.assertEqual(self.rangee(x.sorties), (["Prise optique", "Écran"], ["Prise optique"]))
        self.cliquer(x.sorties, "Écran")
        self.assertEqual((x.libre, x.sorties.winfo_manager()), ("ecr", ""))
        x._lire()
        self.attendre(lambda: not x.lecture)
        self.assertEqual(x.libre, "ecr")

    def test_ce_qui_se_passe(self):
        x = self.partager()
        self.faux.en_cours = True
        for etat, mot in (("", "Un instant"), ("silence", "C'est prêt"), ("fermee", "Relance-le"), ("relance", "relance-le une fois"), ("sans_casque", "ton casque")):
            self.faux.etat = etat
            self.p.partage_change()
            self.assertIn(mot, self.dit(x.phrase))
        self.lu = ([JEU], [], True)  # pendant un partage, la sortie empruntée n'est plus libre : ne pas dire qu'il en manque une
        x._lire()
        self.attendre(lambda: not x.lecture)
        self.assertEqual((x.libre, x.bouton.actif), ("opt", True))
        self.faux.en_cours, self.faux.etat = False, "panne"
        self.p.partage_change()
        self.assertIn("comme avant", self.dit(x.phrase))
        self.faux.etat, self.faux.en_attente = "", ["Essai"]
        self.p.partage_change()
        self.assertIn("Quand tu rouvriras Essai", self.dit(x.phrase))

    def test_aller_et_revenir(self):
        x = self.partager()
        self.cliquer(self.p.ecrans[CASQUE])
        self.assertEqual((self.p.champ.titre["text"], x.winfo_manager(), self.p.zone.winfo_manager(), self.p.moteur.winfo_manager(), x.minuteurs), ("Ton casque", "", "pack", "pack", {}))
        self.assertEqual([b.principal for b in self.p.ecrans.values()], [True, False, False])
        self.p.partage_change()
        self.assertEqual(self.p.champ.titre["text"], "Ton casque")
        self.cliquer(self.p.ecrans[PARTAGE])
        self.p.jeu_change(True)  # l'écran du casque, caché, ne doit pas revenir
        self.assertEqual(self.p.champ.titre["text"], "Ton partage")
        self.p.liberer()
        self.assertEqual((x.minuteurs, x.visible), ({}, False))
        self.p.montrer()
        self.assertTrue(x.visible)


class TestFenetre(Base):
    """La vraie fenêtre, sans l'ouvrir : quitter Vigie ne laisse pas un jeu muet."""

    def setUp(self):
        super().setUp()
        self.f = types.SimpleNamespace(partage=None, averti=[], _montrer_bulle=mock.Mock(), quitter=mock.Mock(), ouvrir=None)
        for nom in ("_peut_quitter", "_suivre_plateau"):
            setattr(self.f, nom, types.MethodType(getattr(surveille.Fenetre, nom), self.f))
        for nom in ("_ouvrir_apercu", "_fermer_apercu", "_signaler_lag", "_relancer"):
            setattr(self.f, nom, None)

    def test_quitter(self):
        self.assertFalse(self.f._suivre_plateau("quitter"))
        self.f.partage = FauxPartage()
        self.assertFalse(self.f._suivre_plateau("quitter"))
        self.f.partage.en_attente = ["Essai"]
        self.assertTrue(self.f._suivre_plateau("quitter"))  # un avertissement, une fois
        self.assertIn("Essai", self.f._montrer_bulle.call_args[0][0])
        self.assertEqual(self.f.quitter.call_count, 2)
        self.assertFalse(self.f._suivre_plateau("quitter"))
        self.assertEqual((self.f.quitter.call_count, self.f._montrer_bulle.call_count), (3, 1))

    def test_une_mise_a_jour_n_attend_pas(self):
        self.f.partage = FauxPartage()
        self.f.partage.en_attente = ["Essai"]
        self.assertFalse(self.f._suivre_plateau("ceder"))
        self.assertEqual((self.f.quitter.call_count, self.f._montrer_bulle.called), (1, False))
        dit = []
        plateau.Plateau._recevoir(types.SimpleNamespace(_dire=dit.append), None, plateau.WM_QUITTER, 0, 0)
        self.assertEqual(dit, ["ceder"])

    def test_pas_de_relance_pendant_un_partage(self):
        f = types.SimpleNamespace(surveillance=types.SimpleNamespace(en_test=mock.Mock(is_set=lambda: False), detecteur=types.SimpleNamespace(incident=None)), droits=types.SimpleNamespace(en_cours=False, visible=None), ecrans={}, partage=FauxPartage(), state=lambda: "withdrawn")
        self.assertFalse(surveille.Fenetre._occupee(f))
        f.partage.en_cours = True
        self.assertTrue(surveille.Fenetre._occupee(f))
