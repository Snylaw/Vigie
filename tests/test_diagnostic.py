import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import rythme
from liaisons import Duel
from debit import Phase, ResultatTest
from moteur import ACCES, Journal, Mesure
from diagnostic import BIEN, CONSEIL, INFO, PROBLEME, Historique, _cote, bilan, charger, conclure, diagnostiquer, expliquer, expliquer_lag, liaison_avant, regles_essai, regles_lags, regles_reseau, regles_historique, regles_test, regles_wifi

WIFI = {"ssid": "Box", "bssid": "aa:bb:cc:dd:ee:a0", "signal": 88, "bande": "2,4 GHz", "canal": 1}
CINQ = {"ssid": "Box_5GHz", "bssid": "aa:bb:cc:dd:ee:a5", "signal": 100, "bande": "5 GHz", "canal": 100}
# Ce que les mesures disent des deux bandes : le 5 GHz fait mieux, moins bien, ou pareil.
MIEUX, PIRE, PAREIL = Duel("5 GHz", "2,4 GHz", 2, 6, True), Duel("2,4 GHz", "5 GHz", 2, 6, True), Duel("2,4 GHz", "5 GHz", 2, 3, True)


def voisin(canal, signal):
    return {"ssid": "V", "bssid": f"aa:aa:aa:aa:{canal:02}:01", "signal": signal, "bande": "2,4 GHz", "canal": canal}


def test(repos, descente, montee, liaison="Wi-Fi 2,4 GHz"):
    return ResultatTest("2026-12-23 17:50", liaison, 88, Phase(*repos, 0), Phase(*descente), Phase(*montee))


def incident(debut, cause="Ligne internet", liaison="Wi-Fi 2,4 GHz", charge="non", coupe="non", **autres):
    return {"début": debut, "durée (s)": "30", "nature": "Coupure", "cause": cause, "liaison": liaison, "PC chargé": charge, "Wi-Fi coupé": coupe, "pire temps (ms)": "364", **autres}


def minutes(jour, heures, liaison="Wi-Fi 2,4 GHz"):
    return [{"minute": f"{jour} {h:02}:{m:02}", "mesures": "60", "liaison": liaison} for h in heures for m in range(60)]


def titres(constats, gravite=None):
    return " | ".join(c.titre for c in constats if gravite in (None, c.gravite))


class Wifi(unittest.TestCase):
    def regles(self, wifi, voisins, duel=None):
        return regles_wifi({"liaison": "Wi-Fi", "wifi": wifi}, voisins, duel)

    def test_5ghz_disponible(self):
        (c,) = self.regles(WIFI, [WIFI, CINQ, voisin(6, 60)])
        self.assertIn("Box_5GHz", c.conseil)

    def test_5ghz_deja_essaye(self):
        """Conseillé seulement si les mesures ne disent pas le contraire."""
        for duel, attendus in ((MIEUX, 1), (PIRE, 0), (PAREIL, 0)):
            self.assertEqual(len(self.regles(WIFI, [WIFI, CINQ], duel)), attendus)

    def test_5ghz_du_voisin_ignore(self):
        self.assertEqual(self.regles(WIFI, [{**CINQ, "bssid": "aa:aa:aa:aa:aa:aa"}]), [])

    def test_deja_en_5ghz(self):
        self.assertEqual(self.regles(CINQ, [WIFI, CINQ, voisin(1, 90), voisin(2, 90)]), [])

    def test_canal_encombre(self):
        (c,) = self.regles(WIFI, [voisin(1, 70), voisin(3, 60), voisin(11, 30)])
        self.assertIn("canal 6", self.regles(WIFI, [voisin(1, 70), voisin(1, 60), voisin(11, 30)])[0].conseil)
        self.assertIn("encombré", c.titre)

    def test_signal_faible(self):
        self.assertEqual(self.regles({**CINQ, "signal": 30}, [])[0].gravite, PROBLEME)

    def test_reseau_utilise(self):
        reseau = {"liaison": "Wi-Fi", "wifi": CINQ}
        (c,) = regles_reseau(reseau, [WIFI, CINQ])  # deux noms : rien à expliquer
        self.assertEqual((c.titre, c.conseil), ("Réseau utilisé : « Box_5GHz », en 5 GHz", ""))
        (c,) = regles_reseau(reseau, [{**WIFI, "ssid": "Box_5GHz"}, CINQ])
        self.assertIn("aussi en 2,4 GHz sous ce même nom", c.explication)
        self.assertNotIn("Box_5GHz", bilan([c], Historique([], [])))
        self.assertEqual(regles_reseau({"liaison": "Câble", "wifi": None}, []), [])

    def test_cable(self):
        self.assertEqual(regles_wifi({"liaison": "Câble", "wifi": None}, [])[0].gravite, BIEN)


