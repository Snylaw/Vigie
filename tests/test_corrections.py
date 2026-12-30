import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import winreg
from ctypes import wintypes
from unittest import mock
from urllib.parse import quote

import corrections as c
import droits
from moteur import Journal

ESSAI = rf"Software\Vigie-essai-{os.getpid()}"  # ce que ces tests prennent pour les réglages du PC


class Base(unittest.TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.journal = Journal(dossier.name)
        mock.patch.object(c, "MACHINE", winreg.CreateKey(winreg.HKEY_CURRENT_USER, ESSAI)).start()
        self.addCleanup(self.ranger)

    def ranger(self):
        c.MACHINE.Close()
        mock.patch.stopall()

        def effacer(chemin):
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, chemin) as cle:
                for _ in range(winreg.QueryInfoKey(cle)[0]):
                    effacer(rf"{chemin}\{winreg.EnumKey(cle, 0)}")
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, chemin)

        effacer(ESSAI)

    def ecrire(self, chemin, nom, valeur, genre=winreg.REG_DWORD):
        with winreg.CreateKeyEx(c.MACHINE, chemin) as cle:
            if valeur is not None:
                winreg.SetValueEx(cle, nom, 0, genre, valeur)

    def lu(self, chemin, nom):
        with winreg.OpenKey(c.MACHINE, chemin) as cle:
            try:
                return winreg.QueryValueEx(cle, nom)[0]
            except FileNotFoundError:
                return None

    def comme_administrateur(self):
        """Le second programme tourne ici même, avec exactement ce que Windows lui aurait transmis."""
        self.demandes = []

        def lancer(demandes):
            self.demandes.append([f"{cle}={quote(v, safe='')}" for cle, v in demandes])
            code = c.servir(self.demandes[-1])
            return {x for i, x in enumerate(demandes) if code & 1 << i}, ""

        mock.patch.object(c, "en_administrateur", lancer).start()


GPU = c._SYSTEME + r"\Control\GraphicsDrivers"


