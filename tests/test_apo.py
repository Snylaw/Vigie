import hashlib
import tempfile
import unittest
import winreg
from pathlib import Path
from unittest import mock

import apo
import corrections
import droits
import egaliseur as e
import maj
from egaliseur import CASQUE, MICRO, Choix
from test_corrections import Base
from test_maj import Site

UN, DEUX = "{0f0f0f0f-1111-2222-3333-444444444444}", "{0f0f0f0f-1111-2222-3333-555555555555}"
EXEMPLE = "Preamp: -6 dB\r\nInclude: example.txt\r\nGraphicEQ: 25 0; 40 0; 16000 0\r\n"  # ce que pose son installateur
A_LUI = "Preamp: -4 dB\nFilter: ON PK Fc 1000 Hz Gain 4 dB Q 1\n"


class TestInstalle(Base):
    """Dans une clé d'essai, jamais dans les vrais réglages du PC."""

    def setUp(self):
        super().setUp()
        mock.patch.object(apo, "MACHINE", corrections.MACHINE).start()

    def test_dossier(self):
        self.assertIsNone(apo.dossier())
        with tempfile.TemporaryDirectory() as d:
            self.ecrire(apo.CLE, "ConfigPath", d, winreg.REG_SZ)
            self.assertEqual(apo.dossier(), Path(d))
        self.assertIsNone(apo.dossier())  # désinstallé à la main : la clé reste, le dossier non

    def test_pose_sur_cet_appareil(self):
        self.assertFalse(apo.branche(CASQUE, UN))
        chemin = rf"{apo.APPAREILS}\Render\{UN}\FxProperties"
        self.ecrire(chemin, "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},5", "{62dc1a93-ae24-464c-a43e-452f824c4250}", winreg.REG_SZ)
        self.assertFalse(apo.branche(CASQUE, UN))  # les effets d'un autre
        self.ecrire(chemin, "{d04e05a6-594b-4fb6-a80d-01af5eed7d1d},14", [apo.EFFETS[0].upper()], winreg.REG_MULTI_SZ)
        self.assertEqual([apo.branche(CASQUE, UN), apo.branche(MICRO, UN), apo.branche(CASQUE, DEUX)], [True, False, False])
        self.ecrire(chemin, apo.SANS_EFFETS, 1)
        self.assertFalse(apo.branche(CASQUE, UN))  # les améliorations audio coupées dans Windows : lui avec
        self.ecrire(chemin, apo.SANS_EFFETS, 0)
        self.assertTrue(apo.branche(CASQUE, UN))


