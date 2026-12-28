import functools
import hashlib
import http.server
import json
import lzma
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import fabriquer
import maj
import pieces
import signer

VraiPopen = subprocess.Popen
PRIVEE, PUBLIQUE = signer.creer()


class TestSignature(unittest.TestCase):
    def test_cles(self):
        self.assertEqual(signer.publique(PRIVEE), PUBLIQUE)
        self.assertEqual(len(maj.CLE), 72)

    def test_valable_seulement_intacte(self):
        s = signer.signer(b"bonjour", PRIVEE)
        self.assertTrue(maj.signature_valable(b"bonjour", s, PUBLIQUE))
        self.assertFalse(maj.signature_valable(b"bonjouR", s, PUBLIQUE))
        self.assertFalse(maj.signature_valable(b"bonjour", bytes(64), PUBLIQUE))
        self.assertFalse(maj.signature_valable(b"bonjour", b"", PUBLIQUE))
        self.assertFalse(maj.signature_valable(b"bonjour", s))  # signée par quelqu'un d'autre
        self.assertFalse(maj.signature_valable(b"bonjour", s, b""))


class Site(unittest.TestCase):
    """Une Vigie 3.8.0 installée dans un dossier d'essai, et un faux GitHub à côté."""

    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        d = Path(dossier.name)
        self.site, self.reponse, self.construit = d / "site", d / "reponse", d / "construit"
        self.racine = d / "Avec espace"
        demandes = self.demandes = []

        class Serveur(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *_):
                demandes.append(self.path.rsplit("/", 1)[-1])

        serveur = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Serveur, directory=self.site))
        threading.Thread(target=serveur.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(serveur.server_close)
        self.addCleanup(serveur.shutdown)
        interne = self.racine / "_internal"
        donnees = d / "donnees"
        for patch in (
            mock.patch.multiple(maj, PAGE=f"http://127.0.0.1:{serveur.server_port}", CLE=PUBLIQUE, RACINE=self.racine, INTERNE=interne, MORCEAUX=interne / "maj", DOSSIER=donnees, FICHE=donnees / "installee.json", VERSION="3.8.0", DESINSTALLATION=r"Software\VigieEssaiAbsente"),
            mock.patch.object(maj.subprocess, "Popen"),
            mock.patch("plateau.arreter_autre", lambda: True),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.contenus = {"Vigie.exe": b"MZ" * 900, "_internal/python.dll": os.urandom(50000), "_internal/maj.pyc": b"3.8.0", "_internal/vieux.pyc": b"parti"}
        self.ecrire(self.racine, self.contenus)
        self.liste = {}
        self.publier("3.8.0", {})

    @staticmethod
    def ecrire(racine, contenus):
        shutil.rmtree(racine, ignore_errors=True)
        for nom, octets in contenus.items():
            (racine / nom).parent.mkdir(parents=True, exist_ok=True)
            (racine / nom).write_bytes(octets)

    def lire(self):
        return {x.relative_to(self.racine).as_posix(): x.read_bytes() for x in self.racine.rglob("*") if x.is_file() and maj.MORCEAUX not in x.parents}

    def publier(self, version, change, cle=PRIVEE, avec_liste=True, /, **fiche):
        """Met en ligne une version où `change` a changé ({nom: contenu ou None})."""
        self.contenus = {k: v for k, v in {**self.contenus, **change}.items() if v is not None}
        self.ecrire(self.construit, self.contenus)
        ici, derniere = self.site / f"releases/download/v{version}", self.site / "releases/latest/download"
        ici.mkdir(parents=True)
        derniere.mkdir(parents=True, exist_ok=True)
        exe = ici / f"Vigie-{version}-installation.exe"
        exe.write_bytes(b"MZ" * 40000)
        liste, morceaux = fabriquer.lister(self.construit, self.liste, version)
        annonce = signer.annoncer(exe, version, ["Des accents : é"], cle, liste if avec_liste else None)
        if fiche:
            contenu = json.dumps({**json.loads(annonce.partition(b"\n")[2]), **fiche}).encode()
            annonce = signer.signer(contenu, cle).hex().encode() + b"\n" + contenu
        if avec_liste:
            (ici / maj.LISTE).write_bytes(liste)
            self.liste = maj.lire_liste(liste, {"liste": hashlib.sha256(liste).hexdigest()})
        for nom, octets in morceaux.items():
            (ici / nom).write_bytes(octets)
        (derniere / maj.ANNONCE).write_bytes(annonce)
        return ici

    def demander(self, action):
        self.demandes.clear()
        maj.servir(action, str(self.reponse))
        return json.loads(self.reponse.read_text("utf-8")) if self.reponse.exists() else None

    def installer(self):
        self.reponse.unlink(missing_ok=True)
        return self.demander("installer")


class TestMorceaux(Site):
    PRETE = {"version": "3.9.0", "notes": ["Des accents : é"]}

    def test_seulement_ce_qui_change(self):
        self.publier("3.9.0", {"_internal/maj.pyc": b"3.9.0", "_internal/neuf/x.pyc": b"neuf", "_internal/vieux.pyc": None})
        self.assertEqual(self.demander("preparer"), self.PRETE)
        self.assertEqual(len(self.demandes), 4, self.demandes)  # l'annonce, la liste et deux fichiers
        self.assertFalse([x for x in self.demandes if x.endswith(".exe")])
        self.assertEqual(maj._lire_avance(self.reponse.with_name("avance"))[0], "3.9.0")
        self.assertEqual(self.lire()["_internal/maj.pyc"], b"3.8.0")  # rien n'est installé sans clic
        self.assertIsNone(self.installer())
        self.assertEqual((self.lire(), self.demandes), (self.contenus, []))
        self.assertEqual(maj.subprocess.Popen.call_args.args[0], [self.racine / "Vigie.exe"])
        self.assertEqual(json.loads(maj.FICHE.read_text("utf-8")), self.PRETE)

    def test_plusieurs_versions_d_un_coup(self):
        self.publier("3.8.5", {"_internal/a.pyc": b"a"})
        self.publier("3.9.0", {"_internal/maj.pyc": b"3.9.0"})
        self.assertEqual(self.demander("preparer"), self.PRETE)
        self.installer()
        self.assertEqual(self.lire(), self.contenus)

    def test_deja_telechargee(self):
        self.publier("3.9.0", {"_internal/maj.pyc": b"3.9.0"})
        self.demander("preparer")
        self.assertEqual((self.demander("preparer"), len(self.demandes)), (self.PRETE, 2))

    def test_fichier_abime_sur_le_pc(self):
        """Il n'est en ligne que dans l'installateur : le prendre en entier."""
        self.publier("3.9.0", {"_internal/maj.pyc": b"3.9.0"})
        (self.racine / "_internal/python.dll").write_bytes(b"abime")
        self.assertEqual(self.demander("preparer"), self.PRETE)
        self.assertIn("Vigie-3.9.0-installation.exe", self.demandes)
        self.assertEqual(self.installer(), {})
        commande = maj.subprocess.Popen.call_args.args[0]
        self.assertTrue(commande.endswith(f" /S /MAJ=1 /D={self.racine}"), commande)

    def test_version_sans_liste(self):
        self.publier("3.9.0", {}, PRIVEE, False)
        self.assertEqual((self.demander("preparer"), self.installer()), (self.PRETE, {}))

    def test_deja_a_jour(self):
        for version in ("3.8.0", "3.7.9"):
            with mock.patch.object(maj, "VERSION", "3.8.0" if version == "3.8.0" else "3.10.0"):
                self.assertEqual(self.demander("preparer"), {})
        self.assertEqual(self.lire()["_internal/maj.pyc"], b"3.8.0")

    def test_echec_remet_tout_comme_avant(self):
        avant = self.lire()
        self.publier("3.9.0", {"_internal/maj.pyc": b"3.9.0", "_internal/neuf/x.pyc": b"neuf", "Vigie.exe": b"MZ9", "_internal/vieux.pyc": None})
        self.demander("preparer")
        copier, faits = shutil.copyfile, []

        def rater(*a):
            faits.append(a)
            if len(faits) == 3:
                raise OSError("disque plein")
            return copier(*a)

        with mock.patch.object(maj.shutil, "copyfile", rater):
            self.installer()
        self.assertEqual((len(faits), self.lire()), (3, avant))
        self.assertTrue(maj.subprocess.Popen.called)  # elle se rouvre quand même
        self.assertFalse(maj.vient_d_etre_installee()[0])

    def test_programme_en_marche(self):
        """Windows laisse déplacer un programme qui tourne : c'est ce qui permet de le remplacer."""
        ping = Path(r"C:\Windows\System32\PING.EXE").read_bytes()
        (self.racine / "Vigie.exe").write_bytes(ping)
        p = VraiPopen([self.racine / "Vigie.exe", "-n", "30", "127.0.0.1"], stdout=-3, creationflags=0x08000000)
        try:
            self.publier("3.9.0", {"Vigie.exe": b"MZ9"})
            self.demander("preparer")
            self.installer()
            self.assertEqual((self.lire(), p.poll()), (self.contenus, None))
        finally:
            p.kill()
            p.wait()

    def test_fenetre_qui_ne_se_ferme_pas(self):
        self.publier("3.9.0", {"_internal/maj.pyc": b"3.9.0"})
        self.demander("preparer")
        with mock.patch("plateau.arreter_autre", lambda: False):
            self.assertEqual(self.installer(), {"erreur": maj.OCCUPEE})
        self.assertEqual(self.lire()["_internal/maj.pyc"], b"3.8.0")


class TestRefus(Site):
    def refuse(self, raison=maj.REFUSEE):
        self.assertEqual(self.demander("preparer"), {"erreur": raison})
        self.assertIn("erreur", self.installer())
        self.assertFalse(maj.subprocess.Popen.called)
        self.assertEqual(self.lire()["_internal/maj.pyc"], b"3.8.0")

    def remplacer_morceau(self, ici, octets):
        (morceau,) = [x for x in ici.glob("*.xz") if x.name != maj.LISTE]
        morceau.write_bytes(octets[: morceau.stat().st_size] if octets else b"")

    def test_morceau_remplace(self):
        for octets in (lzma.compress(b"pirate"), b"n'importe quoi", b""):
            with self.subTest(octets=octets[:8]):
                shutil.rmtree(self.site / "releases/download/v3.9.0", ignore_errors=True)
                self.remplacer_morceau(self.publier("3.9.0", {"_internal/maj.pyc": os.urandom(300)}), octets)
                self.refuse()

    def test_morceau_modifie_sur_le_pc_avant_relance(self):
        self.publier("3.9.0", {"_internal/maj.pyc": b"3.9.0"})
        self.demander("preparer")
        for x in maj.MORCEAUX.iterdir():
            x.write_bytes(b"pirate")
        self.installer()
        self.assertEqual(self.lire()["_internal/maj.pyc"], b"3.8.0")

    def test_liste_remplacee(self):
        ici = self.publier("3.9.0", {"_internal/maj.pyc": b"3.9.0"})
        (ici / maj.LISTE).write_bytes(lzma.compress(b"{}"))
        self.refuse()

    def test_fichier_hors_du_dossier(self):
        for chemin in ("../x.exe", "_internal/../../x", "C:/x", "_internal/C:x", "autre.exe"):
            liste = lzma.compress(json.dumps({chemin: {}}).encode())
            with self.assertRaises(maj.Refus):
                maj.lire_liste(liste, {"liste": hashlib.sha256(liste).hexdigest()})

    def test_installateur_remplace(self):
        ici = self.publier("3.9.0", {}, PRIVEE, False)
        (ici / "Vigie-3.9.0-installation.exe").write_bytes(b"MX" * 40000)
        self.refuse()

    def test_signee_par_un_autre(self):
        self.publier("3.9.0", {}, signer.creer()[0])
        self.refuse()

    def test_fiche_d_un_autre_programme(self):
        self.publier("3.9.0", {}, programme="Autre")
        self.refuse()

    def test_version_piegee(self):
        self.publier("9.0.0", {}, version="..\\..\\9.0.0")
        self.refuse()

    def test_annonce_illisible(self):
        for contenu in (b"", b"\n", b"<html>\n</html>", b"zz\n{}", "é\n{}".encode()):
            with self.assertRaises(maj.Refus):
                maj.lire_annonce(contenu)

    def test_hors_ligne(self):
        shutil.rmtree(self.site)
        self.refuse(maj.RATE)


class TestReouverture(Site):
    def test_annoncee_une_seule_fois(self):
        self.assertIsNone(maj.vient_d_etre_installee())
        maj.DOSSIER.mkdir()
        for version, reussie in (("3.8.0", True), ("3.9.0", False)):
            maj.FICHE.write_text(json.dumps({"version": version, "notes": ["a"]}), "utf-8")
            self.assertEqual(maj.vient_d_etre_installee(), (reussie, version, ["a"]))
            self.assertIsNone(maj.vient_d_etre_installee())


class TestPieces(Site):
    """La liste de l'écran Composants, reprise sur internet."""

    def setUp(self):
        super().setUp()
        self.journaux = self.site.parent / "journaux"
        self.journaux.mkdir()
        for patch in (mock.patch.object(maj, "PIECES", maj.PAGE + "/pieces"), mock.patch.object(maj.demarrage, "JOURNAUX", self.journaux)):
            patch.start()
            self.addCleanup(patch.stop)
        self.livre = (maj.demarrage.RESSOURCES / pieces.FICHIER).read_bytes()

    def mettre_en_ligne(self, octets):
        (self.site / "pieces").mkdir(exist_ok=True)
        (self.site / "pieces" / pieces.FICHIER).write_bytes(octets)

    def datee(self, edition):
        tete, reste = pieces.deplier(self.livre).split("\n", 1)
        titre, format_, _, *suite = tete.split("|")
        return lzma.compress("\n".join(["|".join([titre, format_, edition, *suite]), reste]).encode(), preset=0)

    def test_plus_recente(self):
        neuve = self.datee("2099-01-01T00:00")
        self.mettre_en_ligne(neuve)
        self.assertEqual(self.demander("pieces"), {"neuve": True})
        self.assertEqual({x.name: x.read_bytes() for x in self.journaux.iterdir()}, {pieces.FICHIER: neuve})
        self.assertEqual(self.demander("pieces"), {"neuve": False})  # déjà là

    def test_pas_plus_recente(self):
        for octets in (self.livre, self.datee("2020-01-01T00:00")):
            self.mettre_en_ligne(octets)
            self.assertEqual(self.demander("pieces"), {"neuve": False})
            self.assertEqual(list(self.journaux.iterdir()), [])

    def test_refusee(self):
        for octets in (b"", b"<html>", self.livre[:-100], lzma.compress(b"vigie-pieces|1|2099-01-01T00:00|2099-01-01|x\nc|une seule ligne")):
            self.mettre_en_ligne(octets)
            self.assertEqual(self.demander("pieces"), {"erreur": maj.REFUSEE})
            self.assertEqual(list(self.journaux.iterdir()), [])

    def test_pas_encore_en_ligne(self):
        self.assertEqual(self.demander("pieces"), {"erreur": maj.RATE})

    def test_ce_que_la_page_en_sait(self):
        for reponse, attendu in (({"neuve": True}, True), ({"neuve": False}, False), ({"erreur": maj.RATE}, False), (None, False)):
            with mock.patch.object(maj, "_a_part", return_value=reponse) as a_part:
                self.assertIs(maj.rafraichir_pieces(), attendu)
            self.assertEqual(a_part.call_args.args[0], "pieces")


class TestProgrammeAPart(unittest.TestCase):
    def test_sans_reponse(self):
        with mock.patch.object(maj.subprocess, "Popen", side_effect=OSError):
            self.assertEqual((maj.preparer(), maj.installer()), (None, maj.RATE))


if __name__ == "__main__":
    unittest.main()
