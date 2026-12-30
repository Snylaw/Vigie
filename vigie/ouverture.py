"""L'ouverture de Vigie, au milieu de l'écran : des bulles de peinture se rejoignent en un carré, qui ouvre les yeux, fait un clin d'œil, et ses yeux deviennent le V du logo. Il rejoint ensuite sa place dans la fenêtre qui s'ouvre.

Il a son propre fil. La fenêtre se prépare pendant qu'il regarde sans bouger : elle ne fait sauter aucune image. Les formes sont celles de ressources/logo.svg, sur 256 points.
"""

import ctypes
import math
import threading
import time
from ctypes import byref, c_float, c_int, c_uint, c_void_p, wintypes

import lisse  # démarre GDI+
import mouvement
from mouvement import adoucir, entre, regulier

_g = ctypes.PyDLL("gdiplus")  # sans rendre la main à chaque trait : la fenêtre qui se prépare la garderait trop longtemps
_u, _dwm = mouvement._u, mouvement._dwm  # les mêmes : leurs fonctions connaissent déjà la taille de ce qu'on leur donne
_F, _P, _I, _U = c_float, c_void_p, c_int, c_uint
for _nom, *_arguments in (
    ("GdipCreateBitmapFromScan0", _I, _I, _I, _I, _P, _P),
    ("GdipGetImageGraphicsContext", _P, _P),
    ("GdipSetSmoothingMode", _P, _I),
    ("GdipSetPixelOffsetMode", _P, _I),
    ("GdipGraphicsClear", _P, _U),
    ("GdipResetWorldTransform", _P),
    ("GdipTranslateWorldTransform", _P, _F, _F, _I),
    ("GdipScaleWorldTransform", _P, _F, _F, _I),
    ("GdipCreateSolidFill", _U, _P),
    ("GdipCreateLineBrush", _P, _P, _U, _U, _I, _P),
    ("GdipSetLinePresetBlend", _P, _P, _P, _I),
    ("GdipFillPolygon", _P, _P, _P, _I, _I),
    ("GdipDeleteBrush", _P), ("GdipDeleteGraphics", _P), ("GdipDisposeImage", _P),
):
    getattr(_g, _nom).argtypes = _arguments
_vite = ctypes.PyDLL("user32")  # pour la même raison : à chaque image, une seule attente, celle de l'écran
_vite.UpdateLayeredWindow.argtypes = _u.UpdateLayeredWindow.argtypes
_vite.PeekMessageW.argtypes = _P, _P, _U, _U, _U
_vite.DispatchMessageW.argtypes = (_P,)
_noyau, _minuteur = ctypes.WinDLL("kernel32"), ctypes.WinDLL("winmm")
_noyau.GetCurrentThread.restype = _P
_noyau.SetThreadPriority.argtypes = _P, _I

COTE = 250  # du carré, en points à 100 %
MARGE = 0.16  # autour de lui, pour son ombre
PEINTURE_S = 0, 0.8  # quand chaque geste commence et finit
OMBRE_S = 0.67, 0.88
YEUX_S = 0.74, 0.98
CLIN_S = 1.33, 1.43, 1.55, 1.71  # l'œil se ferme, le reste, se rouvre
GAUCHE_S, DROITE_S = (1.78, 2.2), (2.1, 2.52)  # une barre du V, puis l'autre
POSE_S, DEPART_S = 2.62, 0.5  # le logo est dessiné ; il rejoint sa place
ATTENTE_S = 20  # au-delà, la fenêtre ne viendra plus
ROND = 9  # rayon des coins du V

BLEUS = ((0.0, 0x4CC8F4), (0.5, 0x1B80E4), (1.0, 0x0B46B4))
GAUCHE = (54, 66), (98, 66), (148, 188), (110, 188)
DROITE = (158, 66), (202, 66), (146, 188), (108, 188)


def _entre_deux(t, debut, fin):
    return min(1.0, max(0.0, (t - debut) / (fin - debut)))


