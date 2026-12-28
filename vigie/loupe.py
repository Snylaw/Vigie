"""Le cercle de l'écran Connexion pendant que la souris le parcourt.

Rendre une image de cette taille à tkinter prend plus de temps que n'en laisse un écran à 165 Hz. Tant que des traits bougent,
l'anneau est donc dessiné sur un voile posé juste au-dessus : les clics passent au travers, et les textes du centre se voient dessous.
"""

import ctypes
from ctypes import byref, c_float, c_int, c_uint, c_void_p, wintypes

import lisse  # démarre GDI+
import mouvement

_g = ctypes.PyDLL("gdiplus")  # sans rendre la main à chaque trait : il y en a jusqu'à 180 par image
_F, _P, _I, _U = c_float, c_void_p, c_int, c_uint
for _nom in ("GdipCreateBitmapFromScan0", "GdipGetImageGraphicsContext", "GdipSetSmoothingMode", "GdipSetPixelOffsetMode", "GdipGraphicsClear", "GdipCreatePen1", "GdipSetPenLineCap197819", "GdipDrawLine", "GdipCreateSolidFill", "GdipFillEllipse", "GdipCreatePath", "GdipAddPathEllipse", "GdipFillPath", "GdipFillPolygon", "GdipDeletePath", "GdipDeletePen", "GdipDeleteBrush", "GdipDeleteGraphics", "GdipDisposeImage"):
    getattr(_g, _nom).argtypes = getattr(lisse._g, _nom).argtypes
_g.GdipCreateTexture.argtypes = _P, _I, _P


def _argb(couleur, force=1.0):
    return round(255 * force) << 24 | int(couleur[1:], 16)