class Dossier(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.ou = Path(dossier.name) / "config"
        self.journaux = Path(dossier.name) / "journaux"
        self.ou.mkdir()
        self.journaux.mkdir()
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(apo, "dossier", lambda: self.ou).start()

    def noms(self):
        return sorted(x.name for x in self.ou.iterdir())

    def ecrit(self, nom=apo.A_MOI):
        return (self.ou / nom).read_text("utf-8").splitlines()


class TestPrendreEtRendre(Dossier):
    def test_ses_reglages_reviennent_a_l_octet_pres(self):
        principal = self.ou / apo.PRINCIPAL
        for contenu in (A_LUI.encode(), "Preamp: -1 dB\r\n# à moi : é\r\n".encode("utf-16"), b"\xff\x00n'importe quoi"):
            principal.write_bytes(contenu)
            apo.prendre(self.ou)
            self.assertTrue(apo.en_marche(self.ou))
            apo.prendre(self.ou)  # deux fois de suite : rien de plus
            self.assertEqual(self.noms(), ["config.avant-vigie.txt", "config.txt"])
            (self.ou / apo.A_MOI).write_text("Preamp: 0 dB\n")
            apo.rendre(self.ou)
            self.assertEqual((principal.read_bytes(), self.noms()), (contenu, ["config.txt"]))

    def test_rien_a_garder(self):
        """Pas de réglages, ou l'exemple de l'installateur, qui gonfle les basses : après Vigie, le son d'origine."""
        for contenu in (None, EXEMPLE, ""):
            if contenu is not None:
                (self.ou / apo.PRINCIPAL).write_text(contenu, "utf-8")
            apo.prendre(self.ou)
            self.assertEqual(self.noms(), ["config.txt"], contenu)
            apo.rendre(self.ou)
            self.assertEqual((apo._lignes(apo._contenu(self.ou / apo.PRINCIPAL)), self.noms()), ([], ["config.txt"]))

    def test_exemple_modifie(self):
        """Dès qu'on y a touché, on y tient."""
        self.assertTrue(apo._d_origine(EXEMPLE))
        for contenu in ("Preamp: -4 dB", EXEMPLE.replace("-6", "-9"), EXEMPLE.replace("example", "mien"), EXEMPLE + "Include: demo.txt\n", EXEMPLE.replace("40 0", "40 3"), EXEMPLE + "Filter: ON PK Fc 50 Hz Gain 3 dB Q 1\n"):
            self.assertFalse(apo._d_origine(contenu), contenu)

    def test_un_ancien_n_est_jamais_ecrase(self):
        """L'utilisateur a remis les siens par-dessus ceux de Vigie, sans passer par « Désactiver »."""
        for i, contenu in enumerate(("Preamp: -1 dB", "Preamp: -2 dB", "Preamp: -3 dB\n#")):
            (self.ou / apo.PRINCIPAL).write_text(contenu + "\nFilter: ON PK Fc 50 Hz Gain 1 dB Q 1")
            apo.prendre(self.ou)
        self.assertEqual(self.noms(), ["config.avant-vigie-2.txt", "config.avant-vigie-3.txt", "config.avant-vigie.txt", "config.txt"])
        (self.ou / "config.avant-vigie.txt").unlink()  # même s'il en a effacé un
        (self.ou / apo.PRINCIPAL).write_text("Preamp: -4 dB")
        apo.prendre(self.ou)
        self.assertEqual(self.noms(), ["config.avant-vigie-2.txt", "config.avant-vigie-3.txt", "config.avant-vigie-4.txt", "config.txt"])
        apo.rendre(self.ou)
        self.assertEqual((self.ecrit(apo.PRINCIPAL)[0], self.noms()), ("Preamp: -4 dB", ["config.avant-vigie-2.txt", "config.avant-vigie-3.txt", "config.txt"]))

    def test_ne_rend_que_ce_qu_elle_a_pris(self):
        (self.ou / apo.PRINCIPAL).write_text(A_LUI)
        (self.ou / "config.avant-vigie.txt").write_text("vieux")
        apo.rendre(self.ou)
        self.assertEqual((self.ou / apo.PRINCIPAL).read_text(), A_LUI)
        with mock.patch.object(apo, "dossier", lambda: None):
            apo.rendre()

    def test_fichier_tenu_un_instant(self):
        """Le moteur le lit au moment où Vigie veut l'écrire."""
        essais = []
        vrai = Path.replace

        def occupe(self, vers):
            essais.append(1)
            if len(essais) < 4:
                raise PermissionError
            return vrai(self, vers)

        with mock.patch.object(Path, "replace", occupe), mock.patch.object(apo.time, "sleep"):
            apo._poser(self.ou / apo.A_MOI, "ok")
            self.assertEqual((self.ecrit(), len(essais)), (["ok"], 4))
            with mock.patch.object(Path, "replace", mock.Mock(side_effect=PermissionError)):
                self.assertRaises(PermissionError, apo._poser, self.ou / apo.A_MOI, "non")


class TestTexte(Dossier):
    def setUp(self):
        super().setUp()
        self.c = Choix(self.journaux)
        self.c.appareils = {CASQUE: UN, MICRO: DEUX}

    def test_ce_qui_est_demande(self):
        self.c.jeu = e.Reglage("Include: vilain.txt", (-6, 0, 0, 0, 0, 0, 0, 4.5, 0, 0))
        self.c.micro = e.Reglage("Ma voix", (0,) * 9 + (3,), 10, 80)
        lignes = [x for x in apo.texte(self.c, True, (0, 2) + (0,) * 8).splitlines() if x and x[0] != "#"]
        baisse = lignes.pop(1)
        self.assertEqual(lignes, [
            f"Device: {UN}", "Filter: ON PK Fc 62 Hz Gain 2.0 dB Q 1.41", "Filter: ON PK Fc 31 Hz Gain -6.0 dB Q 1.41", "Filter: ON PK Fc 4000 Hz Gain 4.5 dB Q 1.41",
            f"Device: {DEUX}", "Preamp: 10 dB", "Filter: ON HP Fc 80 Hz", "Filter: ON PK Fc 16000 Hz Gain 3.0 dB Q 1.41",
        ])  # fmt: skip
        self.assertRegex(baisse, r"Preamp: -4\.\d dB")
        self.assertNotIn("vilain", apo.texte(self.c, True, e.PLAT))  # un nom vient parfois d'un inconnu

    def test_son_d_origine(self):
        self.c.appareils, self.c.jeu = {CASQUE: UN}, e.preset(CASQUE, "Neutre")
        self.assertEqual(apo.texte(self.c, True, e.PLAT).splitlines()[1:], ["", f"Device: {UN}", "Preamp: 0.0 dB"])

    def test_appliquer(self):
        """Seulement s'il suit Vigie, et sans réécrire le même son."""
        apo.appliquer(self.c, True, e.PLAT)
        self.assertEqual(self.noms(), [])
        apo.prendre(self.ou)
        apo.appliquer(self.c, True, e.PLAT)
        jeu = self.ecrit()
        with mock.patch.object(apo, "_poser") as poser:
            apo.appliquer(self.c, True, e.PLAT)
            poser.assert_not_called()
        apo.appliquer(self.c, False, e.PLAT)
        self.assertNotEqual(self.ecrit(), jeu)

    def test_un_jeu_commence_puis_finit(self):
        apo.prendre(self.ou)
        apo.basculer(self.journaux, True)
        self.assertNotIn(apo.A_MOI, self.noms())  # l'écran Son n'a jamais servi
        self.c.modele = ""
        self.c.garder()
        vus = []
        for en_jeu in (True, False):
            apo.basculer(self.journaux, en_jeu)
            vus.append("\n".join(self.ecrit()) + "\n")
        self.assertEqual(vus, [apo.texte(self.c, x, e.PLAT) for x in (True, False)])
        self.c.auto = False
        self.c.garder()
        apo.basculer(self.journaux, True)
        self.assertEqual("\n".join(self.ecrit()) + "\n", vus[1])


class TestTelecharger(Site):
    """Demandé au second programme, comme une mise à jour."""

    def test_seulement_le_fichier_officiel(self):
        octets = b"MZ installateur" * 5000
        nom = apo.ADRESSE.rsplit("/", 1)[1]
        adresse, bon = f"{maj.PAGE}/{nom}", hashlib.sha256(octets).hexdigest()
        with mock.patch.multiple(apo, ADRESSE=adresse, TAILLE=len(octets), SHA256=bon):
            self.assertEqual(self.demander("moteur"), {"erreur": maj.RATE})  # absent du site
            (self.site / nom).write_bytes(octets[:-1] + b"X")
            self.assertEqual(self.demander("moteur"), {"erreur": maj.REFUSEE})
            self.assertFalse((maj.DOSSIER / nom).exists())
            (self.site / nom).write_bytes(octets)
            reponse = self.demander("moteur")
            self.assertEqual((Path(reponse["fichier"]).read_bytes() == octets, self.demandes), (True, [nom]))

    def test_vu_de_la_fenetre(self):
        for reponse, attendu in (({"fichier": "x.exe"}, "x.exe"), ({"erreur": maj.RATE}, ""), (None, "")):
            with mock.patch.object(maj, "_a_part", return_value=reponse) as a_part:
                self.assertEqual(maj.prendre_le_moteur(print), attendu)
            self.assertEqual((a_part.call_args.args[0], a_part.call_args.args[2]), ("moteur", print))


class TestInstaller(Dossier):
    def setUp(self):
        super().setUp()
        self.exe = self.ou / "essai.exe"
        self.exe.write_bytes(b"MZ officiel")
        mock.patch.object(apo, "SHA256", hashlib.sha256(b"MZ officiel").hexdigest()).start()
        self.lancer = mock.patch.object(droits, "lancer_en_administrateur", side_effect=self.pendant).start()
        self.reponse, self.modifiable = (None, ""), None

    def pendant(self, programme, options, fenetre, visible=False):
        """Windows demande l'accord : c'est là qu'un autre programme pourrait échanger le fichier."""
        self.lance = programme, options, fenetre, visible
        try:
            Path(programme).write_bytes(b"MZ autre chose")
            self.modifiable = True
        except PermissionError:
            self.modifiable = False
        return self.reponse

    def test_officiel(self):
        self.assertEqual(apo.installer(str(self.exe), 42), "")
        self.assertEqual((self.lance, self.modifiable, self.exe.exists()), ((str(self.exe), "", 42, True), False, False))

    def test_echange_avant(self):
        self.exe.write_bytes(b"MZ pas officiel")
        self.assertEqual((apo.installer(str(self.exe)), self.lancer.called, self.exe.exists()), (droits.ECHEC, False, False))
        self.assertEqual(apo.installer(str(self.exe)), droits.ECHEC)  # disparu : un antivirus

    def test_refuse(self):
        self.reponse = None, droits.REFUSE
        self.assertEqual((apo.installer(str(self.exe)), self.exe.exists()), (droits.REFUSE, False))

    def test_brancher(self):
        with mock.patch.object(apo, "lire", lambda chemin, nom: str(self.ou) if nom == "InstallPath" else None):
            self.assertEqual((apo.brancher(), self.lancer.called), (droits.ECHEC, False))
            (self.ou / "DeviceSelector.exe").write_bytes(b"MZ")
            self.assertEqual((apo.brancher(7), self.lance), ("", (str(self.ou / "DeviceSelector.exe"), "", 7, True)))


if __name__ == "__main__":
    unittest.main()
