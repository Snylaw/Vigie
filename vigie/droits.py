"""Ce que Windows réserve à l'administrateur : images par seconde, téléchargements exacts, pilote d'un écran bleu.

La fenêtre, elle, reste sans droits : sinon tout ce qu'elle ouvre (navigateur, jeu) en hériterait.
Un second programme lit ces mesures et les envoie chaque seconde par un tube. Il ne reçoit aucun ordre, et s'arrête
dès que la fenêtre n'écoute plus. Windows demande son accord pour le lancer : à chaque fois, ou une seule (acces.py).

Les images par seconde, seules, peuvent s'en passer : Windows laisse les compter ceux qui sont dans son groupe
« Utilisateurs du journal de performances ». Un seul accord y met ce compte, et la fenêtre compte alors elle-même.
"""

import ctypes
import json
import os
import re
import struct
import sys
import threading
import time
from ctypes import wintypes

FERME, ATTENTE, REFUSE, ECHEC, OUVERT = "fermé", "attente", "refusé", "échec", "ouvert"
ABSENT, BIENTOT, DONNE, SANS_EFFET = "absent", "bientôt", "donné", "sans effet"  # l'accord de compter les images, donné une fois pour toutes
TOUJOURS = "toujours"
LANCER_S = 20  # le temps qu'une tâche planifiée démarre
GARDER_S = 30  # l'accès gardé : le lecteur s'arrête quand il n'a pas servi pendant ce temps
RELANCER_S = 10  # et ne repart pas plus souvent que ça, même s'il s'arrête tout seul
IMAGES_MIN = 5  # images par seconde en dessous desquelles un programme ne nous intéresse pas
MINIDUMPS = r"C:\Windows\Minidump"

_k = ctypes.WinDLL("kernel32", use_last_error=True)
_H, _D = wintypes.HANDLE, wintypes.DWORD
for _fonction, _retour, *_arguments in (
    (_k.CreateNamedPipeW, _H, wintypes.LPCWSTR, _D, _D, _D, _D, _D, _D, ctypes.c_void_p),
    (_k.ConnectNamedPipe, wintypes.BOOL, _H, ctypes.c_void_p),
    (_k.SetNamedPipeHandleState, wintypes.BOOL, _H, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p),
    (_k.CreateFileW, _H, wintypes.LPCWSTR, _D, _D, ctypes.c_void_p, _D, _D, _H),
    (_k.WaitForSingleObject, _D, _H, _D),
    (_k.CloseHandle, wintypes.BOOL, _H),
    (_k.PeekNamedPipe, wintypes.BOOL, _H, ctypes.c_void_p, _D, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p),
):
    _fonction.restype, _fonction.argtypes = _retour, _arguments
_INVALIDE = _H(-1).value


# ---------------------------------------------------------------- compter les images sans être administrateur

# « Utilisateurs du journal de performances » et « Administrateurs » : leurs noms changent avec la langue, pas ces numéros.
JOURNAL, ADMINISTRATEURS = (struct.pack("<BB6s2I", 1, 2, b"\0\0\0\0\0\5", 32, numero) for numero in (559, 544))
_a = ctypes.WinDLL("advapi32", use_last_error=True)
_a.GetTokenInformation.argtypes = [_H, ctypes.c_int, ctypes.c_void_p, _D, ctypes.c_void_p]
_a.OpenProcessToken.argtypes = [_H, _D, ctypes.c_void_p]


def _identifiant(adresse):
    return ctypes.string_at(adresse, 8 + 4 * ctypes.string_at(adresse, 2)[1])


def _mon_identifiant():
    jeton, x = _H(), ctypes.create_string_buffer(256)
    _a.OpenProcessToken(_H(-1), 8, ctypes.byref(jeton))
    _a.GetTokenInformation(jeton, 1, x, 256, ctypes.byref(_D()))
    _k.CloseHandle(jeton)
    return _identifiant(ctypes.c_void_p.from_buffer(x).value)


seance = None  # la copie protégée tourne hors de toute séance : elle y met le compte qui l'a autorisée


