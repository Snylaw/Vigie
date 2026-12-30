"""Sur quel écran Vigie se place : les écrans branchés, le choix de l'écran Paramètres, et où poser sa fenêtre."""

import ctypes
from collections import namedtuple
from ctypes import wintypes

SOURIS, DERNIER = "souris", "dernier"  # sinon le nom d'un écran (\\.\DISPLAY2) ; vide : le principal au lancement, comme avant ce choix
Moniteur = namedtuple("Moniteur", "nom zone libre principal")  # zone, et libre (sans la barre des tâches) : (gauche, haut, droite, bas)
BARRE = 15  # sous le bord haut d'une fenêtre : de quoi l'attraper par sa barre de titre


class _Fiche(ctypes.Structure):  # MONITORINFOEXW
    _fields_ = [("taille", wintypes.DWORD), ("zone", wintypes.RECT), ("libre", wintypes.RECT), ("drapeaux", wintypes.DWORD), ("nom", wintypes.WCHAR * 32)]


_u = ctypes.WinDLL("user32")  # à part : d'autres modules annoncent autrement les mêmes fonctions
_RETOUR = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_void_p, wintypes.LPARAM)
_u.EnumDisplayMonitors.argtypes = wintypes.HANDLE, ctypes.c_void_p, _RETOUR, wintypes.LPARAM
_u.GetMonitorInfoW.argtypes = wintypes.HANDLE, ctypes.c_void_p
_u.GetCursorPos.argtypes = (ctypes.c_void_p,)


def _bords(r):
    return r.left, r.top, r.right, r.bottom


def liste():
    """Les écrans, de gauche à droite puis de haut en bas."""
    trouves = []

    def voir(ecran, *_):
        fiche = _Fiche(ctypes.sizeof(_Fiche))
        if _u.GetMonitorInfoW(ecran, ctypes.byref(fiche)):
            trouves.append(Moniteur(fiche.nom, _bords(fiche.zone), _bords(fiche.libre), bool(fiche.drapeaux & 1)))
        return True

    _u.EnumDisplayMonitors(None, None, _RETOUR(voir), 0)
    if not trouves:  # une session sans écran : il en faut un quand même
        zone = 0, 0, _u.GetSystemMetrics(0), _u.GetSystemMetrics(1)
        trouves.append(Moniteur("", zone, zone, True))
    return sorted(trouves, key=lambda m: m.zone[:2])


def souris():
    point = wintypes.POINT()
    _u.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def sous(point, ecrans):
    """L'écran qui montre ce point, ou None."""
    x, y = point
    return next((m for m in ecrans if m.zone[0] <= x < m.zone[2] and m.zone[1] <= y < m.zone[3]), None)


def principal(ecrans):
    return next((m for m in ecrans if m.principal), ecrans[0])


def place_lue(texte):
    """« x y » : le coin où la fenêtre a été laissée, ou None."""
    try:
        x, y = map(int, texte.split())
    except ValueError:
        return None
    return x, y


def prevu(choix, ecrans, point):
    """L'écran où la fenêtre se posera. `choix` : les réglages ; `point` : la souris. Un écran débranché : le principal."""
    mode = choix.get("fenetre", "")
    if mode == SOURIS:
        trouve = sous(point, ecrans)
    elif mode == DERNIER:
        place = place_lue(choix.get("fenetre_xy", ""))
        trouve = place and sous((place[0] + 100, place[1] + BARRE), ecrans)
    else:
        trouve = next((m for m in ecrans if m.nom == mode), None)
    return trouve or principal(ecrans)


def centre(libre, taille):
    """Le coin d'une fenêtre posée au milieu ; plus grande que l'écran, elle garde sa barre de titre."""
    gauche, haut, droite, bas = libre
    return max(gauche, (gauche + droite - taille[0]) // 2), max(haut, (haut + bas - taille[1]) // 2)


def coin(choix, taille, ecrans, point):
    """Où poser la fenêtre au lancement."""
    place = place_lue(choix.get("fenetre_xy", ""))
    if choix.get("fenetre") == DERNIER and place and sous((place[0] + taille[0] // 2, place[1] + BARRE), ecrans):
        return place
    return centre(prevu(choix, ecrans, point).libre, taille)


def situation(m, ecrans):
    """« principal », ou de quel côté du principal il est."""
    if m.principal:
        return "le principal"
    autre = principal(ecrans)
    dx, dy = (m.zone[i] + m.zone[i + 2] - autre.zone[i] - autre.zone[i + 2] for i in (0, 1))
    if abs(dx) >= abs(dy):
        return "à droite du principal" if dx > 0 else "à gauche du principal"
    return "sous le principal" if dy > 0 else "au-dessus du principal"
