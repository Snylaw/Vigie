"""Tout ce qui bouge à l'écran.

Une seule horloge, calée sur l'écran, fait avancer toutes les animations d'une fenêtre ; elle s'arrête avec la dernière.
Deux façons de bouger :
- animer() change une valeur petit à petit, et la pièce se redessine : un bouton, un onglet ;
- une Scene photographie ce qui était là et ce qui le remplace, puis passe de l'un à l'autre par-dessus la fenêtre. La mise
  en page n'est faite qu'une fois : c'est aussi fluide pour un écran plein de textes que pour un écran vide.
  plier() y déplace chaque pièce une par une : tout s'allonge ou se resserre avec le menu.

Durées et courbe : transitions.dev. Rien ne bouge si Windows est réglé sans animations (Paramètres, Accessibilité, Effets visuels), si l'écran Paramètres de Vigie dit la même chose, ni quand ça ne se voit pas.
"""

import ctypes
import re
import sys
import time
import tkinter as tk
from ctypes import byref, c_int, c_void_p, wintypes

COUPE = False  # True : tout arrive tout de suite. Pour les tests.
IMAGES = None  # par seconde, au choix de l'utilisateur ; None : autant que l'écran ; 0 : rien ne bouge
EN_MAIN = False  # la fenêtre est tenue, pour la déplacer ou l'agrandir (cadre.py) : les animations attendent
APPUI, VITE, NORMAL, LENT = 0.08, 0.15, 0.25, 0.35  # secondes : un appui ; un survol ; un choix ; un panneau ou un écran
REPRISES = 3  # images laissées à la fenêtre pour se redessiner sous une Scene, avant de la photographier

_u, _g, _m, _dwm = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("msimg32"), ctypes.WinDLL("dwmapi")
_P, _I, _D = c_void_p, c_int, wintypes.DWORD
for _f, _arguments, _rend in (
    (_u.GetParent, (_P,), _P),
    (_u.GetForegroundWindow, (), _P),
    (_u.GetDCEx, (_P, _P, _D), _P),
    (_u.ReleaseDC, (_P, _P), _I),
    (_u.ClientToScreen, (_P, _P), _I),
    (_u.ShowWindow, (_P, _I), _I),
    (_u.RedrawWindow, (_P, _P, _P, wintypes.UINT), _I),
    (_u.SetWindowPos, (_P, _P, _I, _I, _I, _I, wintypes.UINT), _I),
    (_u.DestroyWindow, (_P,), _I),
    (_u.SetWindowRgn, (_P, _P, _I), _I),
    (_g.CreateRoundRectRgn, (_I, _I, _I, _I, _I, _I), _P),
    (_u.SendMessageW, (_P, wintypes.UINT, _P, _P), _P),
    (_u.CreateWindowExW, (_D, wintypes.LPCWSTR, wintypes.LPCWSTR, _D, _I, _I, _I, _I, _P, _P, _P, _P), _P),
    (_u.UpdateLayeredWindow, (_P, _P, _P, _P, _P, _P, _D, _P, _D), _I),
    (_g.CreateCompatibleDC, (_P,), _P),
    (_g.CreateDIBSection, (_P, _P, _D, _P, _P, _D), _P),
    (_g.SelectObject, (_P, _P), _P),
    (_g.DeleteObject, (_P,), _I),
    (_g.DeleteDC, (_P,), _I),
    (_g.BitBlt, (_P, _I, _I, _I, _I, _P, _I, _I, _D), _I),
    (_g.GetStockObject, (_I,), _P),
    (_g.SetDCBrushColor, (_P, _D), _D),
    (_g.PatBlt, (_P, _I, _I, _I, _I, _D), _I),
    (_g.SelectClipRgn, (_P, _P), _I),
    (_g.IntersectClipRect, (_P, _I, _I, _I, _I), _I),
    (_g.SetStretchBltMode, (_P, _I), _I),
    (_g.StretchBlt, (_P, _I, _I, _I, _I, _P, _I, _I, _I, _I, _D), _I),
    (_m.AlphaBlend, (_P, _I, _I, _I, _I, _P, _I, _I, _I, _I, _D), _I),
):
    _f.argtypes, _f.restype = _arguments, _rend


def adoucir(t):
    """cubic-bezier(0.22, 1, 0.36, 1) : part vite et se pose en douceur, sans jamais dépasser. De 0 à 1."""
    bas, haut = 0.0, 1.0
    for _ in range(18):
        s = (bas + haut) / 2
        if 3 * (1 - s) * s * (0.22 * (1 - s) + 0.36 * s) + s**3 < t:
            bas = s
        else:
            haut = s
    return 1 - (1 - haut) ** 3 if t < 1 else 1.0


def regulier(t):
    """Presque la même vitesse du début à la fin, comme une main qui trace."""
    return t * t * (3 - 2 * t)