class RechercheDeReseaux(unittest.TestCase):
    def conclure(self, cherchent, sur, localisation=True):
        ici = [incident(f"2026-12-23 20:{m:02}:00", "Wi-Fi / box", **{"recherche Wi-Fi": "oui" if m < cherchent else ""}) for m in range(sur)]
        return conclure({"liaison": "Wi-Fi", "wifi": WIFI, "localisation": localisation}, Historique(ici, minutes("2026-12-23", [20, 21])))

    def test_conseille_le_reglage(self):
        c = self.conclure(4, 5)
        self.assertIn("Optimisation", c.faire[0])
        self.assertIn("4 fois", c.explication)

    def test_pas_pour_un_hasard(self):
        for cherchent, sur in ((0, 3), (1, 10)):
            self.assertNotIn("Optimisation", " ".join(self.conclure(cherchent, sur).faire))

    def test_deja_coupee(self):
        self.assertNotIn("Optimisation", " ".join(self.conclure(4, 5, localisation=False).faire))

    def test_explication_de_l_incident(self):
        resume, texte, _ = expliquer(incident("2026-12-23 20:00:00", "Wi-Fi / box", **{"recherche Wi-Fi": "oui"}))
        self.assertEqual(resume, "Recherche de réseaux")
        self.assertIn("cherchait", texte)
        self.assertIn("Google Chrome venait", expliquer(incident("2026-12-23 20:00:00", "Wi-Fi / box", **{"recherche Wi-Fi": "Google Chrome"}))[1])


class Charge(unittest.TestCase):
    def test_wifi_sature_en_envoi(self):
        c = regles_test(test((2, 6), (40, 49, 0, 58), (153, 149, 0.2, 52)))
        self.assertEqual(titres(c, PROBLEME), "Le Wi-Fi sature quand ton PC envoie des données")
        self.assertIn("20 %", c[0].explication)

    def test_conseil_selon_la_bande(self):
        for liaison, voulu, exclu in (("Wi-Fi 2,4 GHz", "5 GHz ou en câble", "—"), ("Wi-Fi 5 GHz", "en câble", "5 GHz"), ("Câble", "refais", "en câble")):
            conseils = " ".join(c.conseil for c in regles_test(test((2, 6), (90, 95, 0, 58), (3, 9, 0, 52), liaison)))
            self.assertIn(voulu, conseils)
            self.assertNotIn(exclu, conseils)

    def test_5ghz_deja_essaye(self):
        for duel, voulu in ((MIEUX, "en 5 GHz ou en câble"), (PIRE, "et passe en câble"), (PAREIL, "et passe en câble")):
            self.assertIn(voulu, regles_test(test((2, 6), (90, 95, 0, 58), (3, 9, 0, 52)), duel)[0].conseil)

    def test_ligne_sature(self):
        c = regles_test(test((2, 6), (3, 120, 0, 300), (3, 9, 0, 300), "Câble"))
        self.assertEqual(titres(c, PROBLEME), "La ligne sature quand ton PC télécharge")

    def test_tout_bon(self):
        c = regles_test(test((2, 6), (5, 12, 0, 400), (4, 10, 0, 300), "Wi-Fi 5 GHz"))
        self.assertEqual({x.gravite for x in c} & {PROBLEME, CONSEIL}, set())

    def test_serveur_muet(self):
        self.assertIn("pas pu", titres(regles_test(test((2, 6), (2, 6, 0, None), (2, 6, 0, None)))))