class TestAdministrateur(Base):
    def test_liste_fermee(self):
        """En administrateur, rien d'autre que les clés et les valeurs prévues ne passe."""
        with mock.patch.object(c, "_commande") as faite, mock.patch.dict(c.CORRECTIONS, {"images": c.CORRECTIONS["images"]._replace(mettre=c._commande)}):
            refusees = ["inconnu=1", "processeur=100%2B2", "planification=3", "planification=2 ", "planification=2%0A", "echange=C%3A%5Cautre.exe", "partage=Lan%3B calc", "trim=0 %26 calc", "bios=non", "bios", "", "correctifs=0", "limite=absent%2B1", "images=S-1-5-32-544", "images="]
            self.assertEqual(c.servir(refusees), c.RECU | 2 ** len(refusees) - 1)
        self.assertFalse(faite.called)

    def test_valeurs_acceptees(self):
        """Tout ce que Vigie peut lire sur un PC doit pouvoir y être remis."""
        for cle, valeurs in {
            "planification": ("absent", "1", "2"), "echange": (r"?:\pagefile.sys", r"C:\pagefile.sys 4096 8192", r"C:\pagefile.sys 0 0|D:\pagefile.sys 1024 2048", "aucun", "absent", r"c:\pagefile.sys"), "trim": ("0", "1"), "horloge": ("oui", "non"),
            "partage": ("Lan", "Internet", "CdnOnly"), "reception": ("Normal", "Disabled", "HighlyRestricted"), "prechargement": ("2+3", "4+0", "3+absent"), "cache": ("absent", "0", "1"), "correctifs": ("4", "3", "2"), "gsync_commun": ("absent", "0", "1", "2"), "limite": ("absent", "60"), "images": ("oui", "non"),
        }.items():  # fmt: skip
            for v in valeurs:
                self.assertTrue(re.fullmatch(c.CORRECTIONS[cle].permis, v), (cle, v))
        for cle, x in c.CORRECTIONS.items():
            if x.permis:
                self.assertTrue(re.fullmatch(x.permis, x.voulu), cle)

    def test_dit_lesquelles_ont_echoue(self):
        self.ecrire(GPU, "HwSchMode", None)
        # La 2e clé n'existe pas sur ce faux PC, la 4e est inconnue.
        self.assertEqual(c.servir(["planification=2", "cache=0", "planification=1", "autre=1"]), c.RECU | 0b1010)
        self.assertEqual(self.lu(GPU, "HwSchMode"), 1)

    def test_vrai_second_programme(self):
        """Lancé pour de vrai, sans les droits : son code de fin revient jusqu'ici."""

        def lancer(programme, options, fenetre):
            p = subprocess.Popen(f'"{programme}" {options}', creationflags=subprocess.CREATE_NO_WINDOW)
            self.addCleanup(p.wait, 30)
            noyau = c._k
            noyau.DuplicateHandle.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, c.ctypes.c_void_p, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            noyau.GetCurrentProcess.restype = wintypes.HANDLE
            copie = wintypes.HANDLE()
            noyau.DuplicateHandle(noyau.GetCurrentProcess(), int(p._handle), noyau.GetCurrentProcess(), c.ctypes.byref(copie), 0, False, 2)
            return copie.value, ""

        with mock.patch.object(droits, "lancer_en_administrateur", lancer):
            self.assertEqual(c.en_administrateur([("inconnu", "é & 1|2"), ("planification", "9")]), ({("inconnu", "é & 1|2"), ("planification", "9")}, ""))

    def test_refus_ou_panne(self):
        with mock.patch.object(droits, "lancer_en_administrateur", lambda *_: (None, droits.REFUSE)):
            self.assertEqual(c.en_administrateur([("trim", "0")]), ({("trim", "0")}, droits.REFUSE))
        # Un programme qui s'arrête sans avoir rien essayé rend 0 ou 1, jamais notre marque.
        with mock.patch.object(droits, "lancer_en_administrateur", lambda *_: (subprocess.Popen([sys.executable, "-c", ""])._handle.Detach(), "")):
            self.assertEqual(c.en_administrateur([("trim", "0")]), ({("trim", "0")}, droits.ECHEC))

    def test_acces_garde(self):
        """La copie protégée fait tout ce qu'elle sait faire ; le reste passe par Windows, et seulement le reste."""
        trim, limite, bios, coupe, depart = ("trim", "0"), ("limite", "60"), ("bios", "oui"), ("correctifs", "4"), ("depart", "Run\tx\tnon")
        accords = []

        def avec_accord(demandes, _):
            accords.append(demandes)
            return set(), ""

        with mock.patch.object(c.acces, "garde", lambda: True), mock.patch.object(c, "_avec_accord", avec_accord), mock.patch.object(c.acces, "demander") as copie:
            for demandes, code, refusees, demandees in (
                ([trim, limite], c.RECU, set(), []),
                ([trim, limite], c.RECU | 0b10, set(), [[limite]]),  # elle est plus ancienne, ou le pilote refuse hors de la séance
                ([bios], c.RECU | 1, {bios}, []),  # déjà tenté avec tous les droits : Windows ne ferait pas mieux
                ([trim, coupe], None, set(), [[trim, coupe]]),  # l'un des deux affaiblit le PC : un seul accord, pour les deux
                ([depart], None, set(), [[depart]]),
                ([trim], 0, set(), [[trim]]),  # une réponse qui n'en est pas une
            ):
                accords.clear()
                copie.reset_mock()
                copie.return_value = {"code": code}
                self.assertEqual((c.en_administrateur(demandes), accords, copie.called), ((refusees, ""), demandees, code is not None), demandes)
            copie.return_value = None  # elle ne répond pas
            self.assertEqual((c.en_administrateur([trim]), accords[-1]), ((set(), ""), [trim]))

    def test_ce_que_la_copie_protegee_refuse(self):
        with mock.patch.object(c, "_commande") as faite:
            demandes = ["correctifs=4", f"depart={quote('Tache' + chr(9) + chr(92) + 'x' + chr(9) + 'non')}"]
            self.assertEqual((c.servir(demandes, protegee=True), faite.called), (c.RECU | 0b11, False))
            self.assertEqual((c.servir(demandes), faite.called), (c.RECU, True))

    def test_ce_qui_est_annonce(self):
        for garde, un, deux in ((False, c.ACCORD, "Windows te demandera ton accord, puis il faudra redémarrer."), (True, "", "Il faudra redémarrer ensuite.")):
            with mock.patch.object(c.acces, "garde", lambda: garde):
                self.assertEqual((c.ensuite(["trim"]), c.ensuite(["cache"]), c.ensuite(["position"])), (un, deux, ""))

    def test_au_demarrage(self):
        """Un programme lancé pour tous les comptes : une marque dans le registre, ou une tâche planifiée."""
        ordres = []
        refusees = ["Tache\t\\Microsoft\\Windows\\Defrag\tnon", "Tache\t\\a\\..\\Microsoft\\b\tnon", 'Tache\t\\a" /TR "calc\tnon', "Services\tx\tnon", "Run\tx", "Run\tx\t1"]
        demandes = ["Run\tMon Son\tnon", "StartupFolder\tx.lnk\toui", "Tache\t\\Mises à jour\\Truc\tnon", *refusees]
        with mock.patch.object(c, "_commande", lambda *m: ordres.append(m)), mock.patch("lancements.MARQUES", "Marques"), mock.patch("lancements.marquer.__defaults__", (None, "Marques")):
            self.assertEqual(c.servir([f"depart={quote(x)}" for x in demandes]), c.RECU | 0b111111000)
        self.assertEqual(ordres, [("schtasks.exe", "/Change", "/TN", r"\Mises à jour\Truc", "/DISABLE")])
        self.assertEqual([self.lu(rf"Marques\{x}", nom)[0] for x, nom in (("Run", "Mon Son"), ("StartupFolder", "x.lnk"))], [3, 2])

    def test_reparer(self):
        ordres = []

        def commande(*mots, limite_s=60):
            ordres.append((mots[0], limite_s))
            if mots[0] == "Dism.exe":
                raise OSError("pas d'internet")
            return self.dit

        with mock.patch.object(c, "_commande", commande):
            self.dit = ""
            self.assertEqual(c.servir(["windows=reparer", "windows=autre"]), c.RECU | 0b11)
            self.assertEqual(ordres, [("Dism.exe", c.REPARER_S), ("sfc.exe", c.REPARER_S)])  # le second quand même
            for self.dit, code in (("NoErrorsFound", 0), ("ScanNoErrorsFound", 0), ("ScanErrorsFoundAndFixedOnline", 0), ("ScanErrorsFoundNeedSpotFix", 1), ("", 1)):
                self.assertEqual(c.servir(["disque=C"]), c.RECU | code, self.dit)
            ordres.clear()
            self.assertEqual((c.servir(["disque=C;calc", "disque=", "disque=c"]), ordres), (c.RECU | 0b111, []))

    def test_aller_dans_le_bios(self):
        ordres = []

        def commande(*mots):
            ordres.append(mots)
            if len(ordres) == 1:
                raise OSError("203")  # Windows échoue souvent la première fois

        with mock.patch.object(c, "_commande", commande):
            self.assertEqual(c.servir(["bios=oui"]), c.RECU)
        self.assertEqual(ordres, [("shutdown.exe", "/r", "/fw", "/t", "0")] * 2)


