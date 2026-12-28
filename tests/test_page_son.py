import tempfile
import threading
import tkinter as tk
import types
from pathlib import Path
from unittest import mock

import apo
import droits
import egaliseur as e
import maj
import page_son
import son
from dessin import Bouton, Flot
from egaliseur import CASQUE, MICRO
from page_son import PageSon
from son import Appareil
from test_page_liste import Ecran

UN, DEUX, TROIS = (f"{{0f0f0f0f-1111-2222-3333-{i:012}}}" for i in (1, 2, 3))
CASQUE_UN, CASQUE_DEUX, MICRO_UN = Appareil(UN, "Logitech PRO X Wireless Gaming Headset", 0), Appareil(DEUX, "Haut-parleurs", 1), Appareil(TROIS, "Micro de bureau", 0)


class Lecteur:
    """À la place de la démo et de l'essai du micro : rien ne joue, rien n'est enregistré."""

    tous = []

    def __init__(self, *a):
        self.a, self.vivant, self.rate, self.regles = a, False, False, []
        self.etape, self.reste, self.niveau = son.PARLE, 5, (-20, 0)
        self.tous.append(self)

    def start(self):
        self.vivant = True

    def is_alive(self):
        return self.vivant

    def arreter(self):
        self.vivant = False

    def regler(self, filtres):
        self.regles.append(filtres)


class Base(Ecran):
    def setUp(self):
        super().setUp()
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.app.dossier, self.ou = Path(dossier.name), Path(dossier.name) / "config"
        self.app.surveillance = types.SimpleNamespace(en_jeu=False, journal=mock.Mock())
        self.presents = {CASQUE: [CASQUE_UN, CASQUE_DEUX], MICRO: [MICRO_UN]}
        self.poses = set()
        self.demo, self.essai = type("Demo", (Lecteur,), {"tous": []}), type("Essai", (Lecteur,), {"tous": []})
        self.presse_papiers = []
        for patch in (
            mock.patch.multiple(page_son, ENVOYER_MS=1, SUIVRE_MS=1),
            mock.patch.multiple(son, Demo=self.demo, Essai=self.essai, appareils=lambda ecran: self.presents[ecran]),
            mock.patch.multiple(apo, dossier=lambda: self.ou if self.ou.exists() else None, branche=lambda ecran, guid: guid in self.poses),
            mock.patch.multiple(tk.Misc, clipboard_clear=lambda _: self.presse_papiers.clear(), clipboard_append=lambda _, x: self.presse_papiers.append(x)),
        ):
            patch.start()

    def ouvrir(self, moteur=False, **surveillance):
        if moteur:
            self.ou.mkdir()
            self.poses = {UN, DEUX, TROIS}
        vars(self.app.surveillance).update(surveillance)
        self.p = PageSon(self.racine, self.app)
        self.p.pack(fill="both", expand=True)
        self.racine.update()
        self.p.montrer()
        self.racine.update()
        return self.p

    def rangee(self, flot):
        """[ce qui est proposé], et ce qui est choisi."""
        boutons = self.dedans(flot, Bouton)
        return [x["text"].replace("\xa0", " ") for x in boutons], [x["text"].replace("\xa0", " ") for x in boutons if x.principal]

    def cliquer(self, x, texte=None):
        """Sur ce bouton, ou celui qui porte ce texte."""
        x = x if texte is None else next(b for b in self.dedans(x, Bouton) if b["text"].replace("\xa0", " ") == texte)
        x.invoke() if isinstance(x, Bouton) else x.event_generate("<Button-1>")
        self.racine.update()

    def garde(self):
        """Ce qui est écrit, une fois que plus rien n'attend."""
        self.attendre(lambda: not self.p.envoi)
        return e.Choix(self.app.dossier)

    def moteur(self):
        m = self.p.moteur
        return m.titre["text"].replace("\xa0", " "), [x["text"] for x in (m.bouton, m.lien) if x.winfo_manager()]

    def note(self):
        return self.p.note["text"].replace("\xa0", " ")

    def mot(self):
        return self.p.mot["text"].replace("\xa0", " ")


