"""Les vraies icônes des logiciels, demandées à Windows, en PNG : tkinter les pose sur n'importe quel fond."""

import ctypes
import re
import struct
import winreg
import zlib
from ctypes import wintypes
from pathlib import Path

PAQUET = "paquet:"  # devant le nom d'un programme du Microsoft Store, qui n'a pas de chemin
_PAQUETS = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
_LOGICIELS = r"Microsoft\Windows\CurrentVersion\Uninstall"
_FABRIQUE = struct.pack("<IHH", 0xBCC18B79, 0xBA16, 0x442F) + bytes.fromhex("80c48a59c30c463b")  # IShellItemImageFactory
_ICONE_SEULE = 4  # jamais un aperçu du contenu

_ole, _shell, _gdi, _user = ctypes.WinDLL("ole32"), ctypes.WinDLL("shell32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("user32")
_shell.SHCreateItemFromParsingName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
_gdi.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
_gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_user.GetDC.restype, _user.GetDC.argtypes = wintypes.HDC, [wintypes.HWND]
_user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]


def lire(source, cote):
    """Le PNG de l'icône d'un fichier ou d'un « paquet:… », sur `cote` points ; b"" si Windows n'en a pas."""
    chemin = _du_paquet(source.removeprefix(PAQUET)) if source.startswith(PAQUET) else source
    if not chemin:
        return b""
    ici = _ole.CoInitialize(None) >= 0  # sinon ce fil l'avait déjà fait, d'une autre façon
    try:
        return _demander(chemin, cote)
    finally:
        if ici:
            _ole.CoUninitialize()


def _demander(chemin, cote):
    objet, image = ctypes.c_void_p(), wintypes.HBITMAP()
    if _shell.SHCreateItemFromParsingName(chemin, None, _FABRIQUE, ctypes.byref(objet)) < 0:
        return b""
    table = ctypes.cast(objet, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    try:
        image_de = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.SIZE, ctypes.c_int, ctypes.POINTER(wintypes.HBITMAP))(table[3])
        if image_de(objet, wintypes.SIZE(cote, cote), _ICONE_SEULE, ctypes.byref(image)) < 0:
            return b""
    finally:
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(objet)
    points, forme = ctypes.create_string_buffer(4 * cote * cote), struct.pack("<IiiHHIIiiII", 40, cote, -cote, 1, 32, 0, 0, 0, 0, 0, 0)
    ecran = _user.GetDC(None)
    try:
        lues = _gdi.GetDIBits(ecran, image, 0, cote, points, ctypes.create_string_buffer(forme, 64), 0)
    finally:
        _user.ReleaseDC(None, ecran)
        _gdi.DeleteObject(image)
    return png(points.raw, cote) if lues == cote else b""


def png(points, cote):
    """`points` : bleu, vert, rouge et opacité, les couleurs déjà multipliées par l'opacité."""
    opaque = not any(points[3::4])  # une vieille icône, qui ne dit rien de son opacité
    lignes = bytearray()
    for y in range(cote):
        lignes.append(0)
        for i in range(4 * cote * y, 4 * cote * (y + 1), 4):
            b, v, r, a = points[i : i + 4]
            a = 255 if opaque else a
            lignes += bytes((*(min(255, x * 255 // a) for x in (r, v, b)), a)) if a else bytes(4)
    bloc = lambda nom, x: struct.pack(">I", len(x)) + nom + x + struct.pack(">I", zlib.crc32(nom + x))
    return b"\x89PNG\r\n\x1a\n" + bloc(b"IHDR", struct.pack(">IIBBBBB", cote, cote, 8, 6, 0, 0, 0)) + bloc(b"IDAT", zlib.compress(bytes(lignes))) + bloc(b"IEND", b"")


# ---------------------------------------------------------------- où les trouver


def _sous_cles(racine, chemin):
    try:
        with winreg.OpenKey(racine, chemin) as cle:
            return [winreg.EnumKey(cle, i) for i in range(winreg.QueryInfoKey(cle)[0])]
    except OSError:
        return []


def _du_paquet(nom):
    """Ce que Windows ouvre pour ce programme du Store, d'après son nom, avec ou sans l'éditeur ; "" s'il n'est pas là."""
    for complet in _sous_cles(winreg.HKEY_CURRENT_USER, _PAQUETS):
        court, *_, editeur = complet.split("_")
        if nom.lower() in (court.lower(), f"{court}_{editeur}".lower()):
            applis = _sous_cles(winreg.HKEY_CURRENT_USER, rf"{_PAQUETS}\{complet}")
            return rf"shell:AppsFolder\{court}_{editeur}!{applis[0] if applis else 'App'}"
    return ""


def des_logiciels():
    """{nom d'un logiciel installé: fichier qui porte son icône}, d'après le menu Démarrer, puis ce que l'installateur a noté."""
    trouves = {}
    for dossier in (_shell_dossier(0x17), _shell_dossier(0x02)):  # le menu de tout le monde, puis le sien
        try:
            trouves.update((x.stem, str(x)) for x in Path(dossier).rglob("*.lnk"))
        except OSError:
            pass
    for racine, debut in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE"), (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"), (winreg.HKEY_CURRENT_USER, "Software")):
        for x in _sous_cles(racine, rf"{debut}\{_LOGICIELS}"):
            try:
                with winreg.OpenKey(racine, rf"{debut}\{_LOGICIELS}\{x}") as cle:
                    nom, icone = (winreg.QueryValueEx(cle, y)[0] for y in ("DisplayName", "DisplayIcon"))
            except OSError:  # il n'a pas noté les deux
                continue
            fichier = re.sub(r",-?\d+$", "", str(icone)).strip('" ')
            if nom and fichier:
                trouves[nom] = fichier
    return trouves


def _shell_dossier(numero):
    chemin = ctypes.create_unicode_buffer(260)
    _shell.SHGetFolderPathW(None, numero, None, 0, chemin)
    return chemin.value or "."
