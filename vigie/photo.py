"""Les réglages du PC qui changent les images par seconde, notés avec chaque partie pour pouvoir comparer (comparaison.py)."""

import ctypes
import json
import os
import struct
import winreg
from datetime import datetime

import apart
import bascules
from performances import CarteGraphique
from priorites import AUTO, COUPE, TOUJOURS


NVML = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvml.dll")  # vient avec le pilote NVIDIA


def registre(chemin, nom):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, chemin) as cle:
            return winreg.QueryValueEx(cle, nom)[0]
    except OSError:
        return None


def nvidia():
    """Ce que le pilote NVIDIA dit de la carte ; {} sans carte NVIDIA. Demandé à part : il occupe 20 Mo, et ne les rend qu'à la fin du programme."""
    return (os.path.exists(NVML) and apart.demander("photo")) or {}


def repondre():
    """Le programme à part."""
    n = ctypes.WinDLL(NVML)
    carte = ctypes.c_void_p()
    if n.nvmlInit_v2() != 0 or n.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(carte)) != 0:
        return {}

    def lire(nom, combien=1, genre=ctypes.c_uint):
        valeurs = (genre * combien)()
        try:
            return valeurs[0] if getattr(n, f"nvmlDeviceGet{nom}")(carte, valeurs) == 0 else None
        except AttributeError:
            return None

    film, ecoule = ctypes.c_uint(), ctypes.c_uint()
    n.nvmlDeviceGetEncoderUtilization(carte, ctypes.byref(film), ctypes.byref(ecoule))
    return {
        "generation": lire("Architecture"),
        "fenetre_mo": (lire("BAR1MemoryInfo", 3, ctypes.c_ulonglong) or 0) >> 20,
        "memoire_mo": (lire("MemoryInfo", 3, ctypes.c_ulonglong) or 0) >> 20,
        "voies": lire("CurrPcieLinkWidth"),
        "watts": lire("PowerManagementLimit"),
        "watts_origine": lire("PowerManagementDefaultLimit"),
        "film": film.value,
    }


def carte():
    """{"nom", "planification" : (possible, active), "pilote" : âge en jours, "version" : du pilote}."""
    c = CarteGraphique()
    caps = c._demander(c.poignee, 70, 4) if c.poignee is not None else None  # KMTQAITYPE_WDDM_2_7_CAPS
    bits = struct.unpack("<I", caps)[0] if caps else 0
    nom = c.nom
    c.fermer()
    age = version = None
    for i in range(10):
        cle = rf"SYSTEM\CurrentControlSet\Control\Class\{{4d36e968-e325-11ce-bfc1-08002be10318}}\{i:04}"
        if nom and registre(cle, "DriverDesc") == nom:
            version = registre(cle, "DriverVersion")
            try:
                age = (datetime.now() - datetime.strptime(registre(cle, "DriverDate") or "", "%m-%d-%Y")).days
            except ValueError:
                pass
    return {"nom": nom, "planification": (bool(bits & 1), bool(bits & 2)), "pilote": age, "version": version}


def table_du_bios():
    """Ce que le BIOS décrit du PC (SMBIOS), à découper avec fiches_du_bios()."""
    noyau = ctypes.WinDLL("kernel32")
    taille = noyau.GetSystemFirmwareTable(0x52534D42, 0, None, 0)
    tampon = ctypes.create_string_buffer(max(taille, 1))
    noyau.GetSystemFirmwareTable(0x52534D42, 0, tampon, taille)
    return tampon.raw[8:]


def fiches_du_bios(table, genre):
    """Les octets de chaque fiche de ce genre : 3 pour le châssis, 17 pour une barrette de mémoire ou son emplacement vide."""
    i = 0
    while i + 4 <= len(table):
        longueur = table[i + 1]
        if longueur < 4:
            break
        if table[i] == genre and i + longueur <= len(table):
            yield table[i : i + longueur]
        fin = table.find(b"\0\0", i + longueur)
        if fin < 0:
            break
        i = fin + 2


def vitesse_memoire(table=None):
    """Vitesse réelle de la barrette la plus lente, d'après le BIOS ; None s'il ne la donne pas."""
    vitesses = [struct.unpack_from("<H", x, 32)[0] for x in fiches_du_bios(table_du_bios() if table is None else table, 17) if len(x) >= 34]
    return min((v for v in vitesses if 0 < v < 0xFFFF), default=None)


def ecran():
    """« 2560x1440@144 » : le réglage du bureau, qu'un jeu en plein écran ne change pas."""
    tampon = ctypes.create_string_buffer(220)
    struct.pack_into("<H", tampon, 68, 220)
    if not ctypes.WinDLL("user32").EnumDisplaySettingsW(None, ctypes.c_uint(0xFFFFFFFE), tampon):
        return None
    _, largeur, hauteur, _, hz = struct.unpack_from("<5I", tampon, 168)
    return f"{largeur}x{hauteur}@{hz}"


def image(reglages, chemin):
    """Ce que Vigie a changé dans les réglages de ce jeu : « equilibre+taille », ou « origine ». `chemin` : de son programme."""
    siens = (json.loads(v) for cle, v in reglages.items() if cle.startswith("jeu_"))
    return "+".join(choix for choix, ou, *_ in siens if ou in chemin.lower()) or "origine"


def prendre(surveillance, chemin=""):
    """« priorite=1 memoire=3600 … » ; ce qui n'a pas pu être lu n'y est pas. `chemin` : du programme du jeu."""
    nv, c = nvidia(), carte()
    possible, active = c["planification"]
    vus = {
        "priorite": int(surveillance.priorites.actif),
        "energie": {COUPE: 0, AUTO: "auto", TOUJOURS: 1}.get(surveillance.energie.choix),  # avant la 3.12, 1 voulait déjà dire « à chaque partie »
        **{x: int(bascules.bon(x)) for x in ("fenetre", "modejeu", "enregistrement", "transparence")},
        "ecran": ecran(),
        "memoire": vitesse_memoire(),
        "bar": int(nv["fenetre_mo"] > 256) if nv.get("fenetre_mo") else None,
        "watts": nv["watts"] // 1000 if nv.get("watts") else None,
        "planification": int(active) if possible else None,
        "pilote": c["version"],
        "image": image(surveillance.journal.reglages(), chemin),
    }
    return " ".join(f"{k}={v}" for k, v in vus.items() if v is not None)
