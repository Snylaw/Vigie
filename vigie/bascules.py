"""Réglages de Windows que Vigie change en un clic, et remet exactement comme avant.

Tous sont ceux de l'utilisateur (aucun droit d'administrateur). La valeur d'origine est gardée avant de toucher à quoi que ce soit.
"""

import ctypes
import winreg

RACINE = winreg.HKEY_CURRENT_USER
_DIRECTX = (r"Software\Microsoft\DirectX\UserGpuPreferences", "DirectXUserGlobalSettings")
_FENETRE = "SwapEffectUpgradeEnable"
# clé : (chemin, nom, valeur voulue, valeur que Windows prend si elle est absente)
SIMPLES = {
    "modejeu": (r"Software\Microsoft\GameBar", "AutoGameModeEnabled", 1, 1),
    "enregistrement": (r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "HistoricalCaptureEnabled", 0, 0),
    "son": (r"Software\Microsoft\Multimedia\Audio", "UserDuckingPreference", 3, 1),
    "transparence": (r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "EnableTransparency", 0, 1),
}
TOUTES = (*SIMPLES, "fenetre", "touches")
# Touches rémanentes, bascules et filtres : (lire, écrire, nombre de valeurs) pour Windows ; le raccourci est le bit 4 de la 2e.
_TOUCHES = ((0x3A, 0x3B, 2), (0x34, 0x35, 2), (0x32, 0x33, 6))
_RACCOURCI = 4


def _lire(chemin, nom):
    try:
        with winreg.OpenKey(RACINE, chemin) as cle:
            return winreg.QueryValueEx(cle, nom)[0]
    except OSError:
        return None


def _ecrire(chemin, nom, valeur):
    with winreg.CreateKeyEx(RACINE, chemin, 0, winreg.KEY_SET_VALUE) as cle:
        if valeur is None:
            try:
                winreg.DeleteValue(cle, nom)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(cle, nom, 0, winreg.REG_SZ if isinstance(valeur, str) else winreg.REG_DWORD, valeur)


def _options():
    """« A=1;B=0; » en dictionnaire."""
    return dict(x.split("=", 1) for x in (_lire(*_DIRECTX) or "").split(";") if "=" in x)


def _touches():
    """[valeurs] de chacune des trois aides ; None si Windows ne répond pas."""
    lues = []
    for lire, _, n in _TOUCHES:
        v = (ctypes.c_uint * n)(4 * n)
        lues.append(v if ctypes.WinDLL("user32").SystemParametersInfoW(lire, 4 * n, v, 0) else None)
    return lues


def _regler_touches(voulus):
    """`voulus` : « 1 0 1 », le raccourci de chaque aide. Le reste de leurs réglages ne change pas."""
    for (_, ecrire, n), v, oui in zip(_TOUCHES, _touches(), voulus.split()):
        if v is not None and bool(v[1] & _RACCOURCI) != (oui == "1"):
            v[1] ^= _RACCOURCI
            ctypes.WinDLL("user32").SystemParametersInfoW(ecrire, 4 * n, v, 3)  # gardé après un redémarrage


def _raccourcis():
    return " ".join(str(int(bool(v and v[1] & _RACCOURCI))) for v in _touches())


def bon(cle):
    if cle == "touches":
        return "1" not in _raccourcis()
    if cle == "fenetre":
        return _options().get(_FENETRE) == "1"
    chemin, nom, voulu, absent = SIMPLES[cle]
    valeur = _lire(chemin, nom)
    return (absent if valeur is None else valeur) == voulu


def _mettre(cle, valeur):
    """`valeur` None : comme si elle n'avait jamais été réglée."""
    if cle == "touches":
        _regler_touches(valeur)
        return
    if cle == "fenetre":
        options = _options()
        options.pop(_FENETRE, None)
        if valeur is not None:
            options[_FENETRE] = valeur
        _ecrire(*_DIRECTX, "".join(f"{k}={v};" for k, v in options.items()) or None)
        return
    chemin, nom, *_ = SIMPLES[cle]
    _ecrire(chemin, nom, None if valeur is None else int(valeur))
    if cle == "transparence":  # prévenir les fenêtres ouvertes, sans attendre celles qui sont figées
        ctypes.WinDLL("user32").SendMessageTimeoutW(ctypes.c_void_p(0xFFFF), 0x1A, 0, ctypes.c_wchar_p("ImmersiveColorSet"), 2, 200, None)


def activer(cle, journal):
    if not bon(cle):
        avant = _options().get(_FENETRE) if cle == "fenetre" else _raccourcis() if cle == "touches" else _lire(*SIMPLES[cle][:2])
        journal.regler(f"avant_{cle}", "absent" if avant is None else str(avant))
        _mettre(cle, "1" if cle == "fenetre" else "0 0 0" if cle == "touches" else SIMPLES[cle][2])


def annuler(cle, journal):
    avant = journal.reglages().get(f"avant_{cle}")
    if avant:
        _mettre(cle, None if avant == "absent" else avant)
        if cle != "touches" or _raccourcis() == avant:  # les touches se refusent sans le dire ; le registre, lui, lève
            journal.regler(f"avant_{cle}", "")