class JournauxAbimes(unittest.TestCase):
    """Une ligne abîmée est sautée, les autres comptent : Vigie doit toujours s'ouvrir."""

    JOUR, MAINTENANT = "2026-12-23", datetime(2026, 12, 23, 14, 30)

    def charger(self, nom, abimer):
        minutes = [f"{self.JOUR} 10:{m:02};3;28;0;6;30;0;60;Wi-Fi 5 GHz;88;4,0;3,3" for m in range(40)]
        with tempfile.TemporaryDirectory() as d:
            for fichier, entete, lignes in (
                (f"mesures-{self.JOUR}.csv", Journal.ENTETE_MINUTES, minutes),
                ("incidents.csv", Journal.ENTETE_INCIDENTS, [f"{self.JOUR} 10:0{n}:00;{self.JOUR} 10:0{n}:30;30;Coupure;Ligne internet;364;Câble;;non;non;;;;" for n in (1, 2)]),
                ("lags.csv", Journal.ENTETE_LAGS, [f"{self.JOUR} 10:05:00;Ce PC;Câble;x"]),
            ):
                octets = "\n".join([";".join(entete), *lignes, ""]).encode("utf-8-sig")
                Path(d, fichier).write_bytes(abimer(octets) if fichier.startswith(nom) else octets)
            h = charger(d, self.MAINTENANT)
        return round(h.heures * 60), len(h.incidents), len(h.lags)

    def test_lignes_sautees(self):
        def francais(octets):  # réenregistré par un tableur
            return octets.replace(b"2026-12-23", b"23/12/2026")

        for nom, abimer, attendu in (
            ("aucun", None, (40, 2, 1)),
            ("mesures", lambda x: x + b"2026-12-23 10:41;3", (40, 2, 1)),
            ("mesures", lambda x: x + b"\0" * 300, (40, 2, 1)),
            ("mesures", lambda x: x.replace(b";60;", b";soixante;", 1), (39, 2, 1)),
            ("mesures", lambda x: x.replace(b";28;", b";\xff;", 1), (39, 2, 1)),
            ("mesures", francais, (0, 2, 1)),
            ("incidents", lambda x: x + b"2026-12-23 10:03:00;2026", (40, 2, 1)),
            ("incidents", francais, (40, 0, 1)),
            ("incidents", lambda x: x.decode("utf-8-sig").encode("cp1252"), (40, 0, 1)),
            ("lags", lambda x: x + b"2026-1", (40, 2, 1)),
        ):
            with self.subTest(nom=nom, attendu=attendu):
                self.assertEqual(self.charger(nom, abimer), attendu)


