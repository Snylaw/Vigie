"""Fenêtre de surveillance de la connexion."""

import ctypes
import ctypes.wintypes
import gc
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from collections import Counter, deque
from datetime import datetime
from tkinter import messagebox, ttk

import acces
import apart
import demarrage
import diagnostic
import garde
import maj
import plateau
import rythme
from dessin import COULEURS, FOND, Attente, Bouton, Cadran, Champ, Defilant, Heures, Releves, Telechargement, icone, lettre, lier, melange, ms, police, preparer_polices, releves
from droits import ABSENT, ECHEC, OUVERT, Droits
from droits import ATTENTE as EN_ATTENTE
from moteur import ACCES, CAUSES, DNS, LIGNE, LOCAL, LOIN, OPERATEUR, SERVICE, Surveillance, etat_memoire, nombre, ouvrir_dossier
from programmes import INCONNU

DOSSIER = demarrage.JOURNAUX
NOM = "Vigie"
# Icônes de la police « Segoe MDL2 Assets », fournie avec Windows 10 et 11.
WIFI, PERFORMANCES, PLANTAGES, DEMARRAGE, DISQUES, LOGICIELS, PILOTES, OPTIMISER, CONFIG, SON = "\ue701", "\uec4a", "\uebe8", "\ue7e8", "\ueda2", "\ue71d", "\ue950", "\ue945", "\ue977", "\ue7f6"
CADENAS, CADENAS_OUVERT = "\ue72e", "\ue785"
VALIDE, ATTENTION, ERREUR, INFORMATION, ATTENTE = "\ue930", "\ue7ba", "\uea39", "\ue946", "\ue916"
# Une recherche de mise à jour ne lit que quelques centaines d'octets : souvent, pour l'annoncer presque aussitôt.
PREMIERE_MAJ_S, REFAIRE_MAJ_S, PRETE_MAJ_S, EN_JEU_MAJ_S = 5, 120, 3600, 30
RELANCE_S = 3  # délai entre deux essais
DISQUES_S, REFAIRE_DISQUES_S = 180, 12 * 3600  # santé des disques : une fois le PC démarré, puis de temps en temps
PRESENT_S, ABSENT_S = 60, 20  # une bulle importante attend que quelqu'un touche au PC ; délai entre deux coups d'œil
DETOURS = "detours.json"  # detours.FICHIER, sans charger ce module pour rien
PATIENCE = 90  # coups d'œil : une demi-heure de plein écran, puis tant pis. Un PC qui ne sert qu'aux films ne la verrait jamais
CALME_S, CALME_DERRIERE_S = 10, 3  # temps sans toucher au PC avant de la relancer : Vigie devant ; ouverte derrière autre chose
COCHE, VIDE = "\u2611", "\u2610"