class TestInterrupteur(Base):
    def ouvrir(self, **options):
        self.partage = mock.Mock()
        self.app.menu, self.app.partage, self.app.ouvrir_partage = mock.Mock(), self.partage, lambda: self.partage
        return super().ouvrir(**options)

    def test_eteindre_puis_rallumer(self):
        """Éteint, le moteur et les partages s'arrêtent pour de bon ; rallumé, ils reprennent."""
        p = self.ouvrir(moteur=True)
        p.agir_sur_le_moteur()
        p.choix.partage = [True, 0.5, 0.8, None]
        self.assertTrue(apo.en_marche(self.ou))
        self.cliquer(p.interrupteur)
        self.assertFalse(apo.en_marche(self.ou))
        self.partage.couper.assert_called_once()
        self.app.menu.eteindre.assert_called_with("son", True)
        self.assertEqual((p.vide.winfo_ismapped(), p.zone.winfo_ismapped(), p.onglets.winfo_ismapped(), p.moteur.winfo_ismapped()), (True, False, False, False))
        garde = e.Choix(self.app.dossier)
        self.assertEqual((garde.actif, garde.suivait, garde.partage), (False, True, [True, 0.5, 0.8, None]))
        self.cliquer(p.vide, "Activer")
        self.assertTrue(apo.en_marche(self.ou))
        self.partage.activer.assert_called_once_with(0.5, 0.8, None)
        self.app.menu.eteindre.assert_called_with("son", False)
        self.assertEqual((p.vide.winfo_ismapped(), p.zone.winfo_ismapped(), p.onglets.winfo_ismapped(), p.moteur.winfo_ismapped()), (False, True, True, True))
        self.assertTrue(self.garde().actif)

    def test_double_clic_depuis_le_partage(self):
        """Éteint puis rallumé avant la fin du premier mouvement : un seul écran se montre."""
        p = self.ouvrir(moteur=True)
        p.partage, p.en_partage = mock.Mock(), True
        p._ranger()
        p.partage.pack_forget.assert_called_once()
        self.assertEqual((p.en_partage, p.zone.winfo_manager()), (False, "pack"))

    def test_reste_eteint(self):
        """D'une ouverture à l'autre, et un moteur qui ne servait pas ne se lance pas en rallumant."""
        p = self.ouvrir(moteur=True)
        self.cliquer(p.interrupteur)
        p.destroy()
        p = super().ouvrir()
        self.assertTrue(p.vide.winfo_ismapped())
        p.liberer()
        p.montrer()
        self.assertFalse(p.zone.winfo_ismapped())
        self.cliquer(p.interrupteur)
        self.assertFalse(apo.en_marche(self.ou))
        self.partage.activer.assert_not_called()

    def test_moteur_bloque(self):
        """Le son n'a pas pu être rendu : l'interrupteur ne ment pas."""
        p = self.ouvrir(moteur=True)
        with mock.patch.object(apo, "rendre", side_effect=OSError):
            self.cliquer(p.interrupteur)
        self.assertEqual((p.choix.actif, p.interrupteur.allume, p.vide.winfo_ismapped(), p.erreur.winfo_ismapped()), (True, True, False, True))


