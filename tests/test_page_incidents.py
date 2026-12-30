"""L'écran Centre des incidents, avec une base inventée dans un dossier temporaire."""

import shutil
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import liste_dessinee
import mouvement
import page_incidents
from incidents import BLEU, CRITIQUE, DE_RETOUR, ELEVEE, IGNORE, MINEURE, MOYENNE, NOUVEAU, PLANTAGE, RESEAU, RESOLU, WINDOWS, Constat, Registre
from page_incidents import A_TRAITER, RECURRENTS, RESOLUS, TOUS, Actions, Carte, PageIncidents, Rubriques, dire_date, en_texte, rubriques
from test_page_liste import Ecran, FausseApp

T = datetime.now().replace(microsecond=0) - timedelta(hours=2)


def constat(cle, titre, genre, gravite, quand=T, **autres):
    return Constat(**{**dict(cle=cle, genre=genre, composant="Essai", titre=titre, description=f"Description de {titre}.", cause="Une cause.", gravite=gravite, solution="Une solution.", bouton="", lien="", quand=quand, texte=f"journal de {titre}"), **autres})


class TestTextes(unittest.TestCase):
    def test_dates(self):
        ici = datetime(2026, 3, 4, 12, 0)
        for quand, texte in ((datetime(2026, 3, 4, 9, 5), "aujourd'hui à 9:05"), (datetime(2026, 3, 3, 23, 0), "hier à 23:00"), (datetime(2026, 1, 1, 8, 0), "le 1er janv. à 8:00"), (datetime(2025, 12, 31, 8, 0), "le 31 déc. 2025 à 8:00")):
            self.assertEqual(dire_date(quand, ici), texte)