def _identifiant_de_la_seance():
    """Celui qui est devant l'écran : Windows a pu demander le mot de passe d'un autre compte pour donner son accord."""
    if seance:
        return seance
    w, noms = ctypes.WinDLL("wtsapi32", use_last_error=True), []
    for quoi in (7, 5):  # domaine, nom
        texte = ctypes.c_wchar_p()
        if not w.WTSQuerySessionInformationW(None, _D(0xFFFFFFFF), quoi, ctypes.byref(texte), ctypes.byref(_D())):
            raise ctypes.WinError(ctypes.get_last_error())
        noms.append(texte.value)
        w.WTSFreeMemory(texte)
    x, domaine = ctypes.create_string_buffer(68), ctypes.create_unicode_buffer(256)
    if not _a.LookupAccountNameW(None, "\\".join(noms), x, ctypes.byref(_D(68)), domaine, ctypes.byref(_D(256)), ctypes.byref(_D())):
        raise ctypes.WinError(ctypes.get_last_error())
    return _identifiant(ctypes.addressof(x))


def _nom_du_groupe():
    nom, domaine = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
    _a.LookupAccountSidW(None, JOURNAL, nom, ctypes.byref(_D(256)), domaine, ctypes.byref(_D(256)), ctypes.byref(_D()))
    return nom.value


def _membres():
    """Identifiants des comptes à qui Windows laisse compter les images."""
    n, tampon, lus = ctypes.WinDLL("netapi32"), ctypes.c_void_p(), _D()
    if n.NetLocalGroupGetMembers(None, _nom_du_groupe(), 0, ctypes.byref(tampon), _D(0xFFFFFFFF), ctypes.byref(lus), ctypes.byref(_D()), None) != 0 or not tampon:
        return []
    membres = [_identifiant(x) for x in (ctypes.c_void_p * lus.value).from_address(tampon.value)]
    n.NetApiBufferFree(tampon)
    return membres


def accorde():
    """« oui » si Windows laisse ce compte compter les images, au plus tard à sa prochaine ouverture de session."""
    return "oui" if _mon_identifiant() in _membres() else "non"


def accorder(valeur):
    """Avec les droits d'administrateur seulement. « non » : comme avant."""
    n, compte = ctypes.WinDLL("netapi32"), ctypes.create_string_buffer(_identifiant_de_la_seance())
    faire, deja = (n.NetLocalGroupAddMembers, 1378) if valeur == "oui" else (n.NetLocalGroupDelMembers, 1377)
    code = faire(None, _nom_du_groupe(), 0, ctypes.byref(ctypes.c_void_p(ctypes.addressof(compte))), 1)
    if code not in (0, deja):
        raise OSError(f"refusé : groupe, {code}")


def _dans_le_jeton(groupe):
    """Ce que Windows a retenu à l'ouverture de session."""
    dedans = wintypes.BOOL()
    return bool(_a.CheckTokenMembership(None, groupe, ctypes.byref(dedans)) and dedans)


def bientot():
    """L'accord est donné, mais Windows n'en tiendra compte qu'à la prochaine ouverture de session."""
    return accorde() == "oui" and not _dans_le_jeton(JOURNAL)


# ---------------------------------------------------------------- le tube entre les deux programmes


def creer_tube():
    """(nom, tube) côté fenêtre ; tube : None si Windows refuse. Un seul client, sur ce PC."""
    nom = f"Vigie-{os.urandom(16).hex()}"
    tube = _k.CreateNamedPipeW(rf"\\.\pipe\{nom}", 3 | 0x80000, 1 | 8, 1, 0, 1 << 16, 0, None)
    return nom, None if tube == _INVALIDE else tube


def attendre_au_bout(tube, encore):
    """Vrai quand l'autre programme est au bout du tube. `encore()` patiente un peu, et renvoie faux quand il ne viendra plus."""
    while True:
        if _k.ConnectNamedPipe(tube, None) or ctypes.get_last_error() in (535, 232):  # là, ou déjà reparti : sa réponse attend dans le tube
            return bool(_k.SetNamedPipeHandleState(tube, ctypes.byref(_D(0)), None, None))  # lecture qui attend
        if not encore():
            return False


