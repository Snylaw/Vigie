"""Formes aux bords lisses, dessinées par GDI+ : tkinter seul ne sait faire que des bords en escalier.

GDI+ est fourni avec Windows. Une Planche est une petite image en mémoire, remise à tkinter une fois finie.
"""

import ctypes
import os
import tkinter as tk
from ctypes import POINTER, byref, c_float, c_int, c_uint, c_void_p

_g = ctypes.WinDLL("gdiplus")
_F, _P, _I, _U = c_float, c_void_p, c_int, c_uint
for _nom, *_arguments in (
    ("GdiplusStartup", _P, _P, _P),
    ("GdipCreateBitmapFromScan0", _I, _I, _I, _I, _P, POINTER(_P)),
    ("GdipGetImageGraphicsContext", _P, POINTER(_P)),
    ("GdipSetSmoothingMode", _P, _I),
    ("GdipSetPixelOffsetMode", _P, _I),
    ("GdipGraphicsClear", _P, _U),
    ("GdipCreatePen1", _U, _F, _I, POINTER(_P)),
    ("GdipSetPenLineCap197819", _P, _I, _I, _I),
    ("GdipDrawLine", _P, _P, _F, _F, _F, _F),
    ("GdipSetPenLineJoin", _P, _I),
    ("GdipDrawLines", _P, _P, _P, _I),
    ("GdipFillPolygon", _P, _P, _P, _I, _I),
    ("GdipDrawEllipse", _P, _P, _F, _F, _F, _F),
    ("GdipCreateSolidFill", _U, POINTER(_P)),
    ("GdipFillEllipse", _P, _P, _F, _F, _F, _F),
    ("GdipCreatePath", _I, POINTER(_P)),
    ("GdipAddPathEllipse", _P, _F, _F, _F, _F),
    ("GdipAddPathArc", _P, _F, _F, _F, _F, _F, _F),
    ("GdipClosePathFigure", _P),
    ("GdipFillPath", _P, _P, _P),
    ("GdipDrawPath", _P, _P, _P),
    ("GdipSetPenDashArray", _P, _P, _I),
    ("GdipCreatePathGradientFromPath", _P, POINTER(_P)),
    ("GdipSetPathGradientCenterColor", _P, _U),
    ("GdipSetPathGradientSurroundColorsWithCount", _P, _P, _P),
    ("GdipDeletePath", _P), ("GdipDeletePen", _P), ("GdipDeleteBrush", _P), ("GdipDeleteGraphics", _P), ("GdipDisposeImage", _P),
):
    getattr(_g, _nom).argtypes = _arguments

_jeton = _P()
_g.GdiplusStartup(byref(_jeton), (_U * 6)(1), None)


def _argb(couleur, force=1.0):
    """Rouge et bleu sont échangés : GDI+ les range à l'envers de tkinter, le dessin sort ainsi dans le bon ordre."""
    return round(255 * force) << 24 | int(couleur[5:7] + couleur[3:5] + couleur[1:3], 16)


def en_image(ppm, largeur, hauteur, photo=None):
    """L'image tkinter de ce PPM. Par `put` : avec `data=`, Tk en garderait une copie de plus, et mettrait plus longtemps."""
    if not photo or (photo.width(), photo.height()) != (largeur, hauteur):
        photo = tk.PhotoImage(width=largeur, height=hauteur)
    photo.tk.call(photo.name, "put", ppm, "-format", "ppm")
    return photo