class TestReglages(Base):
    def test_premiere_ouverture(self):
        """Tout est déjà choisi, et rien n'est écrit tant qu'on n'a touché à rien."""
        p = self.ouvrir()
        self.assertEqual((p.champ.titre["text"], p.champ.detail["text"]), ("Ton casque", "Logitech PRO X Wireless Gaming Headset · Musique"))
        self.assertEqual(self.rangee(p.presets), ([x.nom for x in e.presets(CASQUE)], ["Musique"]))
        self.assertEqual(self.rangee(p.moments)[1], ["le reste du temps"])
        self.assertEqual((p.defauts.coche, p.auto.coche, p.modele["text"]), (True, True, "Logitech G PRO X LIGHTSPEED"))
        self.assertEqual(e.lire(p.code.entree.get()), [(CASQUE, e.preset(CASQUE, "Musique"))])
        p.liberer()
        self.assertEqual(list(self.app.dossier.iterdir()), [])

    def test_choisir(self):
        p = self.ouvrir()
        self.cliquer(p.presets, "Basses")
        self.assertEqual((self.rangee(p.presets)[1], p.curseurs.gains), (["Basses"], list(e.preset(CASQUE, "Basses").gains)))
        self.assertEqual((self.garde().reste.nom, self.garde().jeu.nom), ("Basses", "Pas et tirs"))

    def test_mon_reglage_survit_aux_comparaisons(self):
        p = self.ouvrir()
        p.curseurs._changer(3, 7)
        self.racine.update()
        self.assertEqual(self.rangee(p.presets)[1], ["Mon réglage"])
        mien = p.reglage
        self.assertEqual((mien.gains[3], mien.gains[0]), (7, e.preset(CASQUE, "Musique").gains[0]))
        self.cliquer(p.presets, "Neutre")
        self.assertEqual(p.reglage.gains, e.PLAT)
        self.cliquer(p.presets, "Mon réglage")
        self.assertEqual((p.reglage, self.garde().reste), (mien, mien))

    def test_garder_modifier_supprimer(self):
        p = self.ouvrir()
        p._demander_nom()
        for nom, dit in (("", "Donne-lui d'abord un nom."), (" \u200b", "Donne-lui d'abord un nom."), ("Basses", "déjà pris"), ("Mon réglage", "déjà pris")):
            p.nouveau.mettre(nom)
            p._garder()
            self.assertIn(dit, self.note())
        p.nouveau.mettre("Valo du soir")
        self.touche(p.nouveau.entree, "<Return>")
        self.racine.update()
        self.assertEqual((self.rangee(p.presets)[1], p.nom.winfo_manager(), "est gardé" in self.note()), (["Valo du soir"], "", True))
        p.curseurs._changer(0, -12)
        self.assertEqual(p.reglage.nom, "Mon réglage")
        p._demander_nom()
        self.assertEqual(p.nouveau.entree.get(), "Valo du soir")  # parti de lui : le même nom le remplace
        p._garder()
        self.assertEqual([(x.nom, x.gains[0]) for x in self.garde().miens[CASQUE]], [("Valo du soir", -12)])
        self.assertNotIn("Mon réglage", self.rangee(p.presets)[0])
        self.cliquer(p.jeter)
        self.assertIn("Valo du soir", self.rangee(p.presets)[0])  # un seul clic ne suffit pas
        self.cliquer(p.jeter)
        self.assertEqual((self.rangee(p.presets)[1], self.garde().miens[CASQUE], p.jeter.winfo_manager()), (["Musique"], [], ""))

    def usages(self):
        return [usage["text"] for usage, _ in self.p.presets.lignes]

    def test_supprimer_mon_reglage(self):
        """Il laisse la place à celui dont il est parti."""
        p = self.ouvrir()
        self.assertEqual((p.jeter.winfo_manager(), self.usages()), ("", ["Jeux", "Musique", "Autres"]))  # ceux de Vigie restent
        self.cliquer(p.presets, "Rock")
        p.curseurs._changer(2, -4)
        self.racine.update()
        self.assertEqual((p.jeter.winfo_manager(), self.usages()[-1], self.rangee(p.presets.lignes[-1][1])), ("pack", "Les tiens", (["Mon réglage"], ["Mon réglage"])))
        self.cliquer(p.jeter)
        self.assertEqual(self.rangee(p.presets)[1], ["Mon réglage"])  # un seul clic ne suffit pas
        self.cliquer(p.jeter)
        self.assertEqual((self.rangee(p.presets)[1], self.garde().reste.nom, p.jeter.winfo_manager(), self.usages()), (["Rock"], "Rock", "", ["Jeux", "Musique", "Autres"]))
        self.assertEqual(self.note(), "« Mon réglage » est supprimé.")

    def test_supprimer_un_brouillon_relu(self):
        """Vigie relancée ne sait plus d'où il vient : elle remet le sien."""
        choix = e.Choix(self.app.dossier)
        choix.jeu = choix.reste = e.Reglage(e.A_MOI, (1,) * 10)
        choix.jeu = choix.jeu._replace(gains=(2,) * 10)
        choix.garder()
        p = self.ouvrir()
        for _ in range(2):
            self.cliquer(p.jeter)
        self.assertEqual((self.rangee(p.presets)[1], self.garde().jeu.gains), (["Musique"], (2,) * 10))
        self.cliquer(p.moments, "en jeu")
        self.assertEqual(self.rangee(p.presets)[1], ["Mon réglage"])  # l'autre est toujours là

    def test_supprimer_se_desarme(self):
        p = self.ouvrir()
        p.choix.ajouter(CASQUE, e.Reglage("A", e.PLAT))
        p.choix.ajouter(CASQUE, e.Reglage("B", e.PLAT))
        p.choisir("A")
        self.cliquer(p.jeter)
        p.choisir("B")
        self.cliquer(p.jeter)
        self.assertEqual(len(p.choix.miens[CASQUE]), 2)

    def test_micro(self):
        p = self.ouvrir()
        self.cliquer(p.ecrans[MICRO])
        self.assertEqual((p.champ.titre["text"], p.champ.detail["text"]), ("Ton micro", "Micro de bureau · Naturel"))
        self.assertEqual((self.rangee(p.presets)[0], p.quand.winfo_manager(), p.du_casque.winfo_manager()), ([x.nom for x in e.presets(MICRO)], "", ""))
        self.assertEqual((p.autre.winfo_manager(), p.coupe.coche), ("", True))  # un seul micro : rien d'autre à proposer
        self.touche(p.volume, "<Right>")
        self.cliquer(p.coupe)
        self.assertEqual((p.reglage.nom, p.reglage.volume, p.reglage.coupe, p.volume_dit["text"]), ("Mon réglage", 1, 0, "+1 dB"))
        self.assertEqual((self.garde().micro, self.garde().reste.nom), (p.reglage, "Musique"))
        self.cliquer(p.ecrans[CASQUE])
        self.assertEqual((p.champ.titre["text"], self.rangee(p.presets)[1]), ("Ton casque", ["Musique"]))

    def test_rien_de_branche(self):
        self.presents = {CASQUE: [], MICRO: []}
        p = self.ouvrir()
        self.assertEqual((p.champ.detail["text"], p.modele["text"], p.defauts.coche), ("Aucun casque branché", "Dis-moi lequel c'est", False))
        self.cliquer(p.entendre)
        self.assertIn("Branche d'abord un casque", self.note())
        p.aller(MICRO)
        self.cliquer(p.entendre)
        self.assertIn("Branche d'abord un micro", self.note())
        self.assertEqual((self.demo.tous, self.essai.tous), ([], []))