class Loupe:
    """Un anneau au milieu de `toile`, de `cote` points de côté."""

    def __init__(self, toile, cote, points, dedans, dehors):
        """`points` : son fond sans aucun trait, trois octets par point ; `dedans`, `dehors` : les rayons de l'anneau."""
        self.toile, self.cote, self.visible, self.bords = toile, cote, False, ()
        self.image, self._bitmap, self._graphe = mouvement.Image(cote, cote), _P(), _P()
        _g.GdipCreateBitmapFromScan0(cote, cote, 4 * cote, 0xE200B, self.image.bits, byref(self._bitmap))
        _g.GdipGetImageGraphicsContext(self._bitmap, byref(self._graphe))
        _g.GdipSetSmoothingMode(self._graphe, 4)
        _g.GdipSetPixelOffsetMode(self._graphe, 4)
        self._decouper(points, dedans, dehors)
        self.voile = mouvement._u.CreateWindowExW(0x80000 | 0x20 | 0x8000000 | 0x80, "Static", "", 0x80000000, 0, 0, 0, 0, mouvement._u.GetParent(toile.winfo_toplevel().winfo_id()), None, None, None)

    def _decouper(self, points, dedans, dehors):
        """Garde l'anneau ; le reste est transparent."""
        plein = bytearray(b"\xff" * (4 * self.cote * self.cote))
        for ici, la in ((0, 2), (1, 1), (2, 0)):
            plein[ici::4] = points[la::3]
        self._plein = (ctypes.c_char * len(plein)).from_buffer(plein)  # à garder tant que la texture sert
        self._source, self._texture, chemin, milieu = _P(), _P(), _P(), self.cote / 2
        _g.GdipCreateBitmapFromScan0(self.cote, self.cote, 4 * self.cote, 0xE200B, ctypes.addressof(self._plein), byref(self._source))
        _g.GdipCreateTexture(self._source, 0, byref(self._texture))
        _g.GdipCreatePath(0, byref(chemin))
        for r in (dedans, dehors):
            _g.GdipAddPathEllipse(chemin, milieu - r, milieu - r, 2 * r, 2 * r)
        _g.GdipGraphicsClear(self._graphe, 0)
        _g.GdipSetPixelOffsetMode(self._graphe, 3)  # sinon la texture glisse d'un demi-point, et devient floue
        _g.GdipFillPath(self._graphe, self._texture, chemin)
        _g.GdipSetPixelOffsetMode(self._graphe, 4)
        _g.GdipDeletePath(chemin)
        self.fond = ctypes.string_at(self.image.bits, len(plein))

    def _crayon(self, couleur, force, epaisseur):
        crayon = _P()
        _g.GdipCreatePen1(_argb(couleur, force), epaisseur, 2, byref(crayon))
        _g.GdipSetPenLineCap197819(crayon, 2, 2, 0)
        return crayon

    def _tracer(self, x0, y0, x1, y1, couleur, force, epaisseur):
        crayon = self._crayon(couleur, force, epaisseur)
        _g.GdipDrawLine(self._graphe, crayon, x0, y0, x1, y1)
        _g.GdipDeletePen(crayon)

    def garder(self, traits, bords):
        """`traits` : ceux de tout le cercle au repos, comme pour dessiner() ; `bords` : pour chacun, (x, y) en dedans puis en dehors, à mi-chemin du trait d'avant."""
        ctypes.memmove(self.image.bits, self.fond, len(self.fond))
        for trait in traits:
            self._tracer(*trait)
        self.repos, self.bords = ctypes.string_at(self.image.bits, len(self.fond)), bords

    def _effacer(self, rangs):
        """Efface les traits de ces rangs, par morceaux d'un seul tenant : ainsi le reste du cercle n'est pas à refaire."""
        tour = len(self.bords)
        if len(rangs) == tour:
            ctypes.memmove(self.image.bits, self.fond, len(self.fond))
            return
        _g.GdipSetPixelOffsetMode(self._graphe, 3)
        for debut in (i for i in rangs if (i - 1) % tour not in rangs):
            fin = debut
            while fin % tour in rangs:
                fin += 1
            morceau = [self.bords[i % tour] for i in range(debut, fin + 1)]
            contour = [x[:2] for x in morceau] + [x[2:] for x in reversed(morceau)]
            _g.GdipFillPolygon(self._graphe, self._texture, (_F * (2 * len(contour)))(*(v for p in contour for v in p)), len(contour), 0)
        _g.GdipSetPixelOffsetMode(self._graphe, 4)

    def dessiner(self, bouges, point):
        """`bouges` : {rang: (x0, y0, x1, y1, couleur, force, épaisseur)}, à la place des mêmes au repos ; `point` : (x, y, rayon, couleur), ou None."""
        ctypes.memmove(self.image.bits, self.repos, len(self.repos))
        self._effacer(bouges.keys())
        for trait in bouges.values():
            self._tracer(*trait)
        if point:
            x, y, r, couleur = point
            pinceau = _P()
            _g.GdipCreateSolidFill(_argb(couleur), byref(pinceau))
            _g.GdipFillEllipse(self._graphe, pinceau, x - r, y - r, 2 * r, 2 * r)
            _g.GdipDeleteBrush(pinceau)

    def montrer(self):
        ou = wintypes.POINT(self.toile.winfo_width() // 2 - self.cote // 2, self.toile.winfo_height() // 2 - self.cote // 2)
        mouvement._u.ClientToScreen(self.toile.winfo_id(), byref(ou))
        taille, source, mode = wintypes.SIZE(self.cote, self.cote), wintypes.POINT(0, 0), wintypes.DWORD(255 << 16 | 1 << 24)
        mouvement._u.UpdateLayeredWindow(self.voile, None, byref(ou), byref(taille), self.image.dc, byref(source), 0, byref(mode), 2)
        if not self.visible:
            self.visible = True
            mouvement._u.ShowWindow(self.voile, 8)  # sans prendre le clavier

    def cacher(self):
        if self.visible:
            self.visible = False
            mouvement._u.ShowWindow(self.voile, 0)

    def fermer(self):
        if self.voile:
            mouvement._u.DestroyWindow(self.voile)
            self.voile = None
            _g.GdipDeleteBrush(self._texture)
            _g.GdipDisposeImage(self._source)
            _g.GdipDeleteGraphics(self._graphe)
            _g.GdipDisposeImage(self._bitmap)
            self.image.fermer()
