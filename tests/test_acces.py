import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import fabriquer
import signer

import acces
import corrections
import demarrage
import droits
import maj
from droits import ADMINISTRATEURS, ECHEC, FERME, OUVERT, REFUSE, Droits

VIGIE = Path(acces.__file__).parent
PRIVEE, PUBLIQUE = signer.creer()
MOI = acces._compte()
FICHIERS = {
    "Vigie.exe": b"MZ" * 900, "_internal/python313.dll": b"py" * 9000, "_internal/acces.pyc": b"a", "_internal/droits.pyc": b"d", "_internal/maj.pyc": b"m", "_internal/page_config.pyc": b"p",
    "Desinstaller.exe": b"MZ", "_internal/icone.ico": b"i", "_internal/pieces.xz": b"x", "_internal/fini.wav": b"w", "_internal/_tkinter.pyd": b"t", "_internal/tcl86t.dll": b"t", "_internal/_tcl_data/init.tcl": b"t", "_internal/maj/reste": b"r", "_internal/libcrypto-3.dll": b"o",
}
EN_LIGNE = {x: y for x, y in FICHIERS.items() if x != "Desinstaller.exe"}  # lui, c'est l'installateur qui l'écrit
GARDES = ["Vigie.exe", "_internal/acces.pyc", "_internal/droits.pyc", "_internal/maj.pyc", "_internal/page_config.pyc", "_internal/python313.dll"]
# Un vrai second programme, mais inoffensif : il note ce qu'on lui demande au lieu de le faire.
COPIE = """
import json, sys
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, {vigie!r})
import acces, corrections, droits, maj
ici = Path({ici!r})
def noter(quoi, x):
    with open(ici / quoi, "a", encoding="utf-8") as f:
        f.write(json.dumps(x) + "\\n")
def ranger(identite, compte, fichiers):
    recus = {{chemin: contenu.hex() for chemin, contenu in fichiers}}
    noter("range", [identite, compte, recus])
class Taches:
    __enter__ = lambda self: self
    __exit__ = lambda self, *_: None
    supprimer = lambda self, nom: noter("supprime", nom)
acces._moi = lambda: (ici / "Vigie/S-1-5-7/00000000000000ff", "Vigie", "S-1-5-7")
acces.installer, acces.Taches = ranger, Taches
acces._k.MoveFileExW = lambda x, *_: noter("plus tard", x)
droits.pannes = lambda: {{"a.dmp": "NVIDIA (x.sys)"}}
droits.accorder = lambda valeur: noter("groupe", [valeur, acces.en_texte(droits.seance)])
corrections.CORRECTIONS = {{x: corrections.Correction(x, "", None, lambda v, x=x: noter("mis", [x, v]), permis) for x, permis in (("essai", ".+"), ("correctifs", "[234]"))}}
corrections.AUTRES = {{"depart": (".+", lambda v: noter("mis", v))}}
maj.CLE, maj.VERSION = bytes.fromhex({cle!r}), "3.8.0"
sys.exit(acces.main(sys.argv[1:]))
"""


