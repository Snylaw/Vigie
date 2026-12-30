"""python outils/tester.py test_moteur"""

import ctypes
import queue
import tempfile
import threading
import time
import types
import unittest
import winreg
from ctypes import wintypes
from pathlib import Path
from unittest import mock

import moteur
from moteur import ACCES, DNS, LIGNE, LOCAL, LOIN, OK, OPERATEUR, SERVICE, Detecteur, Journal, Mesure, Sorties, Surveillance, classer, debits, lire_netsh, localiser, wifi_sans_nom
from performances import Etat


def m(t, box=2, net=6, dns=True):
    return Mesure(t, box, [net, None], dns)


class Classement(unittest.TestCase):
    def test_etats(self):
        cas = [
            (m(0), (OK, False)),
            (m(0, box=None, net=None), (LOCAL, True)),
            (m(0, box=180, net=190), (LOCAL, False)),
            (m(0, net=None), (LIGNE, True)),
            (m(0, net=300), (LIGNE, False)),
            (m(0, dns=False), (DNS, True)),
            (m(0, dns=None), (OK, False)),
            (m(0, box=None), (OK, False)),  # la box ignore le ping, internet répond
            (m(0, box=None, net=None, dns=False), (LOCAL, True)),
            (m(0, net=None, dns=False), (LIGNE, True)),
        ]
        for mesure, attendu in cas:
            self.assertEqual(classer(mesure), attendu, mesure)


class Detection(unittest.TestCase):
    def jouer(self, mesures):
        d = Detecteur()
        return d, [i for i in map(d.ajouter, mesures) if i]

    def test_perte_isolee_ignoree(self):
        d, finis = self.jouer([m(t, net=None if t % 10 == 0 else 6) for t in range(100)])
        self.assertEqual((finis, d.incident), ([], None))

    def test_coupure_de_ligne(self):
        d, finis = self.jouer([m(t, net=None if 20 <= t < 50 else 6) for t in range(80)])
        self.assertIsNone(d.incident)
        self.assertEqual(len(finis), 1)
        i = finis[0]
        self.assertEqual((i.cause, i.nature, i.debut, i.fin, i.duree), (LIGNE, "Coupure", 20, 49, 30))

    def test_wifi_lent(self):
        _, finis = self.jouer([m(t, box=250 if 5 <= t < 15 else 2, net=255 if 5 <= t < 15 else 6) for t in range(40)])
        self.assertEqual([(i.cause, i.nature, i.pire) for i in finis], [(LOCAL, "Ralentissement", 255)])

    def test_deux_incidents_separes(self):
        _, finis = self.jouer([m(t, net=None if t in range(5, 10) or t in range(40, 45) else 6) for t in range(70)])
        self.assertEqual([i.debut for i in finis], [5, 40])

    def test_interruption(self):
        d, _ = self.jouer([m(t, net=None) for t in range(5)])
        self.assertEqual(d.interrompre().duree, 5)
        self.assertIsNone(d.interrompre())


class Fichiers(unittest.TestCase):
    def test_minutes_et_reprise_si_fichier_bloque(self):
        with tempfile.TemporaryDirectory() as dossier:
            j = Journal(dossier)
            bloque = Path(dossier) / "incidents.csv"
            bloque.mkdir()  # un dossier à la place du fichier : écriture refusée
            d = Detecteur()
            for t in range(5):
                d.ajouter(m(t + 90000, net=None))
            j.incident(d.interrompre())
            self.assertEqual(len(j.attente), 1)
            bloque.rmdir()
            for t in range(120):
                j.mesure(m(t + 90000, net=None if t < 5 else 6))
            j.vider()
            self.assertEqual(j.attente, [])
            self.assertEqual(len(bloque.read_text("utf-8-sig").splitlines()), 2)
            (minutes,) = Path(dossier).glob("mesures-*.csv")
            lignes = minutes.read_text("utf-8-sig").splitlines()
            self.assertEqual(len(lignes), 3)
            self.assertEqual(lignes[1].split(";")[1:8], ["2", "2", "0", "6", "6", "5", "60"])


