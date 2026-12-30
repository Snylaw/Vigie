"""Les corrections que Vigie fait elle-même : appliquer, relire pour être sûr, et garder la valeur d'avant pour pouvoir annuler.

Celles qui touchent tout le PC demandent l'administrateur. Un second programme s'en charge : il n'accepte que les clés et les
valeurs de la liste ci-dessous, puis s'arrête. Windows demande son accord pour le lancer, sauf si l'accès complet est gardé
(acces.py). La fenêtre, elle, reste sans droits.
"""

import ctypes
import os
import re
import struct
import subprocess
import sys
import threading
import time
import winreg
from collections import namedtuple
from ctypes import wintypes
from urllib.parse import quote, unquote

import acces
import droits
import oublis
from materiel import octets

ABSENT, VIDE = "absent", "aucun"
ATTENDRE_MS = 90_000  # largement assez pour toutes les corrections à la fois
SANS_ACCORD = "Sans ton accord, Windows n'a rien changé. Il le demande parce que ce réglage vaut pour tout le PC."
RECU = 1 << 30  # dans le code de fin du second programme : il a bien tout essayé

# nom : ce qu'on en dit une fois faite ; voulu : la valeur à mettre, ou une fonction de celle d'avant ;
# lire() : la valeur en place ; mettre(valeur) : lève une erreur si Windows refuse ;
# permis : les valeurs que le second programme accepte ("" : faisable sans administrateur) ;
# redemarrer : Windows n'en tient compte qu'au prochain démarrage ; relire : lire() change dès que c'est fait.
Correction = namedtuple("Correction", "nom voulu lire mettre permis redemarrer relire", defaults=["", False, True])

_k = ctypes.WinDLL("kernel32", use_last_error=True)
_k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_k.CloseHandle.argtypes = [wintypes.HANDLE]


def _exiger(reussi, quoi):
    if not reussi:
        raise OSError(f"refusé : {quoi}")


# ---------------------------------------------------------------- registre et commandes de Windows

MACHINE = winreg.HKEY_LOCAL_MACHINE
_SYSTEME = r"SYSTEM\CurrentControlSet"
_MEMOIRE = _SYSTEME + r"\Control\Session Manager\Memory Management"


def _lire(chemin, nom):
    try:
        with winreg.OpenKey(MACHINE, chemin) as cle:
            valeur = winreg.QueryValueEx(cle, nom)[0]
    except FileNotFoundError:
        return ABSENT
    return "|".join(filter(None, valeur)) or VIDE if isinstance(valeur, list) else str(valeur)


def _ecrire(chemin, nom, valeur, genre=winreg.REG_DWORD):
    with winreg.OpenKey(MACHINE, chemin, 0, winreg.KEY_SET_VALUE) as cle:
        if valeur == ABSENT:
            try:
                winreg.DeleteValue(cle, nom)
            except FileNotFoundError:
                pass
        elif genre == winreg.REG_MULTI_SZ:
            winreg.SetValueEx(cle, nom, 0, genre, [] if valeur == VIDE else valeur.split("|"))
        else:
            winreg.SetValueEx(cle, nom, 0, genre, int(valeur))


def _registre(chemin, nom, genre=winreg.REG_DWORD):
    return lambda: _lire(chemin, nom), lambda valeur: _ecrire(chemin, nom, valeur, genre)


def _commande(programme, *mots, limite_s=60):
    """Lance un outil de Windows, désigné par son chemin entier : en administrateur, jamais un homonyme trouvé ailleurs."""
    dossier = ctypes.create_unicode_buffer(260)
    _k.GetSystemDirectoryW(dossier, 260)
    r = subprocess.run([os.path.join(dossier.value, programme), *mots], capture_output=True, stdin=subprocess.DEVNULL, timeout=limite_s, creationflags=subprocess.CREATE_NO_WINDOW)
    _exiger(r.returncode == 0, programme)
    return r.stdout.decode("utf-8", "replace").strip()


def _powershell(ordre, **options):
    return _commande(r"WindowsPowerShell\v1.0\powershell.exe", "-NoProfile", "-NonInteractive", "-Command", f"$ErrorActionPreference='Stop'; {ordre}", **options)


