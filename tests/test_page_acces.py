import threading
import time
import tkinter as tk
from unittest import mock

import acces
from droits import ECHEC, FERME, OUVERT, REFUSE, Droits
from page_acces import JUSTE_UNE_FOIS, RETIRER, PageAcces
from test_page_liste import Ecran


class TestAcces(Ecran):
    def setUp(self):
        super().setUp()
        self.app.droits = self.d = Droits("VigieTest")
        self.app.debloquer, self.app.colorer_menu = mock.Mock(), mock.Mock()
        mock.patch.object(acces, "ici", lambda: self.ici).start()
        self.ici = "ici"

    def page(self):
        p = PageAcces(self.racine, self.app)
        p.pack(fill="both", expand=True)
        p.montrer()
        self.racine.update()
        return p

    def boutons(self, p):
        return [x["text"] for x in (p.oui, p.autre) if x.winfo_ismapped()]

    def etat(self, p, **valeurs):
        for nom, valeur in {"garde": False, "en_cours": False, "refus": "", "etat": FERME, **valeurs}.items():
            setattr(self.d, nom, valeur)
        p.droits_changes(self.d.visible)
        self.racine.update()
        return p.champ.titre["text"], self.boutons(p)

    def test_ce_qu_elle_dit(self):
        p = self.page()
        for valeurs, titre, boutons in (
            ({}, "Autorise Vigie", ["Autoriser Vigie", "Plus tard"]),
            ({"en_cours": True}, "Windows te demande", ["En attente…"]),
            ({"refus": REFUSE}, "Tu n'as pas donné", ["Réessayer", "Plus tard"]),
            ({"refus": ECHEC}, "pas pu être gardé", ["Réessayer", JUSTE_UNE_FOIS]),
            ({"etat": OUVERT}, "jusqu'à ce que tu fermes", ["Autoriser Vigie"]),
            ({"etat": OUVERT, "en_cours": True}, "Windows te demande", ["En attente…"]),
            ({"garde": True}, "Gardé pour de bon", [RETIRER]),
        ):
            dit = self.etat(p, **valeurs)
            self.assertEqual((titre in dit[0], dit[1]), (True, boutons), dit)

    def test_depuis_les_sources(self):
        self.ici = None
        self.assertEqual(self.etat(self.page()), ("Pas encore débloqué", ["Débloquer", "Plus tard"]))

    def test_boutons(self):
        p = self.page()
        self.etat(p)
        p.oui.invoke()
        self.assertEqual(self.app.debloquer.call_count, 1)
        p.autre.invoke()
        self.assertEqual(self.app.ecrans, ["connexion"])
        self.etat(p, refus=ECHEC)
        p.autre.invoke()  # juste pour cette fois : l'échec reste, pour ne pas retenter la même chose
        self.assertEqual((self.app.debloquer.call_count, self.d.refus), (2, ECHEC))
        p.oui.invoke()  # réessayer : retenter de le garder
        self.assertEqual((self.app.debloquer.call_count, self.d.refus), (3, ""))
        self.etat(p, en_cours=True)
        p.oui.invoke()
        self.assertEqual(self.app.debloquer.call_count, 3)

    def test_retirer(self):
        for garde_encore, dit in ((False, "C'est retiré"), (True, "n'a pas pu le retirer")):
            p, suite = self.page(), threading.Event()
            self.etat(p, garde=True)
            with mock.patch.object(acces, "retirer", lambda: suite.wait(5)), mock.patch.object(acces, "garde", lambda: garde_encore):
                p.autre.invoke()
                self.racine.update()
                self.assertEqual((p.occupee, self.boutons(p)), (True, ["En attente…"]))
                suite.set()
                limite = time.monotonic() + 5
                while p.occupee and time.monotonic() < limite:
                    self.racine.update()
                    time.sleep(0.01)
            self.assertEqual((p.occupee, dit in p.champ.detail["text"]), (False, True), p.champ.detail["text"])
            p.montrer()  # revenir plus tard : l'annonce est passée
            self.assertNotIn(dit, p.champ.detail["text"])
            p.destroy()

    def test_tout_tient_dans_la_plus_petite_fenetre(self):
        self.racine.geometry("754x700+-9000+0")
        p = self.page()
        for x in self.dedans(p, tk.Label):
            if x["text"] and x["wraplength"]:
                self.assertLessEqual(x.winfo_reqwidth(), p.winfo_width(), x["text"])

    def dedans(self, ou, genre):
        return [y for x in ou.winfo_children() for y in ([x] if isinstance(x, genre) else []) + self.dedans(x, genre)]
