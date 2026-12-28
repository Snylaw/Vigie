"""Processeur, mémoire et carte graphique, et ce qui limite un jeu.

Tout vient de Windows, sans privilège et sans toucher au jeu : les compteurs « GPU Engine »
(pdh) pour l'occupation, D3DKMT pour la température et la mémoire de la carte. La
bibliothèque de NVIDIA en dirait un peu plus, mais coûte à elle seule 21 Mo de mémoire.
"""

import ctypes
import struct
import time
import winreg
from collections import Counter, namedtuple
from ctypes import wintypes
from datetime import datetime

from programmes import chemin_de
from services import nom_service

GARDER_S = 60  # un aller-retour hors du jeu ne doit pas tout refermer
ABSENCE_S = 300  # jeu en arrière-plan plus longtemps : la partie est finie
PARTIE_MIN_S = 120

PLEIN_GPU, PLEIN_FIL, PLEIN_PROCESSEUR, PLEINE_MEMOIRE, PLEINE_VRAM = 95, 90, 90, 93, 95  # %
CHAUD_C = 85  # si la carte n'annonce pas sa propre limite
IMPOSSIBLE_C = 20  # au-dessus de sa limite : elle se serait éteinte avant, la lecture est fausse
# Freiné, un jeu change de cadence à chaque scène. À sa limite, il reste sur la même : à 1 % près, les trois quarts du temps.
# Un joueur qui ne bouge pas la garde aussi quelques secondes : moins il y en a, plus il faut qu'elle soit tenue (85 % sur 30 s).
TENUE, DOUTE_S = 0.75, 3

# `processeur`, `fil`, `memoire`, `gpu`, `video` en % ; None : pas de mesure.
# `images` : ms de chaque image du jeu sur la dernière seconde, si Windows laisse Vigie les compter (droits.py).
# `fil` : le calcul le plus chargé du jeu, 100 % = un cœur entier. `video` : partage d'écran ou enregistrement.
Etat = namedtuple("Etat", "processeur fil memoire gpu video temp temp_limite vram vram_total images", defaults=[None])

LIBRE, GPU, FIL, PROCESSEUR, MEMOIRE, VRAM, CHAUD = "Rien", "Carte graphique", "Un cœur du processeur", "Processeur", "Mémoire du PC", "Mémoire graphique", "Chaleur"
PLAFOND = "Limite d'images"
LIMITES = (30, 60, 120, 144, 165, 240)  # images par seconde auxquelles un jeu s'arrête souvent de lui-même
VERDICTS = {
    LIBRE: ("Ton PC a de la marge", "Rien n'est à fond. Si ça saccade, cherche plutôt du côté du jeu, de son serveur ou de ta connexion."),
    PLAFOND: ("Le jeu est à son maximum", "Ton PC suit : le jeu tourne presque tout le temps à la limite d'images réglée dans le jeu, le pilote ou l'écran. Baisser la qualité n'y changerait rien."),
    GPU: ("La carte graphique donne tout", "C'est normal en jeu. Pour gagner en fluidité, baisse la qualité graphique ou la résolution."),
    FIL: ("Le processeur freine sans doute le jeu", "Un de ses cœurs est à fond pendant que la carte graphique attend. Baisse les ombres et la distance d'affichage ; baisser la résolution ne changera presque rien."),
    PROCESSEUR: ("Le processeur est à fond", "Ferme ce qui tourne à côté : navigateur, enregistrement, mises à jour."),
    MEMOIRE: ("La mémoire du PC est pleine", "Windows doit alors utiliser le disque, bien plus lent. Ferme des programmes ou des onglets."),
    VRAM: ("La mémoire de la carte graphique est pleine", "Baisse la qualité des textures : c'est ce réglage qui la remplit."),
    CHAUD: ("La carte graphique chauffe trop", "Près de sa limite, elle ralentit pour se protéger. Dépoussière le PC et vérifie que ses ventilateurs tournent."),
}

_n, _g, _u = (ctypes.WinDLL(x) for x in ("ntdll", "gdi32", "user32"))
_u.GetForegroundWindow.restype = wintypes.HWND
_u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]


