import ctypes
import json
import os
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

import droits
from droits import ABSENT, ADMINISTRATEURS, ATTENTE, BIENTOT, DONNE, ECHEC, FERME, JOURNAL, OUVERT, REFUSE, SANS_EFFET, Droits, pannes, suspects
from performances import Etat, Resume
from plantages import analyser
from programmes import Programmes

NOYAU, CARTE, BUS = 0xFFFFF80000000000, 0xFFFFF80010000000, 0xFFFFF80020000000


def fichier_de_panne(code, parametres, pile=(), memoire=()):
    """Petit fichier d'écran bleu avec trois pilotes. `memoire` : (adresse, octets) gardés."""
    x = bytearray(0x8000)
    x[:8] = b"PAGEDU64"
    struct.pack_into("<I4x4Q", x, 0x38, code, *parametres)
    struct.pack_into("<4I", x, 0x2028, 0x3000, 8 * len(pile), 0x4000, 3)
    struct.pack_into(f"<{len(pile)}Q", x, 0x3000, *pile)
    for i, (nom, base) in enumerate((("ntoskrnl.exe", NOYAU), ("carte.sys", CARTE), ("bus.sys", BUS))):
        texte = 0x5000 + 0x100 * i
        struct.pack_into("<I", x, 0x4000 + 0xA8 * i, texte)
        struct.pack_into("<Q", x, 0x4000 + 0xA8 * i + 0x38, base)
        struct.pack_into("<I", x, 0x4000 + 0xA8 * i + 0x48, 0x10000)
        struct.pack_into("<I", x, texte, len(nom))
        x[texte + 4 : texte + 4 + 2 * len(nom)] = nom.encode("utf-16-le")
    struct.pack_into("<2I", x, 0x2078, 0x6000, len(memoire))
    ou = 0x6800
    for i, (adresse, octets) in enumerate(memoire):
        struct.pack_into("<Q2I", x, 0x6000 + 16 * i, adresse, ou, len(octets))
        x[ou : ou + len(octets)] = octets
        ou += len(octets)
    return bytes(x)


class EcransBleus(unittest.TestCase):
    def test_adresse_en_faute_puis_pile(self):
        self.assertEqual(suspects(fichier_de_panne(0xD1, (0, 0, 0, CARTE + 5), [NOYAU + 9, BUS + 1])), ["carte.sys", "ntoskrnl.exe", "bus.sys"])
        self.assertEqual(suspects(fichier_de_panne(0xEF, (0, 0, 0, 0), [7, NOYAU + 9])), ["ntoskrnl.exe"])

    def test_mise_en_veille_bloquee(self):
        appareil, pilote, demande = 0xFFFFE00000001000, 0xFFFFE00000002000, 0xFFFFE00000003000
        x = bytearray(0xD0 + 0x48)
        x[0x42:0x44] = 1, 1
        struct.pack_into("<Q", x, 0xD0 + 0x28, appareil)
        memoire = [(demande, bytes(x)), (appareil, struct.pack("<2Q", 0, pilote)), (pilote, bytes(0x18) + struct.pack("<Q", CARTE))]
        self.assertEqual(suspects(fichier_de_panne(0x9F, (3, 0, 0, demande), [NOYAU], memoire)), ["carte.sys", "ntoskrnl.exe"])

    def test_fichier_abime(self):
        bon = fichier_de_panne(0xD1, (0, 0, 0, CARTE))
        for x in (b"", b"PAGEDU64", b"\0" * 9000, bon[:0x4100]):
            suspects(x)

    def test_pannes(self):
        with tempfile.TemporaryDirectory() as d:
            for nom, x in (("A.dmp", fichier_de_panne(0xD1, (0, 0, 0, NOYAU + 1), [CARTE])), ("b.dmp", b"PAGEDU64"), ("c.txt", b"")):
                with open(os.path.join(d, nom), "wb") as f:
                    f.write(x)
            fabricant = {"carte.sys": "NVIDIA Corporation", "ntoskrnl.exe": "Microsoft Corporation"}.get
            self.assertEqual(pannes(d, fabricant), {"a.dmp": "NVIDIA Corporation (carte.sys)"})
        self.assertEqual(pannes(r"C:\nulle\part"), {})

    def test_dans_l_ecran_plantages(self):
        x = ["plantage", "2026-12-20T10:00:00", "Microsoft-Windows-WER-SystemErrorReporting", "1001", "0x0000009f (0x3)", r"C:\Windows\Minidump\122026-1-01.dmp"]
        self.assertIn("en cause : NVIDIA (x.sys)", analyser([x], pilotes={"122026-1-01.dmp": "NVIDIA (x.sys)"}, maintenant=__import__("datetime").datetime(2026, 12, 23)).lignes[0].detail)