def _arrondir(points, rayon, pas=6):
    """Le contour, pour GDI+, de cette forme (tournant dans le sens de l'horloge), élargie de `rayon`, aux coins ronds."""
    contour, n = [], len(points)
    normales = []
    for (x0, y0), (x1, y1) in zip(points, (*points[1:], points[0])):
        d = math.hypot(x1 - x0, y1 - y0) or 1.0
        normales.append(math.atan2(-(x1 - x0) / d, (y1 - y0) / d))
    for i, (x, y) in enumerate(points):
        debut = normales[i - 1]
        tour = (normales[i] - debut) % math.tau
        contour += [(x + rayon * math.cos(debut + tour * k / pas), y + rayon * math.sin(debut + tour * k / pas)) for k in range(pas + 1)]
    return (_F * (2 * len(contour)))(*(v for p in contour for v in p))


def _carre(marge, rayon, bas=0):
    a, b = marge + rayon, 256 - marge - rayon
    return _arrondir(((a, a + bas), (b, a + bas), (b, b + bas), (a, b + bas)), rayon, 14)


CARRE = _carre(8, 56)
OMBRE = [_carre(8 - 4 * k, 56 + 4 * k, 7) for k in range(8)]  # des carrés de plus en plus grands, à peine visibles
YEUX = 94, 162  # leur milieu ; celui de droite fait le clin d'œil
OEIL_Y, OEIL_L, OEIL_H, OEIL_ROND = 124, 15, 31, 14  # demi-largeur, demi-hauteur, rayon des coins


# Les bulles de peinture, autour du milieu : (x, y, rayon) en arrivant, puis une fois le carré formé, dont quatre font les coins ; quand elles gonflent.
BULLES = (
    ((-40, -66, 36), (-64, -64, 56), 0.0),
    ((70, -34, 46), (64, -64, 56), 0.1),
    ((34, 74, 38), (64, 64, 56), 0.05),
    ((-72, 42, 30), (-64, 64, 56), 0.16),
    ((0, 0, 30), (0, 0, 70), 0.08),
    ((122, -104, 13), (64, -64, 20), 0.2),
    ((-128, -34, 9), (-64, -64, 20), 0.24),
    ((112, 98, 11), (64, 64, 20), 0.17),
    ((-52, 126, 14), (-64, 64, 20), 0.26),
)
LIENS = (0, 1), (1, 2), (2, 3), (3, 0), (4, 0), (4, 1), (4, 2), (4, 3), (5, 1), (6, 0), (7, 2), (8, 3)  # celles qui se collent entre elles
PORTEE = 34  # à cette distance l'une de l'autre, un filet commence à les relier
RONDE = [(math.cos(math.tau * k / 48), math.sin(math.tau * k / 48)) for k in range(48)]


def _filet(a, b, serre):
    """La peinture tendue entre deux bulles. `serre` : de 0, un filet creusé, à 1, aussi large qu'elles : ses bords sont alors droits."""
    (x1, y1, r1), (x2, y2, r2) = a, b
    d = math.hypot(x2 - x1, y2 - y1)
    jeu = r1 + r2 + PORTEE * (1 + 3 * serre) - d
    if min(r1, r2) < 1 or d <= abs(r1 - r2) or jeu <= 0:
        return ()
    v = min(1.0, jeu / PORTEE) * entre(0.45, 1, serre)
    u1 = u2 = 0.0
    if d < r1 + r2:  # elles se touchent : le filet part d'où elles se croisent
        u1 = math.acos((r1 * r1 + d * d - r2 * r2) / (2 * r1 * d))
        u2 = math.acos((r2 * r2 + d * d - r1 * r1) / (2 * r2 * d))
    axe, large = math.atan2(y2 - y1, x2 - x1), math.acos((r1 - r2) / d)
    a1, a2 = u1 + (large - u1) * v, math.pi - u2 - (math.pi - u2 - large) * v
    # Jusqu'où il suit chaque bulle avant de la quitter, sans que ses deux bords se croisent.
    long = 0.36 * math.dist((r1 * math.cos(a1), r1 * math.sin(a1)), (d + r2 * math.cos(a2), r2 * math.sin(a2)))
    t1, t2 = (min(long, 0.8 * r * math.tan(x)) if x < 1.5 else long for r, x in ((r1, a1), (r2, math.pi - a2)))
    cotes = []
    for sens in (-1, 1):
        c1, s1, c2, s2 = math.cos(axe + sens * a1), math.sin(axe + sens * a1), math.cos(axe + sens * a2), math.sin(axe + sens * a2)
        px, py, qx, qy = x1 + r1 * c1, y1 + r1 * s1, x2 + r2 * c2, y2 + r2 * s2
        ax, ay, bx, by = px + sens * t1 * s1, py - sens * t1 * c1, qx - sens * t2 * s2, qy + sens * t2 * c2
        cotes.append([(m**3 * px + 3 * m * m * k * ax + 3 * m * k * k * bx + k**3 * qx, m**3 * py + 3 * m * m * k * ay + 3 * m * k * k * by + k**3 * qy) for k in (0, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1) for m in (1 - k,)])
    return cotes[0] + cotes[1][::-1]


