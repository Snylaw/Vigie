import queue
import tempfile
import time
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import bande
import moteur
import optimiser
import wifi
from bande import ATTENTES_S, INVISIBLE_S, RECHERCHE_S, TENUE_S, Bande, Bandes, trouver
from diagnostic import BANDE
from liaisons import Duel
from moteur import CAUSES, LOCAL, Journal, Surveillance

LENTE = {"ssid": "Box", "bssid": "aa:bb:cc:dd:ee:01", "signal": 80, "bande": "2,4 GHz", "canal": 1}
RAPIDE = {"ssid": "Box_5GHz", "bssid": "aa:bb:cc:dd:ee:02", "signal": 90, "bande": "5 GHz", "canal": 100}
VOISIN = {"ssid": "Voisin_5GHz", "bssid": "11:22:33:44:55:66", "signal": 95, "bande": "5 GHz", "canal": 36}
PROFILS = ["Téléphone", "Box", "Box_5GHz", "Bureau"]
MIEUX, PIRE, PAREIL = Duel("5 GHz", "2,4 GHz", 2, 6, True), Duel("2,4 GHz", "5 GHz", 2, 6, True), Duel("2,4 GHz", "5 GHz", 2, 3, True)


class Windows:
    """Une carte Wi-Fi et ses réseaux, où changer de réseau prend une seconde."""

    def __init__(self, profils=PROFILS, refuse=(), ordre_fige=False):
        self.noms, self.refuse, self.ordre_fige = list(profils), refuse, ordre_fige
        self.ici, self.a_la_main, self.t, self.arrivee = "Box", False, 0, None
        self.captes, self.caches, self.coupures, self.recherches = [LENTE, RAPIDE, VOISIN], [], 0, 0

    # l'horloge de bande.py
    def monotonic(self):
        return self.t

    def sleep(self, secondes):
        self.t += secondes
        if self.arrivee and self.t >= self.arrivee[1]:
            self.ici, self.arrivee = self.arrivee[0], None

    # la carte
    def reseau(self):
        return (self.ici, self.a_la_main) if self.ici else None

    def profils(self):
        return list(self.noms)

    def placer(self, nom, position):
        if self.ordre_fige:
            return False
        self.noms.remove(nom)
        self.noms.insert(position, nom)
        return True

    def connecter(self, nom):
        self.ici, self.a_la_main, self.coupures = None, True, self.coupures + 1
        self.arrivee = (None if nom in self.refuse else nom, self.t + 1)
        return True

    def chercher(self):
        self.recherches += 1
        self.captes, self.caches = self.captes + self.caches, []
        return True


class Base(unittest.TestCase):
    def monter(self, w=None, joindre=lambda: True):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.w, self.journal, self.dits = w or Windows(), Journal(dossier.name), []
        remplacee = mock.patch.object(bande, "time", self.w)
        remplacee.start()
        self.addCleanup(remplacee.stop)
        return Bande(self.w, self.journal, lambda: self.w.captes, joindre, self.dits.append)

    def tourner(self, b, secondes, libre=True):
        fin = self.w.t + secondes
        while self.w.t < fin:
            ici = next((v for v in (LENTE, RAPIDE) if v["ssid"] == self.w.ici), None)
            b.tenir(ici, lambda: libre, self.w.t)
            self.w.sleep(5)