VERDICTS = {
    LOCAL: ("Problème entre ton PC et la box", "Ta box tarde à répondre. Ta ligne internet n'est pas en cause.", "panne"),
    LIGNE: ("La box répond, mais internet non", "Le problème vient de la ligne ou de l'opérateur.", "panne"),
    DNS: ("Les noms de sites ne répondent pas", "Internet marche, c'est le serveur DNS qui bloque.", "alerte"),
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


def bref(v):
    return "sans réponse" if v is None else f"{v} ms"


def trafic(m):
    return f"↓ {nombre(m.recu)}   ↑ {nombre(m.envoye)}"


def _separe(dossier):
    """(volume pour soi, volume pour les autres, sortie choisie) si les partages Discord doivent avoir deux volumes, sinon None."""
    try:
        if b'"partage": [' not in (dossier / "son.json").read_bytes():
            return None  # jamais servi : rien à charger
    except OSError:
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


def _plein_ecran():
    """Un film, une présentation, un jeu que Vigie ne connaît pas ; ou un écran verrouillé."""
    etat = ctypes.c_int()
    ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(etat))
    return _couvre_tout() if etat.value == 2 else 0 < etat.value < 5  # 2 : il suffit d'un jeu laissé ouvert derrière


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

    def __init__(self, dossier=DOSSIER):
        super().__init__()
        self.tk.createcommand("bgerror", lambda _: None)  # sinon Tk ouvre lui-même une boîte d'erreur, en anglais
        self.title(NOM)
        self.iconbitmap(demarrage.ICONE)
        preparer_polices(self)
        self.c = c = COULEURS
        self.configure(bg=c["fond"])
        echelle = self.winfo_fpixels("1i") / 96
        self.px = px = lambda n: round(n * echelle)
        self.geometry(f"{px(1060)}x{px(800)}")
        self.minsize(px(940), px(700))
        self.dossier = dossier
        self.depart = time.time()
        self.points = deque(maxlen=600)  # None : trou dans les mesures (PC en veille)
        self.bilan = Counter()
        self.reseau, self.voisins, self.test = {}, [], None
        self.constats = None
        self.en_panne = False
        self.alertes = []  # disques qui s'abîment, tant que l'écran Disques n'a pas été ouvert
        self.alerte_attend, self.patience = False, PATIENCE  # le bon moment pour le dire
        self.derniere = None  # de quoi remplir l'aperçu dès son ouverture
        self.apercu = self.bulle = None
        self.droits = Droits(demarrage.IDENTITE)
        self.droits.garde = acces.garde()
        self.droits_vus = self._etat_des_droits()
        self.accord_demande = False  # celui de compter les images, une fois pour toutes
        self._styles()
        self._construire()
        self.choisir("direct")
        self.aller("connexion")
        self.update_idletasks()
        cadre = ctypes.windll.user32.GetParent(self.winfo_id())
        # Barre de titre sombre, de la couleur du fond quand Windows 11 le permet.
        for reglage, valeur in ((20, 1), (35, int(FOND[5:7] + FOND[3:5] + FOND[1:3], 16))):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(cadre, reglage, ctypes.byref(ctypes.c_int(valeur)), 4)
        self.surveillance = Surveillance(dossier, self.droits)
        icones = {"ok": demarrage.ICONE, "panne": demarrage.ICONE.with_name("icone-panne.ico")}
        self.plateau = plateau.Plateau(self.surveillance.sorties, icones, NOM, self.surveillance.arreter)
        if self.plateau.raccourci:
            self.bouton_lag.configure(text=f"Ça bugue maintenant ({plateau.RACCOURCI})")
        self.surveillance.demarrer()
        self.partage, self.averti = None, []  # le son à deux volumes, chargé la première fois qu'il sert
        separe = _separe(dossier)
        if separe or (dossier / DETOURS).exists():  # activé une fois pour toutes ; ou une appli attend encore qu'on lui rende sa sortie
            self.ouvrir_partage()
        if separe:
            self.partage.activer(*separe)
        self.protocol("WM_DELETE_WINDOW", self.cacher)
        self.after(200, self._relever)
        self.after(1500, self._diagnostiquer)
        self.after(DISQUES_S * 1000, self._garder_disques)
        self.telechargement = None  # la barre, quand il y a une mise à jour
        self.maj_prete, self.maj_ratees = None, 0  # version prête à installer ; échecs de suite
        self.maj_refusee = None  # version qui n'a pas pu s'installer : ne plus essayer sans un clic
        if demarrage.INSTALLE:  # depuis les sources, il n'y a rien à remplacer
            self.after(2000, self._annoncer_installee)
            self.after(PREMIERE_MAJ_S * 1000, self._chercher_maj)

    # ------------------------------------------------------------ construction

    def _styles(self):
        c, px = self.c, self.px
        s = ttk.Style(self)
        s.theme_use("default")  # le thème natif de Windows refuse les couleurs
        s.configure("Treeview", background=c["fond"], fieldbackground=c["fond"], foreground=c["texte"], borderwidth=0, rowheight=px(30), font=police(10))
        s.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        s.map("Treeview", background=[("selected", c["survol"])], foreground=[("selected", c["texte"])])
        s.configure("Treeview.Heading", background=c["fond"], foreground=c["doux"], relief="flat", borderwidth=0, padding=(px(4), px(4)), font=police(9))
        s.map("Treeview.Heading", background=[("active", c["fond"])])
        s.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"sticky": "nswe"})]})])
        s.configure("Vertical.TScrollbar", troughcolor=c["fond"], background=c["trait"], borderwidth=0, relief="flat", width=px(8))
        # Sans rien à faire défiler, la barre se désactive : elle se fond alors dans la page.
        s.map("Vertical.TScrollbar", background=[("disabled", c["fond"]), ("active", c["doux"])])

    def texte(self, parent, texte="", taille=10, gras=False, couleur="texte", fond="fond", **options):
        return tk.Label(parent, text=texte, font=police(taille, gras), fg=self.c[couleur], bg=self.c[fond], anchor="w", justify="left", bd=0, padx=0, **options)

    def grand(self, parent, texte, taille, couleur="texte", fond="fond"):
        return tk.Label(parent, text=texte, font=lettre(taille), fg=self.c[couleur], bg=self.c[fond], anchor="w", justify="left", bd=0, padx=0, pady=0)

    def bouton(self, parent, texte, action, principal=False, largeur=0):
        return Bouton(parent, self.px, texte, action, principal, largeur)

    def _construire(self):
        c, px = self.c, self.px
        menu = tk.Frame(self, bg=FOND, width=px(186))
        menu.pack(side="left", fill="y")
        menu.pack_propagate(False)
        tk.Label(menu, text=NOM, font=lettre(18), fg=c["texte"], bg=FOND, bd=0, anchor="w").pack(fill="x", padx=px(22), pady=(px(22), px(20)))
        connexion = tk.Frame(self, bg=c["fond"])
        # Un écran par fonction. Une fonction : pour ne la charger qu'à sa première ouverture.
        self.ecrans = {"connexion": lambda: connexion, "performances": self._creer_performances, "optimiser": self._creer_optimiser, "config": self._creer_config, "son": self._creer_son, "plantages": self._creer_plantages, "demarrage": self._creer_demarrage, "disques": self._creer_disques, "logiciels": self._creer_logiciels, "pilotes": self._creer_pilotes, "acces": self._creer_acces}
        self.menu = {}
        for cle, symbole, nom in (("connexion", WIFI, "Connexion"), ("performances", PERFORMANCES, "Performances"), ("optimiser", OPTIMISER, "Optimiser"), ("config", CONFIG, "Config"), ("son", SON, "Son"), ("plantages", PLANTAGES, "Plantages"), ("demarrage", DEMARRAGE, "Démarrage"), ("disques", DISQUES, "Disques"), ("logiciels", LOGICIELS, "Logiciels"), ("pilotes", PILOTES, "Pilotes")):
            self.menu[cle] = self._entree(menu, symbole, nom, lambda cle=cle: self.aller(cle))
            self.menu[cle][0].pack(fill="x")
        self.acces = self._entree(menu, CADENAS, "Accès limité", lambda: self.aller("acces"))
        self.version = self.texte(menu, f"Version {maj.VERSION}", 9, couleur="doux")
        self.version.pack(side="bottom", fill="x", padx=px(22), pady=(0, px(14)))
        self.acces[0].pack(side="bottom", fill="x", pady=(0, px(2)))

        barre = tk.Frame(connexion, bg=c["fond"])
        barre.pack(fill="x", padx=px(28), pady=(px(20), 0))
        self.bouton_lag = self.bouton(barre, "Ça bugue maintenant", self._signaler_lag, principal=True, largeur=px(232))
        self.bouton_lag.pack(side="right")
        self.onglets = {}
        for cle, nom in (("direct", "En direct"), ("incidents", "Incidents"), ("diagnostic", "Diagnostic")):
            b = tk.Button(
                barre, text=nom, command=lambda cle=cle: self.choisir(cle), font=police(12, True), bg=c["fond"], activebackground=c["fond"],
                activeforeground=c["texte"], relief="flat", bd=0, padx=0, pady=px(4), cursor="hand2",
                highlightthickness=px(1), highlightbackground=c["fond"], highlightcolor=c["ok"],
            )
            b.pack(side="left", padx=(0, px(24)))
            self.onglets[cle] = (b, tk.Frame(connexion, bg=c["fond"]))
        # Hors du cadran, le verdict reste visible en une ligne.
        self.verdict = self.texte(barre, "", 10)
        self.verdict.pack(side="right", padx=px(20))
        self._construire_direct(self.onglets["direct"][1])
        self._construire_incidents(self.onglets["incidents"][1])
        self._construire_diagnostic(self.onglets["diagnostic"][1])
        self.fiches, self.derniers = {}, deque(maxlen=3)
        historique = diagnostic.charger(self.dossier, habitudes=False)  # une seconde plus tard, avec le diagnostic
        passe = [(x["début"], self._ajouter_fiche, x) for x in historique.incidents] + [(x["heure"], self._ajouter_lag, x) for x in historique.lags]
        for _, ajouter, fiche in sorted(passe, key=lambda x: x[0])[-100:]:
            ajouter(fiche)
        self._montrer_essai(historique.essai)

    def _entree(self, menu, symbole, nom, action):
        """Entrée du menu de gauche : (bloc, icône, titre)."""
        px = self.px
        bloc = tk.Frame(menu, bg=FOND, cursor="hand2", takefocus=True, highlightthickness=px(1), highlightbackground=FOND, highlightcolor=self.c["ok"])
        dessin = tk.Label(bloc, text=symbole, font=icone(12), bg=FOND, bd=0)
        dessin.pack(side="left", padx=(px(21), px(13)), pady=px(11))
        titre = tk.Label(bloc, text=nom, font=police(11), bg=FOND, bd=0)
        titre.pack(side="left")
        for x in (bloc, dessin, titre):
            x.bind("<Button-1>", lambda _: action())
        for touche in ("<Return>", "<space>"):
            bloc.bind(touche, lambda _: action())
        return bloc, dessin, titre

    def defilant(self, parent):
        return Defilant(parent, self.px, self.c)

    def _creer_performances(self):
        from page_performances import PagePerformances

        self.memoire_go = etat_memoire()[1]
        return PagePerformances(self, self)

    def _creer_pilotes(self):
        from page_liste import PageListe
        from pilotes import verifier

        attente = "Je demande à Windows Update et à NVIDIA. Ça peut prendre une demi-minute."
        return PageListe(self, self, verifier, attente, 24 * 3600)

    def _creer_logiciels(self):
        from logiciels import mettre_a_jour, verifier
        from page_liste import PageListe

        return PageListe(self, self, verifier, "Je demande à winget, l'outil d'installation de Windows.", 24 * 3600, mettre_a_jour, "Téléchargement et installation. Ça peut prendre quelques minutes.")

    def _creer_demarrage(self):
        from lancements import regler, verifier
        from page_liste import PageListe

        return PageListe(self, self, verifier, "Je regarde ce qui se lance avec Windows.", 300, regler)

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

    def _creer_plantages(self):
        from page_liste import PageListe
        from plantages import verifier

        def reparer(demande):
            from reparer import agir

            return agir(demande)

        manque = ("Écran bleu", "Vigie ne peut pas lire quel pilote a causé l'écran bleu. Windows réserve ces fichiers à l'administrateur.")
        attente = "C'est en cours, et ça peut prendre 20 minutes. Tu peux continuer à utiliser ton PC : ne l'éteins pas, c'est tout."
        return PageListe(self, self, lambda: verifier(self.droits.lire_pannes()), "Je relis les journaux de Windows.", 300, reparer, attente, manque, boutons=False)

    def _construire_direct(self, page):
        c, px = self.c, self.px
        bas = tk.Frame(page, bg=c["fond"], height=px(104))
        bas.pack(side="bottom", fill="x")
        bas.pack_propagate(False)
        tk.Frame(bas, bg=c["trait"], height=1).pack(fill="x")
        self.recents = []  # les 3 derniers incidents, à cliquer pour l'explication
        rangee = tk.Frame(bas, bg=c["fond"])
        rangee.pack(fill="both", expand=True, pady=(px(12), 0))
        for i in range(3):
            case = tk.Frame(rangee, bg=c["fond"])
            case.grid(row=0, column=i, sticky="nsew", padx=(0, px(20)))
            rangee.columnconfigure(i, weight=1, uniform="recent")
            lignes = [self.texte(case, "", 10, couleur=teinte) for teinte in ("alerte", "texte", "doux")]
            for x in lignes:
                x.pack(fill="x")
            self.recents.append((case, lignes))
        self.recents[0][1][1].configure(text="Aucun incident ces 7 derniers jours")

        cote = tk.Frame(page, bg=c["fond"], width=px(232))
        cote.pack(side="right", fill="y", pady=(px(26), 0))
        cote.pack_propagate(False)
        self.releves = Releves(cote, px, ("pc", "box", "oper", "pertes"))
        self.releves.pack(fill="x")
        self.services = self.texte(cote, "", 9, couleur="doux")
        self.services.pack(side="bottom", fill="x", pady=(0, px(12)))
        self.cadran = Cadran(page, px)
        self.cadran.pack(side="left", fill="both", expand=True, padx=(0, px(24)), pady=(px(4), px(10)))

    def _construire_incidents(self, page):
        c, px = self.c, self.px
        pied = tk.Frame(page, bg=c["fond"])
        pied.pack(side="bottom", fill="x", pady=(px(14), 0))
        self.resume = self.texte(pied, "", 9, couleur="doux")
        self.resume.pack(side="left")
        self.bouton(pied, "Ouvrir les journaux", lambda: ouvrir_dossier(self.dossier)).pack(side="right")
        self.auto = self.bouton(pied, "", self._basculer_auto)
        self.auto.pack(side="right", padx=px(8))
        self._montrer_auto()

        self.rythme = tk.Frame(page, bg=c["fond"])
        self.rythme.pack(fill="x", pady=(px(18), 0))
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
        self.liste = ttk.Treeview(page, columns=[x[0] for x in colonnes], show="headings", height=8)
        for cle, nom, largeur in colonnes:
            self.liste.heading(cle, text=nom, anchor="w")
            self.liste.column(cle, width=px(largeur), anchor="w")
        self.explication = self.texte(page, "", 10, fond="carte", wraplength=px(740), height=2)
        self.explication.configure(anchor="nw", padx=px(14), pady=px(7))
        self.explication.pack(side="bottom", fill="x", pady=(px(6), 0))
        self.explication.bind("<Configure>", lambda e: self.explication.configure(wraplength=e.width - px(32)))
        self.liste.pack(fill="both", expand=True, pady=(px(16), 0))
        self.liste.bind("<<TreeviewSelect>>", self._expliquer_choix)
        self.aucun = self.texte(self.liste, "Aucun incident ces 7 derniers jours.", 10, couleur="doux")
        self.aucun.place(relx=0.5, rely=0.6, anchor="center")

    def _construire_diagnostic(self, page):
        c, px = self.c, self.px
        barre = tk.Frame(page, bg=c["fond"])
        barre.pack(fill="x", pady=px(14))
        self.bouton_test = self.bouton(barre, "Tester ma connexion", self._lancer_test, principal=True)
        self.bouton_test.pack(side="left")
        self.bouton(barre, "Copier un bilan", self._copier_bilan).pack(side="left", padx=px(8))
        self.bouton_essai = self.bouton(barre, "", self._basculer_essai)
        self.bouton_essai.pack(side="left", padx=(0, px(8)))
        self.etape = self.texte(barre, "Le test dure 25 s et ralentit la connexion.", 9, couleur="doux")
        self.etape.pack(side="left", padx=px(6))

        self.cartes = self.defilant(page)
        self.cartes.pack(fill="both", expand=True)
        self.silhouette = None  # pendant un test, à la place du résultat qui arrive
        self.bind("<MouseWheel>", self._molette)

    # ------------------------------------------------------------ actions

    def aller(self, cle):
        """Affiche un des écrans du menu de gauche."""
        self.ecran = cle
        if callable(self.ecrans[cle]) and not isinstance(self.ecrans[cle], tk.Widget):
            self.ecrans[cle] = self.ecrans[cle]()
        for nom, page in self.ecrans.items():
            if isinstance(page, tk.Widget) and nom != cle:
                page.pack_forget()
        self.ecrans[cle].pack(side="left", fill="both", expand=True)
        self.colorer_menu()
        if cle == "connexion":
            self._liberer()
            self._montrer_mesure()
        else:
            self._liberer()
            self.ecrans[cle].montrer()

    def _liberer(self):
        """Rend la mémoire des cadrans qui ne se voient plus ; la prochaine mesure les redessine."""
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
        """Windows a dit oui : a-t-il aussi gardé l'accord de compter les images ? Optimiser permet de le retirer."""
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
            self._montrer_bulle("Accès complet : c'est réglé pour de bon", "Vigie le gardera chaque fois que ton PC redémarre, sans rien te redemander. Pour le retirer : le cadenas, en bas à gauche.")
        if etat == OUVERT and self.accord_demande and not garde:
            self.accord_demande = False
            self._retenir_accord()
        for page in self.ecrans.values():
            if hasattr(page, "droits_changes"):
                page.droits_changes(etat)

    def _proposer_acces(self):
        """À la première ouverture de la fenêtre. Ensuite, le cadenas y mène."""
        journal = self.surveillance.journal
        if acces.ici() and not self.droits.garde and "acces" not in journal.reglages():
            journal.regler("acces", "proposé")
            self.aller("acces")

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

    def _ouvrir_disques(self):
        self.aller("disques")
        self.ouvrir()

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

    def _chercher_maj(self):
        if self._en_jeu():  # ne rien télécharger pendant une partie
            self.after(EN_JEU_MAJ_S * 1000, self._chercher_maj)
        else:
            threading.Thread(target=self._preparer_maj, daemon=True).start()

    def _preparer_maj(self):
        sorties = self.surveillance.sorties
        sorties.put(("maj prête", maj.preparer(lambda *avance: sorties.put(("maj", *avance)))))

    def _suivre_maj(self, version, fait, total):
        if self.maj_prete and version != self.maj_prete:  # encore plus récente : la précédente n'est plus complète
            self._retirer_maj()
        if not self.telechargement:
            self.telechargement = Telechargement(self.version.master, self.px, "Relancer", self._relancer)
            self.telechargement.pack(side="bottom", fill="x", padx=self.px(22), pady=(self.px(4), self.px(10)), after=self.version)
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
        self.after(attente * 1000, self._chercher_maj)

    def _installer_maj(self, version, notes):
        """Dès que ça ne gêne pas. Un bouton seulement si la relance ferait perdre l'accès complet, ou si elle a déjà raté."""
        if version != self.maj_prete:
            return
        if self._en_jeu():
            self.after(EN_JEU_MAJ_S * 1000, lambda: self._installer_maj(version, notes))
        elif self.acces_perdu or version == self.maj_refusee:
            self.telechargement.suivre(f"Vigie {version} est prête", 1)
            self.telechargement.proposer()
            perte = "Windows te redemandera ton accord pour l'accès complet.\n\n" if self.acces_perdu else ""
            self._montrer_bulle(f"Vigie {version} est prête", f"{self._nouveautes(notes)}\n\n{perte}Clique ici, puis sur « Relancer » en bas à gauche.", self.ouvrir, 30)
        elif self._occupee() or not self.telechargement.pleine:
            self.after(RELANCE_S * 1000, lambda: self._installer_maj(version, notes))
        else:
            self._relancer()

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
                self.telechargement.proposer()
                if self.telechargement.bouton:
                    self.telechargement.bouton.activer(True, "Relancer")
            self._montrer_bulle("La mise à jour n'est pas installée", erreur)

    def _annoncer_installee(self):
        r = maj.vient_d_etre_installee()
        if r:
            reussie, version, notes = r
            if reussie:
                self._montrer_bulle(f"Vigie {version} est installée", self._nouveautes(notes))
            else:
                self.maj_refusee = version
                self._montrer_bulle("La mise à jour n'est pas installée", "Un fichier était occupé. La version d'avant marche toujours, tu peux réessayer.")

    def colorer_menu(self):
        """L'écran ouvert est en clair, les autres en gris."""
        if not hasattr(self, "ecran"):
            return
        c, malades = self.c, {"connexion": self.en_panne, "disques": bool(self.alertes)}
        for nom, (_, dessin, titre) in self.menu.items():
            actif = nom == self.ecran
            titre.configure(fg=c["texte" if actif else "doux"], font=police(11, actif))
            # Un problème de connexion ou de disque se voit aussi depuis les autres écrans.
            dessin.configure(fg=c["alerte" if malades.get(nom) else "texte" if actif else "doux"])
        bloc, dessin, titre = self.acces
        d, couleur = self.droits, c["texte" if self.ecran == "acces" else "doux"]
        texte = "Accès complet,\ngardé au redémarrage" if d.garde else "Accès complet" if self.acces_complet else "En attente…" if d.visible == EN_ATTENTE else "Accès limité"
        titre.configure(text=texte, fg=couleur, justify="left", font=police(10 if d.garde else 11))
        dessin.configure(text=CADENAS_OUVERT if self.acces_complet else CADENAS, fg=couleur)

    def choisir(self, cle):
        self.onglet = cle
        for nom, (bouton, page) in self.onglets.items():
            bouton.configure(fg=self.c["texte" if nom == cle else "doux"])
            if nom == cle:
                page.pack(fill="both", expand=True, padx=self.px(28), pady=(0, self.px(18)))
            else:
                page.pack_forget()
        if cle != "direct":
            self.cadran.liberer()
        self._montrer_mesure()

    def _molette(self, e):
        if self.ecran not in ("connexion", "performances"):
            self.ecrans[self.ecran].zone.molette(e.delta // 120)
        elif self.ecran == "connexion" and self.onglet == "diagnostic":
            self.cartes.molette(e.delta // 120)

    def _montrer_auto(self):
        self.auto.configure(text=f"{COCHE if demarrage.actif() else VIDE}  Lancer avec Windows")

    def _basculer_auto(self):
        try:
            demarrage.desactiver() if demarrage.actif() else demarrage.activer()
        except (OSError, subprocess.SubprocessError) as erreur:
            messagebox.showerror(NOM, f"Réglage impossible : {erreur}")
        self._montrer_auto()

    def _lancer_test(self):
        self.bouton_test.activer(False)
        self.silhouette = Attente(self.onglets["diagnostic"][1], self.px, boutons=False, height=self.px(10 + Attente.LIGNE))
        self.silhouette.pack(fill="x", before=self.cartes)
        self.surveillance.tester()

    def _finir_test(self, resultat, voisins):
        self.bouton_test.activer(True)
        if self.silhouette:
            self.silhouette.destroy()
            self.silhouette = None
        self.voisins = voisins or self.voisins
        if not resultat:
            self.etape.configure(text="Le test a échoué, réessaie.")
            return
        self.test = resultat
        self.surveillance.journal.test(resultat)
        self.etape.configure(text=f"Test terminé à {resultat.date[11:]}.")
        self._diagnostiquer(relancer=False)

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
        """Un réglage de l'écran Optimiser se compare tout seul, sans interrompre un autre essai."""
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
            self._montrer_bulle("Test en cours", "Il charge la connexion exprès, c'est normal si ça rame. Réessaie quand il est fini.")
            return
        t = time.time()
        fiche = diagnostic.expliquer_lag(self.points, t, bool(self.surveillance.carte.cherchait(t - diagnostic.RETOUR_S, t)))
        self.surveillance.journal.lag(fiche)
        self._ajouter_lag(fiche)
        cause = fiche["cause"]
        titre = {diagnostic.PAS_LA_CONNEXION: "Ce n'est pas ta connexion", diagnostic.TROP_TOT: diagnostic.TROP_TOT}.get(cause)
        self._montrer_bulle(titre or f"Cause probable : {cause[0].lower() + cause[1:] if cause.startswith(('Le ', 'Ce ')) else cause}", fiche["explication"])
        self._diagnostiquer(relancer=False)

    def _montrer_bulle(self, titre, texte, action=None, duree_s=12, couleur="texte"):
        """Réponse en bas à droite, par-dessus un jeu en fenêtre, sans lui prendre le clavier. Un clic la ferme, puis lance `action`."""
        self._fermer_bulle()
        px = self.px
        self.bulle = b = tk.Toplevel(self, bg=self.c["carte"], highlightthickness=1, highlightbackground=self.c["survol"])
        b.withdraw()
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        for ligne, lettres, teinte, marges in ((titre, lettre(14), self.c[couleur], (16, 0)), (texte, police(10), melange(self.c["carte"], self.c["texte"], 0.78), (6, 18))):
            tk.Label(b, text=lier(ligne), font=lettres, fg=teinte, bg=self.c["carte"], bd=0, anchor="w", justify="left", wraplength=px(380)).pack(fill="x", padx=px(22), pady=[px(x) for x in marges])
        b.update_idletasks()
        zone = ctypes.wintypes.RECT()  # l'écran sans la barre des tâches
        ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(zone), 0)
        b.geometry(f"+{zone.right - b.winfo_reqwidth() - px(14)}+{zone.bottom - b.winfo_reqheight() - px(14)}")
        b.deiconify()
        for x in (b, *b.winfo_children()):
            x.bind("<Button-1>", lambda _: (self._fermer_bulle(), action and action()))
        b.after(duree_s * 1000, lambda: self.bulle is b and self._fermer_bulle())

    def _fermer_bulle(self):
        if self.bulle:
            self.bulle.destroy()
            self.bulle = None
            self.after(500, self._alleger)  # montrée fenêtre fermée : rendre sa mémoire

    def cacher(self):
        """La croix : la surveillance continue, avec l'icône près de l'horloge."""
        if self.plateau.present:
            self.withdraw()
            self._liberer()
            self.after(500, self._alleger)
        else:  # pas d'icône pour revenir : rester dans la barre des tâches
            self.iconify()

    def ouvrir(self):
        self._fermer_apercu()
        self.deiconify()
        self.lift()
        self.focus_force()
        self._montrer_mesure()
        self._proposer_acces()
        if self.ecran in ("config", "son", "disques"):  # les premiers se sont vidés quand la fenêtre s'est cachée, le dernier montrerait une vieille santé
            self.ecran_affiche.montrer()

    def quitter(self):
        self.plateau.retirer()
        self.withdraw()
        self._liberer()
        if self.partage:
            self.partage.fermer()
        self.surveillance.arreter()
        self.droits.fermer()
        self.destroy()

    def ouvrir_partage(self):
        if not self.partage:
            from partage import Partage

            self.partage = Partage(self.dossier, lambda: self.surveillance.sorties.put(("partage",)))
        return self.partage

    def _peut_quitter(self):
        """Fermée pendant un partage, une appli rejouerait sans que personne l'entende : le dire, une fois."""
        if not self.partage:
            return True
        self.partage.fermer()
        avant, self.averti = self.averti, self.partage.en_attente
        if self.averti == avant or not self.averti:
            return True
        self.partage.demarrer()  # pour lui rendre sa sortie dès qu'elle s'ouvre
        noms = " et ".join(self.averti)
        self._montrer_bulle(f"Rouvre {noms} avant de quitter Vigie", f"Fermer {noms} pendant ton partage l'a laissé sur une sortie que tu n'écoutes pas : la prochaine fois, tu n'aurais aucun son. Un instant d'ouverture suffit, et Vigie remet tout à sa place.\n\nSinon, quitte quand même, et redémarre le PC avant d'y revenir.", self.ouvrir, 30)
        return False

    def _ouvrir_apercu(self):
        if self.apercu or not self.derniere:
            return
        c, px = self.c, self.px
        self.apercu = a = tk.Toplevel(self, bg=c["fond"], highlightthickness=1, highlightbackground=c["trait"])
        a.withdraw()
        a.overrideredirect(True)
        a.attributes("-topmost", True)
        a.champ = Champ(a, px)
        a.champ.pack(fill="x")
        a.releves = Releves(a, px, ("pc", "box", "oper", "net"), en_ligne=True)
        a.releves.pack(padx=(px(28), px(2)), pady=(0, px(22)))
        self._montrer_mesure(a)
        a.update_idletasks()
        cadre, haut = self.plateau.cadre()
        if not cadre:
            self._fermer_apercu()
            return
        largeur, hauteur, marge = a.winfo_reqwidth(), a.winfo_reqheight(), px(10)
        x = min(max(marge, (cadre[0] + cadre[2] - largeur) // 2), self.winfo_screenwidth() - largeur - marge)
        y = haut - hauteur - marge
        if y < 0:  # barre des tâches en haut de l'écran
            y = cadre[3] + marge
        a.geometry(f"{largeur}x{hauteur}+{x}+{y}")
        a.deiconify()

    def _fermer_apercu(self):
        if self.apercu:
            self.apercu.destroy()
            self.apercu = None
        self.plateau.survole = False

    def _suivre_plateau(self, quoi):
        """Renvoie False quand l'outil vient de se fermer."""
        if quoi == "ceder" or (quoi == "quitter" and self._peut_quitter()):
            self.quitter()
            return False
        if quoi == "quitter":
            return True
        {"ouvrir": self.ouvrir, "survol": self._ouvrir_apercu, "menu": self._fermer_apercu, "lag": self._signaler_lag, "maj": self._relancer}[quoi]()
        return True

    # ------------------------------------------------------------ affichage

    def report_callback_exception(self, *_):
        """Une erreur dans un clic ou un minuteur : tkinter ne la montrerait à personne."""
        self.surveillance.journal.erreur()

    def _relever(self):
        encore = True
        try:
            encore = self._traiter()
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
                    self._montrer_bulle("Retour en 5 GHz", f"Windows t'avait mis sur le Wi-Fi lent. Vigie t'a remis sur « {reste[0]} ».")
                elif genre == "disques":
                    self._disques_lus(reste[0])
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
                    self.etape.configure(text=reste[0])
                elif genre == "test":
                    self._finir_test(*reste)
                else:
                    self.bilan[reste[0].cause] += 1
                    self._ajouter_fiche(reste[1])
        except queue.Empty:
            pass
        if derniere:
            self._afficher_mesure(*derniere)
        if self.plateau.survole and not self.plateau.souris_dessus():
            self._fermer_apercu()
        self._suivre_droits()
        return True

    def _verdict(self, incident):
        """(état du schéma, icône, titre, détail, couleur, lieu de la panne)."""
        if self.surveillance.en_test.is_set():
            return "ok", ATTENTE, "Test en cours", "La connexion est chargée exprès, c'est normal si ça rame.", "doux", None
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
        self.plateau.actualiser(
            "panne" if incident else "ok",
            f"{titre}\nBox {bref(m.box)}, internet {bref(m.net)}\n{liaison}\n{trafic(m)} Mbit/s",
        )
        if self.apercu:
            self._montrer_mesure(self.apercu)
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
        if self.onglet == "direct":
            self.services.configure(text="\n".join(f"{nom if len(nom) <= 18 else nom[:17] + '…'} : {ms(v)}" for nom, v in list(m.services.items())[:3]))
        if self.onglet != "incidents":
            return
        details = ", ".join(f"{self.bilan[x]} {CAUSES[x]}" for x in CAUSES if self.bilan[x])
        details = details or ("premier incident en cours" if incident else "aucun incident")
        self.resume.configure(text=f"Ouvert depuis {duree(time.time() - self.depart)} : {details}")

    def _montrer_mesure(self, ou=None):
        """Verdict et temps de réponse, dans la fenêtre ou dans l'aperçu près de l'horloge."""
        if not self.derniere:
            return
        (etat, _, titre, detail, couleur, lieu), m, points, liaison, box = self.derniere
        if ou:
            ou.champ.dire(titre, detail, couleur)
        elif self.onglet == "direct":
            self.verdict.configure(text="")
            self.cadran.dire(titre, detail, couleur, m.net)
            self.cadran.dessiner()
            ou = self
        else:
            self.verdict.configure(text=titre, fg=self.c["texte" if couleur == "doux" else couleur])
            return
        ou.releves.montrer(releves(m, points, liaison, box, etat, lieu))

    def _ajouter_fiche(self, fiche):
        resume, explication, programme = diagnostic.expliquer(fiche)
        innocent = {CAUSES[LOCAL]: "Pas ta ligne internet", CAUSES[SERVICE]: "Pas ta connexion"}.get(fiche["cause"], "Pas ton PC")
        self._ajouter_ligne(fiche["début"], duree(fiche["durée (s)"]), resume, programme or "Aucun", explication, programme or innocent)

    def _ajouter_lag(self, fiche):
        self._ajouter_ligne(fiche["heure"], "Signalé", f"Lag : {fiche['cause']}", "–", fiche["explication"], "Signalé par toi")

    def _ajouter_ligne(self, heure, combien, resume, programme, explication, court):
        self.aucun.place_forget()
        quand = datetime.strptime(heure, "%Y-%m-%d %H:%M:%S")
        debut = quand.strftime("%d/%m %H:%M:%S")
        ligne = self.liste.insert("", 0, values=(debut, combien, resume, programme))
        self.fiches[ligne] = f"{debut[6:]} : {explication}"
        self.liste.selection_set(ligne)
        self.liste.see(ligne)
        self.derniers.appendleft((ligne, quand, resume if combien == "Signalé" else f"{resume}, {combien}", court))
        self._montrer_recents()

    def _montrer_recents(self):
        for (case, lignes), (ligne, quand, resume, court) in zip(self.recents, self.derniers):
            jour = "" if quand.date() == datetime.now().date() else quand.strftime("%d/%m ")
            for x, texte in zip(lignes, (jour + quand.strftime("%H:%M"), resume, court)):
                x.configure(text=texte)
            for x in (case, *lignes):
                x.configure(cursor="hand2")
                x.bind("<Button-1>", lambda _, ligne=ligne: self._ouvrir_incident(ligne))

    def _ouvrir_incident(self, ligne):
        self.choisir("incidents")
        self.liste.selection_set(ligne)
        self.liste.see(ligne)

    def _expliquer_choix(self, _):
        choix = self.liste.selection()
        self.explication.configure(text=self.fiches[choix[0]] if choix else "")

    def _diagnostiquer(self, relancer=True):
        if relancer:  # d'abord : une erreur ne doit pas arrêter les suivants
            self.after(60000, self._diagnostiquer)
        historique = diagnostic.charger(self.dossier)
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
            if rang:
                tk.Frame(self.cartes.contenu, bg=c["trait"], height=1).pack(fill="x")
            carte = tk.Frame(self.cartes.contenu, bg=c["fond"])
            carte.pack(fill="x")
            tk.Label(carte, text=symbole, font=icone(15), fg=c[couleur], bg=c["fond"], bd=0).pack(side="left", anchor="n", padx=(0, px(16)), pady=px(15))
            corps = tk.Frame(carte, bg=c["fond"])
            corps.pack(fill="x", pady=px(12))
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
                self.cartes.suivre(ligne, px(50))
        n = sum(x.gravite in (diagnostic.PROBLEME, diagnostic.CONSEIL) for x in self.constats)
        self.onglets["diagnostic"][0].configure(text=f"Diagnostic ({n})" if n else "Diagnostic")


def main():
    if "--mesures-admin" in sys.argv:  # lancé par droits.Droits, avec l'accord de Windows
        from droits import servir

        servir(*sys.argv[sys.argv.index("--mesures-admin") + 1 :])
        return
    if "--corriger" in sys.argv:  # lancé par corrections.en_administrateur(), avec l'accord de Windows
        from corrections import servir

        sys.exit(servir(sys.argv[sys.argv.index("--corriger") + 1 :]))
    if "--autoriser" in sys.argv:  # lancé par acces.autoriser(), avec l'accord de Windows
        sys.exit(acces.main(sys.argv[-2:]))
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
            messagebox.showinfo(NOM, "La surveillance est déjà ouverte.")
        sys.exit()
    demarrage.reprendre_ancien_nom()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(demarrage.IDENTITE))
    suite = os.environ.pop(maj.SUITE, "")  # après une mise à jour
    devant = ctypes.wintypes.HWND(ctypes.windll.user32.GetForegroundWindow())
    fenetre = Fenetre()
    if "--reduit" in sys.argv:
        fenetre.cacher()
    elif suite:
        fenetre.reprendre(suite)
        if suite.endswith("|0"):  # rendre le clavier au programme qui l'avait
            fenetre.update()
            ctypes.windll.user32.SetForegroundWindow(devant)
    else:
        fenetre._proposer_acces()
    fenetre.mainloop()


if __name__ == "__main__":
    main()
