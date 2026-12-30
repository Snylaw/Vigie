import queue
import tempfile
import types
import unittest
from unittest import mock

import controle
import corrections
import droits
import optimiser
import wifi
from moteur import LOCAL, Incident, Journal, Mesure, Surveillance
from optimiser import A_VOIR, DEJA, ETEINT, NEUTRE, PAR_VIGIE, SOURIS_WINDOWS, agir, conclure
from priorites import AUTO, COUPE, TOUJOURS, Priorites
from wifi import FLUX, FOND, Carte


class FausseCarte(Carte):
    """Une carte dont les réglages sont dans un dictionnaire."""

    def __init__(self, refuse=False):
        super().__init__()
        self.etat, self.refuse, self.ouvertures = {FOND: True, FLUX: False}, refuse, 0

    def _ouvrir(self):
        self._poignee, self.ouvertures = 1, self.ouvertures + 1
        return True

    def fermer(self):
        self._poignee, self.applique = None, False

    def lire(self, reglage):
        return self.etat.get(reglage)

    def _mettre(self, reglage, oui):
        if self.refuse:
            return False
        self.etat[reglage] = oui
        return True


class TestCarte(unittest.TestCase):
    def test_rien_ne_change_sans_accord(self):
        c = FausseCarte()
        c.tenir()
        self.assertEqual((c.etat, c.applique, c.accepte), ({FOND: True, FLUX: False}, False, None))

    def test_activer_puis_annuler(self):
        c = FausseCarte()
        c.stable = True
        c.tenir()
        self.assertEqual((c.etat, c.accepte), ({FOND: False, FLUX: True}, True))
        c.etat[FOND] = True  # une veille a tout oublié
        c.tenir()
        self.assertFalse(c.etat[FOND])
        c.stable = False
        c.tenir()
        self.assertEqual(c.etat, {FOND: True, FLUX: False})

    def test_carte_rebranchee(self):
        c = FausseCarte()
        c.stable = True
        c.tenir()
        c.etat = {}
        c.tenir()
        self.assertFalse(c.applique)
        c.etat = {FOND: True, FLUX: False}
        c.tenir()
        self.assertEqual((c.etat[FOND], c.ouvertures), (False, 2))

    def test_suit_la_carte_utilisee(self):
        c = FausseCarte()
        c.tenir(b"une")
        c._identifiant = b"une"
        c.tenir(b"une")
        self.assertEqual(c.ouvertures, 1)
        for _ in range(3):  # rouvert une fois, même si Windows ne connaît pas cette carte
            c.tenir(b"autre")
        self.assertEqual((c._voulue, c.ouvertures), (b"autre", 2))

    def test_recherche_pendant_un_incident(self):
        c = Carte()
        c.recherches.append(85)  # une petite, sans effet
        c.completes.append(100)
        self.assertEqual([c.cherchait(*x) for x in ((96, 99), (90, 95), (80, 94), (102, 110))], [100, 100, None, None])

    def test_messages_de_windows(self):
        c = Carte()
        for code in (7, 8, 26, 4):
            c._recevoir((8, code), None)
        self.assertEqual((len(c.recherches), len(c.completes)), (2, 1))


def tuile(vue, cle):
    return next(x for x in vue.reglages if x.cle == cle)


def mot(reglage):
    """Ce que dit la tuile."""
    return reglage.positions[reglage.rang].mot


def aide(reglage):
    return reglage.positions[reglage.rang].aide


def point(titre, lien="", *cles, gain=0, etat=A_VOIR, tout=True):
    return controle.Point(gain, optimiser.Ligne(etat, titre, "", "Corriger" if lien else "", lien), cles, tout)