class TestTrouver(unittest.TestCase):
    def test_les_deux_bandes(self):
        voulu = Bandes("Box", "Box_5GHz", 90, True)
        self.assertEqual(trouver(LENTE, [LENTE, RAPIDE, VOISIN], PROFILS), voulu)
        self.assertEqual(trouver(RAPIDE, [LENTE, RAPIDE], PROFILS), voulu)
        self.assertEqual(trouver(RAPIDE, [RAPIDE], PROFILS), voulu)  # le 2,4 GHz n'est plus dans la liste

    def test_mot_de_passe_inconnu(self):
        self.assertFalse(trouver(LENTE, [LENTE, RAPIDE], ["Box"]).connues)

    def test_pas_le_reseau_d_un_voisin(self):
        self.assertIsNone(trouver(LENTE, [LENTE, VOISIN], [*PROFILS, "Voisin_5GHz"]))
        self.assertIsNone(trouver(LENTE, [LENTE, {**RAPIDE, "bssid": "11:11:11:11:11:11"}], ["Box"]))

    def test_adresses_differentes_mais_meme_nom_connu(self):
        self.assertTrue(trouver(LENTE, [LENTE, {**RAPIDE, "bssid": "11:11:11:11:11:11"}], PROFILS).connues)

    def test_meme_nom_sur_les_deux_bandes(self):
        self.assertIsNone(trouver(LENTE, [LENTE, {**RAPIDE, "ssid": "Box"}], PROFILS))

    def test_reseau_invite_de_la_box(self):
        invite = {**RAPIDE, "ssid": "Box_invite", "signal": 99, "bssid": "aa:bb:cc:dd:ee:03"}
        self.assertEqual(trouver(LENTE, [LENTE, invite, RAPIDE], PROFILS).rapide, "Box_5GHz")

    def test_reseau_invite_capte_en_5ghz(self):
        """Il n'est pas le 2,4 GHz de la box, même si son nom lui ressemble."""
        invite = {**RAPIDE, "ssid": "Box_5GHz_invite", "bssid": "aa:bb:cc:dd:ee:03"}
        self.assertIsNone(trouver(RAPIDE, [invite, RAPIDE], ["Box_5GHz", "Box_5GHz_invite"]))

    def test_rien_a_perdre(self):
        self.assertIsNone(trouver(RAPIDE, [LENTE, RAPIDE], ["Box_5GHz"]))  # Windows ne peut pas aller sur l'autre


class TestOrdre(Base):
    def test_devant_puis_comme_avant(self):
        b = self.monter()
        b.activer(b.voir(LENTE))
        self.assertEqual(self.w.noms, ["Téléphone", "Box_5GHz", "Box", "Bureau"])
        self.assertEqual(self.journal.reglages(), {"bande": "1", "bande_ranges": "Box\tBox_5GHz"})
        b.annuler()
        self.assertEqual((self.w.noms, self.journal.reglages(), b.active), (PROFILS, {}, False))

    def test_ordre_refuse(self):
        b = self.monter()
        b.activer(b.voir(LENTE))
        self.w.ordre_fige = True
        self.assertFalse(b.annuler())
        self.assertEqual(self.journal.reglages(), {"bande_ranges": "Box\tBox_5GHz"})
        self.w.ordre_fige = False
        self.assertTrue(b.annuler())
        self.assertEqual((self.w.noms, self.journal.reglages()), (PROFILS, {}))

    def test_sa_propre_gene_ne_compte_pas(self):
        """Changer l'ordre fait chercher Windows (330 ms pendant 3 s, mesuré le 25/12/2026) : ce n'est pas un incident."""
        b = self.monter()
        self.assertFalse(b.en_cours)
        for changer in (lambda: b.activer(b.voir(LENTE)), b.annuler):
            changer()
            self.assertTrue(b.en_cours)
            self.w.t += RECHERCHE_S
            self.assertFalse(b.en_cours)
        b.activer(b.voir(LENTE))
        self.w.t += RECHERCHE_S
        b.activer(b.voir(LENTE))  # déjà dans l'ordre : rien ne change
        self.assertFalse(b.en_cours)

    def test_deja_devant(self):
        ordre = ["Box_5GHz", "Téléphone", "Box"]
        b = self.monter(Windows(ordre))
        b.activer(b.voir(LENTE))
        b.annuler()
        self.assertEqual(self.w.noms, ordre)

    def test_change_a_la_main_entre_temps(self):
        b = self.monter()
        b.activer(b.voir(LENTE))
        self.w.noms = ["Box", "Box_5GHz", "Nouveau"]
        b.annuler()
        self.assertEqual(self.w.noms, ["Box", "Box_5GHz", "Nouveau"])
        self.w.noms = ["Box_5GHz"]  # réseau oublié
        b.journal.regler("bande_ranges", "Box\tBox_5GHz")
        b.annuler()
        self.assertEqual(self.w.noms, ["Box_5GHz"])

    def test_refuse_par_windows(self):
        b = self.monter(Windows(ordre_fige=True))
        b.activer(b.voir(LENTE))
        self.assertEqual((self.w.noms, self.journal.reglages()), (PROFILS, {"bande": "1"}))


