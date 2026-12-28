"""Icône près de l'horloge, en Win32 direct : aucune bibliothèque à charger.

Elle vit dans son propre fil et ne touche jamais à tkinter : elle dépose
("plateau", "quitter" | "ceder" | une clé de Fenetre._suivre_plateau) dans la file que la fenêtre relève.
"""

import ctypes
import sys
import threading
from ctypes import wintypes

from demarrage import ANCIENNE_IDENTITE, IDENTITE

CLASSE = f"{IDENTITE}.Plateau"
ANCIENNE_CLASSE = f"{ANCIENNE_IDENTITE}.Plateau"
GRIS = 1
RACCOURCI = "Ctrl+Alt+B"

WM_CLOSE, WM_ENDSESSION, WM_LBUTTONUP, WM_RBUTTONUP = 0x10, 0x16, 0x202, 0x205
WM_HOTKEY = 0x312
WM_ICONE, WM_MONTRER, WM_QUITTER = 0x8001, 0x8002, 0x8003  # messages privés
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_TOUT = 1 | 2 | 4  # message, icône, bulle : le nom de Vigie, au survol

_LRESULT = ctypes.c_ssize_t
_PROCEDURE = ctypes.WINFUNCTYPE(_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _Classe(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("procedure", _PROCEDURE),
        ("extra", ctypes.c_int),
        ("extra_fenetre", ctypes.c_int),
        ("instance", wintypes.HINSTANCE),
        ("icone", wintypes.HANDLE),
        ("curseur", wintypes.HANDLE),
        ("fond", wintypes.HANDLE),
        ("menu", wintypes.LPCWSTR),
        ("nom", wintypes.LPCWSTR),
    ]


class _Icone(ctypes.Structure):  # NOTIFYICONDATAW
    _fields_ = [
        ("taille", wintypes.DWORD),
        ("fenetre", wintypes.HWND),
        ("numero", wintypes.UINT),
        ("champs", wintypes.UINT),
        ("message", wintypes.UINT),
        ("icone", wintypes.HANDLE),
        ("bulle", wintypes.WCHAR * 128),
        ("etat", wintypes.DWORD),
        ("masque", wintypes.DWORD),
        ("info", wintypes.WCHAR * 256),
        ("version", wintypes.UINT),
        ("titre", wintypes.WCHAR * 64),
        ("genre", wintypes.DWORD),
        ("guid", ctypes.c_ubyte * 16),
        ("grande", wintypes.HANDLE),
    ]


class _Moniteur(ctypes.Structure):  # MONITORINFO
    _fields_ = [("taille", wintypes.DWORD), ("tout", wintypes.RECT), ("sans_la_barre", wintypes.RECT), ("genre", wintypes.DWORD)]


# Instances privées : les types déclarés ici ne débordent pas sur le reste du programme.
_u, _s, _k = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32"), ctypes.WinDLL("kernel32")
_H, _U = wintypes.HWND, wintypes.UINT
for _fonction, _retour, *_arguments in (
    (_u.DefWindowProcW, _LRESULT, _H, _U, wintypes.WPARAM, wintypes.LPARAM),
    (_u.CreateWindowExW, _H, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4, _H, wintypes.HANDLE, wintypes.HINSTANCE, ctypes.c_void_p),
    (_u.DestroyWindow, wintypes.BOOL, _H),
    (_u.FindWindowW, _H, wintypes.LPCWSTR, wintypes.LPCWSTR),
    (_u.RegisterHotKey, wintypes.BOOL, _H, ctypes.c_int, _U, _U),
    (_u.PostMessageW, wintypes.BOOL, _H, _U, wintypes.WPARAM, wintypes.LPARAM),
    (_u.SetForegroundWindow, wintypes.BOOL, _H),
    (_u.GetWindowThreadProcessId, wintypes.DWORD, _H, ctypes.POINTER(wintypes.DWORD)),
    (_u.IsWindowVisible, wintypes.BOOL, _H),
    (_u.GetWindowRect, wintypes.BOOL, _H, ctypes.POINTER(wintypes.RECT)),
    (_u.MonitorFromPoint, wintypes.HANDLE, wintypes.POINT, wintypes.DWORD),
    (_u.GetMonitorInfoW, wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(_Moniteur)),
    (_u.LoadImageW, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPCWSTR, _U, ctypes.c_int, ctypes.c_int, _U),
    (_u.DestroyIcon, wintypes.BOOL, wintypes.HANDLE),
    (_u.CreatePopupMenu, wintypes.HANDLE),
    (_u.AppendMenuW, wintypes.BOOL, wintypes.HANDLE, _U, ctypes.c_size_t, wintypes.LPCWSTR),
    (_u.TrackPopupMenu, ctypes.c_int, wintypes.HANDLE, _U, ctypes.c_int, ctypes.c_int, ctypes.c_int, _H, ctypes.c_void_p),
    (_u.DestroyMenu, wintypes.BOOL, wintypes.HANDLE),
    (_s.Shell_NotifyIconW, wintypes.BOOL, wintypes.DWORD, ctypes.POINTER(_Icone)),
    (_k.OpenProcess, wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD),
    (_k.WaitForSingleObject, wintypes.DWORD, wintypes.HANDLE, wintypes.DWORD),
    (_k.CloseHandle, wintypes.BOOL, wintypes.HANDLE),
    (_k.GetModuleHandleW, wintypes.HINSTANCE, wintypes.LPCWSTR),
):
    _fonction.restype, _fonction.argtypes = _retour, _arguments


def teinter_les_menus(sombre):
    """Les menus de Windows, en sombre ou en clair. Ses propres programmes s'en servent, mais il ne donne que le numéro de ces fonctions."""
    if sys.getwindowsversion().build < 18362:  # avant Windows 10 1903, ce numéro fait autre chose
        return
    try:
        theme = ctypes.WinDLL("uxtheme")
        theme[135](2 if sombre else 3)  # SetPreferredAppMode : ForceDark, ForceLight
        theme[136]()  # FlushMenuThemes
    except (OSError, AttributeError):
        pass  # le menu reste clair


def au_dessus(point):
    """Où poser le bas du menu : au-dessus du volet « ^ » si l'icône y est, sinon de la barre des tâches. Il ne cache ainsi aucune icône."""
    r = wintypes.RECT()
    for classe in ("TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow"):  # Windows 11, puis 10
        volet = _u.FindWindowW(classe, None)
        if volet and _u.IsWindowVisible(volet) and _u.GetWindowRect(volet, ctypes.byref(r)) and r.left <= point.x < r.right and r.top <= point.y < r.bottom:
            return r.top
    moniteur = _Moniteur(ctypes.sizeof(_Moniteur))
    if _u.GetMonitorInfoW(_u.MonitorFromPoint(point, 2), ctypes.byref(moniteur)):
        return min(point.y, moniteur.sans_la_barre.bottom)
    return point.y


def reveiller():
    """Demande à l'outil déjà lancé de montrer sa fenêtre. False s'il ne sait pas le faire."""
    fenetre = _u.FindWindowW(CLASSE, None)
    if not fenetre:
        return False
    numero = wintypes.DWORD()
    _u.GetWindowThreadProcessId(fenetre, ctypes.byref(numero))
    _u.AllowSetForegroundWindow(numero)
    return bool(_u.PostMessageW(fenetre, WM_MONTRER, 0, 0))


def arreter_autre(classe=CLASSE):
    """Ferme proprement l'outil déjà lancé et attend sa fin (installation, mise à jour). Renvoie False s'il tourne encore."""
    fenetre = _u.FindWindowW(classe, None)
    if not fenetre:
        return True
    numero = wintypes.DWORD()
    _u.GetWindowThreadProcessId(fenetre, ctypes.byref(numero))
    processus = _k.OpenProcess(0x100000, False, numero.value)
    _u.PostMessageW(fenetre, WM_QUITTER, 0, 0)
    if not processus:
        return False
    fini = _k.WaitForSingleObject(processus, 10000) == 0
    _k.CloseHandle(processus)
    return fini


class Plateau:
    def __init__(self, sorties, icones, nom, fin_de_session):
        """`icones` : {"ok": chemin, "panne": chemin}."""
        self.sorties = sorties
        self.nom = nom
        self.fin_de_session = fin_de_session
        self.maj = None  # version prête à installer
        self.present = False
        self.raccourci = False  # True si Windows nous a accordé RACCOURCI
        self.sombre = True  # le menu suit le thème de Vigie
        self.cherche = False  # peut-elle chercher une mise à jour ?
        self.fenetre = None
        self.donnees = _Icone(taille=ctypes.sizeof(_Icone), numero=1, champs=NIF_TOUT, message=WM_ICONE, bulle=nom)
        cote = _u.GetSystemMetrics(49)  # taille des petites icônes
        self.icones = {etat: _u.LoadImageW(None, str(chemin), 1, cote, cote, 0x10) for etat, chemin in icones.items()}
        self.donnees.icone = self.icones["ok"]
        self.pret = threading.Event()
        self.fil = threading.Thread(target=self._boucle, daemon=True)
        self.fil.start()
        self.pret.wait(3)

    def _boucle(self):
        self._procedure = _PROCEDURE(self._recevoir)  # gardé en vie : Windows l'appelle
        instance = _k.GetModuleHandleW(None)
        _u.RegisterClassW(ctypes.byref(_Classe(procedure=self._procedure, instance=instance, nom=CLASSE)))
        self.relance = _u.RegisterWindowMessageW(ctypes.c_wchar_p("TaskbarCreated"))
        # Sans bord ni bouton dans la barre des tâches : au premier plan pour son menu, une fenêtre ordinaire ferait se replier le volet « ^ ».
        self.fenetre = _u.CreateWindowExW(0x80, CLASSE, self.nom, 0x80000000, 0, 0, 0, 0, None, None, instance, None)
        self.donnees.fenetre = self.fenetre
        self._poser()
        # Ctrl + Alt, sans répétition ; refusé si un autre programme utilise déjà ce raccourci.
        self.raccourci = bool(_u.RegisterHotKey(self.fenetre, 1, 0x4000 | 1 | 2, ord("B")))
        self.pret.set()
        message = wintypes.MSG()
        while _u.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            _u.DispatchMessageW(ctypes.byref(message))

    def _poser(self):
        self.present = bool(_s.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self.donnees)))

    def _recevoir(self, fenetre, message, w, l):
        if message == WM_ICONE:
            if l == WM_LBUTTONUP:
                self._dire("ouvrir")
            elif l == WM_RBUTTONUP:
                self._menu()
            return 0
        if message == WM_HOTKEY:
            self._dire("lag")
            return 0
        if message == WM_MONTRER:
            self._dire("ouvrir")
            return 0
        if message == WM_QUITTER:  # une mise à jour, l'installateur ou la désinstallation : personne ne répondra à une question
            self._dire("ceder")
            return 0
        if message == self.relance:  # l'Explorateur a redémarré : les icônes sont à reposer
            self._poser()
            return 0
        if message == WM_ENDSESSION and w:
            self.fin_de_session()
            return 0
        if message == WM_CLOSE:
            _s.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.donnees))
            self.present = False
            _u.DestroyWindow(fenetre)
            _u.PostQuitMessage(0)
            return 0
        return _u.DefWindowProcW(fenetre, message, w, l)

    def _dire(self, quoi):
        self.sorties.put(("plateau", quoi))

    def _lignes(self):
        """[(ce qu'elle dit à la fenêtre, texte, se clique ?)], None entre deux groupes."""
        return [
            ("ouvrir", "Ouvrir Vigie", True),
            ("parametres", "Paramètres…", True),
            None,
            ("test", "Tester ma connexion", True),
            ("lag", "Expliquer un lag" + (f"\t{RACCOURCI}" if self.raccourci else ""), True),
            None,
            ("nouveautes", "Nouveautés", True),
            ("maj", f"Relancer pour installer la {self.maj}", True) if self.maj else ("chercher", "Rechercher une mise à jour", self.cherche),
            None,
            ("quitter", "Quitter Vigie", True),
        ]

    def _menu(self):
        teinter_les_menus(self.sombre)
        menu, lignes = _u.CreatePopupMenu(), self._lignes()
        for i, ligne in enumerate(lignes, 1):
            _u.AppendMenuW(menu, *((0 if ligne[2] else GRIS, i, ligne[1]) if ligne else (0x800, 0, None)))  # MF_SEPARATOR
        point = wintypes.POINT()
        _u.GetCursorPos(ctypes.byref(point))
        _u.SetForegroundWindow(self.fenetre)  # sinon le menu reste ouvert quand on clique ailleurs
        choix = _u.TrackPopupMenu(menu, 0x100 | 0x20 | 0x2, point.x, au_dessus(point), 0, self.fenetre, None)
        _u.PostMessageW(self.fenetre, 0, 0, 0)
        _u.DestroyMenu(menu)
        if choix:
            self._dire(lignes[choix - 1][0])

    # ------------------------------------------------ appelé par la fenêtre

    def actualiser(self, etat):
        if self.present and self.donnees.icone != self.icones[etat]:
            self.donnees.icone = self.icones[etat]
            _s.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self.donnees))

    def retirer(self):
        if self.fenetre:
            _u.PostMessageW(self.fenetre, WM_CLOSE, 0, 0)
            self.fil.join(2)
        for icone in self.icones.values():
            _u.DestroyIcon(icone)
