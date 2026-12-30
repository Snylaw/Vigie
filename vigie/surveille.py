"""Fenêtre de surveillance de la connexion."""

import ctypes
import ctypes.wintypes
import gc
import os
import queue
import sys
import textwrap
import threading
import time
import tkinter as tk
import webbrowser
from collections import deque
from datetime import datetime
from tkinter import messagebox, ttk

import acces
import apart
import bruits
import cadre
import demarrage
import diagnostic
import garde
import maj
import moniteurs
import mouvement
import plateau
import rythme
from dessin import COULEURS, Bouton, BoutonsFenetre, Champ, Defilant, EnTete, Heures, Infobulle, Menu, Panneau, Progression, Telechargement, arrondir, avancement, choisir_theme, icone, lettre, lier, logo, melange, police, preparer_polices, rattraper, restant, retarder, reteindre, theme_de_windows
from droits import ABSENT, ECHEC, OUVERT, Droits
from droits import ATTENTE as EN_ATTENTE
from mascotte import Marque
from moteur import ACCES, CAUSES, DNS, LIGNE, LOCAL, LOIN, OPERATEUR, SERVICE, Journal, Surveillance, etat_memoire, nombre, ouvrir_dossier
from mouvement import LENT, NORMAL, VITE, Pile, animer, finir_les_scenes, fondre, montrer_d_un_coup, occupe, oublier_le_pli, permis, plier, poser_bulle, prevoir_le_pli, retenir, retirer_bulle, sauter_les_dessous, tout_finir
from orbite import Orbite, Semaine
from ouverture import Ouverture
from plan_ecrans import BoutonsEcrans, Pousseur
from programmes import INCONNU
from veille import Veille

DOSSIER = demarrage.JOURNAUX
NOM = "Vigie"
# Icônes de la police « Segoe MDL2 Assets », fournie avec Windows 10 et 11.
WIFI, PERFORMANCES, PLANTAGES, DEMARRAGE, DISQUES, LOGICIELS, PILOTES, OPTIMISER, CONFIG, SON, DESINSTALLER, CENTRE = "\ue701", "\uec4a", "\uebe8", "\ue7e8", "\ueda2", "\ue71d", "\ue950", "\ue945", "\ue977", "\ue7f6", "\ue74d", "\ue9d9"
PREPARER_MS, PAUSE_MS = 700, 120  # sans toucher au PC avant de construire les écrans d'avance ; entre deux
DEPLIE, REDUIT = 224, 64  # largeur du menu
PARAMETRES = "\ue713"
ACCES_MS = 1500  # la fenêtre est là, le logo posé : le moment de faire visiter, ou de demander l'accès complet
RETOUR, SUITE = "\ue72b", "\ue76c"
VALIDE, ATTENTION, ERREUR, INFORMATION, ATTENTE = "\ue930", "\ue7ba", "\uea39", "\ue946", "\ue916"
# Une recherche de mise à jour ne lit que quelques centaines d'octets : souvent, pour l'annoncer presque aussitôt.
PREMIERE_MAJ_S, REFAIRE_MAJ_S, PRETE_MAJ_S, EN_JEU_MAJ_S = 5, 120, 3600, 30
PLEIN_ECRAN_MAJ_S = 3 * 3600  # un PC qui ne quitte jamais le plein écran se met à jour quand même
RELANCE_S = 3  # délai entre deux essais
THEME_S = 2  # entre deux coups d'œil au thème de Windows, quand Vigie le suit
IMAGES = {"60": 60, "aucune": 0}  # l'écran Paramètres, puis mouvement.IMAGES
PILOTE_S = 240  # un nouveau pilote graphique : cherché bien après le démarrage
DISQUES_S, REFAIRE_DISQUES_S = 180, 12 * 3600  # santé des disques : une fois le PC démarré, puis de temps en temps
PRESENT_S, ABSENT_S = 60, 20  # une bulle importante attend que quelqu'un touche au PC ; délai entre deux coups d'œil
TEST_S = 25  # ce que dure d'habitude un test de débit
DETOURS = "detours.json"  # detours.FICHIER, sans charger ce module pour rien
PATIENCE = 90  # coups d'œil : une demi-heure de plein écran, puis tant pis. Un PC qui ne sert qu'aux films ne la verrait jamais
CALME_S, CALME_DERRIERE_S = 10, 3  # temps sans toucher au PC avant de la relancer : Vigie devant ; ouverte derrière autre chose

VERDICTS = {
    LOCAL: ("Souci entre ton PC et la box", "Ta box tarde à répondre. Ta ligne internet n'est pas en cause.", "panne"),
    LIGNE: ("La box répond, pas internet", "Le problème vient de la ligne ou de l'opérateur.", "panne"),
    DNS: ("Les sites ne s'ouvrent plus", "Internet marche, mais le service qui trouve leur adresse (DNS) ne répond plus.", "alerte"),
    SERVICE: ("Un service rame, pas ta connexion", "Le reste d'internet répond bien.", "alerte"),
}
PRECISIONS = {
    ACCES: "Ça coupe entre ta box et ton opérateur : box, prise ou fibre.",
    OPERATEUR: "Ta ligne marche : ça coupe chez ton opérateur ou juste après.",
    LOIN: "Ta ligne et ton opérateur vont bien : ça coupe plus loin.",
}
GRAVITES = {
    diagnostic.PROBLEME: (ERREUR, "panne"),
    diagnostic.CONSEIL: (ATTENTION, "alerte"),
    diagnostic.BIEN: (VALIDE, "ok"),
    diagnostic.INFO: (INFORMATION, "doux"),
}


def nom_box(ssid):
    """Nom de la box d'après celui du Wi-Fi d'origine."""
    debuts = (("livebox", "Livebox"), ("freebox", "Freebox"), ("bbox", "Bbox"), ("sfr", "Box SFR"))
    return next((nom for debut, nom in debuts if ssid.lower().startswith(debut)), "Box")


def gourmand(programme):
    return f"{programme[0]}, {nombre(programme[1])} Mbit/s" if programme else "–"


def duree(s):
    s = int(s)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    return f"{s // 3600} h {s % 3600 // 60:02d}"


def _son_eteint(dossier):
    """L'interrupteur de l'écran Son, lu sans charger egaliseur.py."""
    try:
        return b'"actif": false' in (dossier / "son.json").read_bytes()
    except OSError:
        return False


def _separe(dossier):
    """(volume pour soi, volume pour les autres, sortie choisie) si les partages Discord doivent avoir deux volumes, sinon None."""
    try:
        if b'"partage": [' not in (dossier / "son.json").read_bytes():
            return None  # jamais servi : rien à charger
    except OSError:
        return None
    if _son_eteint(dossier):
        return None
    from egaliseur import Choix

    x = Choix(dossier).partage
    return x[1:] if x and x[0] else None


class _Saisie(ctypes.Structure):
    _fields_ = [("taille", ctypes.c_uint), ("heure", ctypes.c_uint)]


def _sans_toucher_s():
    """Secondes depuis le dernier geste, souris ou clavier."""
    s = _Saisie(ctypes.sizeof(_Saisie))
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(s))
    return ((ctypes.windll.kernel32.GetTickCount() - s.heure) & 0xFFFFFFFF) / 1000


def _plein_ecran(verrouille=True):
    """Un film, une présentation, un jeu que Vigie ne connaît pas ; ou un écran verrouillé, sauf si `verrouille` est faux."""
    etat = ctypes.c_int()
    ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(etat))
    if etat.value == 1:
        return verrouille
    return _couvre_tout() if etat.value == 2 else 2 < etat.value < 5  # 2 : il suffit d'un jeu laissé ouvert derrière


def _couvre_tout():
    """La fenêtre de devant cache-t-elle tout son écran, barre des tâches comprise ?"""
    u, w = ctypes.windll.user32, ctypes.wintypes
    fenetre, place, ecran = w.HWND(u.GetForegroundWindow()), w.RECT(), (w.LONG * 10)(40)
    if u.GetWindowThreadProcessId(fenetre, None) == u.GetWindowThreadProcessId(w.HWND(u.GetShellWindow()), None):  # le bureau
        return False
    if u.GetWindowLongW(fenetre, -16) & 0x1C00000 == 0x1C00000:  # seulement agrandie : elle a gardé sa barre de titre
        return False
    u.GetWindowRect(fenetre, ctypes.byref(place))
    u.GetMonitorInfoW(ctypes.c_void_p(u.MonitorFromWindow(fenetre, 2)), ecran)
    gauche, haut, droite, bas = ecran[1:5]
    return place.left <= gauche + 1 and place.top <= haut + 1 and place.right >= droite - 1 and place.bottom >= bas - 1


