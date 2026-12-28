import json
import tempfile
import types
from pathlib import Path
from unittest import mock

import egaliseur as e
import page_partage
import partage
import plateau
import surveille
from egaliseur import CASQUE
from page_partage import ACTIVER, COUPER
from page_son import PARTAGE
from partage import Vue
from test_page_son import Base
from wasapi import ECRAN, OPTIQUE, Sortie

OPT, ECR = Sortie("opt", "Prise optique", 2, OPTIQUE, False, 2, 0.0), Sortie("ecr", "Écran", 2, ECRAN, False, 2, 0.0)


class FauxPartage:
    def __init__(self):
        self.etat, self.appli, self.actif, self.en_cours, self.en_attente, self.ordres = "", "", False, False, [], []

    def activer(self, *a):
        self.ordres.append(a)
        self.actif = True

    def couper(self):
        self.ordres.append("couper")
        self.actif = self.en_cours = False

    def regler(self, *a):
        self.ordres.append(a)

    def fermer(self):
        self.ordres.append("fermer")

    def demarrer(self):
        self.ordres.append("demarrer")


class TestPagePartage(Base):
    def setUp(self):
        super().setUp()
        self.faux, self.lu = FauxPartage(), Vue([OPT, ECR], True, 0.4, True)
        self.app.ouvrir_partage = lambda: self.faux
        mock.patch.object(partage, "regarder", lambda: self.lu).start()
        mock.patch.multiple(page_partage, SUIVRE_MS=1, GARDER_MS=1).start()

    def partager(self):
        self.ouvrir()
        self.cliquer(self.p.ecrans[PARTAGE])
        self.attendre(lambda: self.p.partage.vue is not None)
        return self.p.partage

    def relire(self, lu):
        self.lu = lu
        self.p.partage._lire()
        self.attendre(lambda: not self.p.partage.lecture)

    def dit(self, x):
        return x["text"].replace("\xa0", " ")

    def garde(self):
        return e.Choix(self.app.dossier).partage

    def test_ouverture(self):
        x = self.partager()
        self.assertEqual((self.dit(x.dits["toi"]), self.dit(x.dits["autres"]), x.bouton["text"], x.bouton.actif, self.p.champ.titre["text"]), ("100 %", "100 %", ACTIVER, True, "Ton partage"))
        self.assertIn("volume Windows (40 %)", self.dit(x.details["toi"]))
        self.assertIn("Prise optique", self.dit(x.par))
        self.assertIn("7.1", self.dit(x.savoir))
        self.assertIn("Active-le une fois", self.dit(x.phrase))
        self.assertEqual([b.principal for b in self.p.ecrans.values()], [False, False, True])
        self.assertEqual((self.p.zone.winfo_manager(), self.p.moteur.winfo_manager()), ("", ""))

    def test_volume_de_windows(self):
        x = self.partager()
        self.relire(self.lu._replace(volume=0.55))
        self.assertIn("(55 %)", self.dit(x.details["toi"]))
        self.relire(self.lu._replace(volume=None))
        self.assertTrue(self.dit(x.details["toi"]).endswith("Windows"))

    def test_activer_puis_couper(self):
        """Retenu : la prochaine Vigie le fera toute seule."""
        x = self.partager()
        self.cliquer(x.bouton)
        self.assertEqual((self.faux.ordres, x.bouton["text"], self.garde()), ([(1.0, 1.0, None)], COUPER, [True, 1.0, 1.0, None]))
        self.assertIn("C'est prêt", self.dit(x.phrase))
        x.glissieres["toi"]._changer(80)
        self.assertEqual((self.faux.ordres[-1], self.dit(x.dits["toi"])), ((0.8, 1.0), "80 %"))
        self.attendre(lambda: self.garde() == [True, 0.8, 1.0, None])
        self.cliquer(x.bouton)
        self.assertEqual((self.faux.ordres[-1], x.bouton["text"], self.garde()), ("couper", ACTIVER, [False, 0.8, 1.0, None]))

    def test_au_clavier(self):
        x = self.partager()
        self.touche(x.glissieres["toi"], "<Left>")
        self.assertEqual(x.toi, 95)

    def test_retrouve_ses_volumes(self):
        choix = e.Choix(self.app.dossier)
        choix.partage = [True, 0.25, 0.9, "ecr"]
        choix.garder()
        self.faux.actif = True
        x = self.partager()
        self.assertEqual((x.toi, x.autres, x.libre, x.bouton["text"]), (25, 90, "ecr", COUPER))

    def test_aucune_sortie_libre(self):
        self.lu = Vue([], True, 0.4, True)
        x = self.partager()
        self.assertEqual((x.bouton.actif, self.dit(x.par)), (False, ""))
        self.assertIn("deuxième sortie", self.dit(x.phrase))
        self.assertIn("mélangeur", self.dit(x.savoir))
        self.faux.actif = True  # débranchée depuis : on peut toujours le couper
        x.dire_l_etat()
        self.assertEqual((x.bouton.actif, x.bouton["text"]), (True, COUPER))

    def test_vieux_windows(self):
        """Seul l'écran entier s'y voit : le dire."""
        self.lu, self.faux.actif = Vue([OPT], False, 0.4, False), True
        x = self.partager()
        self.assertIn("ton écran entier", self.dit(x.phrase))
        self.assertIn("Sur ce Windows", self.dit(x.savoir))
        self.assertNotIn("7.1", self.dit(x.savoir))

    def test_une_autre_sortie(self):
        x = self.partager()
        self.cliquer(x.bouton)
        self.cliquer(x.autre)
        self.assertEqual(self.rangee(x.sorties), (["Prise optique", "Écran"], ["Prise optique"]))
        self.cliquer(x.sorties, "Écran")
        self.assertEqual((x.libre, x.sorties.winfo_manager(), self.faux.ordres[-1], self.garde()[3]), ("ecr", "", (1.0, 1.0, "ecr"), "ecr"))
        self.relire(self.lu)
        self.assertEqual(x.libre, "ecr")
        self.relire(self.lu._replace(libres=[OPT]))  # débranchée : l'autre dépanne, sans oublier le choix
        self.assertEqual((x.libre, x.voulue), ("opt", "ecr"))

    def test_ce_qui_se_passe(self):
        x = self.partager()
        self.faux.actif = self.faux.en_cours = True
        self.faux.appli = r"d:\jeux\essai.exe"
        for etat, mot in (("", "Un instant"), ("marche", "tu entends à 100 %, tes potes à 100 %"), ("silence", "rien ne joue"), ("relance", "n'est pas passé dans le partage"), ("sans_casque", "ton casque")):
            self.faux.etat = etat
            self.p.partage_change()
            self.assertIn(mot, self.dit(x.phrase))
        self.relire(Vue([], True, 0.4, True))  # pendant un partage, la sortie empruntée n'est plus libre : ne pas dire qu'il en manque une
        self.assertEqual((x.libre, x.bouton.actif), ("opt", True))
        self.faux.en_cours, self.faux.etat = False, "panne"
        self.p.partage_change()
        self.assertIn("prochain partage", self.dit(x.phrase))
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
        self.assertEqual(self.f.partage.ordres[-1], "demarrer")  # et sa sortie l'attend toujours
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

    def test_active_au_demarrage(self):
        """Sans rien charger tant que personne ne s'en est servi."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.assertIsNone(surveille._separe(d))
            for contenu, attendu in ((None, None), ([True, 0.4, 1, "ecr"], [0.4, 1, "ecr"]), ([False, 0.4, 1, None], None), (["abîmé"], None)):
                (d / "son.json").write_text(json.dumps({"partage": contenu}, indent=1), "utf-8")
                self.assertEqual(surveille._separe(d), attendu, contenu)
            choix = e.Choix(d)
            choix.partage = [True, 1.0, 1.0, None]
            choix.garder()
            self.assertEqual(surveille._separe(d), [1.0, 1.0, None])
