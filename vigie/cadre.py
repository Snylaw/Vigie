"""La barre de titre de Vigie, à la place de celle de Windows.

La fenêtre garde le cadre de Windows : ombre, coins, bords à tirer, collage aux côtés de l'écran. Seul le haut change : la page
monte jusqu'au bord, et Windows apprend d'ici ce que la souris y touche (déplacer, réduire, agrandir, fermer).

Les fonctions appelées par Windows ne parlent jamais à Tk, même pour lire une taille : Tk est déjà en train de travailler, et
Python s'arrêterait net. Elles notent ce qui se passe, et demandent aux boutons de se repeindre."""

import atexit
import ctypes
import gc
from ctypes import POINTER, Structure, byref, c_int, c_size_t, c_ssize_t, c_void_p, wintypes

import mouvement

_u, _c, _s = (ctypes.WinDLL(x) for x in ("user32", "comctl32", "shell32"))
_APPEL = ctypes.WINFUNCTYPE(c_ssize_t, c_void_p, wintypes.UINT, c_size_t, c_ssize_t, c_size_t, c_size_t)


class _Suivi(Structure):
    _fields_ = [("taille", wintypes.DWORD), ("quoi", wintypes.DWORD), ("fenetre", c_void_p), ("attente", wintypes.DWORD)]


class _BarreDesTaches(Structure):
    _fields_ = [("taille", wintypes.DWORD), ("fenetre", c_void_p), ("message", wintypes.UINT), ("cote", wintypes.UINT), ("place", wintypes.RECT), ("p", c_ssize_t)]


for _f, _args, _rend in (
    (_u.GetParent, (c_void_p,), c_void_p),
    (_u.IsZoomed, (c_void_p,), c_int),
    (_u.IsIconic, (c_void_p,), c_int),
    (_u.GetClientRect, (c_void_p, c_void_p), c_int),
    (_u.GetWindowRect, (c_void_p, c_void_p), c_int),
    (_u.ClientToScreen, (c_void_p, c_void_p), c_int),
    (_u.InvalidateRect, (c_void_p, c_void_p, c_int), c_int),
    (_u.TrackMouseEvent, (c_void_p,), c_int),
    (_u.PostMessageW, (c_void_p, wintypes.UINT, c_size_t, c_ssize_t), c_int),
    (_u.DefWindowProcW, (c_void_p, wintypes.UINT, c_size_t, c_ssize_t), c_ssize_t),
    (_u.SetWindowPos, (c_void_p, c_void_p, c_int, c_int, c_int, c_int, wintypes.UINT), c_int),
    (_s.SHAppBarMessage, (wintypes.DWORD, c_void_p), c_size_t),
    (_c.SetWindowSubclass, (c_void_p, _APPEL, c_size_t, c_size_t), c_int),
    (_c.RemoveWindowSubclass, (c_void_p, _APPEL, c_size_t), c_int),
    (_c.DefSubclassProc, (c_void_p, wintypes.UINT, c_size_t, c_ssize_t), c_ssize_t),
):
    _f.argtypes, _f.restype = _args, _rend

FERMER, AGRANDIR, REDUIRE = "fermer", "agrandir", "reduire"
_BOUTONS = {20: FERMER, 9: AGRANDIR, 8: REDUIRE}  # HTCLOSE, HTMAXBUTTON, HTMINBUTTON
_DEPUIS_LA_DROITE = (20, 9, 8)
_ORDRES = 0xF020, 0xF030, 0xF060, 0xF120  # réduire, agrandir, fermer, rétablir
_PASSER = -1  # HTTRANSPARENT : c'est la fenêtre qui répond
_suivies = {}  # fenêtre de Windows : la fonction qui reçoit ses messages


@_APPEL
def _recevoir(h, message, w, l, _, __):
    traiter = _suivies.get(h)
    if traiter:
        if message == 0x82:  # WM_NCDESTROY
            _lacher(h)
        else:
            try:
                reponse = traiter(h, message, w, l)
            except Exception:  # plutôt la réponse de Windows qu'une fenêtre figée
                reponse = None
            if reponse is not None:
                return reponse
    return _c.DefSubclassProc(h, message, w, l)


def _suivre(h, traiter):
    _suivies[h] = traiter
    if not _c.SetWindowSubclass(h, _recevoir, 1, 0):
        del _suivies[h]
        raise OSError("SetWindowSubclass")


def _lacher(h):
    if _suivies.pop(h, None):
        _c.RemoveWindowSubclass(h, _recevoir, 1)


@atexit.register
def _tout_lacher():
    for h in list(_suivies):
        _lacher(h)


def _point(l):
    return ctypes.c_short(l & 0xFFFF).value, ctypes.c_short(l >> 16 & 0xFFFF).value