class Planche:
    """`largeur` est arrondie au multiple de 4 supérieur, comme GDI+ le demande."""

    def __init__(self, largeur, hauteur, fond):
        self.largeur, self.hauteur = -(-largeur // 4) * 4, hauteur
        # L'image PPM que tkinter relit telle quelle : un en-tête (calé sur 4 octets pour GDI+), puis les points.
        entete = b"P6 %d %d 255\n" % (self.largeur, hauteur)
        entete = entete.replace(b" ", b" " * (1 + -len(entete) % 4), 1)
        self.entete = len(entete)
        self.octets = (ctypes.c_char * (len(entete) + self.largeur * hauteur * 3)).from_buffer(bytearray(entete) + bytearray(self.largeur * hauteur * 3))
        self._image, self._g = _P(), _P()
        _g.GdipCreateBitmapFromScan0(self.largeur, hauteur, self.largeur * 3, 0x21808, ctypes.addressof(self.octets) + len(entete), byref(self._image))
        _g.GdipGetImageGraphicsContext(self._image, byref(self._g))
        _g.GdipSetSmoothingMode(self._g, 4)
        _g.GdipSetPixelOffsetMode(self._g, 4)
        self.effacer(fond)

    def copier(self, points, cote, x, y):
        """Y remet un morceau d'une planche de `cote` points de large, à partir de (x, y). `points` : les siens, sans l'en-tête."""
        large, points = 3 * self.largeur, memoryview(points)
        morceau = b"".join(points[(d := 3 * (cote * rang + x)) : d + large] for rang in range(y, y + self.hauteur))
        ctypes.memmove(ctypes.addressof(self.octets) + self.entete, morceau, len(morceau))

    def effacer(self, fond):
        _g.GdipGraphicsClear(self._g, _argb(fond))

    def traits(self, lignes, epaisseur):
        """`lignes` : (x0, y0, x1, y1, couleur, force de 0 à 1), aux bouts ronds."""
        for x0, y0, x1, y1, couleur, force in lignes:
            crayon = _P()
            _g.GdipCreatePen1(_argb(couleur, force), epaisseur, 2, byref(crayon))
            _g.GdipSetPenLineCap197819(crayon, 2, 2, 0)
            _g.GdipDrawLine(self._g, crayon, x0, y0, x1, y1)
            _g.GdipDeletePen(crayon)

    def polygone(self, points, couleur):
        pinceau = _P()
        _g.GdipCreateSolidFill(_argb(couleur), byref(pinceau))
        _g.GdipFillPolygon(self._g, pinceau, (_F * (2 * len(points)))(*(v for p in points for v in p)), len(points), 0)
        _g.GdipDeleteBrush(pinceau)

    def courbe(self, points, couleur, epaisseur, aire=None, sol=None):
        """`points` : (x, y) de gauche à droite ; `aire` : couleur de ce qui la sépare du `sol`, le bas de l'image par défaut."""
        n = len(points)
        crayon, pinceau = _P(), _P()
        if aire:
            sol = self.hauteur if sol is None else sol
            contour = [(points[0][0], sol), *points, (points[-1][0], sol)]
            _g.GdipCreateSolidFill(_argb(aire), byref(pinceau))
            _g.GdipFillPolygon(self._g, pinceau, (_F * (2 * n + 4))(*(v for p in contour for v in p)), n + 2, 0)
            _g.GdipDeleteBrush(pinceau)
        _g.GdipCreatePen1(_argb(couleur), epaisseur, 2, byref(crayon))
        _g.GdipSetPenLineJoin(crayon, 2)
        _g.GdipDrawLines(self._g, crayon, (_F * (2 * n))(*(v for p in points for v in p)), n)
        _g.GdipDeletePen(crayon)

    def cercle(self, x, y, r, couleur, epaisseur=1.0):
        crayon = _P()
        _g.GdipCreatePen1(_argb(couleur), epaisseur, 2, byref(crayon))
        _g.GdipDrawEllipse(self._g, crayon, x - r, y - r, 2 * r, 2 * r)
        _g.GdipDeletePen(crayon)

    def disque(self, x, y, r, couleur, bord=None):
        """Un `bord` d'une autre couleur donne un dégradé depuis le centre."""
        pinceau, chemin = _P(), _P()
        if bord:
            _g.GdipCreatePath(0, byref(chemin))
            _g.GdipAddPathEllipse(chemin, x - r, y - r, 2 * r, 2 * r)
            _g.GdipCreatePathGradientFromPath(chemin, byref(pinceau))
            _g.GdipSetPathGradientCenterColor(pinceau, _argb(couleur))
            _g.GdipSetPathGradientSurroundColorsWithCount(pinceau, (_U * 1)(_argb(bord)), (_I * 1)(1))
            _g.GdipDeletePath(chemin)
        else:
            _g.GdipCreateSolidFill(_argb(couleur), byref(pinceau))
        _g.GdipFillEllipse(self._g, pinceau, x - r, y - r, 2 * r, 2 * r)
        _g.GdipDeleteBrush(pinceau)

    def _arrondi(self, x, y, l, h, r):
        chemin, d = _P(), 2 * r
        _g.GdipCreatePath(0, byref(chemin))
        for ax, ay, angle in ((x, y, 180), (x + l - d, y, 270), (x + l - d, y + h - d, 0), (x, y + h - d, 90)):
            _g.GdipAddPathArc(chemin, ax, ay, d, d, angle, 90)
        _g.GdipClosePathFigure(chemin)
        return chemin

    def contour(self, x, y, l, h, r, couleur, epaisseur=1.0, tirets=0):
        """Le bord seul, à l'intérieur de ce rectangle ; `tirets` : longueur de chaque trait et de chaque vide."""
        crayon, e = _P(), epaisseur
        chemin = self._arrondi(x + e / 2, y + e / 2, l - e, h - e, r - e / 2)
        _g.GdipCreatePen1(_argb(couleur), e, 2, byref(crayon))
        if tirets:
            _g.GdipSetPenDashArray(crayon, (_F * 2)(tirets / e, tirets / e), 2)
        _g.GdipDrawPath(self._g, crayon, chemin)
        _g.GdipDeletePen(crayon)
        _g.GdipDeletePath(chemin)

    def rectangle(self, x, y, l, h, r, couleur):
        chemin, pinceau = self._arrondi(x, y, l, h, r), _P()
        _g.GdipCreateSolidFill(_argb(couleur), byref(pinceau))
        _g.GdipFillPath(self._g, pinceau, chemin)
        _g.GdipDeleteBrush(pinceau)
        _g.GdipDeletePath(chemin)

    def grainer(self, fond, force=2):
        """Un grain très fin : sans lui, un dégradé doux se voit par bandes. La couleur `fond` n'en prend pas, pour se fondre dans la page."""
        points, unis = self.octets.raw[self.entete :], {int(fond[i : i + 2], 16) for i in (1, 3, 5)}
        clair, fonce = (bytes(v if v in unis else min(255, max(0, v + ecart)) for v in range(256)) for ecart in (force, -force))
        hasard, masque = os.urandom(self.largeur * self.hauteur).translate(bytes(128) + b"\xff" * 128), bytearray(len(points))
        for canal in range(3):
            masque[canal::3] = hasard
        a, b, m = (int.from_bytes(x, "little") for x in (points.translate(clair), points.translate(fonce), masque))
        ctypes.memmove(ctypes.addressof(self.octets) + self.entete, (b ^ (a ^ b) & m).to_bytes(len(points), "little"), len(points))

    def vers(self, photo=None):
        """Remet le dessin dans une image tkinter, nouvelle, ou déjà affichée si elle a la même taille."""
        return en_image(self.octets.raw, self.largeur, self.hauteur, photo)

    def fermer(self):
        if self._g:
            _g.GdipDeleteGraphics(self._g)
            _g.GdipDisposeImage(self._image)
            self._g = self._image = None

    __del__ = fermer
