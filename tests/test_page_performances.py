import tempfile
import tkinter as tk
import types
import unittest
from unittest import mock

from comparaison import MODE_D_EMPLOI
from droits import ABSENT, ATTENTE, BIENTOT, DONNE, FERME, OUVERT, REFUSE, SANS_EFFET
from moteur import Journal
from page_performances import PagePerformances, expliquer
from performances import FIL, GPU, PLAFOND, Etat
from test_page_liste import Ecran, FausseApp


def partie(**change):
    return {"début": "2026-12-25 22:45:57", "jeu": "Partie", "durée (s)": "900", "limite": FIL, "carte graphique (%)": "63", "température max (°C)": "68", "images/s": "", "images/s au pire": "", "réglages": "", **change}


class TestExplication(unittest.TestCase):
    def test_jeu_a_sa_limite(self):
        dit = expliquer(partie(limite=PLAFOND, **{"images/s le plus souvent": "120 (91 %)"}))
        self.assertTrue(dit.startswith("Partie : le jeu est à son maximum. Ton PC suit"), dit)

    def test_ne_pas_accuser_sans_savoir(self):
        """Avant la 3.18, ou sans les images, un jeu à sa limite passait pour un jeu freiné."""
        self.assertIn("ne voyait pas les images", expliquer(partie()))
        self.assertIn("ne voyait pas les images", expliquer(partie(**{"images/s le plus souvent": ""})))
        self.assertIn("avec 119 images par seconde, le jeu était sans doute à sa limite de 120", expliquer(partie(**{"images/s": "119"})))
        for sur in ({"images/s": "91"}, {"images/s": "121"}, {"images/s": "119", "images/s le plus souvent": "119 (22 %)"}):
            self.assertIn("le processeur freine sans doute", expliquer(partie(**sur)), sur)
        self.assertIn("la carte graphique donne tout", expliquer(partie(limite=GPU)))


class TestPage(Ecran):
    def setUp(self):
        super().setUp()
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.journal = Journal(dossier.name)
        a = self.app = FausseApp()
        a.dossier, a.memoire_go, a.duree, a.debloquer = dossier.name, 32, str, mock.Mock()
        a.droits = types.SimpleNamespace(visible=FERME, garde=False, accord=ABSENT)
        a.surveillance = types.SimpleNamespace(parties=mock.Mock(en_cours=lambda: None), sonde=types.SimpleNamespace(carte=None))

    def page(self):
        p = PagePerformances(self.racine, self.app)
        p.pack(fill="both", expand=True)
        p.montrer()
        self.racine.update()
        return p

    def dire(self, p):
        """Ce que le bandeau dit et propose, ou None s'il n'est pas là."""
        return (p.bandeau.texte["text"], p.bandeau.bouton["text"]) if p.bandeau.winfo_ismapped() else None

    def test_bandeau(self):
        p = self.page()
        for accord, etat, attendu, bouton in (
            (ABSENT, FERME, "une seule fois", "Autoriser"),
            (ABSENT, ATTENTE, "dans une autre fenêtre", "En attente…"),
            (ABSENT, REFUSE, "rien n'a changé", "Réessayer"),
            (BIENTOT, FERME, "dès le prochain démarrage", "Dès maintenant"),
            (SANS_EFFET, FERME, "réserve cette mesure à l'administrateur", "Débloquer"),
        ):
            self.app.droits.accord = accord
            p.droits_changes(etat)
            self.racine.update()
            texte, nom = self.dire(p)
            self.assertEqual((attendu in texte, nom), (True, bouton), texte)
            p.bandeau.bouton.invoke()
            self.assertEqual(self.app.debloquer.call_args, mock.call(toujours=accord == ABSENT) if bouton != "En attente…" else None)
            self.app.debloquer.reset_mock()
            self.app.debloquer.call_args = None

    def test_pas_de_bandeau_quand_vigie_compte(self):
        self.app.droits.accord = DONNE
        p = self.page()
        self.assertIsNone(self.dire(p))
        self.app.droits.accord = ABSENT  # retiré dans Optimisation, puis de retour ici
        p.montrer()
        self.racine.update()
        self.assertIn("une seule fois", self.dire(p)[0])
        self.app.droits.garde = self.app.acces_complet = True  # la copie protégée les compte
        p.droits_changes(OUVERT)
        self.racine.update()
        self.assertIsNone(self.dire(p))

    def test_acces_complet_ouvert(self):
        """Ouvert par le cadenas, il ne dure pas : l'accord de compter reste à proposer. Donné, il n'y a plus rien à dire."""
        self.app.acces_complet = True
        self.journal.partie(partie())
        for accord, propose in ((ABSENT, True), (BIENTOT, False), (SANS_EFFET, False), (DONNE, False)):
            self.app.droits = types.SimpleNamespace(visible=OUVERT, garde=False, accord=accord)
            p = self.page()
            self.assertEqual(bool(self.dire(p)), propose, accord)
            self.assertEqual(p.comparaison.detail["text"], MODE_D_EMPLOI)  # rien d'autre ne manque
            if propose:
                self.assertEqual((self.dire(p)[1], "jusqu'à ce que tu la fermes" in self.dire(p)[0]), ("Autoriser", True))
                p.bandeau.bouton.invoke()
                self.app.debloquer.assert_called_once_with(toujours=True)
                p.droits_changes(REFUSE)
                self.assertEqual(self.dire(p)[1], "Réessayer")
            p.destroy()

    def test_ce_qui_manque_pour_comparer(self):
        self.journal.partie(partie())
        for accord, attendu in ((ABSENT, "Autorise d'abord Vigie"), (BIENTOT, "dès le prochain démarrage"), (SANS_EFFET, "Ouvre l'accès complet"), (DONNE, "Joue 3 parties")):
            self.app.droits.accord = accord
            p = self.page()
            self.assertTrue(p.comparaison.detail["text"].startswith(attendu) or attendu in p.comparaison.detail["text"], p.comparaison.detail["text"])
            self.assertEqual("Joue 3 parties" in p.comparaison.detail["text"], True)
            p.destroy()

    def test_en_direct(self):
        """À sa limite : en vert, pas en orange."""
        p = self.page()
        dit = mock.patch.object(p.champ, "dire").start()
        for images, titre, couleur in (([8.33] * 120, "Le jeu est à son maximum en ce moment", "ok"), (None, "Le processeur freine sans doute le jeu en ce moment", "alerte")):
            points = [types.SimpleNamespace(t=1000 + i, pc=Etat(45, 97, 60, 60, 0, 60, 84, 5.0, 12.0, images)) for i in range(40)]
            p.mesure(points)
            self.assertEqual((dit.call_args.args[0], dit.call_args.args[2]), (titre, couleur))

    def test_l_explication_tient_dans_sa_case(self):
        """Deux lignes, pas une de plus : la suite serait coupée."""
        self.racine.geometry("754x700+-9000+0")  # la fenêtre la plus étroite, sans le menu
        for change in ({}, {"images/s": "119"}, {"limite": GPU}, {"limite": PLAFOND, "images/s le plus souvent": "120 (91 %)"}, {"images/s": "91", "images/s le plus souvent": "91 (12 %)"}):
            self.journal.partie(partie(jeu="Dead by Daylight", **change))
            p = self.page()
            x = p.explication
            copie = tk.Label(p, text=x["text"], font=x["font"], wraplength=x["wraplength"], justify="left", padx=x["padx"], pady=x["pady"], bd=0)
            self.assertLessEqual(copie.winfo_reqheight(), x.winfo_height(), x["text"])
            p.destroy()


if __name__ == "__main__":
    unittest.main()
