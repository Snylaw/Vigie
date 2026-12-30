"""La surveillance permanente du PC : elle attend que Windows note un problème, et regarde elle-même ce que Windows ne note pas.

Elle ne répare rien. Un seul fil, presque toujours endormi : il se lève quand un journal change, ou un instant toutes les
quelques secondes. Rien n'est lu pendant une partie, sauf si elle dure.
"""

import ctypes
import json
import queue
import struct
import threading
import time
from collections import deque
from ctypes import wintypes
from datetime import datetime, timedelta
from pathlib import Path

import apart
import evenements
from incidents import ARRET, BLEU, BLOCAGE, CRITIQUE, ELEVEE, LENTEUR, MATERIEL, MINEURE, MOYENNE, OUVERTS, PILOTE, RESEAU, Constat, Registre, sans_pilote

DEPART_S = 20  # laisser le PC finir de démarrer
PAS_S = 5  # entre deux coups d'œil de ce fil
REGROUPER_S, EN_JEU_S = 60, 15 * 60  # attendre la suite d'une erreur avant de lire ; en pleine partie, attendre bien plus
RELIRE_S = 3600  # les journaux qui ne réveillent pas
VERIFIER_S = 600  # appareils et place sur les disques
IMPORT_S = 300  # la première lecture reprend des mois de journaux
FRAIS = timedelta(minutes=3)  # après un arrêt brutal, Windows écrit encore ses rapports : attendre qu'il ait fini
RECENT = timedelta(hours=24)  # au-delà, une bulle n'apprendrait plus rien

FIGE_S = 8  # retard d'un simple réveil à partir duquel tout le PC était bloqué
SANS_REPONSE_S = 20  # une fenêtre qui charge ne répond pas toujours : Windows, lui, la dit figée après 5 secondes
PROCESSEUR, PROCESSEUR_S, PROCESSEUR_BAS = 95, 300, 80  # % ; combien de temps ; en dessous, c'est passé
MEMOIRE, MEMOIRE_S, MEMOIRE_BAS = 95, 60, 88
CHALEUR_S = 60
PLACE_GO, PLACE_PART = 3, 0.02

BOITE = "boite-noire.txt"
RELEVE_S, GARDER = 10, 90  # un relevé toutes les 10 secondes ; les 15 dernières minutes

_k, _u, _n = ctypes.WinDLL("kernel32"), ctypes.WinDLL("user32"), ctypes.WinDLL("ntdll")
_u.GetForegroundWindow.restype = wintypes.HWND
_u.IsHungAppWindow.argtypes = [wintypes.HWND]
_u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]


# ---------------------------------------------------------------- lire et ranger ce que Windows a noté


def analyser(dossier, pilotes=None, maintenant=None):
    """Lit ce qui est nouveau dans les journaux et le range. Rend les numéros des fiches touchées, ou None s'il faut revenir plus tard.

    `pilotes` : une fonction qui donne {fichier d'écran bleu: pilote en cause} ; appelée seulement s'il y a eu un arrêt brutal."""
    import enquete  # ses règles ne servent que quand il y a du nouveau

    maintenant = maintenant or datetime.now()
    registre = Registre(dossier)
    avant, lus, dernier = registre.journaux(), [], {}
    for journal in evenements.JOURNAUX:
        reponse = evenements.lire(journal, avant.get(journal, 0))
        if reponse:
            lus += reponse[0]
            dernier[journal] = reponse[1]
    if not lus and dernier == avant:
        return []
    arrets = [e for e in lus if enquete.d_un_arret(e)]
    if any(timedelta(0) <= maintenant - e.quand < FRAIS for e in arrets):
        return None
    constats = enquete.examiner(lus, registre.autour, relire_boite(dossier), pilotes() if pilotes and arrets else None)
    if not avant:  # la toute première fois : les coupures que Vigie avait déjà notées
        constats += _connexion_passee(dossier)
    return registre.noter(constats, {**avant, **dernier}, avant, maintenant)


