import os
import unittest
import winreg
from unittest import mock

import corrections
import droits
import lancements
from lancements import A_VOIR, BIEN, NEUTRE, Lancement, analyser, marquer, memoire_de, permis, programme, regler

STEAM = r"D:\Jeux\Steam\steam.exe"
valeurs = lancements._valeurs
OUVERTS = [(STEAM.lower(), 150.0), (r"d:\jeux\steam\bin\cef\steamwebhelper.exe", 650.0), (r"d:\jeux\autre\jeu.exe", 999.0), (r"c:\windows\system32\svchost.exe", 80.0)]


def lancement(nom, chemin="", actif=True, rubrique="Run"):
    return Lancement(nom, f"{nom} {chemin}", chemin, actif, (rubrique, nom))


def bilan(*liste, complet=True):
    return analyser(list(liste), OUVERTS, complet, existe=lambda c: "absent" not in c)


class Lecture(unittest.TestCase):
    def test_programme(self):
        for commande, attendu in (
            (r'"C:\Mes Jeux\a.exe" --silent', r"C:\Mes Jeux\a.exe"),
            (r"D:\Mes Jeux\Riot\Client.exe --launch", r"D:\Mes Jeux\Riot\Client.exe"),
            (r'C:\P\ProtonVPN.Launcher.exe "----x:App?Id=y.exe"', r"C:\P\ProtonVPN.Launcher.exe"),
            (r"C:\P\\Notif\\n.exe ", r"C:\P\Notif\n.exe"),
        ):
            self.assertEqual(programme(commande), attendu)

    def test_marques(self):
        self.assertEqual([permis(bytes([x]) + bytes(11)) for x in (2, 3, 6, 7)], [True, False, True, False])
        self.assertTrue(permis(None))

    def test_memoire(self):
        self.assertEqual(memoire_de(STEAM, OUVERTS), 800)
        self.assertEqual(memoire_de(r"C:\Windows\System32\RtkAudUService64.exe", OUVERTS), 0)  # dossier commun à tout Windows
        self.assertEqual(memoire_de("", OUVERTS), 0)


class Avis(unittest.TestCase):
    def test_icones(self):
        r = bilan(lancement("Steam", STEAM), lancement("Script", "wscript.exe"), lancement("App_1a2b\\Tache", rubrique="Paquet"), lancement("RtkAudUService", r"C:\R\r.exe"))
        self.assertEqual({x.titre: x.icone for x in r.lignes if x.etat is not None}, {"Steam": STEAM, "Script": "", "App_1a2b\\Tache": "paquet:App_1a2b", "Realtek (son)": r"C:\R\r.exe"})

    def test_tri(self):
        r = bilan(lancement("Steam", STEAM), lancement("Mystere", r"C:\M\m.exe"), lancement("RtkAudUService"), lancement("Discord", r"C:\D\Discord.exe", actif=False))
        self.assertEqual([x.titre for x in r.lignes], ["Tu peux les arrêter", "Steam", "Mystere", "À garder", "Realtek (son)", "Déjà arrêtés", "Discord"])
        self.assertEqual([x.etat for x in r.lignes], [None, A_VOIR, NEUTRE, None, BIEN, None, NEUTRE])
        self.assertIn("Utilise 800 Mo", r.lignes[1].detail)
        self.assertIn("Vigie ne le connaît pas", r.lignes[2].detail)
        self.assertEqual((r.lignes[1].bouton, r.lignes[-1].bouton), ("Ne plus lancer", "Réactiver"))
        self.assertEqual(r.titre, "3 programmes se lancent avec Windows")
        self.assertIn("800 Mo de mémoire", r.note)

    def test_boutons(self):
        """Tout s'arrête d'ici ; ce qui vaut pour tous les comptes prévient que Windows demandera."""
        for rubrique, demande in (("Run", False), ("Paquet", False), ("PC Run32", True), ("PC Tache", True)):
            (_, x) = bilan(lancement("Steam", STEAM, rubrique=rubrique)).lignes
            self.assertEqual((x.bouton, x.lien, "ton accord" in x.detail), ("Ne plus lancer", f"faire:arreter\t{rubrique}\tSteam", demande))
        for nom, titre, bouton in (("Vigie.lnk", "Vigie", "Ne plus lancer"), ("Riot Vanguard", "Riot Vanguard", ""), ("OneDrive", "OneDrive", "Ne plus lancer")):
            (_, x) = bilan(lancement(nom)).lignes
            self.assertEqual((x.etat, x.titre, x.bouton), (BIEN, titre, bouton))

    def test_vigie_se_regle_ici(self):
        """Sans raccourci, elle n'est pas dans la liste de Windows : elle s'y propose elle-même."""
        lancee, absente = lancements._avec_vigie(bilan(lancement("Vigie.lnk")), True), lancements._avec_vigie(bilan(), False)
        self.assertEqual([x.titre for x in lancee.lignes], ["À garder", "Vigie"])
        self.assertEqual([(x.titre, x.bouton) for x in absente.lignes], [("Vigie", "Lancer avec Windows")])
        with mock.patch.object(lancements.demarrage, "activer") as oui, mock.patch.object(lancements.demarrage, "desactiver") as non:
            reussi, _, (_, inverse) = lancements.regler(absente.lignes[0].lien.removeprefix("faire:"))
            self.assertEqual((reussi, oui.call_count, non.call_count), (True, 1, 0))
            lancements.regler(inverse.removeprefix("faire:"))
            self.assertEqual((oui.call_count, non.call_count), (1, 1))

    def test_reste_et_vide(self):
        self.assertIn("n'existe plus", bilan(lancement("RtkAudUService", r"C:\absent\r.exe")).lignes[1].detail)
        self.assertEqual(bilan().titre, "Rien ne se lance avec Windows")
        self.assertIn("incomplète", bilan(complet=False).note)