class Fenetre(tk.Tk):
    # Pour les autres écrans, qui n'importent pas ce fichier.
    VALIDE, ATTENTION, ERREUR, INFORMATION = VALIDE, ATTENTION, ERREUR, INFORMATION
    icone, duree = staticmethod(icone), staticmethod(duree)

    def __init__(self, dossier=DOSSIER, transparente=False):
        """`transparente` : elle se prépare sans se voir, le temps d'entrer() ou de se cacher."""
        super().__init__()
        self.opacite, self.fermee = 0.0 if transparente else 1.0, False
        if transparente:
            self.attributes("-alpha", 0.0)
        self.tk.createcommand("bgerror", lambda _: None)  # sinon Tk ouvre lui-même une boîte d'erreur, en anglais
        self.title(NOM)
        self.iconphoto(True, *(logo(x) for x in (16, 20, 24, 32, 40, 48, 64)))  # iconbitmap() n'en garde qu'une, que Windows rétrécit
        preparer_polices(self)
        self.c = COULEURS
        echelle = self.winfo_fpixels("1i") / 96
        self.px = px = lambda n: round(n * echelle)
        self.withdraw()  # elle se montre dans _centrer()
        self.update_idletasks()  # Windows n'a pas de fenêtre avant
        self.cadre = cadre.installer(self, px(EnTete.HAUTEUR), px(BoutonsFenetre.LARGEUR), px(5))
        titre = px(30) if self.cadre else 0  # la barre de Windows ne compte pas dans la hauteur, celle-ci si
        self.geometry(f"{px(1160)}x{px(800) + titre}")
        self.minsize(px(1160), px(800) + titre)  # sa taille d'ouverture : elle s'agrandit, sans rapetisser
        self.dossier = dossier
        self.incident_grave = False  # un incident grave vient d'arriver, et le Centre des incidents n'a pas été ouvert depuis
        self.points = deque(maxlen=600)  # None : trou dans les mesures (PC en veille)
        self.reseau, self.voisins, self.test = {}, [], None
        self.constats = None
        self.en_panne = False
        self.alertes = []  # disques qui s'abîment, tant que l'écran Disques n'a pas été ouvert
        self.alerte_attend, self.patience = False, PATIENCE  # le bon moment pour le dire
        self.derniere = self.bulle = None
        self.droits = Droits(demarrage.IDENTITE)
        self.droits.garde = acces.garde()
        self.droits_vus = self._etat_des_droits()
        self.accord_demande = False  # celui de compter les images, une fois pour toutes
        self.telechargement = None  # la barre, quand il y a une mise à jour
        self.surveillance = Surveillance(dossier, self.droits)
        self.veille = self.surveillance.veille = Veille(dossier, lambda graves: self.surveillance.sorties.put(("incidents", graves)), self.droits, self.surveillance.journal.erreur)
        choix = self.surveillance.journal.reglages()
        self._appliquer(choix)
        self.choix_theme, self.replie = choix.get("theme", "auto"), "menu_replie" in choix
        self.theme = theme_de_windows() if self.choix_theme == "auto" else self.choix_theme
        choisir_theme(self.theme)
        self._construire()
        self.choisir("direct")
        self.aller("connexion")
        self._centrer()
        self.taille_vue, self.fige = None, None
        self.agrandir_la_bas, self.pousseur = False, None
        self.bind("<Configure>", self._retaille, add=True)
        self._teinter_cadre(self.c["menu"])
        icones = {"ok": demarrage.ICONE, "panne": demarrage.ICONE_PANNE}
        self.plateau = plateau.Plateau(self.surveillance.sorties, icones, NOM, self.surveillance.arreter)
        self.plateau.sombre, self.plateau.cherche = self.theme == "sombre", demarrage.INSTALLE
        self.surveillance.demarrer()
        self.veille.demarrer()
        self.partage = None  # le son à deux volumes, chargé la première fois qu'il sert
        separe = _separe(dossier)
        if separe or (dossier / DETOURS).exists():  # activé une fois pour toutes ; ou une appli attend encore qu'on lui rende sa sortie
            self.ouvrir_partage()
        if separe:
            self.partage.activer(*separe)
        self.protocol("WM_DELETE_WINDOW", self.fermer)
        self.after(200, self._relever)
        self.after(THEME_S * 1000, self._suivre_windows)
        self.after(1500, self._diagnostiquer)
        self.after(DISQUES_S * 1000, self._garder_disques)
        self.after(PILOTE_S * 1000, self._guetter_pilote)
        self.maj_prete, self.maj_ratees = None, 0  # version prête à installer ; échecs de suite
        self.etat_maj, self.prochaine_maj = "", None  # ce qu'en dit l'écran Paramètres ; l'attente avant la prochaine recherche
        self.maj_refusee = None  # version qui n'a pas pu s'installer : ne plus essayer sans un clic
        self.plein_ecran = None  # depuis quand il retient une mise à jour
        if demarrage.INSTALLE:  # depuis les sources, il n'y a rien à remplacer
            self.after(2000, self._annoncer_installee)
            self.prochaine_maj = self.after(PREMIERE_MAJ_S * 1000, self._chercher_maj)

    # ------------------------------------------------------------ construction

    def _styles(self):
        c, px = self.c, self.px
        s = ttk.Style(self)
        s.theme_use("default")  # le thème natif de Windows refuse les couleurs
        s.configure("Treeview", background=c["carte"], fieldbackground=c["carte"], foreground=c["texte"], borderwidth=0, rowheight=px(30), font=police(10))
        s.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        s.map("Treeview", background=[("selected", c["survol"])], foreground=[("selected", c["texte"])])
        s.configure("Treeview.Heading", background=c["carte"], foreground=c["doux"], relief="flat", borderwidth=0, padding=(px(4), px(4)), font=police(9))
        s.map("Treeview.Heading", background=[("active", c["carte"])])
        # Sans rien à faire défiler, la barre se désactive : elle se fond alors dans la page.

    def texte(self, parent, texte="", taille=10, gras=False, couleur="texte", fond=None, **options):
        """`fond` : celui de `parent`, sinon."""
        return tk.Label(parent, text=texte, font=police(taille, gras), fg=self.c[couleur], bg=self.c[fond] if fond else parent["bg"], anchor="w", justify="left", bd=0, padx=0, **options)

    def grand(self, parent, texte, taille, couleur="texte"):
        return tk.Label(parent, text=texte, font=lettre(taille), fg=self.c[couleur], bg=parent["bg"], anchor="w", justify="left", bd=0, padx=0, pady=0)

    def bouton(self, parent, texte, action, principal=False, largeur=0):
        return Bouton(parent, self.px, texte, action, principal, largeur)

    def _teinter_cadre(self, m):
        """La barre de titre suit le thème, et prend cette couleur, celle du menu, quand Windows 11 le permet."""
        cadre = ctypes.windll.user32.GetParent(self.winfo_id())
        for reglage, valeur in ((20, int(self.theme == "sombre")), (35, int(m[5:7] + m[3:5] + m[1:3], 16))):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(cadre, reglage, ctypes.byref(ctypes.c_int(valeur)), 4)

    def _retenir(self, nom, valeur):
        try:
            self.surveillance.journal.regler(nom, valeur)
        except OSError:  # disque plein ou fichier bloqué : le choix vaut au moins jusqu'à la fermeture
            self.surveillance.journal.erreur()

    def reglages(self):
        """Les choix de l'écran Paramètres, entre autres. Celui de départ n'y est pas."""
        return self.surveillance.journal.reglages()

    def regler(self, nom, valeur):
        """Un choix de l'écran Paramètres : retenu, et suivi tout de suite. Vide : celui de départ."""
        self._retenir(nom, valeur)
        self._appliquer(self.reglages())

    def _appliquer(self, choix):
        mouvement.IMAGES = IMAGES.get(choix.get("images"))
        bruits.FINI, bruits.CRAN = "son_fini" not in choix, "son_cran" not in choix
        volume = choix.get("volume", "")
        bruits.VOLUME = min(bruits.VOLUME_MAX, max(1, int(volume))) if volume.isdecimal() else bruits.VOLUME_DEPART

    def changer_theme(self, nom):
        """« clair », « sombre », ou « auto » : celui de Windows."""
        if nom != self.choix_theme:
            self.choix_theme = nom
            self._retenir("theme", "" if nom == "auto" else nom)
        self._prendre_theme(theme_de_windows() if nom == "auto" else nom)

    def _suivre_windows(self):
        self.after(THEME_S * 1000, self._suivre_windows)
        if self.choix_theme == "auto" and not occupe(self):
            self._prendre_theme(theme_de_windows())

    def _prendre_theme(self, nom):
        """Rien n'est refait : ce qui est ouvert, déplié ou en cours le reste."""
        if nom == self.theme:
            return
        self.theme, self.plateau.sombre = nom, nom == "sombre"
        avant = self.c["menu"]

        def changer():
            for page in self._recouverts():
                retarder(page)
            reteindre(self, nom)
            oublier_le_pli(self)
            retenir(self, True)

        fondre(self, changer, LENT, pendant=lambda part: self._teinter_cadre(melange(avant, self.c["menu"], part)), fin=self._rattraper)

    def _recouverts(self):
        return [x for pile in (self.pile, self.pile_onglets) for x in pile.pages if x is not pile.devant]

    def _rattraper(self):
        """Les écrans recouverts changent de couleur ensuite, un par un : le clic n'attend que celui qui se voit."""
        page = next((x for x in self._recouverts() if getattr(x, "couleurs", None)), None)
        retenir(self, bool(page))
        if page:
            try:
                rattraper(page)
            finally:  # une page ratée ne doit pas faire attendre les mesures pour toujours
                self.after(10, self._rattraper) if permis(self) else self._rattraper()

    def repeindre(self):
        """Appelé par reteindre()."""
        self._styles()

    def _construire(self):
        c, px = self.c, self.px
        self.configure(bg=c["menu"])
        self._styles()
        self.corps = tk.Frame(self, bg=c["fond"])
        self.visite, self.rang_visite, self.visite_coupee = None, 0, False  # la visite guidée en cours ; où elle en est ; fermée avant la fin
        for evenement, suivre in (("<Configure>", self._suivre_visite), ("<Unmap>", self._couper_visite), ("<Map>", self._reprendre_visite)):
            self.bind(evenement, lambda e, suivre=suivre: e.widget is self and suivre(), add=True)
        self._construire_menu()
        self.coins = arrondir(self, self.corps, px(18), c["fond"], c["menu"])
        connexion = tk.Frame(self, bg=c["fond"])
        # Un écran par fonction. Une fonction : pour ne la charger qu'à sa première ouverture.
        self.ecrans = {"connexion": lambda: connexion, "centre": self._creer_centre, "performances": self._creer_performances, "optimiser": self._creer_optimiser, "config": self._creer_config, "son": self._creer_son, "plantages": self._creer_plantages, "demarrage": self._creer_demarrage, "disques": self._creer_disques, "logiciels": self._creer_logiciels, "desinstaller": self._creer_desinstaller, "pilotes": self._creer_pilotes, "acces": self._creer_acces, "parametres": self._creer_parametres}
        self._construire_tete(connexion)
        self.zone_onglets = tk.Frame(connexion, bg=c["fond"])
        self.zone_onglets.pack(fill="both", expand=True)
        self.pile, self.pile_onglets = Pile(self.corps), Pile(self.zone_onglets, px(28), px(18))
        self.deja_vus = set()  # écrans qui ont quelque chose à montrer dès leur arrivée
        self.preparation = None
        sauter_les_dessous(self, (self.pile, self.pile_onglets))
        self.corps.bind("<Configure>", lambda _: (self.pile.ecarter(), self._preparer(PREPARER_MS)))
        self.zone_onglets.bind("<Configure>", lambda _: self.pile_onglets.ecarter())
        self.onglets = {cle: tk.Frame(self.zone_onglets, bg=c["fond"]) for cle in ("direct", "incidents", "diagnostic")}
        self._construire_direct(self.onglets["direct"])
        self._construire_incidents(self.onglets["incidents"])
        self._construire_diagnostic(self.onglets["diagnostic"])
        self.fiches = {}  # ligne de la liste : son explication
        historique = diagnostic.charger(self.dossier, habitudes=False)  # une seconde plus tard, avec le diagnostic
        passe = [(x["début"], self._ajouter_fiche, x) for x in historique.incidents] + [(x["heure"], self._ajouter_lag, x) for x in historique.lags]
        for _, ajouter, fiche in sorted(passe, key=lambda x: x[0])[-100:]:
            ajouter(fiche)
        self.semaine.surveiller({x["minute"] for x in historique.minutes})
        self.debits = diagnostic.dernier_test(self.dossier)  # (date, reçus, envoyés) du dernier test
        self._montrer_essai(historique.essai)

    def _construire_menu(self):
        c, px = self.c, self.px
        self.barre = menu = tk.Frame(self, bg=c["menu"])
        self.marque = Marque(menu)
        self.entete = EnTete(menu, px, self._plier, ("Réduire le menu    Ctrl+B", "Déplier le menu    Ctrl+B"))
        self.entete.prevoir = self._prevoir_le_pli
        self.entete.pack(anchor="e", padx=px(12), pady=(self.cadre.haut if self.cadre else px(8), 0))  # le haut reste vide
        if self.cadre:
            self.cadre.laisser_passer(menu)  # pas le logo : réduit, il est dans la barre, et la souris le réveille
            self.boutons_fenetre = BoutonsFenetre(self, px, self.cadre)
            self.boutons_fenetre.place(relx=1, y=0, anchor="ne")
        groupes = (
            ("Surveiller", (("connexion", WIFI, "Connexion"), ("centre", CENTRE, "Centre des incidents"), ("performances", PERFORMANCES, "Performances"))),
            ("Améliorer", (("optimiser", OPTIMISER, "Optimisation"), ("config", CONFIG, "Composants"), ("son", SON, "Son"))),
            ("Entretenir", (("plantages", PLANTAGES, "Plantages"), ("demarrage", DEMARRAGE, "Démarrage"), ("disques", DISQUES, "Disques"), ("logiciels", LOGICIELS, "Logiciels"), ("desinstaller", DESINSTALLER, "Désinstaller"), ("pilotes", PILOTES, "Pilotes"))),
        )
        self.menu = Menu(menu, px, groupes, self._choisir_au_menu)
        self.menu.pack(fill="x", padx=px(12))
        self.menu.eteindre("son", _son_eteint(self.dossier))
        for cle in ("centre", "desinstaller"):
            self.menu.nouveau(cle, not self.reglages().get(f"{cle}_vu"))
        self.pied = Menu(menu, px, (("", (("parametres", PARAMETRES, "Paramètres"),)),), self.aller)
        self.pied.pack(side="bottom", fill="x", padx=px(12), pady=(0, px(8)))
        self.bascule = BoutonsEcrans(self, px, self.aller_sur)  # à gauche des boutons de la fenêtre, s'il y a plusieurs écrans
        self.suite_ecrans = None
        self.bind("<Control-b>", self._plier_au_clavier)
        self._ranger_menu()

    @property
    def _bord(self):
        """Largeur du menu, une fois rangé."""
        return self.px(REDUIT if self.replie else DEPLIE)

    def _plier_au_clavier(self, e):
        if not e.state & 0x20000 and not isinstance(self.focus_get(), tk.Entry):  # Alt, c'est le raccourci des bugs ; dans un texte, il recule
            self._plier()

    def _plier(self):
        de, self.replie = self._bord, not self.replie
        self._retenir("menu_replie", "oui" if self.replie else "")
        plier(self, self.pile.devant, de, self._bord, self._ranger_menu)

    def _prevoir_le_pli(self):
        def retourner():
            self.replie = not self.replie
            self._ranger_menu()

        prevoir_le_pli(self, self.pile.devant, self.px(DEPLIE if self.replie else REDUIT), retourner, retourner)

    def _ranger_menu(self):
        """La mise en page d'arrivée : la page à côté du menu déplié, ou réduit à ses icônes."""
        px, bord = self.px, self._bord
        haut = self.cadre.haut if self.cadre else px(2)
        self.corps.place(x=bord, y=haut, relwidth=1, width=-bord - px(10), relheight=1, height=-haut - px(10))
        self.barre.place(x=0, y=0, width=bord, relheight=1)
        self.barre.lift()
        if self.replie and not self.cadre:  # il n'y a de place que pour le bouton
            self.marque.place_forget()
        else:  # réduit, le logo monte dans la barre ; mouvement.plier() le fait glisser
            self.marque.poser(logo(px(20 if self.replie else 24)))
            self.marque.place(x=px(32), y=px(EnTete.HAUTEUR) // 2 + (0 if self.replie else self.cadre.haut if self.cadre else px(8)), anchor="center")  # au-dessus des icônes du menu
        for x in (self.entete, self.menu, self.pied):
            x.plier(self.replie)
        if self.telechargement:
            if self.replie:
                self.telechargement.pack_forget()
            else:
                self.telechargement.pack(side="bottom", fill="x", padx=px(20), pady=(px(4), px(8)), before=self.pied)

    def defilant(self, parent):
        return Defilant(parent, self.px, self.c)

    def _creer_parametres(self):
        from page_parametres import PageParametres

        return PageParametres(self, self)

    def _creer_performances(self):
        from page_performances import PagePerformances

        self.memoire_go = etat_memoire()[1]
        return PagePerformances(self, self)

    def _creer_pilotes(self):
        from page_cartes import PagePilotes
        from pilote_maj import mettre_a_jour
        from pilotes import verifier

        return PagePilotes(self, self, "Pilotes", verifier, 24 * 3600, mettre_a_jour, "Windows demande ton accord, puis Vigie télécharge le pilote (environ 1 Go) et ouvre l'installateur NVIDIA. Ne ferme pas Vigie.", duree=12)

    def _creer_logiciels(self):
        from logiciels import mettre_a_jour, verifier
        from page_cartes import PageLogiciels

        return PageLogiciels(self, self, "Logiciels", verifier, 24 * 3600, mettre_a_jour, "Téléchargement et installation. Ça peut prendre quelques minutes.", duree=3)

    def _creer_desinstaller(self):
        from desinstaller import agir, verifier
        from page_desinstaller import PageDesinstaller

        return PageDesinstaller(self, self, "Désinstaller", verifier, 300, agir, "Termine la désinstallation dans la fenêtre qui s'est ouverte.", duree=3)

    def _creer_demarrage(self):
        from lancements import regler, verifier
        from page_suivi import PageDemarrage

        return PageDemarrage(self, self, "Démarrage", verifier, 300, regler, duree=2)

    def _creer_disques(self):
        from page_disques import PageDisques

        return PageDisques(self, self, self._disques_regardes)

    def _creer_optimiser(self):
        from optimiser import agir, verifier
        from page_optimiser import PageOptimiser

        return PageOptimiser(self, self, lambda: verifier(self.surveillance), lambda demande: agir(demande, self.surveillance))

    def _creer_config(self):
        from page_config import PageConfig

        return PageConfig(self, self)

    def _creer_son(self):
        from page_son import PageSon

        return PageSon(self, self)

    def _creer_acces(self):
        from page_acces import PageAcces

        return PageAcces(self, self)

    def _creer_centre(self):
        from page_incidents import PageIncidents
        from reparer import agir

        return PageIncidents(self, self, self.veille, agir)

    def _creer_plantages(self):
        from page_suivi import PagePlantages
        from plantages import verifier

        def reparer(demande):
            from reparer import agir

            return agir(demande)

        manque = ("Écran bleu", "Vigie ne peut pas lire quel pilote a causé l'écran bleu. Windows réserve ces fichiers à l'administrateur.")
        attente = "C'est en cours, et ça peut prendre 20 minutes. Tu peux continuer à utiliser ton PC : ne l'éteins pas, c'est tout."
        return PagePlantages(self, self, "Plantages", lambda: verifier(self.droits.lire_pannes()), 300, reparer, attente, manque, duree=7)

    def _construire_tete(self, connexion):
        """Où on est et ce qui s'y passe ; à droite, ce qui sert partout. Un détail ouvert a sa flèche de retour."""
        c, px = self.c, self.px
        tete = tk.Frame(connexion, bg=c["fond"], height=px(74))
        tete.pack(fill="x", padx=px(28), pady=(px(18), px(12)))
        tete.pack_propagate(False)
        self.retour = self.bouton(tete, RETOUR, lambda: self.choisir("direct"), largeur=px(38))
        self.retour.configure(font=icone(11), text=RETOUR)
        self.bouton_lag = self.bouton(tete, "Expliquer un lag", self._signaler_lag, principal=True)
        self.bouton_lag.pack(side="right", anchor="n", pady=(px(6), 0))
        self.bouton_test = self.bouton(tete, "Tester ma connexion", self._lancer_test)
        self.bouton_test.pack(side="right", anchor="n", padx=(0, px(8)), pady=(px(6), 0))
        self.noms = tk.Frame(tete, bg=c["fond"])
        self.noms.pack(side="left", fill="both", expand=True)
        self.nom_onglet = self.grand(self.noms, "Connexion", 24)
        self.nom_onglet.pack(fill="x")
        self.verdict = self.texte(self.noms, "", 10, couleur="doux")
        self.verdict.pack(fill="x", pady=(px(4), 0))
        bulle = Infobulle(self)
        for x, texte in ((self.retour, "Retour    Échap"), (self.bouton_test, "Dure 25 secondes, et ralentit ta connexion pendant ce temps"), (self.bouton_lag, "Ça vient de ramer ? Vigie te dit pourquoi")):
            x.bind("<Enter>", lambda _, x=x, texte=texte: bulle.montrer(texte, x.winfo_rootx(), x.winfo_rooty() + x.winfo_height() + px(20), 400), add=True)
            for evenement in ("<Leave>", "<Unmap>", "<Button-1>"):
                x.bind(evenement, lambda _: bulle.cacher(), add=True)
        self.bind("<Escape>", lambda _: self._reculer())

    def _construire_direct(self, page):
        """Le cercle et ses étapes ; en dessous, la semaine et ce qu'il y a à faire."""
        c, px = self.c, self.px
        bas = tk.Frame(page, bg=c["fond"], height=px(126))
        bas.pack(side="bottom", fill="x", pady=(px(16), 0))
        bas.pack_propagate(False)

        carte = Panneau(bas, px)
        carte.pack(side="right", fill="y", padx=(px(12), 0))
        carte.configure(width=px(264))
        carte.pack_propagate(False)
        self.combien = self._titre_de_carte(carte, "Conseils")
        corps = tk.Frame(carte, bg=carte["bg"])
        corps.pack(fill="both", expand=True, padx=px(16), pady=(px(8), px(12)))
        self.signe = tk.Label(corps, text=INFORMATION, font=icone(14), fg=c["doux"], bg=carte["bg"], bd=0, padx=0, pady=0)
        self.signe.pack(side="left", anchor="n", padx=(0, px(10)), pady=(px(1), 0))
        self.conseil, self.pourquoi = (self.texte(corps, texte, taille, couleur=couleur, wraplength=px(202), pady=0) for texte, taille, couleur in (("Vigie regarde ces 7 derniers jours…", 10, "texte"), ("", 9, "doux")))
        self.conseil.pack(fill="x")
        self.pourquoi.pack(fill="x", pady=(px(3), 0))
        self._cliquable(carte, lambda: self.choisir("diagnostic"))
        carte.reagir()

        carte = Panneau(bas, px)
        carte.pack(side="left", fill="both", expand=True)
        self.nombre_incidents = self._titre_de_carte(carte, "7 derniers jours")
        self._cliquable(carte, lambda: self.choisir("incidents"))
        self.semaine = Semaine(carte, px, self._ouvrir_incident)
        self.semaine.pack(fill="x", padx=px(16), pady=(px(12), 0))

        self.orbite = Orbite(page, px)
        self.cadran = self.orbite.cadran
        self.cadran.cran = bruits.cran
        self.orbite.pack(fill="both", expand=True)

    def _titre_de_carte(self, carte, nom):
        """Le nom à gauche ; à droite, ce qu'il faut en savoir, qu'on renvoie, et la flèche qui dit que ça s'ouvre."""
        px, haut = self.px, tk.Frame(carte, bg=carte["bg"])
        haut.pack(fill="x", padx=px(16), pady=(px(12), 0))
        titre = self.texte(haut, nom, 11, True)
        titre.pack(side="left")
        carte.configure(takefocus=True)
        for evenement, couleur in (("<FocusIn>", "accent"), ("<FocusOut>", "texte")):
            carte.bind(evenement, lambda _, couleur=couleur: titre.configure(fg=self.c[couleur]))
        tk.Label(haut, text=SUITE, font=icone(8), fg=self.c["doux"], bg=carte["bg"], bd=0, padx=0).pack(side="right", padx=(px(6), 0))
        x = self.texte(haut, "", 9, couleur="doux")
        x.pack(side="right")
        return x

    def _cliquable(self, x, action):
        x.configure(cursor="hand2")
        for evenement in ("<Button-1>", "<Return>", "<space>"):
            x.bind(evenement, lambda _: action(), add=True)
        for y in x.winfo_children():
            self._cliquable(y, action)

    def _construire_incidents(self, page):
        c, px = self.c, self.px
        carte = Panneau(page, px)
        carte.pack(fill="x")
        self.rythme = tk.Frame(carte, bg=c["carte"])
        self.rythme.pack(fill="x", padx=px(20), pady=px(14))
        self.heures = Heures(self.rythme, px, rythme.DEBUT_JOUR)
        self.heures.pack(side="right", padx=(px(28), 0))
        self.rythme_titre = self.grand(self.rythme, "", 14)
        self.rythme_titre.pack(fill="x")
        self.rythme_detail = self.texte(self.rythme, "", 10, couleur="doux")
        self.rythme_detail.pack(fill="x", pady=(px(4), 0))
        self.rythme_conseil = self.texte(self.rythme, "", 10)
        for x in (self.rythme_titre, self.rythme_detail, self.rythme_conseil):
            x.bind("<Configure>", lambda e: e.widget.configure(wraplength=e.width))

        colonnes = (("debut", "Début", 130), ("duree", "Durée", 100), ("resume", "Ce qui s'est passé", 250), ("programme", "Programme en cause", 290))
        carte = Panneau(page, px)
        carte.pack(side="bottom", fill="x", pady=(px(12), 0))
        self.explication = self.texte(carte, "Choisis un incident pour savoir ce qui s'est passé.", 10, wraplength=px(740), height=2)
        self.explication.configure(anchor="w")
        self.explication.pack(fill="x", padx=px(20), pady=px(12))
        self.explication.bind("<Configure>", lambda e: self.explication.configure(wraplength=e.width))
        carte = Panneau(page, px)
        carte.pack(fill="both", expand=True, pady=(px(12), 0))
        self.liste = ttk.Treeview(carte, columns=[x[0] for x in colonnes], show="headings", height=8)
        for cle, nom, largeur in colonnes:
            self.liste.heading(cle, text=nom, anchor="w")
            self.liste.column(cle, width=px(largeur), anchor="w")
        self.liste.pack(fill="both", expand=True, padx=px(16), pady=px(12))
        self.liste.bind("<<TreeviewSelect>>", self._expliquer_choix)
        self.aucun = self.texte(self.liste, "Aucun incident ces 7 derniers jours.", 10, couleur="doux", fond="carte")
        self.aucun.place(relx=0.5, rely=0.6, anchor="center")

    def _construire_diagnostic(self, page):
        c, px = self.c, self.px
        page.deborde = px(28)  # jusqu'au bord de l'écran : c'est là que se pose la barre de défilement
        barre = tk.Frame(page, bg=c["fond"])
        barre.pack(fill="x", pady=(0, px(12)))
        self.bouton(barre, "Copier un bilan", self._copier_bilan).pack(side="left")
        self.bouton_essai = self.bouton(barre, "", self._basculer_essai)
        self.bouton_essai.pack(side="left", padx=px(8))
        self.bouton(barre, "Dossier des mesures", lambda: ouvrir_dossier(self.dossier)).pack(side="left", padx=(0, px(8)))
        self.etape = self.texte(barre, "Le bilan se colle dans un message à ton opérateur.", 9, couleur="doux")
        self.etape.pack(side="left", padx=px(6))

        self.cartes = self.defilant(page)
        self.cartes.pack(fill="both", expand=True, padx=(0, px(28)))
        self.progres = None  # pendant un test, à la place du résultat qui arrive
        self.test_rate = False
        self.en_analyse = set()  # les écrans dont l'analyse tourne, et dont un son dira qu'elle est finie
        self.deja_lus = set()  # ceux qui ont déjà fini leur première analyse : relus au retour, ils se taisent
        self.bind("<MouseWheel>", self._molette)

    # ------------------------------------------------------------ actions

    def _choisir_au_menu(self, cle):
        """Un clic dans le menu. Le premier sur un écran marqué « New » retire l'étiquette, et Vigie montre en deux mots ce qu'il fait."""
        self.aller(cle)
        if cle in self.menu.neufs:
            self.menu.nouveau(cle, False)
            self._retenir(f"{cle}_vu", "oui")  # tout de suite : ni l'étiquette ni la présentation ne reviennent
            self.after(round(1000 * LENT) + 200, self._presenter)  # l'écran arrivé

    def _presenter(self):
        from visite import NOUVEAUTES, Visite

        if self.visite or self.ecran not in NOUVEAUTES or self.state() not in ("normal", "zoomed"):
            return
        self.visite = Visite(self, self._finir_presentation, courte=NOUVEAUTES[self.ecran])

    def _finir_presentation(self):
        self.visite = None
        self.focus_force()

    def aller(self, cle):
        """Affiche un des écrans du menu de gauche."""
        avant, self.ecran = getattr(self, "ecran", None), cle
        if cle == "centre":  # il va les voir
            self.incident_grave = False
        self.colorer_menu()
        if cle == avant == "connexion" and self.onglet != "direct":  # déjà là, mais dans un détail : en sortir
            self.choisir("direct")
        elif cle == avant or not avant:
            self._afficher_ecran(cle)
            self._rafraichir(cle)
        else:
            self.menu.update_idletasks()  # le menu répond tout de suite
            fondre(self.corps, lambda: self._afficher_ecran(cle), LENT, monte=self.px(12), bord=self.px(18), fin=lambda: self._rafraichir(cle))

    def _construire_ecran(self, cle):
        if callable(self.ecrans[cle]) and not isinstance(self.ecrans[cle], tk.Widget):
            self.ecrans[cle] = self.ecrans[cle]()
        return self.ecrans[cle]

    def _afficher_ecran(self, cle):
        page, partante = self._construire_ecran(cle), self.pile.devant
        if partante and partante is not page and hasattr(partante, "partir"):
            partante.partir()
        rattraper(page)
        self.pile.montrer(page)
        for x in self.coins:
            tk.Misc.lift(x)  # l'écran vient de les recouvrir
        self.barre.lift()
        if cle not in self.deja_vus:
            self._remplir(cle)

    def _remplir(self, cle):
        self.deja_vus.add(cle)
        self.a_jour = cle
        self._montrer_mesure() if cle == "connexion" else self.ecrans[cle].montrer()

    def _rafraichir(self, cle):
        """Ce que l'écran doit relire, une fois arrivé : il montrait ce qu'il savait déjà."""
        if cle == self.ecran and self.a_jour != cle:
            self._remplir(cle)
        self.a_jour = None

    def _preparer(self, dans_ms):
        """Construit les écrans d'avance, un par un, quand personne ne touche à rien : le premier clic n'attend plus."""
        if self.preparation:
            self.after_cancel(self.preparation)
        self.preparation = self.after(dans_ms, self._preparer_un_ecran)

    def _preparer_un_ecran(self):
        self.preparation = None
        if self.state() not in ("normal", "zoomed"):
            return
        if occupe(self) or _sans_toucher_s() < PREPARER_MS / 1000:
            self._preparer(PREPARER_MS)
            return
        reste = next((cle for cle, x in self.ecrans.items() if not isinstance(x, tk.Widget)), None)
        if reste:
            self.pile.glisser_dessous(self._construire_ecran(reste))
            tk.Misc.lift(self.pile.devant)
            for x in (*self.coins, self.barre):
                tk.Misc.lift(x)
        if reste or self.pile.ajuster() or self.pile_onglets.ajuster():
            self._preparer(PAUSE_MS)

    def _liberer(self):
        """Fenêtre cachée : rend la mémoire de ce qui ne se voit plus. Chaque écran se redessine quand il revient."""
        self.deja_vus.clear()
        oublier_le_pli(self)
        for pile in (self.pile, self.pile_onglets):
            pile.isoler()
        self.cadran.liberer()
        for page in self.ecrans.values():
            if hasattr(page, "liberer"):
                page.liberer()

    def _alleger(self):
        """Fenêtre cachée : rend à Windows la mémoire qui ne servait qu'à l'affichage."""
        if self.state() == "withdrawn":
            gc.collect()
            ctypes.cdll.ucrtbase._heapmin()
            noyau = ctypes.WinDLL("kernel32")
            noyau.K32EmptyWorkingSet(ctypes.c_void_p(-1))  # -1 : ce programme

    @property
    def acces_complet(self):
        return self.droits.visible == OUVERT

    @property
    def acces_perdu(self):
        """Ouvert sans être gardé, il ne survivrait pas à une relance."""
        return self.acces_complet and not self.droits.garde

    @property
    def ecran_affiche(self):
        return self.ecrans[self.ecran]

    def debloquer(self, toujours=False):
        """Demande à Windows l'accès complet, une fois pour toutes.

        S'il n'a pas pu le garder : seulement jusqu'à la fermeture de Vigie. `toujours` y ajoute alors l'accord de compter les images sans plus rien demander."""
        if self.droits.refus != ECHEC and acces.ici():
            self.droits.autoriser(ctypes.windll.user32.GetParent(self.winfo_id()))
            self._suivre_droits()
            return
        if toujours and self.acces_complet:  # déjà ouvert sans lui : ne demander que celui-là
            self.ecrans["performances"].droits_changes(EN_ATTENTE)
            threading.Thread(target=self._demander_accord, daemon=True).start()
            return
        self.accord_demande = toujours
        self.droits.demander(ctypes.windll.user32.GetParent(self.winfo_id()), toujours)
        self._suivre_droits()

    def _demander_accord(self):
        from corrections import corriger

        self.surveillance.sorties.put(("accord", corriger(["images"], self.surveillance.journal)[1]))

    def _accord_repondu(self, raison):
        """`raison` : du refus de Windows, ou ""."""
        if not raison:
            self._retenir_accord()
        self.ecrans["performances"].droits_changes(raison or self.droits.visible)

    def _retenir_accord(self):
        """Windows a dit oui : a-t-il aussi gardé l'accord de compter les images ? Optimisation permet de le retirer."""
        if self.droits.accord == ABSENT:
            self._montrer_bulle("Compter les images : seulement pour aujourd'hui", "Vigie les compte jusqu'à ce que tu la fermes, mais Windows n'a pas gardé ton accord pour la suite.")
            return
        from corrections import retenir

        retenir("images", "non", self.surveillance.journal)
        self._montrer_bulle("C'est réglé pour de bon", "Vigie compte déjà les images par seconde de tes jeux. Après le prochain redémarrage de ton PC, elle le fera toute seule, sans rien te demander.")

    def _etat_des_droits(self):
        d = self.droits
        return d.visible, d.garde, d.en_cours

    def _suivre_droits(self):
        etat, garde, _ = vus = self._etat_des_droits()
        if vus == self.droits_vus:
            return
        gardait, self.droits_vus = self.droits_vus[1], vus
        self.colorer_menu()
        if garde and not gardait and self.ecran != "acces":  # cet écran-là le dit déjà
            self._montrer_bulle("Accès complet : c'est réglé pour de bon", "Vigie le gardera chaque fois que ton PC redémarre, sans rien te redemander. Pour le retirer : Paramètres, puis « Accès administrateur », tout en bas.")
        if etat == OUVERT and self.accord_demande and not garde:
            self.accord_demande = False
            self._retenir_accord()
        for page in self.ecrans.values():
            if hasattr(page, "droits_changes"):
                page.droits_changes(etat)

    def _demander_acces(self):
        """À ceux qui avaient déjà Vigie : l'installateur ne le leur a pas demandé. Fenêtre ouverte, jamais pendant une partie."""
        if self.state() in ("normal", "zoomed") and not self._en_jeu() and acces.a_demander(self.surveillance.journal):
            self.debloquer()

    # ------------------------------------------------------------ visite guidée

    def _accueillir(self):
        """La visite guidée, une seule fois par personne. Fenêtre ouverte, jamais pendant une partie ; l'accès complet se demande après elle."""
        if self.visite or self.state() not in ("normal", "zoomed") or self._en_jeu():
            return
        if self.reglages().get("visite"):
            self._demander_acces()
        else:
            self.visiter(self.rang_visite)

    def visiter(self, rang=0):
        from visite import Visite

        if not self.visite:
            self.visite_coupee = False
            self.visite = Visite(self, self._finir_visite, rang)

    def _finir_visite(self):
        self.visite, self.rang_visite = None, 0
        self._retenir("visite", "vue")
        self.focus_force()
        self.after(ACCES_MS, self._demander_acces)

    def _suivre_visite(self):
        if self.visite:
            self.visite.suivre()

    def _couper_visite(self):
        """Fenêtre fermée ou réduite : la visite reprendra à la même étape."""
        if self.visite:
            visite, self.visite = self.visite, None
            if not visite.courte:  # la présentation d'une nouveauté ne reprend pas
                self.visite_coupee, self.rang_visite = True, visite.rang
            visite.fermer()

    def _reprendre_visite(self):
        if self.visite_coupee:
            self.after(ACCES_MS // 3, self._accueillir)

    # ------------------------------------------------------------ disques

    def _garder_disques(self):
        """L'un d'eux s'abîme-t-il ? Jamais pendant une partie : en réveiller un la ferait saccader."""
        if self._en_jeu():
            self.after(EN_JEU_MAJ_S * 1000, self._garder_disques)
            return
        self.after(REFAIRE_DISQUES_S * 1000, self._garder_disques)
        threading.Thread(target=lambda: self.surveillance.sorties.put(("disques", garde.lire(self.dossier))), daemon=True).start()

    def _disques_lus(self, alertes):
        """`alertes` : None si la lecture n'a rien donné."""
        if alertes is not None:
            self.veille.disques(alertes)
            self.alertes = garde.a_voir(self.dossier, alertes)
            self.colorer_menu()
            if not self.alerte_attend:
                self._prevenir()

    def _prevenir(self):
        """Une bulle par jour, jusqu'à ce que l'écran Disques soit ouvert. Elle ne reste que quelques secondes : attendre quelqu'un, sans jeu ni film."""
        gene = self.bulle or self._en_jeu() or _sans_toucher_s() > PRESENT_S
        if self.alertes and not gene and _plein_ecran():
            self.patience -= 1
            gene = self.patience > 0
        self.alerte_attend = bool(self.alertes and gene)
        if self.alerte_attend:
            self.after(ABSENT_S * 1000, self._prevenir)
            return
        alertes = garde.a_dire(self.dossier, self.alertes)
        if not alertes:
            return
        self.patience = PATIENCE
        fin = "Un autre de tes disques a aussi un souci. Clique ici pour voir leur santé." if alertes[1:] else "Clique ici pour voir sa santé."
        self._montrer_bulle(alertes[0].titre, f"{alertes[0].texte}\n\n{fin}", self._ouvrir_disques, 30, "panne" if alertes[0].genre == garde.PANNE else "alerte")
        garde.dites(self.dossier, alertes)

    def _guetter_pilote(self):
        """Une fois par jour : NVIDIA a-t-il sorti un pilote graphique ?"""
        if "pilote_alerte" in self.reglages() or "messages" in self.reglages():
            self.after(24 * 3600 * 1000, self._guetter_pilote)
            return

        def chercher():
            from pilotes import nouveau_nvidia

            try:
                trouve = nouveau_nvidia()
            except Exception:  # sans réponse dans la file, la recherche de demain ne serait jamais prévue
                self.surveillance.journal.erreur()
                trouve = None
            self.surveillance.sorties.put(("pilote", trouve))

        threading.Thread(target=chercher, daemon=True).start()

    def _pilote_trouve(self, trouve):
        """`trouve` : (version, ce qu'elle apporte) ou None. Chaque version n'est annoncée qu'une fois, et pas pendant un jeu."""
        attente = 24 * 3600
        if trouve and self.reglages().get("pilote_dit") != trouve[0]:
            if self.bulle or self._en_jeu() or _plein_ecran():
                attente = 15 * 60
            else:
                version, note = trouve
                self._montrer_bulle(f"Nouveau pilote graphique : {version}", f"{note}\n\nClique ici pour le voir.".strip(), self._ouvrir_pilotes, 30)
                self._retenir("pilote_dit", version)
        self.after(attente * 1000, self._guetter_pilote)

    def _ouvrir_pilotes(self):
        self.aller("pilotes")
        self.ouvrir()

    def _ouvrir_disques(self):
        self.aller("disques")
        self.ouvrir()

    # ------------------------------------------------------------ centre des incidents

    def _incidents_changes(self, graves):
        """La base a changé. `graves` : les fiches qui méritent d'être dites tout de suite, souvent aucune."""
        page = self.ecrans["centre"]
        ouvert = self.ecran == "centre" and self.state() in ("normal", "zoomed")
        if ouvert and isinstance(page, tk.Widget):
            page.relire()
        if graves and not ouvert:
            self.incident_grave = True
            self.colorer_menu()
            if "messages" not in self.reglages():
                self._au_calme(lambda: self._dire_l_incident(graves))

    def _dire_l_incident(self, graves):
        pire = min(graves, key=lambda f: f.gravite)
        autres = f"\n\nEt {len(graves) - 1} autre{'s' * (len(graves) > 2)}." if graves[1:] else ""
        self._montrer_bulle(pire.titre, f"{pire.cause}{autres}\n\nClique ici pour voir ce que Vigie a trouvé.", lambda: self._ouvrir_incident_grave(pire.numero), 30, "alerte")

    def _ouvrir_incident_grave(self, numero):
        self._ouvrir_sur("centre")
        self._construire_ecran("centre").voir_bientot(numero)

    def _disques_regardes(self, fiches):
        if self.ecran != "disques" or self.state() not in ("normal", "zoomed"):  # fermé entre-temps : personne ne les a vus
            return
        garde.regardes(self.dossier, fiches)
        self.alertes = []
        self.colorer_menu()

    # ------------------------------------------------------------ mise à jour

    def _en_jeu(self):
        mesure = next((p for p in reversed(self.points) if p), None)
        return bool(mesure and mesure.jeu)

    def _maj_generait(self):
        """Un jeu, même laissé un instant derrière autre chose, ou un plein écran que Vigie ne connaît pas."""
        if self._en_jeu() or self.surveillance.parties.partie:
            return True
        if not _plein_ecran(verrouille=False):
            self.plein_ecran = None
            return False
        self.plein_ecran = self.plein_ecran or time.monotonic()
        return time.monotonic() - self.plein_ecran < PLEIN_ECRAN_MAJ_S

    def _au_calme(self, montrer):
        """Pour une bulle que personne n'attend. Par-dessus un jeu en plein écran, elle peut lui faire perdre l'écran, et le faire planter."""
        if self._en_jeu() or _plein_ecran():
            self.after(EN_JEU_MAJ_S * 1000, lambda: self._au_calme(montrer))
        else:
            montrer()

    def chercher_maj(self):
        """Demandée depuis l'écran Paramètres : sans attendre la prochaine recherche. Une seule à la fois."""
        if self.prochaine_maj:
            self.after_cancel(self.prochaine_maj)
            self._chercher_maj()

    def _dire_maj(self, etat):
        self.etat_maj = etat
        page = self.ecrans["parametres"]
        if isinstance(page, tk.Widget):
            page.dire_maj()

    def _chercher_maj(self):
        if self._maj_generait():  # ne rien télécharger pendant une partie
            self._dire_maj("jeu")
            self.prochaine_maj = self.after(EN_JEU_MAJ_S * 1000, self._chercher_maj)
        else:
            self.prochaine_maj = None
            self._dire_maj("cherche")
            threading.Thread(target=self._preparer_maj, daemon=True).start()

    def _preparer_maj(self):
        sorties = self.surveillance.sorties
        sorties.put(("maj prête", maj.preparer(lambda *avance: sorties.put(("maj", *avance)))))

    def _suivre_maj(self, version, fait, total):
        if self.maj_prete and version != self.maj_prete:  # encore plus récente : la précédente n'est plus complète
            self._retirer_maj()
        if not self.telechargement:
            self.telechargement = Telechargement(self.barre, self.px, "Relancer", self._relancer)
            self._ranger_menu()
        self.telechargement.suivre(f"Vigie {version}", fait / total if total else 1)

    def _retirer_maj(self):
        self.telechargement.destroy()
        self.telechargement = self.maj_prete = self.plateau.maj = None

    def _maj_prete(self, trouvee):
        """`trouvee` : {"version", "notes"}, {} si on est à jour, None si le téléchargement a raté."""
        self.maj_ratees = self.maj_ratees + 1 if trouvee is None else 0
        if trouvee and trouvee["version"] != self.maj_prete:
            version = trouvee["version"]
            self._suivre_maj(version, 1, 1)
            self.maj_prete = self.plateau.maj = version
            self._installer_maj(version, trouvee["notes"])
        elif not trouvee and self.telechargement and not self.maj_prete:
            self._retirer_maj()
        # Un échec qui se répète espace les essais : un gros téléchargement ne doit pas recommencer sans fin.
        attente = PRETE_MAJ_S if self.maj_prete else min(3600, REFAIRE_MAJ_S * 2**self.maj_ratees)
        self.prochaine_maj = self.after(attente * 1000, self._chercher_maj)
        self._dire_maj("prête" if self.maj_prete else "ratée" if trouvee is None else "à jour")

    def _installer_maj(self, version, notes):
        """Dès que ça ne gêne pas. Un bouton seulement si la relance ferait perdre l'accès complet, ou si elle a déjà raté."""
        if version != self.maj_prete:
            return
        if self._maj_generait():
            self.after(EN_JEU_MAJ_S * 1000, lambda: self._installer_maj(version, notes))
        elif self.acces_perdu or version == self.maj_refusee:
            self.telechargement.suivre(f"Vigie {version} est prête", 1)
            self._proposer_relance()
            perte = "Windows te redemandera ton accord pour l'accès complet.\n\n" if self.acces_perdu else ""
            self._au_calme(lambda: self._montrer_bulle(f"Vigie {version} est prête", f"{self._nouveautes(notes)}\n\n{perte}Clique ici, puis sur « Relancer » en bas à gauche.", self.ouvrir, 30))
        elif self._occupee() or not self.telechargement.pleine:
            self.after(RELANCE_S * 1000, lambda: self._installer_maj(version, notes))
        else:
            self._relancer()

    def _proposer_relance(self):
        """Le bouton est dans le menu : le déplier s'il est réduit."""
        self.telechargement.proposer()
        if self.replie:
            self._plier()

    def _occupee(self):
        """Une relance couperait quelque chose : un test, une action, un incident en cours, ou toi en train de t'en servir."""
        s = self.surveillance
        if s.en_test.is_set() or s.detecteur.incident or self.droits.en_cours or self.droits.visible == EN_ATTENTE:
            return True
        if any(getattr(x, "occupee", False) for x in self.ecrans.values()) or (self.partage and self.partage.en_cours):
            return True
        return self.state() != "withdrawn" and _sans_toucher_s() < (CALME_S if self._devant() else CALME_DERRIERE_S)

    def _devant(self):
        numero = ctypes.wintypes.DWORD()
        fenetre = ctypes.wintypes.HWND(ctypes.windll.user32.GetForegroundWindow())
        ctypes.windll.user32.GetWindowThreadProcessId(fenetre, ctypes.byref(numero))
        return numero.value == os.getpid()

    def _suite(self):
        """De quoi rouvrir Vigie comme elle est : cachée, ou au même endroit et sur le même écran."""
        etat = self.state()
        return "cachee" if etat == "withdrawn" else f"{self.ecran}|{etat}|{self.geometry()}|{int(self._devant())}"

    def reprendre(self, suite):
        if suite == "cachee":
            self.cacher()
            self.opacite = 1.0  # pour quand on l'ouvrira
            self.attributes("-alpha", self.opacite)
            return
        ecran, etat, place, devant = suite.split("|")
        if etat == "normal":
            self.geometry(place)
        self.aller(ecran)
        if etat == "iconic":
            self.iconify()
        elif etat == "zoomed":
            self.state("zoomed")
        if devant != "1":  # elle était derrière autre chose : ne pas passer devant
            self.update_idletasks()  # sinon elle oublie sa place en passant derrière
            self.lower()

    @staticmethod
    def _nouveautes(notes):
        return "\n".join(f"•  {x}" for x in notes[:5])

    def _relancer(self):
        """Vigie se ferme, remplace ses fichiers et se rouvre."""
        if self.telechargement.bouton:
            self.telechargement.bouton.activer(False, "Relance…")
        suite = self._suite()
        threading.Thread(target=lambda: self.surveillance.sorties.put(("maj ratée", maj.installer(suite))), daemon=True).start()

    def _maj_ratee(self, erreur):
        """Sans erreur, cette fenêtre est déjà en train de se fermer."""
        if erreur:
            self.maj_refusee = self.maj_prete
            if self.telechargement:
                self._proposer_relance()
                if self.telechargement.bouton:
                    self.telechargement.bouton.activer(True, "Relancer")
            self._au_calme(lambda: self._montrer_bulle("La mise à jour n'est pas installée", erreur))

    def _annoncer_installee(self):
        r = maj.vient_d_etre_installee()
        if r:
            reussie, version, notes = r
            if reussie:
                demarrage.rafraichir_icones()
                self._informer(f"Vigie {version} est installée", self._nouveautes(notes))
            else:
                self.maj_refusee = version
                self._au_calme(lambda: self._montrer_bulle("La mise à jour n'est pas installée", "Un fichier était occupé. La version d'avant marche toujours, tu peux réessayer."))

    def colorer_menu(self):
        """L'écran ouvert est mis en avant, les autres sont en gris."""
        if not hasattr(self, "ecran"):
            return
        self.menu.choisir(self.ecran)
        self.pied.choisir("parametres" if self.ecran == "acces" else self.ecran)  # on y arrive par là
        # Un problème de connexion ou de disque se voit aussi depuis les autres écrans.
        for nom, malade in (("connexion", self.en_panne), ("disques", bool(self.alertes)), ("centre", self.incident_grave)):
            self.menu.changer(nom, couleur="alerte" if malade else None)

    def choisir(self, cle):
        avant = getattr(self, "onglet", cle)
        if cle == avant:
            self._afficher_onglet(cle)
            return
        ordre = list(self.onglets)
        fondre(self.zone_onglets, lambda: self._afficher_onglet(cle), glisse=self.px(20 if ordre.index(cle) > ordre.index(avant) else -20), bord=self.px(18))

    def _afficher_onglet(self, cle):
        self.onglet = cle
        self.nom_onglet.configure(text={"direct": "Connexion", "incidents": "7 derniers jours", "diagnostic": "Conseils"}[cle])
        if cle == "direct":
            self.retour.pack_forget()
        else:
            self.retour.pack(side="left", anchor="n", padx=(0, self.px(14)), pady=(self.px(6), 0), before=self.noms)
        self._sous_titrer()
        rattraper(self.onglets[cle])
        self.pile_onglets.montrer(self.onglets[cle])
        self._montrer_mesure()

    def _reculer(self):
        """Échap : lâche ce qui est gardé sur le cercle, ou revient d'un détail."""
        if self.ecran == "connexion":
            if self.onglet != "direct":
                self.choisir("direct")
            else:
                self.orbite.lacher()

    def _sous_titrer(self):
        """Sous le nom : ce qui relie ce PC et son dernier débit ; dans un détail, ce qu'on y trouve."""
        n = self.semaine.compter()
        combien = f"{n} incident{'s' if n > 1 else ''}" if n else "Aucun incident"
        self.nombre_incidents.configure(text=combien, fg=self.c["doux" if n else "ok"])
        if self.onglet == "incidents":
            texte = f"{combien}. Choisis-en un pour savoir ce qui s'est passé." if n else "Aucun incident. Vigie note ici chaque coupure et chaque ralentissement."
        elif self.onglet == "diagnostic":
            texte = "Ce que Vigie a remarqué, et ce que tu peux faire."
        else:
            texte = "Aucun débit mesuré : lance un test pour le connaître"
            if self.debits:
                quand, recus, envoyes = self.debits
                jour = {0: "aujourd'hui", 1: "hier"}.get((datetime.now().date() - quand.date()).days, quand.strftime("le %d/%m"))
                texte = f"Dernier test : ↓ {recus}   ↑ {envoyes} Mbit/s, {jour} à {quand:%H:%M}"
            liaison = self.derniere[3] if self.derniere else ""
            texte = f"{liaison}   ·   {texte}" if liaison else texte
        if self.verdict["text"] != texte:
            self.verdict.configure(text=texte)

    def _molette(self, e):
        if self.ecran not in ("connexion", "performances"):
            self.ecrans[self.ecran].zone.molette(e.delta / 120)
        elif self.ecran == "connexion" and self.onglet == "diagnostic":
            self.cartes.molette(e.delta / 120)

    def _lancer_test(self):
        if self.onglet != "direct":  # il se suit sur le cercle, et son résultat y arrive
            self.choisir("direct")
        self.bouton_test.activer(False, "Test en cours…")
        self.progres = Progression(self.onglets["diagnostic"], self.px, TEST_S, "Test en cours…")
        self.progres.pack(fill="x", padx=(0, self.px(28)), before=self.cartes)
        self._dire_etape("Le test commence…")
        self._compter_test()
        self.surveillance.tester()

    def _dire_etape(self, texte):
        """Où en est le test : au centre du cercle, dans Conseils, et sur la carte qui y mène."""
        self.etape.configure(text=texte)
        if self.progres:
            rang, _, quoi = texte.rpartition("/3 : ")
            self.rang = rang
            self.orbite.tester(quoi[0].upper() + quoi[1:], self._reste_du_test(), "ms" if rang == "1" or texte.startswith("Le test") else "Mbit/s")
            self.combien.configure(text="Test en cours", fg=self.c["doux"])
            self.signe.configure(text=ATTENTE, fg=self.c["accent"])
            self.conseil.configure(text=lier(texte))
            self.pourquoi.configure(text=f"{TEST_S} secondes. Ta connexion ralentit pendant ce temps.")

    def _reste_du_test(self):
        etape = f"Étape {self.rang} sur 3\n" if self.rang else ""
        return etape + restant(TEST_S - (time.monotonic() - self.progres.debut))

    def _compter_test(self):
        """Chaque seconde, au centre du cercle, le temps qui reste."""
        if self.progres and not self.progres.fini:
            self.orbite.preciser(self._reste_du_test())
            self.after(1000, self._compter_test)

    def _finir_test(self, resultat, voisins):
        if self.progres and not self.progres.finir():
            self.after(50, self._finir_test, resultat, voisins)
            return
        self.bouton_test.activer(True, "Tester ma connexion")
        if self.progres:
            self.progres.destroy()
            self.progres = None
        self.voisins = voisins or self.voisins
        self.test_rate = not resultat
        if not resultat:
            self.etape.configure(text="Le test a échoué, réessaie.")
            self._resumer_constats()
            self.combien.configure(text="Test raté, réessaie")
            self.orbite.conclure("–", "", "Le test a échoué", "Attends un instant, puis relance-le.", "alerte")
            return
        self.test = resultat
        self.surveillance.journal.test(resultat)
        self.debits = diagnostic.dernier_test(self.dossier)
        self.etape.configure(text=f"Test terminé à {resultat.date[11:]}.")
        self._diagnostiquer(relancer=False)
        self._resumer_constats()
        self._sous_titrer()
        self.orbite.conclure(*diagnostic.resumer_test(resultat))

    def _copier_bilan(self):
        historique = diagnostic.charger(self.dossier)
        constats = diagnostic.diagnostiquer(self.reseau, self.voisins, historique, self.test)
        self.clipboard_clear()
        self.clipboard_append(diagnostic.bilan(constats, historique))
        self.etape.configure(text="Bilan copié : colle-le dans un message.")

    def _montrer_essai(self, essai):
        self.essai = essai if essai and not essai["fin"] else None
        self.bouton_essai.configure(text="Terminer l'essai" if self.essai else "Essayer un changement")

    def _basculer_essai(self):
        """Commence un essai avant/après, ou termine celui en cours."""
        if self.essai:
            self._noter_essai({**self.essai, "fin": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
            return
        c, b = self.c, self.bouton_essai
        menu = tk.Menu(self, tearoff=False, font=police(10), bg=c["carte"], fg=c["texte"], activebackground=c["survol"], activeforeground=c["texte"], bd=0)
        menu.add_command(label="Je change maintenant :", state="disabled")
        for quoi in diagnostic.CHANGEMENTS:
            menu.add_command(label=quoi[0].upper() + quoi[1:], command=lambda quoi=quoi: self._commencer_essai(quoi))
        menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def _commencer_essai(self, quoi, avant=None):
        avant = avant or diagnostic.liaison_avant(diagnostic.charger(self.dossier).minutes, self.surveillance.liaison(), quoi)
        self._noter_essai({"début": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "fin": "", "quoi": quoi, "liaison avant": avant})

    def _suivre_essai(self, quoi, oui, avant=None):
        """Un réglage de l'écran Optimisation se compare tout seul, sans interrompre un autre essai."""
        if oui and not self.essai:
            self._commencer_essai(quoi, avant)
        elif not oui and self.essai and self.essai["quoi"] == quoi:
            self._basculer_essai()

    def _noter_essai(self, essai):
        try:
            self.surveillance.journal.essai(essai)
        except OSError as erreur:
            messagebox.showerror(NOM, f"Essai impossible à enregistrer : {erreur}")
            return
        self._montrer_essai(essai)
        self._diagnostiquer(relancer=False)

    def _signaler_lag(self):
        if self.surveillance.en_test.is_set():
            self._montrer_bulle("Test en cours", "Il utilise toute ta connexion exprès : c'est normal si ça rame. Réessaie quand il sera fini.")
            return
        t = time.time()
        fiche = diagnostic.expliquer_lag(self.points, t, bool(self.surveillance.carte.cherchait(t - diagnostic.RETOUR_S, t)))
        self.surveillance.journal.lag(fiche)
        self._ajouter_lag(fiche)
        cause = fiche["cause"]
        titre = {diagnostic.PAS_LA_CONNEXION: "Ce n'est pas ta connexion", diagnostic.TROP_TOT: diagnostic.TROP_TOT}.get(cause)
        self._montrer_bulle(titre or f"Cause probable : {cause[0].lower() + cause[1:] if cause.startswith(('Le ', 'Ce ')) else cause}", fiche["explication"])
        self._diagnostiquer(relancer=False)

    def _informer(self, titre, texte):
        """Une bonne nouvelle, que rien n'oblige à lire : l'écran Paramètres peut la faire taire."""
        if "messages" not in self.reglages():
            self._au_calme(lambda: self._montrer_bulle(titre, texte))

    def _montrer_bulle(self, titre, texte, action=None, duree_s=12, couleur="texte"):
        """Réponse en bas à droite, par-dessus un jeu en fenêtre, sans lui prendre le clavier. Un clic la ferme, puis lance `action`."""
        self._fermer_bulle()
        px = self.px
        self.bulle = b = tk.Toplevel(self, bg=self.c["carte"], highlightthickness=1, highlightbackground=self.c["survol"])
        b.withdraw()
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        b.logo = logo(px(16), couleur == "panne")
        tk.Label(b, text=f"  {NOM}", image=b.logo, compound="left", font=police(9), fg=self.c["doux"], bg=self.c["carte"], bd=0, anchor="w").pack(fill="x", padx=px(22), pady=(px(14), 0))
        for ligne, lettres, teinte, marges in ((titre, lettre(14), self.c[couleur], (8, 0)), (texte, police(10), self.c["lu"], (6, 18))):
            tk.Label(b, text=lier(ligne), font=lettres, fg=teinte, bg=self.c["carte"], bd=0, anchor="w", justify="left", wraplength=px(380)).pack(fill="x", padx=px(22), pady=[px(x) for x in marges])
        b.update_idletasks()
        zone = ctypes.wintypes.RECT()  # l'écran sans la barre des tâches
        ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(zone), 0)
        poser_bulle(b, zone.right - b.winfo_reqwidth() - px(14), zone.bottom - b.winfo_reqheight() - px(14), 0, px(16))
        for x in (b, *b.winfo_children()):
            x.bind("<Button-1>", lambda _: self.bulle is b and (self._fermer_bulle(), action and action()))  # une seule fois, même d'un double-clic
        b.after(duree_s * 1000, lambda: self.bulle is b and self._fermer_bulle())

    def _fermer_bulle(self):
        if self.bulle:
            retirer_bulle(self.bulle)
            self.bulle = None
            self.after(500, self._alleger)  # montrée fenêtre fermée : rendre sa mémoire

    def fermer(self):
        """La croix : se cacher ou quitter, au choix de l'utilisateur."""
        if self.reglages().get("croix") != "quitter":
            self.cacher()
        else:
            self.quitter()

    def cacher(self):
        """La surveillance continue, avec l'icône près de l'horloge."""
        self._retenir_place()
        self._couper_visite()
        tout_finir(self)  # une photo de la fenêtre resterait un instant sur le bureau
        if self.plateau.present:
            self.withdraw()
            self._liberer()
            self.after(500, self._alleger)
        else:  # pas d'icône pour revenir : rester dans la barre des tâches
            self.iconify()

    def _centrer(self):
        """Au milieu de l'écran choisi (le principal au départ), barre des tâches exclue, dès sa première apparition."""
        self.withdraw()  # sinon elle se montrerait d'abord ailleurs
        self.update_idletasks()
        _, _, large, haut = self._ou_est()
        x, y = moniteurs.coin(self.reglages(), (large, haut), moniteurs.liste(), moniteurs.souris())
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        self.update_idletasks()

    def _retaille(self, e):
        """Tirée par un bord, la page garde sa taille jusqu'au relâchement : la refaire à chaque pas la ferait traîner derrière la souris."""
        if e.widget is not self:
            return
        if self.suite_ecrans:  # déplacée : une fois posée, voir sur quel écran
            self.after_cancel(self.suite_ecrans)
        self.suite_ecrans = self.after(150, self.montrer_les_ecrans)
        if (e.width, e.height) == self.taille_vue:
            return
        avant, self.taille_vue = self.taille_vue, (e.width, e.height)
        finir_les_scenes(self)
        if avant and mouvement.EN_MAIN and not self.fige:
            place = self.corps.place_info()
            self.fige = {k: place[k] for k in ("width", "height", "relwidth", "relheight")}
            self.corps.place_configure(width=self.corps.winfo_width(), height=self.corps.winfo_height(), relwidth="", relheight="")
            self.after(30, self._defiger)

    def _defiger(self):
        if mouvement.EN_MAIN:
            self.after(30, self._defiger)
            return
        self.corps.place_configure(**self.fige)
        self.fige = None

    def _ou_est(self):
        """(x, y, large, haut) de la fenêtre, cadre compris."""
        r, windows = ctypes.wintypes.RECT(), ctypes.windll.user32
        windows.GetWindowRect(windows.GetParent(self.winfo_id()), ctypes.byref(r))
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def ecran_actuel(self, ecrans):
        """L'écran qui montre le milieu de la fenêtre, ou None."""
        x, y, large, haut = self._ou_est()
        return moniteurs.sous((x + large // 2, y + haut // 2), ecrans)

    def choisir_ecran(self, valeur):
        """Un écran, « souris » ou « dernier ». Un autre écran choisi : la fenêtre y va tout de suite."""
        self.regler("fenetre", valeur)
        if valeur == moniteurs.DERNIER:
            self._retenir_place()
        elif valeur != moniteurs.SOURIS:
            ecrans = moniteurs.liste()
            cible = moniteurs.prevu(self.reglages(), ecrans, None)
            if self.ecran_actuel(ecrans) != cible:
                self._deplacer(cible, anime=True)

    def montrer_les_ecrans(self):
        ecrans = moniteurs.liste()
        if len(ecrans) < 2 or not self.cadre:  # la barre de Windows ne nous laisse rien y poser : il reste Paramètres
            self.bascule.place_forget()
            return
        ici = self.ecran_actuel(ecrans)
        self.bascule.montrer(ecrans, ecrans.index(ici) if ici in ecrans else None)
        self.bascule.place(relx=1, x=-3 * self.cadre.bouton - self.px(8), y=(self.cadre.haut - self.px(self.bascule.HAUT)) // 2, anchor="ne")
        tk.Misc.lift(self.bascule)

    def aller_sur(self, ecran):
        """Depuis le menu. Si la fenêtre s'ouvre toujours sur le même écran, c'est celui-là désormais."""
        if self.reglages().get("fenetre") in (moniteurs.SOURIS, moniteurs.DERNIER):
            self._deplacer(ecran, anime=True)
        else:
            self.choisir_ecran(ecran.nom)
        page = self.ecrans["parametres"]
        if isinstance(page, tk.Widget):
            page.regarder_les_ecrans()

    def _retenir_place(self):
        """Pour « comme tu l'as laissée » : retenue quand la fenêtre se cache ou se ferme."""
        if self.reglages().get("fenetre") == moniteurs.DERNIER and self.state() in ("normal", "zoomed"):
            x, y, _, _ = self._ou_est()
            self._retenir("fenetre_xy", f"{x} {y}")

    def _replacer(self):
        """Elle revient après avoir été cachée : sur l'écran choisi, ou sur celui de la souris. Déjà dessus, elle ne bouge pas."""
        mode = self.reglages().get("fenetre", "")
        if mode in ("", moniteurs.DERNIER):
            return
        ecrans = moniteurs.liste()
        cible = moniteurs.prevu(self.reglages(), ecrans, moniteurs.souris())
        if self.ecran_actuel(ecrans) != cible:
            self._deplacer(cible)

    def _deplacer(self, ecran, anime=False):
        """Au milieu de cet écran. `anime` : elle y glisse. Un autre clic en route : elle repart d'où elle est vers le nouveau."""
        if not anime or self.state() not in ("normal", "zoomed"):
            self._poser_sur(ecran)
            return
        u, hwnd = ctypes.windll.user32, ctypes.windll.user32.GetParent(self.winfo_id())
        if u.IsZoomed(hwnd):  # agrandie, elle reprend sa taille le temps du voyage
            self.agrandir_la_bas = True
            self.state("normal")
            self.update_idletasks()
        x, y, large, haut = self._ou_est()
        self.vers_ecran = ecran
        mouvement.arreter(self, "glissade")
        if self.pousseur:
            self.pousseur.fermer()
        self.pousseur = Pousseur(self, (x, y), moniteurs.centre(ecran.libre, (large, haut)), (large, haut))
        self.glissade = 0.0
        animer(self, "glissade", 1.0, self._glisser, Pousseur.DUREE, self._arriver, lambda t: t)

    def _glisser(self):
        self.pousseur.avancer(self.glissade)

    def _arriver(self):
        self.pousseur.fermer()
        self.pousseur = None
        self.marque.eveiller()  # de retour à sa place : ses yeux, un clin d'œil, puis le V se reforme
        self.marque.after(1400, self.marque.endormir)
        self._poser_sur(self.vers_ecran)
        if self.agrandir_la_bas:
            self.agrandir_la_bas = False
            self.update_idletasks()
            self.state("zoomed")

    def _poser_sur(self, ecran):
        """Agrandie, elle est agrandie là-bas aussi."""
        agrandie = self.state() == "zoomed" or ctypes.windll.user32.IsZoomed(ctypes.windll.user32.GetParent(self.winfo_id()))
        if agrandie:
            self.state("normal")
            self.update_idletasks()
        _, _, large, haut = self._ou_est()
        x, y = moniteurs.centre(ecran.libre, (large, haut))
        self.geometry(f"+{x}+{y}")
        if agrandie:
            self.update_idletasks()
            self.state("zoomed")

    def entrer(self, ouverture):
        """Le logo dessiné au milieu de l'écran rejoint le menu, et la fenêtre apparaît autour de lui."""
        if not ouverture.prete.is_set():
            self.update()  # se peint tant que rien ne bouge
            ouverture.prete.set()
            if self.fermee:  # quittée pendant ce temps, par une mise à jour par exemple
                return
        if not ouverture.posee.is_set():
            self.after(5, self.entrer, ouverture)
            return
        self.attributes("-topmost", True)  # Windows laisse parfois derrière les autres une fenêtre qui a mis du temps à venir
        try:
            self.ouvrir()
        except Exception:  # la suite rend la fenêtre visible : elle doit se faire quoi qu'il arrive
            self.surveillance.journal.erreur()
        self.update_idletasks()
        self.attributes("-topmost", False)
        e = self.marque
        if ouverture.is_alive() and e.winfo_ismapped():
            e.itemconfigure("logo", state="hidden")
            ouverture.partir((e.winfo_rootx(), e.winfo_rooty(), e.logo.width()))
        else:
            ouverture.partir()
        animer(self, "opacite", 1.0, lambda: self.attributes("-alpha", self.opacite), LENT)
        self._poser_le_logo(ouverture)

    def _poser_le_logo(self, ouverture):
        if ouverture.arrivee.is_set():
            self.marque.itemconfigure("logo", state="normal")
        else:
            self.after(5, self._poser_le_logo, ouverture)

    def ouvrir(self):
        if self.state() == "withdrawn":
            montrer_d_un_coup(self, lambda: (self._replacer(), self._montrer()))
        else:
            self.deiconify()
            self._montrer()
        self.lift()
        self.focus_force()

    def _montrer(self):
        self._montrer_mesure()
        if self.ecran in ("config", "son", "parametres", "disques", "centre"):  # les premiers se sont vidés quand la fenêtre s'est cachée, le dernier montrerait une vieille santé
            self.ecran_affiche.montrer()
        self.deja_vus.add(self.ecran)
        self._preparer(PREPARER_MS)
        self.after(ACCES_MS, self._accueillir)

    def quitter(self):
        """Toujours, et tout de suite : la fenêtre s'en va d'abord, puis chacun range ses affaires. Rien ne peut l'empêcher, pas même une erreur."""
        etapes = [self._retenir_place, self.plateau.retirer, self._couper_visite, lambda: tout_finir(self), self.withdraw, self._liberer]
        if corrections := sys.modules.get("corrections"):  # un essai d'écran ne tient que tant que Vigie tourne
            etapes.append(corrections.rendre_les_essais)
        if self.partage:  # une appli fermée pendant un partage attend encore sa sortie : detours.json la garde pour la prochaine ouverture
            etapes.append(self.partage.fermer)
        for etape in (*etapes, self.veille.arreter, self.surveillance.arreter, self.droits.fermer):
            try:
                etape()
            except Exception:
                self.surveillance.journal.erreur()
        self.fermee = True
        self.destroy()

    def ouvrir_partage(self):
        if not self.partage:
            from partage import Partage

            self.partage = Partage(self.dossier, lambda: self.surveillance.sorties.put(("partage",)))
        return self.partage

    def _ouvrir_sur(self, ecran):
        self.ouvrir()
        if not self.visite:  # c'est elle qui change d'écran
            self.aller(ecran)

    def _tester_du_menu(self):
        self._ouvrir_sur("connexion")
        if not self.surveillance.en_test.is_set():
            self._lancer_test()

    def _suivre_plateau(self, quoi):
        """Renvoie False quand l'outil vient de se fermer."""
        if quoi in ("ceder", "quitter"):
            self.quitter()
            return False
        {
            "ouvrir": self.ouvrir,
            "parametres": lambda: self._ouvrir_sur("parametres"),
            "test": self._tester_du_menu,
            "lag": self._signaler_lag,
            "nouveautes": lambda: webbrowser.open(maj.PAGE + "/releases"),
            "chercher": lambda: (self._ouvrir_sur("parametres"), self.chercher_maj()),
            "maj": self._relancer,
        }[quoi]()
        return True

    # ------------------------------------------------------------ affichage

    def report_callback_exception(self, *_):
        """Une erreur dans un clic ou un minuteur : tkinter ne la montrerait à personne."""
        self.surveillance.journal.erreur()

    def _suivre_les_analyses(self):
        """Une analyse continue quand on change d'écran : le menu dit où elle en est, et quand elle est finie. Un petit son le dit aussi."""
        finies = False
        for cle, page in self.ecrans.items():
            if cle == "connexion":
                part = avancement(time.monotonic() - self.progres.debut, TEST_S) if self.progres else None
                ratee = self.test_rate
            else:
                part, ratee = getattr(page, "analyse", None), getattr(page, "ratee", False)
            if part is not None:
                if cle == "connexion" or cle not in self.deja_lus or page.progres:  # demandée, elle a son cercle
                    self.en_analyse.add(cle)
            elif cle in self.en_analyse:
                self.en_analyse.discard(cle)
                if not ratee:
                    self.deja_lus.add(cle)
                    finies = True
            if part is not None and cle != self.ecran:
                self.menu.analyser(cle, part)
            elif cle == self.ecran or ratee:
                self.menu.retirer(cle)
            else:
                self.menu.valider(cle)
        if finies and not self._en_jeu():
            bruits.fini()

    def _relever(self):
        if occupe(self):  # une mesure peut attendre qu'un écran soit posé : la dessiner coûterait plusieurs images
            self.after(50, self._relever)
            return
        encore = True
        try:
            encore = self._traiter()
            if encore:
                self._suivre_les_analyses()
                if self.cadre:
                    self.cadre.menage()
        except Exception:  # un message raté ne doit pas arrêter les suivants
            self.surveillance.journal.erreur()
        if encore:
            self.after(200, self._relever)

    def _traiter(self):
        """Ce que les fils à part ont déposé. Renvoie False quand l'outil vient de se fermer."""
        derniere = None
        try:
            while True:
                genre, *reste = self.surveillance.sorties.get_nowait()
                if genre == "mesure":
                    derniere = reste
                    avant = next((p for p in reversed(self.points) if p), None)
                    if avant and reste[0].t - avant.t > 5:
                        self.points.extend([None] * 4)
                    self.points.append(reste[0])
                    self.cadran.ajouter(reste[0])
                elif genre == "reseau":
                    self.reseau = reste[0]
                elif genre == "partie":
                    if self.ecran == "performances":
                        self.ecrans["performances"].remplir()
                elif genre == "essai":
                    self._suivre_essai(*reste)
                elif genre == "accord":
                    self._accord_repondu(*reste)
                elif genre == "bande":
                    self._informer("Retour en 5 GHz", f"Windows t'avait mis sur le Wi-Fi lent. Vigie t'a remis sur « {reste[0]} ».")
                elif genre == "pilote":
                    self._pilote_trouve(reste[0])
                elif genre == "disques":
                    self._disques_lus(reste[0])
                elif genre == "incidents":
                    self._incidents_changes(reste[0])
                elif genre == "son":
                    if self.ecran == "son":
                        self.ecran_affiche.jeu_change(*reste)
                elif genre == "partage":
                    if self.ecran == "son":
                        self.ecran_affiche.partage_change()
                elif genre == "maj":
                    self._suivre_maj(*reste)
                elif genre == "maj prête":
                    self._maj_prete(reste[0])
                elif genre == "maj ratée":
                    self._maj_ratee(reste[0])
                elif genre == "voisins":
                    self.voisins = reste[0]
                elif genre == "plateau":
                    if not self._suivre_plateau(reste[0]):
                        return False
                elif genre == "etape":
                    self._dire_etape(reste[0])
                elif genre == "test":
                    self._finir_test(*reste)
                else:
                    self._ajouter_fiche(reste[1])
        except queue.Empty:
            pass
        if derniere:
            self._afficher_mesure(*derniere)
        self._suivre_droits()
        return True

    def _verdict(self, incident):
        """(état du schéma, icône, titre, détail, couleur, lieu de la panne)."""
        if self.surveillance.en_test.is_set():
            return "ok", ATTENTE, "Test en cours", "Le test utilise toute ta connexion exprès : c'est normal si ça rame.", "doux", None
        if incident:
            titre, detail, couleur = VERDICTS[incident.cause]
            symbole = ERREUR if couleur == "panne" else ATTENTION
            if incident.cause == SERVICE:
                titre = f"{incident.lieu} rame, pas ta connexion"
            detail = PRECISIONS.get(incident.lieu, detail) + f" Depuis {duree(incident.duree)}."
            if incident.pc_charge and incident.programme and incident.programme[0] != INCONNU:
                detail += f" Le plus gourmand : {gourmand(incident.programme)}."
            return incident.cause, symbole, titre, detail, couleur, incident.lieu
        return "ok", VALIDE, "Tout va bien", "jusqu'à internet", "ok", None

    def _liaison(self, m):
        w = self.reseau.get("wifi")
        if m.deconnecte:
            return "Wi-Fi coupé"
        if w:
            return f"Wi-Fi {w['bande']}, {w['signal']} %"
        return self.reseau.get("liaison") or ""

    def _afficher_mesure(self, m, incident):
        verdict = self._verdict(incident)
        titre, liaison = verdict[2], self._liaison(m)
        wifi = self.reseau.get("wifi")
        self.derniere = (verdict, m, self.points, liaison, nom_box(wifi["ssid"] if wifi else ""))
        self.title(f"⚠ {titre}" if incident else NOM)  # visible dans la barre des tâches
        self.plateau.actualiser("panne" if incident else "ok")
        visible = self.state() in ("normal", "zoomed")
        self.surveillance.detailler = visible and self.ecran == "performances"
        self.droits.regarde = visible
        if self.en_panne != bool(incident):
            self.en_panne = bool(incident)
            self.colorer_menu()
        if not visible:  # cachée ou réduite : rien d'autre à dessiner
            return
        if self.ecran != "connexion":
            if self.ecran == "performances":
                self.ecrans["performances"].mesure(self.points)
            return
        self._montrer_mesure()

    def _montrer_mesure(self):
        """Verdict et temps de réponse."""
        if not self.derniere:
            return
        (etat, _, titre, detail, couleur, lieu), m, points, liaison, box = self.derniere
        if self.onglet == "direct":
            self._sous_titrer()
            self.cadran.dire(titre, detail, couleur, m.net)
            self.orbite.montrer(m, points, liaison, box, etat, lieu)
            self.cadran.dessiner()

    def _ajouter_fiche(self, fiche):
        resume, explication, programme = diagnostic.expliquer(fiche)
        self._ajouter_ligne(fiche["début"], duree(fiche["durée (s)"]), resume, programme or "Aucun", explication, "panne" if fiche["cause"] in (CAUSES[LOCAL], CAUSES[LIGNE]) else "alerte")

    def _ajouter_lag(self, fiche):
        self._ajouter_ligne(fiche["heure"], "Signalé", f"Ralentissement : {fiche['cause']}", "–", fiche["explication"], "alerte")

    def _ajouter_ligne(self, heure, combien, resume, programme, explication, couleur):
        self.aucun.place_forget()
        quand = datetime.strptime(heure, "%Y-%m-%d %H:%M:%S")
        debut = quand.strftime("%d/%m %H:%M:%S")
        ligne = self.liste.insert("", 0, values=(debut, combien, resume, programme))
        self.fiches[ligne] = f"{debut[6:]} : {explication}"
        self.liste.selection_set(ligne)
        self.liste.see(ligne)
        self.semaine.ajouter(quand, ligne, resume if combien == "Signalé" else f"{resume}, {combien}", couleur)
        if hasattr(self, "onglet"):
            self._sous_titrer()

    def _ouvrir_incident(self, ligne):
        """`ligne` None : la liste, sans rien y choisir."""
        self.choisir("incidents")
        if not ligne:
            return
        self.liste.selection_set(ligne)
        self.liste.see(ligne)

    def _expliquer_choix(self, _):
        choix = self.liste.selection()
        self.explication.configure(text=self.fiches[choix[0]] if choix else "")

    def _diagnostiquer(self, relancer=True):
        if relancer:  # d'abord : une erreur ne doit pas arrêter les suivants
            self.after(60000, self._diagnostiquer)
        historique = diagnostic.charger(self.dossier)
        self.semaine.surveiller({x["minute"] for x in historique.minutes})
        self._montrer_rythme(historique.rythme)
        constats = diagnostic.diagnostiquer(self.reseau, self.voisins, historique, self.test)
        if constats != self.constats:  # ne pas redessiner sous les yeux pour rien
            self.constats = constats
            self._afficher_constats()

    def _montrer_rythme(self, r):
        self.heures.montrer(r)
        titre, detail, conseil = rythme.dire(r)
        self.rythme_titre.configure(text=titre)
        self.rythme_detail.configure(text=detail)
        self.rythme_conseil.configure(text=conseil)
        if conseil:
            self.rythme_conseil.pack(fill="x", pady=(self.px(4), 0))
        else:
            self.rythme_conseil.pack_forget()

    def _afficher_constats(self):
        c, px = self.c, self.px
        self.cartes.vider()
        for rang, x in enumerate(self.constats):
            symbole, couleur = GRAVITES[x.gravite]
            carte = Panneau(self.cartes.contenu, px)
            carte.pack(fill="x", pady=(0, px(10)))
            tk.Label(carte, text=symbole, font=icone(15), fg=c[couleur], bg=c["carte"], bd=0).pack(side="left", anchor="n", padx=px(18), pady=px(15))
            corps = tk.Frame(carte, bg=c["carte"])
            corps.pack(fill="x", padx=(0, px(18)), pady=px(12))
            lignes = [(x.titre, 12 if rang else 15, True, "texte"), (x.explication, 10, False, "doux")]
            if x.conseil:
                lignes.append((f"À faire : {x.conseil}", 10, False, "texte"))
            if x.faire:
                lignes.append(("Quoi faire", 10, True, "texte"))
                numeros = [f"{n}. {etape}" for n, etape in enumerate(x.faire, 1)] if len(x.faire) > 1 else x.faire
                lignes += [(etape, 10, False, "texte") for etape in numeros]
            if x.innocents:
                lignes.append((f"Hors de cause : {', '.join(x.innocents)}.", 10, False, "ok"))
            for texte, taille, gras, teinte in lignes:
                ligne = self.grand(corps, texte, 14) if taille == 15 else self.texte(corps, texte, taille, gras, teinte)
                ligne.pack(fill="x", pady=(0, px(3)))
                self.cartes.suivre(ligne, px(80))
        self._resumer_constats()

    def _resumer_constats(self):
        """Le plus important, sur la carte qui ouvre tous les autres."""
        if self.progres or not self.constats:
            return
        n = sum(x.gravite in (diagnostic.PROBLEME, diagnostic.CONSEIL) for x in self.constats)
        premier = next((x for grave in (diagnostic.PROBLEME, diagnostic.CONSEIL) for x in self.constats if x.gravite == grave), self.constats[0])
        symbole, couleur = GRAVITES[premier.gravite]
        self.signe.configure(text=symbole, fg=self.c[couleur])
        self.conseil.configure(text=lier(premier.titre))
        self.pourquoi.configure(text=lier(textwrap.shorten(premier.conseil or premier.explication, 72 if len(premier.titre) < 32 else 38, placeholder="…")))
        self.combien.configure(text=f"{n} à suivre" if n else "Rien à faire", fg=self.c["doux" if n else "ok"])


def main():
    if "--mesures-admin" in sys.argv:  # lancé par droits.Droits, avec l'accord de Windows
        from droits import servir

        servir(*sys.argv[sys.argv.index("--mesures-admin") + 1 :])
        return
    if "--corriger" in sys.argv:  # lancé par corrections.en_administrateur(), avec l'accord de Windows
        from corrections import servir

        sys.exit(servir(sys.argv[sys.argv.index("--corriger") + 1 :]))
    if "--effacer-restes" in sys.argv:  # lancé par desinstaller.agir(), avec l'accord de Windows
        from desinstaller import servir

        sys.exit(servir(sys.argv[sys.argv.index("--effacer-restes") + 1]))
    if "--autoriser" in sys.argv:  # lancé par acces.autoriser(), avec l'accord de Windows
        sys.exit(acces.main(sys.argv[-2:]))
    if "--demander-acces" in sys.argv:  # lancé par l'installateur, quand tout est en place
        acces.a_l_installation(int(sys.argv[-1]), Journal(DOSSIER))
        return
    if "--analyser-disques" in sys.argv:  # lancé par espace.verifier()
        from espace import analyser_vers

        analyser_vers(sys.argv[-1])
        return
    if "--a-part" in sys.argv:  # lancé par apart.demander()
        apart.servir(*sys.argv[sys.argv.index("--a-part") + 1 :])
        return
    if "--maj" in sys.argv:  # lancé par maj.py
        maj.servir(*sys.argv[-2:])
        return
    if "--desinstaller" not in sys.argv:
        plateau.arreter_autre(plateau.ANCIENNE_CLASSE)
    # Appels de l'installateur : aucune fenêtre.
    if "--quitter" in sys.argv or "--installer" in sys.argv or "--desinstaller" in sys.argv:
        plateau.arreter_autre()
        if "--installer" in sys.argv:
            demarrage.reprendre_ancien_nom()
            demarrage.ajouter_au_menu()
            if demarrage.actif():  # installée ailleurs qu'avant : le raccourci doit viser le nouveau dossier
                demarrage.activer()
        if "--desinstaller" in sys.argv:
            demarrage.desactiver()
            demarrage.desactiver(demarrage.MENU)
            if acces.garde():
                acces.retirer()
            import apo

            try:
                apo.rendre()
            except OSError:
                pass  # rien ne doit empêcher de désinstaller
        return
    noyau = ctypes.WinDLL("kernel32", use_last_error=True)
    verrou = noyau.CreateMutexW(None, False, ctypes.c_wchar_p(demarrage.IDENTITE))  # gardé jusqu'à la fin
    if verrou and ctypes.get_last_error() == 183:
        # Déjà lancé, sans doute caché près de l'horloge : montrer sa fenêtre.
        if "--reduit" not in sys.argv and not plateau.reveiller():
            messagebox.showinfo(NOM, "Vigie est déjà ouverte.")
        sys.exit()
    demarrage.reprendre_ancien_nom()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(demarrage.IDENTITE))
    # Après une mise à jour, comme elle était ; lancée avec Windows, cachée près de l'horloge.
    suite = os.environ.pop(maj.SUITE, "") or ("cachee" if "--reduit" in sys.argv else "")
    devant = ctypes.wintypes.HWND(ctypes.windll.user32.GetForegroundWindow())
    sys.setswitchinterval(0.001)  # l'affichage reprend la main tout de suite sur les mesures : à 165 Hz, une image ne dure que 6 ms
    ouverture = None
    mouvement.IMAGES = IMAGES.get(Journal(DOSSIER).reglages().get("images"))
    if not suite and mouvement.animations():
        ecran = moniteurs.prevu(Journal(DOSSIER).reglages(), moniteurs.liste(), moniteurs.souris())
        ouverture = Ouverture(ctypes.windll.user32.GetDpiForSystem() / 96, ecran.zone)
        ouverture.start()
        ouverture.calme.wait(2)
    discrete = suite == "cachee" or suite.endswith("|0")
    if discrete:  # Tk fait passer devant sa première fenêtre, même invisible : un jeu en plein écran y perdrait l'écran
        ctypes.windll.user32.LockSetForegroundWindow(1)
    fenetre = Fenetre(transparente=bool(ouverture) or suite == "cachee")
    if ouverture:
        fenetre.entrer(ouverture)
    elif suite:
        fenetre.reprendre(suite)
        if suite.endswith("|0"):
            fenetre.update()  # ce qui attend encore passerait devant une fois le verrou levé
        if discrete:
            ctypes.windll.user32.LockSetForegroundWindow(2)  # les autres programmes peuvent de nouveau passer devant
        if suite.endswith("|0"):  # rendre le clavier au programme qui l'avait
            ctypes.windll.user32.SetForegroundWindow(devant)
    else:
        fenetre.after(ACCES_MS, fenetre._accueillir)
    fenetre.mainloop()


if __name__ == "__main__":
    main()
