"""Le son de Windows de près (WASAPI) : les sorties du PC, les applis qui jouent sur chacune, et la sortie choisie pour une seule appli."""

import ctypes
import struct
import sys
from collections import namedtuple

_P = ctypes.c_void_p
_ole, _com = ctypes.WinDLL("ole32"), ctypes.WinDLL("combase")
_ole.CoCreateInstance.argtypes = ctypes.c_char_p, _P, ctypes.c_uint32, ctypes.c_char_p, _P
_ole.CoTaskMemFree.argtypes = (_P,)
_com.WindowsCreateString.argtypes = ctypes.c_wchar_p, ctypes.c_uint32, _P
_com.WindowsGetStringRawBuffer.argtypes, _com.WindowsGetStringRawBuffer.restype = (_P, _P), ctypes.c_wchar_p
_com.WindowsDeleteString.argtypes = (_P,)
_com.RoGetActivationFactory.argtypes = _P, ctypes.c_char_p, _P
_APPEL = ctypes.CFUNCTYPE(ctypes.c_long)

ARRETEE, ACTIVE, FINIE = 0, 1, 2  # l'état d'une séance
ENCEINTES, LIGNE, OPTIQUE, ECRAN = 1, 2, 8, 9  # la forme d'une sortie
VOLUME_A_PART, COUPURE_A_PART = 1, 2  # réglés par l'appareil, après ce qu'on peut écouter de lui

Sortie = namedtuple("Sortie", "ident nom canaux forme coupee a_part db")


class Rate(OSError):
    """Windows a refusé, ou l'appareil n'est plus là."""

    def __init__(self, code):
        super().__init__(f"{code:08X}")
        self.code = code


def guid(x):
    a, b, c, d, e = x.split("-")
    return struct.pack("<IHH", int(a, 16), int(b, 16), int(c, 16)) + bytes.fromhex(d + e)


ENUMERATEUR, _LISTE = guid("bcde0395-e52f-467c-8e3d-c4579291692e"), guid("a95664d2-9614-4f35-a746-de8db63617e6")
_REGLAGE, _GESTION, _CONTROLE = guid("5cdf2c82-841e-4546-9722-0cf74078229a"), guid("77aa99a0-1bd6-484f-8bc7-2c654c9a9b6f"), guid("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d")
_VOLUME, _METRE = guid("87ce5498-68d6-44e5-9215-6da47ef883d8"), guid("c02216f6-8c67-4b5b-9d00-d008e73e0064")
_NOM = guid("a45c254e-df1c-4efd-8020-67d146a850e0") + struct.pack("<I", 14)
_FORME = guid("1da5d803-d492-4edd-8c23-e0c0ffee7f0e") + struct.pack("<I", 0)
_FORMAT = guid("f19f064d-082c-4e27-bc73-6882a1bb8e4c") + struct.pack("<I", 0)


def ouvrir_com():
    """À faire une fois par fil qui se sert de ce module."""
    _ole.CoInitializeEx(None, 0)


class Objet(_P):
    """Un objet de Windows : objet(rang de la fonction, …). Relâché dès qu'il ne sert plus."""

    def __call__(self, rang, *a):
        # Sans ctypes.cast : il laisse une boucle entre deux objets, que seul le ramasse-miettes de Python défait. Rien ne serait rendu tout de suite.
        table = _P.from_address(self.value).value
        r = _APPEL(_P.from_address(table + rang * ctypes.sizeof(_P)).value)(self, *a)
        if r < 0:
            raise Rate(r & 0xFFFFFFFF)
        return r

    def __del__(self):
        if self.value:
            self(2)

    def donner(self, rang, *a, genre=None):
        """L'objet ou la valeur que cette fonction écrit dans son dernier argument."""
        x = (genre or Objet)()
        self(rang, *a, ctypes.byref(x))
        return x if genre is None else x.value

    def sous(self, iid):
        return self.donner(0, iid)


def _enumerateur():
    x = Objet()
    r = _ole.CoCreateInstance(ENUMERATEUR, None, 23, _LISTE, ctypes.byref(x))
    if r < 0:
        raise Rate(r & 0xFFFFFFFF)
    return x


def appareil(ident):
    return _enumerateur().donner(5, ctypes.c_wchar_p(ident))


def branchee(ident):
    try:
        return appareil(ident).donner(6, genre=ctypes.c_uint32) == 1
    except Rate:
        return False


def activer(d, iid):
    return d.donner(3, iid, 23, None)


def _ident(d):
    x = _P(d.donner(5, genre=_P))
    try:
        return ctypes.wstring_at(x)
    finally:
        _ole.CoTaskMemFree(x)


def par_defaut(role=0):
    """L'identifiant de la sortie dont Windows se sert ; None s'il n'y en a pas. `role` 2 : celle des appels."""
    try:
        return _ident(_enumerateur().donner(4, 0, role))
    except Rate:
        return None


def _propriete(coffre, cle):
    v = ctypes.create_string_buffer(24)
    coffre(5, cle, v)
    genre, adresse = struct.unpack_from("<H", v)[0], struct.unpack_from("<Q", v, 8)[0]
    try:
        if genre == 31:
            return ctypes.wstring_at(adresse)
        if genre == 65:
            return ctypes.string_at(struct.unpack_from("<Q", v, 16)[0], adresse & 0xFFFFFFFF)
        return adresse & 0xFFFFFFFF if genre else None
    finally:
        _ole.PropVariantClear(v)