def rejoindre(nom):
    """Le tube, côté programme qui a des droits, ou None. SECURITY_ANONYMOUS : la fenêtre ne peut pas les lui emprunter par là."""
    if not re.fullmatch(r"Vigie-[0-9a-f]{32}", nom):
        return None
    tube = _k.CreateFileW(rf"\\.\pipe\{nom}", 0xC0000000, 0, None, 3, 0x100000, None)
    return None if tube == _INVALIDE else tube


# ---------------------------------------------------------------- côté fenêtre


class _Lancement(ctypes.Structure):  # SHELLEXECUTEINFOW
    _fields_ = [
        ("taille", _D), ("masque", wintypes.ULONG), ("fenetre", _H), ("verbe", wintypes.LPCWSTR), ("fichier", wintypes.LPCWSTR), ("options", wintypes.LPCWSTR), ("dossier", wintypes.LPCWSTR),
        ("montrer", ctypes.c_int), ("instance", _H), ("liste", ctypes.c_void_p), ("classe", wintypes.LPCWSTR), ("cle", _H), ("touche", _D), ("icone", _H), ("processus", _H),
    ]


def lancer_en_administrateur(fichier, options, fenetre=None, visible=False):
    """(processus, "") ou (None, REFUSE | ECHEC). Windows demande son accord à l'utilisateur. `visible` : pour un programme qui a sa propre fenêtre."""
    x = _Lancement(taille=ctypes.sizeof(_Lancement), masque=0x40 | 0x100 | 0x400, fenetre=fenetre, verbe="runas", fichier=fichier, options=options, montrer=visible)
    if ctypes.WinDLL("shell32", use_last_error=True).ShellExecuteExW(ctypes.byref(x)) and x.processus:
        return x.processus, ""
    return None, REFUSE if ctypes.get_last_error() == 1223 else ECHEC


def _programme(options, module):
    """(programme, options) pour relancer Vigie, ou ce module quand elle tourne depuis ses sources."""
    if getattr(sys, "frozen", False):
        return sys.executable, options
    return os.path.join(os.path.dirname(sys.executable), "pythonw.exe"), f'"{os.path.abspath(module)}" {options}'