class Cadre:
    """`survol`, `appui` : le bouton sous la souris, celui qu'elle tient. `actif` : on se sert de cette fenêtre. `agrandie` : en plein écran."""

    def __init__(self, fenetre, haut, bouton, bord):
        """`haut` : hauteur de la barre ; `bouton` : largeur d'un de ses trois boutons ; `bord` : ce qui se tire pour changer la hauteur."""
        self.haut, self.bouton, self.bord = haut, bouton, bord
        self.survol = self.appui = self.toile = None
        self.actif, self.agrandie = True, False
        self.menages = 0
        self.h = _u.GetParent(fenetre.winfo_id())
        _suivre(self.h, self._traiter)
        self._passer_par(fenetre.winfo_id())
        _u.SetWindowPos(self.h, None, 0, 0, 0, 0, 0x37)  # le cadre a changé ; ni place, ni taille, ni rang
        # Python fait le ménage n'importe quand, donc aussi pendant un appel de Windows : jeter une image y parlerait à Tk.
        gc.disable()

    def menage(self):
        """À appeler souvent, depuis Tk, puisque Python ne le fait plus de lui-même."""
        self.menages += 1
        gc.collect(1 if self.menages % 300 else 2)

    def laisser_passer(self, *elements):
        """Ces éléments sont dans la barre : on déplace la fenêtre en les tirant."""
        for x in elements:
            self._passer_par(x.winfo_id())

    def peindre_sur(self, toile):
        """`toile` se repeint à son prochain <Expose> chaque fois qu'un bouton change."""
        self.laisser_passer(toile)
        self.toile = toile.winfo_id()

    # ------------------------------------------------------------ appelé par Windows : ne jamais parler à Tk d'ici

    def _passer_par(self, h):
        def traiter(h, message, w, l):
            if message == 0x84 and 0 <= _point(l)[1] - self._origine().y < self.haut:  # WM_NCHITTEST
                return _PASSER

        _suivre(h, traiter)

    def _origine(self):
        ici = wintypes.POINT()
        _u.ClientToScreen(self.h, byref(ici))
        return ici

    def _noter(self, **etat):
        if any(getattr(self, nom) != valeur for nom, valeur in etat.items()):
            self.__dict__.update(etat)
            if self.toile:
                _u.InvalidateRect(self.toile, None, 0)

    def _traiter(self, h, message, w, l):
        if message == 0x84:  # WM_NCHITTEST
            return self._toucher(h, *_point(l))
        if message == 0x83 and w:  # WM_NCCALCSIZE
            return self._mesurer(h, l)
        if message == 0xA0:  # WM_NCMOUSEMOVE
            if w in _BOUTONS:
                _u.TrackMouseEvent(byref(_Suivi(ctypes.sizeof(_Suivi), 0x12, h, 0)))  # prévenir quand elle en sort
            self._noter(survol=_BOUTONS.get(w))
        elif message == 0x2A2:  # WM_NCMOUSELEAVE
            self._noter(survol=None, appui=None)
        elif message in (0xA1, 0xA3) and w in _BOUTONS:  # WM_NCLBUTTONDOWN, WM_NCLBUTTONDBLCLK : Windows dessinerait ses vieux boutons
            self._noter(survol=_BOUTONS[w], appui=_BOUTONS[w])
            return 0
        elif message == 0xA2:  # WM_NCLBUTTONUP
            tenu = self.appui
            self._noter(appui=None)
            if w in _BOUTONS:
                if _BOUTONS[w] == tenu:
                    ordre = {FERMER: 0xF060, REDUIRE: 0xF020, AGRANDIR: 0xF120 if _u.IsZoomed(h) else 0xF030}[tenu]
                    _u.PostMessageW(h, 0x112, ordre, l)  # WM_SYSCOMMAND
                return 0
        elif message == 0x112 and w & 0xFFF0 in _ORDRES:  # WM_SYSCOMMAND : pendant la visite guidée, qui garde les clics (grab_set), Tk le jetterait
            _u.ReleaseCapture()  # et Windows aussi, tant qu'elle tient la souris
            return _u.DefWindowProcW(h, message, w, l)
        elif message == 0x86:  # WM_NCACTIVATE
            self._noter(actif=bool(w))
        elif message in (0x231, 0x232):  # WM_ENTERSIZEMOVE, WM_EXITSIZEMOVE
            mouvement.EN_MAIN = message == 0x231
        elif message == 0x47:  # WM_WINDOWPOSCHANGED : Tk garde WM_SIZE pour lui
            agrandie = bool(_u.IsZoomed(h))
            if agrandie != self.agrandie or _u.IsIconic(h):  # les boutons ne sont plus sous la souris
                self._noter(agrandie=agrandie, survol=None, appui=None)
        return None

    def _mesurer(self, h, l):
        r = wintypes.RECT.from_address(l)
        haut = r.top
        reponse = _c.DefSubclassProc(h, 0x83, 1, l)
        if reponse:
            return reponse
        r.top = haut
        if _u.IsZoomed(h):
            r.top += _u.GetSystemMetrics(33) + _u.GetSystemMetrics(92)  # agrandie, elle dépasse de l'écran de l'épaisseur de son cadre
            barre = _BarreDesTaches(ctypes.sizeof(_BarreDesTaches))
            if _s.SHAppBarMessage(4, byref(barre)) & 1 and _s.SHAppBarMessage(5, byref(barre)):  # elle se cache : lui laisser de quoi revenir
                cote = ("left", "top", "right", "bottom")[barre.cote]
                setattr(r, cote, getattr(r, cote) + (2 if barre.cote < 2 else -2))
        return 0

    def _toucher(self, h, x, y):
        reponse = _c.DefSubclassProc(h, 0x84, 0, (y & 0xFFFF) << 16 | x & 0xFFFF)
        ici, r = self._origine(), wintypes.RECT()
        _u.GetClientRect(h, byref(r))
        x, y = x - ici.x, y - ici.y
        if not (0 <= x < r.right and 0 <= y < r.bottom):
            return reponse
        if y >= self.haut:
            return 1  # HTCLIENT
        if y < self.bord and not _u.IsZoomed(h):
            return 13 if x < 2 * self.bord else 14 if x >= r.right - 2 * self.bord else 12  # les coins et le bord du haut
        rang = (r.right - 1 - x) // self.bouton
        return _DEPUIS_LA_DROITE[rang] if rang < 3 else 2  # HTCAPTION


def installer(fenetre, haut, bouton, bord):
    """None : Windows refuse, sa barre reste."""
    try:
        return Cadre(fenetre, haut, bouton, bord)
    except Exception:
        _tout_lacher()
        return None
