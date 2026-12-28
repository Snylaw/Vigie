import gc
import shutil
import tempfile
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import debit
import dessin
import diagnostic
import orbite
from debit import Phase, ResultatTest
from moteur import Mesure


def px(n):
    return n


def mesure(t, net=12, box=4, operateur=8, services=None):
    m = Mesure(t, box, [net, net], True, "Câble", None)
    m.operateur, m.services = operateur, {"Discord": 20} if services is None else services
    return m


class AvecFenetre(unittest.TestCase):
    def _fermer(self):
        """Détruit ses images ici : plus tard, un autre fil s'en chargerait, et Tcl arrêterait tout."""
        self.racine.destroy()
        self.racine = self.s = None
        gc.collect()


class TestOrbite(AvecFenetre):
    def setUp(self):
        self.racine = tk.Tk()
        self.racine.withdraw()
        self.racine.px = px
        self.racine.configure(bg=dessin.COULEURS["fond"])
        self.addCleanup(self._fermer)
        dessin.preparer_polices(self.racine)
        self.racine.overrideredirect(True)
        self.racine.geometry("900x560+-9000+0")
        self.racine.deiconify()
        coupe = mock.patch.object(dessin.mouvement, "COUPE", True)  # tout est tout de suite à sa place
        coupe.start()
        self.addCleanup(coupe.stop)

    def orbite(self, mesures):
        o = orbite.Orbite(self.racine, px)
        o.pack(fill="both", expand=True)
        self.racine.update()
        for m in mesures:
            o.cadran.ajouter(m)
        o.montrer(mesures[-1], mesures, "Câble", "Freebox", "ok", None)
        o.cadran.dire("Tout va bien", "jusqu'à internet", "ok", mesures[-1].net)
        o.cadran.dessiner()
        return o

    def valeurs(self, o):
        return {cle: carte.valeur["text"] for cle, carte in o.cartes.items()}

    def centre(self, o):
        return [o.cadran.itemcget(x, "text") for x in ("nombre", "unite", "titre", "detail")]

    def test_une_mesure_arrive_avant_le_premier_dessin(self):
        """Au lancement, Windows n'a pas encore donné sa taille au cercle."""
        o = orbite.Orbite(self.racine, px)
        o.cadran.ajouter(m := mesure(1))
        o.montrer(m, [m], "Câble", "Freebox", "ok", None)
        self.assertEqual((self.valeurs(o)["net"], o.plein["text"]), ("12", "Trait plein : 200 ms"))

    def test_les_cartes_entourent_le_cercle(self):
        """Trois de chaque côté, sans le toucher ni se chevaucher, même dans la plus petite fenêtre."""
        o = self.orbite([mesure(1)])
        for taille in ("900x560", "770x440", "1500x800"):
            self.racine.geometry(taille)
            self.racine.update()
            milieu, rayon = o.winfo_width() / 2, o.cadran.cote / 2
            for cles, gauche in ((orbite.GAUCHE, True), (orbite.DROITE, False)):
                bas = 0
                for cle in cles:
                    x = o.cartes[cle]
                    self.assertGreaterEqual(x.winfo_y(), bas)
                    bas = x.winfo_y() + x.winfo_height()
                    self.assertGreaterEqual(x.winfo_x(), 0)
                    self.assertLessEqual(x.winfo_x() + x.winfo_width(), o.winfo_width())
                    self.assertTrue(x.winfo_x() + x.winfo_width() <= milieu - rayon if gauche else x.winfo_x() >= milieu + rayon)
                self.assertLessEqual(bas, o.winfo_height() - o.PIED)

    def test_une_seconde_du_cercle_remet_les_cartes_a_ce_moment(self):
        o = self.orbite([mesure(t, net=None if t == 5 else 12, box=40 if t == 5 else 4) for t in range(20)])
        self.assertEqual(self.valeurs(o), {"trafic": "↓ 0,0", "box": "4", "oper": "8", "net": "12", "service": "20", "pertes": "1"})
        o.cadran._viser(5)
        self.assertEqual((o.cartes["box"].valeur["text"], o.cartes["net"].valeur["text"], o.cartes["net"].panne), ("40", "Rien", True))
        self.assertEqual(self.centre(o)[3], "Souci sur la ligne internet")
        o.cadran._viser(None)
        self.assertEqual((o.cartes["box"].valeur["text"], o.cartes["net"].panne, self.centre(o)[2]), ("4", False, "Tout va bien"))

    def test_une_carte_montre_son_etape_sur_le_cercle(self):
        o = self.orbite([mesure(t, box=150 if t == 3 else 4) for t in range(20)])
        direct = {place: x[0] for place, x in o.cadran.traits.items()}
        o.viser("box")
        self.assertEqual([place for place, x in o.cadran.traits.items() if x[1] == "alerte"], [3])
        self.assertLess(o.cadran.traits[4][0], direct[4])  # la box répond plus vite qu'internet
        self.assertEqual(self.centre(o), ["4", "ms", "Freebox", "Entre 4 et 150 ms\n1 seconde trop lente"])
        self.assertTrue(o.cartes["box"].eclairee)
        o.viser("trafic")
        self.assertEqual((self.centre(o)[1], o.plein["text"]), ("Mbit/s", "Trait plein : 10 Mbit/s"))
        o._quitter()
        self.assertEqual((o.cadran.etape, self.centre(o)[2], {place: x[0] for place, x in o.cadran.traits.items()}), (None, "Tout va bien", direct))

    def test_un_clic_garde(self):
        """La carte reste sur le cercle une fois la souris partie ; un second clic, ou Échap, la rend. Une seconde aussi."""
        o = self.orbite([mesure(t) for t in range(20)])
        o.epingler("oper")
        o._quitter()
        self.assertEqual((o.cadran.etape, o.duree["text"]), ("oper", "Gardé. Échap pour revenir"))
        o.viser("net")
        o._quitter()
        self.assertEqual(o.cadran.etape, "oper")
        o.epingler("oper")
        self.assertEqual((o.cadran.etape, o.duree["text"]), (None, "3 dernières minutes"))
        c = o.cadran
        x, y = c._point(7, 230)
        souris = mock.Mock(x=round(x + (c.winfo_width() - c.cote) / 2), y=round(y + (c.winfo_height() - c.cote) / 2))
        c._pointer(souris)
        c._cliquer(souris)
        self.assertEqual((c.epingle, c.vise.t), (7, 7))
        self.assertTrue(o.lacher())
        self.assertEqual((c.epingle, c.vise, o.lacher()), (None, None, False))

    def test_une_seconde_du_trafic(self):
        o = self.orbite([mesure(t) for t in range(20)])
        o.epingler("trafic")
        o.cadran._viser(5)
        self.assertEqual(self.centre(o)[:2], ["0,0", "Mbit/s"])

    def test_le_test_de_debit_prend_le_centre(self):
        """Le débit y monte en direct, puis le résultat y reste, même après un coup d'œil à une carte, jusqu'à Échap."""
        mesures = [mesure(t) for t in range(20)]
        mesures[-1].recu = 480
        o = self.orbite(mesures)
        o.tester("Temps de réponse au repos…", "Étape 1 sur 3", "ms")
        self.assertEqual((self.centre(o)[:2], o.cadran.etape), (["12", "ms"], None))
        o.tester("Téléchargement…", "Étape 2 sur 3", "Mbit/s")
        self.assertEqual((self.centre(o), o.cadran.etape), (["480", "Mbit/s", "Téléchargement…", "Étape 2 sur 3"], "trafic"))
        self.assertFalse(o.lacher())  # en cours : Échap ne le cache pas
        self.assertEqual(self.centre(o)[2], "Téléchargement…")
        o.conclure("510", "Mbit/s", "Ta connexion tient bien", "Détail", "ok")
        o.viser("box")
        self.assertEqual(self.centre(o)[2], "Freebox")
        o._quitter()
        self.assertEqual((self.centre(o)[:3], o.duree["text"]), (["510", "Mbit/s", "Ta connexion tient bien"], "Résultat du test. Échap pour fermer"))
        self.assertTrue(o.lacher())
        self.assertEqual((self.centre(o)[2], o.cadran.etape), ("Tout va bien", None))

    def test_ce_qui_n_est_pas_mesure_n_est_pas_en_panne(self):
        """Une box muette alors qu'internet répond, un opérateur qui ignore les mesures, aucun jeu ouvert."""
        o = self.orbite([mesure(t, box=None, operateur=None, services={}) for t in range(20)])
        for cle in ("box", "oper", "service"):
            o.viser(cle)
            self.assertEqual({x[1] for x in o.cadran.traits.values()}, {"trait"}, cle)
            self.assertEqual((self.centre(o)[0], self.centre(o)[3]), ("–", o.cadran.ABSENTS[cle]))

    def test_le_jeu_passe_avant_discord(self):
        o = self.orbite([mesure(t, services={"Discord": 9, "Rocket League": 30}) for t in range(3)])
        self.assertEqual((o.cartes["service"].titre["text"], o.cartes["service"].valeur["text"], o.cartes["service"].note["text"]), ("Rocket League", "30", "et 1 autre"))