class Droits:
    def __init__(self, identite="Vigie", lancer=lancer_en_administrateur):
        self.identite, self._lancer = identite, lancer
        self.etat = FERME
        self.fil = self.processus = None
        self.fin = threading.Event()
        self.compteur = None  # celui de la fenêtre, pendant une partie ; False : pas pour cette partie
        self.sourd = False  # accord donné, mais Windows refuse quand même
        self.seule = None  # pendant une partie : la fenêtre sait-elle en compter les images sans le lecteur ?
        self.garde = False  # accès donné une fois pour toutes : la copie protégée fait alors le lecteur
        self.en_cours, self.refus = False, ""  # Windows attend la réponse, ou reprend ses droits ; ce qu'il a répondu la dernière fois
        self.rend = False  # l'accès est en train d'être rendu : le lecteur doit libérer ses fichiers
        self.regarde = False  # la fenêtre se voit
        self.besoin = self.lance = -float("inf")  # la dernière fois que le lecteur a servi, et qu'il est parti
        self._oublier()

    def _oublier(self):
        self.images = {}  # {processus: durée en ms de chacune de ses images, sur la dernière seconde}
        self.tcp = {}  # {processus: (octets reçus depuis le début, chemin)}
        self.pannes = None  # {fichier d'écran bleu: pilote impliqué}

    @property
    def visible(self):
        """L'état à montrer : l'accès gardé reste complet quand le lecteur se repose."""
        if self.garde or self.etat == OUVERT:
            return OUVERT
        return ATTENTE if self.en_cours else self.refus or self.etat

    @property
    def accord(self):
        """Celui de compter les images sans rien demander : ABSENT, BIENTOT, DONNE ou SANS_EFFET."""
        if not _dans_le_jeton(ADMINISTRATEURS):  # Windows réglé pour ne jamais demander d'accord : tout est déjà permis
            if accorde() == "non":
                return ABSENT
            if bientot():
                return BIENTOT
        return SANS_EFFET if self.sourd else DONNE

    def images_de(self, jeu):
        """Durée en ms des images de ce processus sur la dernière seconde, ou None. À chaque mesure, et avec None hors d'une partie : le comptage s'arrête alors."""
        if not jeu:
            self.seule = None
        if self.etat == OUVERT or not jeu:
            if self.compteur:
                self.compteur.arreter()
            self.compteur = None
            return self.images.get(jeu)
        if self.compteur is None:
            self.compteur = False
            if self.accord == DONNE:
                compteur = _Images(f"{self.identite}-images")  # pas le nom du second programme : l'un arrêterait l'autre
                if compteur.lecture:
                    self.compteur = compteur
                else:
                    self.sourd = True
                    compteur.arreter()
            self.seule = bool(self.compteur)
        return self.compteur.prendre().get(jeu) if self.compteur else None

    def veiller(self, utile):
        """À chaque mesure. L'accès gardé, le lecteur ne tourne que s'il sert : fenêtre ouverte, incident, ou jeu dont lui seul peut compter les images."""
        t = time.monotonic()
        if utile or self.regarde or self.seule is False:
            self.besoin = t
            if self.garde and not self.rend and self.etat == FERME and t - self.lance > RELANCER_S:
                self.lance = t
                self.demander()

    def lire_pannes(self):
        """{fichier d'écran bleu: pilote impliqué}, ou None si Windows ne nous laisse pas les lire."""
        if not self.garde:
            return self.pannes
        import acces

        return (acces.demander("pannes") or {}).get("pannes")

    def autoriser(self, fenetre=None):
        """L'accès complet, une fois pour toutes : Windows ne demande son accord que cette fois-là."""
        if not self.en_cours:
            self.en_cours = True
            threading.Thread(target=self._autoriser, args=(fenetre,), daemon=True).start()

    def _autoriser(self, fenetre):
        import acces

        try:
            self.refus = acces.autoriser(fenetre)
            self.garde = not self.refus
        except OSError:
            self.refus = ECHEC
        finally:
            self.en_cours = False

    def retirer(self):
        """Rend l'accès gardé : `garde` dit ensuite si c'est fait. Dure quelques secondes."""
        import acces

        self.en_cours = self.rend = True
        try:
            if self.fil:
                self.fil.join(3)
            acces.retirer()
            self.garde = acces.garde()
        finally:
            self.en_cours = self.rend = False

    def demander(self, fenetre=None, toujours=False):
        """L'accès complet jusqu'à la fermeture de Vigie. `toujours` : du même accord, celui de compter les images sans plus jamais le redemander."""
        if self.etat not in (ATTENTE, OUVERT):
            self.etat, self.refus = ATTENTE, ""
            self.fil = threading.Thread(target=self._suivre, args=(fenetre, toujours), daemon=True)
            self.fil.start()

    def _suivre(self, fenetre, toujours):
        nom, tube = creer_tube()
        if not tube:
            self.etat = ECHEC
            return
        self.processus, raison = self._lancer_la_copie(nom) if self.garde else self._lancer(*_programme(f"--mesures-admin {nom} {self.identite}{f' {TOUJOURS}' * toujours}", __file__), fenetre)
        etat, limite = raison or ECHEC, time.monotonic() + LANCER_S
        try:
            if not raison and attendre_au_bout(tube, lambda: self._encore(limite)):
                import msvcrt

                fichier, tube = os.fdopen(msvcrt.open_osfhandle(tube, os.O_RDONLY), "rb"), None
                with fichier:
                    self.etat = OUVERT
                    while not self.fin.is_set() and not self._au_repos() and (ligne := fichier.readline(1 << 20)):
                        self._recevoir(json.loads(ligne))
                etat = FERME
        except (OSError, ValueError):
            pass
        finally:
            if tube:
                _k.CloseHandle(tube)
            self._oublier()
            if etat == ECHEC:
                self.garde = False  # la tâche a disparu, ou un antivirus l'arrête : il reste l'accord à chaque fois
            self.etat = etat

    @staticmethod
    def _lancer_la_copie(nom):
        import acces

        try:
            acces.lancer(nom, "mesures")
        except OSError:
            return None, ECHEC
        return None, ""

    def _encore(self, limite):
        """Le lecteur peut-il encore arriver ? Lancé par une tâche, on n'a que l'heure pour le savoir."""
        if self.processus:
            return not self.fin.is_set() and _k.WaitForSingleObject(self.processus, 50) != 0
        return not self.fin.wait(0.05) and time.monotonic() < limite

    def _au_repos(self):
        return self.rend or self.garde and time.monotonic() - self.besoin > GARDER_S

    def _recevoir(self, x):
        if "version" in x:
            import acces

            acces.tenir_a_jour(x)
        if "pannes" in x:
            self.pannes = x["pannes"]
        if "images" in x:
            self.images = {int(p): v for p, v in x["images"].items()}
        if "tcp" in x:
            self.tcp = {int(p): tuple(v) for p, v in x["tcp"].items()}

    def fermer(self):
        """Attend aussi la fin du lecteur : une mise à jour doit pouvoir remplacer ses fichiers."""
        self.fin.set()
        if self.etat == OUVERT and not self.garde:  # la copie protégée a ses propres fichiers
            self.fil.join(3)
        if self.processus:
            _k.WaitForSingleObject(self.processus, 4000)