class TestCorriger(unittest.TestCase):
    """Ce que chaque bouton demande, et ce que la page en dit."""

    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.s = types.SimpleNamespace(journal=Journal(dossier.name), priorites=types.SimpleNamespace(actif=False), energie=types.SimpleNamespace(choix=""))

    def bilan(self, points, **options):
        clics = dict.fromkeys(("priorite", "energie", "fenetre", "modejeu"), PAR_VIGIE)
        return conclure("Câble", FausseCarte(), (0, 0, 0), False, [], {**clics, **options.pop("clics", {})}, controle.Bilan(points, {}, []), 60, **{"puissance": (AUTO, ""), **options})

    def test_les_plus_utiles_d_abord(self):
        """Ce que Vigie corrige elle-même, puis ce que tu fais à la main, puis ce qui n'est qu'à essayer."""
        points = [point("à essayer", "faire:x", etat=NEUTRE), point("à la main"), point("étapes du BIOS", "faire:bios\tbar"), point("petit", "faire:x", gain=2), point("gros", "faire:x")]
        r = self.bilan(points)
        self.assertEqual([x.ligne.titre for x in r.lignes.problemes], ["gros", "petit", "à la main", "étapes du BIOS", "à essayer"])
        self.assertEqual(r.titre, "5 choses à corriger")
        self.assertEqual(self.bilan(points[:1]).titre, "1 chose à corriger")

    def test_titre_quand_rien_n_est_a_corriger(self):
        self.assertEqual(self.bilan([]).titre, "Ton PC est bien réglé")
        self.assertEqual(self.bilan([], clics={"modejeu": ETEINT}).titre, "1 réglage conseillé à activer")
        self.assertEqual(self.bilan([], clics={"modejeu": ETEINT}, puissance=(COUPE, "")).titre, "2 réglages conseillés à activer")
        # Ceux qui retirent quelque chose (vidéo, transparence) ne sont pas réclamés.
        self.assertEqual(self.bilan([], clics={"enregistrement": ETEINT, "transparence": ETEINT}).titre, "Ton PC est bien réglé")

    def test_attend_un_redemarrage(self):
        """Ce qui est fait mais pas encore visible n'est pas redemandé."""
        points = [point("Horloge lente", "faire:corriger\thorloge", "horloge"), point("Bridé", "faire:corriger\tcache reception", "cache", "reception")]
        r = self.bilan(points, faites=["horloge", "position"], attente={"horloge"}, corrigees=optimiser._corriges(["horloge", "position"], {"horloge"}))
        self.assertEqual([x.ligne.titre for x in r.lignes.problemes], ["Bridé"])
        self.assertTrue(r.lignes.redemarrer)
        horloge = r.lignes.reglages[-1]
        self.assertEqual((horloge.nom, mot(horloge), "Redémarre" in aide(horloge)), ("Horloge rapide de Windows", "Activé", True))
        (images,) = optimiser._corriges(["images"])
        self.assertEqual((images.nom, mot(images), "Vigie les compte" in aide(images), "Redémarre" in aide(images)), ("Compter les images par seconde", "Activé", True, False))
        self.assertIn("accord. Redémarre ton PC", aide(*optimiser._corriges(["images"], {"images"})))
        # La localisation, corrigée elle aussi, a déjà la sienne : pas de seconde tuile.
        self.assertEqual([x.cle for x in r.lignes.reglages if "position" in x.cle], ["position"])
        self.assertFalse(self.bilan(points).lignes.redemarrer)
        self.assertEqual(self.bilan(points, attente={"cache"}).titre, "2 choses à corriger")  # l'autre moitié reste à faire

    def test_tuiles_de_ce_qui_est_corrige(self):
        """Ce qui a été corrigé d'un même clic se remet d'un même clic."""
        voir = lambda *cles: [(x.nom, x.positions[0].lien, x.positions[1].lien) for x in optimiser._corriges(cles)]
        self.assertEqual(voir("gsync"), [("G-Sync", "faire:annuler\tgsync", "faire:corriger\tgsync")])
        self.assertEqual(voir("gsync_commun", "trim", "gsync"), [("G-Sync", "faire:annuler\tgsync gsync_commun", "faire:corriger\tgsync gsync_commun"), ("Entretien des SSD", "faire:annuler\ttrim", "faire:corriger\ttrim")])
        self.assertEqual(voir("cache", "reception"), [("Windows débridé", "faire:annuler\treception cache", "faire:corriger\treception cache")])
        self.assertEqual({nom for x in corrections.CORRECTIONS if x != "position" for nom, *_ in voir(x)} & {""}, set())
        ecran, jeu = optimiser._ecran_accelere(r"\\.\DISPLAY1", 60), optimiser._jeu_adapte("Partie", "taille")
        self.assertEqual((ecran.positions[0].lien, "60 images par seconde" in aide(ecran)), ("faire:ecran\t\\\\.\\DISPLAY1 avant", True))
        self.assertEqual([jeu.positions[i].lien for i in (0, 1)], ["faire:remettre\ttaille\tPartie", "faire:taille\tPartie"])
        self.assertTrue(jeu.nom.startswith("Partie "))

    def test_images_comprises_dans_l_acces_complet(self):
        """Gardé, il se retire en entier dans son écran : pas une deuxième tuile pour un bout de lui."""
        for garde, tuiles in ((False, ["images", "horloge"]), (True, ["horloge"])):
            with mock.patch.object(optimiser.acces, "garde", lambda: garde):
                self.assertEqual([x.cle for x in optimiser._corriges(["images", "horloge"])], tuiles)

    def test_retirer_l_accord_de_compter(self):
        """Rien à redémarrer : Vigie cesse de compter aussitôt."""
        with mock.patch.object(corrections, "annuler", lambda cles, journal: (cles, "")), mock.patch.object(corrections, "corriger", lambda cles, journal: (cles, "")):
            for bientot in (False, True):
                with mock.patch.object(droits, "bientot", lambda: bientot):
                    reussi, phrase, *suites = agir("corriger\timages", self.s)
                    self.assertEqual((reussi, "Redémarre" in phrase, len(suites)), (True, bientot, 1 + bientot))
            with mock.patch.object(droits, "bientot", lambda: False):
                self.assertEqual(agir("annuler\timages", self.s), (True, "Annulé : c'est revenu comme avant."))

    def test_corriger_et_annuler(self):
        for quoi, faites, raison, attendu, dit in (
            ("corriger", ["horloge"], "", True, "Redémarre ton PC pour que ça compte"),
            ("corriger", [], droits.REFUSE, False, "Sans ton accord"),
            ("corriger", [], droits.ECHEC, False, "Réessaie après un redémarrage"),
            ("annuler", ["horloge"], "", True, "après un redémarrage"),
            ("annuler", [], droits.REFUSE, False, "Sans ton accord"),
        ):
            with mock.patch.object(corrections, quoi, lambda cles, journal: (faites, raison)):
                reussi, phrase, *suites = agir(f"{quoi}\thorloge", self.s)
            self.assertEqual((reussi, dit in phrase), (attendu, True), phrase)
            if quoi == "corriger" and attendu:
                (neuve, redemarrer) = suites
                self.assertEqual((neuve.nom, neuve.rang, redemarrer), ("Horloge rapide de Windows", 1, optimiser.A_REDEMARRER))
            else:
                self.assertEqual(suites, [optimiser.A_REDEMARRER] * attendu)
        with mock.patch.object(corrections, "corriger", lambda cles, journal: (cles, "")):
            _, phrase, *suites = agir("corriger\teconomie", self.s)  # compte tout de suite
            self.assertEqual((phrase, [x.nom for x in suites]), ("C'est fait.", ["PC sans économie d'énergie"]))
        with mock.patch.object(corrections, "corriger", lambda *_: (["wifi_eco"], droits.ECHEC)):
            _, phrase, bouton = agir("corriger\twifi_eco planification", self.s)
            self.assertEqual((bouton, "pas tout accepté" in phrase, "rien n'a changé" in phrase), (("Ouvrir le réglage", "ms-settings:display-advancedgraphics"), True, False))  # celui qui a échoué

    def corriger(self, refusees=(), raison=""):
        """Remplace le vrai travail ; retient ce qui est demandé à Windows, en combien de fois."""
        self.demandees = []

        def corriger(cles, journal, en_plus=()):
            self.demandees.append((cles, en_plus))
            return [x for x in (*cles, *en_plus) if x not in refusees], raison

        return mock.patch.object(corrections, "corriger", corriger)

    def test_tout_corriger(self):
        """Un seul accord de Windows pour tout ce qui en a besoin, et le reste à la suite."""
        demande = "tout\t" + "\n".join(["corriger\teconomie", "corriger\tcache reception", "arreter\tPC Run\tMon Son", "arreter\tRun\tSteam", "taille\tPartie\tAutre", "navigateur\tGoogle Chrome"])
        depart = ("depart", "Run\tMon Son\tnon")
        appels = []
        with self.corriger(), mock.patch.object(optimiser.lancements, "regler", lambda d: appels.append(d) or (True, "")), mock.patch.object(optimiser.optimiser_jeux, "adapter", lambda *a: appels.append(a[:2]) or (True, "")), mock.patch("navigateurs.rendre_la_carte", lambda nom: appels.append(nom) or (True, "")):
            self.assertEqual(agir(demande, self.s), (True, "C'est fait. Vigie revérifie…", optimiser.RELIRE))
        self.assertEqual(self.demandees, [(["economie", "cache", "reception"], (depart,))])
        self.assertEqual(appels, ["arreter\tRun\tSteam", ("taille", ["Partie", "Autre"]), "Google Chrome"])

    def test_tout_corriger_dit_ce_qui_a_ete_refuse(self):
        depart = ("depart", "Run\tMon Son\tnon")
        demande = "tout\tcorriger\teconomie\ncorriger\tcache\narreter\tPC Run\tMon Son\ntaille\tPartie"
        with self.corriger({"cache", depart}, droits.REFUSE), mock.patch.object(optimiser.optimiser_jeux, "adapter", lambda *_: (False, "Ferme d'abord Partie.")):
            reussi, phrase, suite = agir(demande, self.s)
        self.assertEqual((reussi, suite), (False, optimiser.RELIRE))
        self.assertEqual(phrase, "Sans ton accord, Windows a laissé tel quel : Mémoire normale de Windows, Mon Son. Ferme d'abord Partie.")
        with self.corriger({"cache"}, droits.ECHEC):
            self.assertEqual(agir("tout\tcorriger\tcache", self.s)[:2], (False, "Windows a refusé : Mémoire normale de Windows."))
        with self.corriger(), mock.patch.object(optimiser.lancements, "regler", lambda d: (True, "")):  # rien qui demande l'accord de Windows
            self.assertTrue(agir("tout\tarreter\tRun\tSteam", self.s)[0])
        self.assertEqual(self.demandees, [])

    def test_ecran(self):
        """D'abord un essai, qui revient tout seul si personne ne confirme."""
        ecran, faits = r"\\.\DISPLAY1", []
        noter = lambda nom, retour: lambda *a: faits.append((nom, *a[:2])) or retour
        oui = {x: noter(x, True) for x in ("essayer_rythme", "garder_rythme", "rendre_rythme", "annuler_rythme")}
        with mock.patch.multiple(corrections, **oui, ecrans_regles=lambda _: {ecran: 60}):
            reussi, _, (texte, lien, secondes, sinon) = agir(f"ecran\t{ecran} 144", self.s)
            self.assertEqual((reussi, texte, lien, secondes, sinon), (None, "Garder", f"faire:ecran\t{ecran} garder", corrections.GARDER_S, f"faire:ecran\t{ecran} rendre"))
            reussi, _, neuve = agir(lien.removeprefix("faire:"), self.s)
            self.assertEqual((reussi, neuve), (True, optimiser._ecran_accelere(ecran, 60)))
            self.assertFalse(agir(sinon.removeprefix("faire:"), self.s)[0])
            self.assertEqual(agir(f"ecran\t{ecran} avant", self.s)[::2], (True, optimiser.RELIRE))
        self.assertEqual([x[:2] for x in faits], [("essayer_rythme", ecran), ("garder_rythme", ecran), ("rendre_rythme", ecran), ("annuler_rythme", ecran)])
        with mock.patch.multiple(corrections, **{x: lambda *_: False for x in oui}):
            self.assertEqual([agir(f"ecran\t{ecran} {x}", self.s)[0] for x in ("144", "garder", "avant")], [False] * 3)

    def test_bios(self):
        with mock.patch.object(optimiser.materiel, "carte_mere", lambda: controle.materiel.CarteMere("ASRock", "B450", None)):
            reussi, phrase, bouton = agir("bios\tbar", self.s)
        self.assertEqual((reussi, bouton), (None, ("Redémarrer dans le BIOS", "faire:bios\toui")))
        self.assertIn("C.A.M.", phrase)
        for reponse, attendu, dit in (((True, ""), True, "redémarre"), ((False, droits.REFUSE), False, "Sans ton accord"), ((False, droits.ECHEC), False, "appuie plusieurs fois")):
            with mock.patch.object(corrections, "redemarrer_dans_le_bios", lambda: reponse):
                reussi, phrase = agir("bios\toui", self.s)
            self.assertEqual((reussi, dit in phrase), (attendu, True), phrase)

    def test_jeux(self):
        """Chaque bouton arrive au bon endroit, et ce qui a marché devient une tuile qui l'annule."""
        appels = []
        faux = lambda nom, *retour: lambda *a, **k: appels.append((nom, *a[:-1], k)) or retour
        with mock.patch.multiple(optimiser.optimiser_jeux, regler=faux("regler", True, "Fait."), adapter=faux("adapter", True, "Fait.")):
            self.assertEqual(agir("jeu\tPartie\tequilibre", self.s), (True, "Fait."))
            _, _, une, deux = agir("taille\tPartie\tAutre", self.s)
            self.assertEqual([x.positions[0].lien for x in (une, deux)], ["faire:remettre\ttaille\tPartie", "faire:remettre\ttaille\tAutre"])
            self.assertEqual(agir(une.positions[0].lien.removeprefix("faire:"), self.s), (True, "Fait."))
        self.assertEqual(appels, [("regler", "Partie", "equilibre", {}), ("adapter", "taille", ["Partie", "Autre"], {}), ("adapter", "taille", ["Partie"], {"annuler": True})])
        with mock.patch.object(optimiser.optimiser_jeux, "adapter", lambda *_: (False, "Ferme d'abord Partie.")):
            self.assertEqual(agir("taille\tPartie", self.s), (False, "Ferme d'abord Partie."))  # pas de tuile pour ce qui n'est pas fait

    def test_tes_jeux(self):
        jeux = optimiser.optimiser_jeux.Jeux([optimiser.Ligne(NEUTRE, "Partie")], ["Partie"], [], ["Roblox déjà léger"])
        r = self.bilan([], jeux=jeux)
        self.assertEqual((r.lignes.jeux, r.lignes.bons["Carte graphique"]), (jeux, ["Roblox déjà léger"]))

    def test_ailleurs(self):
        with mock.patch.object(optimiser.lancements, "regler", lambda d: d), mock.patch("navigateurs.rendre_la_carte", lambda nom: nom), mock.patch.object(corrections, "redemarrer", lambda oui: oui):
            self.assertEqual([agir(x, self.s) for x in ("arreter\tPC Run\tX", "navigateur\tGoogle Chrome", "redemarrer\t0", "redemarrer\t1")], ["arreter\tPC Run\tX", "Google Chrome", False, True])

    def test_connexion(self):
        cable = lambda *a: getattr(getattr(optimiser._cable(*a), "ligne", None), "titre", None)
        self.assertEqual([cable("Câble", 100), cable("Câble", 1000), cable("Câble", None), cable("Wi-Fi", 54)], ["Câble réseau bridé à 100 Mbit/s", None, None, None])
        r = self.bilan([], bande=optimiser._cable("Câble", 100))
        self.assertEqual((r.titre, r.lignes.problemes[0].tout), ("1 chose à corriger", False))

    def test_localisation(self):
        position = lambda liaison, active=True, par_vigie=False, version=22631: optimiser._position(liaison, active, [], 60, par_vigie, version)
        eteinte = position("Wi-Fi")
        self.assertEqual((mot(eteinte), eteinte.positions[1].lien), ("Coupé", "faire:corriger\tposition"))
        self.assertIsNone(position("Câble"))  # elle ne fait ramer que le Wi-Fi
        # Coupée par Vigie, elle sait la rendre. Coupée par quelqu'un d'autre : c'est la page de Windows.
        self.assertEqual([(mot(x), x.positions[0].lien) for x in (position("Câble", False, True), position("Wi-Fi", False))], [("Activé", "faire:annuler\tposition"), ("Activé", optimiser.PAGE_POSITION)])
        self.assertEqual(["un clic ouvre la page" in aide(position("Wi-Fi", False, x)) for x in (True, False)], [False, True])  # rien ne change ici : le dire avant
        # Depuis Windows 11 24H2, couper la localisation rendrait Vigie aveugle en Wi-Fi : une explication, sans bouton.
        garder = position("Wi-Fi", version=26100)
        self.assertEqual((garder.titre, garder.lien), ("Localisation de Windows : activée", ""))
        self.assertIsNone(position("Câble", version=26100))
        self.assertIn("ne dit plus à Vigie le nom", aide(position("Wi-Fi", False, True, 26100)))