class Reglage(unittest.TestCase):
    CLE = rf"Software\VigieEssaiReglage{os.getpid()}"

    def setUp(self):
        for x in (r"Run", r"Paquets\Societe.Appli_1a\Une", r"Paquets\Societe.Appli_1a\Deux", r"Paquets\Autre_2b\Une"):
            winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{self.CLE}\{x}").Close()

    def tearDown(self):
        def effacer(chemin):
            for x in lancements._sous_cles(chemin):
                effacer(rf"{chemin}\{x}")
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, chemin)

        effacer(self.CLE)

    def marque(self):
        return lancements._valeurs(winreg.HKEY_CURRENT_USER, rf"{self.CLE}\Run")["Mon jeu"]

    def test_aller_retour(self):
        with mock.patch.object(lancements, "marquer", lambda *a: marquer(*a, racine=self.CLE)):
            reussi, _, (texte, lien) = regler("arreter\tRun\tMon jeu")
            self.assertEqual((reussi, texte, len(self.marque()), permis(self.marque())), (True, "Réactiver", 12, False))
            self.assertIn(self.marque()[11], (1, 2))  # date Windows plausible
            _, _, (texte, _) = regler(lien.removeprefix("faire:"))
        self.assertEqual((texte, self.marque()), ("Ne plus lancer", b"\x02" + bytes(11)))

    def test_programme_du_store(self):
        """Seules les tâches qui se lançaient s'arrêtent, et elles seules reviennent."""

        def etats(**voulus):
            for tache, etat in voulus.items():
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{self.CLE}\Paquets\Societe.Appli_1a\{tache}", 0, winreg.KEY_SET_VALUE) as cle:
                    winreg.SetValueEx(cle, "State", 0, winreg.REG_DWORD, etat)
            return [lancements._valeurs(winreg.HKEY_CURRENT_USER, rf"{self.CLE}\Paquets\Societe.Appli_1a\{x}")["State"] for x in ("Une", "Deux")]

        with mock.patch.multiple(lancements, PAQUETS=rf"{self.CLE}\Paquets", executer=lambda _: [], _valeurs=lambda compte, chemin: valeurs(compte, chemin) if self.CLE in chemin else {}), mock.patch.object(lancements._marquer_paquet, "__defaults__", (rf"{self.CLE}\Paquets",)):
            etats(Une=2, Deux=1)
            (x,) = lancements.lire()[0]
            self.assertEqual((x.nom, x.actif, x.reglage), ("Appli", True, ("Paquet", r"Societe.Appli_1a\Une")))
            _, _, (_, lien) = regler("arreter\tPaquet\t" + x.reglage[1])
            self.assertEqual((etats(), lancements.lire()[0][0].actif), ([1, 1], False))
            regler(lien.removeprefix("faire:"))
            self.assertEqual(etats(), [2, 1])
            etats(Une=4, Deux=0)  # imposé par une entreprise, ou jamais activé
            self.assertEqual(lancements.lire()[0], [])

    def test_pour_tous_les_comptes(self):
        demandes = []
        for refusees, raison, attendu in ((set(), "", "ne se lancera plus"), ({"celle-là"}, droits.REFUSE, "Sans ton accord"), ({"celle-là"}, droits.ECHEC, "logiciel lui-même")):
            with mock.patch.object(corrections, "en_administrateur", lambda x: demandes.append(x) or (refusees, raison)):
                reussi, phrase, *_ = regler("arreter\tPC Tache\t\\Mises à jour\\Truc")
            self.assertEqual((reussi, attendu in phrase), (not refusees, True), phrase)
        self.assertEqual(demandes, [[("depart", "Tache\t\\Mises à jour\\Truc\tnon")]] * 3)


if __name__ == "__main__":
    unittest.main()