class TestEssaiAFermer(unittest.TestCase):
    def test_un_essai_non_confirme_revient_quand_vigie_se_ferme(self):
        remis, minuteur = [], mock.Mock()
        with mock.patch.dict(c._a_garder, {"ecran": ("avant", minuteur)}, clear=True), mock.patch.object(c, "_changer", lambda *x: remis.append(x)):
            c.rendre_les_essais()
            self.assertEqual((remis, c._a_garder), ([("ecran", "avant", 0)], {}))
        minuteur.cancel.assert_called_once()


class TestCorriger(Base):
    def test_corriger_puis_annuler(self):
        self.comme_administrateur()
        self.ecrire(GPU, "HwSchMode", None)
        self.ecrire(c._MEMOIRE, "PagingFiles", [], winreg.REG_MULTI_SZ)
        self.ecrire(c._MEMOIRE, "LargeSystemCache", 1)
        cles = ["planification", "echange", "cache"]
        self.assertEqual(c.corriger(cles, self.journal), (cles, ""))
        self.assertEqual([self.lu(GPU, "HwSchMode"), self.lu(c._MEMOIRE, "PagingFiles"), self.lu(c._MEMOIRE, "LargeSystemCache")], [2, [r"?:\pagefile.sys"], 0])
        self.assertEqual(len(self.demandes), 1)  # un seul accord pour tout
        self.assertEqual((c.faites(self.journal), c.en_attente(self.journal, 60)), (cles, set(cles)))
        self.assertEqual(c.en_attente(self.journal, -5), set())  # Windows a redémarré depuis
        self.assertEqual(c.annuler(cles, self.journal), (cles, ""))
        self.assertEqual([self.lu(GPU, "HwSchMode"), self.lu(c._MEMOIRE, "PagingFiles"), self.lu(c._MEMOIRE, "LargeSystemCache")], [None, [], 1])
        self.assertEqual(c.faites(self.journal), [])

    def test_deja_bon(self):
        """Rien à faire : ni accord demandé, ni « avant » retenu, et « Annuler » n'est pas un échec."""
        self.comme_administrateur()
        self.ecrire(GPU, "HwSchMode", 2)
        self.assertEqual((c.corriger(["planification"], self.journal), self.demandes, self.journal.reglages()), ((["planification"], ""), [], {}))
        self.assertEqual(c.annuler(["planification"], self.journal), (["planification"], ""))

    def test_ne_se_vante_pas(self):
        """Windows dit oui mais ne change rien : ce n'est pas fait."""
        self.ecrire(GPU, "HwSchMode", 1)
        with mock.patch.object(c, "en_administrateur", lambda demandes: (set(), "")):
            self.assertEqual((c.corriger(["planification"], self.journal), self.journal.reglages()), (([], ""), {}))
        with mock.patch.object(c, "en_administrateur", lambda demandes: (set(demandes), droits.REFUSE)):
            self.assertEqual(c.corriger(["planification"], self.journal), ([], droits.REFUSE))

    def test_avec_autre_chose_dans_le_meme_accord(self):
        """« Tout corriger » : Windows ne demande son accord qu'une fois, et ce qu'il refuse ne passe pas pour fait."""
        self.comme_administrateur()
        self.ecrire(GPU, "HwSchMode", 1)
        departs = ("depart", "Run\tUn\tnon"), ("depart", "Run\tDeux\tnon")
        vrai, vues = c.en_administrateur, []

        def lancer(demandes):
            vues.append(demandes)
            return vrai([x for x in demandes if x not in departs])[0] | {departs[1]}, ""

        with mock.patch.object(c, "en_administrateur", lancer):
            self.assertEqual(c.corriger(["planification"], self.journal, departs), (["planification", departs[0]], ""))
        self.assertEqual(vues, [[("planification", "2"), *departs]])
        self.assertEqual(self.lu(GPU, "HwSchMode"), 2)
        self.assertEqual(c.faites(self.journal), ["planification"])  # un programme au démarrage s'annule depuis Démarrage
        # Sans rien d'autre à corriger, l'accord n'est demandé que pour eux.
        with mock.patch.object(c, "en_administrateur", lambda x: (set(x), droits.REFUSE)):
            self.assertEqual(c.corriger([], self.journal, departs), ([], droits.REFUSE))

    def test_accord_de_compter_les_images(self):
        """Il attend l'ouverture de session suivante ; le retirer compte tout de suite."""
        self.comme_administrateur()
        groupe, jeton = ["non"], ["non"]
        vraie = c.CORRECTIONS["images"]
        self.assertEqual((vraie.lire, vraie.mettre), (droits.accorde, droits.accorder))
        mock.patch.dict(c.CORRECTIONS, {"images": vraie._replace(lire=lambda: groupe[0], mettre=lambda v: groupe.__setitem__(0, v))}).start()
        mock.patch.object(droits, "bientot", lambda: groupe[0] == "oui" != jeton[0]).start()
        self.assertEqual(c.corriger(["images"], self.journal), (["images"], ""))
        self.assertEqual((self.demandes, c.faites(self.journal), c.en_attente(self.journal, 60)), ([["images=oui"]], ["images"], {"images"}))
        jeton[0] = "oui"  # éteint puis rallumé : Windows compte encore ce temps comme allumé, mais la session est neuve
        self.assertEqual((c.faites(self.journal), c.en_attente(self.journal, 60)), (["images"], set()))
        self.assertEqual(c.annuler(["images"], self.journal), (["images"], ""))
        self.assertEqual((groupe, c.faites(self.journal), c.en_attente(self.journal, 60)), (["non"], [], set()))

    def test_retenir(self):
        c.retenir("images", "non", self.journal)
        gardees = self.journal.reglages()
        self.assertEqual((gardees["avant_images"], time.time() - int(gardees["quand_images"]) < 5), ("non", True))

    def test_illisible(self):
        """Sans savoir ce qu'il y avait, ne pas y toucher : impossible de revenir en arrière."""
        self.comme_administrateur()
        with mock.patch.dict(c.CORRECTIONS, {"trim": c.CORRECTIONS["trim"]._replace(lire=mock.Mock(side_effect=OSError))}):
            self.assertEqual((c.corriger(["trim"], self.journal), self.demandes), (([], ""), []))

    def test_horloge(self):
        """Windows garde l'ancienne jusqu'au redémarrage : on se fie à sa réponse."""
        self.comme_administrateur()
        ordres = []
        with mock.patch.object(c.oublis, "horloge_lente", lambda: True), mock.patch.object(c, "_commande", lambda *m: ordres.append(m)):
            self.assertEqual(c.corriger(["horloge"], self.journal), (["horloge"], ""))
            c.annuler(["horloge"], self.journal)
        self.assertEqual(ordres, [("bcdedit.exe", "/deletevalue", "{current}", "useplatformclock"), ("bcdedit.exe", "/set", "{current}", "useplatformclock", "true")])

    def test_services(self):
        ordres = []
        chemin = c._SYSTEME + r"\Services\SysMain"
        self.ecrire(chemin, "Start", 4)
        self.ecrire(c._PREFETCH[0], "EnablePrefetcher", 0)

        def commande(*mots):
            ordres.append(mots)
            if mots[1] == "config":
                self.ecrire(chemin, "Start", {"auto": 2, "disabled": 4}[mots[4]])
            else:
                raise OSError("déjà lancé")  # sans gravité

        self.comme_administrateur()
        with mock.patch.object(c, "_commande", commande):
            self.assertEqual(c.corriger(["prechargement"], self.journal), (["prechargement"], ""))
            self.assertEqual((self.lu(*c._PREFETCH), self.journal.reglages()["avant_prechargement"]), (3, "4+0"))
            c.annuler(["prechargement"], self.journal)
        self.assertEqual(ordres, [("sc.exe", "config", "SysMain", "start=", "auto"), ("sc.exe", "start", "SysMain"), ("sc.exe", "config", "SysMain", "start=", "disabled"), ("sc.exe", "stop", "SysMain")])
        self.assertEqual(self.lu(*c._PREFETCH), 0)