_DEPART = {"2": "auto", "3": "demand", "4": "disabled"}


def _service(nom):
    """(lire, mettre) de la façon dont ce service démarre."""

    def mettre(valeur):
        _commande("sc.exe", "config", nom, "start=", _DEPART[valeur])
        try:
            _commande("sc.exe", "stop" if valeur == "4" else "start", nom)
        except (OSError, subprocess.SubprocessError):
            pass  # déjà dans cet état, ou seulement à la demande

    return lambda: _lire(rf"{_SYSTEME}\Services\{nom}", "Start"), mettre


# ---------------------------------------------------------------- alimentation

PROCESSEUR, WIFI = "54533251-82be-4824-96c1-47b60b740d00", "19cbb8fa-5279-450e-9fac-8a3d5fedd0c1"
PLAFOND, TURBO, SOMMEIL_WIFI = "bc5038f7-23e0-4960-96da-33abaf5935ec", "be337238-0d82-4146-a960-4f3749d470c7", "12bbebe6-58d6-4636-95bb-3217ef867c1a"
NORMAL, ECONOMIE = "381b4222-f694-41f0-9685-ff5bb260df2e", "a1841308-3541-4fab-bc81-f71556f20b4a"  # « Utilisation normale » et « Économies d'énergie »
SANS_CURSEUR = "00000000-0000-0000-0000-000000000000"


def _lettres(guid):
    a, b, c = struct.unpack_from("<IHH", guid)
    fin = guid[8:].hex()
    return f"{a:08x}-{b:04x}-{c:04x}-{fin[:4]}-{fin[4:]}"


def mode_en_cours():
    """Le mode de gestion de l'alimentation, ou "" si Windows ne le dit pas."""
    p, mode = ctypes.WinDLL("powrprof"), ctypes.c_void_p()
    if p.PowerGetActiveScheme(None, ctypes.byref(mode)) != 0:
        return ""
    texte = _lettres(ctypes.string_at(mode, 16))
    ctypes.WinDLL("kernel32").LocalFree(mode)
    return texte


def lire_energie(groupe, reglage, mode=None, defaut=False):
    """Un réglage du mode de gestion en cours, sur secteur ; None s'il n'existe pas ici. `defaut` : celui de Windows à l'origine."""
    p, valeur = ctypes.WinDLL("powrprof"), ctypes.c_uint()
    lecture = p.PowerReadACDefaultIndex if defaut else p.PowerReadACValueIndex
    return valeur.value if lecture(None, octets(mode or mode_en_cours()), octets(groupe), octets(reglage), ctypes.byref(valeur)) == 0 else None


def _ecrire_energie(mode, groupe, reglage, valeur):
    p = ctypes.WinDLL("powrprof")
    _exiger(p.PowerWriteACValueIndex(None, octets(mode), octets(groupe), octets(reglage), ctypes.c_uint(int(valeur))) == 0, "alimentation")
    if mode == mode_en_cours():
        p.PowerSetActiveScheme(None, octets(mode))  # pour qu'il soit suivi tout de suite


def _energie(groupe, *reglages):
    """(lire, mettre) de réglages liés au mode en cours : « 99+0@mode »."""

    def lire():
        mode = mode_en_cours()
        return "+".join(str(lire_energie(groupe, x, mode)) for x in reglages) + f"@{mode}"

    def mettre(valeur):
        valeurs, mode = valeur.split("@")
        for x, v in zip(reglages, valeurs.split("+")):
            if v != "None":
                _ecrire_energie(mode, groupe, x, v)

    return lire, mettre


def _processeur_libre(avant):
    valeurs, mode = avant.split("@")
    turbo = valeurs.split("+")[1]
    if turbo == "0":
        turbo = lire_energie(PROCESSEUR, TURBO, NORMAL, defaut=True) or 2
    return f"100+{turbo}@{mode}"