class Essai(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory(prefix="vigie é ", ignore_cleanup_errors=True)
        self.addCleanup(dossier.cleanup)
        self.d = Path(dossier.name)

    def ecrire(self, dossier, contenus):
        for nom, octets in contenus.items():
            (dossier / nom).parent.mkdir(parents=True, exist_ok=True)
            (dossier / nom).write_bytes(octets)
        return dossier


class Regles(Essai):
    def test_comptes(self):
        for texte in (MOI, "S-1-5-18", "S-1-5-32-544"):
            self.assertEqual(acces.en_texte(acces.en_octets(texte)), texte)
        self.assertEqual((acces.en_octets(MOI), acces.en_octets("S-1-5-32-544")), (droits._mon_identifiant(), ADMINISTRATEURS))

    @unittest.skipIf(droits._dans_le_jeton(ADMINISTRATEURS), "lancé en administrateur : tout est permis")
    def test_personne_d_autre_n_ecrit(self):
        """Même celui qui a créé le dossier : ni écrire dedans, ni s'en redonner le droit."""
        dossier = self.d / "abri"
        acces._creer(dossier)
        acces._creer(dossier)  # déjà là : très bien
        self.assertEqual(os.listdir(dossier), [])
        with self.assertRaises(PermissionError):
            (dossier / "Vigie.exe").write_bytes(b"x")
        self.assertNotEqual(subprocess.run(["icacls", dossier, "/grant", f"*{MOI}:F"], capture_output=True).returncode, 0)

    def test_ailleurs_que_dans_l_abri_elle_ne_fait_rien(self):
        """Une Vigie ordinaire qui se croirait protégée effacerait ses voisins."""
        self.assertEqual(acces._programmes(), Path(os.environ["ProgramFiles"]))
        for ou in (self.d / "Programs/Vigie", self.d / MOI / "18f500f4b0d397e0", acces.abri("Vigie", MOI) / "Python313"):
            with mock.patch.object(sys, "executable", str(ou / "Vigie.exe")), self.assertRaises(OSError):
                acces._moi()
        bonne = acces.abri("Vigie", MOI) / "18f500f4b0d397e0"
        with mock.patch.object(sys, "executable", str(bonne / "Vigie.exe")):
            self.assertEqual(acces._moi(), (bonne, "Vigie", MOI))

    def test_lancee_par_windows_lui_meme(self):
        """Sans les dossiers d'un utilisateur dans son environnement."""
        env = {x: v for x, v in os.environ.items() if x.upper() not in ("APPDATA", "LOCALAPPDATA", "USERPROFILE", "TEMP", "TMP")}
        r = subprocess.run([sys.executable, "-B", "-c", fabriquer.LANCEUR, "--acces", acces.ESSAI], cwd=VIGIE, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(r.returncode, acces.FAIT)

    def test_ordres_illisibles(self):
        for mot in ("", "zz", "7b7d", json.dumps(["Vigie-0", "pannes"]).encode().hex(), json.dumps([["x"], "pannes"]).encode().hex()):
            self.assertEqual(acces.main(["--acces", mot]), 1, mot)
        self.assertEqual((acces.main(["--autoriser", "x y"]), acces.main(["--autre", ""]), acces.main([])), (1, 1, 1))


class Question(unittest.TestCase):
    def test_une_seule_fois(self):
        """À l'installation, ou à l'ouverture pour qui avait déjà Vigie, même s'il avait dit non à l'ancienne façon."""
        for reglages in ({}, {"acces": "proposé"}):
            journal = mock.Mock(reglages=lambda: reglages, regler=reglages.__setitem__)
            for ici, garde, voulu in ((None, False, False), ("ici", True, False), ("ici", False, True), ("ici", False, False)):  # rien à recopier ; déjà donné ; la seule fois ; les suivantes
                with mock.patch.object(acces, "ici", lambda: ici), mock.patch.object(acces, "garde", lambda: garde):
                    self.assertEqual(acces.a_demander(journal), voulu, (ici, garde))

    def test_a_l_installation(self):
        with mock.patch.object(acces, "a_demander", side_effect=[True, False]), mock.patch.object(acces, "autoriser") as autoriser, mock.patch.object(acces.ctypes.windll.user32, "MessageBoxW", create=True) as prevenir:
            acces.a_l_installation(12, None)
            acces.a_l_installation(12, None)
        autoriser.assert_called_once_with(12)
        self.assertEqual(prevenir.call_count, 1)


class Rangement(Essai):
    def setUp(self):
        super().setUp()
        self.source = self.ecrire(self.d / "source", FICHIERS)
        self.taches = mock.MagicMock()
        self.fini = mock.Mock(returncode=acces.FAIT)
        for patch in (
            mock.patch.object(acces, "_programmes", lambda: self.d / "Program Files"),
            mock.patch.object(acces, "_creer", lambda x: x.mkdir(parents=True, exist_ok=True)),
            mock.patch.object(acces, "Taches", return_value=self.taches),
            mock.patch.object(acces.subprocess, "run", side_effect=lambda *_, **__: self.fini),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.abri = acces.abri("Vigie", MOI)

    def ranger(self):
        acces.installer("Vigie", MOI, ((x, (self.source / x).read_bytes()) for x in acces.utiles(self.source)))

    def test_ce_qu_elle_contient(self):
        self.ranger()
        (copie,) = [x for x in self.abri.iterdir() if x.is_dir()]
        self.assertEqual(acces.utiles(copie), GARDES)
        self.assertEqual(sorted(x.relative_to(copie).as_posix() for x in copie.rglob("*") if x.is_file()), GARDES)
        self.assertEqual(acces.empreinte(copie), acces.empreinte(self.source))
        (nom, fiche, permis) = self.taches.__enter__().enregistrer.call_args.args
        self.assertEqual((nom, permis.count(MOI), (self.abri / acces.PRETE).exists()), (f"Vigie {MOI}", 1, True))
        x, espace = ET.fromstring(fiche.replace('encoding="UTF-16"', "")), "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
        self.assertEqual({y: x.findtext(f".//{espace}{y}") for y in ("Command", "Arguments", "UserId", "Triggers")}, {"Command": f'"{copie / "Vigie.exe"}"', "Arguments": "--acces $(Arg0)", "UserId": "S-1-5-18", "Triggers": None})

    def test_une_seule_a_la_fois(self):
        for nom in ("0000000000000001", "ffffffffffffffff", "Python313"):  # d'avant ; en train d'arriver ; pas à elle
            self.ecrire(self.abri / nom, {"_internal/x.pyc": b"x"})
        self.ranger()
        self.assertEqual({"0000000000000001": False, "ffffffffffffffff": True, "Python313": True}, {x: (self.abri / x / "_internal/x.pyc").exists() for x in ("0000000000000001", "ffffffffffffffff", "Python313")})

    def test_elle_ne_demarre_pas(self):
        self.fini.returncode = 0  # une Vigie d'avant, qui ne connaît pas l'essai
        with self.assertRaises(OSError):
            self.ranger()
        self.assertEqual((list(self.abri.iterdir()), self.taches.__enter__().enregistrer.called), ([], False))

    def test_windows_refuse_la_tache(self):
        self.taches.__enter__().enregistrer.side_effect = OSError("refusé")
        with self.assertRaises(OSError):
            self.ranger()
        self.assertEqual(list(self.abri.iterdir()), [])

    def test_avec_l_accord(self):
        """Le compte est celui de l'écran, et il ne sort du groupe que si c'est nous qui l'y avons mis."""
        for deja in (False, True):
            shutil.rmtree(self.abri, ignore_errors=True)
            with mock.patch.multiple(droits, _identifiant_de_la_seance=lambda: droits._mon_identifiant(), _membres=lambda: [droits._mon_identifiant()] * deja, accorder=mock.DEFAULT) as faux, mock.patch.object(acces, "ici", lambda: self.source):
                self.assertEqual(acces.main(["--autoriser", "Vigie"]), acces.FAIT)
                self.assertEqual((faux["accorder"].called, (self.abri / acces.GROUPE).exists()), (not deja, not deja))

    def test_ce_qui_la_change(self):
        avant = acces.empreinte(self.source)
        for nom, change in (("_internal/maj.pyc", False), ("_internal/page_config.pyc", False), ("_internal/icone.ico", False), ("_internal/droits.pyc", True), ("Vigie.exe", True)):
            self.ecrire(self.source, {**FICHIERS, nom: b"autre"})
            self.assertEqual(acces.empreinte(self.source) != avant, change, nom)

    def test_modules(self):
        """Ceux dont dépend la copie, ni plus ni moins, et rien de la fenêtre."""
        vus = subprocess.Popen([sys.executable, "-B", "-c", f"import sys; sys.path.insert(0, {str(VIGIE)!r}); import acces; print(acces.main(['--acces', 'essai']), *(n for n, m in sys.modules.items() if n == 'tkinter' or 'vigie' in (getattr(m, '__file__', '') or '').lower().split(chr(92))[-2:]))"], stdout=subprocess.PIPE).communicate()[0].split()
        self.assertEqual({x.decode() for x in vus}, {str(acces.FAIT), "maj", *acces.MODULES})


class Copie(Essai):
    """La fenêtre et la copie protégée, au bout du même tube. Seule la tâche planifiée est remplacée."""

    def setUp(self):
        super().setUp()
        script = self.d / "copie.py"
        script.write_text(COPIE.format(vigie=str(VIGIE), ici=str(self.d), cle=PUBLIQUE.hex()), "utf-8")
        (self.d / "Vigie/S-1-5-7/00000000000000ff").mkdir(parents=True)
        self.lances = []

        def lancer(nom, *ordre):
            self.lances.append(subprocess.Popen([sys.executable, script, "--acces", json.dumps([nom, *ordre]).encode().hex()]))

        for patch in (mock.patch.object(acces, "lancer", lancer), mock.patch.object(acces, "_garde", True), mock.patch.object(maj, "CLE", PUBLIQUE)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(lambda: [x.wait(10) for x in self.lances])

    def notes(self, quoi):
        for x in self.lances:
            x.wait(10)
        fichier = self.d / quoi
        return [json.loads(x) for x in fichier.read_text("utf-8").splitlines()] if fichier.exists() else []

    def test_pannes(self):
        self.assertEqual(acces.demander("pannes"), {"pannes": {"a.dmp": "NVIDIA (x.sys)"}})
        d = Droits("VigieTest")
        d.garde = True
        self.assertEqual(d.lire_pannes(), {"a.dmp": "NVIDIA (x.sys)"})
        d.garde, d.pannes = False, {"b.dmp": "x"}
        self.assertEqual((d.lire_pannes(), len(self.lances)), ({"b.dmp": "x"}, 2))

    def test_ordre_inconnu(self):
        debut = time.monotonic()
        self.assertEqual((acces.demander("effacer"), acces.demander("pannes", "de trop")), (None, None))
        self.assertLess(time.monotonic() - debut, 5)
        self.assertTrue(acces._garde)  # elle a répondu présente : l'accès reste

    def test_tache_disparue(self):
        with mock.patch.object(acces, "lancer", side_effect=OSError):
            self.assertEqual((acces.demander("pannes"), acces._garde), (None, False))

    def test_corrections(self):
        demandes = [("essai", "é & 1|2"), ("correctifs", "3"), ("correctifs", "4"), ("depart", "a"), ("inconnu", "1")]
        r = acces.demander("corriger", *corrections._en_mots(demandes))
        self.assertEqual(corrections._refusees(demandes, r["code"]), {*demandes[2:]})  # couper Windows Update, les programmes de tous les comptes : jamais sans Windows
        self.assertEqual(self.notes("mis"), [["essai", "é & 1|2"], ["correctifs", "3"]])

    def test_retirer(self):
        (self.d / "Vigie/S-1-5-7/groupe").touch()
        self.assertTrue(acces.retirer())
        self.assertEqual((self.notes("supprime"), self.notes("groupe"), (self.d / "Vigie").exists()), (["Vigie S-1-5-7"], [["non", "S-1-5-7"]], False))

    def test_mesures(self):
        d = Droits("VigieTest")
        d.garde = True
        with mock.patch.object(acces, "tenir_a_jour") as tenir:
            d.veiller(False)
            self.assertEqual((d.etat, d.visible, self.lances), (FERME, OUVERT, []))  # rien ne tourne quand personne ne regarde
            d.regarde = True
            d.veiller(False)
            self.suivre(lambda: tenir.called)
            self.assertEqual((d.etat, d.visible, tenir.call_args.args[0]["version"]), (OUVERT, OUVERT, "3.8.0"))
            with mock.patch.object(droits, "GARDER_S", 0):
                self.suivre(lambda: d.etat == FERME)  # plus utile : il s'arrête, sans que l'accès soit perdu
            self.assertEqual((d.visible, self.lances[0].wait(5)), (OUVERT, acces.FAIT))
            d.veiller(False)
            self.assertEqual((d.etat, len(self.lances)), (FERME, 1))  # pas deux fois de suite
            d.lance -= droits.RELANCER_S
            d.veiller(False)
            self.suivre(lambda: d.etat == OUVERT)
            d.fermer()

    def suivre(self, fini):
        limite = time.monotonic() + 10
        while not fini() and time.monotonic() < limite:
            time.sleep(0.01)
        self.assertTrue(fini())

    def renouveler(self, version="3.9.0", cle=PRIVEE, **change):
        source = self.ecrire(self.d / "neuve", {**EN_LIGNE, "_internal/droits.pyc": b"neuf"})
        liste, _ = fabriquer.lister(source, {}, version)
        annonce = signer.annoncer(source / "Vigie.exe", version, [], cle, liste)
        self.ecrire(source, {x.replace("_internal_", "_internal/").replace("_pyc", ".pyc"): y for x, y in change.items()})
        with mock.patch.object(acces, "ici", lambda: source), mock.patch.object(acces, "_signes", lambda: (annonce, liste)):
            return acces.renouveler()

    def test_se_remplace(self):
        self.assertTrue(self.renouveler())
        ((identite, compte, recus),) = self.notes("range")
        self.assertEqual((identite, compte, sorted(recus), bytes.fromhex(recus["_internal/droits.pyc"])), ("Vigie", "S-1-5-7", GARDES, b"neuf"))

    def test_ne_prend_que_ce_qui_est_signe(self):
        self.assertFalse(self.renouveler(cle=signer.creer()[0]))
        self.assertFalse(self.renouveler("3.8.0"))  # la même, ou une plus ancienne
        self.assertFalse(self.renouveler(_internal_droits_pyc=b"faux"))  # même taille, autre contenu
        self.assertFalse(self.renouveler(_internal_droits_pyc=b"trop long"))
        self.assertEqual(self.notes("range"), [])


class Fenetre(Essai):
    def test_accord(self):
        for code, raison in ((acces.FAIT, ""), (1, ECHEC)):
            vus = []

            def lancer(programme, options, fenetre):
                vus.append((options.split()[-2:], fenetre))
                return subprocess.Popen([sys.executable, "-c", f"raise SystemExit({code})"])._handle.Detach(), ""

            with mock.patch.object(droits, "lancer_en_administrateur", lancer), mock.patch.object(acces, "_garde", None):
                self.assertEqual((acces.autoriser(5), acces._garde), (raison, not raison))
            self.assertEqual(vus, [(["--autoriser", demarrage.IDENTITE], 5)])
        with mock.patch.object(droits, "lancer_en_administrateur", lambda *_: (None, REFUSE)), mock.patch.object(acces, "_garde", None):
            self.assertEqual((acces.autoriser(), acces.garde()), (REFUSE, False))

    def test_garde(self):
        with mock.patch.object(acces, "_programmes", lambda: self.d):
            for present in (False, True):
                with mock.patch.object(acces, "_garde", None):
                    self.assertEqual(acces.garde(), present)
                self.ecrire(acces.abri(demarrage.IDENTITE, MOI), {acces.PRETE: b""})

    def test_ce_qu_il_y_a_a_recopier(self):
        with mock.patch.object(maj, "RACINE", self.d):
            self.assertIsNone(acces.ici())
            fabriquee = self.ecrire(self.d / "build/sortie/Vigie", {"Vigie.exe": b""})
            self.assertIsNone(acces.ici())  # fabriquée avant la copie protégée : elle ouvrirait sa fenêtre
            self.ecrire(fabriquee, FICHIERS)
            self.assertEqual(acces.ici(), fabriquee)

    def test_tenir_a_jour(self):
        source = self.ecrire(self.d / "source", FICHIERS)
        ici = acces.empreinte(source)
        with mock.patch.object(maj, "VERSION", "3.10.0"), mock.patch.object(maj, "_a_part") as a_part, mock.patch.object(acces, "ici", lambda: source), mock.patch.object(acces, "_a_jour", acces.threading.Lock()):
            for version, copie, attendu in (("3.10.0", "autre", 0), ("3.11.0", "autre", 0), ("3.9.0", ici, 0), ("3.9.0", "autre", 1), ("3.9.0", "autre", 1)):  # une seule fois
                acces.tenir_a_jour({"version": version, "copie": copie})
                self.assertEqual(a_part.call_count, attendu, (version, copie))
        with mock.patch.object(acces, "ici", lambda: None):
            acces.tenir_a_jour({"version": "0.0.1", "copie": "autre"})

    def test_signes(self):
        source = self.ecrire(self.d / "source", EN_LIGNE)
        liste, _ = fabriquer.lister(source, {}, "3.9.0")
        annonce = signer.annoncer(source / "Vigie.exe", "3.9.0", [], PRIVEE, liste)
        dossier = self.ecrire(self.d / "build/en-ligne", {maj.ANNONCE: annonce, maj.LISTE: liste})
        with mock.patch.multiple(maj, RACINE=self.d, CLE=PUBLIQUE, VERSION="3.9.0", _telecharger=mock.DEFAULT) as faux:
            self.assertEqual((acces._signes(), faux["_telecharger"].called), ((annonce, liste), False))
            (dossier / maj.LISTE).write_bytes(b"d'une autre")
            faux["_telecharger"].side_effect = lambda adresse, _: adresse.rsplit("/", 2)[1:]
            self.assertEqual(acces._signes(), (["v3.9.0", maj.ANNONCE], ["v3.9.0", maj.LISTE]))


class Planificateur(Essai):
    def test_vraie_tache(self):
        """Créée, lancée avec son ordre puis supprimée, sur une tâche d'essai et sans aucun droit."""
        nom, vu = f"VigieTests{os.getpid()}", self.d / "vu"
        fiche = acces.ficher(Path(sys.executable).with_name("pythonw.exe"), f'-c "import sys; open(sys.argv[1], \'w\').write(sys.argv[2])" "{vu}" $(Arg0)', MOI, "<LogonType>InteractiveToken</LogonType>")
        with acces.Taches() as t:
            with self.assertRaises(OSError):
                t.lancer(nom, "x")
            t.enregistrer(nom, fiche, acces.PERMIS.format(MOI) + f"(A;;FA;;;{MOI})", 3)
            try:
                t.lancer(nom, "5b22")
                limite = time.monotonic() + 10
                while not (vu.exists() and vu.read_text()) and time.monotonic() < limite:
                    time.sleep(0.02)
            finally:
                t.supprimer(nom)
            self.assertEqual(vu.read_text(), "5b22")
            with self.assertRaises(OSError):
                t.lancer(nom, "x")


if __name__ == "__main__":
    unittest.main()