def peinture(part):
    """Les bulles arrivent une à une, se collent, et se tendent jusqu'aux bords du carré. Renvoie leur contour, de rien (0) au carré (1)."""
    vers, serre = regulier(_entre_deux(part, 0.3, 0.9)), regulier(_entre_deux(part, 0.42, 0.98))
    boules = []
    for depart, arrivee, quand in BULLES:
        x, y, r = entre(depart, arrivee, vers)
        gonfle = _entre_deux(part, quand, quand + 0.34) - 1
        boules.append((128 + x, 128 + y, r * (1 + 2.4 * gonfle**3 + 1.4 * gonfle**2)))  # un peu trop, puis juste
    formes = [[(x + r * c, y + r * s) for c, s in RONDE] for x, y, r in boules if r > 0]
    formes += [f for f in (_filet(boules[i], boules[j], serre) for i, j in LIENS) if f]
    points, ancre = [], formes[0][0]
    for forme in formes:  # d'un seul trait : l'aller et le retour de l'une à l'autre ne se voient pas
        points += [*forme, forme[0], ancre]
    return (_F * (2 * len(points)))(*(v for p in points for v in p))


def oeil(x, ouvert, sourire=0):
    """Un œil, de fermé (0) à grand ouvert (1). `sourire` : ce qui le courbe en arc, de 0 à 1."""
    l, h = entre(21, OEIL_L, ouvert), entre(6, OEIL_H, ouvert)
    r = min(OEIL_ROND, h)
    quart = [(r * math.sin(math.tau * k / 32), r * math.cos(math.tau * k / 32)) for k in range(9)]  # du haut vers la droite
    bord = [((l - r) * (k / 4 - 1), h) for k in range(8)] + [(l - r + a, h - r + b) for a, b in quart]
    tour = [(a, -b) for a, b in bord] + [(a, b) for a, b in reversed(bord)]
    tour += [(-a, b) for a, b in bord[8:]] + [(-a, -b) for a, b in reversed(bord[8:])]
    arc = 13 * sourire
    return (_F * (2 * len(tour)))(*(v for a, b in tour for v in (x + a, OEIL_Y + b - arc * (1 - (a / l) ** 2))))


def moitie(x, points, part, descend):
    """L'œil ouvert en `x`, qui devient cette moitié du V, comme d'un trait de plume : elle `descend` vers la pointe, ou en remonte."""
    haut, bas = (regulier(_entre_deux(part, *quand)) for quand in (((0, 0.6), (0.25, 1)) if descend else ((0.25, 1), (0, 0.6))))
    l, h = OEIL_L - OEIL_ROND, OEIL_H - OEIL_ROND
    depart = (x - l, OEIL_Y - h), (x + l, OEIL_Y - h), (x + l, OEIL_Y + h), (x - l, OEIL_Y + h)
    return _arrondir([entre(a, b, p) for a, b, p in zip(depart, points, (haut, haut, bas, bas))], entre(OEIL_ROND, ROND, part))