class Passe(unittest.TestCase):
    def test_chargement_cumule_et_limite_a_7_jours(self):
        with tempfile.TemporaryDirectory() as d:
            for jour in ("2026-12-01", "2026-12-16", "2026-12-23"):
                lignes = [";".join(Journal.ENTETE_MINUTES)]
                lignes += [f"{jour} {h:02}:{m:02};3;28;0;6;30;0;60;Wi-Fi 5 GHz;88;4,0;3,3" for h in (10, 14) for m in range(60)]
                (Path(d) / f"mesures-{jour}.csv").write_text("\n".join(lignes), "utf-8-sig")
            h = charger(d, datetime(2026, 12, 23, 14, 30))
        # Le 16 : seulement à partir de 14 h 30. Le 23 : tout. Le 1er : rien.
        self.assertAlmostEqual(h.heures, 2.5)
        self.assertEqual(len(h.minutes), 3)

    def test_heures_chargees(self):
        r = rythme.Rythme(rythme.PLAGE, (9,) * 24, (0,) * 24, 9, 200, 12, (20, 23), (7, 9), 6.2, rythme.LIGNE_INTERNET)
        (c,) = regles_historique(Historique([], [], rythme=r))
        self.assertEqual(c.titre, "Ça rame surtout entre 20 h et 23 h")
        self.assertIn("4 dernières semaines : 7 jours sur 9, 6 fois plus qu'aux autres heures", c.explication)
        self.assertEqual(regles_historique(Historique([], [], rythme=r._replace(etat=rythme.APPREND))), [])

    def test_comparaison_des_liaisons(self):
        def dire(liaison, *duels):
            return [(c.gravite, c.titre, c.conseil) for c in regles_historique(Historique([], [], duels=duels), liaison)]

        self.assertEqual(dire("Wi-Fi 2,4 GHz", PIRE), [(CONSEIL, "Ta connexion marche mieux en 2,4 GHz", "Reste en 2,4 GHz.")])
        for liaison, duel, comment in (("Wi-Fi 5 GHz", PIRE, "coupe « Rester en 5 GHz »"), ("Wi-Fi 2,4 GHz", MIEUX, "t'y met"), ("Wi-Fi 5 GHz", Duel("câble", "5 GHz", 0, 6, True), "Rebranche")):
            ((gravite, titre, conseil),) = dire(liaison, duel)
            self.assertEqual((gravite, titre), (CONSEIL, f"Ta connexion marche mieux en {duel.mieux}"))
            self.assertIn(comment, conseil)
        self.assertEqual(dire("Wi-Fi 5 GHz", PAREIL), [(INFO, "Pas de vraie différence entre 2,4 GHz et 5 GHz", "")])
        self.assertEqual(dire("Câble", PIRE) + dire("Wi-Fi 5 GHz", PIRE._replace(peu=0, beaucoup=0, sur=False)) + dire("Wi-Fi 5 GHz"), [])
        # Savoir qu'une autre liaison fait mieux passe avant.
        self.assertIn("mieux en câble", dire("Wi-Fi 5 GHz", MIEUX, Duel("câble", "5 GHz", 0, 6, True))[0][1])
        self.assertIn("mieux en 5 GHz", dire("Wi-Fi 5 GHz", Duel("câble", "5 GHz", 1, 1.5, True), MIEUX)[0][1])

    def test_un_seul_avis_sur_le_5ghz(self):
        """Tout l'écran dit la même chose : ne pas conseiller ici ce que les mesures déconseillent là."""
        essai = test((2, 6), (90, 95, 0, 58), (3, 9, 0, 52))
        for ici, autre, duel, voulu, exclu in ((WIFI, CINQ, PIRE, "Reste en 2,4 GHz", "5 GHz"), (CINQ, WIFI, MIEUX, "Reste en 5 GHz", "2,4 GHz"), (CINQ, WIFI, PIRE, "Choisis le réseau 2,4 GHz", "Reste en")):
            i = [incident("2026-12-23 10:00:00", "Wi-Fi / box", f"Wi-Fi {ici['bande']}")]
            constats = diagnostiquer({"liaison": "Wi-Fi", "wifi": ici}, [ici, autre], Historique(i, minutes("2026-12-23", [10, 11], f"Wi-Fi {ici['bande']}"), duels=[duel]), essai)
            conseils = " ".join([*(c.conseil for c in constats), *constats[0].faire])
            self.assertIn(voulu, conseils)
            self.assertNotIn(exclu, conseils)

    def test_ordre_et_bilan(self):
        h = Historique([incident("2026-12-23 10:00:00")], minutes("2026-12-23", range(3)))
        c = diagnostiquer({"liaison": "Wi-Fi", "wifi": WIFI}, [CINQ], h)
        self.assertEqual([x.gravite for x in c[1:]], sorted(x.gravite for x in c[1:]))
        self.assertIn("2026-12-23 10:00:00 : Internet coupé pendant 30 s", bilan(c, h))