class TestPartage(Base):
    def test_copier(self):
        p = self.ouvrir()
        p.choisir("Basses")
        p._copier()
        self.assertEqual(e.lire("".join(self.presse_papiers)), [(CASQUE, e.preset(CASQUE, "Basses"))])
        self.assertIn("Copié", self.mot())

    def coller(self, texte):
        self.p.recu.mettre(texte)
        self.p._ajouter()
        self.racine.update()

    def test_ajouter(self):
        p = self.ouvrir()
        recu = e.Reglage("De Lucas", (1,) * 10)
        self.coller(f"tiens : {e.coder(CASQUE, recu).lower()} dis moi")
        self.assertEqual((self.rangee(p.presets)[1], self.garde().miens[CASQUE], p.recu.entree.get()), (["De Lucas"], [recu], ""))
        self.assertEqual(self.mot(), "« De Lucas » est ajouté et choisi.")
        self.coller(e.coder(CASQUE, recu._replace(gains=(2,) * 10)))
        self.assertEqual((self.rangee(p.presets)[1], p.choix.trouver(CASQUE, "De Lucas")), (["De Lucas (reçu)"], recu))

    def test_un_code_de_micro_montre_le_micro(self):
        p = self.ouvrir()
        self.coller(e.coder(MICRO, e.Reglage("Voix de Lucas", e.PLAT, 3, 100)))
        self.assertEqual((p.ecran, self.rangee(p.presets)[1], p.volume.valeur, "Voix de Lucas" in self.mot()), (MICRO, ["Voix de Lucas"], 3, True))

    def test_refuse(self):
        self.ouvrir()
        for texte, dit in (("  ", "Colle d'abord un code."), ("salut", "incomplet ou abîmé"), (e.coder(CASQUE, e.preset(CASQUE, "Doux"))[:-1], "incomplet ou abîmé")):
            self.coller(texte)
            self.assertIn(dit, self.mot())
        self.assertEqual(self.p.recu.entree.get()[:5], "VIGIE")  # à corriger, pas à recoller
        self.assertIsNone(self.p.envoi)


class TestEnJeu(Base):
    def lu(self):
        return (self.ou / apo.A_MOI).read_text("utf-8")

    def test_ce_qui_se_regle_est_ce_qui_s_entend(self):
        """Puis, en quittant l'écran, le réglage du moment revient."""
        p = self.ouvrir(moteur=True)
        self.cliquer(p.moteur.bouton)
        attendu = {x: apo.texte(p.choix, x, p.correction) for x in (True, False)}
        self.assertEqual(self.lu(), attendu[False])
        self.cliquer(p.moments, "en jeu")
        self.garde()
        self.assertEqual((self.lu(), self.rangee(p.presets)[1]), (attendu[True], ["Pas et tirs"]))
        self.cliquer(p.presets, "Voix des potes")
        self.assertEqual([self.garde().jeu.nom, self.garde().reste.nom], ["Voix des potes", "Musique"])
        p.liberer()
        self.assertEqual(self.lu(), attendu[False])

    def test_ouverte_pendant_une_partie(self):
        p = self.ouvrir(en_jeu=True)
        self.assertEqual((self.rangee(p.moments)[1], self.rangee(p.presets)[1]), (["en jeu"], ["Pas et tirs"]))
        p.jeu_change(False)
        self.assertEqual(self.rangee(p.presets)[1], ["Musique"])

    def test_toujours_le_meme(self):
        """Décoché, ce qui s'entend reste."""
        p = self.ouvrir(en_jeu=True)
        self.cliquer(p.auto)
        self.assertEqual((p.quand.winfo_manager(), self.rangee(p.presets)[1], self.garde().auto), ("", ["Pas et tirs"], False))
        p.jeu_change(True)
        p.jeu_change(False)
        self.assertEqual(self.rangee(p.presets)[1], ["Pas et tirs"])
        self.cliquer(p.auto)
        self.assertEqual((p.quand.winfo_manager(), self.garde().auto), ("pack", True))

    def test_cachee_elle_ne_suit_plus(self):
        p = self.ouvrir()
        p.liberer()
        p.jeu_change(True)
        self.assertFalse(p.en_jeu)
        self.assertEqual((p.connus, p.curseurs.photo), ({}, None))
        self.app.surveillance.en_jeu = True
        p.montrer()
        self.racine.update()
        self.assertEqual((self.rangee(p.presets)[1], p.curseurs.photo is None), (["Pas et tirs"], False))


