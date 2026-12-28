"""Le menu de l'icône près de l'horloge, sans jamais en poser une."""

import ctypes
import types
import unittest
from unittest import mock

import plateau


class TestMenu(unittest.TestCase):
    def ouvrir(self, choix, **quoi):
        """Ce que le menu montre, et ce qu'il dit à la fenêtre une fois la ligne `choix` cliquée."""
        dit, vues = [], []
        p = types.SimpleNamespace(**{"sombre": True, "cherche": True, "maj": None, "raccourci": True, "fenetre": None, "_dire": dit.append, **quoi})
        p._lignes = types.MethodType(plateau.Plateau._lignes, p)
        with mock.patch.object(plateau, "_u") as u, mock.patch.object(plateau, "teinter_les_menus") as teinter:
            u.AppendMenuW.side_effect = lambda _, genre, numero, texte: vues.append((genre, numero, texte))
            u.TrackPopupMenu.side_effect = lambda *_: next((n for _, n, texte in vues if texte and texte.startswith(choix)), 0)
            plateau.Plateau._menu(p)
        teinter.assert_called_once_with(p.sombre)
        return vues, dit

    def test_chaque_ligne(self):
        for choix, quoi in (("Ouvrir", "ouvrir"), ("Paramètres", "parametres"), ("Tester", "test"), ("Expliquer", "lag"), ("Nouveautés", "nouveautes"), ("Rechercher", "chercher"), ("Quitter", "quitter")):
            self.assertEqual(self.ouvrir(choix)[1], [quoi])
        self.assertEqual(self.ouvrir("rien")[1], [])  # refermé sans choisir

    def test_mise_a_jour(self):
        """Prête, elle remplace la recherche ; depuis les sources, la recherche est grisée."""
        vues, dit = self.ouvrir("Relancer", maj="9.0.0")
        self.assertEqual((dit, any("Rechercher" in (x[2] or "") for x in vues)), (["maj"], False))
        grises = [x[2] for x in self.ouvrir("rien", cherche=False)[0] if x[0] == plateau.GRIS]
        self.assertEqual(grises, ["Rechercher une mise à jour"])

    def test_survol(self):
        """La souris passe : Windows montre le nom de Vigie, et la fenêtre n'en sait rien."""
        dit = []
        plateau.Plateau._recevoir(types.SimpleNamespace(_dire=dit.append), None, plateau.WM_ICONE, 0, 0x200)
        self.assertEqual((dit, plateau.NIF_TOUT & 4), ([], 4))

    def test_au_dessus(self):
        """Du volet « ^ » si l'icône y est, sinon de la barre des tâches ; ailleurs, là où est la souris."""
        def cadre(_, r):
            r._obj.left, r._obj.top, r._obj.right, r._obj.bottom = 100, 900, 300, 960

        def moniteur(_, m):
            m._obj.sans_la_barre.bottom = 1000

        with mock.patch.object(plateau, "_u") as u:
            u.GetWindowRect.side_effect = lambda *x: cadre(*x) or 1
            u.GetMonitorInfoW.side_effect = lambda *x: moniteur(*x) or 1
            for x, y, voulu in ((200, 930, 900), (500, 1020, 1000), (500, 400, 400)):
                self.assertEqual(plateau.au_dessus(plateau.wintypes.POINT(x, y)), voulu)
            u.IsWindowVisible.return_value = 0  # le volet est replié
            self.assertEqual(plateau.au_dessus(plateau.wintypes.POINT(200, 930)), 930)

    def test_theme_absent(self):
        """Un Windows sans ces fonctions garde ses menus."""
        with mock.patch.object(ctypes, "WinDLL", side_effect=OSError):
            plateau.teinter_les_menus(True)