class Conclusion(unittest.TestCase):
    MODERNE = {**CINQ, "radio": "802.11ax", "carte": "Intel AX200"}
    ANCIENNE = {**CINQ, "radio": "802.11n", "carte": "Atheros AR938x"}

    def conclure(self, incidents, wifi=WIFI, pics=0, heures=3, duels=()):
        liaison = f"Wi-Fi {wifi['bande']}" if wifi else "Câble"
        m = [{"minute": "2026-12-23 10", "liaison": liaison, "mesures": heures * 3600, "minutes": heures * 60, "pics": pics}]
        return conclure({"liaison": "Wi-Fi" if wifi else "Câble", "wifi": wifi}, Historique(incidents, m, duels=duels))

    def test_changer_de_bande(self):
        """L'étape « sans câble » suit les mesures ; sans mesure, le 5 GHz est le meilleur pari."""
        cas = [
            (WIFI, None, "passe sur le Wi-Fi 5 GHz de ta box."), (WIFI, MIEUX, "passe sur le Wi-Fi 5 GHz de ta box, il rame moins chez toi."),
            (WIFI, PIRE, "reste en 2,4 GHz, qui rame moins chez toi, et rapproche"), (WIFI, PAREIL, "Sans câble : rapproche"),
            (self.MODERNE, None, "Sans câble : rapproche"), (self.MODERNE, MIEUX, "reste en 5 GHz"), (self.MODERNE, PIRE, "passe sur le Wi-Fi 2,4 GHz"), (self.MODERNE, PAREIL, "Sans câble : rapproche"),
            (self.ANCIENNE, None, "change la carte"), (self.ANCIENNE, PIRE, "passe sur le Wi-Fi 2,4 GHz"), ({**WIFI, "radio": "802.11n"}, PAREIL, "Sans câble : rapproche"),
        ]  # fmt: skip
        for wifi, duel, voulu in cas:
            i = [incident("2026-12-23 10:00:00", "Wi-Fi / box", f"Wi-Fi {wifi['bande']}")]
            faire = self.conclure(i, wifi, duels=[duel] if duel else ()).faire
            self.assertEqual(len(faire), 3)
            self.assertIn(voulu, faire[1])

    def test_rien(self):
        self.assertEqual(self.conclure([]).gravite, BIEN)
        self.assertEqual(self.conclure([], heures=0).gravite, INFO)

    def test_wifi(self):
        i = [incident("2026-12-23 10:00:00", "Wi-Fi / box", "Wi-Fi 5 GHz")]
        c = self.conclure(i, self.ANCIENNE)
        self.assertEqual(c.titre, "Le Wi-Fi a des ratés, ta ligne internet va bien")
        self.assertIn("Atheros AR938x", " ".join(c.faire))
        self.assertIn("ta ligne internet et ton opérateur", c.innocents)
        self.assertNotIn("change la carte", " ".join(self.conclure(i, self.MODERNE).faire))

    def test_a_coups_sans_incident(self):
        self.assertIn("ratés", self.conclure([], pics=30).titre)
        self.assertEqual(self.conclure([], pics=10).gravite, BIEN)

    def test_bugs_d_une_autre_liaison_ignores(self):
        self.assertEqual(self.conclure([incident("2026-12-23 10:00:00", "Wi-Fi / box")], CINQ).gravite, BIEN)

    def test_programme(self):
        i = [incident("2026-12-23 10:00:00", "Wi-Fi / box", charge="oui", programme="sans doute Steam")]
        self.assertEqual(self.conclure(i).titre, "C'est Steam qui prend toute la connexion")
        i[0]["programme"] = "non identifié"
        self.assertIn("Un programme de ce PC", self.conclure(i).titre)
        self.assertIn("Gestionnaire des tâches", self.conclure(i).faire[1])

    def test_ligne_selon_le_lieu(self):
        for lieu, titre in (("entre box et opérateur", "entre la box"), ("chez l'opérateur", "chez ton opérateur"), ("au-delà de l'opérateur", "plus loin"), (None, "la ligne internet")):
            c = self.conclure([incident("2026-12-23 10:00:00", lieu=lieu)])
            self.assertIn(titre, c.titre)
            self.assertIn("ton Wi-Fi", c.innocents)

    def test_dns(self):
        self.assertIn("adresses des sites", self.conclure([incident("2026-12-23 10:00:00", "DNS (noms de sites)")]).titre)