# ---------------------------------------------------------------- images par seconde


class _Images:
    """Écoute chaque image envoyée à l'écran, comme PresentMon : Windows les annonce, le jeu n'est pas touché."""

    FOURNISSEUR = bytes.fromhex("5ac42e80991e834b992087c98277ba9d")  # Microsoft-Windows-DxgKrnl
    PRESENT, MOT_CLE = 184, 0x8000000

    def __init__(self, nom):
        self.nom, self.a = nom, ctypes.WinDLL("advapi32")
        self.a.OpenTraceW.restype = ctypes.c_uint64
        self.recues, self.dernieres = [], {}
        self.session, self.lecture = ctypes.c_uint64(), None
        self.marque = os.urandom(16)  # distingue notre session d'une autre du même nom
        self.a.ControlTraceW(ctypes.c_uint64(0), nom, self._reglages(), 1)  # reste d'un arrêt brutal
        if self.a.StartTraceW(ctypes.byref(self.session), nom, self._reglages(self.marque)) != 0:
            return
        # Un seul type d'événement : le reste ne nous est même pas envoyé.
        choix = ctypes.create_string_buffer(struct.pack("<BBHH", 1, 0, 1, self.PRESENT))
        filtre = ctypes.create_string_buffer(struct.pack("<QII", ctypes.addressof(choix), 6, 0x80000200))
        demande = ctypes.create_string_buffer(48)
        struct.pack_into("<I", demande, 0, 2)
        struct.pack_into("<QI", demande, 32, ctypes.addressof(filtre), 1)
        if self.a.EnableTraceEx2(self.session, self.FOURNISSEUR, 1, ctypes.c_ubyte(4), ctypes.c_uint64(self.MOT_CLE), ctypes.c_uint64(0), 0, demande) != 0:
            return
        self._noter = ctypes.WINFUNCTYPE(None, ctypes.c_void_p)(self._recevoir)  # gardé en vie : Windows l'appelle
        self._nom = ctypes.create_unicode_buffer(nom)
        journal = ctypes.create_string_buffer(448)  # EVENT_TRACE_LOGFILEW
        struct.pack_into("<Q", journal, 8, ctypes.addressof(self._nom))
        struct.pack_into("<I", journal, 28, 0x100 | 0x10000000)  # en direct, événements modernes
        struct.pack_into("<Q", journal, 424, ctypes.cast(self._noter, ctypes.c_void_p).value)
        self._ouvrir(journal)

    def _ouvrir(self, journal):
        lecture = self.a.OpenTraceW(journal)
        if lecture != 2**64 - 1:
            self.lecture = ctypes.c_uint64(lecture)
            threading.Thread(target=self._ecouter, daemon=True).start()

    def _ecouter(self):
        """Jusqu'à l'arrêt de la session. Tant que ce fil tourne, il garde en vie tout ce que Windows utilise ici."""
        self.a.ProcessTrace(ctypes.byref(self.lecture), 1, None, None)
        self.a.CloseTrace(self.lecture)
        self._noter = None

    @staticmethod
    def _reglages(marque=bytes(16)):
        x = ctypes.create_string_buffer(120 + 128)  # EVENT_TRACE_PROPERTIES
        struct.pack_into("<I", x, 0, len(x))
        x[24:40] = marque
        struct.pack_into("<II", x, 40, 1, 0x20000)
        struct.pack_into("<5I", x, 48, 64, 4, 16, 0, 0x100)
        struct.pack_into("<I", x, 68, 1)
        struct.pack_into("<I", x, 116, 120)
        return x

    def _recevoir(self, evenement):
        self.recues.append(struct.unpack("<Iq", ctypes.string_at(evenement + 12, 12)))

    def prendre(self):
        """{processus: [ms de chaque image]} depuis l'appel précédent."""
        recues, self.recues = self.recues, []
        durees = {}
        for processus, t in sorted(recues, key=lambda x: x[1]):
            avant = self.dernieres.get(processus)
            self.dernieres[processus] = t
            if avant:
                durees.setdefault(processus, []).append(round((t - avant) / 1e4, 2))
        if len(self.dernieres) > 200:
            self.dernieres = {p: t for p, t in self.dernieres.items() if p in durees}
        return {p: d for p, d in durees.items() if len(d) >= IMAGES_MIN}

    def arreter(self):
        """Par le nom, jamais par le numéro : Windows redonne celui d'une session finie à un autre programme.

        Arrêter ainsi la session d'un anti-triche, c'est l'écran bleu.
        """
        if not self.session.value:
            return
        x = self._reglages()
        if self.a.ControlTraceW(ctypes.c_uint64(0), self.nom, x, 0) == 0 and x[24:40] == self.marque:  # sinon, une autre Vigie a repris ce nom
            self.a.ControlTraceW(ctypes.c_uint64(0), self.nom, self._reglages(), 1)