class TestSemaine(AvecFenetre):
    def setUp(self):
        self.racine = tk.Tk()
        self.racine.withdraw()
        self.racine.px = px
        self.racine.configure(bg=dessin.COULEURS["fond"])
        self.addCleanup(self._fermer)
        dessin.preparer_polices(self.racine)
        self.ouvrir = mock.Mock()
        self.s = orbite.Semaine(self.racine, px, self.ouvrir)
        self.s.bulle = mock.Mock()
        self.hier = (datetime.now() - timedelta(1)).replace(hour=21, minute=14, second=0, microsecond=0)

    def test_chaque_moment_a_sa_place(self):
        s = self.s
        rang = s._rang(self.hier)
        self.assertEqual((rang, s._debut(rang)), (5 * 12 + 10, self.hier.replace(hour=20, minute=0)))
        self.assertIsNone(s._rang(self.hier - timedelta(6)))

    def test_incident_dit_et_ouvert(self):
        s = self.s
        s.ajouter(self.hier, "I1", "Ligne coupée, 2 min 00 s", "panne")
        s.ajouter(self.hier - timedelta(20), "I0", "Trop vieux", "panne")
        self.assertEqual(s.compter(), 1)
        rang = s._rang(self.hier)
        jour = orbite.JOURS[self.hier.weekday()]
        self.assertEqual(s._dire(rang), f"{jour} {self.hier.day}, de 20 h à 22 h\n21:14  Ligne coupée, 2 min 00 s")
        s.dessus = rang
        s._cliquer()
        s.dessus = rang - 5
        s._cliquer()
        self.assertEqual([x.args[0] for x in self.ouvrir.call_args_list], ["I1", None])

    def test_calme_ou_pas_surveille(self):
        rang = self.s._rang(self.hier)
        self.assertIn("Vigie ne tournait pas", self.s._dire(rang))
        self.s.surveiller({f"{self.hier:%Y-%m-%d %H}"})
        self.assertIn("Aucun incident", self.s._dire(rang))