def _curseur():
    """Position du curseur « Mode de performance » de Windows, ou "" si ce Windows n'en a pas."""
    lu = ctypes.create_string_buffer(16)
    try:
        return _lettres(lu.raw) if ctypes.WinDLL("powrprof").PowerGetActualOverlayScheme(lu) == 0 else ""
    except AttributeError:
        return ""


def _lire_economie():
    return f"{mode_en_cours()}+{_curseur()}"


def _sans_economie(avant):
    mode, curseur = avant.split("+")
    return f"{NORMAL if mode == ECONOMIE else mode}+{curseur and SANS_CURSEUR}"


class _Guid(ctypes.Structure):
    _fields_ = [("octets", ctypes.c_ubyte * 16)]


def _mettre_economie(valeur):
    p = ctypes.WinDLL("powrprof")
    mode, curseur = valeur.split("+")
    if mode != mode_en_cours():
        _exiger(p.PowerSetActiveScheme(None, octets(mode)) == 0, "mode de gestion")
    if curseur and curseur != _curseur():
        p.PowerSetActiveOverlayScheme.argtypes = [_Guid]
        _exiger(p.PowerSetActiveOverlayScheme(_Guid.from_buffer_copy(octets(curseur))) == 0, "mode de performance")


# ---------------------------------------------------------------- carte graphique

_CHOIX_CARTE = r"Software\Microsoft\DirectX\UserGpuPreferences"
_ECONOME, _PUISSANTE = "GpuPreference=1;", "GpuPreference=2;"


def jeux_sur_la_petite_carte(jeux=None):
    """[chemin] des jeux que Windows a pour consigne de lancer sur la carte la plus économe."""
    if jeux is None:
        from services import jeux_connus

        jeux = jeux_connus()
    trouves = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _CHOIX_CARTE) as cle:
            for i in range(winreg.QueryInfoKey(cle)[1]):
                chemin, valeur, _ = winreg.EnumValue(cle, i)
                if chemin.lower() in jeux and _ECONOME in str(valeur):
                    trouves.append(chemin)
    except OSError:
        pass
    return sorted(trouves)


def _lire_petite_carte():
    return "|".join(jeux_sur_la_petite_carte()) or VIDE


def _mettre_petite_carte(valeur):
    voulus = [] if valeur == VIDE else valeur.split("|")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _CHOIX_CARTE, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as cle:
        for chemin in {*voulus, *jeux_sur_la_petite_carte()}:
            try:
                actuel = str(winreg.QueryValueEx(cle, chemin)[0])
            except FileNotFoundError:  # retiré des préférences graphiques depuis : ce choix-là reste
                continue
            choix = _ECONOME if chemin in voulus else _PUISSANTE
            neuf = re.sub(r"GpuPreference=\d;", choix, actuel) if "GpuPreference=" in actuel else actuel + choix
            winreg.SetValueEx(cle, chemin, 0, winreg.REG_SZ, neuf)


def _fiche_nvidia(numero, valeur):
    """Un réglage du pilote (NVDRS_SETTING) à une valeur entière."""
    return ctypes.create_string_buffer(struct.pack("<I4096xIII", 0x3020 | 1 << 16, numero, 0, 0) + bytes(8 + 4100) + struct.pack("<I", valeur), 0x3020)


def _nvidia(numero):
    """(lire, mettre) d'un réglage du pilote NVIDIA commun à tous les jeux."""

    def lire():
        (valeur,) = oublis.reglages_communs(numero)
        return ABSENT if valeur is None else str(valeur)

    def mettre(valeur):
        with oublis.Nvidia() as n:
            session, commun = ctypes.c_void_p(), ctypes.c_void_p()
            _exiger(n.appeler(0x0694D52E, ctypes.byref(session)) == 0, "pilote NVIDIA")
            try:
                n.appeler(0x375DBD6B, session)
                _exiger(n.appeler(0xDA8466A0, session, ctypes.byref(commun)) == 0, "réglages NVIDIA")
                if valeur == ABSENT:
                    n.appeler(0x53F0381E, session, commun, ctypes.c_uint(numero))  # déjà à l'origine : refuse, sans gravité
                else:
                    _exiger(n.appeler(0x577DD202, session, commun, _fiche_nvidia(numero, int(valeur))) == 0, "réglage NVIDIA")
                _exiger(n.appeler(0xFCBC7E14, session) == 0, "enregistrement NVIDIA")
            finally:
                n.appeler(0xDAD9CFF8, session)

    return lire, mettre