# ---------------------------------------------------------------- téléchargements


class _Tcp:
    """Octets reçus par chaque programme, connexion par connexion."""

    # (famille, taille d'une ligne, adresse locale, état, processus) dans la table de Windows
    TABLES = ((2, 24, 4, 0, 20), (23, 56, 0, 48, 52))

    def __init__(self):
        self.i = ctypes.WinDLL("iphlpapi")
        self.vues, self.totaux, self.chemins = {}, {}, {}
        self.lire()

    def lire(self):
        """{processus: (octets, chemin)}."""
        encore = {}
        for famille, taille, local, etat, numero in self.TABLES:
            besoin = _D(0)
            self.i.GetExtendedTcpTable(None, ctypes.byref(besoin), False, famille, 5, 0)
            table = ctypes.create_string_buffer(besoin.value + 4096)
            besoin.value = len(table)
            if self.i.GetExtendedTcpTable(table, ctypes.byref(besoin), False, famille, 5, 0) != 0:
                continue
            for n in range(struct.unpack_from("<I", table)[0]):
                x = ctypes.string_at(ctypes.addressof(table) + 4 + n * taille, taille)
                en_boucle = x[local] == 127 if famille == 2 else x[:16] == bytes(15) + b"\1"
                if struct.unpack_from("<I", x, etat)[0] != 5 or en_boucle:  # 5 : établie
                    continue
                ligne = ctypes.create_string_buffer(x[:20] if famille == 2 else x[48:52] + x[:48])
                recus = self._octets(famille, ligne)
                if recus is None:
                    continue
                processus, cle = struct.unpack_from("<I", x, numero)[0], (famille, ligne.raw)
                encore[cle] = recus
                self.totaux[processus] = self.totaux.get(processus, 0) + max(0, recus - self.vues.get(cle, 0))
        self.vues = encore
        self.totaux = {p: v for p, v in self.totaux.items() if v and self._chemin(p)}
        self.chemins = {p: c for p, c in self.chemins.items() if p in self.totaux}
        return {p: (v, self.chemins[p]) for p, v in self.totaux.items()}

    def _octets(self, famille, ligne):
        suffixe = "" if famille == 2 else "6"
        oui, recu = ctypes.c_ubyte(1), ctypes.create_string_buffer(96)
        if getattr(self.i, f"SetPerTcp{suffixe}ConnectionEStats")(ligne, 1, ctypes.byref(oui), 0, 1, 0) != 0:
            return None
        if getattr(self.i, f"GetPerTcp{suffixe}ConnectionEStats")(ligne, 1, None, 0, 0, None, 0, 0, recu, 0, 96) != 0:
            return None
        return struct.unpack_from("<Q", recu, 16)[0]

    def _chemin(self, processus):
        if processus not in self.chemins:
            from programmes import chemin_de

            self.chemins[processus] = chemin_de(processus)
        return self.chemins[processus]