class TestSansAdministrateur(Base):
    def test_energie(self):
        """Chaque mode de gestion a ses propres réglages : on revient sur celui qu'on avait changé, même si un autre est choisi depuis."""
        perso = "11111111-2222-3333-4444-555555555555"
        modes = {perso: {c.PLAFOND: 99, c.TURBO: 0, c.SOMMEIL_WIFI: None}, c.NORMAL: {c.PLAFOND: 100, c.TURBO: 2, c.SOMMEIL_WIFI: 0}}
        choisi = [perso]

        def lire(groupe, reglage, mode=None, defaut=False):
            return modes[c.NORMAL if defaut else mode or choisi[0]][reglage]

        with mock.patch.multiple(c, mode_en_cours=lambda: choisi[0], lire_energie=lire, _ecrire_energie=lambda mode, g, r, v: modes[mode].__setitem__(r, int(v))):
            self.assertEqual(c.corriger(["processeur"], self.journal), (["processeur"], ""))
            self.assertEqual((modes[perso][c.PLAFOND], modes[perso][c.TURBO]), (100, 2))
            choisi[0] = c.NORMAL
            self.assertEqual(c.annuler(["processeur"], self.journal), (["processeur"], ""))  # un autre mode est choisi depuis
            self.assertEqual((modes[perso][c.PLAFOND], modes[perso][c.TURBO], modes[c.NORMAL][c.PLAFOND]), (99, 0, 100))
            c.CORRECTIONS["wifi_eco"].mettre(f"None@{perso}")  # un réglage que ce PC n'a pas
            self.assertIsNone(modes[perso][c.SOMMEIL_WIFI])

    def test_sortir_de_l_economie(self):
        self.assertEqual(c._sans_economie(f"{c.ECONOMIE}+"), f"{c.NORMAL}+")  # sans curseur : Windows ancien
        self.assertEqual(c._sans_economie(f"{c.NORMAL}+961cc777-2547-4f9d-8174-7d86181b8a7a"), f"{c.NORMAL}+{c.SANS_CURSEUR}")
        self.assertEqual(c._sans_economie(f"autre+{c.SANS_CURSEUR}"), f"autre+{c.SANS_CURSEUR}")  # garde le mode de l'utilisateur

    def test_petite_carte(self):
        jeux = {r"d:\a.exe", r"d:\b.exe"}
        with mock.patch.object(c, "_CHOIX_CARTE", ESSAI + r"\Cartes"), mock.patch("services.jeux_connus", lambda: jeux):
            valeurs = {r"D:\a.exe": "SwapEffectUpgradeEnable=1;GpuPreference=1;", r"D:\b.exe": "GpuPreference=2;", r"D:\bureau.exe": "GpuPreference=1;"}
            for nom, v in valeurs.items():
                self.ecrire("Cartes", nom, v, winreg.REG_SZ)
            lus = lambda: {nom: self.lu("Cartes", nom) for nom in valeurs}
            self.assertEqual(c.corriger(["petite_carte"], self.journal), (["petite_carte"], ""))
            self.assertEqual(lus(), {**valeurs, r"D:\a.exe": "SwapEffectUpgradeEnable=1;GpuPreference=2;"})
            c.annuler(["petite_carte"], self.journal)
            self.assertEqual(lus(), valeurs)

    def test_petite_carte_deux_fois_puis_retiree(self):
        """Annuler rend les deux corrections, même si Windows a oublié un des jeux entre-temps."""
        jeux = {r"d:\a.exe", r"d:\b.exe"}
        with mock.patch.object(c, "_CHOIX_CARTE", ESSAI + r"\Cartes"), mock.patch("services.jeux_connus", lambda: jeux):
            self.ecrire("Cartes", r"D:\a.exe", "GpuPreference=1;", winreg.REG_SZ)
            c.corriger(["petite_carte"], self.journal)
            self.ecrire("Cartes", r"D:\b.exe", "GpuPreference=1;", winreg.REG_SZ)
            c.corriger(["petite_carte"], self.journal)
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ESSAI + r"\Cartes", 0, winreg.KEY_SET_VALUE) as cle:
                winreg.DeleteValue(cle, r"D:\a.exe")
            self.assertEqual(c.annuler(["petite_carte"], self.journal), (["petite_carte"], ""))
            self.assertEqual([self.lu("Cartes", x) for x in (r"D:\a.exe", r"D:\b.exe")], [None, "GpuPreference=1;"])  # ce qui a été retiré le reste

    def test_fait_a_moitie(self):
        etat = ["avant"]

        def mettre(valeur):
            etat[0] = "à moitié"
            raise OSError("la suite a été refusée")

        with mock.patch.dict(c.CORRECTIONS, {"essai": c.Correction("Essai", "voulu", lambda: etat[0], mettre)}):
            self.assertEqual(c.corriger(["essai"], self.journal), ([], ""))
            self.assertEqual(self.journal.reglages()["avant_essai"], "avant")

    def test_position(self):
        with mock.patch.object(c, "_POSITION", ESSAI + r"\Position"):
            self.ecrire("Position", "Value", "Allow", winreg.REG_SZ)
            c.corriger(["position"], self.journal)
            self.assertEqual(self.lu("Position", "Value"), "Deny")
            c.annuler(["position"], self.journal)
            self.assertEqual(self.lu("Position", "Value"), "Allow")