def idents():
    """Les identifiants des sorties branchées, sans rien lire d'autre."""
    liste = _enumerateur().donner(3, 0, 1)
    return [_ident(liste.donner(4, i)) for i in range(liste.donner(3, genre=ctypes.c_uint32))]


def sorties():
    """Celles qui sont branchées."""
    liste, trouvees = _enumerateur().donner(3, 0, 1), []
    for i in range(liste.donner(3, genre=ctypes.c_uint32)):
        try:
            d = liste.donner(4, i)
            coffre, volume = d.donner(4, 0), activer(d, _REGLAGE)
            nom, forme, fiche = (_propriete(coffre, x) for x in (_NOM, _FORME, _FORMAT))
            canaux = struct.unpack_from("<H", fiche, 2)[0] if fiche else 2
            trouvees.append(Sortie(_ident(d), nom or "", canaux, forme, bool(volume.donner(15, genre=ctypes.c_int)), volume.donner(19, genre=ctypes.c_uint32), _db(volume)))
        except Rate:
            pass  # débranchée entre-temps
    return trouvees


def _db(reglage):
    return reglage.donner(8, genre=ctypes.c_float)


def attenuation(ident):
    """Combien il reste du son quand on écoute cette sortie : 1, ou moins si Windows en a baissé le volume."""
    return 1.0 if a_part(ident) & VOLUME_A_PART else 10 ** (_db(activer(appareil(ident), _REGLAGE)) / 20)


def a_part(ident):
    """VOLUME_A_PART, COUPURE_A_PART, les deux ou rien."""
    return activer(appareil(ident), _REGLAGE).donner(19, genre=ctypes.c_uint32)


def volume(ident):
    """Celui que montre Windows, de 0 à 1."""
    return activer(appareil(ident), _REGLAGE).donner(9, genre=ctypes.c_float)


def coupee(ident):
    return bool(activer(appareil(ident), _REGLAGE).donner(15, genre=ctypes.c_int))


def couper(ident, oui):
    activer(appareil(ident), _REGLAGE)(14, int(oui), None)


class Seance:
    """Une appli sur une sortie : son numéro de processus, et son volume dans le mélangeur de Windows."""

    def __init__(self, objet):
        self.objet = objet
        controle = objet.sous(_CONTROLE)
        self.numero, self.etat = controle.donner(14, genre=ctypes.c_uint32), objet.donner(3, genre=ctypes.c_int)

    @property
    def volume(self):
        return self.objet.sous(_VOLUME).donner(4, genre=ctypes.c_float)

    @volume.setter
    def volume(self, v):
        x = self.objet.sous(_VOLUME)
        x(3, ctypes.c_float(v), None)
        x(5, 0, None)  # et pas coupée

    @property
    def muette(self):
        """Coupée dans le mélangeur, ou à zéro."""
        return bool(self.objet.sous(_VOLUME).donner(6, genre=ctypes.c_int)) or self.volume < 0.001

    @property
    def crete(self):
        """Le plus fort de ce qu'elle joue en ce moment, avant son volume : 0 à 1."""
        return self.objet.sous(_METRE).donner(3, genre=ctypes.c_float)


def seances(ident):
    """Les applis qui ont ouvert du son sur cette sortie."""
    try:
        liste, trouvees = activer(appareil(ident), _GESTION).donner(5), []
        for i in range(liste.donner(3, genre=ctypes.c_int)):
            x = Seance(liste.donner(4, i))
            if x.numero and x.etat != FINIE:
                trouvees.append(x)
        return trouvees
    except Rate:
        return []


class Aiguillage:
    """La sortie choisie pour une seule appli : celle de Paramètres, Son, Mélangeur de volume.

    Windows ne documente pas cette porte ; EarTrumpet prend la même. Elle n'accepte que le numéro d'une appli ouverte,
    et retient le choix pour toutes celles du même chemin, ouvertes maintenant ou plus tard."""

    AVANT, APRES = "\\\\?\\SWD#MMDEVAPI#", "#{e6327cad-dcec-4949-ae8a-991e976a79d2}"
    FERMEE = 0x80070057  # ce que Windows répond pour une appli fermée

    def __init__(self):
        porte = "ab3d4648-e242-459f-b02f-541c70306324" if sys.getwindowsversion().build >= 21390 else "2a59116d-6c4f-45e0-a74f-707e3fef9258"
        self.objet, nom = Objet(), self._chaine("Windows.Media.Internal.AudioPolicyConfig")
        r = _com.RoGetActivationFactory(nom, guid(porte), ctypes.byref(self.objet))
        _com.WindowsDeleteString(nom)
        if r < 0:
            raise Rate(r & 0xFFFFFFFF)

    @staticmethod
    def _chaine(texte):
        x = _P()
        _com.WindowsCreateString(texte, len(texte), ctypes.byref(x))
        return x

    def lire(self, numero):
        """L'identifiant de sa sortie ; None : elle suit celle de Windows."""
        x = self.objet.donner(26, numero, 0, 0, genre=_P)
        texte = _com.WindowsGetStringRawBuffer(x, None) or ""
        _com.WindowsDeleteString(x)
        return texte.removeprefix(self.AVANT).removesuffix(self.APRES) or None

    def poser(self, numero, ident):
        for role in (1, 0):  # les deux que Windows change ensemble ; pas celui des appels
            x = self._chaine(self.AVANT + ident + self.APRES) if ident else None
            try:
                self.objet(25, numero, 0, role, x)
            finally:
                _com.WindowsDeleteString(x)