def _lire_gsync():
    return {oublis.ACTIF: "oui", oublis.COUPE: "non"}.get(oublis.rythme_variable(), "")


def _mettre_gsync(valeur):
    with oublis.Nvidia() as n:
        ecran = ctypes.c_uint()
        _exiger(n.appeler(0xAE457190, oublis.ecran_principal().encode(), ctypes.byref(ecran)) == 0, "écran")
        # « Rythme variable interdit » : non ou oui ; les durées à 0 sont celles que l'écran annonce.
        fiche = ctypes.create_string_buffer(struct.pack("<IIIIQ", 40 | 2 << 16, 0, valeur != "oui", 0, 0), 40)
        _exiger(n.appeler(0x3EEBBA1D, ecran, fiche) == 0, "G-Sync")
    fin = time.monotonic() + 3
    while _lire_gsync() != valeur and time.monotonic() < fin:  # l'image se coupe un instant
        time.sleep(0.3)


# ---------------------------------------------------------------- localisation

_POSITION = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\location"


def _lire_position():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _POSITION) as cle:
            return winreg.QueryValueEx(cle, "Value")[0]
    except FileNotFoundError:
        return ABSENT


def _mettre_position(valeur):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _POSITION, 0, winreg.KEY_SET_VALUE) as cle:
        if valeur == ABSENT:
            winreg.DeleteValue(cle, "Value")
        else:
            winreg.SetValueEx(cle, "Value", 0, winreg.REG_SZ, valeur)


# ---------------------------------------------------------------- la liste

_ECHANGE = r"[A-Z?]:\\pagefile\.sys(?: \d+ \d+)?"
_lire_sysmain, _mettre_sysmain = _service("SysMain")
_PREFETCH = _MEMOIRE + r"\PrefetchParameters", "EnablePrefetcher"


def _mettre_prechargement(valeur):
    depart, precharger = valeur.split("+")
    _mettre_sysmain(depart)
    _ecrire(*_PREFETCH, precharger)


def _mettre_horloge(valeur):
    _commande("bcdedit.exe", *(("/set", "{current}", "useplatformclock", "true") if valeur == "oui" else ("/deletevalue", "{current}", "useplatformclock")))


