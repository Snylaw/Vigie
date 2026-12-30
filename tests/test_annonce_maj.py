import queue
import sys
import time
import tkinter as tk
import types
import unittest
from unittest import mock

import surveille
from droits import Droits

F = surveille.Fenetre
NEUVE = {"version": "9.0.0", "notes": ["a"]}


class TestAnnonce(unittest.TestCase):
    """La suite des événements, sans vraie fenêtre."""

    def setUp(self):
        self.jeu, self.film, self.plus_tard = False, False, []
        f = self.f = types.SimpleNamespace(telechargement=None, maj_prete=None, maj_refusee=None, maj_ratees=0, plateau=types.SimpleNamespace(maj=None), barre=mock.Mock(), _ranger_menu=mock.Mock(), _plier=mock.Mock(), replie=False, px=int, ouvrir=None, acces_perdu=False, _dire_maj=mock.Mock(), plein_ecran=None, reglages=dict)
        f.surveillance = types.SimpleNamespace(parties=types.SimpleNamespace(partie=None))
        f._en_jeu = lambda: self.jeu
        f.after = lambda ms, quoi: self.plus_tard.append((ms // 1000, quoi))
        f._montrer_bulle, f._relancer, f._occupee = mock.Mock(), mock.Mock(), mock.Mock(return_value=False)
        f._nouveautes = F._nouveautes
        for nom in ("_suivre_maj", "_retirer_maj", "_maj_prete", "_installer_maj", "_chercher_maj", "_preparer_maj", "_maj_ratee", "_proposer_relance", "_maj_generait", "_au_calme", "_annoncer_installee", "_informer"):
            setattr(f, nom, types.MethodType(getattr(F, nom), f))
        ecran = mock.patch.object(surveille, "_plein_ecran", lambda verrouille=True: self.film)
        ecran.start()
        self.addCleanup(ecran.stop)
        barre = mock.patch.object(surveille, "Telechargement")
        self.barres = barre.start()
        self.barres.side_effect = lambda *_: mock.Mock(pleine=True, bouton=None)
        self.addCleanup(barre.stop)

    def attentes(self):
        faites, self.plus_tard = [x for x, _ in self.plus_tard], []
        return faites

    def suivant(self):
        """Exécute le prochain essai de relance."""
        ms, quoi = self.plus_tard.pop(0)
        quoi()
        return ms

    def test_relance_toute_seule(self):
        self.f._maj_prete(NEUVE)
        self.f._maj_prete(NEUVE)
        self.assertEqual((self.f._relancer.call_count, self.f._montrer_bulle.called, self.f.plateau.maj, self.attentes()), (1, False, "9.0.0", [surveille.PRETE_MAJ_S] * 2))
        self.f._maj_prete(None)  # plus de connexion : elle reste prête
        self.assertEqual((self.f.maj_prete, bool(self.f.telechargement)), ("9.0.0", True))

    def test_attend_le_bon_moment(self):
        self.jeu = True
        self.f._maj_prete(NEUVE)
        self.f._occupee.return_value = True
        self.assertEqual(self.suivant(), surveille.EN_JEU_MAJ_S)  # toujours en jeu
        self.jeu = False
        self.plus_tard.pop(0)  # la prochaine recherche
        self.assertEqual(self.suivant(), surveille.EN_JEU_MAJ_S)  # partie finie, mais on se sert de Vigie
        self.assertFalse(self.f._relancer.called)
        self.f._occupee.return_value = False
        self.assertEqual(self.suivant(), surveille.RELANCE_S)
        self.assertTrue(self.f._relancer.called)

    def test_acces_complet_a_garder(self):
        self.f.acces_perdu = True
        self.f._maj_prete(NEUVE)
        self.assertEqual((self.f._relancer.called, self.f.telechargement.proposer.called), (False, True))
        self.assertIn("accès complet", self.f._montrer_bulle.call_args.args[1])

    @mock.patch("surveille.acces.ici", lambda: None)
    def test_accord_de_compter_les_images(self):
        """Gardé par Windows : le dire, et retenir de quoi le retirer. Sinon, ne rien promettre."""
        for accord, demande, note, titre in ((surveille.ABSENT, True, False, "seulement pour aujourd'hui"), ("bientôt", True, True, "C'est réglé"), ("bientôt", False, False, None)):
            f = types.SimpleNamespace(droits=mock.Mock(visible="fermé", garde=False, en_cours=False, accord=accord), droits_vus=("fermé", False, False), acces_complet=False, ecrans={}, winfo_id=lambda: 0, colorer_menu=mock.Mock(), surveillance=mock.Mock(), _montrer_bulle=mock.Mock())
            for nom in ("debloquer", "_suivre_droits", "_etat_des_droits", "_retenir_accord"):
                setattr(f, nom, types.MethodType(getattr(F, nom), f))
            f.debloquer(toujours=demande)
            self.assertEqual(f.droits.demander.call_args.args[1], demande)
            with mock.patch("corrections.retenir") as retenir:
                for f.droits.visible in (surveille.EN_ATTENTE, "refusé"):
                    f._suivre_droits()
                self.assertEqual((f._montrer_bulle.called, retenir.called), (False, False))
                f.droits.visible = surveille.OUVERT
                f._suivre_droits()
                f._suivre_droits()
            self.assertEqual(retenir.call_args_list, [mock.call("images", "non", f.surveillance.journal)] * note)
            self.assertEqual([titre in x.args[0] for x in f._montrer_bulle.call_args_list], [True] * bool(titre))

    @mock.patch("surveille.acces.ici", lambda: None)
    def test_accord_demande_acces_complet_deja_ouvert(self):
        """Ouvert par le cadenas : ne redemander à Windows que l'accord de compter, sans fermer le reste."""
        for raison, accord, suite, titre in (("", "bientôt", surveille.OUVERT, "C'est réglé"), ("", surveille.ABSENT, surveille.OUVERT, "seulement pour aujourd'hui"), ("refusé", surveille.ABSENT, "refusé", None)):
            page, sorties = mock.Mock(), queue.Queue()
            f = types.SimpleNamespace(droits=mock.Mock(visible=surveille.OUVERT, accord=accord), acces_complet=True, accord_demande=False, ecrans={"performances": page}, surveillance=mock.Mock(sorties=sorties), _montrer_bulle=mock.Mock(), _suivre_droits=mock.Mock(), winfo_id=lambda: 0)
            f.plateau, f.after, f.points = mock.Mock(), mock.Mock(), []
            for nom in ("debloquer", "_demander_accord", "_accord_repondu", "_retenir_accord", "_relever", "_traiter"):
                setattr(f, nom, types.MethodType(getattr(F, nom), f))
            with mock.patch("corrections.corriger", return_value=([], raison)) as corriger, mock.patch("corrections.retenir") as retenir:
                f.debloquer()  # le cadenas, déjà ouvert : rien de plus
                self.assertEqual((f.droits.demander.call_count, page.droits_changes.called), (1, False))
                f.debloquer(toujours=True)
                reponse = sorties.get(timeout=5)
                self.assertEqual(page.droits_changes.call_args_list, [mock.call(surveille.EN_ATTENTE)])
                sorties.put(reponse)
                f._traiter()
            corriger.assert_called_once_with(["images"], f.surveillance.journal)
            self.assertEqual((f.droits.demander.call_count, retenir.called), (1, titre == "C'est réglé"))
            self.assertEqual(page.droits_changes.call_args, mock.call(suite))
            self.assertEqual([titre in x.args[0] for x in f._montrer_bulle.call_args_list], [True] * bool(titre))

    def fenetre(self, **autres):
        f = types.SimpleNamespace(**{"droits": Droits("VigieTest"), "accord_demande": False, "ecran": "optimiser", "ecrans": {}, "winfo_id": lambda: 0, "colorer_menu": mock.Mock(), "surveillance": mock.Mock(), "_montrer_bulle": mock.Mock(), "aller": mock.Mock(), **autres})
        for nom in ("debloquer", "_suivre_droits", "_etat_des_droits"):
            setattr(f, nom, types.MethodType(getattr(F, nom), f))
        f.droits_vus = f._etat_des_droits()
        return f

    def test_acces_garde(self):
        """Un seul accord de Windows, puis plus rien à demander. S'il n'a pas pu être gardé, le bouton suivant l'ouvre comme avant."""
        with mock.patch("surveille.acces.ici", lambda: "ici"), mock.patch("surveille.acces.autoriser", side_effect=["", surveille.ECHEC]):
            for refus, bulles in (("", 1), (surveille.ECHEC, 0)):
                f = self.fenetre()
                f.droits.demander = mock.Mock()
                f.debloquer(toujours=True)
                while f.droits.en_cours:
                    time.sleep(0.01)
                f._suivre_droits()
                f._suivre_droits()
                self.assertEqual((f.droits.refus, f.droits.garde, f._montrer_bulle.call_count, f.droits.demander.called), (refus, not refus, bulles, False))
                if refus:
                    f.acces_complet = False
                    f.debloquer()
                    self.assertTrue(f.droits.demander.called)

    def test_mise_a_jour_sans_perdre_l_acces(self):
        for garde, perdu in ((True, False), (False, True)):
            self.assertEqual(F.acces_perdu.fget(types.SimpleNamespace(acces_complet=True, droits=types.SimpleNamespace(garde=garde))), perdu)

    def test_l_exe_est_aussi_celui_qui_autorise(self):
        with mock.patch.object(sys, "argv", ["Vigie.exe", "--autoriser", "Vigie"]), mock.patch("surveille.acces.main", return_value=77) as main, self.assertRaises(SystemExit) as fin:
            surveille.main()
        self.assertEqual((main.call_args.args, fin.exception.code), ((["--autoriser", "Vigie"],), 77))

    def test_desinstaller_rend_tout(self):
        """L'accès complet, et le moteur audio à ses réglages d'avant."""
        for garde in (False, True):
            with mock.patch.object(sys, "argv", ["Vigie.exe", "--desinstaller"]), mock.patch("surveille.plateau.arreter_autre"), mock.patch("surveille.demarrage.desactiver"), mock.patch("surveille.acces.garde", lambda: garde), mock.patch("surveille.acces.retirer") as retirer, mock.patch("apo.rendre") as rendre:
                surveille.main()
            self.assertEqual((retirer.called, rendre.called), (garde, True))

    def test_le_lecteur_recoit_ses_ordres(self):
        """L'exe installé est aussi le second programme."""
        for mots in (["Vigie-0", "Vigie"], ["Vigie-0", "Vigie", "toujours"]):
            with mock.patch.object(sys, "argv", ["Vigie.exe", "--mesures-admin", *mots]), mock.patch("droits.servir") as servir:
                surveille.main()
            servir.assert_called_once_with(*mots)

    def test_ne_se_relance_pas_en_boucle(self):
        """Une version qui ne s'installe pas : un bouton, jamais une relance sans fin."""
        self.f._maj_prete(NEUVE)
        self.f._maj_ratee("occupée")
        self.assertTrue(self.f.telechargement.proposer.called)
        with mock.patch.object(surveille.maj, "vient_d_etre_installee", lambda: (False, "9.0.0", [])):
            F._annoncer_installee(self.f)  # rouverte dans l'ancienne version
        self.f.maj_prete, self.f.telechargement = None, None
        self.f._maj_prete(NEUVE)
        self.assertEqual((self.f._relancer.call_count, self.f.telechargement.proposer.called), (1, True))

    def test_encore_plus_recente(self):
        self.f._maj_prete(NEUVE)
        ancienne = self.f.telechargement
        self.f._suivre_maj("9.0.1", 1, 10)
        self.assertEqual((ancienne.destroy.called, self.f.maj_prete, self.f.plateau.maj), (True, None, None))
        self.f._maj_prete({**NEUVE, "version": "9.0.1"})
        self.assertEqual((self.f._relancer.call_count, self.f.plateau.maj), (2, "9.0.1"))

    def test_rien_ne_se_telecharge_en_jeu(self):
        self.jeu = True
        with mock.patch.object(surveille.threading, "Thread") as fil:
            self.f._chercher_maj()
        self.assertEqual((fil.called, self.attentes()), (False, [surveille.EN_JEU_MAJ_S]))

    def test_un_jeu_que_vigie_ne_connait_pas(self):
        """En plein écran, il compte comme un jeu : ni téléchargement, ni relance. Mais un plein écran sans fin ne bloque pas tout pour toujours."""
        self.film = True
        with mock.patch.object(surveille.threading, "Thread") as fil:
            self.f._chercher_maj()
        self.assertEqual((fil.called, self.attentes()), (False, [surveille.EN_JEU_MAJ_S]))
        self.f._maj_prete(NEUVE)
        self.assertFalse(self.f._relancer.called)
        self.film = False
        self.suivant()
        self.assertEqual((self.f._relancer.call_count, self.f.plein_ecran), (1, None))
        self.film = True
        with mock.patch.object(surveille.time, "monotonic", side_effect=[100, 100, 99 + surveille.PLEIN_ECRAN_MAJ_S, 100 + surveille.PLEIN_ECRAN_MAJ_S]):
            self.assertEqual([self.f._maj_generait() for _ in range(3)], [True, True, False])

    def test_un_jeu_laisse_un_instant_derriere(self):
        """Il n'est plus devant, mais sa partie continue : il peut revenir pendant la relance."""
        self.f.surveillance.parties.partie = ["Star Wars"]
        self.f._maj_prete(NEUVE)
        self.assertFalse(self.f._relancer.called)
        self.f.surveillance.parties.partie = None
        self.suivant()
        self.assertTrue(self.f._relancer.called)

    @mock.patch("surveille.demarrage.rafraichir_icones", lambda: None)
    def test_aucune_bulle_par_dessus_un_jeu(self):
        """Installée ou ratée : elle attend la fin, puis se montre une seule fois."""
        def rouverte(reussie):
            with mock.patch.object(surveille.maj, "vient_d_etre_installee", lambda: (reussie, "9.0.0", ["a"])):
                self.f._annoncer_installee()

        for gene in ("jeu", "film"):
            for quoi, annoncer in (("est installée", lambda: rouverte(True)), ("n'est pas installée", lambda: rouverte(False)), ("n'est pas installée", lambda: self.f._maj_ratee("occupée"))):
                setattr(self, gene, True)
                annoncer()
                self.assertFalse(self.f._montrer_bulle.called, (gene, quoi))
                self.assertEqual(self.suivant(), surveille.EN_JEU_MAJ_S)
                self.assertFalse(self.f._montrer_bulle.called, (gene, quoi))
                setattr(self, gene, False)
                self.suivant()
                self.assertEqual((self.f._montrer_bulle.call_count, self.plus_tard), (1, []))
                self.assertIn(quoi, self.f._montrer_bulle.call_args.args[0])
                self.f._montrer_bulle.reset_mock()

    def test_echecs_de_plus_en_plus_espaces(self):
        self.f._maj_prete({})
        for _ in range(8):
            self.f._suivre_maj("9.0.0", 1, 10)
            self.f._maj_prete(None)
            self.assertIsNone(self.f.telechargement)
        self.f._maj_prete({})
        self.assertEqual(self.attentes(), [120, 240, 480, 960, 1920, 3600, 3600, 3600, 3600, 120])


class TestReprise(unittest.TestCase):
    def fenetre(self, etat, devant=True):
        f = mock.Mock(ecran="disques")
        f.state.return_value, f.geometry.return_value, f._devant.return_value = etat, "1000x800+5+-6", devant
        return f

    def rouvrir(self, etat, devant=True):
        neuve = mock.Mock()
        F.reprendre(neuve, F._suite(self.fenetre(etat, devant)))
        return [x[0] for x in neuve.method_calls]

    def test_cachee_reste_cachee(self):
        self.assertEqual(self.rouvrir("withdrawn"), ["cacher", "attributes"])

    def test_lancee_avec_windows(self):
        """Cachée, sans l'animation d'ouverture. Après une mise à jour, elle revient plutôt comme elle était."""
        normale = "disques|normal|1000x800+5+6|1"
        for mots, suite, animee, transparente, reprise in ((["--reduit"], "", False, True, "cachee"), ([], "cachee", False, True, "cachee"), (["--reduit"], normale, False, False, normale), ([], normale, False, False, normale), ([], "", True, True, None)):
            with mock.patch.object(sys, "argv", ["Vigie.exe", *mots]), mock.patch.dict(surveille.os.environ, {surveille.maj.SUITE: suite}), mock.patch.object(sys, "setswitchinterval"), mock.patch.multiple(surveille, ctypes=mock.MagicMock(), demarrage=mock.DEFAULT, plateau=mock.DEFAULT, Ouverture=mock.DEFAULT, Fenetre=mock.DEFAULT) as faux, mock.patch.object(surveille.mouvement, "animations", return_value=True):
                surveille.main()
            f = faux["Fenetre"].return_value
            self.assertEqual((faux["Ouverture"].called, f.entrer.called, faux["Fenetre"].call_args.kwargs), (animee, animee, {"transparente": transparente}), (mots, suite))
            self.assertEqual([x.args for x in f.reprendre.call_args_list], [(reprise,)] if reprise else [], (mots, suite))

    def test_rouverte_sans_passer_devant(self):
        """Tk active d'office sa première fenêtre, même invisible : un jeu en plein écran y perdait l'écran. Le verrou se lève toujours ensuite."""
        for suite, discrete in (("cachee", True), ("disques|normal|1000x800+5+6|0", True), ("disques|normal|1000x800+5+6|1", False)):
            faits = mock.MagicMock()
            with mock.patch.object(sys, "argv", ["Vigie.exe"]), mock.patch.dict(surveille.os.environ, {surveille.maj.SUITE: suite}), mock.patch.object(sys, "setswitchinterval"), mock.patch.multiple(surveille, ctypes=faits.ctypes, Fenetre=faits.Fenetre, demarrage=mock.DEFAULT, plateau=mock.DEFAULT):
                surveille.main()
            suivis = {"ctypes.windll.user32.LockSetForegroundWindow": "verrou", "Fenetre": "naît", "Fenetre().reprendre": "se range", "ctypes.windll.user32.SetForegroundWindow": "rend"}
            ordre = [(suivis[nom], *(args if nom.endswith("LockSetForegroundWindow") else ())) for nom, args, _ in faits.mock_calls if nom in suivis]
            attendu = [("verrou", 1), ("naît",), ("se range",), ("verrou", 2)] if discrete else [("naît",), ("se range",)]
            self.assertEqual(ordre, attendu + [("rend",)] * suite.endswith("|0"), suite)

    def test_ouverte_revient_au_meme_endroit(self):
        self.assertEqual(self.rouvrir("normal"), ["geometry", "aller"])
        self.assertEqual(self.rouvrir("normal", False), ["geometry", "aller", "update_idletasks", "lower"])
        self.assertEqual(self.rouvrir("zoomed"), ["aller", "state"])
        self.assertEqual(self.rouvrir("iconic", False), ["aller", "iconify", "update_idletasks", "lower"])

    def test_au_meme_endroit_meme_derriere(self):
        """Avec une vraie fenêtre, hors de l'écran : en passant derrière les autres, elle oubliait la place demandée."""
        for devant in "10":
            f = tk.Tk()
            self.addCleanup(f.destroy)
            f.attributes("-toolwindow", True)  # pas de bouton dans la barre des tâches
            f.geometry("200x100+-9000+0")
            f.update()
            f.aller = mock.Mock()
            F.reprendre(f, f"disques|normal|240x120+-8000+30|{devant}")
            f.update()
            self.assertEqual((f.geometry(), f.aller.call_args.args), ("240x120+-8000+30", ("disques",)))

    def test_rouverte_sur_le_meme_ecran(self):
        """Config se vide quand la fenêtre se cache, et la santé des disques a pu changer. Les autres n'ont rien à refaire."""
        for ecran, fois in (("config", 1), ("disques", 1), ("connexion", 0), ("pilotes", 0)):
            f = mock.Mock(ecran=ecran)
            f._montrer = lambda: F._montrer(f)
            F.ouvrir(f)
            self.assertEqual((f.deiconify.call_count, f.ecran_affiche.montrer.call_count), (1, fois), ecran)

    def test_occupee(self):
        def occupee(test=False, incident=None, droits="fermé", en_cours=False, page=None, etat="normal", devant=True, calme=99):
            s = types.SimpleNamespace(en_test=mock.Mock(is_set=lambda: test), detecteur=types.SimpleNamespace(incident=incident))
            f = types.SimpleNamespace(surveillance=s, droits=types.SimpleNamespace(visible=droits, en_cours=en_cours), ecrans={"a": page, "b": lambda: 0}, state=lambda: etat, _devant=lambda: devant, partage=None)
            with mock.patch.object(surveille, "_sans_toucher_s", lambda: calme):
                return F._occupee(f)

        for libre in ({}, {"etat": "withdrawn", "calme": 0}, {"devant": False, "calme": 4}, {"page": types.SimpleNamespace(occupee=False)}):
            self.assertFalse(occupee(**libre), libre)
        for prise in ({"test": True}, {"incident": 1}, {"droits": surveille.EN_ATTENTE}, {"droits": surveille.OUVERT, "en_cours": True}, {"page": types.SimpleNamespace(occupee=True)}, {"calme": 4}, {"devant": False, "calme": 1}):
            self.assertTrue(occupee(**prise), prise)
        self.assertGreaterEqual(surveille._sans_toucher_s(), 0)


class TestErreurs(unittest.TestCase):
    def test_un_message_rate_n_arrete_pas_les_suivants(self):
        f = mock.Mock()
        f._traiter.side_effect = [ValueError, True, False]  # raté, réussi, puis Vigie se ferme
        with mock.patch.object(surveille, "occupe", lambda _: False):
            for _ in range(3):
                F._relever(f)
        self.assertEqual((f.surveillance.journal.erreur.call_count, f.after.call_count), (1, 2))

    def test_un_ecran_qui_arrive_passe_avant(self):
        """Dessiner une mesure coûterait plusieurs images : elle attend, et n'est pas perdue."""
        f = mock.Mock()
        with mock.patch.object(surveille, "occupe", lambda _: True):
            F._relever(f)
        self.assertEqual((f._traiter.called, f.after.call_count), (False, 1))

    def test_un_diagnostic_rate_sera_refait(self):
        f = mock.Mock()
        with mock.patch.object(surveille.diagnostic, "charger", side_effect=ValueError):
            self.assertRaises(ValueError, F._diagnostiquer, f)
        f.after.assert_called_once()


if __name__ == "__main__":
    unittest.main()
