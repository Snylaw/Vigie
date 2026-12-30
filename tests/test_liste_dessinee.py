"""La liste et les puces dessinées : ce qui se voit, ce qui se clique, ce qui glisse."""

import gc
import unittest
from unittest import mock

import liste_dessinee
import mouvement
from liste_dessinee import Case, Liste, Phrase, Puces, Titre
from test_page_liste import Ecran, FausseApp, px


class Dessins(Ecran):
    def liste(self, blocs):
        liste = Liste(self.racine, px, FausseApp.c)
        liste.pack(fill="both", expand=True)
        liste.poser(blocs)
        self.racine.update()
        return liste

    def test_le_bas_d_une_longue_liste_est_dessine_apres(self):
        blocs = [Phrase(f"ligne {i}") for i in range(300)]
        liste = self.liste(blocs)
        liste.redessiner()
        self.assertTrue(liste.a_dessiner)  # seul ce qui se voit est posé d'abord
        self.assertGreater(liste.total, liste.fin_dessinee)  # l'ascenseur connaît déjà la longueur
        liste.finir_de_dessiner()
        self.assertEqual(liste.a_dessiner, [])
        self.assertTrue(all(a.bas <= b.y for a, b in zip(blocs, blocs[1:])))

    def test_un_bloc_qui_grandit_pousse_les_suivants(self):
        premier, second = Phrase("court"), Phrase("suite")
        liste = self.liste([premier, second])
        avant = second.y
        premier.texte = "une\nphrase\nsur\nquatre lignes"
        liste.maj(premier)
        self.assertGreater(second.y, avant)

    def test_la_case_se_clique(self):
        clics = []
        case = Case("à effacer", False, lambda: clics.append(1))
        liste = self.liste([Titre("Restes"), case])
        liste.zones[f"{case.tag}:case"][1]()
        self.assertEqual(clics, [1])

    def places(self, liste):
        liste.finir_de_dessiner()
        return [(b.texte, b.y, tuple(liste.toile.bbox(b.tag))) for b in liste.blocs]

    def test_plier_puis_deplier_remet_tout_a_sa_place(self):
        titre, suivant = Titre("Jeux", lambda: None), Titre("Logiciels", lambda: None)
        cartes = [Phrase(f"carte {i}") for i in range(60)]
        liste = self.liste([titre, *cartes, suivant, Phrase("dernier")])
        avant = self.places(liste)
        liste.plier([titre, suivant, liste.blocs[-1]], titre)
        liste.finir_de_glisser()
        self.assertEqual(liste.toile.find_withtag(cartes[0].tag), ())
        self.assertLess(suivant.y, 120)
        liste.plier([titre, *cartes, suivant, liste.blocs[-1]], titre)
        self.assertTrue(liste.a_dessiner)  # déplier ne pose pas soixante cartes d'un coup
        liste.finir_de_glisser()
        self.assertEqual(self.places(liste), avant)
        self.assertEqual(liste.toile.find_withtag("voile"), ())

    def test_redessiner_pendant_un_mouvement_le_termine(self):
        titre = Titre("Jeux", lambda: None)
        liste = self.liste([titre, Phrase("carte")])
        with mock.patch.object(liste_dessinee, "animer"):  # le mouvement n'avance pas
            liste.plier([titre], titre)
        liste.redessiner()
        self.assertEqual((liste.toile.find_withtag("voile"), liste.apres_le_glissement), ((), None))

    def test_un_dessin_garde_son_image_quand_le_cache_se_vide(self):
        case = Case("à effacer", False, lambda: None)
        liste = self.liste([case])
        dessin = liste.image(case.tag, 0, 0, liste.images.arrondi(20, 20, 4, "#112233", "#000000"))
        liste.images.gardees.clear()
        gc.collect()
        self.assertIn(liste.toile.itemcget(dessin, "image"), self.racine.image_names())

    def test_une_puce_qui_sort_ne_repond_plus(self):
        clics = []
        puces = Puces(self.racine, px, clics.append)
        puces.montrer([("a", "A", False), ("b", "B", False)])
        puces.vise = "b"
        puces.montrer([("a", "A", False)])
        puces._agir("b")
        self.assertEqual((clics, puces.vise), ([], None))

    def test_les_puces_ne_se_chevauchent_pas(self):
        puces = Puces(self.racine, px, lambda cle: None)
        puces.pack(fill="x")
        self.racine.update()
        for voulus in (["a", "b", "c", "d"], ["c", "d"], ["a", "b", "c", "d"]):
            puces.montrer([(c, f"Puce {c}", False) for c in voulus])
            mouvement.tout_finir(puces)
            self.racine.update()
            boites = [puces.bbox(f"i{puces.puces[c][0]}") for c in voulus]
            self.assertTrue(all(a[2] <= b[0] for a, b in zip(boites, boites[1:])), boites)


if __name__ == "__main__":
    unittest.main()