class Dessin:
    """Une image où le logo se dessine à la taille voulue. `couleur` : son fond, transparent sinon. `ombree` : avec son ombre."""

    def __init__(self, cote, couleur=0, ombree=True):
        self.cote, self.couleur, self.ombree, self.image = cote, couleur, ombree, mouvement.Image(cote, cote)
        self._bitmap, self._graphe = _P(), _P()
        _g.GdipCreateBitmapFromScan0(cote, cote, 4 * cote, 0xE200B, self.image.bits, byref(self._bitmap))
        _g.GdipGetImageGraphicsContext(self._bitmap, byref(self._graphe))
        _g.GdipSetSmoothingMode(self._graphe, 4)
        _g.GdipSetPixelOffsetMode(self._graphe, 4)
        self._fond = None  # le carré et son ombre, une fois grands : les redessiner à chaque image prendrait trop de temps

    def _remplir(self, forme, pinceau):
        _g.GdipFillPolygon(self._graphe, pinceau, forme, len(forme) // 2, 1)  # 1 : plein aussi là où la forme se recouvre
        _g.GdipDeleteBrush(pinceau)

    def _uni(self, forme, couleur, force):
        pinceau = _P()
        _g.GdipCreateSolidFill(round(255 * force) << 24 | couleur, byref(pinceau))
        self._remplir(forme, pinceau)

    def _degrade(self, forme, de, vers, couleurs):
        """`couleurs` : (où, de 0 à 1 ; couleur ; force)."""
        pinceau, n = _P(), len(couleurs)
        teintes = [round(255 * force) << 24 | couleur for _, couleur, force in couleurs]
        _g.GdipCreateLineBrush((_F * 2)(*de), (_F * 2)(*vers), teintes[0], teintes[-1], 3, byref(pinceau))
        if n > 2:
            _g.GdipSetLinePresetBlend(pinceau, (_U * n)(*teintes), (_F * n)(*(ou for ou, *_ in couleurs)), n)
        self._remplir(forme, pinceau)

    def dessiner(self, t, taille):
        """Le logo à `t` secondes de son arrivée ; `taille` : celle de l'image, ombre comprise, qui part du coin en haut à gauche."""
        part, ombre = _entre_deux(t, *PEINTURE_S), _entre_deux(t, *OMBRE_S)
        fond = self._fond if ombre == 1 and taille == self.cote else None
        if fond:
            ctypes.memmove(self.image.bits, fond, len(fond))
        else:
            _g.GdipGraphicsClear(self._graphe, self.couleur)
        if not part:
            return
        zoom = taille / (256 * (1 + 2 * MARGE))
        _g.GdipResetWorldTransform(self._graphe)
        _g.GdipTranslateWorldTransform(self._graphe, taille / 2, taille / 2, 0)
        _g.GdipScaleWorldTransform(self._graphe, zoom, zoom, 0)
        _g.GdipTranslateWorldTransform(self._graphe, -128, -128, 0)
        if not fond:
            if ombre and self.ombree:
                for x in OMBRE:
                    self._uni(x, 0, 0.028 * ombre)
            self._degrade(CARRE if part == 1 else peinture(part), (32, 8), (224, 248), [(ou, couleur, 1) for ou, couleur in BLEUS])
            if ombre == 1 and taille == self.cote:
                self._fond = ctypes.string_at(self.image.bits, 4 * taille * taille)
        ouverts = adoucir(_entre_deux(t, *YEUX_S))
        if not ouverts:
            return
        ferme, reste, rouvre, fin = CLIN_S
        clin = regulier(_entre_deux(t, ferme, reste)) - regulier(_entre_deux(t, rouvre, fin))
        v, w = _entre_deux(t, *GAUCHE_S), _entre_deux(t, *DROITE_S)
        gauche = moitie(YEUX[0], GAUCHE, v, True) if v else oeil(YEUX[0], ouverts * (1 - 0.12 * clin))
        droite = moitie(YEUX[1], DROITE, w, False) if w else oeil(YEUX[1], ouverts * (1 - clin), clin**4)
        vu = min(1.0, 3 * ouverts)
        self._uni(gauche, 0xFFFFFF, vu * entre(1, 0.45, v))
        self._degrade(droite, (0, 50), (0, 200), [(0.0, 0xFFFFFF, vu), (1.0, 0xFFFFFF, vu * entre(1, 0.62, w))])

    def fermer(self):
        _g.GdipDeleteGraphics(self._graphe)
        _g.GdipDisposeImage(self._bitmap)
        self.image.fermer()


class Ouverture(threading.Thread):
    """`calme` : il ne bouge plus, la fenêtre peut se préparer ; il attend `prete` pour continuer.
    `posee` : le logo est dessiné, la fenêtre peut s'ouvrir ; partir() l'y envoie. `arrivee` : il est à sa place, et s'efface."""

    def __init__(self, echelle, zone=None):
        """`zone` : (gauche, haut, droite, bas) de l'écran où il se montre ; le principal sinon."""
        super().__init__(daemon=True)
        self.zone = zone
        self.taille = round(COTE * echelle * (1 + 2 * MARGE))
        self.calme, self.prete, self.posee, self.depart, self.arrivee = (threading.Event() for _ in range(5))
        self.cible = None

    def partir(self, cible=None):
        """`cible` : (x, y, côté) du logo de la fenêtre, sur l'écran ; None : il s'efface sur place."""
        self.cible = cible
        self.depart.set()

    def run(self):
        _minuteur.timeBeginPeriod(1)  # sinon Windows arrondit à 15 ms, deux ou trois images, l'attente de ce fil quand un autre travaille
        _noyau.SetThreadPriority(_noyau.GetCurrentThread(), 2)
        try:
            self._montrer()
        finally:  # la fenêtre s'ouvre, quoi qu'il arrive ici
            _minuteur.timeEndPeriod(1)
            self.calme.set()
            self.posee.set()
            self.arrivee.set()

    def _montrer(self):
        fenetre = _u.CreateWindowExW(0x80000 | 0x8000000 | 0x80 | 0x20 | 0x8, "Static", "", 0x80000000, 0, 0, 0, 0, None, None, None, None)
        dessin = Dessin(self.taille)
        try:
            gauche, haut, droite, bas = self.zone or (0, 0, _u.GetSystemMetrics(0), _u.GetSystemMetrics(1))
            x, y = (gauche + droite - self.taille) / 2, (haut + bas - self.taille) / 2
            debut, montree = time.perf_counter(), False
            limite = debut + ATTENTE_S
            while (t := time.perf_counter() - debut) < POSE_S:
                if t > YEUX_S[1]:
                    self.calme.set()
                if t > CLIN_S[0] and not self.prete.is_set() and time.perf_counter() < limite:
                    debut += t - CLIN_S[0]
                    t = CLIN_S[0]
                dessin.dessiner(t, self.taille)
                self._poser(fenetre, dessin, x, y, self.taille)
                if not montree:
                    _u.ShowWindow(fenetre, 8)  # sans prendre le clavier
                    montree = True
            dessin.dessiner(POSE_S, self.taille)
            self._poser(fenetre, dessin, x, y, self.taille)
            self.posee.set()
            fin = time.perf_counter() + ATTENTE_S
            while not self.depart.wait(0.01) and time.perf_counter() < fin:
                self._ecouter()
            debut = time.perf_counter()
            while (t := (time.perf_counter() - debut) / DEPART_S) < 1:
                part = regulier(t)
                if t > 0.8:
                    self.arrivee.set()
                if self.cible:
                    vers_x, vers_y, cote = self.cible
                    arrivee = cote * (1 + 2 * MARGE) * 256 / 240  # le carré a une petite marge dans son image
                    taille = max(8, round(entre(self.taille, arrivee, part)))
                    cx = entre(x + self.taille / 2, vers_x + cote / 2, part)
                    cy = entre(y + self.taille / 2, vers_y + cote / 2, part)
                    dessin.dessiner(POSE_S, taille)
                    self._poser(fenetre, dessin, cx - taille / 2, cy - taille / 2, taille, 1 - _entre_deux(t, 0.85, 1))
                else:
                    self._poser(fenetre, dessin, x, y, self.taille, 1 - part)
        finally:
            _u.DestroyWindow(fenetre)
            dessin.fermer()

    def _poser(self, fenetre, dessin, x, y, taille, force=1.0):
        ou, grand, source, mode = wintypes.POINT(round(x), round(y)), wintypes.SIZE(taille, taille), wintypes.POINT(0, 0), wintypes.DWORD(round(255 * force) << 16 | 1 << 24)
        _vite.UpdateLayeredWindow(fenetre, None, byref(ou), byref(grand), dessin.image.dc, byref(source), 0, byref(mode), 2)
        self._ecouter()
        _dwm.DwmFlush()  # attend l'image suivante de l'écran

    def _ecouter(self):
        """Une fenêtre qui n'écoute pas Windows bloquerait les autres programmes."""
        message = wintypes.MSG()
        while _vite.PeekMessageW(byref(message), None, 0, 0, 1):
            _vite.DispatchMessageW(byref(message))