class Explication(unittest.TestCase):
    def test_programme_sans_gros_trafic_pas_accuse(self):
        i = incident("2026-12-23 19:25:51", "Wi-Fi / box", nature="Ralentissement", programme="non identifié")
        resume, texte, programme = expliquer(i)
        self.assertEqual((resume, programme), ("Wi-Fi ralenti", ""))
        self.assertIn("364 ms", texte)
        self.assertNotIn("identifié", texte)

    def test_programme_gourmand(self):
        i = incident("2026-12-23 19:25:51", "Wi-Fi / box", charge="oui", programme="Steam", **{"programme (Mbit/s)": "90"})
        self.assertEqual(expliquer(i)[2], "Steam, 90 Mbit/s")

    def test_ancien_journal(self):  # lignes d'avant les colonnes programme et lieu
        self.assertEqual(expliquer(incident("2026-12-23 10:00:00"))[0], "Internet coupé")



class Lag(unittest.TestCase):
    T = 1_800_000_000

    def lag(self, **dernieres):
        """30 s normales, dont les 3 dernières modifiées."""
        mesures = [None]
        for i in range(30):
            m = Mesure(self.T - 30 + i, 4, [7, 8], True, "Wi-Fi 5 GHz", 100)
            m.services = {"Discord": 9}
            for cle, valeur in dernieres.items() if i >= 27 else ():
                setattr(m, cle, valeur)
            mesures.append(m)
        return expliquer_lag(mesures, self.T)

    def test_wifi(self):
        f = self.lag(box=60, internet=[64, 65])
        self.assertEqual(f["cause"], "Le Wi-Fi")
        self.assertIn("jusqu'à 60 ms", f["explication"])
        self.assertIn("pas répondu 3 fois", self.lag(box=None, internet=[None, None])["explication"])

    def test_ligne(self):
        f = self.lag(internet=[None, None], lieu=ACCES)
        self.assertEqual(f["cause"], "Ligne internet")
        self.assertIn("entre box et opérateur", f["explication"])

    def test_service(self):
        self.assertEqual(self.lag(rame="Discord")["cause"], "Discord")

    def test_pc(self):
        self.assertIn("processeur", self.lag(processeur=97)["explication"])
        self.assertIn("mémoire", self.lag(memoire=96)["explication"])

    def test_connexion_innocente(self):
        f = self.lag()
        self.assertEqual(f["cause"], "Pas la connexion")
        self.assertIn("box 4 ms, internet 7 ms, Discord 9 ms", f["explication"])

    def test_programme(self):
        self.assertIn("Steam utilisait beaucoup", self.lag(box=300, internet=[310, 310], recu=90, programme=("sans doute Steam", 90))["explication"])

    def test_trop_tot(self):
        self.assertIn("Pas assez", expliquer_lag([], self.T)["cause"])
        self.assertIn("Pas assez", expliquer_lag([Mesure(self.T - 300 - i, 4, [7]) for i in range(9)], self.T)["cause"])

    def test_resume_des_lags(self):
        def regles(*causes):
            return regles_lags(Historique([], [], [{"cause": c} for c in causes]))

        self.assertEqual(regles("Le Wi-Fi", "Le Wi-Fi", "Pas assez de mesures"), [])
        self.assertIn("ne viennent pas d'internet", titres(regles("Pas la connexion", "Pas la connexion", "Le Wi-Fi")))
        self.assertIn("pas tous la même cause", titres(regles("Le Wi-Fi", "Ligne internet", "Ce PC")))


