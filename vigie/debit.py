"""Test complet : temps de réponse au repos, puis pendant que la connexion est chargée."""

import http.client
import statistics
import threading
import time
from dataclasses import dataclass
from datetime import datetime

from moteur import CIBLES_INTERNET, ping

SERVEUR = "speed.cloudflare.com"
DUREE = 7  # secondes par phase
MONTEE_EN_REGIME = 2  # premières secondes ignorées dans le calcul du débit
FILS = 4
BLOC = 64 * 1024
PAQUET = 25_000_000


@dataclass
class Phase:
    box: int | None  # temps de réponse médian, en ms
    net: int | None
    pertes: float  # part de réponses internet perdues, de 0 à 1
    debit: float | None = None  # Mbit/s, None si le serveur de test n'a pas répondu


@dataclass
class ResultatTest:
    date: str
    liaison: str
    signal: int | None
    repos: Phase
    descente: Phase
    montee: Phase
    attendre: int = 0  # minutes, quand le serveur refuse d'autres essais pour l'instant


class Refus(OSError):
    """Le serveur limite le nombre d'essais par heure."""

    def __init__(self, secondes):
        super().__init__("serveur de test : trop d'essais")
        self.minutes = -(-int(secondes) // 60) if (secondes or "").isdigit() else 60


def _descendre(connexion, fin, compter):
    connexion.request("GET", f"/__down?bytes={PAQUET}")
    reponse = connexion.getresponse()
    if reponse.status == 429:
        raise Refus(reponse.getheader("Retry-After"))
    if reponse.status != 200:
        raise OSError(f"serveur de test : {reponse.status}")
    while time.monotonic() < fin and (bloc := reponse.read(BLOC)):
        compter(len(bloc))


def _monter(connexion, fin, compter):
    connexion.putrequest("POST", "/__up")
    connexion.putheader("Content-Length", str(PAQUET))
    connexion.endheaders()
    vide = bytes(BLOC)
    reste = PAQUET
    while reste and time.monotonic() < fin:
        envoi = vide[: min(BLOC, reste)]
        connexion.send(envoi)
        compter(len(envoi))
        reste -= len(envoi)
    if not reste:
        connexion.getresponse().read()


def _charger(sens, fin, compter, refus):
    while time.monotonic() < fin:
        connexion = http.client.HTTPSConnection(SERVEUR, timeout=5)
        try:
            sens(connexion, fin, compter)
        except Refus as x:
            refus.append(x.minutes)
            return
        except (OSError, http.client.HTTPException):
            return
        finally:
            connexion.close()


def _phase(box, sens=None, refus=None):
    """`refus` : liste où noter les minutes à attendre, si le serveur en demande."""
    debut = time.monotonic()
    fin = debut + DUREE
    total = 0
    verrou = threading.Lock()

    def compter(n):
        nonlocal total
        if time.monotonic() - debut >= MONTEE_EN_REGIME:
            with verrou:
                total += n

    fils = [threading.Thread(target=_charger, args=(sens, fin, compter, [] if refus is None else refus), daemon=True) for _ in range(FILS if sens else 0)]
    for fil in fils:
        fil.start()
    if sens:
        time.sleep(MONTEE_EN_REGIME)
    temps = {"box": [], "net": []}

    def sonder(cle, ip):
        while time.monotonic() < fin:
            temps[cle].append(ping(ip))
            time.sleep(0.2)

    sondes = [threading.Thread(target=sonder, args=a, daemon=True) for a in (("box", box), ("net", CIBLES_INTERNET[0]))]
    for sonde in sondes:
        sonde.start()
    for sonde in sondes:
        sonde.join()
    # Lu dès la fin de la phase : les octets arrivés ensuite ne comptent pas.
    debit = total * 8 / 1e6 / (time.monotonic() - debut - MONTEE_EN_REGIME) if sens and total else None
    for fil in fils:
        fil.join(1)

    def mediane(valeurs):
        recus = [v for v in valeurs if v is not None]
        return round(statistics.median(recus)) if recus else None

    net = temps["net"]
    return Phase(mediane(temps["box"]), mediane(net), net.count(None) / max(1, len(net)), debit)


def test_complet(surveillance, etape):
    box = surveillance.reseau["box"]
    etape("1/3 : temps de réponse au repos…")
    repos = _phase(box)
    etape("2/3 : téléchargement…")
    refus = []
    descente = _phase(box, _descendre, refus)
    etape("3/3 : envoi…")
    montee = _phase(box, _monter)
    return ResultatTest(
        datetime.now().strftime("%Y-%m-%d %H:%M"),
        surveillance.liaison(),
        surveillance.signal(),
        repos,
        descente,
        montee,
        max(refus, default=0),
    )