class Reponses(unittest.TestCase):
    """Windows compte l'attente par pas de 500 ms, arrondit en dessous, et le premier pas est déjà entamé (mesuré le 28/12/2026)."""

    def demander(self, arrivee, entame, **options):
        """echo() vers une adresse qui répond après `arrivee` ms, envoyé `entame` ms après le début d'un pas."""

        def envoyer(_poignee, _adresse, _donnees, _longueur, _options, tampon, _taille, attente):
            if arrivee >= attente // 500 * 500 - entame:
                return 0
            reponse = moteur._Reponse.from_buffer(tampon)
            reponse.statut, reponse.duree = 0, arrivee
            return 1

        with mock.patch.object(moteur, "_ip", mock.Mock(IcmpCreateFile=lambda: 5, IcmpSendEcho=envoyer)):
            return moteur.echo("192.0.2.1", **options)

    def test_attend_le_delai_quel_que_soit_l_instant(self):
        for entame in range(0, 500, 20):
            for arrivee in (10, 60, 499, 900):
                with self.subTest(entame=entame, arrivee=arrivee):
                    self.assertEqual(self.demander(arrivee, entame), (0, "0.0.0.0", arrivee))
            self.assertIsNone(self.demander(901, entame))  # le délai demandé reste la limite, même si Windows attend plus longtemps
            self.assertEqual(self.demander(299, entame, delai_ms=300)[2], 299)
            self.assertIsNone(self.demander(301, entame, delai_ms=300))

    def test_les_retardataires_ne_retiennent_pas_les_autres(self):
        fin = threading.Event()
        self.addCleanup(fin.set)
        debut = time.monotonic()
        lu = moteur.en_meme_temps(lambda x: x if x else fin.wait(10), [(1,), (0,), (2,)], 0.3)
        self.assertEqual(lu, [1, None, 2])
        self.assertLess(time.monotonic() - debut, 3)
        fin.set()
        time.sleep(0.1)
        self.assertEqual(lu, [1, None, 2])  # arrivée trop tard, elle ne change plus rien

    def test_sans_delai_attend_tout(self):
        self.assertEqual(moteur.en_meme_temps(lambda x: time.sleep(x) or x, [(0,), (0.2,)]), [0, 0.2])

    def test_une_adresse_muette_ne_ralentit_pas_les_mesures(self):
        """Une panne se mesure chaque seconde, comme le reste."""

        def ping(ip, ttl=None):
            time.sleep(1.5)

        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(
            moteur, ping=ping, tracer=lambda _: None, Services=lambda _: mock.Mock(actuels={}, jeux=set()), test_dns=lambda *_: True, info_wifi=lambda *_: False, voisins_wifi=lambda: []
        ):
            s = moteur.Surveillance(d)
            s.demarrer()
            time.sleep(6.5)
            s.arreter()
        mesures = []
        while not s.sorties.empty():
            mesures.append(s.sorties.get())
        self.assertGreaterEqual(len([x for x in mesures if x[0] == "mesure"]), 6)