class Tube(unittest.TestCase):
    def attendre(self, d):
        fin = time.monotonic() + 10
        while d.etat == droits.ATTENTE and time.monotonic() < fin:
            time.sleep(0.05)
        return d.etat

    def test_refus(self):
        d = Droits(lancer=lambda *_: (None, REFUSE))
        d.demander()
        self.assertEqual(self.attendre(d), REFUSE)

    def test_vrai_lecteur_sans_droits(self):
        lances = []

        def lancer(programme, options, _):
            lances.append(subprocess.Popen(f'"{programme}" {options}'))
            return int(lances[0]._handle), ""

        d = Droits("VigieTest", lancer)
        d.demander()
        self.assertEqual(self.attendre(d), OUVERT)
        time.sleep(0.3)
        d.fermer()
        self.assertEqual((d.etat, lances[0].wait(5)), (FERME, 0))

    def test_lecteur_qui_meurt(self):
        lances = []

        def lancer(programme, *_):
            lances.append(subprocess.Popen([programme, "-c", "pass"]))
            return int(lances[0]._handle), ""

        d = Droits(lancer=lancer)
        d.demander()
        self.assertEqual(self.attendre(d), ECHEC)
        lances[0].wait()

    def test_messages(self):
        d = Droits()
        d._recevoir(json.loads('{"images":{"12":[6.9,7.0]},"tcp":{"12":[500,"C:\\\\jeu.exe"]}}'))
        self.assertEqual((d.images, d.tcp), ({12: [6.9, 7.0]}, {12: (500, "C:\\jeu.exe")}))


    def test_accord_pour_de_bon(self):
        """Le même accord de Windows, avec une demande de plus."""
        vues = []
        for toujours in (False, True):
            d = Droits("VigieTest", lambda _, options, __: (vues.append(options.split("--mesures-admin ")[1].split()), (None, REFUSE))[1])
            d.demander(toujours=toujours)
            self.attendre(d)
        self.assertEqual([x[1:] for x in vues], [["VigieTest"], ["VigieTest", "toujours"]])

    def test_le_lecteur_donne_l_accord(self):
        nom = f"Vigie-{'0' * 32}"
        for demande, attendu in (((nom, "VigieTest"), 0), ((nom, "VigieTest", "toujours"), 1), ((nom, "VigieTest", "autre"), 0), (("x", "VigieTest", "toujours"), 0), ((nom, "a b", "toujours"), 0)):
            for refus in (None, OSError("refusé")):
                with mock.patch.object(droits, "accorder", side_effect=refus) as accorder, mock.patch.object(droits, "_k") as k:
                    k.CreateFileW.return_value = droits._INVALIDE  # la fenêtre n'écoute pas : il s'arrête là
                    droits.servir(*demande)
                self.assertEqual(accorder.call_args_list, [mock.call("oui")] * attendu, demande)
                self.assertEqual(k.CreateFileW.called, demande[2:] != ("autre",) and demande[0] == nom and " " not in demande[1])  # refusé ou non, il lit


MOI = b"moi"