class _Luid(ctypes.Structure):
    _fields_ = [("bas", wintypes.DWORD), ("haut", wintypes.LONG)]


class _Adaptateur(ctypes.Structure):
    _fields_ = [("poignee", wintypes.UINT), ("luid", _Luid), ("sources", wintypes.ULONG), ("present", wintypes.BOOL)]


class _Liste(ctypes.Structure):
    _fields_ = [("nombre", wintypes.ULONG), ("adaptateurs", ctypes.POINTER(_Adaptateur))]


class _Demande(ctypes.Structure):
    _fields_ = [("poignee", wintypes.UINT), ("genre", ctypes.c_int), ("donnees", ctypes.c_void_p), ("taille", wintypes.UINT)]


class Valeur(ctypes.Structure):
    _fields_ = [("nom", ctypes.c_wchar_p), ("statut", wintypes.DWORD), ("valeur", ctypes.c_double)]


class CarteGraphique:
    """La carte qui a le plus de mémoire à elle (celle des jeux, sur un portable qui en a deux)."""

    def __init__(self):
        self.nom, self.total = "", 0
        self.poignees = []
        self.poignee = None
        self.limite = CHAUD_C
        tableau = (_Adaptateur * 16)()
        liste = _Liste(16, tableau)
        if _g.D3DKMTEnumAdapters2(ctypes.byref(liste)) != 0:
            return
        for a in tableau[: liste.nombre]:
            self.poignees.append(a.poignee)
            nom = self._demander(a.poignee, 8, 2080)  # KMTQAITYPE_ADAPTERREGISTRYINFO
            nom = nom.raw.decode("utf-16-le", "replace").split("\0")[0] if nom else ""
            segments = self._segments(a.luid)
            total = sum(limite for limite, _ in segments.values())
            if nom and "Basic Render" not in nom and (total > self.total or not self.nom):
                self.nom, self.total, self.luid, self.poignee = nom, total, _Luid(a.luid.bas, a.luid.haut), a.poignee
        if self.nom:
            bornes = self._demander(self.poignee, 63, 40)  # KMTQAITYPE_ADAPTERPERFDATA_CAPS
            annoncee = struct.unpack_from("<I", bornes, 32)[0] / 10 if bornes else 0
            self.limite = round(annoncee) if 60 <= annoncee <= 110 else CHAUD_C

    @staticmethod
    def _demander(poignee, genre, taille):
        tampon = ctypes.create_string_buffer(taille)
        demande = _Demande(poignee, genre, ctypes.cast(tampon, ctypes.c_void_p), taille)
        return tampon if _g.D3DKMTQueryAdapterInfo(ctypes.byref(demande)) == 0 else None

    @staticmethod
    def _statistique(luid, genre, numero=0):
        tampon = ctypes.create_string_buffer(0x328)
        struct.pack_into("<IIi", tampon, 0, genre, luid.bas, luid.haut)
        struct.pack_into("<I", tampon, 0x320, numero)
        return tampon if _g.D3DKMTQueryStatistics(tampon) == 0 else None

    def _segments(self, luid):
        """{numéro: (taille, occupé)} de la mémoire propre à la carte, en octets."""
        general = self._statistique(luid, 0)
        propres = {}
        for i in range(struct.unpack_from("<I", general, 24)[0] if general else 0):
            s = self._statistique(luid, 3, i)
            if s and not struct.unpack_from("<I", s, 64)[0]:  # sinon : mémoire du PC prêtée à la carte
                taille, _, occupe = struct.unpack_from("<3Q", s, 24)
                propres[i] = taille, occupe
        return propres

    def lire(self):
        """(température, Go occupés, Go en tout), None pour ce qui est inconnu."""
        if self.poignee is None:
            return None, None, None
        etat = self._demander(self.poignee, 62, 64)  # KMTQAITYPE_ADAPTERPERFDATA
        temp = struct.unpack_from("<I", etat, 56)[0] / 10 if etat else 0
        if temp > self.limite + IMPOSSIBLE_C:
            temp = 0
        segments = self._segments(self.luid)
        occupe, total = (sum(s[i] for s in segments.values()) / 2**30 for i in (1, 0))
        return round(temp) if temp > 0 else None, occupe if total >= 1 else None, total if total >= 1 else None

    def fermer(self):
        for p in self.poignees:
            _g.D3DKMTCloseAdapter(ctypes.byref(wintypes.UINT(p)))
        self.poignees, self.poignee = [], None