class TestEcran(Base):
    """Un écran de papier : ce qu'on lui a demandé, et avec quelles options."""

    ECRAN = r"\\.\DISPLAY12"

    def setUp(self):
        super().setUp()
        self.hz, self.enregistre, self.refus = 60, 60, set()

        def changer(ecran, reglage, options):
            hz = struct.unpack_from("<I", reglage, 184)[0]
            if options in self.refus:
                return False
            if options != c._ESSAYER:
                self.hz = hz
            if options == c._ENREGISTRER:
                self.enregistre = hz
            return True

        def reglage(ecran):
            r = c.ctypes.create_string_buffer(220)
            struct.pack_into("<I", r, 184, self.hz)
            return r

        mock.patch.multiple(c, _changer=changer, _reglage=reglage).start()
        self.addCleanup(c._a_garder.clear)

    def test_garder_puis_annuler(self):
        self.assertTrue(c.essayer_rythme(self.ECRAN, 144))
        self.assertEqual((self.hz, self.enregistre), (144, 60))  # un redémarrage suffirait encore à revenir
        self.assertTrue(c.garder_rythme(self.ECRAN, self.journal))
        self.assertEqual((self.enregistre, c.ecrans_regles(self.journal)), (144, {self.ECRAN: 60}))
        c.rendre_rythme(self.ECRAN)  # la fin du délai ne doit plus rien changer
        self.assertEqual(self.hz, 144)
        self.assertTrue(c.annuler_rythme(self.ECRAN, self.journal))
        self.assertEqual((self.hz, self.enregistre, c.ecrans_regles(self.journal)), (60, 60, {}))

    def test_revient_tout_seul(self):
        with mock.patch.object(c, "GARDER_S", -2.8):
            c.essayer_rythme(self.ECRAN, 144)
        fin = time.monotonic() + 3
        while self.hz != 60 and time.monotonic() < fin:
            time.sleep(0.02)
        self.assertEqual((self.hz, c.garder_rythme(self.ECRAN, self.journal), self.journal.reglages()), (60, False, {}))

    def test_refus(self):
        self.refus = {c._ESSAYER}
        self.assertEqual((c.essayer_rythme(self.ECRAN, 144), self.hz, c._a_garder), (False, 60, {}))
        self.refus = {c._ENREGISTRER}
        c.essayer_rythme(self.ECRAN, 144)
        self.assertEqual((c.garder_rythme(self.ECRAN, self.journal), self.hz), (False, 60))


if __name__ == "__main__":
    unittest.main()