class Accord(unittest.TestCase):
    """Compter les images sans accès complet. Rien ici ne touche au vrai groupe de Windows."""

    def setUp(self):
        self.groupe, self.jeton, self.lectures = [], set(), 0

        def membres():
            self.lectures += 1
            return self.groupe

        for nom, faux in (("_mon_identifiant", lambda: MOI), ("_membres", membres), ("_dans_le_jeton", lambda g: g in self.jeton), ("_Images", self.compter)):
            mock.patch.object(droits, nom, faux).start()
        self.addCleanup(mock.patch.stopall)
        self.d, self.compteurs, self.lecture = Droits("VigieTest"), [], 1

    def compter(self, nom):
        self.compteurs.append(x := mock.Mock(nom=nom, lecture=self.lecture, **{"prendre.return_value": {7: [8.3]}}))
        return x

    def test_etats(self):
        for groupe, jeton, attendu in (
            ([], (), ABSENT),
            ([b"autre"], (), ABSENT),
            ([MOI], (), BIENTOT),
            ([MOI], (JOURNAL,), DONNE),
            ([], (JOURNAL,), ABSENT),  # retiré dans Optimisation : Windows ne le verra qu'au prochain démarrage, Vigie s'arrête tout de suite
            ([], (ADMINISTRATEURS,), DONNE),  # Windows réglé pour ne jamais demander
        ):
            self.groupe, self.jeton = groupe, set(jeton)
            self.assertEqual((self.d.accord, droits.bientot()), (attendu, attendu == BIENTOT), (groupe, jeton))

    def test_compte_pendant_la_partie(self):
        self.groupe, self.jeton = [MOI], {JOURNAL}
        self.assertEqual([self.d.images_de(x) for x in (None, 7, 7, 8)], [None, [8.3], [8.3], None])
        (c,) = self.compteurs
        self.assertNotEqual(c.nom, "VigieTest")  # celui du second programme : l'un arrêterait l'autre
        self.assertFalse(c.arreter.called)
        self.assertIsNone(self.d.images_de(None))
        self.assertTrue(c.arreter.called)
        self.d.images_de(7)
        self.assertEqual(len(self.compteurs), 2)

    def test_sans_accord_rien_ne_se_lance(self):
        for self.groupe in ([], [MOI]):
            self.assertEqual([self.d.images_de(x) for x in (7, 7, None, 7)], [None] * 4)
        self.assertEqual(self.compteurs, [])
        self.d.images_de(None)
        self.lectures = 0
        for _ in range(60):
            self.d.images_de(7)
        self.assertLess(self.lectures, 3)  # Windows n'est interrogé qu'au début de la partie

    def test_l_acces_complet_prend_le_relais(self):
        self.groupe, self.jeton = [MOI], {JOURNAL}
        self.d.images_de(7)
        self.d.etat, self.d.images = OUVERT, {7: [6.9]}
        self.assertEqual((self.d.images_de(7), self.compteurs[0].arreter.called), ([6.9], True))
        self.d.etat, self.d.images = FERME, {}
        self.assertEqual((self.d.images_de(7), len(self.compteurs)), ([8.3], 2))

    def test_windows_refuse_quand_meme(self):
        """On retrouve alors le bouton d'avant, au lieu de promettre et de ne rien compter."""
        self.groupe, self.jeton, self.lecture = [MOI], {JOURNAL}, None
        self.assertEqual([self.d.images_de(x) for x in (7, 7, None, 7)], [None] * 4)
        self.assertEqual((self.d.accord, len(self.compteurs), self.compteurs[0].arreter.called), (SANS_EFFET, 1, True))


class Garde(unittest.TestCase):
    """L'accès donné une fois pour toutes. La vraie copie et son tube sont dans test_acces.py."""

    def test_autoriser(self):
        for raison, visible in (("", OUVERT), (REFUSE, REFUSE), (ECHEC, ECHEC), (OSError, ECHEC)):
            d, suite = Droits("VigieTest"), threading.Event()

            def autoriser(fenetre):
                suite.wait(5)
                if raison is OSError:
                    raise raison
                return raison

            with mock.patch("acces.autoriser", side_effect=autoriser) as demandee:
                d.autoriser(5)
                d.autoriser(5)  # un second clic ne demande pas deux fois
                self.assertEqual(d.visible, ATTENTE)
                suite.set()
                while d.en_cours:
                    time.sleep(0.01)
            self.assertEqual((d.visible, d.garde, d.etat, demandee.call_args_list), (visible, not raison, FERME, [mock.call(5)]))

    def test_deja_ouvert_pour_cette_fois(self):
        """Le garder ne referme rien, même si Windows refuse."""
        d = Droits("VigieTest")
        d.etat, d.en_cours = OUVERT, True
        self.assertEqual(d.visible, OUVERT)
        d.en_cours, d.refus = False, REFUSE
        self.assertEqual(d.visible, OUVERT)

    def test_retirer(self):
        for encore in (False, True):
            d, vus = Droits("VigieTest"), []
            d.garde, d.fil = True, mock.Mock(join=lambda _: vus.append(d._au_repos()))
            with mock.patch("acces.retirer", side_effect=lambda: vus.append(d.en_cours)), mock.patch("acces.garde", lambda: encore), mock.patch("acces.lancer") as lancer:
                d.retirer()
                self.assertEqual((vus, d.garde, d.en_cours, d.rend, d.visible), ([True, True], encore, False, False, OUVERT if encore else FERME))
                d.rend = True
                d.veiller(True)
                self.assertFalse(lancer.called)  # rien ne redémarre pendant qu'il s'en va

    def test_tache_disparue(self):
        """Supprimée à la main, ou arrêtée par un antivirus : l'accès redevient limité, et se redemande."""
        d = Droits("VigieTest")
        d.garde = True
        with mock.patch("acces.lancer", side_effect=OSError):
            d.veiller(True)
            d.fil.join(5)
        self.assertEqual((d.garde, d.visible), (False, ECHEC))