class TestOptimiser(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.s = types.SimpleNamespace(veille=None, carte=FausseCarte(), journal=Journal(dossier.name), sorties=queue.Queue(), priorites=Priorites(()), energie=types.SimpleNamespace(choix="", lire=lambda: bytes(16), dire=lambda: ""))

    def test_ecran(self):
        c = FausseCarte()
        c.depuis = 0
        c.recherches.extend((10, 70))
        clics = {"priorite": ETEINT, "energie": ETEINT, "modejeu": DEJA}
        points = [controle.Point(2, optimiser.Ligne(NEUTRE, "petit")), controle.Point(0, optimiser.Ligne(A_VOIR, "gros"))]
        programmes = [optimiser.Ligne(None, "Programmes"), *[optimiser.Ligne(A_VOIR, x, "", "Fermer", f"faire:fermer\t{x}") for x in "ab"]]
        bilan = controle.Bilan(points, {"Matériel": ["32 Go de mémoire"], "Jeux": []}, [], programmes, "partie : ouvert en ce moment. ")
        r = conclure("Wi-Fi", c, SOURIS_WINDOWS, True, [(3600, "Google Chrome")], clics, bilan, 7200)
        vue = r.lignes
        self.assertEqual((r.titre, [x.ligne.titre for x in vue.problemes], vue.programmes), ("2 choses à corriger", ["gros", "petit"], programmes))
        with mock.patch.object(optimiser.sys, "getwindowsversion", lambda: types.SimpleNamespace(build=22631)):
            vue = conclure("Wi-Fi", c, SOURIS_WINDOWS, True, [(3600, "Google Chrome")], clics, bilan, 7200).lignes
        self.assertEqual([(x.cle, mot(x)) for x in vue.reglages], [(x, "Coupé") for x in ("priorite", "energie", "souris", "wifi", "position")])
        self.assertEqual(vue.bons, {"Matériel": ["32 Go de mémoire"], "Windows et programmes": ["Mode Jeu activé"]})  # sans les thèmes vides
        self.assertIn("Google Chrome, à ", aide(tuile(vue, "position")))
        self.assertIn("2 recherches depuis 2 h.", aide(tuile(vue, "wifi")))
        self.assertTrue(r.note.startswith("partie : ouvert en ce moment. "), r.note)

    def test_compte_des_points(self):
        """Chaque chose regardée compte une fois : à corriger, en tuile, ou déjà bonne."""
        r = conclure("Câble", FausseCarte(), (0, 0, 0), False, [], {"priorite": PAR_VIGIE, "modejeu": DEJA}, controle.Bilan([point("a")], {"Matériel": ["b", "c"]}, []), 60)
        self.assertTrue(r.note.startswith("7 points vérifiés"), r.note)  # a, b, c, Mode Jeu, et les tuiles priorité, souris, localisation

    def test_dit_ce_qui_a_ete_choisi(self):
        reglages, _ = optimiser._clics({"energie": PAR_VIGIE}, (AUTO, "Roblox n'en a pas besoin."))
        x = reglages["energie"]
        self.assertEqual((mot(x), [p.mot for p in x.positions], [p.allumee for p in x.positions]), ("Auto", ["Coupé", "Auto", "Toujours"], [False, True, True]))
        self.assertTrue(aide(x).startswith("Roblox n'en a pas besoin. Donne toute la puissance"))
        self.assertNotIn("Roblox", x.positions[2].aide)

    def test_puissance_au_choix(self):
        with mock.patch.object(optimiser.bascules, "bon", lambda x: True):
            for choix, nom, etat in ((TOUJOURS, "Toujours", PAR_VIGIE), (AUTO, "Auto", PAR_VIGIE), (COUPE, "Coupé", ETEINT)):
                reglages, _ = optimiser._clics({"energie": ETEINT}, (self.s.energie.choix, ""))
                lien = next(p.lien for p in reglages["energie"].positions if p.mot == nom)
                self.assertTrue(agir(lien.removeprefix("faire:"), self.s)[0])
                self.assertEqual((self.s.energie.choix, self.s.journal.reglages().get("energie", ""), optimiser.etat_des_clics(self.s)["energie"]), (choix, choix, etat))

    def test_tout_est_fait(self):
        """Rien à corriger, tout allumé : chaque tuile sait encore se couper."""
        c = FausseCarte()
        c.stable, c.accepte = True, True
        r = conclure("Câble", c, (0, 0, 0), False, [], {"priorite": PAR_VIGIE, "energie": PAR_VIGIE}, controle.Bilan([], {}, []), 60, puissance=(AUTO, ""))
        self.assertEqual(r.titre, "Ton PC est bien réglé")
        self.assertEqual([x.positions[0].lien for x in r.lignes.reglages], ["faire:priorite\t0", "faire:energie\t", "faire:souris\t0", "faire:wifi\t0", optimiser.PAGE_POSITION])
        self.assertTrue(all(x.positions[x.rang].allumee for x in r.lignes.reglages))

    def test_conseille(self):
        """Seulement ce qui ne retire rien, et seulement tant que c'est coupé."""
        etats = dict.fromkeys(optimiser.CLICS, ETEINT)
        reglages, _ = optimiser._clics(etats)
        self.assertEqual({x for x, r in reglages.items() if optimiser.conseille(r)}, set(optimiser.SANS_PERTE))
        self.assertEqual({x for x, r in reglages.items() if aide(r).startswith("Conseillé, et sans rien perdre.")}, set(optimiser.SANS_PERTE) - {"energie"})
        reglages, _ = optimiser._clics(dict.fromkeys(optimiser.CLICS, PAR_VIGIE), (AUTO, ""))
        self.assertFalse([x for x, r in reglages.items() if optimiser.conseille(r) or "Conseillé" in aide(r)])
        self.assertLessEqual(set(optimiser.CLICS), set(optimiser.ORDRE))  # sinon, sa tuile ne s'afficherait jamais

    def test_activer_puis_couper(self):
        etat = {"modejeu": False, "enregistrement": False, "transparence": False, "fenetre": True}

        def changer(cle, journal, oui):
            etat[cle] = oui
            journal.regler(f"avant_{cle}", "0" if oui else "")

        with mock.patch.multiple(optimiser.bascules, TOUTES=dict.fromkeys(etat), bon=etat.get, activer=lambda c, j: changer(c, j, True), annuler=lambda c, j: changer(c, j, False)):
            self.assertEqual(optimiser.etat_des_clics(self.s), {"priorite": ETEINT, "energie": ETEINT, "modejeu": ETEINT, "enregistrement": ETEINT, "transparence": ETEINT, "fenetre": DEJA})
            self.assertNotIn("fenetre", optimiser.etat_des_clics(self.s, windows_11=False))
            self.assertEqual(agir("modejeu\t1", self.s), (True, "C'est activé, dès ton prochain jeu."))
            self.assertEqual((agir("transparence\t1", self.s), optimiser.etat_des_clics(self.s)["modejeu"]), ((True, "C'est activé."), PAR_VIGIE))
            self.assertEqual(agir("modejeu\t0", self.s), (True, "C'est coupé : tout est comme avant."))
            self.assertEqual((etat["modejeu"], etat["transparence"], self.s.journal.reglages()), (False, True, {"avant_transparence": "0"}))
        with mock.patch.multiple(optimiser.bascules, bon=lambda _: False, activer=lambda *_: None):
            self.assertEqual(agir("modejeu\t1", self.s), (False, "Windows a refusé ce réglage. Rien n'a changé."))

    def test_wifi(self):
        x = optimiser._wifi("Wi-Fi", self.s.carte, 60)
        self.assertEqual(mot(x), "Coupé")
        reussi, _ = agir(x.positions[1].lien.removeprefix("faire:"), self.s)
        x = optimiser._wifi("Câble", self.s.carte, 60)  # même débranché du Wi-Fi, on doit pouvoir le couper
        self.assertEqual((reussi, mot(x), self.s.journal.reglages(), self.s.sorties.get_nowait()[2]), (True, "Activé", {"wifi": "1"}, True))
        agir(x.positions[0].lien.removeprefix("faire:"), self.s)
        self.assertEqual((self.s.carte.etat, self.s.journal.reglages(), self.s.sorties.get_nowait()[2]), ({FOND: True, FLUX: False}, {}, False))

    def test_wifi_refuse(self):
        self.s.carte = FausseCarte(refuse=True)
        reussi, *_ = agir("wifi\t1", self.s)
        self.assertEqual((reussi, self.s.carte.stable, self.s.journal.reglages(), self.s.sorties.empty()), (False, False, {}, True))
        self.s.carte.stable, self.s.carte.accepte = True, False  # accepté autrefois, plus maintenant
        self.assertEqual(mot(optimiser._wifi("Wi-Fi", self.s.carte, 60)), "Coupé")
        self.assertIsNone(optimiser._wifi("Câble", FausseCarte(), 60))

    def test_priorite(self):
        agir("priorite\t1", self.s)
        self.assertEqual((self.s.priorites.actif, self.s.journal.reglages()), (True, {"priorite": "1"}))
        agir("priorite\t0", self.s)
        self.assertEqual((self.s.priorites.actif, self.s.journal.reglages()), (False, {}))

    def test_fermer_un_programme(self):
        with mock.patch.object(optimiser.jeu, "agir", lambda d: d):
            self.assertEqual(agir("fermer\tC:\\x.exe", self.s), "fermer\tC:\\x.exe")

    def test_souris_revient_comme_avant(self):
        ecrites = []
        x = optimiser._souris((4, 8, 1))
        self.assertEqual((mot(x), mot(optimiser._souris((0, 0, 0)))), ("Coupé", "Activé"))
        with mock.patch.object(optimiser, "lire_souris", lambda: (4, 8, 1)), mock.patch.object(optimiser, "ecrire_souris", lambda v: ecrites.append(v) or True):
            agir(x.positions[1].lien.removeprefix("faire:"), self.s)
            agir(x.positions[0].lien.removeprefix("faire:"), self.s)
            self.s.journal = types.SimpleNamespace(reglages=dict)
            agir("souris\t0", self.s)  # coupée dans Windows, pas par Vigie : le réglage d'origine de Windows
        self.assertEqual(ecrites, [(0, 0, 0), (4, 8, 1), SOURIS_WINDOWS])

    def test_incident_pendant_une_recherche(self):
        def finir(duree, recherches, qui=None):
            m = Mesure(1000, 300, [300], True, "Wi-Fi 5 GHz", 100)
            i = Incident(m)
            i.ajouter(m, LOCAL, False)
            i.fin = 1000 + duree
            self.s.carte.completes.clear()
            self.s.carte.completes.extend(recherches)
            with mock.patch("moteur.demandeur", lambda _: qui):
                Surveillance._finir(self.s, i)
            return self.s.sorties.get_nowait()[2]["recherche Wi-Fi"]

        self.assertEqual([finir(3, [1002]), finir(3, [1002], "Google Chrome"), finir(3, [900]), finir(40, [1002])], ["oui", "Google Chrome", "", ""])

    def test_demandeurs(self):
        self.assertEqual([wifi._demandeur(x) for x in ("C:#Windows#explorer.exe", "windows.immersivecontrolpanel_cw5n1h2txyewy", "Microsoft.BingWeather_8wekyb3d8bbwe")], ["Windows", "Windows", "BingWeather"])
        with mock.patch.object(wifi, "demandes", lambda: [(105, "Tard"), (96, "Google Chrome")]):
            self.assertEqual((wifi.demandeur(100), wifi.demandeur(80), wifi.demandeur(130)), ("Google Chrome", None, None))


if __name__ == "__main__":
    unittest.main()