class TestPage(Ecran):
    def setUp(self):
        super().setUp()
        liste_dessinee._MESURES.clear()  # des polices d'une autre fenêtre, déjà détruite
        avant, mouvement.COUPE = mouvement.COUPE, True
        self.addCleanup(setattr, mouvement, "COUPE", avant)
        dossier = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, dossier, True)
        self.r = Registre(dossier)
        self.r.noter(
            [
                constat("bleu", "Écran bleu (139)", BLEU, CRITIQUE, bouton="Réparer Windows", lien="faire:windows\t", rapports=r"C:\essai\a.dmp"),
                constat("jeu", "Jeu a planté", PLANTAGE, MOYENNE),
                *(constat("wifi", "Wi-Fi perdu", RESEAU, MINEURE, T - timedelta(days=i)) for i in range(4)),
                constat("vieux", "Vieille erreur", WINDOWS, ELEVEE, T - timedelta(days=90)),
            ],
            {"System": 1},
        )
        self.agir = mock.Mock(return_value=(True, "Windows est réparé."))
        self.veille = mock.Mock(registre=self.r)
        self.page = PageIncidents(self.racine, FausseApp(), self.veille, self.agir)
        self.page.pack(fill="both", expand=True)

    def ouvrir(self):
        self.page.montrer()
        self.attendre(lambda: not self.page.occupee and self.page.verifie)
        return self.page

    def titres(self):
        return [b.f.titre for b in self.page.zone.blocs if isinstance(b, Carte)]

    def numero(self, titre):
        return next(f.numero for f in self.r.lister() if f.titre == titre)

    def ecrit(self):
        toile = self.page.zone.toile
        self.page.zone.finir_de_dessiner()
        return "\n".join(toile.itemcget(i, "text") for i in toile.find_all() if toile.type(i) == "text")

    def test_la_liste(self):
        """D'abord ce qui reste à traiter, du plus grave au moins grave ; les mineurs sont comptés, repliés."""
        p = self.ouvrir()
        self.assertEqual((p.vue, self.titres()), (A_TRAITER, ["Écran bleu (139)", "Jeu a planté"]))
        self.assertIn("Mineure (1)", self.ecrit())
        self.assertIn("démarrages lents", self.ecrit())  # un journal que Windows refuse : c'est dit
        self.assertEqual((p.champ.nom["text"], p.champ.titre["text"], p.champ.etat), ("Centre des incidents", "1 incident grave à regarder", "panne"))
        p._replier(MINEURE)
        self.assertIn("Wi-Fi perdu", self.titres())
        self.veille.lire.assert_called_once()

    def test_les_vues_et_les_filtres(self):
        p = self.ouvrir()
        for vue, attendus in ((RECURRENTS, ["Wi-Fi perdu"]), (RESOLUS, ["Vieille erreur"])):
            p._choisir_la_vue(vue)
            self.assertEqual(self.titres(), attendus)
        p._choisir_la_vue(TOUS)
        p._choisir_un_filtre("Applications")
        self.assertEqual(self.titres(), ["Jeu a planté"])
        p._choisir_un_filtre("Réseau")
        self.assertEqual({f.titre for f in p.choisies()}, {"Jeu a planté", "Wi-Fi perdu"})
        p._reinitialiser()
        p._choisir_un_filtre("trier")
        self.assertEqual(self.titres(), [f.titre for f in self.r.lister()])  # par date
        self.assertIn("démarrages lents", self.ecrit())  # un journal que Windows refuse : c'est dit

    def test_la_recherche(self):
        """Par mot, par numéro ou par gravité ; elle déplie ce qui est replié."""
        p = self.ouvrir()
        for mots, attendus in (("perdu", ["Wi-Fi perdu"]), ("inc-0001", ["Écran bleu (139)"] if self.numero("Écran bleu (139)") == 1 else None), ("critique bleu", ["Écran bleu (139)"]), ("licorne", [])):
            p.saisie.mettre(mots)
            p._chercher()
            if attendus is not None:
                self.assertEqual(self.titres(), attendus, mots)
        self.assertIn("Aucun incident trouvé", [x["text"] for x in self.dedans(p.zone.toile, page_incidents.tk.Label)])

    def test_une_fiche_dit_tout(self):
        """Les dix rubriques demandées, puis les journaux et les rapports."""
        p = self.ouvrir()
        p.voir(self.numero("Écran bleu (139)"))
        noms = [nom for nom, _, _ in next(b for b in p.zone.blocs if isinstance(b, Rubriques)).lignes]
        self.assertEqual(noms, ["Identifiant", "Date et heure", "Type de bug", "Logiciel ou composant", "Description", "Cause probable", "Niveau de gravité", "Solution recommandée", "Récidives", "Statut"])
        ecrit = self.ecrit()
        for attendu in ("INC-000", f"{T:%d/%m/%Y à %H:%M:%S}", "Critique", "Une cause.", "Une solution.", "journal de Écran bleu (139)", r"C:\essai\a.dmp"):
            self.assertIn(attendu, ecrit)
        self.assertFalse(p.puces.winfo_manager())
        p.revenir()
        self.assertTrue(p.puces.winfo_manager())
        self.assertIn("Écran bleu (139)", self.titres())

    def test_les_recidives(self):
        p = self.ouvrir()
        p.voir(self.numero("Wi-Fi perdu"))
        self.assertIn("Problème récurrent : il est arrivé sur 4 jours", self.ecrit())
        self.assertEqual(self.ecrit().count("journal de Wi-Fi perdu"), 1)  # la dernière fois est dépliée
        p._deplier(1)
        self.assertEqual(self.ecrit().count("journal de Wi-Fi perdu"), 2)

    def test_decider(self):
        """Résolu ou ignoré à la main, puis rouvert ; la fiche ouverte et la liste suivent."""
        p, n = self.ouvrir(), self.numero("Jeu a planté")
        p.voir(n)
        for statut in (RESOLU, NOUVEAU, IGNORE):
            p.decider(n, statut)
            self.assertEqual((self.r.fiche(n).statut, p.actions.f.statut, p.ouverte), (statut, statut, n))
        p.revenir()
        self.assertNotIn("Jeu a planté", self.titres())

    def test_aucune_reparation_sans_oui(self):
        """Le bouton n'ouvre qu'une question. Annuler ne lance rien ; dire oui lance, puis la fiche et son suivi le racontent."""
        p, n = self.ouvrir(), self.numero("Écran bleu (139)")
        p.voir(n)
        cartes = []
        with mock.patch.object(page_incidents, "Accord", lambda page, titre, explication, verbe, oui: cartes.append((titre, oui))):
            p.ouvrir("faire:windows\t", p.actions)
            self.assertEqual(cartes[0][0], "Faire réparer Windows ?")
            p.update()
            self.agir.assert_not_called()
            self.assertFalse(p.occupee)
            cartes[0][1]()
            self.attendre(lambda: not p.occupee)
        self.agir.assert_called_once_with("windows\t")
        self.assertIn("Windows est réparé.", self.ecrit())
        self.assertIn("Windows est réparé.", self.r.suivi(n)[-1][1])
        self.assertEqual(self.r.fiche(n).statut, NOUVEAU)  # c'est la personne, ou le temps, qui dira si c'est résolu

    def test_la_question(self):
        """La vraie carte : ni Échap ni « Annuler » ne disent oui."""
        p, oui = self.ouvrir(), mock.Mock()
        for reponse, appels in ((lambda c: c._repondre("annuler"), 0), (lambda c: c.fermer(), 0), (lambda c: c._repondre("oui"), 1)):
            carte = page_incidents.Accord(p, "Titre", "Explication", "Réparer", oui)
            reponse(carte)
            self.assertEqual(oui.call_count, appels)
            carte.destroy()

    def test_les_reparations_ont_leur_explication(self):
        self.assertEqual(set(page_incidents.ACCORDS), {"windows", "disque", "redemarrer"})

    def test_quitter_la_fiche_pendant_une_reparation(self):
        """Elle continue ; en revenant, la fiche dit qu'elle tourne, et ne permet pas de la relancer."""
        p, n, suite = self.ouvrir(), self.numero("Écran bleu (139)"), threading.Event()
        self.addCleanup(suite.set)
        p.agir = lambda demande: suite.wait(5) and (True, "Fini.")
        p.voir(n)
        actions = p.actions
        page_incidents.PageListe.ouvrir(p, "faire:windows\t", actions)
        p.revenir()
        p.voir(n)
        self.assertIs(p.actions, actions)
        self.assertTrue(p.actions.occupe)
        suite.set()
        self.attendre(lambda: not p.occupee)
        self.assertFalse(p.actions.occupe)

    def test_copier(self):
        p, n = self.ouvrir(), self.numero("Écran bleu (139)")
        p.voir(n)
        with mock.patch.object(p, "clipboard_clear"), mock.patch.object(p, "clipboard_append") as copie:
            p.copier()
        texte = copie.call_args.args[0]
        for nom, dit, _ in rubriques(self.r.fiche(n)):
            self.assertIn(f"{nom} : {dit}", texte)
        self.assertIn("journal de Écran bleu (139)", texte)
        self.assertEqual(texte, en_texte(self.r.fiche(n), self.r.passages(n)))
        self.assertIn("Relis-la avant de l'envoyer", p.actions.phrase)

    def test_ce_qui_arrive_pendant_qu_on_regarde(self):
        """La base change : la page suit. Rien n'a changé : elle ne relit pas."""
        p = self.ouvrir()
        with mock.patch.object(self.r, "lister", wraps=self.r.lister) as lister:
            p.relire()
            lister.assert_not_called()
        self.r.decider(self.numero("Jeu a planté"), RESOLU, T + timedelta(minutes=30))
        time.sleep(0.02)
        self.r.noter([constat("jeu", "Jeu a planté", PLANTAGE, MOYENNE, T + timedelta(hours=1)), constat("neuf", "Tout neuf", WINDOWS, ELEVEE)])
        p.relire()
        self.assertIn("Tout neuf", self.titres())
        self.assertEqual(p.cartes[self.numero("Jeu a planté")].f.statut, DE_RETOUR)

    def test_depuis_une_bulle(self):
        """La fiche s'ouvre dès que la base est lue."""
        n = self.numero("Écran bleu (139)")
        self.page.voir_bientot(n)
        self.ouvrir()
        self.assertEqual(self.page.ouverte, n)
        self.assertIsInstance(self.page.actions, Actions)

    def test_verifier_encore(self):
        """Rien de neuf : les filtres reviennent quand même après le cercle."""
        p = self.ouvrir()
        p.lancer(cacher=True)
        self.attendre(lambda: not p.occupee and not p.progres)
        self.assertTrue(p.puces.winfo_manager() and p.filtres.winfo_manager())

    def test_rien_du_tout(self):
        dossier = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, dossier, True)
        self.page.registre = Registre(dossier)
        p = self.ouvrir()
        self.assertEqual((p.champ.titre["text"], p.champ.etat), ("Aucun incident à traiter", "ok"))
        self.assertIn("Rien à traiter", [x["text"] for x in self.dedans(p.zone.toile, page_incidents.tk.Label)])


if __name__ == "__main__":
    unittest.main()