class Demande(unittest.TestCase):
    def test_visible_ou_non(self):
        """L'installateur d'un autre s'affiche ; la partie de Vigie qui a des droits n'a rien à montrer. `shell32` est faux : Windows ne demande rien."""
        vus, vraie = [], ctypes.WinDLL

        def lancer(x):
            vus.append((x._obj.verbe, x._obj.fichier, x._obj.montrer))
            x._obj.processus = 7
            return True

        with mock.patch.object(ctypes, "WinDLL", lambda nom, **options: mock.Mock(ShellExecuteExW=lancer) if nom == "shell32" else vraie(nom, **options)):
            for visible, montrer in ((False, 0), (True, 1)):
                self.assertEqual(droits.lancer_en_administrateur("x.exe", "", visible=visible), (7, ""))
                self.assertEqual(vus.pop(), ("runas", "x.exe", montrer))


class Groupe(unittest.TestCase):
    def test_vraies_lectures(self):
        self.assertTrue(droits._nom_du_groupe())
        self.assertEqual(droits._identifiant_de_la_seance(), droits._mon_identifiant())
        self.assertIn(droits.accorde(), ("oui", "non"))
        self.assertIn(Droits().accord, (ABSENT, BIENTOT, DONNE))
        with mock.patch.object(droits, "JOURNAL", ADMINISTRATEURS):  # un groupe qui a toujours au moins un compte : le numéro 500
            membres = droits._membres()
        self.assertIn(500, [struct.unpack("<I", x[-4:])[0] for x in membres])
        self.assertEqual({len(x) for x in membres} - {8 + 4 * n for n in range(1, 16)}, set())

    def test_accorder(self):
        """Seulement ce compte, seulement dans ce groupe. `netapi32` est faux : le vrai groupe ne bouge pas."""
        faits, vraie = [], ctypes.WinDLL

        def changer(quoi):
            def faire(serveur, groupe, niveau, membres, combien):
                adresse = ctypes.c_void_p.from_address(ctypes.addressof(membres._obj)).value
                faits.append((quoi, groupe, droits._identifiant(adresse), combien))
                return self.code

            return faire

        faux = mock.Mock(NetLocalGroupAddMembers=changer("mettre"), NetLocalGroupDelMembers=changer("oter"))
        # L'accord a pu être donné avec le mot de passe d'un autre compte : c'est celui devant l'écran qui compte.
        devant = droits._mon_identifiant()[:-4] + struct.pack("<I", 1007)
        with mock.patch.object(droits, "_identifiant_de_la_seance", lambda: devant), mock.patch.object(ctypes, "WinDLL", lambda nom, **options: faux if nom == "netapi32" else vraie(nom, **options)):
            for valeur, quoi, permis in (("oui", "mettre", (0, 1378)), ("non", "oter", (0, 1377))):  # déjà fait : très bien aussi
                for self.code in (0, 1377, 1378, 5):
                    faits.clear()
                    try:
                        droits.accorder(valeur)
                        reussi = True
                    except OSError:
                        reussi = False
                    self.assertEqual((reussi, faits), (self.code in permis, [(quoi, droits._nom_du_groupe(), devant, 1)]), (valeur, self.code))