CORRECTIONS = {
    "processeur": Correction("Processeur sans bride", _processeur_libre, *_energie(PROCESSEUR, PLAFOND, TURBO), relire=False),  # lire() suit le mode choisi, pas celui qu'on a réglé ; mettre() lève si Windows refuse
    "wifi_eco": Correction("Wi-Fi sans économie d'énergie", lambda avant: f"0@{avant.split('@')[1]}", *_energie(WIFI, SOMMEIL_WIFI), relire=False),
    "economie": Correction("PC sans économie d'énergie", _sans_economie, _lire_economie, _mettre_economie),
    "position": Correction("Bloquer la localisation", "Deny", _lire_position, _mettre_position),
    "petite_carte": Correction("Jeux sur la bonne carte graphique", VIDE, _lire_petite_carte, _mettre_petite_carte, relire=False),  # un jeu retiré depuis ne se relit pas
    "gsync": Correction("G-Sync", "oui", _lire_gsync, _mettre_gsync),
    "gsync_commun": Correction("G-Sync permis dans le pilote", "1", *_nvidia(oublis.GSYNC), r"absent|[012]"),
    "limite": Correction("Sans limite d'images NVIDIA", ABSENT, *_nvidia(oublis.LIMITE), r"absent|\d{1,4}"),
    "planification": Correction("Tâches gérées par la carte graphique", "2", *_registre(_SYSTEME + r"\Control\GraphicsDrivers", "HwSchMode"), r"absent|[012]", True),
    "horloge": Correction("Horloge rapide de Windows", "non", lambda: "oui" if oublis.horloge_lente() else "non", _mettre_horloge, r"oui|non", True, False),
    "echange": Correction("Mémoire de secours", r"?:\pagefile.sys", *_registre(_MEMOIRE, "PagingFiles", winreg.REG_MULTI_SZ), rf"(?i)aucun|absent|{_ECHANGE}(?:\|{_ECHANGE})*", True),
    "trim": Correction("Entretien des SSD", "0", lambda: _lire(_SYSTEME + r"\Control\FileSystem", "DisableDeleteNotification"), lambda v: _commande("fsutil.exe", "behavior", "set", "DisableDeleteNotify", v), r"[01]"),
    "partage": Correction("Mises à jour gardées chez toi", "Lan", lambda: _powershell("\"$((Get-DOConfig).DownloadMode)\""), lambda v: _powershell(f"Set-DODownloadMode -downloadMode {v}"), r"Lan|Internet|CdnOnly"),
    "reception": Correction("Téléchargements débridés", "Normal", lambda: _powershell("\"$((Get-NetTCPSetting -SettingName Internet).AutoTuningLevelLocal)\""), lambda v: _commande("netsh.exe", "interface", "tcp", "set", "global", f"autotuninglevel={v.lower()}"), r"Normal|Disabled|HighlyRestricted|Restricted|Experimental"),
    "prechargement": Correction("Préchargement des programmes", "2+3", lambda: f"{_lire_sysmain()}+{_lire(*_PREFETCH)}", _mettre_prechargement, r"[234]\+(absent|[0-3])", True),
    "cache": Correction("Mémoire normale de Windows", "0", *_registre(_MEMOIRE, "LargeSystemCache"), r"absent|[01]", True),
    "correctifs": Correction("Windows Update", "3", *_service("wuauserv"), r"[234]"),
    "images": Correction("Compter les images par seconde", "oui", droits.accorde, droits.accorder, "oui|non", True),
}


ACCORD = "Windows te demandera ton accord."


def a_demander(cle, valeur):
    """Faut-il l'accord de Windows même quand l'accès complet est gardé ? N'importe quel programme peut s'adresser à la copie protégée : elle ne fait rien qui affaiblirait le PC."""
    return cle == "depart" or (cle, valeur) == ("correctifs", "4")


def ensuite(cles):
    """Ce qui attend l'utilisateur au clic sur « Corriger »."""
    c = [CORRECTIONS[x] for x in cles]
    accord = acces.annonce(ACCORD) if any(x.permis for x in c) else ""
    if any(x.redemarrer for x in c):
        return ACCORD.replace(".", ", puis il faudra redémarrer.") if accord else "Il faudra redémarrer ensuite."
    return accord


# ---------------------------------------------------------------- côté administrateur


def _aller_dans_le_bios(_):
    ordre = ("shutdown.exe", "/r", "/fw", "/t", "0")
    try:
        _commande(*ordre)
    except OSError:  # Windows se trompe souvent la première fois
        _commande(*ordre)


def _regler_depart(valeur):
    """Laisser, ou non, un programme se lancer avec Windows pour tous les comptes du PC."""
    from lancements import marquer

    rubrique, nom, oui = valeur.split("\t")
    if rubrique == "Tache":
        _commande("schtasks.exe", "/Change", "/TN", nom, "/ENABLE" if oui == "oui" else "/DISABLE")
    else:
        marquer(rubrique, nom, oui == "non", MACHINE)


def _reparer_windows(_):
    """D'abord la réserve où Windows garde ses originaux, puis les fichiers qui s'en servent."""
    try:
        _commande("Dism.exe", "/Online", "/Cleanup-Image", "/RestoreHealth", limite_s=REPARER_S)
    finally:  # sans internet, la réserve suffit souvent
        _commande("sfc.exe", "/scannow", limite_s=REPARER_S)