class _Moteurs:
    """Occupation des moteurs de la carte graphique (3D, vidéo…), par les compteurs de Windows."""

    def __init__(self):
        self.pdh = p = ctypes.WinDLL("pdh")
        p.PdhGetFormattedCounterArrayW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        p.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
        self.requete, self.compteur = ctypes.c_void_p(), ctypes.c_void_p()
        p.PdhOpenQueryW(None, None, ctypes.byref(self.requete))
        self.ok = p.PdhAddEnglishCounterW(self.requete, r"\GPU Engine(*)\Utilization Percentage", None, ctypes.byref(self.compteur)) == 0
        p.PdhCollectQueryData(self.requete)

    def lire(self, luid):
        """(moteur de calcul le plus chargé, encodage vidéo) en %, ou (None, None)."""
        if not self.ok or self.pdh.PdhCollectQueryData(self.requete) != 0:
            return None, None
        taille, nombre = wintypes.DWORD(0), wintypes.DWORD()
        demande = (self.compteur, 0x8200, ctypes.byref(taille), ctypes.byref(nombre))
        self.pdh.PdhGetFormattedCounterArrayW(*demande, None)
        tampon = ctypes.create_string_buffer(max(1, taille.value))
        if self.pdh.PdhGetFormattedCounterArrayW(*demande, tampon) != 0:
            return None, None
        carte = f"_luid_0x{luid.haut & 0xFFFFFFFF:08x}_0x{luid.bas:08x}_".lower()
        releves = ((x.nom, x.valeur) for x in (Valeur * nombre.value).from_buffer(tampon) if x.statut in (0, 1))
        return occupation((nom.lower(), v) for nom, v in releves if v > 0 and carte in nom.lower())

    def fermer(self):
        self.pdh.PdhCloseQuery(self.requete)


def occupation(releves):
    """Additionne les programmes moteur par moteur : chaque relevé ne concerne qu'un programme."""
    calcul, video = {}, {}
    for nom, valeur in releves:
        moteur, _, genre = nom.partition("_eng_")[2].partition("_engtype_")
        ou = video if "encode" in genre else calcul if genre.startswith(("3d", "compute", "graphics")) else None
        if ou is not None:
            ou[moteur] = ou.get(moteur, 0) + valeur
    return tuple(min(100, round(max(x.values(), default=0))) for x in (calcul, video))


class Sonde:
    """Ne charge ce qui coûte de la mémoire que lorsqu'on s'en sert."""

    def __init__(self):
        self.carte = self.moteurs = None
        self.servi = 0.0
        self.fils = None  # (processus, heure, cycles, {fil: temps de calcul})
        self.tampon = None

    def lire(self, processeur, memoire, jeu=None):
        """Etat du PC ; `jeu` : numéro du processus à suivre de près."""
        self.servi = time.monotonic()
        if not self.moteurs:
            etalonner()
            self.carte, self.moteurs = CarteGraphique(), _Moteurs()
            gpu = video = None  # il faut deux relevés
        else:
            gpu, video = self.moteurs.lire(self.carte.luid) if self.carte.nom else (None, None)
        temp, vram, total = self.carte.lire()
        return Etat(processeur, self._fil(jeu), memoire, gpu, video, temp, self.carte.limite, vram, total)

    def reposer(self):
        if self.moteurs and time.monotonic() - self.servi > GARDER_S:
            self.moteurs.fermer()
            self.carte.fermer()
            self.carte = self.moteurs = self.fils = self.tampon = None

    def _fil(self, processus):
        """Occupation du fil le plus chargé, lue dans la liste générale de Windows : le jeu n'est pas ouvert."""
        if not processus:
            self.fils = None
            return None
        besoin = wintypes.ULONG()
        self.tampon = self.tampon or ctypes.create_string_buffer(1 << 20)
        while _n.NtQuerySystemInformation(5, self.tampon, len(self.tampon), ctypes.byref(besoin)) & 0xFFFFFFFF == 0xC0000004:
            if len(self.tampon) >= 1 << 25:
                return None
            self.tampon = ctypes.create_string_buffer(max(2 * len(self.tampon), besoin.value))
        maintenant, (cycles, temps) = time.perf_counter(), fils_du_processus(self.tampon, processus)
        avant, self.fils = self.fils, (processus, maintenant, cycles, temps)
        if not temps or not avant or avant[0] != processus or not CYCLES_S or maintenant - avant[1] < 0.2:
            return None
        return occupation_du_fil(avant[3], temps, (cycles - avant[2]) / CYCLES_S / (maintenant - avant[1]))