class TestCasque(Base):
    def test_defauts(self):
        p = self.ouvrir()
        self.assertEqual(p.correction, e.casques()["Logitech G PRO X LIGHTSPEED"])
        self.cliquer(p.defauts)
        self.assertEqual((p.correction, p.defauts.coche, self.garde().corriger), (e.PLAT, False, False))

    def test_casque_inconnu(self):
        self.presents[CASQUE] = [CASQUE_DEUX]
        p = self.ouvrir()
        self.assertEqual((p.modele["text"], p.defauts.coche, p.correction), ("Dis-moi lequel c'est", False, e.PLAT))
        self.cliquer(p.defauts)
        self.assertEqual(p.modeles.winfo_manager(), "pack")
        p.cherche.mettre("hyperx cloud alpha")
        p._chercher()
        self.cliquer(p.trouves, "HyperX Cloud Alpha")
        self.assertEqual((p.modeles.winfo_manager(), p.modele["text"], p.defauts.coche, self.garde().modele), ("", "HyperX Cloud Alpha", True, "HyperX Cloud Alpha"))
        self.assertEqual(p.correction, e.casques()["HyperX Cloud Alpha"])

    def test_pas_dans_la_liste(self):
        p = self.ouvrir()
        p._montrer_modeles()
        self.assertEqual(self.rangee(p.trouves)[0], [])
        p.cherche.mettre("zzz")
        p._chercher()
        self.cliquer(self.dedans(p.trouves, Bouton)[0])
        self.assertEqual((p.choix.modele, p.correction, p.defauts.coche), ("", e.PLAT, False))
        p.liberer()
        p.montrer()
        self.assertEqual(p.choix.modele, "")  # plus la peine de le deviner

    def test_un_autre_appareil(self):
        p = self.ouvrir(moteur=True)
        self.cliquer(p.moteur.bouton)
        self.assertEqual(self.moteur()[1], ["Désactiver"])
        self.cliquer(p.autre)
        self.assertEqual(self.rangee(p.appareils), ([CASQUE_UN.nom, CASQUE_DEUX.nom], [CASQUE_UN.nom]))
        self.cliquer(p.appareils, CASQUE_DEUX.nom)
        self.assertEqual((p.champ.detail["text"], p.appareils.winfo_manager(), p.modele["text"]), ("Haut-parleurs · Musique", "", "Dis-moi lequel c'est"))
        self.garde()
        lu = (self.ou / apo.A_MOI).read_text("utf-8")
        self.assertEqual((DEUX in lu, UN in lu), (True, False))

    def test_reprendre_le_meme_garde_le_modele(self):
        p = self.ouvrir()
        p._choisir_modele("HyperX Cloud Alpha")
        self.cliquer(p.autre)
        self.cliquer(p.appareils, CASQUE_UN.nom)
        self.assertEqual(p.choix.modele, "HyperX Cloud Alpha")

    def test_celui_qui_est_regle_est_debranche(self):
        """Vigie ne prétend pas régler celui qui le remplace."""
        p = self.ouvrir(moteur=True)
        self.cliquer(p.moteur.bouton)
        p.liberer()
        self.presents[CASQUE] = [CASQUE_DEUX]
        p.montrer()
        self.assertEqual((p.champ.detail["text"].split(" ·")[0], self.moteur()[1]), ("Haut-parleurs", ["Utiliser ces réglages"]))
        p.liberer()
        self.presents[CASQUE] = [CASQUE_DEUX, CASQUE_UN]
        p.montrer()
        self.assertEqual((p.champ.detail["text"].split(" ·")[0], self.moteur()[1]), (CASQUE_UN.nom, ["Désactiver"]))


