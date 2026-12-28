import ctypes
import unittest
from unittest import mock

import ouverture


class TestOuverture(unittest.TestCase):
    def test_se_dessine(self):
        """Rien, le carré de peinture, deux yeux, un clin d'œil, puis le V, une barre après l'autre ; terminé, il ne change plus."""
        dessin = ouverture.Dessin(132)
        self.addCleanup(dessin.fermer)

        def image(t):
            dessin.dessiner(t, 132)
            return ctypes.string_at(dessin.image.bits, 4 * 132 * 132)

        def point(vue, x, y):
            """(bleu, vert, rouge, force) à cet endroit du logo, sur 256 points."""
            x, y = (int(132 / 2 + (v - 128) * 100 / 256) for v in (x, y))
            return tuple(vue[4 * (132 * y + x) :][:4])

        self.assertFalse(any(image(0)))
        yeux, haut_du_v = ((94, 140), (162, 140)), ((68, 74), (188, 74))
        clin = ouverture.CLIN_S[1] + 0.05
        for t, oeil_gauche, oeil_droit, v in ((ouverture.PEINTURE_S[1] - 0.08, False, False, (False, False)), (1.1, True, True, (False, False)), (clin, True, False, (False, False)), (1.74, True, True, (False, False)), (ouverture.DROITE_S[0], None, True, (True, False)), (ouverture.POSE_S, None, None, (True, True))):
            vue = image(t)
            self.assertGreater(point(vue, 128, 40)[0], point(vue, 128, 40)[2])
            blanc = lambda x, y: point(vue, x, y)[2] > point(vue, 128, 40)[2] + 60  # le rouge monte là où le blanc couvre le bleu du carré
            for p, voulu in zip(yeux + haut_du_v, (oeil_gauche, oeil_droit, *v)):
                if voulu is not None:
                    self.assertEqual(blanc(*p), voulu, (t, p))
        self.assertEqual(image(ouverture.POSE_S), image(ouverture.POSE_S + 5))

    def test_peinture(self):
        """Des bulles séparées, qui finissent exactement en carré, sans jamais sortir de l'image."""
        plein = lambda forme: list(zip(forme[::2], forme[1::2]))
        marge = 256 * ouverture.MARGE
        for k in range(1, 100):
            for v in ouverture.peinture(k / 100):
                self.assertTrue(-marge < v < 256 + marge, k)
        for v, voulu in zip(max(plein(ouverture.peinture(1)), key=sum), max(plein(ouverture.CARRE), key=sum)):
            self.assertAlmostEqual(v, voulu, delta=1)
        self.assertEqual([round(f(ouverture.peinture(1))) for f in (min, max)], [8, 248])
        self.assertEqual(ouverture._filet((0, 0, 30), (100, 0, 30), 0), ())  # trop loin l'une de l'autre
        bords = ouverture._filet((0, 0, 30), (80, 0, 30), 0)
        haut, bas = bords[:9], bords[9:][::-1]
        self.assertTrue(all(a[1] < 0 < b[1] for a, b in zip(haut, bas)))  # ses deux bords ne se croisent pas
        self.assertTrue(all(abs(abs(y) - 30) < 0.01 for _, y in ouverture._filet((0, 0, 30), (80, 0, 30), 1)))  # tendu, il est droit

    def test_ne_retient_jamais_la_fenetre(self):
        """Même si le dessin échoue, la fenêtre s'ouvre."""
        o = ouverture.Ouverture(1)
        with mock.patch.object(o, "_montrer", side_effect=OSError), mock.patch("threading.excepthook"):
            o.start()
            o.join(5)
        self.assertEqual((o.calme.is_set(), o.posee.is_set(), o.arrivee.is_set()), (True, True, True))

    def test_attend_la_fenetre(self):
        """Les yeux ouverts, il ne bouge plus tant que la fenêtre se prépare ; jamais prête, il continue quand même."""
        o, vus = ouverture.Ouverture(1), []
        with mock.patch.object(ouverture, "_u", mock.Mock(GetSystemMetrics=lambda i: 1000)), mock.patch.object(o, "_poser", lambda *a: ouverture.time.sleep(0.002)), mock.patch.object(ouverture, "ATTENTE_S", 1.8), mock.patch.object(ouverture.Dessin, "dessiner", lambda _, t, taille: vus.append((t, o.calme.is_set()))):
            o.partir()
            o.run()
        arret = ouverture.CLIN_S[0]
        self.assertGreater(sum(t == arret for t, _ in vus), 20)
        self.assertEqual(vus[-1][0], ouverture.POSE_S)
        self.assertFalse(any(calme for t, calme in vus if t < ouverture.YEUX_S[1]))
        self.assertTrue(all(calme for t, calme in vus if t >= arret))

    def test_rejoint_sa_place(self):
        """Il part du milieu de l'écran et finit centré sur le logo de la fenêtre."""
        o, poses = ouverture.Ouverture(1), []
        faux = mock.Mock()
        faux.GetSystemMetrics.side_effect = (1920, 1080)
        o._poser = lambda fenetre, dessin, x, y, taille, force=1.0: poses.append((x + taille / 2, y + taille / 2, taille, force))
        with mock.patch.object(ouverture, "_u", faux), mock.patch.object(o, "_ecouter"), mock.patch.object(ouverture, "POSE_S", 0.02), mock.patch.object(ouverture, "DEPART_S", 0.1):
            o.prete.set()
            o.partir((100, 50, 24))
            o.run()
        self.assertEqual(poses[0], (960, 540, o.taille, 1.0))
        x, y, taille, force = poses[-1]
        self.assertTrue(abs(x - 112) < 90 and abs(y - 62) < 50 and taille < o.taille / 3 and force < 1, poses[-1])
        self.assertTrue(o.arrivee.is_set())
        faux.DestroyWindow.assert_called_once()


if __name__ == "__main__":
    unittest.main()