def occupation_du_fil(avant, apres, coeurs):
    """% d'un cœur pris par le fil le plus chargé. `coeurs` : cœurs occupés par tout le programme, selon ses cycles.

    Les cycles ne sont donnés que pour le programme entier ; le temps de Windows sert seulement à les répartir.
    """
    ecarts = [v - avant.get(f, v) for f, v in apres.items()]
    return min(100, round(100 * coeurs * max(ecarts) / sum(ecarts))) if sum(ecarts) > 0 else 0


def fils_du_processus(tampon, processus):
    """(cycles du programme, {fil: temps de calcul}) dans une réponse SystemProcessInformation."""
    debut = 0
    while True:
        suivant, nombre = struct.unpack_from("<II", tampon, debut)
        if struct.unpack_from("<Q", tampon, debut + 80)[0] == processus:
            bases = (debut + 256 + 80 * i for i in range(nombre))
            return struct.unpack_from("<Q", tampon, debut + 24)[0], {struct.unpack_from("<Q", tampon, b + 48)[0]: sum(struct.unpack_from("<2q", tampon, b)) for b in bases}
        if not suivant:
            return 0, {}
        debut += suivant


def _fiche_processeur(valeur):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as cle:
            return winreg.QueryValueEx(cle, valeur)[0]
    except OSError:
        return None


def nom_du_processeur():
    return (_fiche_processeur("ProcessorNameString") or "").strip()


# Cycles par seconde d'un cœur. Tout se compte en cycles : le « temps processeur » de Windows
# est échantillonné, et annonçait ici 56 à 73 % pour un programme qui occupait un cœur entier.
CYCLES_S = (_fiche_processeur("~MHz") or 0) * 1e6
_etalonne = False


def etalonner():
    """Certains processeurs, de portables surtout, comptent plus vite qu'ils ne l'annoncent : un cœur à moitié pris paraîtrait plein."""
    global CYCLES_S, _etalonne
    if _etalonne:
        return
    _etalonne = True
    k = ctypes.WinDLL("kernel32")
    k.GetCurrentThread.restype = ctypes.c_void_p
    k.QueryThreadCycleTime.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint64)]
    fil, avant, apres = k.GetCurrentThread(), ctypes.c_uint64(), ctypes.c_uint64()
    for _ in range(5):  # interrompu, un essai compte trop peu, jamais trop : garder le plus haut
        debut = time.perf_counter()
        k.QueryThreadCycleTime(fil, ctypes.byref(avant))
        while time.perf_counter() - debut < 0.004:
            pass
        k.QueryThreadCycleTime(fil, ctypes.byref(apres))
        CYCLES_S = max(CYCLES_S, min(1.5 * CYCLES_S, (apres.value - avant.value) / (time.perf_counter() - debut)))


class Processeur:
    """Occupation totale du processeur, d'après les cycles passés à ne rien faire."""

    def __init__(self):
        self.avant = self._repos()

    @staticmethod
    def _repos():
        tampon, recus = (ctypes.c_ulonglong * 256)(), wintypes.ULONG()
        _n.NtQuerySystemInformation(83, tampon, ctypes.sizeof(tampon), ctypes.byref(recus))
        coeurs = recus.value // 8
        return time.perf_counter(), coeurs, sum(tampon[:coeurs])

    def lire(self):
        """Occupation en % depuis l'appel précédent."""
        avant, self.avant = self.avant, self._repos()
        secondes, coeurs = self.avant[0] - avant[0], self.avant[1]
        possible = CYCLES_S * coeurs * secondes
        return min(100, max(0, round(100 * (1 - (self.avant[2] - avant[2]) / possible)))) if possible > 0 else 0