class TestDernierTest(unittest.TestCase):
    def test_resume(self):
        def resume(recus, envoyes, net=5, attendre=0):
            return diagnostic.resumer_test(ResultatTest("2026-12-28 01:27", "Câble", None, Phase(1, 3, 0), Phase(1, net, 0, recus), Phase(1, 5, 0, envoyes), attendre))

        self.assertEqual(resume(510.4, 733.2), ("510", "Mbit/s", "Ta connexion tient bien", "En téléchargement. Envoi : 733 Mbit/s\nUn jeu de 50 Go : 13 min", "ok"))
        self.assertEqual(resume(12, None)[2:], ("Débit faible", "En téléchargement. Envoi non mesuré\nUn jeu de 50 Go : 9 h 16", "alerte"))
        self.assertEqual(resume(100, 50, net=300)[2::2], ("La ligne sature quand ton PC télécharge", "alerte"))
        self.assertEqual(resume(None, 794, attendre=57), ("794", "Mbit/s", "En envoi seulement", "Le serveur de test limite les essais : réessaie dans 57 min.", "alerte"))
        self.assertEqual(resume(None, None)[::2], ("–", "Débit non mesuré", "alerte"))

    def test_serveur_qui_limite_les_essais(self):
        """Il dit combien de temps attendre : ce n'est pas une panne."""
        for entete, minutes in (("3419", 57), (None, 60), ("demain", 60)):
            refus, connexion = [], mock.Mock()
            connexion.getresponse.return_value = mock.Mock(status=429, getheader=lambda _: entete)
            with mock.patch.object(debit.http.client, "HTTPSConnection", return_value=connexion):
                debit._charger(debit._descendre, debit.time.monotonic() + 5, None, refus)
            self.assertEqual((refus, connexion.close.call_count), ([minutes], 1))

    def test_le_dernier_complet(self):
        dossier = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, dossier, True)
        self.assertIsNone(diagnostic.dernier_test(dossier))
        lignes = ["date;liaison;descente (Mbit/s);montée (Mbit/s)", "2026-12-01 10:00:00;Câble;480;52", "2026-12-02 10:00:00;Câble;;", "abîmée;Câble;1;1"]
        (dossier / "tests.csv").write_text("\n".join(lignes), "utf-8")
        self.assertEqual(diagnostic.dernier_test(dossier), (datetime(2026, 12, 1, 10), "480", "52"))


if __name__ == "__main__":
    unittest.main()