def _verifier_disque(lettre):
    """Sans rien couper : ce qui ne se répare pas pendant que le disque sert attend le prochain démarrage."""
    dit = _powershell(f"\"$(Repair-Volume -DriveLetter {lettre} -Scan)\"", limite_s=REPARER_S)
    _exiger(dit in ("NoErrorsFound", "ErrorsFixed", "MinorErrorsFixedOrCleanup", "ScanNoErrorsFound", "ScanErrorsFoundAndFixedOnline", "ScanFoundLeaks", "ScanFoundAndFixedLeaks"), dit)


REPARER_S = 3600
# Ce que le second programme sait faire en plus des corrections : (valeurs permises, fonction).
AUTRES = {
    "bios": ("oui", _aller_dans_le_bios),
    "depart": (r"(?i)(?:(?:Run|Run32|StartupFolder)\t[^\t\0]{1,255}|Tache\t(?!\\Microsoft\\|.*(?:\.\.|\\\\))\\[^\t\0\"/:*?<>|]{1,255})\t(?:oui|non)", _regler_depart),
    "windows": ("reparer", _reparer_windows),
    "disque": ("[A-Z]", _verifier_disque),
}


def servir(demandes, protegee=False):
    """Applique les « clé=valeur » reçues. Le code de fin dit lesquelles ont échoué, un bit chacune. `protegee` : sans que Windows ait redemandé son accord."""
    echecs = 0
    for i, demande in enumerate(demandes[:30]):
        cle, _, valeur = demande.partition("=")
        valeur = unquote(valeur)
        permis, faire = AUTRES.get(cle) or (CORRECTIONS[cle].permis, CORRECTIONS[cle].mettre) if cle in AUTRES or cle in CORRECTIONS else ("", None)
        try:
            if permis and re.fullmatch(permis, valeur) and not (protegee and a_demander(cle, valeur)):
                faire(valeur)
            else:
                echecs |= 1 << i
        except Exception:  # la suivante doit quand même être tentée
            echecs |= 1 << i
    return RECU | echecs


# ---------------------------------------------------------------- côté fenêtre


def _devant():
    """Notre fenêtre, si elle est au premier plan : l'accord de Windows s'affiche alors par-dessus."""
    u, numero = ctypes.WinDLL("user32"), wintypes.DWORD()
    u.GetForegroundWindow.restype = wintypes.HWND
    fenetre = u.GetForegroundWindow()
    u.GetWindowThreadProcessId(wintypes.HWND(fenetre), ctypes.byref(numero))
    return fenetre if numero.value == os.getpid() else None


def en_administrateur(demandes, attendre_ms=ATTENDRE_MS):
    """`demandes` : [(clé, valeur)]. Renvoie ({celles qui sont refusées}, "" ou la raison : droits.REFUSE, droits.ECHEC)."""
    if acces.garde() and not any(a_demander(*x) for x in demandes) and (r := acces.demander("corriger", *_en_mots(demandes), limite_s=attendre_ms / 1000)):
        refusees = _refusees(demandes, r["code"])
        reglages = [x for x in demandes if x in refusees and x[0] in CORRECTIONS]
        if not reglages:
            return refusees, ""
        # La copie ne connaît pas encore ce réglage, ou n'y arrive pas hors de la session : comme avant, avec l'accord de Windows.
        encore, raison = _avec_accord(reglages, attendre_ms)
        return refusees - {*reglages} | encore, raison
    return _avec_accord(demandes, attendre_ms)


def _en_mots(demandes):
    return [f"{cle}={quote(valeur, safe='')}" for cle, valeur in demandes]


def _avec_accord(demandes, attendre_ms):
    options = " ".join(("--corriger", *_en_mots(demandes)))
    processus, raison = droits.lancer_en_administrateur(*droits._programme(options, __file__), _devant())
    if not processus:
        return set(demandes), raison
    code = wintypes.DWORD()
    fini = _k.WaitForSingleObject(processus, attendre_ms) == 0 and _k.GetExitCodeProcess(processus, ctypes.byref(code))
    _k.CloseHandle(processus)
    if not fini or not code.value & RECU:
        return set(demandes), droits.ECHEC
    return _refusees(demandes, code.value), ""


def _refusees(demandes, code):
    return {x for i, x in enumerate(demandes) if code & 1 << i or not code & RECU}


