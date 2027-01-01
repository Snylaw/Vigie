import json
import os
import sys
import tempfile
import unittest
import winreg
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vigie"))

import desinstaller  # noqa: E402
from lancements import Lancement  # noqa: E402

ESSAI = r"Software\VigieTestDesinstaller"
HKCU = desinstaller.HKCU


def creer(chemin, **valeurs):
    with winreg.CreateKey(HKCU, chemin) as k:
        for nom, valeur in valeurs.items():
            winreg.SetValueEx(k, nom, 0, winreg.REG_SZ, valeur)


def vider(chemin):
    for sous in desinstaller._sous_cles(HKCU, chemin):
        vider(rf"{chemin}\{sous}")
    try:
        winreg.DeleteKey(HKCU, chemin)
    except OSError:
        pass


class Restes(unittest.TestCase):
    """Dans des dossiers temporaires et une clé d'essai : les vrais réglages du PC ne sont jamais touchés."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(vider, ESSAI)
        vider(ESSAI)
        self.racine = Path(temp.name)
        self.donnees, self.raccourcis = self.racine / "donnees", self.racine / "raccourcis"
        for x in ("MonJeu", "Editeur/Mon Jeu", "Editeur/Autre", "MonJeuPlus"):
            (self.donnees / x).mkdir(parents=True)
        self.raccourcis.mkdir()
        (self.raccourcis / "Mon Jeu.lnk").touch()
        creer(rf"{ESSAI}\Logiciels\MonJeu")
        creer(rf"{ESSAI}\Logiciels\Editeur\Mon Jeu")
        creer(rf"{ESSAI}\Logiciels\Editeur\Autre")
        creer(rf"{ESSAI}\Run", jeu=f'"{self.donnees / "MonJeu" / "jeu.exe"}" -x', autre=r'"C:\ailleurs\autre.exe"')
        creer(rf"{ESSAI}\Uninstall\MonJeu", DisplayName="Mon Jeu 2.1 (x64)", Publisher="Editeur", UninstallString=r'"C:\x\u.exe"')
        for nom, valeur in (
            ("NOTES", ((HKCU, rf"{ESSAI}\Notes"),)), ("CLASSES", ((HKCU, rf"{ESSAI}\Classes"),)),
            ("FICHES_DE_PROGRAMMES", ((HKCU, rf"{ESSAI}\AppPaths"),)), ("COMPOSANTS_COM", ((HKCU, rf"{ESSAI}\CLSID"),)),
            ("SERVICES", (HKCU, rf"{ESSAI}\Services")), ("PARE_FEU", (HKCU, rf"{ESSAI}\Pare-feu")),
            ("_taches", lambda: []), ("_du_store", lambda: {}), ("_arreter", lambda dossiers: None), ("dossiers_de_sauvegardes", lambda: []),
            ("dossiers_de_donnees", lambda: [str(self.donnees)]), ("dossiers_de_raccourcis", lambda: [str(self.raccourcis)]),
            ("LOGICIELS", ((HKCU, rf"{ESSAI}\Logiciels"),)), ("LANCEMENTS", ((HKCU, rf"{ESSAI}\Run"),)),
            ("INSTALLES", ((HKCU, rf"{ESSAI}\Uninstall"),)), ("SAUVEGARDES", self.racine / "sauvegardes"),
            ("_fiches", {}), ("lancements", mock.Mock(lire=lambda: (self.lances, True), avis=desinstaller.lancements.avis)),
        ):
            p = mock.patch.object(desinstaller, nom, valeur)
            p.start()
            self.addCleanup(p.stop)
        self.lances = []  # ce qui se lance avec Windows
        self.fiche = next(iter(desinstaller.installes().values()))

    def poser(self, dossier, exe="outil.exe", nom="Mon Outil", actif=True):
        """Un programme lancé avec Windows, rangé hors des dossiers des installateurs."""
        chemin = self.racine / dossier / exe
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_bytes(b"x" * 100)
        self.lances.append(Lancement(nom, f"{nom} {chemin}", str(chemin), actif, ("Run", nom)))
        return chemin.parent

    def portables(self):
        return [x["dossier"] for x in desinstaller.non_installes(list(desinstaller.installes(tous=True).values()), self.lances).values()]

    def noms(self, restes):
        return sorted(os.path.relpath(x[1], self.racine) if x[0] == "dossier" else x[-1].removeprefix(ESSAI + "\\") for x in restes)

    def test_les_restes_surs_et_ceux_a_verifier(self):
        sur, doute = desinstaller.restes(self.fiche, [])
        attendu = sorted([r"donnees\MonJeu", r"donnees\Editeur\Mon Jeu", r"raccourcis\Mon Jeu.lnk", r"Logiciels\MonJeu", r"Logiciels\Editeur\Mon Jeu", r"Uninstall\MonJeu", "jeu"])
        self.assertEqual(self.noms(sur), attendu)
        self.assertEqual(self.noms(doute), [r"donnees\MonJeuPlus"])

    def test_tout_ce_qui_mene_dans_son_dossier(self):
        jeu = self.donnees / "MonJeu" / "bin" / "x.exe"
        creer(rf"{ESSAI}\CLSID\{{abc}}\InprocServer32", **{"": str(jeu)})
        creer(rf"{ESSAI}\Services\pilote", ImagePath=f'"{jeu}" -s')
        creer(rf"{ESSAI}\Notes", **{f"{jeu}.FriendlyAppName": "x", r"C:\ailleurs\y.exe": "y"})
        creer(rf"{ESSAI}\Classes\*\shell\ouvrir\command", **{"": f'"{jeu}" "%1"'})
        sur, _ = desinstaller.restes(self.fiche, [])
        self.assertIn(("cle", HKCU, rf"{ESSAI}\CLSID\{{abc}}"), sur)
        self.assertIn(("service", "pilote"), sur)
        self.assertIn(("valeur", HKCU, rf"{ESSAI}\Notes", f"{jeu}.FriendlyAppName"), sur)
        self.assertIn(("cle", HKCU, rf"{ESSAI}\Classes\*\shell\ouvrir"), sur)  # jamais « * » en entier
        self.assertNotIn(("cle", HKCU, rf"{ESSAI}\Classes\*"), sur)

    def test_les_sauvegardes_ne_sont_jamais_cochees(self):
        (self.donnees / "MonJeu" / "SaveGames").mkdir()
        sur, doute = desinstaller.restes(self.fiche, [])
        self.assertNotIn(r"donnees\MonJeu", self.noms(sur))
        self.assertIn(r"donnees\MonJeu", self.noms(doute))
        self.assertTrue(desinstaller.sauvegarde(("dossier", str(self.donnees / "MonJeu"))))

    def test_un_dossier_au_nom_different(self):
        (self.donnees / "monj").mkdir()
        self.fiche["dossier"] = str(self.donnees / "monj")
        self.assertIn(r"donnees\monj", self.noms(desinstaller.restes(self.fiche, [])[0]))

    def test_rien_de_ce_qui_sert_a_un_autre(self):
        autre = {"nom": "Autre", "dossier": str(self.donnees / "MonJeu" / "dedans")}
        self.assertNotIn(r"donnees\MonJeu", self.noms(desinstaller.restes(self.fiche, [autre])[0]))
        jumeau = {"nom": "Mon Jeu", "dossier": ""}
        self.assertEqual(self.noms(desinstaller.restes(self.fiche, [jumeau])[0]), [r"Uninstall\MonJeu"])

    def test_jamais_un_dossier_partage(self):
        for dossier in (self.donnees, self.racine, Path(os.environ["WINDIR"]) / "System32", Path("C:\\")):
            self.assertFalse(desinstaller._effacable(str(dossier), []), dossier)
        self.fiche["nom"] = "Common"
        self.fiche["editeur"] = ""
        (self.donnees / "Common").mkdir()
        self.assertEqual(self.noms(desinstaller.restes(self.fiche, [])[0]), [r"Uninstall\MonJeu"])

    def test_une_fiche_de_l_utilisateur_ne_designe_pas_un_dossier_reserve(self):
        d = self.donnees / "xyzw"
        d.mkdir()
        self.fiche.update(dossier=str(d), note=True)
        with mock.patch.object(desinstaller, "_reserve", lambda chemin: True):
            self.assertNotIn(r"donnees\xyzw", self.noms(desinstaller.restes(self.fiche, [])[0]))

    def test_un_logiciel_sans_desinstallateur_est_protege(self):
        creer(rf"{ESSAI}\Uninstall\Outils", DisplayName="Autre chose", InstallLocation=str(self.donnees / "MonJeu" / "dedans"))
        self.assertEqual(len(desinstaller.installes()), 1)  # pas proposé
        self.assertNotIn(r"donnees\MonJeu", self.noms(desinstaller.restes(self.fiche, desinstaller._autres(list(desinstaller.installes())))[0]))

    def test_au_redemarrage(self):
        """Jamais à travers un raccourci de dossier, ni là où tout le monde écrit."""
        import _winapi

        (self.donnees / "MonJeu" / "a.dll").touch()
        (self.donnees / "Editeur" / "Autre" / "precieux").touch()
        _winapi.CreateJunction(str(self.donnees / "Editeur" / "Autre"), str(self.donnees / "MonJeu" / "lien"))
        prevus = []
        with mock.patch.object(desinstaller.ctypes, "windll") as dll:
            dll.kernel32.MoveFileExW.side_effect = lambda x, *_: prevus.append(os.path.basename(x))
            desinstaller._au_redemarrage(str(self.donnees / "MonJeu"))
            self.assertEqual(prevus, [])
            with mock.patch.object(desinstaller, "_reserve", lambda chemin: True):
                desinstaller._au_redemarrage(str(self.donnees / "MonJeu"))
        self.assertEqual(sorted(prevus), ["MonJeu", "a.dll", "lien"])
        os.rmdir(self.donnees / "MonJeu" / "lien")

    def test_trop_de_fichiers_pour_savoir(self):
        for x in range(3):
            (self.donnees / "MonJeu" / str(x)).touch()
        self.assertIsNone(desinstaller.sauvegarde(("dossier", str(self.donnees / "MonJeu")), limite=2))

    def test_effacer(self):
        liste = desinstaller.restes(self.fiche, [])[0]
        with mock.patch.object(desinstaller, "_corbeille", lambda c: os.rename(c, self.racine / f"jete-{len(list(self.racine.iterdir()))}")):
            self.assertEqual(desinstaller.effacer(liste), [])
        self.assertEqual(desinstaller.restes(self.fiche, [])[0], [])
        self.assertTrue((self.donnees / "Editeur" / "Autre").exists())
        self.assertIn("autre", desinstaller._valeurs(HKCU, rf"{ESSAI}\Run"))
        self.assertEqual(len(list((self.racine / "sauvegardes").glob("*.reg"))), 4)

    def test_la_copie_administrateur_refuse_une_autre_cle(self):
        fiche = {**self.fiche, "cle": rf"{ESSAI}\Logiciels\Editeur\Autre"}
        with mock.patch.dict(desinstaller._fiches, {"x": fiche}):
            mot = desinstaller._emballer(["x"], [])
        self.assertEqual(desinstaller.servir(mot), 1)
        self.assertIn("Autre", desinstaller._sous_cles(HKCU, rf"{ESSAI}\Logiciels\Editeur"))

    def test_categories_et_gain(self):
        x = {"nom": "Microsoft Visual C++ 2015 Redistributable", "editeur": "", "dossier": "", "commande": ""}
        self.assertEqual(desinstaller.categorie(x), desinstaller.COMPOSANTS)
        self.assertEqual(desinstaller.categorie({**x, "nom": "Battle.net"}), desinstaller.LANCEURS)
        x.update(nom="Un jeu", dossier=r"D:\STEAM\steamapps\common\Un jeu")
        self.assertEqual(desinstaller.categorie(x), desinstaller.JEUX)
        x.update(nom="AMD Chipset Software", editeur="Advanced Micro Devices", dossier="")
        self.assertEqual(desinstaller.categorie(x), desinstaller.PILOTES)
        with mock.patch.object(desinstaller, "_en_memoire", lambda: [(str(self.donnees / "MonJeu" / "j.exe"), 300_000_000)]), mock.patch.object(desinstaller, "_au_demarrage", lambda: []), mock.patch.object(desinstaller, "_jeux_de_windows", lambda: []):
            creer(rf"{ESSAI}\Uninstall\MonJeu", InstallLocation=str(self.donnees / "MonJeu"))
            (self.donnees / "MonJeu" / "j.exe").write_bytes(b"x" * 1000)
            a, = desinstaller.verifier().lignes
        self.assertEqual((a.taille, a.memoire), (1000, 300_000_000))
        self.assertIn("occupe 300 Mo de mémoire vive (RAM)", a.detail)

    def test_traces_de_windows_installer(self):
        self.assertEqual(desinstaller._compresse("{12345678-ABCD-EF01-2345-6789ABCDEF01}"), "87654321DCBA10FE325476 98BADCFE10".replace(" ", ""))

    def test_une_appli_du_store_ne_laisse_que_ses_donnees(self):
        fiche = {**self.fiche, "commande": "appx:Une_1.0_x64__abc", "famille": "Une_abc", "cle": rf"{ESSAI}\Absente"}
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.racine)}):
            self.assertEqual(desinstaller.restes(fiche, []), ([], []))
            (self.racine / "Packages" / "Une_abc").mkdir(parents=True)
            sur, _ = desinstaller.restes(fiche, [])
        self.assertEqual(sur, [("dossier", str(self.racine / "Packages" / "Une_abc"))])

    def test_export(self):
        a = desinstaller.Appli(3, "<Jeu>", "", "", "", "", 5_000_000, desinstaller.JEUX, 0, False, "20261203")
        fichier = desinstaller.exporter([a])
        self.assertEqual(fichier.suffix, ".json")
        lu, = json.loads(fichier.read_text("utf-8"))
        self.assertEqual((lu["nom"], lu["octets"], lu["installe_le"]), ("<Jeu>", 5_000_000, "03/12/2026"))

    def test_plusieurs_a_la_fois(self):
        creer(rf"{ESSAI}\Uninstall\Autre", DisplayName="MonJeuPlus", UninstallString="u.exe")
        desinstaller._fiches.clear()
        desinstaller._fiches.update(desinstaller.installes())
        numero = desinstaller.SEPARE.join(desinstaller._fiches)
        reussi, _, suite = desinstaller.agir(f"forcer\t{numero}")
        self.assertEqual(suite[1], f"voir:{numero}")
        sur, doute = desinstaller.trouves(numero)
        self.assertIn(("dossier", str(self.donnees / "MonJeuPlus")), sur)
        self.assertIn(("dossier", str(self.donnees / "MonJeu")), sur)
        self.assertEqual(len({desinstaller.numeroter(x) for x in sur + doute}), len(sur + doute))

    def test_le_desepinglage_ne_plante_pas(self):
        (self.racine / "a.lnk").touch()
        desinstaller._desepingler(str(self.racine / "a.lnk"))  # pas épinglé : rien à retirer, rien de touché

    def test_dit_pourquoi_garder(self):
        self.assertIn("démarrer", desinstaller.pourquoi("Microsoft Visual C++ 2013 Redistributable", desinstaller.COMPOSANTS))
        self.assertIn("câble", desinstaller.pourquoi("Realtek Ethernet Controller Driver", desinstaller.PILOTES))
        self.assertIn("programmes", desinstaller.pourquoi("Microsoft .NET SDK 10", desinstaller.COMPOSANTS))
        self.assertEqual(desinstaller.pourquoi("Truc", desinstaller.PILOTES), desinstaller.CONSEILS[desinstaller.PILOTES])

    def test_decouper(self):
        self.assertEqual(desinstaller.decouper(r'"C:\A B\u.exe" /S'), (r"C:\A B\u.exe", "/S"))
        self.assertEqual(desinstaller.decouper(r"C:\A B\u.exe /S"), (r"C:\A B\u.exe", "/S"))
        self.assertEqual(desinstaller.decouper("MsiExec.exe /I{1234}"), ("MsiExec.exe", "/X{1234}"))

    def test_deux_clics(self):
        with mock.patch.object(desinstaller, "_lancer") as lancer, mock.patch.object(desinstaller, "_attendre_le_depart", return_value=True):
            desinstaller.verifier()
            numero = next(iter(desinstaller._fiches))
            reussi, phrase, suite = desinstaller.agir(f"desinstaller\t{numero}")
        lancer.assert_called_once()
        self.assertIsNone(reussi)
        self.assertEqual(suite[1], f"voir:{numero}")
        self.assertTrue((self.donnees / "MonJeu").exists())  # rien d'effacé avant le deuxième clic

    def test_toujours_installe(self):
        with mock.patch.object(desinstaller, "_lancer"), mock.patch.object(desinstaller, "ATTENTE_S", 0):
            desinstaller.verifier()
            reussi, phrase, _ = desinstaller.agir(f"desinstaller\t{next(iter(desinstaller._fiches))}")
        self.assertFalse(reussi)
        self.assertIn("Toujours installé", phrase)

    def test_la_fin_d_un_jeu_steam_se_lit_chez_steam(self):
        steam = self.racine / "steamapps"
        jeu = steam / "common" / "Z1"
        jeu.mkdir(parents=True)
        note = steam / "appmanifest_7.acf"
        note.touch()
        fiche = {"commande": "steam://uninstall/7", "dossier": str(jeu), "ruche": HKCU, "cle": rf"{ESSAI}\Uninstall\MonJeu"}
        with mock.patch.object(desinstaller.time, "sleep", lambda s: note.unlink()):
            self.assertTrue(desinstaller._attendre_le_depart(fiche))  # sa fiche Windows reste, Steam l'a enlevé

    def test_on_peut_arreter_d_attendre(self):
        fiche = {"commande": "u.exe", "dossier": "", "ruche": HKCU, "cle": rf"{ESSAI}\Uninstall\MonJeu"}
        with mock.patch.object(desinstaller.time, "sleep", lambda s: setattr(desinstaller, "abandon", True)):
            self.assertFalse(desinstaller._attendre_le_depart(fiche))

    def test_le_dossier_d_un_jeu_steam_n_est_jamais_celui_de_steam(self):
        steam = self.racine / "Steam"
        (steam / "steamapps" / "common" / "Z1").mkdir(parents=True)
        (steam / "steamapps" / "appmanifest_7.acf").write_text('"installdir"  "Z1"', "utf-8")
        x = {"commande": "steam.exe steam://uninstall/7", "dossier": str(steam)}
        desinstaller._chez_steam(x)
        self.assertEqual(x["dossier"], str(steam / "steamapps" / "common" / "Z1"))
        x = {"commande": "steam.exe steam://uninstall/8", "dossier": str(steam)}  # aucune note
        desinstaller._chez_steam(x)
        self.assertEqual(x["dossier"], "")

    def test_un_jeu_hors_boutique_se_reconnait(self):
        x = {"nom": "PokéPath TD 1.0.0", "editeur": "Khydra", "dossier": "", "commande": ""}
        self.assertEqual(desinstaller.categorie(x), desinstaller.JEUX)
        (self.donnees / "MonJeu" / "UnityPlayer.dll").touch()
        self.assertEqual(desinstaller.categorie({**x, "nom": "Autre", "dossier": str(self.donnees / "MonJeu")}), desinstaller.JEUX)
        self.assertEqual(desinstaller.categorie({**x, "nom": "7-Zip"}), desinstaller.LOGICIELS_)

    def test_un_programme_jamais_installe(self):
        """Montré même arrêté dans Démarrage ; rien ne part avant la liste à cocher, puis il quitte la liste de Vigie."""
        d = self.poser("outils/Mon.Outil.v2.1", actif=False)
        self.poser("outils/Mon.Outil.v2.1", "autre.exe")  # deux lancements, un seul dossier
        creer(rf"{ESSAI}\Run", outil=f'"{d / "outil.exe"}" -x')
        r = desinstaller.verifier()
        a, = [x for x in r.lignes if x.categorie == desinstaller.PORTABLES]
        self.assertEqual((a.titre, a.bouton, a.taille, a.dossier), ("Mon Outil", "Supprimer…", 200, str(d)))
        self.assertIn("Pas installé, juste un dossier", a.detail)
        self.assertIn("1 logiciel installé et 1 juste en dossier", r.titre)
        demande = a.lien.removeprefix("faire:")
        numero = demande.partition("\t")[2]
        self.assertEqual(desinstaller.agir(demande)[2][1], f"voir:{numero}")
        self.assertTrue(d.exists())
        sur, _ = desinstaller.trouves(numero)
        self.assertEqual(sur, [("dossier", str(d)), ("valeur", HKCU, rf"{ESSAI}\Run", "outil")])
        self.assertFalse(desinstaller.parti(numero))
        desinstaller.ouvrir_le_registre(numero)  # il n'y est pas : rien ne s'ouvre
        with mock.patch.object(desinstaller, "_corbeille", lambda c: os.rename(c, self.racine / "jete")):
            reussi = desinstaller.agir(f"effacer\t{numero}\t{','.join(map(desinstaller.numeroter, sur))}")[0]
        self.assertTrue(reussi)
        self.assertTrue(desinstaller.parti(numero))
        self.assertTrue((self.racine / "jete" / "outil.exe").exists())
        self.assertIn("autre", desinstaller._valeurs(HKCU, rf"{ESSAI}\Run"))

    def test_jamais_un_dossier_qui_n_est_pas_qu_a_lui(self):
        """Dossier à un autre nom, rangé par un installateur, à un autre logiciel, chez un lanceur de jeux, ou personnel."""
        self.poser("outils")
        self.poser("donnees/Mon Outil")
        self.poser("installes/Editeur/Mon Outil")
        creer(rf"{ESSAI}\Uninstall\Editeur", DisplayName="Suite Editeur", InstallLocation=str(self.racine / "installes" / "Editeur"))
        self.poser("biblio/steamapps/common/Mon Outil")
        with mock.patch.dict(os.environ, {"USERPROFILE": str(self.racine / "profil")}):
            self.poser("profil/Downloads", nom="Downloads")
            self.assertEqual(self.portables(), [])
            d = self.poser("ailleurs/Mon Outil")
            self.assertEqual(self.portables(), [str(d)])
            creer(rf"{ESSAI}\Uninstall\Outil", DisplayName="Mon Outil 3.1")  # le même, installé : sa vraie fiche suffit
            self.assertEqual(self.portables(), [])

    def test_un_dossier_commun_n_est_a_personne(self):
        """Un installateur s'est posé là où la personne range tout : les voisins ne sont pas à lui."""
        d = self.poser("rangement/Mon Outil")
        creer(rf"{ESSAI}\Uninstall\Telecharge", DisplayName="Telecharge", UninstallString=f'"{self.racine / "rangement" / "u.exe"}"')
        creer(rf"{ESSAI}\Uninstall\Voisin", DisplayName="Voisin", InstallLocation=str(self.racine / "rangement" / "Voisin"))
        self.assertEqual(self.portables(), [str(d)])

    def test_un_autre_logiciel_n_emporte_pas_ce_dossier(self):
        d = self.poser("outils/Mon Outil")
        desinstaller._fiches.update({"p": {"nom": "Mon Outil", "dossier": str(d), "portable": True}})
        self.assertTrue(desinstaller._protege(str(d.parent), desinstaller._autres(["x"])))
        self.assertFalse(desinstaller._protege(str(d), desinstaller._autres(["p"])))

    def test_jamais_d_administrateur_pour_un_simple_dossier(self):
        d = self.poser("outils/Mon Outil")
        numero, fiche = next(iter(desinstaller.non_installes([], self.lances).items()))
        desinstaller._fiches[numero] = fiche
        with mock.patch.object(desinstaller, "_corbeille", lambda c: None), mock.patch.object(desinstaller, "_en_administrateur") as admin:
            reussi, phrase = desinstaller.agir(f"effacer\t{numero}\t{desinstaller.numeroter(('dossier', str(d)))}")
        admin.assert_not_called()
        self.assertFalse(reussi)
        self.assertEqual(desinstaller.servir(desinstaller._emballer([numero], [])), 1)  # et la copie refuserait

    def test_les_restes_de_plusieurs_se_reunissent(self):
        with mock.patch.dict(desinstaller._trouves, {"a": ([("service", "a")], []), "b": ([("service", "a")], [("service", "b")])}):
            numero = desinstaller.reunir(["a", "b"])
            self.assertEqual(desinstaller.trouves(numero), ([("service", "a")], [("service", "b")]))


if __name__ == "__main__":
    unittest.main()
