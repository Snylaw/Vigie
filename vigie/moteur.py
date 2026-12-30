"""Mesures réseau, diagnostic et journaux (Windows, bibliothèque standard seule)."""

import csv
import ctypes
import os
import queue
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import traceback
import winreg
from collections import Counter, deque
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

from bande import Bande
from performances import Parties, Processeur, Sonde
from priorites import Energie, Priorites
from programmes import INCONNU, Programmes
from services import Services
from wifi import Carte, demandeur, en_appel, localisation

CIBLES_INTERNET = ("8.8.8.8", "9.9.9.9")
DELAI_PING_MS = 900
PAS_MS = 500  # Windows compte l'attente d'une réponse par pas de cette durée, et arrondit en dessous
RELAIS = 11013  # statut Windows : « arrêté à ce relais », la réponse attendue avec un ttl
BOX_LENTE_MS = 100  # réponse de la box au-delà : liaison locale en difficulté
INTERNET_LENT_MS = 150  # temps ajouté après la box au-delà : ligne en difficulté
FENETRE = 10  # mesures regardées pour ouvrir ou fermer un incident
MAUVAISES_POUR_OUVRIR = 3
VEILLE_S = 10  # trou entre deux mesures : le PC dormait, ce n'est pas une coupure
GRACE_REVEIL_S = 15
DEBIT_POSSIBLE = 5000  # Mbit/s : au-delà, le relevé est faux
ATTENTE_DEPART_S = 60  # au démarrage de Windows, le Wi-Fi arrive après l'outil
PC_CHARGE_RECU, PC_CHARGE_ENVOYE = 20, 5  # Mbit/s : assez pour gêner le reste

OK, LOCAL, LIGNE, DNS, SERVICE = "ok", "local", "ligne", "dns", "service"
CAUSES = {
    LOCAL: "Wi-Fi / box",
    LIGNE: "Ligne internet",
    DNS: "DNS (noms de sites)",
    SERVICE: "Un seul service",
}


def nombre(x):
    return f"{x:.1f}".replace(".", ",") if x < 10 else str(round(x))


ACCES, OPERATEUR, LOIN = "entre box et opérateur", "chez l'opérateur", "au-delà de l'opérateur"
RELAIS_LENT_MS = 100
REFAIRE_TRAJET_S = 1800
CALME_S, CALME_RECU, CALME_ENVOYE = 10, 10, 2  # secondes, Mbit/s : ni gros téléchargement, ni stream
RELANCE_S = 5  # avant de reprendre la surveillance après une erreur imprévue
DATE = re.compile(r"\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01]) ([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?")  # comme l'écrit le journal
RECHERCHE_MAX_S = 10  # au-delà, une recherche de réseaux n'explique plus un incident


# ---------------------------------------------------------------- mesures


class _Options(ctypes.Structure):
    _fields_ = [
        ("ttl", ctypes.c_ubyte),
        ("tos", ctypes.c_ubyte),
        ("flags", ctypes.c_ubyte),
        ("taille", ctypes.c_ubyte),
        ("donnees", ctypes.c_void_p),
    ]


class _Reponse(ctypes.Structure):
    _fields_ = [
        ("adresse", wintypes.DWORD),
        ("statut", wintypes.DWORD),
        ("duree", wintypes.DWORD),
        ("taille", wintypes.WORD),
        ("reserve", wintypes.WORD),
        ("donnees", ctypes.c_void_p),
        ("options", _Options),
    ]


_ip = ctypes.WinDLL("iphlpapi", use_last_error=True)
_u = ctypes.WinDLL("user32")
_ip.IcmpCreateFile.restype = wintypes.HANDLE
_ip.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
_ip.IcmpSendEcho.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    ctypes.c_char_p,
    wintypes.WORD,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
]
_ip.IcmpSendEcho.restype = wintypes.DWORD


def _adresse(ip):
    return struct.unpack("<I", socket.inet_aton(ip))[0]