def _appliquer(valeurs, en_plus=()):
    """`valeurs` : {clé: valeur à mettre}. Renvoie ([clés réussies], raison du refus de Windows ou "")."""
    reservees = [*((cle, v) for cle, v in valeurs.items() if CORRECTIONS[cle].permis), *en_plus]
    refusees, raison = en_administrateur(reservees) if reservees else (set(), "")
    faites = [x for x in en_plus if x not in refusees]
    for cle, valeur in valeurs.items():
        c = CORRECTIONS[cle]
        try:
            if not c.permis:
                c.mettre(valeur)
            if (cle, valeur) not in refusees and (not c.relire or c.lire() == valeur):
                faites.append(cle)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return faites, raison


def corriger(cles, journal, en_plus=()):
    """Fait ces corrections. `en_plus` : d'autres demandes à glisser dans le même accord de Windows.

    Renvoie ([clés et demandes réussies], raison du refus de Windows ou "")."""
    avant, voulues = {}, {}
    for cle in cles:
        c = CORRECTIONS[cle]
        try:
            avant[cle] = c.lire()
            voulues[cle] = c.voulu(avant[cle]) if callable(c.voulu) else c.voulu
        except (OSError, ValueError, subprocess.SubprocessError):
            pass  # illisible : ne pas y toucher, on ne saurait pas revenir en arrière
    a_faire = {cle: v for cle, v in voulues.items() if avant[cle] != v}
    faites, raison = _appliquer(a_faire, en_plus)
    for cle in a_faire:
        if cle in faites or _a_change(cle, avant[cle]):  # fait à moitié, ou pas fini à temps : il faut pouvoir revenir
            retenir(cle, avant[cle], journal)
    return [x for x in (*voulues, *en_plus) if x in faites or x in voulues and x not in a_faire], raison


def _a_change(cle, avant):
    try:
        return CORRECTIONS[cle].lire() != avant
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def retenir(cle, avant, journal):
    """Garde ce qu'il y avait avant Vigie, pour pouvoir y revenir."""
    if cle == "petite_carte" and (deja := journal.reglages().get(f"avant_{cle}")):  # un jeu de plus : annuler rend aussi les précédents
        avant = "|".join(sorted({*deja.split("|"), *avant.split("|")} - {VIDE})) or VIDE
    journal.regler(f"avant_{cle}", avant)
    _dater(cle, journal)


def annuler(cles, journal):
    """Remet ce qu'il y avait avant Vigie. Renvoie ([clés revenues comme avant], raison du refus de Windows ou "")."""
    gardees = journal.reglages()
    faites, raison = _appliquer({cle: gardees[f"avant_{cle}"] for cle in cles if f"avant_{cle}" in gardees})
    for cle in faites:
        journal.regler(f"avant_{cle}", "")
        _dater(cle, journal)
    return [cle for cle in cles if cle in faites or f"avant_{cle}" not in gardees], raison


def _dater(cle, journal):
    if CORRECTIONS[cle].redemarrer:
        journal.regler(f"quand_{cle}", str(int(time.time())))


def faites(journal):
    """[clé] des corrections faites par Vigie, qu'on peut annuler."""
    gardees = journal.reglages()
    return [cle for cle in CORRECTIONS if f"avant_{cle}" in gardees]


def en_attente(journal, allume_s):
    """{clé} de ce qui a changé depuis le dernier démarrage, il y a `allume_s` secondes, et l'attend pour être suivi."""
    depuis, gardees = time.time() - allume_s, journal.reglages()
    return {cle for cle in CORRECTIONS if float(gardees.get(f"quand_{cle}", 0)) > depuis and attend(cle)}


def attend(cle):
    """Faut-il redémarrer pour que ça compte ? L'accord de compter les images attend, mais Vigie cesse dès qu'il est retiré."""
    return CORRECTIONS[cle].redemarrer and (cle != "images" or droits.bientot())


# ---------------------------------------------------------------- redémarrer


REDEMARRER = "Redémarrer", "faire:redemarrer\t0"