class TestRetour(Base):
    def allumer(self, *args, **options):
        b = self.monter(*args, **options)
        b.active = True
        return b

    def test_apres_un_demarrage(self):
        b = self.allumer()
        self.tourner(b, 60)
        self.assertEqual((self.w.ici, self.dits, self.w.coupures, b.en_cours), ("Box_5GHz", ["Box_5GHz"], 1, False))
        self.assertLess(self.w.noms.index("Box_5GHz"), self.w.noms.index("Box"))
        self.tourner(b, 7200)
        self.assertEqual(self.w.coupures, 1)

    def test_rien_sans_accord(self):
        b = self.monter()
        self.tourner(b, 3600)
        self.assertEqual((self.w.ici, self.w.coupures, self.w.noms), ("Box", 0, PROFILS))

    def test_reseau_sans_nom(self):
        """Localisation coupée sur un Windows récent : ne rien deviner, tous les réseaux connus lui ressembleraient."""
        b, sans_nom = self.allumer(), {**LENTE, "ssid": "", "bssid": ""}
        self.assertIsNone(b.voir(sans_nom))
        b.tenir(sans_nom, lambda: True, 1000)
        self.assertEqual((self.w.ici, b.prochain), ("Box", 0))

    def test_jamais_pendant_une_partie(self):
        b = self.allumer()
        self.tourner(b, 3600, libre=False)
        self.assertEqual(self.w.coupures, 0)
        self.tourner(b, 10)
        self.assertEqual(self.w.ici, "Box_5GHz")

    def test_choisi_a_la_main(self):
        b = self.allumer()
        self.w.a_la_main = True
        self.tourner(b, 3600)
        self.assertEqual((self.w.ici, self.w.coupures), ("Box", 0))

    def test_choisi_a_la_main_apres_un_echec(self):
        """Vigie est revenue elle-même en 2,4 GHz, puis l'utilisateur y est retourné : la seconde fois, c'est voulu."""
        b = self.allumer(Windows(refuse=["Box_5GHz"]))
        self.tourner(b, 60)
        self.assertTrue(b.remis)
        self.w.refuse, self.w.ici = (), "Box_5GHz"
        self.tourner(b, TENUE_S + 100)
        self.w.ici, self.w.a_la_main, coupures = "Box", True, self.w.coupures
        self.tourner(b, 24 * 3600)
        self.assertEqual((self.w.ici, self.w.coupures), ("Box", coupures))

    def test_deja_fait_par_le_clic(self):
        """Le clic et la surveillance peuvent vouloir changer de réseau au même moment."""
        b = self.allumer()
        vues = b.voir(LENTE)
        self.assertTrue(b.passer(vues) and b.passer(vues))
        self.assertEqual(self.w.coupures, 1)

    def test_signal_trop_faible(self):
        b = self.allumer()
        self.w.captes = [LENTE, {**RAPIDE, "signal": 45}]
        self.tourner(b, 3600)
        self.assertEqual(self.w.coupures, 0)

    def test_connexion_refusee(self):
        """Il revient tout de suite, puis attend de plus en plus longtemps."""
        b = self.allumer(Windows(refuse=["Box_5GHz"]))
        self.tourner(b, 60)
        self.assertEqual((self.w.ici, self.dits, b.echecs), ("Box", [], 1))
        self.assertEqual(self.w.coupures, 2)
        self.tourner(b, ATTENTES_S[1] + 100)
        self.assertEqual(b.echecs, 2)
        self.tourner(b, ATTENTES_S[2] - 300)
        self.assertEqual(b.echecs, 2)

    def test_connecte_sans_internet(self):
        b = self.allumer(joindre=lambda: self.w.ici == "Box")
        self.tourner(b, 60)
        self.assertEqual((self.w.ici, b.echecs), ("Box", 1))

    def test_windows_reprend_l_autre_tout_seul(self):
        w = Windows()

        def connecter(nom):
            w.ici, w.coupures, w.arrivee = None, w.coupures + 1, ("Box", w.t + 1)
            return True

        w.connecter = connecter
        b = self.allumer(w)
        self.assertFalse(b.passer(b.voir(LENTE)))
        self.assertEqual((w.ici, w.coupures), ("Box", 1))
        self.assertLess(w.t, 5)  # sans attendre pour rien

    def test_ne_fait_pas_le_yoyo(self):
        """Un 5 GHz qui lâche à chaque fois ne doit pas couper la connexion sans arrêt."""
        b = self.allumer()
        for _ in range(24 * 60):
            self.tourner(b, 60)
            if self.w.ici == "Box_5GHz":
                self.w.ici, self.w.a_la_main = "Box", False
        self.assertLessEqual(self.w.coupures, 6)

    def test_oublie_les_vieux_echecs(self):
        b = self.allumer()
        b.echecs = 2
        self.tourner(b, TENUE_S + 100)
        self.assertEqual((self.w.ici, b.echecs), ("Box_5GHz", 0))

    def test_5ghz_disparu_de_la_liste(self):
        b = self.allumer()
        self.w.captes, self.w.caches = [LENTE], [RAPIDE]
        self.tourner(b, 60)
        self.assertEqual((self.w.ici, self.w.recherches), ("Box_5GHz", 1))

    def test_5ghz_eteint(self):
        """Chercher gêne quelques secondes : rarement, et jamais si Windows ne connaît pas de 5 GHz."""
        b = self.allumer()
        self.w.captes = [LENTE]
        self.tourner(b, 2 * INVISIBLE_S - 100)
        self.assertEqual((self.w.recherches, self.w.coupures), (2, 0))
        b = self.allumer(Windows(["Box", "Bureau"]))
        self.w.captes = [LENTE]
        self.tourner(b, 3600)
        self.assertEqual(self.w.recherches, 0)


