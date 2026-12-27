"""Icône près de l'horloge, en Win32 direct : aucune bibliothèque à charger.

Elle vit dans son propre fil et ne touche jamais à tkinter : elle dépose
("plateau", "ouvrir" | "quitter" | "ceder" | "survol" | "menu" | "lag") dans la file que la fenêtre relève.
"""

import ctypes
import threading
from ctypes import wintypes

from demarrage import ANCIENNE_IDENTITE, IDENTITE

CLASSE = f"{IDENTITE}.Plateau"
ANCIENNE_CLASSE = f"{ANCIENNE_IDENTITE}.Plateau"
OUVRIR, QUITTER, LAG, MAJ = 1, 2, 3, 4
COMMANDES = {OUVRIR: "ouvrir", QUITTER: "quitter", LAG: "lag", MAJ: "maj"}
RACCOURCI = "Ctrl+Alt+B"

WM_CLOSE, WM_ENDSESSION, WM_MOUSEMOVE, WM_LBUTTONUP, WM_RBUTTONUP = 0x10, 0x16, 0x200, 0x202, 0x205
WM_HOTKEY = 0x312
WM_ICONE, WM_MONTRER, WM_QUITTER = 0x8001, 0x8002, 0x8003  # messages privés
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_TOUT = 1 | 2 | 4  # message, icône, bulle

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


class _Reference(ctypes.Structure):  # NOTIFYICONIDENTIFIER
    _fields_ = [("taille", wintypes.DWORD), ("fenetre", wintypes.HWND), ("numero", wintypes.UINT), ("guid", ctypes.c_ubyte * 16)]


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
    (_u.LoadImageW, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPCWSTR, _U, ctypes.c_int, ctypes.c_int, _U),
    (_u.DestroyIcon, wintypes.BOOL, wintypes.HANDLE),
    (_u.CreatePopupMenu, wintypes.HANDLE),
    (_u.AppendMenuW, wintypes.BOOL, wintypes.HANDLE, _U, ctypes.c_size_t, wintypes.LPCWSTR),
    (_u.SetMenuDefaultItem, wintypes.BOOL, wintypes.HANDLE, _U, _U),
    (_u.TrackPopupMenu, ctypes.c_int, wintypes.HANDLE, _U, ctypes.c_int, ctypes.c_int, ctypes.c_int, _H, ctypes.c_void_p),
    (_u.DestroyMenu, wintypes.BOOL, wintypes.HANDLE),
    (_s.Shell_NotifyIconW, wintypes.BOOL, wintypes.DWORD, ctypes.POINTER(_Icone)),
    (_s.Shell_NotifyIconGetRect, ctypes.c_long, ctypes.POINTER(_Reference), ctypes.POINTER(wintypes.RECT)),
    (_k.OpenProcess, wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD),
    (_k.WaitForSingleObject, wintypes.DWORD, wintypes.HANDLE, wintypes.DWORD),
    (_k.CloseHandle, wintypes.BOOL, wintypes.HANDLE),
    (_k.GetModuleHandleW, wintypes.HINSTANCE, wintypes.LPCWSTR),
):
    _fonction.restype, _fonction.argtypes = _retour, _arguments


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
        self.survole = False
        # Tant qu'aucun survol n'a été reçu, Windows affiche sa bulle de texte ;
        # ensuite c'est l'aperçu dessiné par la fenêtre qui la remplace.
        self.apercu = False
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
        self.fenetre = _u.CreateWindowExW(0, CLASSE, self.nom, 0, 0, 0, 0, 0, None, None, instance, None)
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
            if l == WM_MOUSEMOVE and not self.survole:
                self.survole = True
                if not self.apercu:
                    self.apercu = True
                    self.donnees.bulle = ""
                    _s.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self.donnees))
                self._dire("survol")
            elif l == WM_LBUTTONUP:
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

    def _menu(self):
        menu = _u.CreatePopupMenu()
        _u.AppendMenuW(menu, 0, OUVRIR, "Ouvrir")
        _u.AppendMenuW(menu, 0, LAG, "Ça bugue maintenant" + (f"\t{RACCOURCI}" if self.raccourci else ""))
        if self.maj:
            _u.AppendMenuW(menu, 0, MAJ, f"Relancer pour installer la {self.maj}")
        _u.AppendMenuW(menu, 0, QUITTER, "Quitter complètement")
        _u.SetMenuDefaultItem(menu, OUVRIR, 0)
        point = wintypes.POINT()
        _u.GetCursorPos(ctypes.byref(point))
        self._dire("menu")
        _u.SetForegroundWindow(self.fenetre)  # sinon le menu reste ouvert quand on clique ailleurs
        choix = _u.TrackPopupMenu(menu, 0x100 | 0x20 | 0x2, point.x, point.y, 0, self.fenetre, None)
        _u.PostMessageW(self.fenetre, 0, 0, 0)
        _u.DestroyMenu(menu)
        if choix:
            self._dire(COMMANDES[choix])

    # ------------------------------------------------ appelé par la fenêtre

    def actualiser(self, etat, bulle):
        bulle = "" if self.apercu else bulle[:127]
        icone = self.icones[etat]
        if self.present and (self.donnees.icone, self.donnees.bulle) != (icone, bulle):
            self.donnees.icone, self.donnees.bulle = icone, bulle
            _s.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self.donnees))

    def cadre(self):
        """(gauche, haut, droite, bas) de l'icône, et le haut du volet « ^ » s'il est ouvert."""
        reference = _Reference(ctypes.sizeof(_Reference), self.fenetre, 1)
        r = wintypes.RECT()
        if _s.Shell_NotifyIconGetRect(ctypes.byref(reference), ctypes.byref(r)) != 0:
            return None, None
        haut = r.top
        for classe in ("TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow"):
            volet = _u.FindWindowW(classe, None)
            v = wintypes.RECT()
            if volet and _u.IsWindowVisible(volet) and _u.GetWindowRect(volet, ctypes.byref(v)):
                if v.left <= r.left < v.right and v.top <= r.top < v.bottom:
                    haut = v.top
        return (r.left, r.top, r.right, r.bottom), haut

    def souris_dessus(self):
        cadre, _ = self.cadre()
        point = wintypes.POINT()
        _u.GetCursorPos(ctypes.byref(point))
        return bool(cadre) and cadre[0] <= point.x < cadre[2] and cadre[1] <= point.y < cadre[3]

    def retirer(self):
        if self.fenetre:
            _u.PostMessageW(self.fenetre, WM_CLOSE, 0, 0)
            self.fil.join(2)
        for icone in self.icones.values():
            _u.DestroyIcon(icone)