# ---------------------------------------------------------------- verdict


def cadence(images):
    """Images par seconde, d'après la durée de chacune en ms ; None s'il n'y en a pas."""
    return round(1000 * len(images) / sum(images)) if images else None


def tenue(cadences):
    """(images par seconde les plus tenues, part du temps passée là). `cadences` : {images par seconde: secondes}."""

    def autour(c):
        marge = max(1, round(c / 100))
        return sum(cadences[x] for x in range(c - marge, c + marge + 1))

    c = max(cadences, key=autour)
    return c, autour(c) / sum(cadences.values())


def au_plafond(cadences):
    """Le jeu est-il à sa limite d'images, réglée par lui, par le pilote ou par l'écran ? `cadences` : un Counter."""
    duree = sum(cadences.values())
    return duree > 0 and tenue(cadences)[1] >= TENUE + DOUTE_S / duree


class Resume:
    """Cumule des Etat sans les garder : une partie peut durer des heures."""

    def __init__(self, etats=()):
        self.n = self.somme_gpu = self.n_gpu = self.somme_processeur = self.somme_fil = self.n_fil = 0
        self.temp = self.memoire = self.vram = 0
        self.images, self.temps, self.durees = 0, 0, Counter()  # nombre, ms en tout, {ms: nombre} : une partie en compte des millions
        self.cadences = Counter()  # {images par seconde: secondes}
        self.pleins = dict.fromkeys((GPU, FIL, PROCESSEUR, MEMOIRE, VRAM, CHAUD), 0)
        for e in etats:
            self.ajouter(e)

    def ajouter(self, e):
        self.n += 1
        self.somme_processeur += e.processeur
        self.memoire = max(self.memoire, e.memoire)
        if e.gpu is not None:
            self.n_gpu += 1
            self.somme_gpu += e.gpu
        if e.fil is not None:
            self.n_fil += 1
            self.somme_fil += e.fil
        self.temp = max(self.temp, e.temp or 0)
        images = [ms for ms in e.images or () if 0 < ms < 1000]  # au-delà : chargement ou jeu réduit
        if images:
            self.images += len(images)
            self.temps += sum(images)
            self.durees.update(round(ms, 1) if ms < 50 else round(ms) for ms in images)
            self.cadences[cadence(images)] += 1
        part_vram = 100 * e.vram / e.vram_total if e.vram_total else 0
        self.vram = max(self.vram, round(part_vram))
        for quoi, plein in (
            (GPU, (e.gpu or 0) >= PLEIN_GPU),
            # Carte graphique déjà à fond : c'est elle qui limite, pas le processeur.
            (FIL, (e.fil or 0) >= PLEIN_FIL and e.gpu is not None and e.gpu < PLEIN_GPU),
            (PROCESSEUR, e.processeur >= PLEIN_PROCESSEUR),
            (MEMOIRE, e.memoire >= PLEINE_MEMOIRE),
            (VRAM, part_vram >= PLEINE_VRAM),
            (CHAUD, (e.temp or 0) >= e.temp_limite),
        ):
            self.pleins[quoi] += plein

    @property
    def gpu(self):
        return round(self.somme_gpu / self.n_gpu) if self.n_gpu else None

    @property
    def processeur(self):
        return round(self.somme_processeur / self.n) if self.n else 0

    @property
    def fil(self):
        """% d'un cœur pris en moyenne par le calcul le plus chargé du jeu : ce qui reste est la marge du processeur."""
        return round(self.somme_fil / self.n_fil) if self.n_fil else None

    @property
    def cadence(self):
        """Images par seconde en moyenne."""
        return round(1000 * self.images / self.temps) if self.images >= 60 else None

    @property
    def cadence_basse(self):
        """Images par seconde pendant les saccades : 1 image sur 100 est encore plus lente."""
        restent = self.images / 100
        for ms in sorted(self.durees, reverse=True):
            restent -= self.durees[ms]
            if restent <= 0:
                return round(1000 / ms) if self.images >= 60 else None

    @property
    def souvent(self):
        """« 120 (87 %) » : la cadence la plus tenue, et la part du temps passée là."""
        c, part = tenue(self.cadences) if self.cadences else (0, 0)
        return f"{c} ({round(100 * part)} %)" if c else ""

    def limite(self):
        """Ce qui limite, le plus anormal d'abord."""
        plein = lambda quoi, part: self.n and self.pleins[quoi] >= part * self.n
        for quoi in (CHAUD, MEMOIRE):
            if plein(quoi, 0.1):
                return quoi
        # À sa limite, le reste peut être chargé sans rien freiner. Sauf la carte graphique : à fond dans un décor immobile, elle donne la même cadence.
        if not plein(GPU, 0.5) and au_plafond(self.cadences):
            return PLAFOND
        return next((quoi for quoi, part in ((VRAM, 0.2), (PROCESSEUR, 0.3), (GPU, 0.5), (FIL, 0.4)) if plein(quoi, part)), LIBRE)