def entre(a, b, part):
    """Entre deux nombres, deux couleurs, ou deux listes des uns ou des autres."""
    if isinstance(a, str):
        if a == b:
            return b
        x, y = (tuple(int(c[i : i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
        return "#" + "".join(f"{round(p + (q - p) * part):02x}" for p, q in zip(x, y))
    if isinstance(a, (list, tuple)):
        return [entre(p, q, part) for p, q in zip(a, b)]
    return a + (b - a) * part


def visible(x):
    """Ni cachée, ni recouverte par un autre écran (Pile)."""
    if not x.winfo_viewable():
        return False
    while x:
        if getattr(x, "dessous", False):
            return False
        x = x.master
    return True


def permis(x):
    """Est-ce que ça se verrait, et est-ce que quelqu'un veut bien des animations ?"""
    return visible(x) and animations()


def animations():
    """Windows et l'utilisateur en veulent-ils ?"""
    return not COUPE and IMAGES != 0 and windows_en_veut()


def windows_en_veut():
    oui = wintypes.BOOL(True)
    _u.SystemParametersInfoW(0x1042, 0, byref(oui), 0)  # SPI_GETCLIENTAREAANIMATION
    return bool(oui)


# ---------------------------------------------------------------- horloge


class _Horloge:
    """Celle d'une fenêtre Tk."""

    def __init__(self, racine):
        self.racine, self.cours, self.bat, self.photographie, self.presse, self.retard = racine, {}, False, False, False, False
        self.libre, self.suivante = False, 0.0  # sans tenir compte d'IMAGES ; quand montrer la prochaine image, sinon

    def lancer(self, cle, animation):
        self.cours[cle] = animation
        if not self.bat:
            self.bat = True
            self.racine.after(0, self._battre)

    def _battre(self):
        if EN_MAIN:  # chaque image attend celle de l'écran : autant de fois où la fenêtre ne suit pas la souris
            self.racine.after(50, self._battre)
            return
        maintenant, fins = time.perf_counter(), []
        for cle, a in list(self.cours.items()):
            if self.cours.get(cle) is not a:  # remplacée par une précédente, à l'instant
                continue
            try:
                if not cle[0].winfo_exists():
                    del self.cours[cle]
                    if cle[1] == "scene":  # sa photo ne doit pas rester sur la fenêtre
                        fins.append(a.fin)
                    continue
                if a.debut is None:
                    a.debut = maintenant
                a.vu = maintenant
                part = min(1.0, (maintenant - a.debut) / a.duree)
                a.avancer(part)
                if part >= 1 and self.cours.get(cle) is a:  # peindre() a pu laisser passer un geste qui la relance
                    del self.cours[cle]
                    fins.append(a.fin)
            except Exception:  # une animation ratée n'arrête pas les autres
                self.racine.report_callback_exception(*sys.exc_info())
                if self.cours.pop(cle, None) and cle[1] == "scene":
                    fins.append(a.fin)
        for fin in fins:
            self.finir(fin)
        if self.cours:
            self.racine.update_idletasks()
            if not self.presse:
                self._attendre()
            self.presse = False
            self.racine.after(0, self._battre)
        else:
            self.bat = False

    def _attendre(self):
        """L'image suivante de l'écran, ou une des suivantes s'il en montre plus que IMAGES."""
        _dwm.DwmFlush()
        if IMAGES and not self.libre:
            while time.perf_counter() < self.suivante - 0.003:
                _dwm.DwmFlush()
            self.suivante = max(self.suivante, time.perf_counter() - 1 / IMAGES) + 1 / IMAGES

    def finir(self, fin):
        try:
            if fin:
                fin()
        except Exception:  # sinon plus rien ne bougerait, et plus aucune mesure n'arriverait (occupe)
            self.racine.report_callback_exception(*sys.exc_info())


class _Animation:
    def __init__(self, avancer, duree, fin):
        self.avancer, self.duree, self.fin, self.debut, self.vu = avancer, duree, fin, None, None


def _horloge(x):
    racine = x._root()
    if not hasattr(racine, "horloge"):
        racine.horloge = _Horloge(racine)
    return racine.horloge


def animer(x, nom, cible, dessiner, duree=NORMAL, fin=None, allure=adoucir):
    """Amène `x.nom` à `cible` en appelant `dessiner()` à chaque image. Relancée en route, elle repart d'où elle est."""
    horloge, cle, depart = _horloge(x), (x, nom), getattr(x, nom)
    en_route = horloge.cours.get(cle)
    if en_route and en_route.cible == cible:
        return
    if depart == cible or not permis(x):
        horloge.cours.pop(cle, None)
        change = depart != cible
        setattr(x, nom, cible)
        if change or en_route:
            dessiner()
        if fin:
            fin()
        return

    def avancer(part):
        setattr(x, nom, cible if part >= 1 else entre(depart, cible, allure(part)))
        dessiner()

    a = _Animation(avancer, duree, fin)
    a.cible = cible
    if en_route:  # relancée en route : elle avance dès la prochaine image, sans en sauter une
        a.debut = en_route.vu
    horloge.lancer(cle, a)


def peindre(x):
    """Redessine tout de suite ce que `x` vient de découvrir. Sinon, au pas suivant, Windows recopierait plus loin des morceaux pas encore dessinés."""
    x.update_idletasks()
    _u.RedrawWindow(x.winfo_id(), None, None, 0x180)
    while x.tk.dooneevent(4 | 2):  # les demandes de dessin qui viennent d'arriver, sans attendre
        pass
    x.update_idletasks()


def montrer_d_un_coup(fenetre, garnir):
    """Fait réapparaître une fenêtre retirée de l'écran. Windows a tout oublié d'elle : sans ce voile, ses morceaux arriveraient un par un, en blanc d'abord."""
    def voiler(oui):
        _dwm.DwmSetWindowAttribute(_P(_u.GetParent(fenetre.winfo_id())), 13, byref(c_int(oui)), 4)  # DWMWA_CLOAK

    voiler(True)
    try:
        fenetre.deiconify()
        garnir()
        while fenetre.tk.dooneevent(4 | 32 | 2):  # tout ce qui reste à dessiner, sans attendre ; un dessin peut en demander un autre
            pass
        _dwm.DwmFlush()  # l'image complète est arrivée
    finally:
        voiler(False)


def liberer(x, oui):
    """Montre toutes les images de l'écran, même si IMAGES en demande moins : le temps de comparer les deux."""
    _horloge(x).libre = oui


def en_route(x, nom):
    return (x, nom) in _horloge(x).cours


def defile(x):
    """Une zone qui contient `x` est-elle en train de défiler ?"""
    return any(nom == "haut" and str(x).startswith(f"{zone}.") for zone, nom in _horloge(x).cours)


def arreter(x, nom):
    _horloge(x).cours.pop((x, nom), None)


def tout_finir(x):
    """Mène chaque animation à sa fin, tout de suite."""
    horloge = _horloge(x)
    while horloge.cours:
        cle = next(iter(horloge.cours))
        a = horloge.cours.pop(cle)
        if cle[1] == "scene":
            horloge.finir(a.fin)
        elif cle[0].winfo_exists():
            horloge.finir(lambda: a.avancer(1.0))
            horloge.finir(a.fin)


# ---------------------------------------------------------------- scènes


class Image:
    """Une image en mémoire, que Windows sait copier, étirer et mélanger très vite."""

    def __init__(self, l, h):
        self.l, self.h, bits = l, h, _P()
        self.dc = _g.CreateCompatibleDC(None)
        _g.SetStretchBltMode(self.dc, 3)
        self.plan = _g.CreateDIBSection(self.dc, (_D * 10)(40, l, -h & 0xFFFFFFFF, 1 | 32 << 16), 0, byref(bits), None, 0)
        self.bits = bits.value
        self.avant = _g.SelectObject(self.dc, self.plan)
        _g.SelectObject(self.dc, _g.GetStockObject(18))  # le pinceau dont remplir() choisit la couleur

    def copier(self, source):
        _g.BitBlt(self.dc, 0, 0, self.l, self.h, source.dc, 0, 0, 0xCC0020)

    def remplir(self, x, y, l, h, couleur):
        """`couleur` : 0xBBGGRR."""
        _g.SetDCBrushColor(self.dc, couleur)
        _g.PatBlt(self.dc, x, y, l, h, 0xF00021)

    def limiter(self, boite):
        """Ne plus rien dessiner hors de cette zone ; None : partout."""
        _g.SelectClipRgn(self.dc, None)
        if boite:
            _g.IntersectClipRect(self.dc, *boite)

    def poser(self, source, x, y, l, h, sx, sy, sl, sh, force=1.0):
        """Pose ce morceau de `source`, étiré à `l` sur `h` ; `force` de 0 à 1."""
        if min(l, h, sl, sh) <= 0 or force <= 0:
            return
        if force >= 1:  # bien plus rapide
            _g.StretchBlt(self.dc, x, y, l, h, source.dc, sx, sy, sl, sh, 0xCC0020)
        else:
            _m.AlphaBlend(self.dc, x, y, l, h, source.dc, sx, sy, sl, sh, round(255 * min(1.0, force)) << 16)

    def fermer(self):
        if self.dc:
            _g.SelectObject(self.dc, self.avant)
            _g.DeleteObject(self.plan)
            _g.DeleteDC(self.dc)
            self.dc = None

    __del__ = fermer


class Scene:
    """Une photo d'un morceau de la fenêtre, posée juste au-dessus de lui. Les clics passent au travers."""

    def __init__(self, fenetre, boite):
        """`boite` : gauche, haut, droite et bas du morceau, sur l'écran."""
        self.cadre = _u.GetParent(fenetre.winfo_id())
        self.x, self.y = boite[0] - fenetre.winfo_rootx(), boite[1] - fenetre.winfo_rooty()
        self.l, self.h = boite[2] - boite[0], boite[3] - boite[1]
        self.toile = self.photographier()
        self.voile = self._poser_un_voile()
        if (self.l, self.h) == (fenetre.winfo_width(), fenetre.winfo_height()):  # sinon elle cacherait les coins arrondis de la fenêtre
            rond = round(20 * fenetre.winfo_fpixels("1i") / 96)  # un peu plus que ceux de Windows 11, dont le bord reste lisse dessous
            _u.SetWindowRgn(self.voile, _g.CreateRoundRectRgn(0, 1, self.l + 1, self.h + 1, rond, rond), 0)  # sans la première ligne, où Windows trace son bord ; il garde ce contour et le jettera
        self.montrer()
        _u.ShowWindow(self.voile, 8)  # sans prendre le clavier

    def _poser_un_voile(self):
        return _u.CreateWindowExW(0x80000 | 0x20 | 0x8000000 | 0x80, "Static", "", 0x80000000, 0, 0, 0, 0, self.cadre, None, None, None)

    def photographier(self):
        """Ce que la fenêtre montre à cet endroit, sans cette photo-ci."""
        image, dc = Image(self.l, self.h), _u.GetDCEx(self.cadre, None, 2)
        _g.BitBlt(image.dc, 0, 0, self.l, self.h, dc, self.x, self.y, 0xCC0020)
        _u.ReleaseDC(self.cadre, dc)
        return image

    def montrer(self, force=1.0, dx=0, dy=0):
        """`dx`, `dy` : ne montrer que ce qui est à droite et plus bas que ce point."""
        ou = wintypes.POINT(self.x + dx, self.y + dy)
        _u.ClientToScreen(self.cadre, byref(ou))  # la fenêtre a pu bouger
        taille, source, mode = wintypes.SIZE(self.l - dx, self.h - dy), wintypes.POINT(dx, dy), _D(round(255 * force) << 16)
        _u.UpdateLayeredWindow(self.voile, None, byref(ou), byref(taille), self.toile.dc, byref(source), 0, byref(mode), 2)

    def fermer(self):
        if self.voile:
            _u.DestroyWindow(self.voile)
            self.voile = None
            self.toile.fermer()


class Nappe(Scene):
    """La photo de ce qui arrive, qui glisse sous la Scene de ce qui part. Windows mélange les deux : à chaque image, il n'y a rien à recalculer."""

    def __init__(self, scene, glisse, monte, bord):
        """`bord` : ce qui ne glisse pas autour, pour garder les coins arrondis."""
        haut, ici = bord if monte else 0, scene.photographier()
        self.cadre, self.x, self.y, self.l, self.h = scene.cadre, scene.x + bord, scene.y + haut, scene.l - 2 * bord, scene.h - haut - bord
        self.gauche, self.monte, l, h = max(0, glisse), monte, self.l, self.h
        self.toile = Image(l + abs(glisse), h + monte)
        self.toile.poser(ici, self.gauche, monte, l, h, bord, haut, l, h)
        self.toile.poser(ici, self.gauche, 0, l, monte, bord, haut, l, 1)  # ce que le glissement découvre
        self.toile.poser(ici, 0 if glisse > 0 else l, monte, abs(glisse), h, bord if glisse > 0 else bord + l - 1, haut, 1, h)
        ici.fermer()
        self.voile = self._poser_un_voile()
        self.glisser(glisse, monte)
        _u.SetWindowPos(self.voile, scene.voile, 0, 0, 0, 0, 0x53)  # juste dessous

    def glisser(self, dx, dy):
        ou, taille, source, mode = wintypes.POINT(self.x, self.y), wintypes.SIZE(self.l, self.h), wintypes.POINT(self.gauche - dx, self.monte - dy), _D(255 << 16)
        _u.ClientToScreen(self.cadre, byref(ou))
        _u.UpdateLayeredWindow(self.voile, None, byref(ou), byref(taille), self.toile.dc, byref(source), 0, byref(mode), 2)


def devant(x):
    """Sa fenêtre est-elle celle dont on se sert ?"""
    return _u.GetForegroundWindow() == _u.GetParent(x.winfo_toplevel().winfo_id())


def _boite(x):
    return x.winfo_rootx(), x.winfo_rooty(), x.winfo_rootx() + x.winfo_width(), x.winfo_rooty() + x.winfo_height()


def en_vue(x, boite=None):
    """La boîte de `x`, sans ce que ses parents en coupent : (gauche, haut, droite, bas) sur l'écran."""
    boite, dernier = boite or _boite(x), x.winfo_toplevel()
    while x is not dernier:
        x = x.master
        boite = _croiser(boite, _boite(x))
    return boite


def _scene(x, boite=None):
    """Une Scene de `x`, ou de cette partie ; None : jamais par-dessus la fenêtre d'un autre programme, ni dans une autre Scene."""
    if not permis(x) or _horloge(x).photographie or not devant(x):
        return None
    finir(x)
    boite = en_vue(x, boite)  # au-delà, la photo serait noire et déborderait de la fenêtre
    return Scene(x.winfo_toplevel(), boite) if min(boite[2] - boite[0], boite[3] - boite[1]) >= 20 else None


def _mettre_en_page(x, scene, changer):
    """Fait `changer()` sous la photo, qui cache la mise en page en train de se faire."""
    horloge = _horloge(x)
    horloge.photographie = True
    try:
        changer()
        x.update_idletasks()
    except BaseException:
        scene.fermer()
        raise
    finally:
        horloge.photographie = False


def finir_les_scenes(x):
    """La fenêtre change de taille : une photo de l'ancienne resterait posée par-dessus la nouvelle."""
    horloge = _horloge(x)
    for cle in [c for c in horloge.cours if c[1] == "scene"]:
        horloge.finir(horloge.cours.pop(cle).fin)


def occupe(x):
    """Un écran ou un panneau est-il en train d'arriver ? Mieux vaut attendre qu'il soit posé pour le remplir."""
    return _horloge(x).retard or any(nom == "scene" for _, nom in _horloge(x).cours)


def retenir(x, oui):
    """Fait dire à occupe() que rien d'autre ne doit encore arriver."""
    _horloge(x).retard = oui


def finir(x):
    """Termine tout de suite la Scene en cours dans cette fenêtre."""
    horloge = _horloge(x)
    while cle := next((c for c in horloge.cours if c[1] == "scene"), None):  # la fin de l'une peut en lancer une autre
        horloge.cours.pop(cle).fin()


def jouer(x, scene, composer, duree, fin=None, garder=False, reprises=REPRISES):
    """`composer(part)`, de 0 à 1, après avoir laissé la fenêtre se redessiner dessous. `garder` : la photo reste, `fin()` s'en occupe."""
    attente = [reprises]

    def avancer(part):
        if attente[0]:
            attente[0] -= 1
            _horloge(x).presse = True
            _u.RedrawWindow(scene.cadre, None, None, 0x180)  # tout ce qui attend, d'un coup : sinon Windows en redessine un morceau à la fois
            a.debut = None  # le temps ne compte qu'à partir de la première image qui bouge
            return
        composer(adoucir(part))

    def fermer():
        if not garder:
            scene.fermer()
        if fin:
            fin()

    a = _Animation(avancer, duree, fermer)
    _horloge(x).lancer((x, "scene"), a)


def fondre(x, changer, duree=NORMAL, monte=0, glisse=0, bord=0, pendant=None, fin=None):
    """Fait `changer()`, et passe en douceur de l'ancienne image de `x` à la nouvelle, qui arrive de `monte` points plus bas ou `glisse` plus à droite.

    `bord` : ce qui ne glisse pas autour. `pendant(part)` : ce qui change en même temps ailleurs. `fin()` : ce qui peut attendre que tout soit posé."""
    scene = _scene(x)
    if not scene:
        changer()
        for suite in (pendant and (lambda: pendant(1.0)), fin):
            if suite:
                suite()
        return
    _mettre_en_page(x, scene, changer)
    nappes = []

    def composer(part):
        if pendant:
            pendant(part)
        if monte or glisse:
            if not nappes:
                nappes.append(Nappe(scene, glisse, monte, bord))
            nappes[0].glisser(round(glisse * (1 - part)), round(monte * (1 - part)))
        scene.montrer(max(0.0, 1 - (1.5 if nappes else 1) * part))

    def finir():
        for nappe in nappes:
            nappe.fermer()
        if pendant:
            pendant(1.0)
        if fin:
            fin()

    jouer(x, scene, composer, duree, finir)


def _colonne(x):
    """Ce qui s'allonge avec `x`, jusqu'à ce qui a un voisin à côté de lui ; la rangée où il est ; la zone qui défile où ça se trouve."""
    rangee = None
    while not rangee and x.master and not isinstance(x.master, (tk.Canvas, tk.Tk, tk.Toplevel)):
        g, h, d, b = _boite(x)
        if any(v is not x and v.winfo_ismapped() and (q := _boite(v))[1] < b and q[3] > h and (q[0] >= d or q[2] <= g) for v in x.master.winfo_children()):
            rangee = x.master
        else:
            x = x.master
    vue = x
    while vue.master and not isinstance(vue, (tk.Canvas, tk.Tk, tk.Toplevel)):
        vue = vue.master
    return x, rangee or x, vue


def deplier(cadre, ouvert, poser, ranger):
    """Affiche `cadre` par `poser()`, ou le retire par `ranger()` : il se découvre, et ce qui est dessous glisse."""
    changer, parent = poser if ouvert else ranger, cadre.master
    scene = None
    if permis(parent):
        parent.update_idletasks()
        colonne, rangee, vue = _colonne(parent)
        scene = _scene(vue)
    if not scene:
        changer()
        return

    def mesurer():
        """Où commence le cadre, où finit la rangée, et leurs hauteurs."""
        origine = vue.winfo_rooty()
        return cadre.winfo_rooty() - origine, _boite(rangee)[3] - origine, colonne.winfo_reqheight(), rangee.winfo_reqheight(), parent.winfo_rooty()

    deplie = mesurer()
    _mettre_en_page(parent, scene, changer)
    replie = deplie if ouvert else None
    if ouvert:
        deplie = mesurer()
    else:
        cadre = parent  # il a pu être détruit
        replie = mesurer()
    haut, bas, avant, apres = deplie[0], replie[1], scene.toile, []
    long, large = deplie[2] - replie[2], deplie[3] - replie[3]
    x, l = colonne.winfo_rootx() - vue.winfo_rootx(), colonne.winfo_width()
    glisse = 0 <= haut < scene.h and deplie[4] == replie[4]  # sinon la page a défilé toute seule : un simple fondu
    long, large = min(long, scene.h - haut), min(large, scene.h - haut)  # sous la fenêtre, rien ne se voit : le mouvement durerait un clin d'œil

    recul = replie[4] - deplie[4]  # en bas de page, refermer fait redescendre tout ce qui est au-dessus
    retire = deplie[2] - replie[2]  # ce que refermer enlève ; ce qui suit remonte d'autant, moins ce recul

    def composer(part):
        if not glisse and (ouvert or recul <= 0):
            scene.montrer(1 - part)
            return
        if not apres:
            apres.append(scene.photographier())
            scene.toile = Image(scene.l, scene.h)
        if not glisse:  # jamais un fondu de deux textes : le haut redescend, et le contenu passe sous ce qui suit
            total = min(recul, scene.h)
            d = round(total * part)
            dessous = max(d, round(haut + retire + (recul - retire) * part))  # où commence ce qui suit le cadre
            scene.toile.poser(apres[0], 0, 0, scene.l, d, 0, total - d, scene.l, d)
            scene.toile.poser(avant, 0, d, scene.l, min(scene.h, dessous) - d, 0, 0, scene.l, min(scene.h, dessous) - d)
            reste = min(scene.h - dessous, scene.h - haut - recul)
            if reste > 0:
                scene.toile.poser(apres[0], 0, dessous, scene.l, reste, 0, haut + recul, scene.l, reste)
            scene.montrer()
            return
        dedans, dehors = (apres[0], avant) if ouvert else (avant, apres[0])
        part = part if ouvert else 1 - part
        vu, coupe = haut + round(long * part), min(scene.h, bas + round(large * part))  # fin du cadre ; début de ce qui est sous la rangée
        scene.toile.poser(dedans, 0, haut, scene.l, scene.h - haut, 0, haut, scene.l, scene.h - haut)
        scene.toile.poser(dehors, x, vu, l, coupe - vu, x, haut, l, coupe - vu)
        scene.toile.poser(dehors, 0, coupe, scene.l, scene.h - coupe, 0, coupe - round(large * part), scene.l, scene.h - coupe)
        scene.montrer(dy=haut)

    def fin():
        for image in (avant, *apres):
            image.fermer()

    jouer(parent, scene, composer, LENT if long > 200 else NORMAL, fin)


def _bloc(toile, image, haut, long, ou, h, l, dx=0, force=1.0):
    """Pose à `ou`, sur `h` de haut, le morceau de `long` points qui commence à `haut` : ses deux bouts restent intacts, sa dernière ligne avant le bas le prolonge."""
    bas = min(16, h // 2, long // 2)
    corps = min(h - bas, long - bas)
    toile.poser(image, dx, ou, l, corps, 0, haut, l, corps, force)
    toile.poser(image, dx, ou + corps, l, h - bas - corps, 0, haut + corps - 1, l, 1, force)
    toile.poser(image, dx, ou + h - bas, l, bas, 0, haut + long - bas, l, bas, force)


def remplacer(vue, cadre, changer, sens=1):
    """Fait `changer()`, qui refait le contenu de `cadre` : chaque bloc va de la place de l'ancien à la sienne en prenant sa hauteur,
    et le nouveau contenu arrive de la droite (`sens` 1) ou de la gauche (-1). Ce qui est au-dessus, dans `vue`, se fond."""
    scene = _scene(vue)
    if not scene:
        changer()
        return

    def blocs():
        haut = vue.winfo_rooty()
        return [(x.winfo_rooty() - haut, x.winfo_height()) for x in cadre.winfo_children() if x.winfo_ismapped()]

    anciens, depart = blocs(), cadre.winfo_rooty() - vue.winfo_rooty()
    _mettre_en_page(vue, scene, changer)
    fond = [v >> 8 for v in cadre.winfo_rgb(cadre["bg"])]
    fond = fond[2] << 16 | fond[1] << 8 | fond[0]
    images, nouveaux = [scene.toile], []

    def composer(part):
        if len(images) == 1:
            images.append(scene.photographier())
            scene.toile = Image(scene.l, scene.h)
            nouveaux.extend(blocs())
        avant, apres = images
        coupe = max(0, min(scene.h, depart, cadre.winfo_rooty() - vue.winfo_rooty()))
        toile = scene.toile
        toile.remplir(0, 0, scene.l, scene.h, fond)
        toile.poser(avant, 0, 0, scene.l, coupe, 0, 0, scene.l, coupe)
        toile.poser(apres, 0, 0, scene.l, coupe, 0, 0, scene.l, coupe, part)
        dx = round(sens * scene.l * 0.03 * (1 - part))
        for i in range(max(len(anciens), len(nouveaux))):
            vieux = anciens[i] if i < len(anciens) else None
            neuf = nouveaux[i] if i < len(nouveaux) else None
            (y0, h0), (y1, h1) = vieux or neuf, neuf or vieux
            ou, h = round(y0 + (y1 - y0) * part), round(h0 + (h1 - h0) * part)
            if vieux:
                _bloc(toile, avant, y0, h0, ou, h, scene.l, force=1 - 2.5 * part)  # l'ancien s'efface avant que le neuf arrive : pas deux textes l'un sur l'autre
            if neuf:
                _bloc(toile, apres, y1, h1, ou, h, scene.l, dx, (part - 0.3) / 0.7)
        scene.montrer()

    def fin():
        for image in images:
            image.fermer()

    jouer(vue, scene, composer, LENT, fin)


def _bgr(x):
    """Sa couleur de fond, comme Image.remplir() la veut."""
    rouge, vert, bleu = (v >> 8 for v in x.winfo_rgb(x["bg"]))
    return bleu << 16 | vert << 8 | rouge


def succeder(x, changer, duree=LENT, monte=0, boite=None):
    """Fait `changer()` : l'ancienne image de `x` s'efface dans son fond, puis la nouvelle arrive de `monte` points plus bas.

    Jamais les deux à la fois : un fondu de l'une dans l'autre superpose deux textes qui ne sont pas à la même place.
    `boite` : la partie de `x` qui change, sur l'écran."""
    scene = _scene(x, boite)
    if not scene:
        changer()
        return
    _mettre_en_page(x, scene, changer)
    images, fond = [scene.toile], _bgr(x)

    def composer(part):
        if len(images) == 1:
            images.append(scene.photographier())
            scene.toile = Image(scene.l, scene.h)
        toile, l, h = scene.toile, scene.l, scene.h
        toile.remplir(0, 0, l, h, fond)
        sortie = 0.5  # l'allure part vite : la moitié du chemin est faite au début
        if part < sortie:
            toile.poser(images[0], 0, 0, l, h, 0, 0, l, h, 1 - part / sortie)
        else:
            arrivee = (part - sortie) / (1 - sortie)
            dy = round(monte * (1 - arrivee))
            toile.poser(images[1], 0, dy, l, h - dy, 0, 0, l, h - dy, arrivee)
        scene.montrer()

    def fin():
        for image in images:
            image.fermer()

    jouer(x, scene, composer, duree, fin)


def _releve(racine):
    """Ce qui se voit : pièce -> (gauche, haut, droite, bas) dans `racine`, et la largeur de ses colonnes si elle en a."""
    x0, y0, places = racine.winfo_rootx(), racine.winfo_rooty(), {}

    def suivre(x):
        for y in x.winfo_children():
            if y.winfo_ismapped() and y.winfo_width() > 1 and not isinstance(y, tk.Toplevel) and not getattr(y, "dessous", False):
                gauche, haut = y.winfo_rootx() - x0, y.winfo_rooty() - y0
                places[y] = (gauche, haut, gauche + y.winfo_width(), haut + y.winfo_height()), getattr(y, "colonnes", None)
                suivre(y)

    suivre(racine)
    return places


def _croiser(a, b):
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def _axe(facon, voulu, long, vu, bout=0, colonnes=None, pas=0):
    """Comment remplir `voulu` points avec une image de `long` points : [(où, combien, d'où, combien)]. `vu` : début et fin de ce que la photo en montre."""
    if voulu == long and not colonnes:
        parts = [(0, long, 0, long)]
    elif colonnes:  # chacune garde sa taille, et suit la sienne
        n, large = colonnes
        parts = [(round(i * pas), min(round(pas), large), i * large, min(round(pas), large)) for i in range(n)]
    elif facon == "etirer":
        parts = [(0, voulu, 0, long)]
    elif facon in ("gauche", "centre", "droite"):
        moins, part = min(voulu, long), {"gauche": 0, "centre": 0.5, "droite": 1}[facon]
        parts = [(round((voulu - moins) * part), moins, round((long - moins) * part), moins)]
    else:  # ses deux bouts restent intacts ; le milieu est coupé, ou prolongé par sa dernière colonne de points
        bout = min(bout, voulu, long)
        a, b = voulu - bout, long - bout
        parts = [(0, min(a, b), 0, min(a, b)), (b, a - b, max(0, b - 1), 1), (a, bout, b, bout)]
    bons = []
    for ou, combien, source, longueur in parts:
        debut, fin = max(source, vu[0]), min(source + longueur, vu[1])
        if combien > 0 and fin > debut:
            zoom = combien / longueur
            bons.append((ou + round((debut - source) * zoom), round((fin - debut) * zoom), debut, fin - debut))
    return bons


class _Piece:
    """Une pièce de la fenêtre pendant que le menu se plie : ses deux places, et comment passer de l'une à l'autre."""

    def __init__(self, x, parent, places, bornes, cote=None):
        """`cote` : 0 ou 1, la seule des deux photos où elle se voit."""
        self.places, self.colonnes = zip(*places)
        self.seule = None if all(self.places) else 0 if self.places[0] else 1  # elle n'existe que d'un côté : elle s'efface
        if self.seule is not None:
            self.places = (self.places[self.seule],) * 2
        try:
            self.fond = int("".join(reversed(re.findall("..", str(x["bg"])[1:]))), 16)
        except (tk.TclError, ValueError):  # une pièce de ttk
            self.fond = None
        self.nu = isinstance(x, tk.Frame) or type(x) is tk.Canvas and bool(x.winfo_children())  # rien à elle, que ses enfants
        self.coupe = None  # la zone qui défile où elle se trouve
        if parent:
            self.coupe = parent if any(_croiser(a, b) != a for a, b in zip(self.places, parent.places)) else parent.coupe
            if self.fond == parent.fond and self.nu:
                self.fond = None
        self.vues = [_croiser(p, bornes if not self.coupe else _croiser(bornes, self.coupe.places[i])) for i, p in enumerate(self.places)]
        self.cote, vues = cote, self.vues if cote is None else [self.vues[cote]]
        self.cachee = all(v[0] >= v[2] or v[1] >= v[3] for v in vues) or cote is not None and self.seule == 1 - cote
        tailles = [(p[2] - p[0], p[3] - p[1]) for p in self.places]
        self.fixe = tailles[0] == tailles[1]
        self.entiere = next((i for i in (1, 0) if cote in (None, i) and self.vues[i] == self.places[i]), None)
        self.bout, self.facon = 0, "etirer"
        if isinstance(x, (tk.Label, tk.Button)):
            ancre = str(x["anchor"])
            self.facon = "centre" if ancre in ("center", "n", "s") else "droite" if "e" in ancre else "gauche"
        elif hasattr(x, "glisse"):
            self.facon = x.glisse  # ce qu'elle préfère : "etirer", "centrer", "gauche", ou la largeur du bout qui suit son bord droit
        elif isinstance(x, tk.Canvas) and type(x) is not tk.Canvas:
            self.facon, self.bout = "bouts", min(t[0] for t in tailles) // 3
        if isinstance(self.facon, int):
            self.facon, self.bout = "bouts", x.px(self.facon)
        self.bas = 14
        # Passée à la rangée d'avant ou d'après dans ce qui la contient : elle s'efface et revient à sa place, avec tout ce qu'elle porte, au lieu de voler par-dessus les autres.
        gauche, haut, droite, _ = (b - a - d for a, b, d in zip(*self.places, parent.ecarts if parent else (0,) * 4))
        self.ecarts = [b - a for a, b in zip(*self.places)]
        self.parent = parent
        self.saute = bool(parent) and (parent.saute or min(abs(gauche), abs(droite)) > min(t[0] for t in tailles) and abs(haut) > min(t[1] for t in tailles) / 2)
        # Les deux photos ne sont mélangées que si elles diffèrent : ça coûte dix fois plus qu'une copie.
        if isinstance(x, (tk.Label, tk.Button)):
            self.melee = tailles[0][1] != tailles[1][1]
        elif cote is not None:
            self.melee = False
        else:
            self.melee = min(tailles[0]) != min(tailles[1]) if self.facon == "centrer" else not self.fixe

    def ici(self, part):
        if self.saute:  # à sa place dans ce qui la contient, qui bouge encore
            i, (gauche, haut, _, _) = int(part > 0.5), self.parent.ici(part)
            dx, dy = gauche - self.parent.places[i][0], haut - self.parent.places[i][1]
            return tuple(a + d for a, d in zip(self.places[i], (dx, dy, dx, dy)))
        return tuple(round(a + (b - a) * part) for a, b in zip(*self.places))

    def dessiner(self, toile, photos, part):
        x, y, droite, bas = self.ici(part)
        l, h = droite - x, bas - y
        if self.saute:
            i = self.cote if self.cote is not None else self.entiere or 0
            gauche, haut, d, b = self.places[i]
            toile.poser(photos[i], x, y, l, min(h, b - haut), gauche, haut, d - gauche, min(h, b - haut), 2.5 * abs(part - 0.5) - 0.25)
            return
        if self.fond is not None and self.seule is None:
            toile.remplir(x, y, l, h, self.fond)
        if self.nu:
            return
        if self.fixe and self.seule is None and self.entiere is not None:
            ou = self.places[self.entiere]
            _g.BitBlt(toile.dc, x, y, l, h, photos[self.entiere].dc, ou[0], ou[1], 0xCC0020)
            return
        if self.seule is not None:
            force = 2 * part - 1 if self.seule else 1 - 2 * part
            calques = [(self.seule, force)]
        elif self.cote is not None:
            calques = [(self.cote, 1.0)]
        elif self.melee:
            calques = [(1, 1.0), (0, 1 - part)]
        else:  # la même image des deux côtés, parfois coupée par la zone qui défile
            calques = [(0, 1.0), (1, 1.0)] if self.fixe else [(1, 1.0)] if self.entiere == 1 else [(0, 1.0)]
        for i, force in calques:
            if force <= 0:
                continue
            (gauche, haut, d, b), vue = self.places[i], self.vues[i]
            long, large = d - gauche, b - haut
            colonnes = self.colonnes[i] if self.colonnes[0] and self.colonnes[1] and self.colonnes[0][0] == self.colonnes[1][0] else None
            pas = self.colonnes[0][1] + (self.colonnes[1][1] - self.colonnes[0][1]) * part if colonnes else 0
            facon, dx, dy, ll, hh, sx, sy, sl, sh = self.facon, 0, 0, l, h, 0, 0, long, large
            if facon == "centrer":  # un carré au milieu, qui grandit
                cote, source = min(l, h), min(long, large)
                dx, dy, ll, hh = (l - cote) // 2, (h - cote) // 2, cote, cote
                sx, sy, sl, sh, facon = (long - source) // 2, (large - source) // 2, source, source, "etirer"
            vx, vy = (vue[0] - gauche - sx, vue[2] - gauche - sx), (vue[1] - haut - sy, vue[3] - haut - sy)
            debout = facon if facon in ("etirer", "bouts") else "gauche"
            for ox, ol, px, pl in _axe(facon, ll, sl, vx, self.bout, colonnes, pas):
                for oy, oh, py, ph in _axe(debout, hh, sh, vy, self.bas):
                    toile.poser(photos[i], x + dx + ox, y + dy + oy, ol, oh, gauche + sx + px, haut + sy + py, pl, ph, force)


def _taire(page, oui):
    """Muette, la page ne se peint plus du tout."""
    if page.winfo_exists():
        _u.SendMessageW(page.winfo_id(), 11, int(not oui), None)  # WM_SETREDRAW
        if not oui:
            _u.RedrawWindow(page.winfo_id(), None, None, 0x81)


class _Rideau:
    """Une fenêtre dont le menu se plie. Chaque carte, chaque texte et chaque bouton glisse et s'allonge de sa place de départ à celle d'arrivée.

    Les refaire vraiment à chaque image prendrait dix fois trop de temps : ils sont repris de deux photos, menu réduit et menu large."""

    def __init__(self, x, page, scene, bord, autre):
        self.x, self.page, self.scene, self.bord, self.bords = x, page, scene, bord, sorted((bord, autre))
        self.cote, self.range, self.pose = self.bords.index(bord), bord, False  # la photo où `page` se voit ; où la mise en page en est ; tout est arrivé
        self.photos, self.places, self.pieces = {bord: scene.toile}, {bord: _releve(x)}, []
        scene.toile = Image(scene.l, scene.h)
        scene.toile.copier(self.photos[bord])

    def arriver(self, bord, photo=None, places=None):
        self.photos[bord], self.places[bord] = photo or self.scene.photographier(), places or _releve(self.x)
        cotes, bornes = [self.places[b] for b in self.bords], (0, 0, self.scene.l, self.scene.h)

        def suivre(x, parent, cote):
            for y in x.winfo_children():  # de celle du dessous à celle du dessus
                if any(y in places for places in cotes):
                    ici = self.cote if y is self.page else cote
                    piece = _Piece(y, parent, [places.get(y, (None, None)) for places in cotes], bornes, ici)
                    if not piece.cachee:
                        self.pieces.append(piece)
                    suivre(y, piece, ici)

        suivre(self.x, None, None)

    def composer(self, bord):
        self.bord = bord
        petit, grand = self.bords
        part, photos, toile, coupe = (bord - petit) / (grand - petit), [self.photos[b] for b in self.bords], self.scene.toile, None
        for piece in self.pieces:
            if piece.coupe is not coupe:
                coupe = piece.coupe
                toile.limiter(coupe and coupe.ici(part))
            piece.dessiner(toile, photos, part)
        toile.limiter(None)
        self.scene.montrer()

    def fermer(self):
        if not self.pose:
            _taire(self.page, False)
        self.x.rideau = None
        for bord, photo in self.photos.items():
            if len(self.photos) == 2 and bord != self.bord:
                _garder_le_pli(self.x, self.page, bord, photo, self.places[bord])  # pour le chemin inverse
            else:
                photo.fermer()


def oublier_le_pli(x):
    """Ferme la photo gardée pour le prochain plier() : elle pèse autant que la fenêtre, et garde ses couleurs."""
    if avant := getattr(x, "pli", None):
        avant[4].fermer()
        x.pli = None


def _garder_le_pli(x, page, bord, photo, places):
    oublier_le_pli(x)
    x.pli = time.monotonic(), page, bord, (x.winfo_width(), x.winfo_height()), photo, places


def _pli_prevu(x, page, bord, age=10):
    """(photo, places) de l'arrivée, si elles sont connues et encore bonnes, ou None."""
    pli = getattr(x, "pli", None)
    if not pli or pli[1:4] != (page, bord, (x.winfo_width(), x.winfo_height())) or time.monotonic() - pli[0] > age:
        return None
    return pli[4:]


def prevoir_le_pli(x, page, vers, changer, revenir):
    """Fait la mise en page d'arrivée de plier() avant le clic, sous une photo, et la défait : c'est elle qui prend du temps. Le clic n'aura plus qu'à bouger."""
    if occupe(x) or _pli_prevu(x, page, vers, 1):
        return
    scene = _scene(x)
    if not scene:
        return
    _taire(page, True)
    try:
        _mettre_en_page(x, scene, changer)
        _u.RedrawWindow(scene.cadre, None, None, 0x180)
        _garder_le_pli(x, page, vers, scene.photographier(), _releve(x))
    finally:
        revenir()
        x.update_idletasks()
        _taire(page, False)
    jouer(x, scene, lambda part: None, 0.001)  # le temps que tout se repeigne dessous


def plier(x, page, de, vers, changer):
    """Le menu à gauche de `x` passe d'une largeur à une autre, et `page` s'ajuste avec lui. `changer()` : la mise en page d'arrivée.

    Pendant ce temps, `page` est muette : elle se met en page sans se peindre, ce qui prendrait autant de temps. Elle ne le fait qu'une fois tout posé."""
    rideau, horloge = getattr(x, "rideau", None), _horloge(x)
    if rideau and len(rideau.photos) == 2 and (x, "scene") in horloge.cours and not rideau.pose:  # refait demi-tour en route : les deux places sont connues
        horloge.cours.pop((x, "scene"))
    else:
        scene = _scene(x)
        if not scene:
            changer()
            return
        rideau = x.rideau = _Rideau(x, page, scene, de, vers)
        _taire(page, True)
        if prevu := _pli_prevu(x, page, vers):  # tout est déjà connu : la mise en page attendra la fin du mouvement
            x.pli = None
            rideau.arriver(vers, *prevu)
        else:
            try:
                _mettre_en_page(x, scene, changer)
            except BaseException:
                rideau.fermer()
                raise
            rideau.range = vers
    depart = rideau.bord

    def composer(part):
        if len(rideau.photos) == 1:
            rideau.arriver(vers)
        rideau.composer(depart + (vers - depart) * part)

    def poser():
        """La vraie page se peint sous la dernière image, qui s'efface."""
        rideau.pose = True
        if rideau.range != vers:
            changer()
            x.update_idletasks()
        _taire(page, False)
        jouer(x, rideau.scene, lambda part: rideau.scene.montrer(1 - part), VITE, rideau.fermer)

    jouer(x, rideau.scene, composer, LENT, poser, garder=True, reprises=0 if len(rideau.photos) == 2 else REPRISES)


def poser_bulle(b, x, y, dx=0, dy=0, duree=LENT):
    """Montre une petite fenêtre à elle seule, qui arrive de `dx`, `dy`. Windows 11 arrondit ses coins."""
    b.vue, b.ou = 0.0, [x, y]

    def dessiner():
        b.attributes("-alpha", b.vue)
        b.geometry(f"+{round(b.ou[0] + dx * (1 - b.vue))}+{round(b.ou[1] + dy * (1 - b.vue))}")

    b.dessiner = dessiner
    b.partir = lambda: animer(b, "vue", 0.0, dessiner, duree * 0.7, b.destroy, regulier)
    dessiner()
    b.deiconify()
    b.update_idletasks()
    _dwm.DwmSetWindowAttribute(_P(int(b.frame(), 16)), 33, byref(c_int(2)), 4)
    animer(b, "vue", 1.0, dessiner, duree, allure=regulier)


def retirer_bulle(b):
    """L'inverse de poser_bulle ; `b` est détruite à la fin."""
    try:
        (getattr(b, "partir", None) or b.destroy)()
    except tk.TclError:
        pass  # déjà partie avec sa fenêtre


# ---------------------------------------------------------------- écrans empilés


class Pile:
    """Des écrans posés l'un sur l'autre dans la même zone. Aucun n'est retiré : passer de l'un à l'autre ne refait aucune mise en page.

    Ceux du dessous gardent leur taille quand la fenêtre change : ajuster() les remet à la bonne quand on a le temps."""

    LOIN = -20000

    def __init__(self, zone, gauche=0, bas=0):
        """`gauche`, `bas` : les marges ; à droite, la même qu'à gauche."""
        self.zone, self.gauche, self.bas, self.pages, self.devant = zone, gauche, bas, [], None

    def _taille(self):
        return self.zone.winfo_width() - 2 * self.gauche, self.zone.winfo_height() - self.bas

    def glisser_dessous(self, page):
        """Prépare une page sans la montrer."""
        if page not in self.pages:
            self.pages.append(page)
        page.dessous = True
        l, h = page.taille = self._taille()
        plus = getattr(page, "deborde", 0)  # plus large que les autres, elle dépasserait
        page.place(in_=self.zone, x=self.LOIN if plus else self.gauche, y=0, relwidth=0, relheight=0, width=l + plus, height=h)

    def montrer(self, page):
        if self.devant is not page:
            if self.devant:
                self.glisser_dessous(self.devant)
            if page not in self.pages:
                self.pages.append(page)
            self.devant, page.dessous = page, False
            page.place(in_=self.zone, x=self.gauche, y=0, relwidth=1, relheight=1, width=getattr(page, "deborde", 0) - 2 * self.gauche, height=-self.bas)
        tk.Misc.lift(page)
        ici = page.focus_get()
        if ici and any(str(ici).startswith(f"{x}.") for x in self.pages if x is not page):
            page.winfo_toplevel().focus_set()

    def ecarter(self):
        """La fenêtre rétrécit : une page du dessous, restée plus grande, dépasserait. Elle attend plus loin, jusqu'à ajuster()."""
        l, h = self._taille()
        for page in self.pages:
            if page is not self.devant and (page.taille[0] > l or page.taille[1] > h):
                page.place_configure(x=self.LOIN)

    def isoler(self):
        """La fenêtre disparaît : à son retour, Windows ferait redessiner aussi les pages du dessous, et on les attendrait. Elles sont retirées, jusqu'à ajuster()."""
        for page in self.pages:
            if page is not self.devant:
                page.place_forget()
                page.taille = 0, 0

    def ajuster(self):
        """Remet une page du dessous à la bonne taille. Faux : elles y sont toutes."""
        for page in self.pages:
            if page is not self.devant and page.taille != self._taille():
                self.glisser_dessous(page)
                return True
        return False


def sauter_les_dessous(racine, piles):
    """La touche Tab ne s'arrête pas dans un écran recouvert."""
    racine.tk.call("auto_load", "tk_focusNext")
    racine.tk.createcommand("vigie_dessous", lambda w: any(f"{w}.".startswith(f"{x}.") for pile in piles for x in pile.pages if x is not pile.devant))
    racine.tk.eval("rename ::tk::FocusOK ::tk::FocusOKAvant; proc ::tk::FocusOK w {expr {![vigie_dessous $w] && [::tk::FocusOKAvant $w]}}")