# ---------------------------------------------------------------- écrans bleus

# Celui de ses quatre paramètres qui donne l'adresse du code en faute.
_ADRESSE = {0x0A: 3, 0xD1: 3, 0x50: 2, 0x1E: 1, 0x3B: 1, 0x7E: 1, 0x1000007E: 1, 0x8E: 1, 0x116: 1, 0x117: 1, 0x119: 1}


def pilotes_du_fichier(x):
    """[(nom, début, taille)] des pilotes chargés, d'après un petit fichier d'écran bleu."""
    debut, combien = struct.unpack_from("<2I", x, 0x2030)
    if not 0 < combien < 2000 or debut >= len(x):
        return []
    for pas in range(0x80, 0xD0, 8):  # la taille d'une fiche dépend de la version de Windows
        fiches = []
        for i in range(combien):
            ici = debut + i * pas
            if ici + 0x50 > len(x):
                break
            texte = struct.unpack_from("<I", x, ici)[0]
            base, taille = struct.unpack_from("<Q", x, ici + 0x38)[0], struct.unpack_from("<I", x, ici + 0x48)[0]
            lettres = struct.unpack_from("<I", x, texte)[0] if 0 < texte < len(x) - 4 else 0
            if not 0 < lettres < 260 or base < 0xFFFF << 48 or not taille:
                break
            fiches.append((x[texte + 4 : texte + 4 + 2 * lettres].decode("utf-16-le", "replace").split("\0")[0], base, taille))
        if len(fiches) == combien:
            return fiches
    return []


def _memoire(x, adresse, taille):
    """Morceau de mémoire gardé dans le fichier, ou None."""
    debut, combien = struct.unpack_from("<2I", x, 0x2078)
    for i in range(min(combien, 5000)):
        ou = debut + 16 * i
        if ou + 16 > len(x):
            break
        base, ici, longueur = struct.unpack_from("<Q2I", x, ou)
        if base <= adresse and adresse + taille <= base + longueur:
            return x[ici + adresse - base :][:taille]
    return None


def _demande_bloquee(x, demande, appareil):
    """Écran bleu 9F : adresses des pilotes qui gardaient la demande de mise en veille, puis celui de l'appareil."""
    entete = _memoire(x, demande, 0xD0)
    appareils = []
    if entete:
        nombre, actuel = entete[0x42], entete[0x43]
        for rang in range(max(1, actuel), min(nombre, 40) + 1):
            etape = _memoire(x, demande + 0xD0 + (rang - 1) * 0x48, 0x48)
            if etape:
                appareils.append(struct.unpack_from("<Q", etape, 0x28)[0])
    for a in [*appareils, appareil]:
        fiche = a and _memoire(x, a + 8, 8)
        pilote = fiche and _memoire(x, struct.unpack("<Q", fiche)[0] + 0x18, 8)
        if pilote:
            yield struct.unpack("<Q", pilote)[0]