def autre(reglage):
    """Ce que demande un clic sur la tuile."""
    return reglage.positions[1 - reglage.rang].lien.removeprefix("faire:")


class TestOptimiser(Base):
    def setUp(self):
        self.b = self.monter()
        self.s = types.SimpleNamespace(bande=self.b, journal=self.journal, reseau={"wifi": LENTE}, sorties=queue.Queue(), liaison=lambda: "Wi-Fi 2,4 GHz")

    def lu(self, ici, duel=None, voulu=False):
        return optimiser._bande(self.b, ici, self.b.voir(ici), duel, voulu)

    def aide(self, *cas):
        tuile = self.lu(*cas)
        return tuile.positions[tuile.rang].aide

    def test_propose_active_annule(self):
        """Sur le Wi-Fi lent : une chose à corriger. Une fois corrigée : une tuile allumée."""
        point = self.lu(LENTE)
        x = point.ligne
        self.assertEqual((x.etat, x.titre, x.bouton, point.tout), (optimiser.A_VOIR, "Wi-Fi lent : tu es en 2,4 GHz", "Passer en 5 GHz", True))
        self.assertIn("le capte à 90 %", x.detail)
        self.assertIn("se coupe", x.note)
        reussi, phrase, tuile = optimiser.agir(x.lien.removeprefix("faire:"), self.s)
        self.assertEqual((reussi, tuile.cle, tuile.rang, self.w.ici, self.b.active), (True, "bande", 1, "Box_5GHz", True))
        self.assertIn("Box_5GHz", phrase)
        self.assertEqual(self.s.sorties.get_nowait(), ("essai", BANDE, True, "Wi-Fi 2,4 GHz"))
        tuile = self.lu(RAPIDE)
        self.assertEqual((tuile.nom, tuile.positions[tuile.rang].mot), ("Rester en 5 GHz", "Activé"))
        reussi, *_ = optimiser.agir(autre(tuile), self.s)
        self.assertEqual((reussi, self.w.ici, self.w.noms, self.b.active), (True, "Box_5GHz", PROFILS, False))

    def test_le_5ghz_bugue_plus(self):
        """Mesuré moins bon ici : ni à corriger, ni dans « Tout corriger », et la tuile dit pourquoi."""
        for ici in (LENTE, RAPIDE):
            self.assertIn("Pas conseillé chez toi : aux mêmes heures, ça rame 6 fois par heure en 5 GHz, contre 2 fois", self.aide(ici, PIRE))
        self.b.active = True
        for ici in (LENTE, RAPIDE):
            self.assertIn("Coupe ce réglage, puis choisis « Box »", self.aide(ici, PIRE))
            self.assertNotIn("Coupe ce réglage", self.aide(ici, MIEUX))

    def test_ce_que_disent_les_mesures(self):
        self.assertIn("aux mêmes heures, ça rame 6 fois par heure en 2,4 GHz, contre 2 fois en 5 GHz.", self.lu(LENTE, MIEUX).ligne.detail)
        self.assertIn("pas de vraie différence", self.lu(LENTE, PAREIL).ligne.detail)
        for duel in (None, PAREIL._replace(peu=0, beaucoup=0, sur=False)):
            self.assertNotIn("mesures", self.lu(LENTE, duel).ligne.detail)

    def test_choisi_a_la_main(self):
        """Un réseau choisi exprès : proposé si ça vaut le coup, jamais par « Tout corriger »."""
        for duel in (None, MIEUX):
            self.assertFalse(self.lu(LENTE, duel, True).tout)
            self.assertTrue(self.lu(LENTE, duel).tout)
        self.assertIn("pas plus stable chez toi", self.aide(LENTE, PAREIL, True))
        self.assertIn("Ramène", self.aide(RAPIDE, PAREIL, True))
        self.assertFalse(self.b.choisie())
        self.w.a_la_main = True
        self.assertTrue(self.b.choisie())
        self.b.remis = True  # par Vigie, après un essai raté
        self.assertFalse(self.b.choisie())
        self.w.ici, self.b.remis = None, False
        self.assertFalse(self.b.choisie())

    def test_lecture_des_mesures(self):
        self.w.a_la_main = True
        incidents = [";".join(Journal.ENTETE_INCIDENTS)]
        for jour, liaison, bugs in ((1, "Wi-Fi 2,4 GHz", 1), (2, "Wi-Fi 5 GHz", 4)):
            date = f"{datetime.now() - timedelta(days=jour):%Y-%m-%d}"
            minutes = [f"{date} {h}:{m:02};4;9;0;6;12;0;60;{liaison};90;0,1;0,1" for h in range(18, 24) for m in range(60)]
            (self.journal.dossier / f"mesures-{date}.csv").write_text("\n".join([";".join(Journal.ENTETE_MINUTES), *minutes]), "utf-8-sig")
            incidents += [f"{date} {h}:{k:02}:00;{date} {h}:{k:02}:05;5;Coupure;{CAUSES[LOCAL]};;{liaison};90;non;non;;;;" for h in range(18, 24) for k in range(bugs)]
        (self.journal.dossier / "incidents.csv").write_text("\n".join(incidents), "utf-8-sig")
        self.assertEqual(optimiser._lire_bandes(self.s, LENTE), (Bandes("Box", "Box_5GHz", 90, True), Duel("2,4 GHz", "5 GHz", 1, 4, True), True))
        self.w.captes = [LENTE]
        self.assertEqual(optimiser._lire_bandes(self.s, LENTE), (None, None, False))

    def test_jusqu_a_l_ecran(self):
        """verifier() transmet à l'écran ce que disent les mesures."""
        faux = {x: mock.MagicMock() for x in ("controle", "corrections", "optimiser_jeux", "materiel", "etat_des_clics", "_lectures", "lire_parties")}
        faux["controle"].collecter.return_value = {"windows_11": True, "regles": {}, "ouverts": [], "installes": [], "ecrans": [], "allume_j": 1}
        faux["_lectures"].return_value = (None, None, {})
        self.s.reseau, self.s.carte, self.s.energie = {"wifi": LENTE, "liaison": "Wi-Fi", "index": 1}, None, mock.MagicMock()
        with mock.patch.multiple(optimiser, **faux, comparer_wifi=lambda dossier: PIRE, conclure=lambda *_, bande, **__: bande):
            tuile = optimiser.verifier(self.s)
        self.assertIn("Pas conseillé chez toi", tuile.positions[0].aide)

    def test_deja_en_5ghz(self):
        """Rien à corriger, mais Vigie peut l'y garder : une tuile éteinte."""
        tuile = self.lu(RAPIDE)
        self.assertEqual((tuile.cle, tuile.positions[tuile.rang].mot), ("bande", "Coupé"))
        self.s.reseau = {"wifi": RAPIDE}
        self.assertTrue(optimiser.agir(autre(tuile), self.s)[0])
        self.assertEqual((self.w.coupures, self.s.sorties.empty(), self.b.active), (0, True, True))

    def test_windows_change_aussi_l_ordre(self):
        """Se connecter à la main peut suffire à Windows pour changer son ordre : l'annulation doit quand même le rendre."""
        connecter = self.w.connecter

        def connecter_et_ranger(nom):
            self.w.placer(nom, 0)
            return connecter(nom)

        self.w.connecter = connecter_et_ranger
        self.assertTrue(optimiser.agir("bande\t1", self.s)[0])
        optimiser.agir("bande\t0", self.s)
        self.assertLess(self.w.noms.index("Box"), self.w.noms.index("Box_5GHz"))

    def test_echec_au_clic(self):
        self.w.refuse = ["Box_5GHz"]
        reussi, phrase = optimiser.agir("bande\t1", self.s)
        self.assertEqual((reussi, self.w.ici, self.w.noms, self.b.active, self.journal.reglages()), (False, "Box", PROFILS, False, {}))
        self.assertIn("revient sur « Box »", phrase)

    def test_mot_de_passe_a_donner(self):
        self.w.noms = ["Box"]
        point = self.lu(LENTE)
        self.assertEqual((point.ligne.lien, point.tout), ("ms-availablenetworks:", False))

    def test_rien_a_dire(self):
        self.assertIsNone(optimiser._bande(self.b, None, self.b.voir(None)))  # en câble
        self.w.captes = [LENTE, {**RAPIDE, "signal": 40}]
        self.assertIsNone(self.lu(LENTE))

    def test_active_mais_pas_encore_la(self):
        self.b.active = True
        self.assertIn("pour l'instant", self.aide(LENTE))
        self.b.echecs = 1
        self.assertIn("n'a pas tenu", self.aide(LENTE))
        self.assertEqual(optimiser._bande(self.b, None, None).rang, 1)  # la box ne se voit plus : on peut toujours couper


