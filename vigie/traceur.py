"""Une icône de la police, qui se dessine comme à la main : l'encre part d'un bout de chaque trait et suit la forme."""

import ctypes
import functools
import heapq
from ctypes import byref, c_int, c_void_p, wintypes

from icones import png

_u, _g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
_P, _I, _D = c_void_p, c_int, wintypes.DWORD
for _f, _arguments, _rend in (
    (_g.CreateCompatibleDC, (_P,), _P),
    (_g.CreateDIBSection, (_P, _P, _D, _P, _P, _D), _P),
    (_g.CreateFontW, (*(_I,) * 5, *(_D,) * 8, wintypes.LPCWSTR), _P),
    (_g.SelectObject, (_P, _P), _P),
    (_g.SetTextColor, (_P, _D), _D),
    (_g.SetBkMode, (_P, _I), _I),
    (_g.TextOutW, (_P, _I, _I, wintypes.LPCWSTR, _I), _I),
    (_g.DeleteObject, (_P,), _I),
    (_g.DeleteDC, (_P,), _I),
):
    _f.argtypes, _f.restype = _arguments, _rend

MOU = 2.5  # points : l'encre arrive en douceur, sans escalier
FAIBLE = 24  # sur 255 : en dessous, le bord flou d'un trait ne relie pas deux formes


def _encre(symbole, famille, taille, cote):
    """L'opacité de chaque point, de 0 à 255, écrite par Windows comme tkinter l'écrit."""
    dc, points = _g.CreateCompatibleDC(None), c_void_p()
    entete = (_I * 10)(40, cote, -cote, 1 | 32 << 16)
    image = _g.CreateDIBSection(dc, entete, 0, byref(points), None, 0)
    police = _g.CreateFontW(-taille, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, famille)
    avant = _g.SelectObject(dc, image), _g.SelectObject(dc, police)
    try:
        _g.SetTextColor(dc, 0xFFFFFF)
        _g.SetBkMode(dc, 1)
        _g.TextOutW(dc, 0, 0, symbole, len(symbole))
        _g.GdiFlush()
        octets = ctypes.string_at(points, 4 * cote * cote)
    finally:
        for x in avant:
            _g.SelectObject(dc, x)
        for x in (image, police):
            _g.DeleteObject(x)
        _g.DeleteDC(dc)
    return [sum(octets[i : i + 3]) // 3 for i in range(0, len(octets), 4)]


def _ordre(encre, cote):
    """Quand l'encre atteint chaque point, de 0 à 1, et la longueur du plus long trait. Tous les traits partent ensemble et finissent ensemble."""
    quand, longueur = {}, 1.0
    for depart in sorted((i for i, v in enumerate(encre) if v), key=lambda i: (encre[i] < FAIBLE, i % cote, i)):  # le plus à gauche de chaque forme
        if depart in quand:
            continue
        vus, file = {}, [(0.0, depart)]
        while file:
            d, i = heapq.heappop(file)
            if i in vus:
                continue
            vus[i] = d
            if encre[i] < FAIBLE and i != depart:
                continue
            y, x = divmod(i, cote)
            for b in range(max(0, y - 1), min(cote, y + 2)):
                for a in range(max(0, x - 1), min(cote, x + 2)):
                    j = b * cote + a
                    if encre[j] and j not in vus and j not in quand:
                        heapq.heappush(file, (d + (1.0 if a == x or b == y else 1.414), j))
        bout = max(vus.values()) or 1.0
        longueur = max(longueur, bout)
        quand.update((i, d / bout) for i, d in vus.items())
    return quand, longueur


@functools.lru_cache(64)
def _forme(symbole, famille, taille, cote):
    encre = _encre(symbole, famille, taille, cote)
    quand, longueur = _ordre(encre, cote)
    return [(i, encre[i], t) for i, t in quand.items()], MOU / longueur


def dessiner(symbole, famille, taille, cote, couleur, part):
    """Le PNG de cette icône, tracée jusqu'à `part`, de 0 à 1 ; b"" tant que rien ne se voit."""
    forme, mou = _forme(symbole, famille, taille, cote)
    r, v, b = (int(couleur[i : i + 2], 16) for i in (1, 3, 5))
    points, devant = bytearray(4 * cote * cote), part * (1 + mou)
    for i, encre, quand in forme:
        a = round(encre * min(1.0, max(0.0, (devant - quand) / mou)))
        if a:
            points[4 * i : 4 * i + 4] = bytes((b * a // 255, v * a // 255, r * a // 255, a))
    return png(bytes(points), cote) if any(points) else b""