def suspects(x):
    """Pilotes sur le chemin de la panne, le plus probable d'abord."""
    if x[:8] != b"PAGEDU64" or len(x) < 0x2060:
        return []
    fiches = pilotes_du_fichier(x)
    code, *parametres = struct.unpack_from("<I4x4Q", x, 0x38)
    pile, longueur = struct.unpack_from("<2I", x, 0x2028)
    adresses = [parametres[_ADRESSE[code]]] if code in _ADRESSE else []
    if code == 0x9F and parametres[0] == 3:
        adresses += _demande_bloquee(x, parametres[3], parametres[1])
    longueur = max(0, min(longueur, len(x) - pile)) // 8
    adresses += struct.unpack_from(f"<{longueur}Q", x, pile) if longueur else ()
    trouves = {}
    for a in adresses:
        nom = next((n for n, base, taille in fiches if base <= a < base + taille), None)
        if nom:
            trouves.setdefault(nom, None)
    return list(trouves)


def _fabricant(nom):
    """Fabricant d'un pilote d'après son fichier, ou ""."""
    from programmes import fiche_du_fichier

    windows = r"C:\Windows\System32"
    magasin = os.path.join(windows, r"DriverStore\FileRepository")  # les pilotes graphiques ne sont que là
    dossiers = [os.path.join(windows, "drivers"), windows]
    dossiers += [os.path.join(magasin, d) for d in os.listdir(magasin)] if os.path.isdir(magasin) else []
    chemin = next((c for d in dossiers if os.path.exists(c := os.path.join(d, nom))), None)
    return fiche_du_fichier(chemin, "CompanyName") if chemin else ""


def pannes(dossier=MINIDUMPS, fabricant=_fabricant):
    """{fichier: « NVIDIA Corporation (nvlddmkm.sys) »} pour les écrans bleus où un pilote autre que Windows apparaît."""
    trouvees = {}
    try:
        fichiers = sorted((f for f in os.listdir(dossier) if f.lower().endswith(".dmp")), key=lambda f: os.path.getmtime(os.path.join(dossier, f)))[-20:]
    except OSError:
        return trouvees
    for f in fichiers:
        try:
            with open(os.path.join(dossier, f), "rb") as fichier:
                noms = suspects(fichier.read(1 << 23))
        except (OSError, struct.error):
            continue
        for nom in noms:
            societe = fabricant(nom)
            if societe and "microsoft" not in societe.lower():
                trouvees[f.lower()] = f"{societe} ({nom})"
                break
    return trouvees


# ---------------------------------------------------------------- le lecteur, lancé en administrateur


def servir(nom, identite, toujours=""):
    if not re.fullmatch(r"\w{1,40}", identite) or toujours not in ("", TOUJOURS) or not re.fullmatch(r"Vigie-[0-9a-f]{32}", nom):
        return
    if toujours:  # avant d'ouvrir le tube : la fenêtre, qui l'attend, regarde ensuite si c'est fait
        try:
            accorder("oui")
        except OSError:
            pass
    if tube := rejoindre(nom):
        import msvcrt

        with os.fdopen(msvcrt.open_osfhandle(tube, 0), "wb", buffering=0) as sortie:
            diffuser(sortie, identite, lambda: {"pannes": pannes()})


def envoyer(sortie, x):
    sortie.write(json.dumps(x, separators=(",", ":")).encode() + b"\n")


def diffuser(sortie, identite, d_abord):
    """Les mesures, chaque seconde, jusqu'à ce que la fenêtre n'écoute plus. `d_abord()` : le premier message."""
    images = _Images(identite)
    try:
        envoyer(sortie, d_abord())
        tcp = _Tcp()
        while True:
            time.sleep(1)
            envoyer(sortie, {"images": images.prendre(), "tcp": tcp.lire()})
    except OSError:
        pass  # la fenêtre est fermée
    finally:
        images.arreter()


if __name__ == "__main__":
    servir(*sys.argv[sys.argv.index("--mesures-admin") + 1 :])