def redemarrer(oui):
    """Un premier clic prévient, le second redémarre. Sans forcer : un programme qui n'a pas enregistré son travail garde la main."""
    if not oui:
        return None, "Enregistre d'abord ton travail : tout va se fermer.", ("Redémarrer maintenant", "faire:redemarrer\t1")
    _commande("shutdown.exe", "/r", "/t", "0")
    return True, "Windows redémarre…"


def redemarrer_dans_le_bios():
    """(réussi, raison du refus)."""
    refusees, raison = en_administrateur([("bios", "oui")])
    return not refusees, raison


# ---------------------------------------------------------------- rythme de l'écran

GARDER_S = 15
_u = ctypes.WinDLL("user32")
_u.EnumDisplaySettingsW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
_u.ChangeDisplaySettingsExW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, wintypes.HWND, wintypes.DWORD, ctypes.c_void_p]
_a_garder = {}  # {écran: (réglage d'avant, minuteur)} : essais que personne n'a encore confirmés
_ESSAYER, _ENREGISTRER = 2, 1
_CHAMPS = 0x80000 | 0x100000 | 0x400000  # largeur, hauteur et rythme


def _souvenir(ecran):
    """Le nom sous lequel le journal garde son rythme d'avant."""
    return f"avant_ecran_{ecran.rpartition('DISPLAY')[2]}"


def _reglage(ecran):
    r = ctypes.create_string_buffer(220)
    struct.pack_into("<H", r, 68, 220)
    _exiger(_u.EnumDisplaySettingsW(ecran, 0xFFFFFFFF, r), "écran")
    struct.pack_into("<I", r, 72, _CHAMPS)
    return r


def _changer(ecran, reglage, options):
    return _u.ChangeDisplaySettingsExW(ecran, reglage, None, options, None) == 0


def essayer_rythme(ecran, hz):
    """Passe l'écran à ce rythme. Sans garder_rythme() à temps, il revient tout seul : l'image est peut-être illisible."""
    rendre_rythme(ecran)
    avant, voulu = _reglage(ecran), _reglage(ecran)
    struct.pack_into("<I", voulu, 184, hz)
    if not _changer(ecran, voulu, _ESSAYER) or not _changer(ecran, voulu, 0):
        return False
    minuteur = threading.Timer(GARDER_S + 3, rendre_rythme, [ecran])  # un peu après la fenêtre, au cas où elle ne répondrait plus
    minuteur.daemon = True
    _a_garder[ecran] = avant, minuteur
    minuteur.start()
    return True


def garder_rythme(ecran, journal):
    """Enregistre l'essai en cours ; faux s'il est déjà revenu en arrière."""
    avant, minuteur = _a_garder.pop(ecran, (None, None))
    if not avant:
        return False
    minuteur.cancel()
    if not _changer(ecran, _reglage(ecran), _ENREGISTRER):
        _changer(ecran, avant, 0)
        return False
    journal.regler(_souvenir(ecran), str(struct.unpack_from("<I", avant, 184)[0]))
    return True


def rendre_rythme(ecran):
    avant, minuteur = _a_garder.pop(ecran, (None, None))
    if avant:
        minuteur.cancel()
        _changer(ecran, avant, 0)


def rendre_les_essais():
    """Vigie se ferme : un rythme que personne n'a confirmé ne doit pas rester."""
    for ecran in list(_a_garder):
        rendre_rythme(ecran)


def ecrans_regles(journal):
    """{écran: images par seconde d'avant} de ceux que Vigie a accélérés."""
    return {rf"\\.\DISPLAY{cle.removeprefix('avant_ecran_')}": int(v) for cle, v in journal.reglages().items() if cle.startswith("avant_ecran_")}


def annuler_rythme(ecran, journal):
    hz = ecrans_regles(journal).get(ecran)
    if not hz:
        return False
    voulu = _reglage(ecran)
    struct.pack_into("<I", voulu, 184, hz)
    if not _changer(ecran, voulu, _ENREGISTRER):
        return False
    journal.regler(_souvenir(ecran), "")
    return True


if __name__ == "__main__":
    sys.exit(servir(sys.argv[sys.argv.index("--corriger") + 1 :]))
