"""Discord et les jeux ouverts : à quel serveur ils sont reliés, et comment il répond.

Windows donne sans privilège les connexions TCP de chaque programme et la liste des
jeux qu'il a reconnus. Les serveurs de partie passent en UDP : leur adresse n'est pas
visible, on mesure donc un autre serveur du même jeu.
"""

import ctypes
import functools
import os
import re
import socket
import struct
import time
import winreg
from collections import deque
from ctypes import wintypes
from pathlib import Path

from programmes import chemin_de, nom_lisible

JEUX_MAX = 2
ESSAIS_MAX = 4  # adresses essayées par programme
REESSAYER_S = 60  # programme dont aucun serveur ne répond
RECUL = 30  # mesures avant de juger un serveur
PERTES_NORMALES = 0.05  # au-delà, ce serveur ignore souvent les mesures : ne pas le juger
OUBLI = 600  # mauvaises mesures d'affilée : c'est devenu l'état normal de ce serveur
SUITE = 3  # mauvaises mesures d'affilée : une seule perte vient souvent du Wi-Fi
DOSSIERS_DE_JEUX = (
    *("\\steamapps\\common\\", "\\riot games\\", "\\epic games\\", "\\roblox\\versions\\"),
    *("\\ea games\\", "\\origin games\\", "\\ubisoft game launcher\\games\\", "\\xboxgames\\", "\\gog galaxy\\games\\"),
)
# Où Windows note les programmes qu'il lance.
LANCES = (r"Software\Classes\Local Settings\Software\Microsoft\Windows\Shell\MuiCache", r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Compatibility Assistant\Store")
_UNREAL = re.compile(r"\\([^\\]+)\\binaries\\win[^\\]*\\[^\\]+\.exe$", re.I)
_SANS_NOM = re.compile(r"-win(32|64|gdk)-shipping$|^(unreal|ue4)game$", re.I)  # ce qu'Unreal écrit quand le jeu ne s'est pas nommé
_ENVELOPPES = {"game", "content", "windows", "windowsnoeditor", "windowsclient"}  # entre le dossier du jeu et celui de son projet
_RANGEMENTS = {"games", "jeux", "mes jeux", "program files", "program files (x86)", "desktop", "bureau", "downloads", "téléchargements", "documents"}
NOMS_DE_CODE = {"swgame": "Star Wars Jedi"}  # {projet Unreal: jeu}, si rien d'autre ne dit son nom

_ip = ctypes.WinDLL("iphlpapi")


def publique(ip):
    a, b = (int(x) for x in ip.split(".")[:2])
    return not (a in (0, 10, 127) or a >= 224 or (a, b) in ((192, 168), (169, 254)) or (a == 172 and 16 <= b < 32) or (a == 100 and 64 <= b < 128))


def connexions():
    """{numéro de processus: {(adresse, port)}} des connexions TCP vers internet."""
    taille = wintypes.DWORD(0)
    _ip.GetExtendedTcpTable(None, ctypes.byref(taille), False, socket.AF_INET, 4, 0)
    taille.value += 4096  # de nouvelles connexions ont pu s'ouvrir entre les deux appels
    tampon = ctypes.create_string_buffer(taille.value)
    if _ip.GetExtendedTcpTable(tampon, ctypes.byref(taille), False, socket.AF_INET, 4, 0) != 0:
        return {}
    trouvees = {}
    for i in range(struct.unpack_from("<I", tampon)[0]):
        etat, _, _, adresse, port, numero = struct.unpack_from("<6I", tampon, 4 + 24 * i)
        ip = socket.inet_ntoa(struct.pack("<I", adresse))
        if etat == 5 and publique(ip):
            trouvees.setdefault(numero, set()).add((ip, socket.ntohs(port & 0xFFFF)))
    return trouvees


def jeux_connus():
    """Chemins, en minuscules, des jeux reconnus par Windows."""
    chemins = set()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore\Children") as racine:
            for i in range(winreg.QueryInfoKey(racine)[0]):
                with winreg.OpenKey(racine, winreg.EnumKey(racine, i)) as jeu:
                    try:
                        chemins.add(winreg.QueryValueEx(jeu, "MatchedExeFullPath")[0].lower())
                    except OSError:
                        pass  # fiche sans chemin
    except OSError:
        pass
    return chemins


def programmes_vus():
    """Chemins, en minuscules, des programmes que Windows a déjà lancés ou reconnus comme des jeux ; certains n'existent plus."""
    chemins = jeux_connus()
    for cle in LANCES:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, cle) as lances:
                for i in range(winreg.QueryInfoKey(lances)[1]):
                    if m := re.match(r"[a-z]:\\.*?\.exe", winreg.EnumValue(lances, i)[0].lower()):
                        chemins.add(m[0])
        except OSError:
            pass
    return chemins