class TestVraieCarte(unittest.TestCase):
    def test_lectures(self):
        """Sans carte Wi-Fi, tout répond « rien » au lieu de planter."""
        c = wifi.Carte()
        self.assertEqual((c.reseau(), c.profils(), c.placer("x", 0), c.connecter("x"), c.chercher()), (None, [], False, False, False))
        c.tenir()
        self.addCleanup(c.fermer)
        self.assertIsInstance(c.profils(), list)
        self.assertIn(type(c.reseau()), (tuple, type(None)))
        self.assertIsInstance(wifi.en_appel(), bool)

    def test_micro(self):
        def usages(*tous):
            return mock.patch.object(wifi, "_usages", lambda accord: [x for x in tous if accord == wifi.MICRO])

        with usages(("discord.exe", wifi.time.time() - 5, False)):
            self.assertTrue(wifi.en_appel())
        with usages(("discord.exe", wifi.time.time() - 5, True), ("vieux.exe", 1000, False)):  # fini ; coupure de courant
            self.assertFalse(wifi.en_appel())


    def test_radio(self):
        """Lisible même sans la localisation, et muette sans carte."""
        c = wifi.Carte()
        self.assertFalse(c.radio())
        c.tenir()
        self.addCleanup(c.fermer)
        lue = c.radio()
        if lue:
            self.assertTrue(0 < lue[0] < 234 and (lue[1] is None or -120 < lue[1] < 0), lue)
        reponses = {6: 4, 8: 36, 0x10000102: -50}
        c._nombre = reponses.get
        self.assertIsNone(c.radio())  # déconnectée
        reponses[6] = 1
        self.assertEqual(c.radio(), (36, -50))


