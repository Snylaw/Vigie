import ctypes
import math
import tkinter as tk
import types
import unittest
from unittest import mock

import dessin
from moteur import Mesure
from page_performances import Images


def px(n):
    return n


def mesure(t, net=10, box=5):
    return Mesure(t, box, [net, net], True, "Wi-Fi 5 GHz", 90)


class TestCadrans(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.racine = tk.Tk()
        cls.racine.withdraw()
        dessin.preparer_polices(cls.racine)

    @classmethod
    def tearDownClass(cls):
        cls.racine.destroy()

    def test_barre_de_telechargement(self):
        clics = []
        b = dessin.Telechargement(tk.Frame(self.racine, bg=dessin.FOND), px, "Relancer", lambda: clics.append(1))
        allumes = lambda: sum(b.toile.itemcget(t, "fill") == dessin.COULEURS["accent"] for t in b.traits)

        def avancer(n):
            for _ in range(n):
                b._avancer()

        b.suivre("Vigie 9.9.9", 0.5)
        avancer(40)
        self.assertEqual((allumes(), b.part["text"], b.bouton), (18, "50 %", None))
        b.suivre("Vigie 9.9.9", 0.2)  # ne recule jamais
        b.suivre("prête", 1)
        avancer(5)
        self.assertFalse(b.pleine)
        avancer(30)
        self.assertEqual((allumes(), b.pleine, b.bouton), (len(b.traits), True, None))
        b.proposer()
        b.bouton.invoke()
        self.assertEqual(clics, [1])
        b.destroy()

    def test_barre_de_defilement(self):
        """Invisible au repos, elle se montre quand ça défile, et se tire."""
        self.racine.geometry("300x200+-9000+0")
        self.racine.deiconify()
        self.addCleanup(self.racine.withdraw)
        page = tk.Frame(self.racine, width=300, height=200, bg=dessin.FOND)
        page.pack_propagate(False)
        page.pack()
        self.addCleanup(page.destroy)
        zone = dessin.Defilant(page, lambda x: x, dessin.COULEURS)
        zone.pack(fill="both", expand=True, padx=28)
        tk.Frame(zone.contenu, height=1000, bg=dessin.FOND).pack(fill="x")
        self.racine.update()
        barre = zone.barre
        self.assertEqual(barre.winfo_x() + barre.winfo_width(), 300)  # au bord de la page
        self.assertEqual((barre.force, zone.toile.winfo_width()), (0.0, 244))
        zone.molette(-1)
        self.assertEqual((round(zone.toile.canvasy(0)), barre.force), (25, 1.0))
        barre.after_cancel(barre.repos)  # sans attendre
        barre._effacer()
        self.assertEqual((barre.force, barre.itemcget("trait", "image")), (0.0, ""))
        barre._presser(types.SimpleNamespace(y=barre._bouts()[0] + 5))
        barre._tirer(types.SimpleNamespace(y=5000))
        self.assertEqual(round(zone.toile.canvasy(0)), 800)  # tout en bas, pas plus loin
        barre._lacher(None)

    def test_avancement(self):
        """90 % à l'heure prévue ; en retard, il avance encore sans jamais annoncer la fin."""
        parts = [dessin.avancement(s, 10) for s in range(200)]
        self.assertEqual((parts[0], round(parts[5], 3), round(parts[10], 3)), (0, 0.45, 0.9))
        self.assertEqual(parts, sorted(parts))
        self.assertLess(parts[-1], 1)
        self.assertEqual([dessin.restant(s) for s in (90, 60, 7.2, 0, -5)], ["Encore environ 2 min", "Encore environ 60 s", "Encore environ 8 s"] + ["Encore quelques instants"] * 2)

    def test_barre_retiree_en_cours_de_route(self):
        """La connexion coupe pendant un téléchargement : rien ne reste en attente, sinon Tk ouvre une boîte d'erreur."""
        attentes = lambda: set(self.racine.tk.splitlist(self.racine.tk.call("after", "info")))
        avant = attentes()
        b = dessin.Telechargement(tk.Frame(self.racine, bg=dessin.FOND), px, "Relancer", None)
        b.suivre("Vigie 9.9.9", 0.5)
        b._avancer()
        self.assertEqual(len(attentes() - avant), 1)
        b.destroy()
        self.assertEqual(attentes() - avant, set())

    def test_barre_qui_se_remplit_seule(self):
        """Le bouton « Relancer » n'arrive qu'une fois la barre pleine à l'écran."""
        vus = []

        def regarder():
            vus.append((b.pleine, b.bouton is not None))
            if vus[-1] == (True, True) or len(vus) > 2000:
                self.racine.quit()
            else:
                self.racine.after(1, regarder)

        with mock.patch.object(dessin.Telechargement, "PAS_MS", 2):
            b = dessin.Telechargement(tk.Frame(self.racine, bg=dessin.FOND), px, "Relancer", None)
            b.suivre("Vigie 9.9.9", 1)
            b.proposer()
            regarder()
            self.racine.mainloop()
        self.assertEqual((vus[0], vus[-1], set(vus)), ((False, False), (True, True), {(False, False), (True, True)}))
        b.destroy()

    def test_chaque_seconde_garde_sa_place(self):
        c = dessin.Cadran(self.racine, px)
        # Des heures un peu irrégulières, puis 5 s sans mesure.
        for t in (100.0, 101.45, 102.51, 103.49, 108.5):
            c.ajouter(mesure(t))
        self.assertEqual([place for place, _ in c.traces], [0, 1, 2, 3, 8])

    def test_le_tour_ne_se_recouvre_pas(self):
        c = dessin.Cadran(self.racine, px)
        for t in range(500):
            c.ajouter(mesure(t))
        c.dessiner()
        self.assertEqual(len(c.traits), c.TOUR - c.VIDE)
        self.assertEqual(len({place % c.TOUR for place in c.traits}), c.TOUR - c.VIDE)
        self.assertEqual(c.derniere, 499)

    def cadran(self, mesures):
        """Un cadran assez grand pour se dessiner, hors de l'écran."""
        self.racine.overrideredirect(True)
        self.racine.geometry("600x600+-9000+0")
        self.racine.deiconify()
        self.addCleanup(self.racine.withdraw)
        cadre = tk.Frame(self.racine, bg=dessin.FOND)
        cadre.pack(fill="both", expand=True)
        self.addCleanup(cadre.destroy)
        c = dessin.Cadran(cadre, px)
        c.pack(fill="both", expand=True)
        for x in mesures:
            c.ajouter(x)
        self.racine.update()
        c.dessiner()
        coupe = mock.patch.object(dessin.mouvement, "COUPE", True)  # chaque trait est tout de suite à sa taille
        coupe.start()
        self.addCleanup(coupe.stop)
        return c

    def montrer_du_doigt(self, c, rang, rayon=230):
        x, y = c._point(rang, rayon)
        c._pointer(mock.Mock(x=round(x + (c.winfo_width() - c.cote) / 2), y=round(y + (c.winfo_height() - c.cote) / 2)))

    def test_le_trait_vise_grandit(self):
        """Et ses deux voisins à moitié. Les autres ne bougent pas. Un cran s'entend à chaque nouveau trait, pas au centre."""
        c = self.cadran(mesure(t) for t in range(100, 160))
        c.cran = mock.Mock()
        self.montrer_du_doigt(c, 30)
        self.montrer_du_doigt(c, 30)
        self.assertEqual((c.dessus, c.vise.t, c.grands), (30, 130, {29: 0.5, 30: 1.0, 31: 0.5}))
        self.assertTrue(c.itemcget("loupe", "image"))
        self.montrer_du_doigt(c, 31)
        self.assertEqual((c.vise.t, c.grands), (131, {30: 0.5, 31: 1.0, 32: 0.5}))
        self.montrer_du_doigt(c, 0)  # le tour se referme
        self.assertEqual(c.grands, {179: 0.5, 0: 1.0, 1: 0.5})
        self.montrer_du_doigt(c, 0, rayon=20)  # au centre
        self.assertEqual((c.dessus, c.vise, c.grands, c.itemcget("loupe", "image")), (None, None, {}, ""))
        self.assertEqual(c.cran.call_count, 3)

    def en_mouvement(self, c):
        """Les traits ne bougent que quand on appelle ce que rend cette fonction : `image(s)`, `s` secondes plus tard."""
        heure, animer = [100.0], mock.Mock()
        for ou, quoi, par in ((dessin.mouvement, "permis", lambda _: True), (dessin.mouvement, "devant", lambda _: True), (dessin.time, "perf_counter", lambda: heure[0]), (dessin, "animer", animer)):
            p = mock.patch.object(ou, quoi, par)
            p.start()
            self.addCleanup(p.stop)

        def image(s):
            heure[0] += s
            animer.call_args.args[3]()

        return image

    def test_souris_rapide(self):
        """Un trait nouveau à chaque image : ils se lèvent quand même au passage, retombent derrière, et le cercle caché n'est pas refait."""
        c = self.cadran(mesure(t) for t in range(150))
        image = self.en_mouvement(c)
        c.prevenir = mock.Mock()
        with mock.patch.object(c, "_rendre") as rendre:
            for rang in range(20, 80, 4):
                self.montrer_du_doigt(c, rang)
                image(0.006)
            self.assertTrue(c.voile.visible)
            for i in range(73, 77):  # y compris ceux que la souris a sautés
                self.assertGreater(c.grands[i], 0.2)
            self.assertLess(c.grands[20], 0.1)
            c.dessiner()  # une mesure arrive
            rendre.assert_not_called()
        self.assertLessEqual(c.prevenir.call_count, 2)  # les textes ne changent pas à chaque trait
        for _ in range(80):
            image(0.006)
        self.assertEqual((c.grands, c.voile.visible, c.en_retard), ({75: 0.5, 76: 1.0, 77: 0.5}, False, False))
        self.assertTrue(c.itemcget("loupe", "image"))
        c.liberer()
        self.assertIsNone(c.voile)

    def test_les_textes_finissent_justes(self):
        c = self.cadran(mesure(t) for t in range(150))
        self.en_mouvement(c)
        c.prevenir = mock.Mock(side_effect=lambda: dits.append(c.dessus))
        dits = []
        for rang in range(20, 40):
            self.montrer_du_doigt(c, rang)
        self.assertEqual(dits, [20])
        fin = tk.BooleanVar(self.racine)
        self.racine.after(3 * c.DIRE_MS, fin.set, True)
        self.racine.wait_variable(fin)
        self.assertEqual(dits, [20, 39])

    def test_vague(self):
        """Par le plus court chemin, même quand le tour se referme."""
        c = self.cadran(mesure(t) for t in range(180))
        c._balayer(178, 3)
        self.assertEqual(set(c.grands), {179, 0, 1, 2})
        c.grands = {}
        c._balayer(3, 1)
        self.assertEqual(set(c.grands), {2})

    def test_le_voile_est_pareil_au_cercle(self):
        """Sinon le cercle changerait d'aspect à chaque passage de la souris."""
        c = self.cadran(mesure(t, net=10 + t) for t in range(150))
        self.en_mouvement(c)
        self.assertTrue(c._agiter())
        image, milieu = ctypes.string_at(c.voile.image.bits, 4 * c.cote**2), c.cote / 2
        dessous = memoryview(c.planche.octets.raw)[c.planche.entete :]
        for x in range(0, c.cote, 3):
            for y in range(0, c.cote, 3):
                i, rayon = y * c.cote + x, math.hypot(x + 0.5 - milieu, y + 0.5 - milieu)
                if c._rayon(180) < rayon < c._rayon(280):
                    bleu, vert, rouge, opaque = image[4 * i : 4 * i + 4]
                    self.assertEqual(opaque, 255)
                    self.assertLessEqual(max(abs(a - b) for a, b in zip((rouge, vert, bleu), dessous[3 * i : 3 * i + 3])), 3)
                elif not c._rayon(174) < rayon < c._rayon(285):
                    self.assertEqual(image[4 * i + 3], 0)  # ce qui est autour, et les textes du centre, se voient

    def test_viser_a_peu_pres(self):
        """Une seconde sans mesure donne sa voisine ; loin de tout trait, rien."""
        c = self.cadran(mesure(t) for t in (100, 101, 103, 104))
        self.montrer_du_doigt(c, 2)
        self.assertEqual(c.dessus, 3)
        self.montrer_du_doigt(c, 90)
        self.assertIsNone(c.dessus)

    def test_le_morceau_redessine_se_fond_dans_le_cercle(self):
        """Là où rien n'a grandi, il est identique à l'image qu'il recouvre."""
        c = self.cadran(mesure(t, net=10 + t) for t in range(150))
        c.grands = {40: 0.0001}  # presque rien
        c._grossir()
        image, loupe = c.photo, c.loupe
        gauche, haut = (round(v) for v in c.coords("loupe"))
        dx, dy = gauche - (c.winfo_width() // 2 - c.cote // 2), haut - (c.winfo_height() // 2 - c.cote // 2)
        ecarts = [max(abs(a - b) for a, b in zip(loupe.get(x, y), image.get(x + dx, y + dy))) for x in range(0, loupe.width(), 3) for y in range(0, loupe.height(), 3)]
        self.assertLess(max(ecarts), 12)

    def test_couleurs(self):
        c = dessin.Cadran(self.racine, px)
        for t, (net, box) in enumerate(((10, 5), (None, 5), (400, 5), (130, 120))):
            c.ajouter(mesure(t, net, box))
        c.dessiner()
        self.assertEqual([x[1] for x in c.traits.values()], ["accent", "panne", "alerte", "alerte"])
        self.assertEqual([x[0] for x in c.traits.values()][1:3], [1, 1])

    def test_images_par_seconde(self):
        c = Images(self.racine, px)
        points = [mesure(t) for t in range(20)]
        serie = [100] * 20
        serie[5], serie[7] = 40, None
        c.montrer(points, serie, 100, "", "images par seconde")
        self.assertEqual([v[1] for v in c.traits.values()].count("alerte"), 1)
        self.assertEqual(len(c.traits), 19)
        points.append(mesure(20))
        c.vise = (100, 3)
        c.montrer(points, serie + [90], 100, "", "images par seconde")
        self.assertEqual((c.derniere, c.dit[0]), (1, 90))
        self.assertIsNotNone(c.vise)
        c.montrer(points, serie + [12], 100, "%", "carte graphique")
        self.assertIsNone(c.vise)  # la valeur survolée était en images par seconde
        self.assertNotIn("alerte", [v[1] for v in c.traits.values()])


if __name__ == "__main__":
    unittest.main()