class TestEcouter(Base):
    def test_demo(self):
        p = self.ouvrir()
        self.cliquer(p.entendre)
        d = self.demo.tous[0]
        self.assertEqual((d.a, d.vivant, p.entendre["text"], p.occupee), ((0, e.filtres(p.correction, p.reglage.gains)), True, "Arrêter", True))
        self.cliquer(p.presets, "Neutre")
        self.assertEqual(d.regles[-1], e.filtres(p.correction))
        self.cliquer(p.entendre)
        self.assertEqual((d.vivant, p.entendre["text"], p.occupee, self.note()), (False, "Écouter la démo", False, ""))

    def test_demo_avec_le_moteur(self):
        """C'est lui qui applique le réglage : ne pas l'appliquer deux fois."""
        p = self.ouvrir(moteur=True)
        self.cliquer(p.entendre)
        self.assertTrue(self.demo.tous[0].a[1])
        self.cliquer(p.moteur.bouton)
        self.assertEqual(self.demo.tous[0].regles[-1], [])
        self.cliquer(p.moteur.lien)
        self.assertEqual(self.demo.tous[0].regles[-1], e.filtres(p.correction, p.reglage.gains))

    def test_quitter_l_ecran_arrete_tout(self):
        p = self.ouvrir()
        self.cliquer(p.entendre)
        p.aller(MICRO)
        self.cliquer(p.entendre)
        p.liberer()
        self.assertEqual((self.demo.tous[0].vivant, self.essai.tous[0].vivant, p.ecoute), (False, False, None))

    def test_debranche_en_route(self):
        p = self.ouvrir()
        self.cliquer(p.entendre)
        self.demo.tous[0].rate, self.demo.tous[0].vivant = True, False
        self.attendre(lambda: not p.ecoute)
        self.assertIn("n'arrive pas à jouer", self.note())

    def test_micro(self):
        p = self.ouvrir()
        p.aller(MICRO)
        p.choisir("Micro trop faible")
        self.cliquer(p.entendre)
        x = self.essai.tous[0]
        self.assertEqual((x.a, p.entendre["text"]), ((0, 0, e.filtres_micro(p.reglage), 10), "Parle… 5"))
        x.etape = son.REJOUE
        self.attendre(lambda: p.entendre["text"].startswith("Voilà"))
        x.vivant = False
        self.attendre(lambda: not p.ecoute)
        self.assertEqual((p.entendre["text"], self.note()), ("M'écouter 5 secondes", "Bon volume : ni trop fort, ni trop faible. Rien n'a été gardé."))

    def test_micro_bloque(self):
        p = self.ouvrir()
        p.aller(MICRO)
        self.cliquer(p.entendre)
        self.essai.tous[0].rate, self.essai.tous[0].vivant = True, False
        self.attendre(lambda: not p.ecoute)
        self.assertIn("Confidentialité", self.note())

    def test_verdicts(self):
        for mesure, dit in (((-120, 0), "Silence complet"), ((-60, 0), "à peine"), ((-50, 0.2), "sature"), ((-20, 0), "Bon volume")):
            self.assertIn(dit, PageSon._juger(*mesure)[0])