def projet_unreal(chemin):
    """Le projet d'un jeu Unreal, d'après la place de son programme (« Projet\\Binaries\\Win64 »), sinon ""."""
    m = _UNREAL.search(chemin)
    outil = any(x in chemin.lower() for x in ("\\engine\\", "\\launcher\\portal\\"))  # communs à tous ces jeux ; le lanceur d'Epic
    return m[1] if m and not outil else ""


@functools.lru_cache(maxsize=1024)
def moteur_de_jeu(chemin):
    """Un jeu installé n'importe où se reconnaît à son moteur, Unreal ou Unity."""
    dossier, nom = os.path.split(chemin)
    return bool(projet_unreal(chemin)) or os.path.isdir(rf"{dossier}\{nom[:-4]}_Data") and os.path.exists(rf"{dossier}\UnityPlayer.dll")


def nom_du_jeu(chemin):
    """Celui de sa fiche ; à défaut, celui de son dossier : un programme Unreal porte souvent un nom de code."""
    nom, projet = nom_lisible(chemin), projet_unreal(chemin)
    if not projet or not (_SANS_NOM.search(nom) or nom.lower() == projet.lower()):
        return nom
    for dossier in Path(os.path.realpath(chemin)).parents[3:]:  # avec ses majuscules, que les listes de Windows n'ont pas
        if dossier.name.lower() not in _ENVELOPPES:
            if dossier.name and dossier.name.lower() not in _RANGEMENTS:
                return dossier.name
            break
    return NOMS_DE_CODE.get(projet.lower(), projet)


def nom_service(chemin, jeux):
    """Nom à afficher si ce programme est à suivre, sinon None."""
    bas = chemin.lower()
    if bas.endswith("\\discord.exe"):
        return "Discord"
    if "\\roblox" in bas and bas.endswith("playerbeta.exe"):
        return "Roblox"
    if bas.endswith("\\javaw.exe") and bas in jeux:
        return "Minecraft (Java)"
    if bas in jeux or any(d in bas for d in DOSSIERS_DE_JEUX) or moteur_de_jeu(chemin):
        return nom_du_jeu(chemin)
    return None


class Service:
    def __init__(self, nom, ip):
        self.nom, self.ip = nom, ip
        self.temps = deque(maxlen=120)
        self.suite = 0

    def ajouter(self, ms):
        """Note un temps de réponse ; renvoie True si ce serveur rame vraiment."""
        connus = [v for v in self.temps if v is not None]
        fiable = len(self.temps) >= RECUL and len(connus) >= (1 - PERTES_NORMALES) * len(self.temps)
        mauvais = False
        if fiable:
            habituel = sorted(connus)[len(connus) // 2]  # un serveur lointain est lent d'habitude
            mauvais = ms is None or ms > max(2 * habituel, habituel + 80)
        self.suite = self.suite + 1 if mauvais else 0
        if not mauvais:  # une panne ne doit pas devenir l'habitude
            self.temps.append(ms)
        elif self.suite >= OUBLI:
            self.temps.clear()
        return self.suite >= SUITE


class Services:
    def __init__(self, ping):
        self.ping = ping
        self.actuels = {}  # nom : Service
        self.muets = {}  # nom : heure du dernier essai sans réponse
        self.chemins = {}
        self.jeux, self.jeux_lus = set(), 0.0

    def chercher(self):
        """À appeler de temps en temps : suit les programmes ouverts et leurs serveurs."""
        maintenant = time.monotonic()
        if not self.jeux_lus or maintenant - self.jeux_lus > 300:
            self.jeux, self.jeux_lus = jeux_connus(), maintenant
        ouvertes = connexions()
        self.chemins = {n: self.chemins.get(n) or chemin_de(n) for n in ouvertes}
        candidats = {}
        for numero, adresses in ouvertes.items():
            nom = nom_service(self.chemins[numero], self.jeux)
            if nom:
                candidats.setdefault(nom, set()).update(adresses)
        suivis = {}
        for nom in sorted(candidats, key=lambda n: (n != "Discord", n not in self.actuels, n)):
            if len(suivis) - ("Discord" in suivis) >= JEUX_MAX:
                break
            service = self.actuels.get(nom)
            if service and any(ip == service.ip for ip, _ in candidats[nom]):
                suivis[nom] = service
            elif maintenant - self.muets.get(nom, -REESSAYER_S) >= REESSAYER_S:
                # Les ports inhabituels d'abord : le web (443, 80) sert surtout aux à-côtés.
                ordre = sorted(candidats[nom], key=lambda a: (a[1] in (443, 80), a))
                adresses = list(dict.fromkeys(ip for ip, _ in ordre))[:ESSAIS_MAX]
                ip = next((x for x in adresses if self.ping(x) is not None), None)
                if ip:
                    suivis[nom] = Service(nom, ip)
                else:
                    self.muets[nom] = maintenant
        self.actuels = suivis