def repondre(dossier, pilotes="null"):
    """Le programme à part : des mois de journaux d'un coup, dont la mémoire est rendue ensuite."""
    connus = json.loads(pilotes)
    return {"fiches": analyser(dossier, lambda: connus)}


def _connexion_passee(dossier):
    import diagnostic

    constats = []
    for fiche in diagnostic.charger(dossier, habitudes=False).incidents:
        try:
            constats.append(de_la_connexion(fiche))
        except (KeyError, ValueError):
            pass
    return constats


# ---------------------------------------------------------------- la boîte noire


def relire_boite(dossier):
    """[(quand, phrase, température, mémoire occupée)] : ce que Vigie mesurait, même juste avant un plantage du PC."""
    releves = []
    try:
        lignes = (Path(dossier) / BOITE).read_text("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for ligne in lignes:
        try:  # la dernière peut être coupée en plein milieu
            quand, processeur, memoire, temp, devant = ligne.split("\t")
            temp = float(temp) if temp else None
            phrase = f"processeur {processeur} %, mémoire {memoire} %" + (f", carte graphique {temp:.0f} °C" if temp else "") + (f", {devant} devant" if devant else "")
            releves.append((datetime.fromisoformat(quand), phrase, temp, int(memoire)))
        except ValueError:
            pass
    return releves


class BoiteNoire:
    """Les dernières minutes de mesures, dans un fichier où l'on ne fait qu'ajouter : une coupure n'en perd que la fin."""

    def __init__(self, dossier):
        self.fichier, self.attente, self.ecrites, self.dernier = Path(dossier) / BOITE, deque(maxlen=GARDER), None, 0.0

    def ajouter(self, m):
        if m.t - self.dernier < RELEVE_S and m.t >= self.dernier:
            return
        self.dernier = m.t
        temp = m.pc.temp if m.pc and m.pc.temp else ""
        self.attente.append(f"{datetime.fromtimestamp(m.t):%Y-%m-%d %H:%M:%S}\t{m.processeur}\t{m.memoire}\t{temp}\t{' '.join((m.jeu or '').split())}\n")

    def ecrire(self):
        lignes = []
        while self.attente:
            lignes.append(self.attente.popleft())
        if not lignes:
            return
        self.fichier.parent.mkdir(parents=True, exist_ok=True)
        if self.ecrites is None or self.ecrites > 3 * GARDER:  # au départ, puis de temps en temps : ne garder que la fin
            try:
                anciennes = self.fichier.read_text("utf-8", errors="replace").splitlines(True)[-GARDER:]
            except OSError:
                anciennes = []
            neuf = self.fichier.with_suffix(".neuf")
            neuf.write_text("".join(anciennes), "utf-8")
            neuf.replace(self.fichier)
            self.ecrites = len(anciennes)
        with open(self.fichier, "a", encoding="utf-8") as f:
            f.writelines(lignes)
        self.ecrites += len(lignes)


# ---------------------------------------------------------------- ce que Vigie voit elle-même


def programmes():
    """{programme: [temps de calcul en secondes, mémoire en octets]}, tous ses processus ensemble."""
    tampon, besoin = ctypes.create_string_buffer(1 << 20), wintypes.ULONG()
    while _n.NtQuerySystemInformation(5, tampon, len(tampon), ctypes.byref(besoin)) & 0xFFFFFFFF == 0xC0000004:
        if len(tampon) >= 1 << 25:
            return {}
        tampon = ctypes.create_string_buffer(max(2 * len(tampon), besoin.value))
    lus, debut = {}, 0
    while True:
        suivant = struct.unpack_from("<I", tampon, debut)[0]
        utilisateur, noyau = struct.unpack_from("<2q", tampon, debut + 40)
        longueur, adresse = struct.unpack_from("<H", tampon, debut + 56)[0], struct.unpack_from("<Q", tampon, debut + 64)[0]
        nom = ctypes.wstring_at(adresse, longueur // 2) if adresse else ""
        if nom:  # le processus inactif n'a pas de nom
            x = lus.setdefault(nom.removesuffix(".exe"), [0.0, 0])
            x[0] += (utilisateur + noyau) / 1e7
            x[1] += struct.unpack_from("<Q", tampon, debut + 200)[0]
        if not suivant:
            return lus
        debut += suivant


def _gourmands(avant=None, apres=None):
    """Les trois plus gros, en mémoire, ou en calcul entre deux relevés."""
    apres = programmes() if apres is None else apres
    if avant is None:
        gros = sorted(apres.items(), key=lambda x: -x[1][1])[:3]
        return ", ".join(f"{nom} ({x[1] / 2**30:.1f} Go)".replace(".", ",") for nom, x in gros if x[1] > 2**28)
    ecarts = {nom: x[0] - avant.get(nom, [0.0])[0] for nom, x in apres.items()}
    total = sum(max(0, x) for x in ecarts.values()) or 1
    return ", ".join(f"{nom} ({round(100 * x / total)} %)" for nom, x in sorted(ecarts.items(), key=lambda y: -y[1])[:3] if x > 0.05 * total)


def appareils_en_panne():
    """{identifiant: (nom, code)} des appareils branchés que Windows n'arrive pas à faire marcher."""
    from enquete import nom_d_appareil

    c = ctypes.WinDLL("cfgmgr32")
    taille, presents = wintypes.ULONG(), 0x100
    if c.CM_Get_Device_ID_List_SizeW(ctypes.byref(taille), None, presents):
        return None
    tampon = ctypes.create_unicode_buffer(taille.value)
    if c.CM_Get_Device_ID_ListW(None, tampon, taille, presents):
        return None
    pannes = {}
    for identifiant in filter(None, tampon[:].split("\0")):
        appareil, etat, code = wintypes.DWORD(), wintypes.ULONG(), wintypes.ULONG()
        if c.CM_Locate_DevNodeW(ctypes.byref(appareil), identifiant, 0) or c.CM_Get_DevNode_Status(ctypes.byref(etat), ctypes.byref(code), appareil, 0):
            continue
        if etat.value & 0x400 and code.value not in (22, 45, 47):  # 22 : désactivé exprès ; 45, 47 : débranché
            pannes[identifiant] = nom_d_appareil(identifiant), code.value
    return pannes


def place():
    """{lettre: (octets libres, taille)} des disques du PC."""
    lus = {}
    for lettre in (chr(65 + i) for i in range(26) if _k.GetLogicalDrives() >> i & 1):
        if _k.GetDriveTypeW(f"{lettre}:\\") != 3:  # une clé USB pleine n'est pas un souci
            continue
        taille, libre = ctypes.c_uint64(), ctypes.c_uint64()
        if _k.GetDiskFreeSpaceExW(f"{lettre}:\\", None, ctypes.byref(taille), ctypes.byref(libre)) and taille.value:
            lus[lettre] = libre.value, taille.value
    return lus


def _eveille_s():
    """Secondes où le PC était allumé : la mise en veille ne compte pas."""
    t = ctypes.c_uint64()
    _k.QueryUnbiasedInterruptTime(ctypes.byref(t))
    return t.value / 1e7


def _dort_a_moitie():
    """Certains portables gardent Windows allumé en veille, et suspendent les programmes : leur retard ne prouve rien."""
    capacites = ctypes.create_string_buffer(128)
    return ctypes.WinDLL("powrprof").CallNtPowerInformation(4, None, 0, capacites, 76) != 0 or capacites.raw[20] != 0


def _quelqu_un(depuis_s):
    """Quelqu'un a-t-il touché à la souris ou au clavier dans ce délai ?"""
    x = (wintypes.DWORD * 2)(8)
    _u.GetLastInputInfo(x)
    return ((_k.GetTickCount() - x[1]) & 0xFFFFFFFF) / 1000 <= depuis_s


def _fenetre_figee():
    """(numéro du processus) de la fenêtre de devant si elle ne répond plus, sinon None."""
    fenetre = _u.GetForegroundWindow()
    if not fenetre or not _u.IsHungAppWindow(fenetre):
        return None
    numero = wintypes.DWORD()
    _u.GetWindowThreadProcessId(fenetre, ctypes.byref(numero))
    return numero.value


# ---------------------------------------------------------------- les constats que Vigie fait elle-même


def _constat(cle, genre, composant, titre, description, cause, gravite, solution, bouton=("", ""), detail="", quand=None, repete=None, etat=False):
    quand = quand or datetime.now().replace(microsecond=0)
    texte = f"{quand:%d/%m/%Y %H:%M:%S}  ·  constaté par Vigie\n{detail or description}"
    return Constat(cle, genre, composant, titre, description, cause, gravite, solution, *bouton, quand, texte, repete=repete, etat=etat)


def de_la_connexion(fiche):
    """Une coupure ou une lenteur, telle que l'écran Connexion l'explique."""
    from diagnostic import expliquer
    from moteur import CAUSES, LOCAL, SERVICE

    titre, explication, programme = expliquer(fiche)
    longue = fiche["nature"] == "Coupure" and int(fiche["durée (s)"]) >= 60
    if fiche["cause"] == CAUSES[LOCAL]:
        solution = "Rapproche-toi de la box ou branche un câble. L'écran Connexion a des conseils pour ce PC."
    elif fiche["cause"] == CAUSES[SERVICE]:
        solution = "Rien à régler chez toi : attends que ce service aille mieux."
    else:
        solution = "Si ça se répète, redémarre la box, puis parles-en à ton opérateur avec ces dates."
    detail = "\n".join(f"{nom} : {valeur}" for nom, valeur in fiche.items() if valeur)
    quand = datetime.fromisoformat(fiche["début"])
    return _constat(f"connexion:{titre.lower()}", RESEAU, fiche["cause"], titre, explication, f"Programme gourmand au même moment : {programme}." if programme else "Aucun programme du PC n'en était la cause.", MOYENNE if longue else MINEURE, solution, ("Voir la connexion", "ecran:connexion"), detail, quand, MOYENNE)


def d_un_disque(alerte):
    """Ce que l'écran Disques vient de trouver."""
    gravite = CRITIQUE if alerte.genre == "panne" else ELEVEE if alerte.genre in ("secteurs", "erreurs") else MOYENNE
    nom = alerte.qui.split("|")[0]
    return _constat(f"disque:santé:{alerte.qui}:{alerte.genre}", MATERIEL, nom, alerte.titre, alerte.texte, "Un disque compte lui-même ses erreurs et son usure : c'est ce qu'il annonce.", gravite, "Sauvegarde tes fichiers importants, puis regarde l'écran Disques.", ("Voir les disques", "ecran:disques"), etat=True)


def d_un_appareil(identifiant, nom, code):
    from pilotes import PANNES

    fait = PANNES.get(str(code), "ne marche pas correctement")
    return _constat(f"appareil:{identifiant}".lower(), PILOTE, nom, f"{nom} {fait}", f"Windows n'arrive pas à se servir de cet appareil (code {code}).", "Aucun pilote ne lui convient." if code == 28 else "Son pilote a échoué, ou l'appareil lui-même ne répond pas.", MOYENNE, "Débranche-le et rebranche-le, ou redémarre. Ensuite, cherche son pilote dans Windows Update ou chez son fabricant.", ("Voir les pilotes", "ecran:pilotes"), f"Identifiant : {identifiant}\nCode de Windows : {code}", etat=True)


def d_un_disque_plein(lettre, libre, taille):
    systeme = lettre == "C"
    reste = f"{libre / 2**30:.1f} Go".replace(".", ",")
    return _constat(f"place:{lettre}", LENTEUR if systeme else MATERIEL, f"Disque {lettre}:", f"Le disque {lettre}: est presque plein", f"Il reste {reste} sur {taille / 2**30:.0f} Go.", "Windows a besoin de place pour ses mises à jour et sa mémoire : sans elle, il ralentit et des programmes plantent." if systeme else "Des fichiers ont rempli ce disque.", ELEVEE if systeme else MOYENNE, "L'écran Disques montre ce qui prend de la place. Rien n'est effacé sans toi.", ("Voir les disques", "ecran:disques"), etat=True)


class Veille:
    def __init__(self, dossier, dire, droits=None, erreur=lambda: None):
        """`dire(fiches graves)` : la base a changé ; `droits` : donne le pilote d'un écran bleu, avec l'accès complet ; `erreur` : la note dans le journal de Vigie."""
        self.dossier, self.dire, self.droits, self.erreur = Path(dossier), dire, droits, erreur
        self.registre, self.boite = Registre(dossier), BoiteNoire(dossier)
        self.arret, self.attente = threading.Event(), None
        self.demandes = queue.SimpleQueue()  # ce que les autres fils ont vu : celui-ci l'écrit
        self.jeu = None
        self.dites = {}  # fiche : quand une bulle l'a annoncée
        self.longueurs = {}  # ce qui dure : depuis combien de mesures
        self.tenues = set()  # les problèmes qui durent, déjà notés
        self.avant = None  # les programmes, au début d'un processeur à fond
        self.fil = threading.Thread(target=self._tenir, daemon=True)

    def demarrer(self):
        self.fil.start()

    def arreter(self):
        self.arret.set()
        if self.attente:
            self.attente.reveiller()
        if self.fil.is_alive():
            self.fil.join(3)

    # ------------------------------------------------------------ appelé chaque seconde par la mesure

    def mesurer(self, m):
        """Très court : la mesure de la connexion attend derrière."""
        self.jeu = m.jeu
        self.boite.ajouter(m)
        self._processeur(m)
        self._memoire(m)
        self._chaleur(m)
        self._fenetre()

    def _dure(self, nom, vrai):
        """Depuis combien de mesures d'affilée c'est vrai."""
        self.longueurs[nom] = self.longueurs.get(nom, 0) + 1 if vrai else 0
        return self.longueurs[nom]

    def _tenir_un_etat(self, cle, haut, bas, constat):
        """Noté une fois quand ça commence ; résolu quand c'est vraiment passé, pas au premier répit."""
        if haut and cle not in self.tenues:
            self.tenues.add(cle)
            self.demandes.put(constat)
        elif bas and cle in self.tenues:
            self.tenues.discard(cle)
            self.demandes.put(cle)

    def _processeur(self, m):
        depuis = self._dure("processeur", m.processeur >= PROCESSEUR and not m.jeu)  # un jeu s'en sert exprès
        if depuis == PROCESSEUR_S - 30:
            self.avant = programmes()

        def constat():
            gros = _gourmands(self.avant or {})
            return _constat("processeur:plein", LENTEUR, "Processeur", "Le processeur est à fond depuis plusieurs minutes", "Tout le reste du PC peut répondre lentement.", f"Les plus gourmands : {gros}." if gros else "Vigie n'a pas pu voir quel programme.", MINEURE, "Normal pendant un rendu, une installation ou une analyse. Sinon, ferme le programme en cause, puis relance-le.", ("Voir les performances", "ecran:performances"), etat=True)

        self._tenir_un_etat("processeur:plein", depuis >= PROCESSEUR_S, self._dure("processeur bas", m.processeur < PROCESSEUR_BAS) >= 60, constat)

    def _memoire(self, m):
        def constat():
            gros = _gourmands()
            return _constat("memoire:haute", LENTEUR, "Mémoire", "La mémoire du PC est pleine", f"Elle est occupée à {m.memoire} % : Windows se sert du disque à la place, bien plus lent.", f"Les plus gros : {gros}." if gros else "Beaucoup de programmes ouverts à la fois.", MOYENNE, "Ferme ce dont tu ne te sers pas, à commencer par les plus gros.", ("Voir la mémoire", "ecran:performances"), etat=True)

        self._tenir_un_etat("memoire:haute", self._dure("mémoire", m.memoire >= MEMOIRE) >= MEMOIRE_S, m.memoire < MEMOIRE_BAS, constat)

    def _chaleur(self, m):
        pc = m.pc
        chaud = bool(pc and pc.temp and pc.temp_limite and pc.temp >= pc.temp_limite)

        def constat():
            return _constat("carte-graphique:chaude", MATERIEL, "Carte graphique", "La carte graphique a trop chaud", f"Elle est à {pc.temp:.0f} °C, sa limite : elle ralentit pour se protéger.", "De la poussière, un ventilateur arrêté, ou un boîtier mal aéré.", MOYENNE, "Dépoussière le PC, vérifie que ses ventilateurs tournent, et limite les images par seconde du jeu.", ("Voir les performances", "ecran:performances"), f"Jeu : {m.jeu or 'aucun'}", repete=ELEVEE, etat=True)

        self._tenir_un_etat("carte-graphique:chaude", self._dure("chaleur", chaud) >= CHALEUR_S, not chaud and self._dure("frais", not chaud) >= CHALEUR_S, constat)

    def _fenetre(self):
        numero = _fenetre_figee()
        if self._dure("figée", numero is not None) != SANS_REPONSE_S:
            return

        def constat():
            import plantages
            from programmes import chemin_de

            chemin = chemin_de(numero)
            exe = chemin.rpartition("\\")[2]
            if not exe:
                return None
            nom = plantages._nom(exe, chemin)
            return _constat(f"figé:{exe.lower()}", BLOCAGE, nom, f"{nom} s'est figé", "Sa fenêtre ne répondait plus depuis une vingtaine de secondes.", "Il attendait quelque chose, ou il était débordé.", MINEURE, "Attends une minute : il se débloque parfois. Si ça revient, mets-le à jour ou réinstalle-le.", detail=f"Programme : {chemin}", repete=MOYENNE)

        self.demandes.put(constat)

    # ------------------------------------------------------------ ce que d'autres écrans ont trouvé

    def connexion(self, fiche):
        """Un incident de connexion vient de finir."""
        self.demandes.put(lambda: de_la_connexion(fiche))

    def disques(self, alertes):
        """La santé des disques vient d'être lue. Ceux qui vont bien referment leur fiche."""

        def ranger():
            constats = [d_un_disque(x) for x in alertes]
            self.registre.finir(self.registre.en_cours("disque:santé:") - {c.cle for c in constats})
            return constats

        self.demandes.put(ranger)

    # ------------------------------------------------------------ le fil

    def _tenir(self):
        """Reprend après une erreur imprévue : sinon Vigie ne surveillerait plus rien, sans le dire."""
        while not self.arret.is_set():
            try:
                self._boucle()
            except Exception:
                self.erreur()
                self.arret.wait(30)
        try:
            self._ecrire_les_demandes()
            self.boite.ecrire()
        except Exception:
            self.erreur()

    def _boucle(self):
        self.arret.wait(DEPART_S)
        if self.arret.is_set():
            return
        # Un processeur à fond ou une mémoire pleine ne survivent pas à la fermeture de Vigie : elle repart sans rien savoir.
        self.registre.finir({"processeur:plein", "memoire:haute", "carte-graphique:chaude"} - self.tenues, "Résolu : ce n'est plus le cas")
        self.attente = self.attente or evenements.Attente()
        lire = verifier = entretenir = ecrire = 0.0
        surveiller = not _dort_a_moitie()
        while not self.arret.is_set():
            maintenant = time.monotonic()
            self._ecrire_les_demandes()
            if maintenant >= ecrire:
                self.boite.ecrire()
                ecrire = maintenant + 30
            if maintenant >= lire:
                lire = maintenant + (RELIRE_S if self.lire() else FRAIS.total_seconds())
            if maintenant >= verifier and not self.jeu:
                self._verifier()
                verifier = maintenant + VERIFIER_S
            if maintenant >= entretenir:
                self.registre.entretenir()
                entretenir = maintenant + 12 * 3600
            avant = _eveille_s()
            if self.attente.attendre(PAS_S):
                lire = min(lire, time.monotonic() + (EN_JEU_S if self.jeu else REGROUPER_S))
            retard = _eveille_s() - avant - PAS_S
            if surveiller and retard >= FIGE_S and not self.arret.is_set() and _quelqu_un(retard + 120):
                self._pc_fige(retard)

    def _pc_fige(self, secondes):
        fin = datetime.now().replace(microsecond=0)
        self._noter([_constat("pc:figé", BLOCAGE, "PC", "Tout le PC s'est bloqué un moment", f"Plus rien n'avançait pendant environ {secondes:.0f} secondes, puis il est reparti.", "Un pilote, un disque lent à répondre ou une mémoire pleine. Les incidents notés à la même minute donnent souvent la réponse.", MOYENNE, "Si ça se répète, regarde d'abord la santé des disques, puis mets tes pilotes à jour.", ("Voir les disques", "ecran:disques"), f"Bloqué de {fin - timedelta(seconds=round(secondes)):%H:%M:%S} à {fin:%H:%M:%S}.", fin - timedelta(seconds=round(secondes)), ELEVEE)])

    def lire(self):
        """Range ce que Windows a noté. False : un arrêt du PC est trop récent, il faut repasser."""

        def pilotes():
            return self.droits.lire_pannes() if self.droits else None

        if self.registre.journaux():
            touchees = analyser(self.dossier, pilotes)
            if touchees is None:
                return False
        else:
            reponse = apart.demander("veille", str(self.dossier), json.dumps(pilotes()), delai_s=IMPORT_S)
            if reponse is None:  # raté : inutile d'insister tout de suite
                return True
            touchees = reponse["fiches"]
            if touchees is None:
                return False
        if touchees:
            from enquete import piste_memoire

            piste = piste_memoire(self.registre.lister())
            touchees = touchees + (self.registre.noter([piste]) if piste else [])
        self._annoncer(touchees)
        return True

    def chercher_les_pilotes(self):
        """Pour les écrans bleus déjà notés : l'accès complet a pu être donné après."""
        if self.droits and any(map(sans_pilote, self.registre.lister())):
            pilotes = self.droits.lire_pannes()
            if pilotes:
                self.registre.donner_les_pilotes(pilotes)

    def _verifier(self):
        constats, vus = [], set()
        pannes = appareils_en_panne()
        if pannes is not None:
            constats += [d_un_appareil(x, *y) for x, y in pannes.items()]
        for lettre, (libre, taille) in place().items():
            seuil = min(PLACE_GO * 2**30, PLACE_PART * taille)
            plein = f"place:{lettre}" in self.registre.en_cours("place:")
            if libre < (seuil * 1.5 if plein else seuil):
                constats.append(d_un_disque_plein(lettre, libre, taille))
        vus = {c.cle for c in constats}
        finis = self.registre.en_cours("place:") - vus
        if pannes is not None:
            finis |= self.registre.en_cours("appareil:") - vus
        if finis:
            self.registre.finir(finis)
            self.dire([])
        self._noter(constats)

    def _ecrire_les_demandes(self):
        constats, finis = [], []
        while True:
            try:
                demande = self.demandes.get_nowait()
            except queue.Empty:
                break
            if isinstance(demande, str):
                finis.append(demande)
                continue
            trouve = demande()
            constats += trouve if isinstance(trouve, list) else [trouve] if trouve else []
        self._noter(constats)
        if finis:  # après : un problème très bref commence et finit entre deux passages
            self.registre.finir(finis, "Résolu : ce n'est plus le cas")
            self.dire([])

    def _noter(self, constats):
        if constats:
            self._annoncer(self.registre.noter(constats))

    def _annoncer(self, touchees):
        """Prévient la fenêtre. Seul ce qui est grave et récent mérite une bulle, une fois par jour ; un disque a déjà la sienne."""
        if not touchees:
            return
        maintenant, graves = datetime.now(), []
        for numero in touchees:
            fiche = self.registre.fiche(numero)
            grave = fiche.gravite == CRITIQUE or fiche.genre in (BLEU, ARRET) or fiche.cle == "arret:bouton"
            if grave and fiche.statut in OUVERTS and maintenant - fiche.derniere < RECENT and not fiche.cle.startswith("disque:santé:") and maintenant - self.dites.get(numero, datetime.min) > RECENT:
                self.dites[numero] = maintenant
                graves.append(fiche)
        self.dire(graves)