class Essai(unittest.TestCase):
    def regles(self, avant, apres, quoi="le câble", fin="", duel=None):
        e = {"quoi": quoi, "début": "2026-12-23 20:00:00", "fin": fin, "liaison avant": "Wi-Fi 5 GHz"}
        return regles_essai(Historique([], [], (), e, avant, apres, duel_essai=duel), {"liaison": "Wi-Fi", "wifi": CINQ})

    def essai(self, *cas, **autres):
        return titres(self.regles(*cas, **autres))

    def test_aux_memes_heures(self):
        """Une mauvaise nuit d'un seul côté ne décide plus : ce sont les heures en commun qui comptent."""
        for duel, attendu in (
            (Duel("avant", "apres", 12, 12.6, False), "ça ne change rien"),
            (Duel("avant", "apres", 12, 30, True), "c'est pire"),
            (Duel("apres", "avant", 3, 30, True), "ça marche"),
            (Duel("apres", "avant", 20, 30, True), "c'est mieux"),
        ):
            (c,) = self.regles((468, 98), (1080, 464), duel=duel)
            self.assertIn(attendu, c.titre)
            self.assertIn("aux mêmes heures de la journée", c.explication)
        self.assertIn("50 % avant, 33 % après", c.explication)
        (c,) = self.regles((468, 98), (1080, 464))
        self.assertIn("c'est pire", c.titre)
        self.assertNotIn("mêmes heures", c.explication)

    def test_verdicts(self):
        cas = [
            ((87, 17), (0, 0), "pas encore commencé"),
            ((87, 17), (10, 0), "en cours"),
            ((10, 2), (60, 0), "pas de point de comparaison"),
            ((87, 17), (40, 0), "ça marche"),
            ((200, 80), (200, 50), "c'est mieux"),
            ((87, 17), (40, 6), "pas encore de différence"),
            ((87, 17), (150, 28), "ça ne change rien"),
            ((200, 10), (100, 30), "c'est pire"),
            ((200, 2), (200, 1), "rien à améliorer"),
        ]
        for avant, apres, attendu in cas:
            self.assertIn(attendu, self.essai(avant, apres), (avant, apres))
        self.assertIn("trop court", self.essai((87, 17), (10, 0), fin="2026-12-23 20:12:00"))

    def test_liaison_avant(self):
        m = [{"liaison": "Wi-Fi 2,4 GHz"}, {"liaison": "Wi-Fi 5 GHz"}, {"liaison": "Câble"}]
        self.assertEqual(liaison_avant(m, "Câble", "le câble"), "Wi-Fi 5 GHz")
        self.assertEqual(liaison_avant(m, "Wi-Fi 5 GHz", "le câble"), "Wi-Fi 5 GHz")

    def test_journal_relu(self):
        """Minutes réparties avant et après, avec les seules liaisons concernées."""

        def ligne(heure, liaison, pire=9):
            return f"2026-12-23 {heure};4;{pire};0;6;12;0;60;{liaison};100;0,1;0,1"

        with tempfile.TemporaryDirectory() as d:
            j = Journal(d)
            j.essai({"quoi": "le câble", "début": "2026-12-23 20:00:30", "fin": "", "liaison avant": "Wi-Fi 5 GHz"})
            j.lag({"heure": "2026-12-23 19:59:00", "cause": "Le Wi-Fi", "liaison": "Wi-Fi 5 GHz", "explication": "a ; b"})
            lignes = [ligne("19:57", "Wi-Fi 2,4 GHz"), ligne("19:58", "Wi-Fi 5 GHz", 200), ligne("19:59", "Wi-Fi 5 GHz"), ligne("20:00", "Wi-Fi 5 GHz"), ligne("20:01", "Wi-Fi 5 GHz"), ligne("20:02", "Câble"), ligne("20:03", "Câble")]
            (Path(d) / "mesures-2026-12-23.csv").write_text("\n".join([";".join(Journal.ENTETE_MINUTES), *lignes]), "utf-8-sig")
            h = charger(d, datetime(2026, 12, 23, 21))
        self.assertEqual((tuple(h.avant), tuple(h.apres)), ((2, 1), (2, 0)))
        self.assertEqual(h.lags[0]["explication"], "a ; b")


    def test_heures_en_commun_relues(self):
        """Avant : une soirée. Après : la même soirée le lendemain, pareille, puis une nuit horrible."""

        def lignes(jour, heures, un_sur):
            return [f"2026-12-{jour} {h:02}:{m:02};4;{200 if m % un_sur == 0 else 9};0;6;12;0;60;Wi-Fi 5 GHz;100;0,1;0,1" for h in heures for m in range(60)]

        with tempfile.TemporaryDirectory() as d:
            Journal(d).essai({"quoi": "le Wi-Fi plus stable", "début": "2026-12-23 00:00:00", "fin": "", "liaison avant": "Wi-Fi 5 GHz"})
            filaire = [x.replace("Wi-Fi 5 GHz", "Câble") for x in lignes(21, range(17, 24), 1)]  # sur une autre liaison : hors de l'essai
            for jour, siennes in ((21, filaire), (22, lignes(22, range(17, 24), 10)), (23, lignes(23, range(17, 24), 10)), (24, lignes(24, range(8), 1))):
                (Path(d) / f"mesures-2026-12-{jour}.csv").write_text("\n".join([";".join(Journal.ENTETE_MINUTES), *siennes]), "utf-8-sig")
            h = charger(d, datetime(2026, 12, 24, 9))
            duels = [(charger(d, datetime(2026, 12, 24, 9), x).duels, y) for x, y in ((True, 1), (False, 0))]
        self.assertEqual((tuple(h.avant), tuple(h.apres)), ((420, 42), (900, 522)))
        for x, combien in duels:
            self.assertEqual(len(x), combien)
        self.assertEqual((h.duel_essai.peu, h.duel_essai.beaucoup, h.duel_essai.sur), (6, 6, False))
        self.assertIn("ça ne change rien", titres(regles_essai(h, {"liaison": "Wi-Fi", "wifi": CINQ})))

    def test_chaque_essai_compte_les_bonnes_minutes(self):
        """Un réglage du Wi-Fi se juge à bande égale, un changement de bande une fois sur l'autre."""
        cas = [
            ("le Wi-Fi plus stable", "Wi-Fi 5 GHz", "apres"),
            ("le Wi-Fi plus stable", "Wi-Fi 2,4 GHz", None),
            ("une autre bande Wi-Fi", "Wi-Fi 5 GHz", None),
            ("une autre bande Wi-Fi", "Wi-Fi 2,4 GHz", "apres"),
            ("une autre carte Wi-Fi", "Wi-Fi 2,4 GHz", "apres"),
        ]
        for quoi, liaison, attendu in cas:
            essai = {"quoi": quoi, "début": "2026-12-23 20:00:00", "fin": "", "liaison avant": "Wi-Fi 5 GHz"}
            self.assertEqual(_cote(essai, {"minute": "2026-12-23 20:05", "liaison": liaison}), attendu, (quoi, liaison))
            self.assertEqual(_cote(essai, {"minute": "2026-12-23 19:55", "liaison": "Wi-Fi 5 GHz"}), "avant")


class ServiceSeul(unittest.TestCase):
    def test_conclusion_et_explication(self):
        i = [incident("2026-12-23 10:00:00", "Un seul service", "Wi-Fi 5 GHz", nature="Ralentissement", lieu="Discord")]
        h = Historique(i, [{"minute": "2026-12-23 10", "liaison": "Wi-Fi 5 GHz", "mesures": 7200, "minutes": 120, "pics": 0}])
        self.assertIn("Discord a eu des ratés, pas ta connexion", conclure({"liaison": "Wi-Fi", "wifi": CINQ}, h).titre)
        self.assertEqual(expliquer(i[0])[0], "Discord ralenti")


if __name__ == "__main__":
    unittest.main()