class TestMoteur(Base):
    def installer(self, fichier="x.exe", raison="", poses=(UN, TROIS)):
        """Ce que fait l'installateur officiel, dans un dossier d'essai."""
        self.appels = []

        def telecharger(suivre):
            self.appels.append(self.p.travail)
            suivre("1.4.2", 5, 10)
            self.appels.append(self.p.avance)
            return fichier

        def lancer(*_):
            self.appels.append(self.p.travail)
            if not raison:
                self.ou.mkdir(exist_ok=True)
                (self.ou / apo.PRINCIPAL).write_text("Preamp: -6 dB\nInclude: example.txt\n")
                self.poses = set(poses)
            return raison

        mock.patch.object(maj, "prendre_le_moteur", telecharger).start()
        mock.patch.multiple(apo, installer=lancer, brancher=lancer).start()
        self.cliquer(self.p.moteur.bouton)
        self.attendre(lambda: not self.p.travail and self.p.moteur.poses[2] == "")

    def test_installer(self):
        p = self.ouvrir()
        self.assertEqual((self.moteur()[1], p.moteur.titre["text"].endswith("Equalizer APO")), (["L'installer", "Sans l'installer"], True))
        self.installer()
        self.assertEqual(self.appels, [page_son.TELECHARGE, 50, page_son.INSTALLE])
        self.assertEqual((self.moteur()[1], apo.en_marche(self.ou)), (["Désactiver"], True))
        self.assertEqual(p.choix.appareils, {CASQUE: UN, MICRO: TROIS})
        self.assertEqual((self.ou / apo.A_MOI).read_text("utf-8"), apo.texte(p.choix, False, p.correction))
        self.cliquer(p.moteur.lien)
        self.assertEqual((self.moteur()[1], sorted(x.name for x in self.ou.iterdir())), (["Utiliser ces réglages"], [apo.PRINCIPAL]))

    def test_casque_oublie_dans_sa_fenetre(self):
        p = self.ouvrir()
        self.installer(poses=())
        self.assertEqual(self.moteur(), ("Equalizer APO n'est pas encore activé sur ce casque", ["L'activer"]))
        self.assertIn(f"« {CASQUE_UN.nom} » sous « Périphériques de lecture »", p.moteur.detail["text"].replace("\xa0", " "))
        self.installer()
        self.assertEqual((self.appels, self.moteur()[1]), ([page_son.INSTALLE], ["Désactiver"]))

    def test_rates(self):
        p = self.ouvrir()
        for x, dit in (({"fichier": ""}, "téléchargement a échoué"), ({"raison": droits.REFUSE}, "pas donné ton accord"), ({"raison": droits.ECHEC}, "antivirus")):
            self.installer(**x)
            self.assertEqual((dit in p.moteur.detail["text"], self.moteur()[1]), (True, ["Réessayer", "Sans l'installer"]), p.moteur.detail["text"])
            self.assertFalse(self.ou.exists())
        mock.patch.object(maj, "prendre_le_moteur", side_effect=RuntimeError).start()
        self.cliquer(p.moteur.bouton)
        self.attendre(lambda: not p.travail and p.moteur.poses[2] == "")
        self.assertEqual((self.app.surveillance.journal.erreur.call_count, p.occupee), (1, False))

    def test_finie_pendant_qu_un_autre_ecran_se_montre(self):
        """Un jeu a commencé entre-temps : c'est son réglage qui s'entend."""
        p = self.ouvrir()
        fini = threading.Event()
        mock.patch.object(maj, "prendre_le_moteur", lambda _: fini.wait(5) and "x.exe").start()
        mock.patch.object(apo, "installer", lambda *_: self.ou.mkdir() or "").start()
        self.poses = {UN, TROIS}
        self.cliquer(p.moteur.bouton)
        p.liberer()
        self.assertTrue(p.occupee)
        self.app.surveillance.en_jeu = True
        fini.set()
        self.attendre(lambda: apo.dossier() and apo.en_marche(self.ou) and (self.ou / apo.A_MOI).exists())
        self.assertEqual((self.ou / apo.A_MOI).read_text("utf-8"), apo.texte(p.choix, True, p.correction))

    def test_un_echec_ne_reste_pas_affiche(self):
        p = self.ouvrir()
        self.installer(fichier="")
        p.liberer()
        p.montrer()
        self.assertEqual(self.moteur()[1], ["L'installer", "Sans l'installer"])

    def test_consignes(self):
        """Ce qu'il faut cocher dans la fenêtre de l'installateur, avec les noms de ce PC."""
        p = self.ouvrir()
        p.travail = page_son.INSTALLE
        p.moteur.montrer()
        dit = p.moteur.detail["text"].replace("\xa0", " ")
        self.assertIn(f"coche « {CASQUE_UN.nom} » sous « Périphériques de lecture », et « {MICRO_UN.nom} » sous « Périphériques de capture ». Ensuite, OK à chaque fenêtre, puis Finish.", dit)
        p.etat, p.choix.appareils = page_son.A_POSER, {CASQUE: DEUX}
        p.moteur.montrer()
        dit = p.moteur.detail["text"].replace("\xa0", " ")
        self.assertTrue(dit.startswith(f"Coche « {CASQUE_DEUX.nom} » sous « Périphériques de lecture ». Ensuite, OK à chaque fenêtre. Le son"), dit)

    def test_pas_deux_fois(self):
        p = self.ouvrir()
        p.travail = page_son.TELECHARGE
        p.agir_sur_le_moteur()
        self.assertEqual((p.occupee, p.travail), (True, page_son.TELECHARGE))

    def test_sans_l_installer(self):
        p = self.ouvrir()
        self.cliquer(p.moteur.lien)
        self.assertIn("À recopier dans le logiciel de ton casque", self.moteur()[0])
        self.cliquer(p.presets, "Basses")
        self.assertTrue(p.moteur.detail["text"].replace("\xa0", " ").startswith("31 : +6 · 62 : +5 · 125 : +3 · 250 : +0,5 · 500 : 0"))
        self.cliquer(p.moteur.lien)
        self.assertEqual(self.moteur()[1], ["L'installer", "Sans l'installer"])

    def test_le_volume_baisse_est_dit(self):
        p = self.ouvrir(moteur=True)
        self.cliquer(p.moteur.bouton)
        self.cliquer(p.presets, "Basses")
        self.assertRegex(p.moteur.detail["text"].replace("\xa0", " "), r"baissé de \d+ dB")
        self.cliquer(p.defauts)
        self.cliquer(p.presets, "Neutre")
        self.assertNotIn("baissé", p.moteur.detail["text"])

    def test_dossier_protege(self):
        """Un antivirus empêche d'écrire : le dire, sans planter."""
        p = self.ouvrir(moteur=True)
        with mock.patch.object(apo, "prendre", side_effect=PermissionError):
            self.cliquer(p.moteur.bouton)
        self.assertEqual((self.moteur()[1], "antivirus" in p.moteur.detail["text"]), (["Utiliser ces réglages"], True))
        with mock.patch.object(e.Choix, "garder", side_effect=PermissionError):
            self.cliquer(p.presets, "Basses")
            self.attendre(lambda: not p.envoi)
        self.assertIn("pas pu être enregistré", self.note())