class TestLibre(unittest.TestCase):
    def test_une_coupure_ne_generait_personne(self):
        s = types.SimpleNamespace(calme=10, parties=types.SimpleNamespace(partie=None), en_test=mock.Mock(is_set=lambda: False))
        with mock.patch("moteur.en_appel", lambda: False):
            self.assertTrue(Surveillance._libre(s))
            s.parties.partie = ("jeu",)
            self.assertFalse(Surveillance._libre(s))
            s.parties.partie, s.calme = None, 3
            self.assertFalse(Surveillance._libre(s))
        s.calme = 10
        with mock.patch("moteur.en_appel", lambda: True):
            self.assertFalse(Surveillance._libre(s))


class EnVrai(Windows):
    """La même carte, quand le temps passe vraiment : la coupure dure 5 s."""

    def reseau(self):
        if self.arrivee and time.monotonic() >= self.arrivee[1]:
            self.ici, self.arrivee = self.arrivee[0], None
        return super().reseau()

    def connecter(self, nom):
        super().connecter(nom)
        self.arrivee = (nom, time.monotonic() + 5)
        return True

    def tenir(self, guid):
        pass

    def cherchait(self, debut, fin):
        return None


class TestSurveillance(unittest.TestCase):
    def test_ne_se_prend_pas_pour_une_panne(self):
        w = EnVrai()

        def ping(ip, ttl=None):
            return 5 if w.reseau() else None

        def info(*_):
            return {"Box": LENTE, "Box_5GHz": RAPIDE}.get(w.ici)

        remplaces = {"tracer": lambda _: None, "Services": lambda _: mock.Mock(actuels={}, jeux=set()), "test_dns": lambda *_: True, "en_appel": lambda: False}
        reseau = {"passerelle": lambda: ("192.168.1.1", "Wi-Fi", 1), "identifiant": lambda _: None, "octets": lambda _: (0, 0), "voisins_wifi": lambda: w.captes}
        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(moteur, ping=ping, info_wifi=info, CALME_S=1, **remplaces, **reseau):
            s = Surveillance(d)
            s.carte = s.bande.carte = w
            s.parties = mock.Mock(partie=None, processus=None, **{"jeu_devant.return_value": (None, ""), "ajouter.return_value": None, "terminer.return_value": None})  # même si on joue pendant le test
            s.bande.active = True
            s.demarrer()
            recus, fin = [], time.monotonic() + 20
            while time.monotonic() < fin and ("bande", "Box_5GHz") not in recus:
                recus.append(s.sorties.get(timeout=20))
            time.sleep(4)
            incident = s.detecteur.incident
            s.arreter()
            while not s.sorties.empty():
                recus.append(s.sorties.get())
            self.assertIn(("bande", "Box_5GHz"), recus)
            self.assertEqual((w.ici, w.coupures, incident), ("Box_5GHz", 1, None))
            self.assertNotIn("fini", [x[0] for x in recus])
            self.assertFalse((Path(d) / "incidents.csv").exists())


if __name__ == "__main__":
    unittest.main()