# ---------------------------------------------------------------- parties


def limite_probable(partie):
    """Images par seconde auxquelles le jeu s'arrêtait sans doute de lui-même, ou None.

    À sa limite, un jeu peut occuper un cœur entier à attendre : depuis la 3.18 le verdict le voit, avant il accusait le processeur.
    """
    if partie["limite"] == FIL and not partie.get("images/s le plus souvent"):
        images = int(partie.get("images/s") or 0)
        return next((x for x in LIMITES if 0.97 * x <= images <= x), None)


class Parties:
    """Reconnaît le jeu au premier plan et résume chaque partie."""

    ENTETE = ["début", "jeu", "durée (s)", "limite", "carte graphique (%)", "température max (°C)", "processeur (%)", "mémoire max (%)", "mémoire graphique max (%)", "images/s", "images/s au pire", "réglages", "images/s le plus souvent", "cœur le plus chargé (%)"]

    def __init__(self, chemin=chemin_de):
        self.chemin = chemin
        self.devant = (None, None)  # (processus, nom du jeu)
        self.partie = None  # [nom, processus, début, dernière fois vue, Resume]

    @property
    def processus(self):
        """Jeu de la partie en cours, même s'il n'est plus au premier plan."""
        return self.partie[1] if self.partie else None

    def jeu_devant(self, jeux, processus=None):
        """(processus, nom) du jeu au premier plan, ou (None, None)."""
        if processus is None:
            numero = wintypes.DWORD()
            _u.GetWindowThreadProcessId(_u.GetForegroundWindow(), ctypes.byref(numero))
            processus = numero.value
        if processus != self.devant[0]:
            nom = nom_service(self.chemin(processus), jeux) if processus else None
            self.devant = processus, None if nom == "Discord" else nom
        return self.devant if self.devant[1] else (None, None)

    def ajouter(self, t, processus, nom, etat):
        """Renvoie la fiche de la partie qui vient de finir, sinon None."""
        finie = None
        p = self.partie
        if p and (t - p[3] > ABSENCE_S or (nom and nom != p[0]) or (nom is None and not self.chemin(p[1]))):
            finie = self.terminer()
        if nom and etat:
            if not self.partie:
                self.partie = [nom, processus, t, t, Resume()]
            self.partie[1], self.partie[3] = processus, t
            self.partie[4].ajouter(etat)
        return finie

    def terminer(self):
        fiche, self.partie = self.en_cours(), None
        return fiche

    def en_cours(self):
        """Fiche de la partie en cours, ou None si elle est trop courte pour en parler."""
        p = self.partie
        if not p or p[4].n < PARTIE_MIN_S:
            return None
        nom, _, debut, fin, r = p
        valeurs = (datetime.fromtimestamp(debut).strftime("%Y-%m-%d %H:%M:%S"), nom, round(fin - debut), r.limite(), "" if r.gpu is None else r.gpu, r.temp or "", r.processeur, r.memoire, r.vram or "", r.cadence or "", r.cadence_basse or "", "", r.souvent, "" if r.fil is None else r.fil)
        return dict(zip(self.ENTETE, map(str, valeurs)))