def echo(ip, delai_ms=DELAI_PING_MS, ttl=None):
    """(statut, adresse qui répond, ms), ou None après `delai_ms`. Avec `ttl`, le paquet s'arrête à ce relais."""
    if not ip:
        return None
    # Un pas de plus : le premier est déjà entamé. Avec 900 ms, Windows n'attendait que de 0 à 500 ms selon l'instant de l'envoi.
    attente = (-(-delai_ms // PAS_MS) + 1) * PAS_MS
    poignee = _ip.IcmpCreateFile()
    if poignee in (None, wintypes.HANDLE(-1).value):
        return None
    try:
        donnees = b"vigie"
        taille = ctypes.sizeof(_Reponse) + len(donnees) + 64
        tampon = ctypes.create_string_buffer(taille)
        options = ctypes.byref(_Options(ttl=ttl)) if ttl else None
        if not _ip.IcmpSendEcho(poignee, _adresse(ip), donnees, len(donnees), options, tampon, taille, attente):
            return None
        reponse = _Reponse.from_buffer(tampon)
        if reponse.duree > delai_ms:
            return None
        return reponse.statut, socket.inet_ntoa(struct.pack("<I", reponse.adresse)), reponse.duree
    finally:
        _ip.IcmpCloseHandle(poignee)


def ping(ip, ttl=None):
    """Temps de réponse en ms (du relais n° `ttl` s'il est donné), ou None si perdu."""
    reponse = echo(ip, ttl=ttl)
    if reponse and (reponse[0] == 0 or (ttl and reponse[0] == RELAIS)):
        return reponse[2]
    return None


def en_meme_temps(fonction, demandes, delai=None):
    """fonction(*demande) pour chaque demande, en parallèle. Avec `delai` (s), None à la place de celles qui durent plus longtemps."""
    resultats = [None] * len(demandes)

    def un(i):
        resultats[i] = fonction(*demandes[i])

    fils = [threading.Thread(target=un, args=(i,), daemon=True) for i in range(1 if delai is None else 0, len(demandes))]
    limite = time.monotonic() + (delai or 0)
    for fil in fils:
        fil.start()
    if delai is None:
        un(0)
    for fil in fils:
        fil.join(None if delai is None else max(0, limite - time.monotonic()))
    return list(resultats)  # une copie : les retardataires finiront plus tard


def tracer(cible):
    """(cible, numéros des relais qui répondent après la box, numéro d'arrivée), ou None."""
    relais, arrivee = set(), None
    for _ in range(3):
        reponses = en_meme_temps(lambda ttl: echo(cible, ttl=ttl), [(ttl,) for ttl in range(2, 21)])
        for ttl, reponse in enumerate(reponses, 2):
            if reponse and reponse[0] == 0:
                arrivee = min(arrivee or ttl, ttl)
            elif reponse and reponse[0] == RELAIS:
                relais.add(ttl)
    return (cible, sorted(r for r in relais if r < arrivee), arrivee) if arrivee else None


def localiser(trajets, bons):
    """Où ça coupe. `trajets` : résultats de tracer ; `bons` : pour chacun, ses relais qui répondent bien."""
    if not any(relais for _, relais, _ in trajets):
        return None
    if not any(bons):
        return ACCES
    for (_, relais, arrivee), ok in zip(trajets, bons):
        # Le dernier relais avant l'arrivée répond : tout l'opérateur est donc traversé.
        if len(relais) >= 2 and arrivee - relais[-1] <= 2 and relais[-1] in ok:
            return LOIN
    return OPERATEUR


def _interface(index):
    """MIB_IFROW : le nom (512 octets), puis l'index, le type et les compteurs."""
    ligne = ctypes.create_string_buffer(1024)
    struct.pack_into("<I", ligne, 512, index)
    return ligne if _ip.GetIfEntry(ligne) == 0 else None


def passerelle():
    """(adresse de la box, « Wi-Fi » / « Câble » / « Autre », n° d'interface), ou trois None."""
    route = (wintypes.DWORD * 14)()
    if _ip.GetBestRoute(wintypes.DWORD(_adresse(CIBLES_INTERNET[0])), 0, route) != 0 or not route[3]:
        return None, None, None
    ligne = _interface(route[4])
    genre = struct.unpack_from("<I", ligne, 516)[0] if ligne else None
    liaison = {71: "Wi-Fi", 6: "Câble"}.get(genre, "Autre")
    return socket.inet_ntoa(struct.pack("<I", route[3])), liaison, route[4]


def octets(index):
    """(reçus, envoyés) par le PC, compteurs 32 bits qui repassent par zéro."""
    ligne = _interface(index) if index is not None else None
    if not ligne:
        return None
    return struct.unpack_from("<I", ligne, 552)[0], struct.unpack_from("<I", ligne, 576)[0]


def debits(avant, apres, secondes):
    """(reçu, envoyé) en Mbit/s entre deux relevés de compteurs."""
    if not avant or not apres or secondes < 0.2:
        return 0.0, 0.0
    recu, envoye = ((b - a) % 2**32 * 8 / 1e6 / secondes for a, b in zip(avant, apres))
    # Une perte du Wi-Fi remet les compteurs à zéro : l'écart n'a alors aucun sens.
    return (0.0, 0.0) if max(recu, envoye) > DEBIT_POSSIBLE else (recu, envoye)


def serveur_dns():
    """Premier serveur DNS IPv4 configuré dans Windows, ou None."""
    taille = wintypes.ULONG(0)
    _ip.GetNetworkParams(None, ctypes.byref(taille))
    if not taille.value:
        return None
    tampon = ctypes.create_string_buffer(taille.value)
    if _ip.GetNetworkParams(tampon, ctypes.byref(taille)) != 0:
        return None
    # FIXED_INFO : deux noms de 132 octets, un pointeur, puis la liste
    # (pointeur suivant, adresse en texte sur 16 octets).
    pointeur = ctypes.sizeof(ctypes.c_void_p)
    debut = 264 + 2 * pointeur
    return tampon.raw[debut : debut + 16].split(b"\0")[0].decode("ascii", "ignore") or None


def test_dns(serveur, nom="www.orange.fr", delai=2.0):
    """True si le serveur DNS répond, quelle que soit sa réponse."""
    if not serveur:
        return None
    numero = int.from_bytes(os.urandom(2))
    question = b"".join(bytes([len(p)]) + p.encode() for p in nom.split(".")) + b"\0"
    paquet = struct.pack(">6H", numero, 0x0100, 1, 0, 0, 0) + question + struct.pack(">2H", 1, 1)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(delai)
            s.connect((serveur, 53))
            s.send(paquet)
            return s.recv(1024)[:2] == paquet[:2]
    except OSError:
        return False


def _champs(lignes):
    champs = {}
    for ligne in lignes:
        cle, sep, valeur = ligne.partition(":")
        if sep:
            champs.setdefault(re.sub(r" \d+$", "", cle.strip().lower()), " ".join(valeur.split()))
    signal = re.search(r"\d+", champs.get("signal", ""))
    canal = re.search(r"\d+", champs.get("canal") or champs.get("channel") or "")
    numero = int(canal.group()) if canal else None
    bande = champs.get("bande") or champs.get("band")
    if not bande and numero:  # Windows 10 ne donne que le canal
        bande = "2,4 GHz" if numero <= 14 else "5 GHz"
    return {
        "ssid": champs.get("ssid", ""),
        "bssid": champs.get("bssid", "").lower(),
        "signal": int(signal.group()) if signal else None,
        "bande": (bande or "").replace("2.4", "2,4"),
        "canal": numero,
        "radio": champs.get("type de radio") or champs.get("radio type") or "",
        "carte": champs.get("description", ""),
    }


def identifiant(index):
    """Le GUID, en 16 octets, de l'interface n° `index` ; None si Windows ne le connaît pas."""
    numero, guid = ctypes.c_uint64(), ctypes.create_string_buffer(16)
    if index is None or _ip.ConvertInterfaceIndexToLuid(wintypes.DWORD(index), ctypes.byref(numero)) != 0:
        return None
    return guid.raw if _ip.ConvertInterfaceLuidToGuid(ctypes.byref(numero), guid) == 0 else None


def _en_lettres(guid):
    a, b, c, fin = struct.unpack("<IHH8s", guid)
    return f"{a:08x}-{b:04x}-{c:04x}-{fin[:2].hex()}-{fin[2:].hex()}"


def lire_netsh(texte, guid=None):
    """Réseau connecté, d'après « netsh wlan show interfaces » (None si déconnecté).

    Un PC peut avoir plusieurs cartes Wi-Fi, chacune sur son réseau : `guid` désigne celle qui mène à internet.
    """
    cartes = re.split(r"\n\s*\n", texte.replace("\r", ""))  # un paragraphe par carte
    siennes = [x for x in cartes if guid and _en_lettres(guid) in x.lower()]
    lues = [_champs(x.splitlines()) for x in siennes or cartes]
    return next((x for x in lues if x["ssid"]), None)


def lire_voisins(texte):
    """Une entrée par émetteur, d'après « netsh wlan show networks mode=bssid »."""
    voisins = []
    for bloc in re.split(r"(?m)^(?=SSID \d+)", texte)[1:]:
        entete, *emetteurs = re.split(r"(?m)^(?=\s+BSSID \d+)", bloc)
        ssid = _champs(entete.splitlines())["ssid"]
        voisins += [{**_champs(e.splitlines()), "ssid": ssid} for e in emetteurs]
    return voisins


def _netsh(*arguments):
    try:
        sortie = subprocess.run(
            ["netsh", "wlan", "show", *arguments],
            capture_output=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    return sortie.decode("oem", "replace")


def info_wifi(guid=None):
    """Réseau connecté de cette carte, None si déconnecté, False si Windows n'a pas répondu."""
    texte = _netsh("interfaces")
    # Sans carte décrite (« GUID »), c'est un refus de Windows, pas une déconnexion.
    return False if texte is None or "GUID" not in texte else lire_netsh(texte, guid)


def wifi_sans_nom(radio):
    """Comme info_wifi(), d'après Carte.radio() : depuis Windows 11 24H2, netsh refuse tout quand la localisation est coupée."""
    if not radio:
        return radio
    canal, force = radio
    # 5 et 6 GHz ont leurs propres numéros, sauf quelques-uns en commun : le 6 GHz est alors de loin le plus rare.
    bande = "2,4 GHz" if canal <= 14 else "6 GHz" if canal % 4 == 1 and not 149 <= canal <= 177 else "5 GHz"
    signal = None if force is None else max(0, min(100, 2 * (force + 100)))  # la même échelle que Windows
    return {"ssid": "", "bssid": "", "signal": signal, "bande": bande, "canal": canal, "radio": "", "carte": ""}


def voisins_wifi():
    return lire_voisins(_netsh("networks", "mode=bssid") or "")


def _memoire():
    """Part de la mémoire du PC utilisée, en %."""
    return etat_memoire()[0]


def etat_memoire():
    """(% utilisé, Go en tout)."""
    etat = ctypes.create_string_buffer(struct.pack("<II", 64, 0), 64)
    ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(etat)
    return struct.unpack_from("<I", etat, 4)[0], struct.unpack_from("<Q", etat, 8)[0] / 2**30


# ---------------------------------------------------------------- diagnostic


# Classes écrites à la main : le module dataclasses coûte à lui seul 1,5 Mo de mémoire.
class Mesure:
    __slots__ = ("t", "box", "internet", "dns", "liaison", "signal", "deconnecte", "recu", "envoye", "programme", "operateur", "lieu", "services", "rame", "processeur", "memoire", "pc", "jeu")

    def __init__(self, t, box, internet, dns=None, liaison="", signal=None):
        self.t = t
        self.box = box  # ms, ou None si perdu
        self.internet = internet
        self.dns = dns
        self.liaison = liaison
        self.signal = signal
        self.deconnecte = False  # Windows n'était plus relié au Wi-Fi
        self.recu = self.envoye = 0.0  # trafic du PC, en Mbit/s
        self.programme = None  # (nom, Mbit/s) du plus gourmand
        self.operateur = False  # ms jusqu'au premier équipement après la box ; None : perdu, False : pas mesuré
        self.lieu = None  # ACCES, OPERATEUR ou LOIN pendant une panne de ligne
        self.services = {}  # nom : ms, ou None si perdu
        self.rame = None  # nom du service qui rame alors que le reste va bien
        self.processeur = self.memoire = 0  # occupation du PC, en %
        self.pc = None  # performances.Etat, pendant un jeu ou quand l'écran Performances est ouvert
        self.jeu = None  # nom du jeu au premier plan

    @property
    def pc_charge(self):
        return self.recu >= PC_CHARGE_RECU or self.envoye >= PC_CHARGE_ENVOYE

    @property
    def net(self):
        """Meilleur temps vers internet : un seul site muet n'est pas une panne."""
        recus = [v for v in self.internet if v is not None]
        return min(recus) if recus else None


def classer(m):
    """(état, réponse perdue ?) d'une mesure."""
    if m.box is None and m.net is None:
        return LOCAL, True
    if m.box is not None and m.box >= BOX_LENTE_MS:
        return LOCAL, False
    if m.net is None:
        return LIGNE, True
    # Box muette alors qu'internet répond : elle a seulement ignoré le ping.
    if m.net - (m.box or 0) >= INTERNET_LENT_MS:
        return LIGNE, False
    if m.dns is False:
        return DNS, True
    if m.rame:
        return SERVICE, m.services.get(m.rame) is None
    return OK, False


class Incident:
    def __init__(self, premiere):
        self.debut = self.fin = premiere.t
        self.liaison = premiere.liaison
        self.signal = premiere.signal
        self.etats = Counter()
        self.pertes = self.pire = self.charge = 0
        self.deconnecte = False
        self.recherche = ""  # la carte Wi-Fi cherchait d'autres réseaux : le programme en cause, ou « oui »
        self.lieux = Counter()
        self.services = Counter()
        self.programmes = {}  # nom : débits relevés pendant l'incident

    def ajouter(self, m, etat, perdue):
        if m.lieu:
            self.lieux[m.lieu] += 1
        if etat == SERVICE:
            self.services[m.rame] += 1
            self.pire = max(self.pire, m.services.get(m.rame) or 0)
        if m.programme:
            self.programmes.setdefault(m.programme[0], []).append(m.programme[1])
        self.fin = m.t
        self.etats[etat] += 1
        self.pertes += perdue
        self.charge += m.pc_charge
        self.deconnecte |= m.deconnecte
        self.pire = max(self.pire, m.box or 0, m.net or 0)

    @property
    def programme(self):
        """(nom, débit moyen) du plus gourmand, ou None."""
        if not self.programmes:
            return None
        # Les premières secondes sont souvent « non identifiées » : un vrai nom passe devant.
        nom, debits = max(self.programmes.items(), key=lambda x: (x[0] != INCONNU, sum(x[1])))
        return nom, sum(debits) / len(debits)

    @property
    def lieu(self):
        """Où ça coupe (ligne), ou quel service rame."""
        lieux = {LIGNE: self.lieux, SERVICE: self.services}.get(self.cause)
        return lieux.most_common(1)[0][0] if lieux else None

    @property
    def cause(self):
        # À égalité, la liaison locale l'emporte : elle perturbe tout ce qui suit.
        return max((LOCAL, LIGNE, DNS, SERVICE), key=lambda e: self.etats[e])

    @property
    def nature(self):
        return "Coupure" if self.pertes * 2 >= sum(self.etats.values()) else "Ralentissement"

    @property
    def pc_charge(self):
        return self.charge * 2 >= sum(self.etats.values())

    @property
    def duree(self):
        return max(1, round(self.fin - self.debut) + 1)


class Detecteur:
    """Ouvre un incident à 3 mauvaises mesures sur 10, le ferme après 10 bonnes."""

    def __init__(self):
        self.fenetre = deque(maxlen=FENETRE)
        self.incident = None

    def ajouter(self, m):
        """Renvoie l'incident qui vient de se terminer, sinon None."""
        etat, perdue = classer(m)
        self.fenetre.append((m, etat, perdue))
        if self.incident:
            if etat != OK:
                self.incident.ajouter(m, etat, perdue)
            elif len(self.fenetre) == FENETRE and all(e == OK for _, e, _ in self.fenetre):
                return self.interrompre()
            return None
        mauvaises = [x for x in self.fenetre if x[1] != OK]
        if len(mauvaises) >= MAUVAISES_POUR_OUVRIR:
            premiere = mauvaises[0][0]
            self.incident = Incident(premiere)
            for x in mauvaises:
                self.incident.ajouter(*x)
        return None

    def interrompre(self):
        """Termine l'incident en cours (fin normale, veille du PC ou fermeture)."""
        fini, self.incident = self.incident, None
        self.fenetre.clear()
        return fini


# ---------------------------------------------------------------- journaux


class Journal:
    """incidents.csv, et un fichier par jour avec une ligne par minute."""

    ENTETE_INCIDENTS = ["début", "fin", "durée (s)", "nature", "cause", "pire temps (ms)", "liaison", "signal (%)", "Wi-Fi coupé", "PC chargé", "programme", "programme (Mbit/s)", "lieu", "recherche Wi-Fi"]
    ENTETE_MINUTES = [
        "minute",
        "box médiane (ms)",
        "box max (ms)",
        "box pertes",
        "internet médiane (ms)",
        "internet max (ms)",
        "internet pertes",
        "mesures",
        "liaison",
        "signal (%)",
        "PC reçu (Mbit/s)",
        "PC envoyé (Mbit/s)",
    ]
    ENTETE_LAGS = ["heure", "cause", "liaison", "explication"]
    ENTETE_ESSAIS = ["début", "fin", "quoi", "liaison avant"]
    ENTETE_TESTS = [
        "date",
        "liaison",
        "signal (%)",
        "descente (Mbit/s)",
        "montée (Mbit/s)",
        "box repos (ms)",
        "internet repos (ms)",
        "box en descente (ms)",
        "internet en descente (ms)",
        "box en montée (ms)",
        "internet en montée (ms)",
    ]

    def __init__(self, dossier):
        self.dossier = Path(dossier)
        self.dossier.mkdir(parents=True, exist_ok=True)
        self.attente = []  # lignes refusées (fichier ouvert dans Excel), réessayées ensuite
        self.minute = None
        self.mesures = []
        self.verrou = threading.Lock()  # les réglages s'écrivent depuis plusieurs fils
        self.choix = None  # les réglages, une fois lus
        self.erreurs = set()  # déjà notées
        self._mettre_a_niveau()

    def _mettre_a_niveau(self):
        """Les premières versions écrivaient moins de colonnes et « Livebox » au lieu de « box »."""
        chemin = self.dossier / "incidents.csv"
        try:
            entete, *lignes = chemin.read_text("utf-8-sig").splitlines()
            if entete != ";".join(self.ENTETE_INCIDENTS):
                lignes = [x.replace(";Wi-Fi / Livebox;", f";{CAUSES[LOCAL]};") for x in lignes]
                nouveau = chemin.with_suffix(".tmp")
                nouveau.write_text("\n".join([";".join(self.ENTETE_INCIDENTS), *lignes, ""]), "utf-8-sig")
                nouveau.replace(chemin)
        except (OSError, ValueError):
            pass  # absent, vide ou ouvert ailleurs
        # Les images par seconde sont arrivées en 3.0 : deux colonnes de plus, à la fin.
        chemin = self.dossier / "parties.csv"
        try:
            entete, reste = chemin.read_text("utf-8-sig").split("\n", 1)
            if entete != ";".join(Parties.ENTETE) and ";".join(Parties.ENTETE).startswith(entete):
                nouveau = chemin.with_suffix(".tmp")
                nouveau.write_text(";".join(Parties.ENTETE) + "\n" + reste, "utf-8-sig")
                nouveau.replace(chemin)
        except (OSError, ValueError):
            pass

    def _ecrire(self, nom, entete, ligne):
        with self.verrou:  # le fil des mesures et celui de la fenêtre écrivent tous les deux
            self.attente.append((nom, entete, ligne))
            restent = []
            for nom, entete, ligne in self.attente:
                chemin = self.dossier / nom
                try:
                    nouveau = not chemin.exists()
                    with chemin.open("a", newline="", encoding="utf-8-sig" if nouveau else "utf-8") as f:
                        sortie = csv.writer(f, delimiter=";")
                        if nouveau:
                            sortie.writerow(entete)
                        sortie.writerow(ligne)
                except OSError:
                    restent.append((nom, entete, ligne))
            self.attente = restent[-5000:]

    def incident(self, i):
        self._ecrire("incidents.csv", self.ENTETE_INCIDENTS, list(self.fiche(i).values()))

    def fiche(self, i):
        """L'incident tel qu'il est écrit dans incidents.csv."""

        def heure(t):
            return datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S")

        nom, debit = i.programme or ("", None)
        valeurs = [
            heure(i.debut),
            heure(i.fin),
            i.duree,
            i.nature,
            CAUSES[i.cause],
            i.pire or "",
            i.liaison,
            i.signal or "",
            "oui" if i.deconnecte else "non",
            "oui" if i.pc_charge else "non",
            nom,
            nombre(debit) if nom else "",
            i.lieu or "",
            i.recherche,
        ]
        return dict(zip(self.ENTETE_INCIDENTS, map(str, valeurs)))

    def lag(self, fiche):
        """Un lag signalé à la main."""
        self._ecrire("lags.csv", self.ENTETE_LAGS, [fiche[k] for k in self.ENTETE_LAGS])

    def partie(self, fiche):
        self._ecrire("parties.csv", list(fiche), list(fiche.values()))

    def essai(self, fiche):
        """Un seul essai avant/après à la fois : le fichier est remplacé."""
        ligne = ";".join(fiche[k] for k in self.ENTETE_ESSAIS)
        (self.dossier / "essai.csv").write_text(f"{';'.join(self.ENTETE_ESSAIS)}\n{ligne}\n", "utf-8-sig")

    def erreur(self):
        """Note l'erreur en cours dans erreurs.txt, une seule fois si elle se répète."""
        texte = traceback.format_exc()
        if texte in self.erreurs:
            return
        self.erreurs.add(texte)
        if sys.stderr:  # lancée depuis ses sources
            sys.stderr.write(texte)
        try:
            with (self.dossier / "erreurs.txt").open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\n{texte}\n")
        except OSError:
            pass

    def _choisis(self):
        """Lus une seule fois. OSError si le fichier est là mais illisible : le réécrire effacerait de quoi annuler les corrections."""
        if self.choix is None:
            try:
                texte = (self.dossier / "optimisations.csv").read_text("utf-8", "replace")
            except FileNotFoundError:
                texte = ""
            self.choix = dict(x.split(";", 1) for x in texte.splitlines() if ";" in x)
        return self.choix

    def reglages(self):
        """{nom: valeur} des optimisations choisies."""
        with self.verrou:
            try:
                return dict(self._choisis())
            except OSError:
                return {}

    def regler(self, nom, valeur):
        """Retient une optimisation ; une valeur vide l'oublie."""
        with self.verrou:
            self.choix = {k: v for k, v in {**self._choisis(), nom: valeur}.items() if v}
            texte = "".join(f"{k};{v}\n" for k, v in self.choix.items())
            chemin = self.dossier / "optimisations.csv"
            nouveau = chemin.with_suffix(".tmp")
            with nouveau.open("w", encoding="utf-8") as f:
                f.write(texte)
                f.flush()
                os.fsync(f.fileno())  # sur le disque avant de remplacer l'ancien : le PC peut planter
            try:
                nouveau.replace(chemin)
            except PermissionError:  # ouvert ailleurs : Windows permet souvent d'y écrire, pas de le remplacer
                chemin.write_text(texte, "utf-8")

    def test(self, t):
        self._ecrire(
            "tests.csv",
            self.ENTETE_TESTS,
            [
                t.date,
                t.liaison,
                t.signal or "",
                *("" if d is None else round(d) for d in (t.descente.debit, t.montee.debit)),
                *("" if v is None else v for p in (t.repos, t.descente, t.montee) for v in (p.box, p.net)),
            ],
        )

    def mesure(self, m):
        minute = datetime.fromtimestamp(m.t).strftime("%Y-%m-%d %H:%M")
        if minute != self.minute:
            self.vider()
            self.minute = minute
        self.mesures.append(m)

    def vider(self):
        if not self.mesures:
            return

        def resume(valeurs):
            recus = [v for v in valeurs if v is not None]
            if not recus:
                return ["", "", len(valeurs)]
            return [sorted(recus)[len(recus) // 2], max(recus), len(valeurs) - len(recus)]

        self._ecrire(
            f"mesures-{self.minute[:10]}.csv",
            self.ENTETE_MINUTES,
            [
                self.minute,
                *resume([m.box for m in self.mesures]),
                *resume([m.net for m in self.mesures]),
                len(self.mesures),
                self.mesures[-1].liaison,
                self.mesures[-1].signal or "",
                *(
                    str(round(sum(v) / len(v), 1)).replace(".", ",")
                    for v in ([m.recu for m in self.mesures], [m.envoye for m in self.mesures])
                ),
            ],
        )
        self.mesures = []


# ---------------------------------------------------------------- surveillance


class Sorties(queue.Queue):
    """Ce que les fils à part disent à la fenêtre. Chaque dépôt la réveille.

    Quand un autre programme photographie la fenêtre, il arrive à Tk d'attendre un message déjà disparu : il ne lirait plus rien.
    """

    def __init__(self):
        super().__init__()
        self.lecteur = threading.get_native_id()

    def put(self, quoi):
        super().put(quoi)
        _u.PostThreadMessageW(self.lecteur, 0, 0, 0)  # un message vide


class Surveillance:
    """Mesure chaque seconde et dépose les résultats dans `sorties`.

    Messages : ("mesure", Mesure, incident en cours ou None), ("fini", Incident, fiche),
    ("reseau", dict), ("voisins", liste), ("partie", fiche), ("bande", nom du réseau rejoint). Le test de débit ajoute ("etape", texte), puis
    ("test", ResultatTest, voisins).
    """

    def __init__(self, dossier, droits=None):
        self.droits = droits
        self.sorties = Sorties()
        self.journal = Journal(dossier)
        self.detecteur = Detecteur()
        self.arret = threading.Event()
        box, liaison, index = passerelle()
        self.reseau = {
            "box": box,
            "liaison": liaison,
            "index": index,
            "wifi": None,
            "deconnecte": False,
            "dns": None,
        }
        self.en_test = threading.Event()
        self.trajets = []
        self.services = Services(ping)
        self.sonde, self.parties = Sonde(), Parties()
        self.carte = Carte()
        self.priorites = Priorites()
        choix = self.journal.reglages()
        self.bande = Bande(self.carte, self.journal, voisins_wifi, lambda: any(ping(c) is not None for c in CIBLES_INTERNET), lambda nom: self.sorties.put(("bande", nom)))
        self.bande.active = "bande" in choix
        self.veille = None  # veille.Veille : les incidents de tout le PC. La fenêtre la donne
        self.calme = 0  # secondes de suite où une petite coupure ne se verrait pas
        self.energie = Energie(lambda mode: self.journal.regler("energie_avant", mode))
        self.carte.stable, self.priorites.actif, self.energie.choix = "wifi" in choix, "priorite" in choix, choix.get("energie", "")
        if "energie_avant" in choix:
            self.energie.reprendre(choix["energie_avant"])
        self.photo = None  # [début de la partie, réglages à ce moment-là, chemin du jeu]
        self.en_jeu = None  # pour le réglage du casque ; None : pas encore regardé
        self.detailler = False  # True : mesurer aussi la carte graphique hors d'un jeu
        self.fils = [
            threading.Thread(target=self._tenir, args=(self._boucle_reseau,), daemon=True),
            threading.Thread(target=self._tenir, args=(self._boucle_mesures,), daemon=True),
        ]

    def demarrer(self):
        for fil in self.fils:
            fil.start()

    def arreter(self):
        self.arret.set()
        if self.fils[1].is_alive():
            self.fils[1].join(3)

    def _tenir(self, boucle):
        """Reprend la boucle après une erreur imprévue : sinon Vigie ne surveillerait plus rien, sans le dire."""
        while True:
            dernier = self.arret.is_set()  # encore un tour après l'arrêt : c'est en sortant que la boucle rend ce qu'elle a réglé
            try:
                return boucle()
            except Exception:
                self.journal.erreur()
            if dernier:
                return
            self.arret.wait(RELANCE_S)

    def _boucle_reseau(self):
        echecs = 0
        trace, reseau_trace = 0.0, None
        self.sorties.put(("voisins", voisins_wifi()))
        while not self.arret.is_set():
            box, liaison, index = passerelle()
            r = dict(self.reseau)
            if box:  # sans route (Wi-Fi coupé), garder la dernière box connue
                r["box"], r["liaison"], r["index"] = box, liaison, index
            guid = identifiant(r["index"]) if r["liaison"] == "Wi-Fi" else None
            self.carte.tenir(guid)
            r["localisation"] = localisation()
            wifi = info_wifi(guid) if r["liaison"] == "Wi-Fi" else False
            if wifi is False and r["liaison"] == "Wi-Fi":
                wifi = wifi_sans_nom(self.carte.radio())
            r["wifi"] = wifi or None
            r["deconnecte"] = wifi is None
            # Deux échecs de suite : une seule question perdue ne prouve rien.
            reponse = test_dns(serveur_dns() or r["box"])
            echecs = echecs + 1 if reponse is False else 0
            r["dns"] = None if reponse is None else echecs < 2
            self.reseau = r
            self.sorties.put(("reseau", r))
            self.bande.tenir(r["wifi"], self._libre, time.monotonic())
            if not self.detecteur.incident and not self.en_test.is_set():
                self.services.chercher()
            # Les relais s'apprennent quand tout va bien, pour savoir lesquels manquent en cas de panne.
            ici = (r["box"], r["wifi"]["ssid"] if r["wifi"] else None)
            if ici != reseau_trace:
                self.trajets, trace, reseau_trace = [], 0.0, ici
            age = time.monotonic() - trace
            if (not trace or age > REFAIRE_TRAJET_S or (not self.trajets and age > 60)) and not self.detecteur.incident and not self.en_test.is_set():
                trace = time.monotonic()
                self.trajets = [t for t in map(tracer, CIBLES_INTERNET) if t] or self.trajets
            self.arret.wait(1 if self.detecteur.incident else 5)

    def _libre(self):
        return self.calme >= CALME_S and not self.parties.partie and not self.en_test.is_set() and not en_appel()

    def liaison(self):
        r = self.reseau
        bande = f" {r['wifi']['bande']}" if r["wifi"] else ""
        return f"{r['liaison'] or ''}{bande}".strip()

    def signal(self):
        return self.reseau["wifi"]["signal"] if self.reseau["wifi"] else None

    def tester(self):
        """Lance le test complet dans un fil à part."""
        if not self.en_test.is_set():
            self.en_test.set()
            threading.Thread(target=self._tester, daemon=True).start()

    def _tester(self):
        import debit

        resultat, voisins = None, []
        try:
            resultat = debit.test_complet(self, lambda texte: self.sorties.put(("etape", texte)))
            self.sorties.put(("etape", "Recherche des réseaux Wi-Fi voisins…"))
            if self.reseau["liaison"] == "Wi-Fi":
                self.carte.chercher()
                self.arret.wait(4)
                voisins = voisins_wifi()
        finally:
            self.en_test.clear()
            self.sorties.put(("test", resultat, voisins))

    def _finir(self, incident):
        if incident:
            # Une longue coupure provoque des recherches, elle n'en vient pas.
            if incident.cause == LOCAL and incident.duree <= RECHERCHE_MAX_S and incident.liaison.startswith("Wi-Fi"):
                fin = self.carte.cherchait(incident.debut, incident.fin)
                incident.recherche = (demandeur(fin) or "oui") if fin else ""
            self.journal.incident(incident)
            self.sorties.put(("fini", incident, self.journal.fiche(incident)))
            if self.veille:
                self.veille.connexion(self.journal.fiche(incident))

    def _mesurer_pc(self, m):
        processus, m.jeu = self.parties.jeu_devant(self.services.jeux)
        self.priorites.suivre(bool(m.jeu), m.t)
        images = self.droits.images_de(processus or self.parties.processus) if self.droits else None  # Vigie sur un second écran : le jeu continue
        if m.jeu or self.detailler:
            m.pc = self.sonde.lire(m.processeur, m.memoire, processus)._replace(images=images)
        else:
            self.sonde.reposer()
        self.energie.suivre((processus, m.jeu) if m.jeu else None, m.pc, m.t)
        self._finir_partie(self.parties.ajouter(m.t, processus, m.jeu, m.pc))
        partie = self.parties.partie
        self._changer_le_son(bool(partie))
        if partie and (self.photo is None or self.photo[0] != partie[2]):
            self.photo = [partie[2], None, self.parties.chemin(partie[1])]
            threading.Thread(target=self._photographier, args=(self.photo,), daemon=True).start()

    def _changer_le_son(self, en_jeu):
        """Le réglage du casque pour les jeux, ou celui du reste du temps, si Equalizer APO est là pour l'appliquer."""
        if en_jeu == self.en_jeu:
            return
        self.en_jeu = en_jeu
        self.sorties.put(("son", en_jeu))
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\EqualizerAPO"))
        except OSError:
            return  # la plupart des PC : rien de plus en mémoire
        import apo

        try:
            apo.basculer(self.journal.dossier, en_jeu)
        except OSError:
            self.journal.erreur()

    def _photographier(self, photo):
        import photo as reglages  # au premier jeu seulement : rien de plus en mémoire sinon

        photo[1] = reglages.prendre(self, photo[2])

    def _finir_partie(self, fiche):
        if fiche:
            fin = [0, None, self.photo[2] if self.photo else ""]
            self._photographier(fin)
            # Changés en pleine partie : elle ne compte ni avant ni après.
            fiche["réglages"] = fin[1] if self.photo and self.photo[1] == fin[1] else ""
            self.journal.partie(fiche)
            self.sorties.put(("partie", fiche))

    def _boucle_mesures(self):
        precedente = None
        compteurs = None
        juger_apres = time.time() + ATTENTE_DEPART_S
        connecte = False
        prochaine = time.monotonic()
        programmes, programme, releve = Programmes(), None, 0.0
        ligne_en_panne = False
        processeur = Processeur()
        while not self.arret.is_set():
            t = time.time()
            if precedente and t - precedente > VEILLE_S:
                self._finir(self.detecteur.interrompre())
                juger_apres = t + GRACE_REVEIL_S
            r = self.reseau
            # La connexion est saturée ou coupée exprès : ne rien juger ni noter.
            if self.en_test.is_set() or self.bande.en_cours:
                self._finir(self.detecteur.interrompre())
                juger_apres = t + 3
            if self.droits:
                self.droits.veiller(bool(self.detecteur.incident))
            avant, compteurs = compteurs, (r["index"], octets(r["index"]))
            recu = envoye = 0.0
            if avant and avant[0] == compteurs[0]:
                recu, envoye = debits(avant[1], compteurs[1], t - precedente)
            precedente = t
            # Chaque seconde quand ça travaille, sinon de temps en temps pour connaître l'habitude.
            if self.detecteur.incident or recu >= 5 or envoye >= 1 or t - releve >= 5:
                programme, releve = programmes.relever(t, compteurs[1], self.droits.tcp if self.droits else {}), t
            trajets = self.trajets
            premier = min(((relais[0], cible) for cible, relais, _ in trajets if relais), default=None)
            demandes = [(r["box"],), *((c,) for c in CIBLES_INTERNET)]
            if premier:
                demandes.append((premier[1], premier[0]))
            services = list(self.services.actuels.values())
            demandes += [(s.ip,) for s in services]
            etapes = [(i, ttl) for i, (_, relais, _) in enumerate(trajets) for ttl in relais] if ligne_en_panne else []
            demandes += [(trajets[i][0], ttl) for i, ttl in etapes]
            box, *reponses = en_meme_temps(ping, demandes, DELAI_PING_MS / 1000)
            internet, reponses = reponses[: len(CIBLES_INTERNET)], reponses[len(CIBLES_INTERNET) :]
            operateur = reponses.pop(0) if premier else False
            temps_services, reponses = reponses[: len(services)], reponses[len(services) :]
            m = Mesure(t, box, internet, r["dns"], self.liaison(), self.signal())
            m.deconnecte = r["deconnecte"] and box is None
            m.recu, m.envoye, m.programme, m.operateur = recu, envoye, programme, operateur
            m.memoire, m.processeur = _memoire(), processeur.lire()
            m.services = {s.nom: v for s, v in zip(services, temps_services)}
            self.calme = self.calme + 1 if m.net is not None and recu < CALME_RECU and envoye < CALME_ENVOYE else 0
            self._mesurer_pc(m)
            if self.veille:
                self.veille.mesurer(m)
            if classer(m)[0] == OK and t >= juger_apres:
                m.rame = next(iter([s.nom for s, v in zip(services, temps_services) if s.ajouter(v)]), None)
            ligne_en_panne = classer(m)[0] == LIGNE
            if ligne_en_panne and etapes:
                bons = [set() for _ in trajets]
                for (i, ttl), temps in zip(etapes, reponses):
                    if temps is not None and temps - (box or 0) < RELAIS_LENT_MS:
                        bons[i].add(ttl)
                m.lieu = localiser(trajets, bons)
            if not connecte and m.net is not None:
                connecte = True
                juger_apres = 0.0
            if t >= juger_apres:
                self.journal.mesure(m)
                self._finir(self.detecteur.ajouter(m))
            self.sorties.put(("mesure", m, self.detecteur.incident))
            prochaine = max(prochaine + 1, time.monotonic())
            self.arret.wait(max(0, prochaine - time.monotonic()))
        self._finir(self.detecteur.interrompre())
        self.priorites.rendre()
        self.energie.rendre()
        if self.en_jeu:
            self._changer_le_son(False)
        if self.droits:
            self.droits.images_de(None)
        self._finir_partie(self.parties.terminer())
        self.journal.vider()


def ouvrir_dossier(chemin):
    os.startfile(chemin)