class Reglages(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.dossier, self.fichier = dossier.name, Path(dossier.name, "optimisations.csv")
        Journal(self.dossier).regler("avant_trim", "1")

    def test_illisible_n_efface_rien(self):
        """Occupé un instant : l'écrire sans l'avoir lu ferait oublier comment annuler les corrections."""
        j = Journal(self.dossier)
        with mock.patch.object(Path, "read_text", side_effect=PermissionError):
            self.assertEqual(j.reglages(), {})
            self.assertRaises(OSError, j.regler, "wifi", "1")
        j.regler("wifi", "1")
        self.assertEqual(Journal(self.dossier).reglages(), {"avant_trim": "1", "wifi": "1"})

    def test_ecriture_coupee(self):
        """Le PC s'arrête pendant l'écriture : l'ancien fichier est toujours entier."""
        with mock.patch("moteur.os.fsync", side_effect=OSError):
            self.assertRaises(OSError, Journal(self.dossier).regler, "wifi", "1")
        self.assertEqual(Journal(self.dossier).reglages(), {"avant_trim": "1"})

    def test_ouvert_ailleurs(self):
        with self.fichier.open():  # Windows refuse alors de le remplacer
            Journal(self.dossier).regler("wifi", "1")
        self.assertEqual(Journal(self.dossier).reglages(), {"avant_trim": "1", "wifi": "1"})


class Reprise(unittest.TestCase):
    def tenir(self, *resultats, arret=False):
        """Fait tourner une boucle qui échoue ; renvoie (nombre de tours, erreurs notées)."""
        with tempfile.TemporaryDirectory() as d, mock.patch("moteur.RELANCE_S", 0), mock.patch("moteur.sys.stderr", None):
            s = Surveillance(d)
            if arret:
                s.arret.set()
            boucle = mock.Mock(side_effect=resultats)
            s._tenir(boucle)
            notees = Path(d, "erreurs.txt")
            return boucle.call_count, notees.read_text("utf-8").count("Traceback") if notees.exists() else 0

    def test_la_surveillance_reprend(self):
        self.assertEqual(self.tenir(OSError("a"), OSError("a"), ValueError("b"), None), (4, 2))  # la même erreur : notée une fois

    def test_s_arrete_quand_meme(self):
        self.assertEqual(self.tenir(OSError("a"), None, arret=True), (1, 1))


class Lieu(unittest.TestCase):
    TRAJETS = [("8.8.8.8", [2, 6, 7, 8], 9), ("9.9.9.9", [2, 5, 6, 8], 9)]  # relevés chez Orange

    def test_lieux(self):
        cas = [
            ([set(), set()], ACCES),
            ([{2}, {2}], OPERATEUR),
            ([{2}, {2, 5}], OPERATEUR),
            ([{2, 6, 7, 8}, {2, 5}], LOIN),
            ([{6, 7}, set()], OPERATEUR),  # premier relais muet, mais ça passe plus loin
        ]
        for bons, attendu in cas:
            self.assertEqual(localiser(self.TRAJETS, bons), attendu, bons)

    def test_relais_inconnus(self):
        self.assertIsNone(localiser([], []))
        self.assertIsNone(localiser([("8.8.8.8", [], 9)], [set()]))

    def test_opérateur_qui_cache_ses_relais(self):
        # Le seul relais visible est loin de l'arrivée : impossible d'affirmer « au-delà ».
        self.assertEqual(localiser([("8.8.8.8", [2], 9)], [{2}]), OPERATEUR)


class ServiceSuivi(unittest.TestCase):
    def test_incident(self):
        d, finis = Detecteur(), []
        for t in range(40):
            x = m(t)
            if 10 <= t < 20:
                x.rame, x.services = "Discord", {"Discord": 400}
            finis += [i for i in [d.ajouter(x)] if i]
        self.assertEqual([(i.cause, i.lieu, i.nature, i.pire) for i in finis], [(SERVICE, "Discord", "Ralentissement", 400)])


class MiseANiveau(unittest.TestCase):
    def test_ancien_journal(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "incidents.csv"
            f.write_text("début;fin;cause\n2026-12-23 18:17:58;x;Wi-Fi / Livebox;y\n", "utf-8-sig")
            Journal(d)
            entete, ligne = f.read_text("utf-8-sig").splitlines()
            self.assertEqual(entete, ";".join(Journal.ENTETE_INCIDENTS))
            self.assertEqual(ligne, "2026-12-23 18:17:58;x;Wi-Fi / box;y")
            avant = f.read_bytes()
            Journal(d)
            self.assertEqual(f.read_bytes(), avant)


class Trafic(unittest.TestCase):
    def test_debits(self):
        self.assertEqual(debits((0, 0), (1_250_000, 125_000), 1), (10, 1))
        self.assertEqual(debits((2**32 - 625_000, 0), (625_000, 0), 1), (10, 0))  # le compteur repasse par zéro
        self.assertEqual(debits((1_030_000_000, 2_160_000_000), (3_000, 2_000), 1), (0, 0))  # Wi-Fi perdu
        self.assertEqual(debits(None, (1, 1), 1), (0, 0))


class Reveil(unittest.TestCase):
    def test_un_depot_reveille_la_fenetre(self):
        """Tk attend parfois un message déjà disparu : sans un autre message, il ne lirait plus jamais rien."""
        user32, pret, lus = ctypes.WinDLL("user32"), queue.Queue(), []

        def fenetre():
            message = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # Windows lui ouvre sa boîte à messages
            sorties = Sorties()
            pret.put(sorties)
            user32.GetMessageW(ctypes.byref(message), None, 0, 0)
            lus.append(sorties.get_nowait())

        fil = threading.Thread(target=fenetre, daemon=True)
        fil.start()
        pret.get(timeout=5).put(("mesure", 1))
        fil.join(5)
        self.assertEqual(lus, [("mesure", 1)])


class Netsh(unittest.TestCase):
    def test_francais(self):
        texte = "  SSID     : Box\n  BSSID    : 38:b5:c9\n  Bande    : 2,4 GHz \n  Canal  : 1\n  Signal   : 88% \n"
        self.assertEqual(lire_netsh(texte), {"ssid": "Box", "bssid": "38:b5:c9", "signal": 88, "bande": "2,4 GHz", "canal": 1, "radio": "", "carte": ""})

    def test_deconnecte(self):
        self.assertIsNone(lire_netsh("  Nom : Wi-Fi\n  État : déconnecté\n"))

    def test_sans_la_localisation(self):
        """Windows 11 24H2 ne nomme plus le réseau : restent le canal et la force du signal."""
        lire = lambda *radio: tuple(wifi_sans_nom(radio)[x] for x in ("bande", "canal", "signal", "ssid"))
        self.assertEqual(lire(6, -40), ("2,4 GHz", 6, 100, ""))
        self.assertEqual([lire(x, -75)[0] for x in (36, 100, 144, 149, 165, 37, 101, 229)], ["5 GHz"] * 5 + ["6 GHz"] * 3)
        self.assertEqual([lire(36, x)[2] for x in (-57, -75, -120, None)], [86, 50, 0, None])
        self.assertEqual((wifi_sans_nom(None), wifi_sans_nom(False)), (None, False))  # déconnecté ; pas de réponse

    def test_deux_cartes(self):
        """La carte de la carte mère et une clé USB, chacune sur sa bande : seule compte celle qui mène à internet."""
        a, b = bytes(range(16)), bytes(range(16, 32))
        ecrits = "03020100-0504-0706-0809-0a0b0c0d0e0f", "13121110-1514-1716-1819-1A1B1C1D1E1F"
        une, deux = (f"    Nom : W\r\n    GUID : {g}\r\n    SSID : SFR\r\n    Bande : {x}\r\n    Signal : 80% \r\n" for g, x in zip(ecrits, ("5 GHz", "2,4 GHz")))
        texte = f"\r\nIl existe 2 interfaces : \r\n\r\n{une}\r\n{deux}\r\n    État du réseau hébergé : Non disponible\r\n"
        self.assertEqual([lire_netsh(texte, g)["bande"] for g in (a, b, None, bytes(16))], ["5 GHz", "2,4 GHz", "5 GHz", "5 GHz"])
        coupee = texte.replace("    SSID : SFR\r\n    Bande : 5 GHz\r\n", "", 1)
        self.assertIsNone(lire_netsh(coupee, a))  # pas le réseau de l'autre
        self.assertEqual(lire_netsh(coupee)["bande"], "2,4 GHz")



class Parties(unittest.TestCase):
    def test_images_du_jeu(self):
        """Comptées pour le jeu, même quand Vigie passe devant ; et plus du tout quand il n'y en a pas."""
        demandes = []
        pc = Etat(20, 40, 50, 60, 0, 60, 84, 4.0, 12.0)
        for devant, derriere, detailler, attendu in ((7, None, False, 7), (None, 7, True, 7), (None, 7, False, 7), (None, None, True, None)):
            droits = types.SimpleNamespace(images_de=lambda jeu: demandes.append(jeu) or (jeu and [8.33]))
            s = mock.Mock(droits=droits, detailler=detailler, photo=None)
            s.parties.jeu_devant.return_value, s.parties.processus, s.parties.partie = (devant, "Jeu" if devant else None), derriere, None
            s.sonde.lire.return_value = pc
            m = Mesure(1.0, 4, [7, 8], True, "Câble")
            Surveillance._mesurer_pc(s, m)
            self.assertEqual((demandes.pop(), demandes), (attendu, []))
            self.assertEqual(m.pc and m.pc.images, (attendu and [8.33]) if devant or detailler else None)

    def test_le_son_suit_le_jeu(self):
        """Une fois quand il commence, une fois quand il finit, et seulement là où Equalizer APO est installé."""
        import apo

        installe, bascules = [False], []

        def ouvrir(*_):
            if not installe[0]:
                raise FileNotFoundError

        s = types.SimpleNamespace(en_jeu=None, sorties=queue.Queue(), journal=mock.Mock(dossier="ici"))
        with mock.patch.multiple(winreg, OpenKey=ouvrir, CloseKey=lambda _: None), mock.patch.object(apo, "basculer", lambda *x: bascules.append(x)):
            for installe[0], en_jeu in ((False, False), (False, True), (True, True), (True, False), (True, False), (True, True)):
                Surveillance._changer_le_son(s, en_jeu)
            self.assertEqual(bascules, [("ici", False), ("ici", True)])
            with mock.patch.object(apo, "basculer", side_effect=PermissionError):
                Surveillance._changer_le_son(s, False)
        s.journal.erreur.assert_called_once()
        self.assertEqual([s.sorties.get_nowait()[1] for _ in range(s.sorties.qsize())], [False, True, False, True, False])

    def test_ne_compte_plus_une_fois_fermee(self):
        with tempfile.TemporaryDirectory() as d:
            s = Surveillance(d, mock.Mock(tcp={}))
            s.arret.set()
            s._boucle_mesures()
            s.droits.images_de.assert_called_once_with(None)

    def test_la_veille_suit_chaque_mesure(self):
        """Chaque mesure va à la veille du PC, avec le jeu et la mémoire ; et chaque incident de connexion, une fois fini."""
        with tempfile.TemporaryDirectory() as d:
            s = Surveillance(d, None)
            s.veille = mock.Mock(mesurer=mock.Mock(side_effect=lambda m: s.arret.set()))
            with mock.patch.multiple(moteur, en_meme_temps=lambda _, demandes, __: [10] * len(demandes)), mock.patch.object(s, "_mesurer_pc", lambda m: setattr(m, "jeu", "Essai")), mock.patch.object(s, "liaison", lambda: "Câble"), mock.patch.object(s, "signal", lambda: None):
                s._boucle_mesures()
            (m,) = s.veille.mesurer.call_args.args
            self.assertEqual(m.jeu, "Essai")
            self.assertGreater(m.memoire, 0)

    def test_colonnes_ajoutees_sans_perdre_les_anciennes_parties(self):
        from performances import Parties as P

        with tempfile.TemporaryDirectory() as d:
            chemin = Path(d) / "parties.csv"
            chemin.write_text(";".join(P.ENTETE[:-2]) + "\n2026-12-22 21:04:10;Roblox;3610;Rien;31;49;12;48;22\n", "utf-8-sig")
            Journal(d)
            entete, ligne, _ = chemin.read_text("utf-8-sig").split("\n")
            self.assertEqual((entete, ligne.split(";")[1]), (";".join(P.ENTETE), "Roblox"))

if __name__ == "__main__":
    unittest.main()