class TestGestes(Base):
    def test_souris(self):
        c = self.ouvrir().curseurs
        x = lambda i: round((i + 0.5) * c._large)
        haut = c.px(20)
        c.event_generate("<Button-1>", x=x(4), y=haut + 2)
        c.event_generate("<ButtonRelease-1>", x=x(4), y=haut + 2)
        self.assertEqual((c.gains[4], self.p.reglage.gains[4]), (12, 12))
        avant = c.gains[2]
        c.event_generate("<Button-1>", x=x(2), y=round(haut + c._y(avant)) + 5)  # par le bord du rond : il ne saute pas
        self.assertEqual(c.gains[2], avant)
        c.event_generate("<B1-Motion>", x=x(9), y=haut + 900)  # en débordant : toujours le même curseur
        c.event_generate("<ButtonRelease-1>", x=x(9), y=haut + 900)
        self.assertEqual((c.gains[2], c.gains[9]), (-12, e.preset(CASQUE, "Musique").gains[9]))
        c.event_generate("<Motion>", x=x(9), y=haut)
        c._changer(2, 0)
        self.assertEqual((c.vise, c.gains[2]), (9, 0))
        c.event_generate("<Leave>")
        self.assertIsNone(c.vise)

    def test_clavier(self):
        c = self.ouvrir().curseurs
        c.choisi = 9
        self.touche(c, "<Right>")
        self.assertEqual(c.choisi, 0)
        self.touche(c, "<Up>")
        self.assertEqual(c.gains[0], 3.5)
        self.touche(c, "<Next>")
        self.assertEqual(c.gains[0], 0.5)

    def test_volume_du_micro(self):
        p = self.ouvrir()
        p.aller(MICRO)
        self.racine.update()
        for x, attendu in ((10, -12), (210, 20), (10 + 200 * 12 / 32, 0), (-50, -12), (900, 20)):
            p.volume.event_generate("<Button-1>", x=round(x), y=12)
            self.assertEqual((p.volume.valeur, p.reglage.volume), (attendu, attendu))

    def test_cases_a_cocher(self):
        p = self.ouvrir()
        self.touche(p.auto, "<space>")
        self.assertFalse(p.choix.auto)
        for x in (p.auto.case, p.auto.texte):
            avant = p.choix.auto
            self.cliquer(x)
            self.assertNotEqual(p.choix.auto, avant)

    def test_rien_ne_depasse(self):
        """Dans la plus petite fenêtre que Vigie accepte."""
        self.racine.geometry("754x660+-9000+0")
        p = self.ouvrir()
        for i in range(6):
            p.choix.ajouter(CASQUE, e.Reglage(f"Un réglage assez long {i}", e.PLAT))
        p.choisir("Un réglage assez long 5")
        p.moteur._cliquer()
        for ecran in (CASQUE, MICRO):
            p.aller(ecran)
            self.racine.update()
            large = p.zone.contenu.winfo_width()
            for x in (p.presets, p.curseurs, p.du_casque, p.du_micro, p.code, p.recu, p.note):
                if x.winfo_ismapped():
                    self.assertLessEqual(x.winfo_rootx() + x.winfo_width(), p.zone.contenu.winfo_rootx() + large, x)
            for flot in (x for x in self.dedans(p, Flot) if x.winfo_ismapped()):
                for b in self.dedans(flot, Bouton):
                    self.assertLessEqual(b.winfo_x() + b.winfo_width(), flot.winfo_width(), b["text"])
                    self.assertLessEqual(b.winfo_y() + b.winfo_height(), flot.winfo_height(), b["text"])
            self.assertLessEqual(p.moteur.winfo_y() + p.moteur.winfo_height(), p.winfo_height())


if __name__ == "__main__":
    import unittest

    unittest.main()