class FausseTrace:
    """Ce que Windows ferait d'une écoute permise."""

    def __init__(self, demarrer=0, activer=0):
        self.codes, self.arret, self.ordres, self.fermee = (demarrer, activer), threading.Event(), [], False
        self.sessions = {}  # {nom: marque}
        self.OpenTraceW = mock.Mock(side_effect=self._ouvrir)

    def ControlTraceW(self, session, nom, reglages, ordre):
        self.ordres.append((session.value, nom, ordre))
        if nom not in self.sessions:
            return 4201
        if ordre == 0:
            reglages[24:40] = self.sessions[nom]
        else:
            del self.sessions[nom]
            self.arret.set()
        return 0

    def StartTraceW(self, session, nom, reglages):
        if not self.codes[0]:
            session._obj.value = 5  # toujours le même : Windows redonne le numéro d'une session finie
            self.sessions[nom] = reglages[24:40]
        return self.codes[0]

    def EnableTraceEx2(self, *_):
        return self.codes[1]

    def _ouvrir(self, journal):
        self.appeler = ctypes.WINFUNCTYPE(None, ctypes.c_void_p)(struct.unpack_from("<Q", journal, 424)[0])
        return 9

    def ProcessTrace(self, *_):
        for processus, t in ((7, 1_000_000), (7, 1_083_333), (8, 1_100_000), (7, 1_166_667), (7, 1_250_000), (7, 1_333_333), (7, 1_416_667)):
            evenement = ctypes.create_string_buffer(struct.pack("<12xIq", processus, t), 112)
            self.appeler(ctypes.addressof(evenement))
        self.arret.wait(10)

    def CloseTrace(self, lecture):
        self.fermee = lecture.value == 9


class Ecoute(unittest.TestCase):
    def ouvrir(self, trace):
        with mock.patch.object(ctypes, "WinDLL", lambda *_: trace):
            return droits._Images("VigieTest-images")

    def test_compter_puis_arreter(self):
        trace = FausseTrace()
        x = self.ouvrir(trace)
        fin = time.monotonic() + 5
        while len(x.recues) < 7 and time.monotonic() < fin:
            time.sleep(0.005)
        self.assertEqual(x.prendre(), {7: [8.33, 8.33, 8.33, 8.33, 8.33]})  # l'autre programme n'a envoyé qu'une image
        self.assertEqual(x.prendre(), {})
        self.assertEqual(trace.ordres, [(0, "VigieTest-images", 1)])  # ce qu'un arrêt brutal aurait laissé
        x.arreter()
        for fil in threading.enumerate():
            if fil.name.endswith("(_ecouter)"):
                fil.join(5)
        self.assertEqual((trace.sessions, trace.fermee, x._noter), ({}, True, None))

    def test_refuse(self):
        for trace, a_arreter in ((FausseTrace(5), False), (FausseTrace(0, 5), True)):
            x = self.ouvrir(trace)
            x.arreter()
            self.assertEqual((x.lecture, x.prendre(), trace.arret.is_set(), trace.OpenTraceW.called), (None, {}, a_arreter, False))

    def test_n_arrete_que_sa_session(self):
        """Vu en vrai : le numéro gardé était devenu celui de l'anti-triche d'un jeu. L'arrêter a planté le PC."""
        trace = FausseTrace(0, 5)
        ancienne = self.ouvrir(trace)
        nouvelle = self.ouvrir(trace)  # prend la place de l'ancienne, avec le même numéro
        self.assertEqual(ancienne.session.value, nouvelle.session.value)
        ancienne.arreter()
        self.assertEqual(list(trace.sessions), ["VigieTest-images"])
        nouvelle.arreter()
        self.assertEqual(trace.sessions, {})
        trace.sessions["Anti-triche"] = bytes(16)  # reprend le numéro
        nouvelle.arreter()
        self.assertEqual(list(trace.sessions), ["Anti-triche"])
        self.assertEqual({numero for numero, _, _ in trace.ordres}, {0})  # jamais par le numéro


class Mesures(unittest.TestCase):
    def test_images_par_seconde(self):
        e = Etat(10, None, 50, 60, 0, 50, 85, None, None, images=[10.0] * 98 + [50.0] * 2)
        r = Resume([e] * 5)
        self.assertEqual((r.cadence, r.cadence_basse, r.souvent), (93, 20, "93 (100 %)"))
        self.assertEqual(Resume([e._replace(images=None)]).cadence, None)
        self.assertEqual(Resume([e._replace(images=[5000.0] * 90)]).cadence, None)

    def test_telechargement_exact(self):
        p = Programmes()
        p._compteurs = lambda: {4: 1}
        p.noms = {"steam": "Steam"}
        p.relever(0, (0, 0), {9: (100, "steam")})
        self.assertEqual(p.relever(1, (6_250_000, 0), {9: (5_000_100, "steam")}), ("Steam", 40.0))


if __name__ == "__main__":
    unittest.main()
