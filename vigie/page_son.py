"""Écran Son : un réglage pour le casque, un pour le micro, et les deux volumes d'un partage (page_partage.py). À écouter, à garder, à partager ; Equalizer APO le fait passer dans tout ce que joue le PC.

Tant que cet écran est ouvert, ce qui se règle est ce qui s'entend. En le quittant, le casque retrouve le réglage du moment : celui des jeux, ou celui du reste du temps.
"""

import ctypes
import threading
import tkinter as tk

import apo
import droits
import egaliseur
import maj
import son
from dessin import COULEURS, FOND, Bouton, Champ, Coche, Flot, Interrupteur, LeLien, Saisie, icone, lier, melange, police
from mouvement import LENT, animer, arreter, en_route, fondre
from egaliseur import A_MOI, BANDES, CASQUE, LES_TIENS, MICRO, MOINS, PAS, PLAT, PLEIN, PLUS, PRESETS, Refus, dire, frequence
from lisse import Planche

ZONES = (("explosions, moteurs", 0, 3), ("voix", 3, 6), ("pas", 6, 8), ("détails", 8, 10))  # ce qu'on entend sous chaque groupe de curseurs
ENVOYER_MS, SUIVRE_MS = 120, 150  # après le dernier geste ; entre deux regards sur ce qui se passe à part
ABSENT, A_POSER, ARRETE, EN_MARCHE = "absent", "à poser", "arrêté", "en marche"  # le moteur
TELECHARGE, INSTALLE = "télécharge", "installe"
JETER = "Supprimer ce réglage"
MUET = "\ue74f"  # un haut-parleur barré
PARTAGE = "partage"  # le troisième bouton du haut
APPAREIL = {CASQUE: ("ce casque", "Périphériques de lecture"), MICRO: ("ce micro", "Périphériques de capture")}  # où les cocher : sa fenêtre suit la langue de Windows
RATE_MICRO = "Vigie n'arrive pas à ouvrir ton micro. Est-il branché ? Windows le bloque peut-être : Paramètres, Confidentialité et sécurité, Microphone."


class Curseurs(tk.Canvas):
    """Dix curseurs, du grave à l'aigu, et la courbe qu'ils dessinent ensemble. Au clavier : les flèches."""

    glisse = "etirer"

    COURSE, ROND = 150, 7.5

    def __init__(self, parent, px, change):
        super().__init__(parent, bg=FOND, highlightthickness=0, width=1, height=px(self.COURSE + 60), takefocus=True)
        self.px, self.change = px, change
        self.gains, self.vise, self.tenu, self.choisi = list(PLAT), None, None, 4
        self.vus = list(PLAT)  # où en sont les curseurs quand un preset les fait bouger
        self.photo = self.prevu = None
        self.dits = {}  # les valeurs déjà écrites
        doux = COULEURS["doux"]
        self.create_image(0, px(20), anchor="nw", tags="image")
        for i, f in enumerate(BANDES):
            self.create_text(0, px(20), anchor="s", font=police(9), tags=f"v{i}")
            self.create_text(0, px(self.COURSE + 23), anchor="n", text=frequence(f), font=police(9), fill=doux, tags=f"f{i}")
        for nom, *_ in ZONES:
            self.create_text(0, px(self.COURSE + 41), anchor="n", text=nom, font=police(9), fill=doux, tags=("zone", nom))
        self.bind("<Configure>", lambda _: self._placer())
        self.bind("<Button-1>", self._prendre)
        self.bind("<B1-Motion>", self._tirer)
        self.bind("<ButtonRelease-1>", lambda _: self._lacher())
        self.bind("<Double-Button-1>", lambda e: self._changer(self._colonne(e.x), 0))
        self.bind("<Motion>", lambda e: self._viser(self._colonne(e.x)))
        self.bind("<Leave>", lambda _: self._viser(None))
        for touche, pas in (("<Left>", -1), ("<Right>", 1)):
            self.bind(touche, lambda _, pas=pas: self._choisir(pas))
        for touche, pas in (("<Up>", PAS), ("<Down>", -PAS), ("<Prior>", 3), ("<Next>", -3)):
            self.bind(touche, lambda _, pas=pas: self._changer(self.choisi, self.gains[self.choisi] + pas))
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.bind(evenement, lambda _: self._redessiner())

    def liberer(self):
        """Rend la mémoire de l'image quand l'écran ne se voit plus."""
        self.itemconfigure("image", image="")
        self.photo = None

    def montrer(self, gains, zones):
        self.itemconfigure("zone", state="normal" if zones else "hidden")
        if list(gains) != self.gains or not self.photo:
            self.gains = list(gains)
            if self.photo:
                animer(self, "vus", self.gains, self._peindre, LENT)
            else:
                self.vus = self.gains
                self._redessiner()

    def repeindre(self):
        if self.photo:
            self._peindre()

    @property
    def _large(self):
        return self.winfo_width() / len(BANDES)

    def _colonne(self, x):
        return max(0, min(len(BANDES) - 1, int(x // max(1, self._large))))

    def _y(self, gain):
        """Dans l'image, dont la hauteur est la course."""
        rond = self.px(self.ROND + 2)
        return rond + (PLEIN - gain) / (2 * PLEIN) * (self.px(self.COURSE) - 2 * rond)

    def _prendre(self, e):
        self.focus_set()
        i = self._colonne(e.x)
        ici = self._y(self.gains[i])
        y = e.y - self.px(20)
        self.tenu = i, y - ici if abs(y - ici) <= self.px(self.ROND + 2) else 0  # attrapé par son rond, il ne saute pas sous la souris
        self.choisi = i
        self._tirer(e)

    def _tirer(self, e):
        if self.tenu:
            i, ecart = self.tenu
            rond = self.px(self.ROND + 2)
            self._changer(i, PLEIN - (e.y - self.px(20) - ecart - rond) / (self.px(self.COURSE) - 2 * rond) * 2 * PLEIN)

    def _lacher(self):
        self.tenu = None
        self._redessiner()

    def _choisir(self, pas):
        self.choisi = (self.choisi + pas) % len(BANDES)
        self._redessiner()

    def _viser(self, i):
        if i != self.vise and not self.tenu:
            self.vise = i
            self._redessiner()

    def _changer(self, i, gain):
        gain = max(-PLEIN, min(PLEIN, round(gain / PAS) * PAS))
        if gain != self.gains[i]:
            arreter(self, "vus")
            self.gains = [*self.gains[:i], gain, *self.gains[i + 1 :]]
            self.vus = self.gains
            self._redessiner()
            self.change(tuple(self.gains))

    def _placer(self):
        for i in range(len(BANDES)):
            for nom in "vf":
                self.coords(f"{nom}{i}", (i + 0.5) * self._large, self.coords(f"{nom}{i}")[1])
        for nom, debut, fin in ZONES:
            self.coords(nom, (debut + fin) / 2 * self._large, self.coords(nom)[1])
        self._redessiner()

    def _redessiner(self):
        if not self.prevu:
            self.prevu = self.after_idle(self._peindre)

    def _peindre(self):
        self.prevu = None
        l, h, c, px = self.winfo_width(), self.px(self.COURSE), COULEURS, self.px
        if l < 100:
            return
        plan, milieu, pas = Planche(l, h, FOND), self._y(0), self._large
        plan.traits([(0, milieu, l, milieu, c["trait"], 1)], 1)
        suite = egaliseur.filtres(self.vus)
        points, finesse = [], 6 if en_route(self, "vus") else 12  # points par octave : moins pendant que ça bouge
        for k in range(10 * finesse + 1):
            octave = k / finesse - 0.5  # de la moitié du premier curseur à la moitié du dernier
            gain = egaliseur.reponse(suite, min(21000, 31.25 * 2**octave))
            points.append(((octave + 0.5) * pas, self._y(max(-PLEIN, min(PLEIN, gain)))))
        plan.courbe(points, c["accent"], px(2) * 0.8, melange(FOND, c["accent"], 0.14), milieu)
        ici = self.tenu[0] if self.tenu else self.vise
        plan.traits([((i + 0.5) * pas, px(3), (i + 0.5) * pas, h - px(3), melange(c["trait"], c["texte"], 0.25 if i == ici else 0.06), 1) for i in range(len(BANDES))], px(3))
        clavier = self.choisi if self.focus_get() is self else None
        for i, (gain, vu) in enumerate(zip(self.gains, self.vus)):
            x, y = (i + 0.5) * pas, self._y(vu)
            if i == clavier:
                plan.disque(x, y, px(self.ROND + 2), c["accent"])
            plan.disque(x, y, px(self.ROND + (1 if i == ici and i != clavier else 0)), c["texte"])
            dit = dire(gain), c["texte" if gain or i == ici else "doux"]
            if self.dits.get(i) != dit:
                self.dits[i] = dit
                self.itemconfigure(f"v{i}", text=dit[0], fill=dit[1])
        self.photo = plan.vers(self.photo)
        self.itemconfigure("image", image=self.photo)


class Rangees(tk.Frame):
    """Les presets, rangés par usage : le nom de l'usage à gauche, ses boutons à droite."""

    def __init__(self, parent, app, agir):
        super().__init__(parent, bg=FOND)
        self.app, self.agir, self.lignes = app, agir, []
        self.columnconfigure(0, minsize=app.px(84))
        self.columnconfigure(1, weight=1)

    def montrer(self, rangees):
        """`rangees` : [(usage, [(nom, choisi)])]."""
        px = self.app.px
        while len(self.lignes) > len(rangees):
            for x in self.lignes.pop():
                x.destroy()
        while len(self.lignes) < len(rangees):
            i = len(self.lignes)
            usage, flot = self.app.texte(self, "", 10, couleur="doux"), Flot(self, px, self.agir)
            usage.grid(row=i, column=0, sticky="nw", pady=(px(5), 0))
            flot.grid(row=i, column=1, sticky="ew", pady=(0, px(8)))
            self.lignes.append((usage, flot))
        for (usage, flot), (nom, choix) in zip(self.lignes, rangees):
            usage.configure(text=nom)
            flot.montrer([(lier(x), choisi, x) for x, choisi in choix])


class Glissiere(tk.Canvas):
    """Un volume, couché : celui du micro en décibels, ou de `bas` à `haut`."""

    glisse = "etirer"

    def __init__(self, parent, px, change, bas=MOINS, haut=PLUS, longueur=200, pas=1):
        super().__init__(parent, bg=FOND, highlightthickness=0, width=px(longueur + 20), height=px(24), takefocus=True, cursor="hand2")
        self.px, self.change, self.valeur, self.vue, self.photo = px, change, 0, 0, None  # `vue` : où en est son rond
        self.bas, self.haut, self.longueur = bas, haut, longueur
        self.create_image(0, 0, anchor="nw", tags="image")
        for evenement in ("<Button-1>", "<B1-Motion>"):
            self.bind(evenement, lambda e: (self.focus_set(), self._changer(bas + (e.x - px(10)) / px(longueur) * (haut - bas))))
        for touche, pas in (("<Left>", -pas), ("<Down>", -pas), ("<Right>", pas), ("<Up>", pas)):
            self.bind(touche, lambda _, pas=pas: self._changer(self.valeur + pas))
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.bind(evenement, lambda _: self.after_idle(self.repeindre))
        self.repeindre()

    def montrer(self, valeur):
        self.valeur = valeur
        animer(self, "vue", valeur, self.repeindre)

    def _changer(self, valeur):
        valeur = max(self.bas, min(self.haut, round(valeur)))
        if valeur != self.valeur:  # à la main : il suit la souris, sans retard
            arreter(self, "vue")
            self.valeur = self.vue = valeur
            self.repeindre()
            self.change(valeur)

    def repeindre(self):
        px, c = self.px, COULEURS
        plan, y = Planche(px(self.longueur + 20), px(24), FOND), px(12)
        zero, x = (px(10) + px(self.longueur) * (v - self.bas) / (self.haut - self.bas) for v in (0, self.vue))
        plan.traits([(px(10), y, px(self.longueur + 10), y, melange(c["trait"], c["texte"], 0.06), 1), (zero, y, x, y, c["accent"], 1)], px(3))
        if self.focus_get() is self:
            plan.disque(x, y, px(9.5), c["accent"])
        plan.disque(x, y, px(7.5), c["texte"])
        self.photo = plan.vers(self.photo)
        self.itemconfigure("image", image=self.photo)


class Moteur(tk.Frame):
    """Le bas de l'écran : ce qui manque pour que les réglages s'entendent dans les jeux."""

    def __init__(self, page):
        px, app = page.px, page.app
        super().__init__(page, bg=FOND)
        self.page, self.chiffres, self.poses = page, False, None
        tk.Frame(self, bg=COULEURS["trait"], height=1).pack(fill="x")
        rangee = tk.Frame(self, bg=FOND)
        rangee.pack(fill="x", pady=(px(14), 0))
        self.bouton = Bouton(rangee, px, "", page.agir_sur_le_moteur, principal=True)
        self.lien = LeLien(rangee, px, "", self._cliquer, "doux")
        self.titre = app.texte(rangee, "", 10, True)
        self.titre.pack(side="left", fill="x", expand=True)
        self.detail = app.texte(self, "", 9, couleur="doux")
        self.detail.pack(fill="x", pady=(px(4), px(16)))
        for x in (self.titre, self.detail):
            x.bind("<Configure>", lambda e: e.widget.configure(wraplength=e.width))

    def _cliquer(self):
        if self.page.etat == EN_MARCHE:
            self.page.couper()
        else:
            self.chiffres = not self.chiffres
            self.montrer()

    def montrer(self):
        page, px = self.page, self.page.px
        titre, detail, bouton, lien = self._dire()
        self.titre.configure(text=lier(titre))
        self.detail.configure(text=lier(detail))
        if self.poses == (bouton, lien, page.travail):  # pendant qu'un curseur bouge, ne pas les faire clignoter
            return
        self.poses = bouton, lien, page.travail
        for x in (self.bouton, self.lien):
            x.pack_forget()
        if bouton:
            self.bouton.activer(not page.travail, bouton)
            self.bouton.pack(side="right", padx=(px(12), 0), before=self.titre)
        if lien:
            self.lien.configure(text=lien)
            self.lien.pack(side="right", padx=(px(12), 0), before=self.titre)

    def _dire(self):
        """(titre, détail, bouton, lien)."""
        page, (ce, ou) = self.page, APPAREIL[self.page.ecran]
        nom = page.appareil.nom if page.appareil else ce
        if page.travail == TELECHARGE:
            return "Téléchargement d'Equalizer APO…", f"{page.avance} %. Ensuite, Windows te demandera ton accord.", "Un instant…", ""
        if page.travail == INSTALLE:
            debut, fin = ("Clique sur Next, I Agree, Next, puis Install. Dans la liste, coche", "Ensuite, OK à chaque fenêtre, puis Finish.") if page.etat == ABSENT else ("Coche", "Ensuite, OK à chaque fenêtre.")
            a_cocher = [f"« {a.nom} » sous « {APPAREIL[e][1]} »" for e in page.presents if (a := page._branche(e)) and (e == page.ecran or page.etat == ABSENT)]
            return "À toi de jouer, dans la fenêtre d'Equalizer APO", f"{debut} {', et '.join(a_cocher)}. {fin} Le son du PC se coupe pendant son test : c'est normal.", "En attente…", ""
        if page.etat == EN_MARCHE:
            if page.ecran == MICRO:
                return "C'est en marche : les autres t'entendent avec ce réglage", "Dans tes jeux et tes applis, même quand Vigie est fermée.", "", "Désactiver"
            baisse = round(egaliseur.marge(egaliseur.filtres(page.correction, page.reglage.gains)))
            volume = f"Le son est baissé de {baisse} dB pour ne jamais grésiller : monte le volume de ton casque. " if baisse > 1 else ""
            return "C'est en marche : ce que tu règles ici s'entend tout de suite", volume + "Si le logiciel de ton casque a aussi un égaliseur, laisse-le à plat.", "", "Désactiver"
        if self.chiffres:
            gains = " · ".join(f"{frequence(f)} : {dire(g)}" for f, g in zip(BANDES, page.reglage.gains))
            quoi = "ton casque" if page.ecran == CASQUE else "ton micro"
            return f"À recopier dans le logiciel de {quoi} (G HUB, Synapse, iCUE…)", gains, *self._proposer(), "Masquer"
        return *{
            ABSENT: ("Pour l'entendre dans tes jeux, il faut un moteur audio gratuit : Equalizer APO", page.rate or "Vigie le télécharge (12 Mo) et vérifie que c'est le bon fichier. Il n'est pas signé : Windows acceptera alors ce genre de module, jusqu'à ce que tu le désinstalles. On ne connaît personne banni d'un jeu à cause de lui, mais aucun anti-triche ne l'a promis."),
            A_POSER: (f"Equalizer APO n'est pas encore activé sur {ce}", page.rate or f"Dans sa fenêtre, coche « {nom} » sous « {ou} », puis clique sur OK."),
            ARRETE: ("Equalizer APO est prêt", page.rate or "Il ne suit pas encore ces réglages. Ses réglages d'avant sont gardés de côté, et reviennent si tu désactives ceux de Vigie. Pour l'enlever du PC : Paramètres de Windows, Applications."),
        }[page.etat], *self._proposer(), "Sans l'installer" if page.etat == ABSENT else ""

    def _proposer(self):
        return ({ABSENT: "Réessayer" if self.page.rate else "L'installer", A_POSER: "L'activer", ARRETE: "Utiliser ces réglages"}[self.page.etat],)


class PageSon(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=FOND)
        self.app, self.px = app, app.px
        px = app.px
        self.choix = egaliseur.Choix(app.dossier)
        self.ecran, self.en_jeu, self.visible = CASQUE, False, False
        self.partage = None  # la page des deux volumes, à la place de tout le reste ; `en_partage` : c'est elle qu'on voit
        self.en_partage = False
        self.brouillons = {CASQUE: None, MICRO: None}  # « Mon réglage » : jamais perdu en allant écouter un preset
        self.depart = {CASQUE: "", MICRO: ""}  # le réglage dont « Mon réglage » est parti
        self.presents, self.connus = {CASQUE: [], MICRO: []}, {}
        self.correction = PLAT
        self.etat, self.travail, self.avance, self.rate = ABSENT, "", 0, ""  # le moteur
        self.ecoute = self.envoi = None

        self.champ = Champ(self, px, "Son")
        self.champ.pack(fill="x")
        rangee = tk.Frame(self.champ.cote, bg=FOND)
        rangee.pack(anchor="e")
        self.interrupteur = Interrupteur(rangee, px, self._basculer, self.choix.actif)
        self.interrupteur.pack(side="right", padx=(px(18), 0))
        self.onglets = tk.Frame(rangee, bg=FOND)
        self.onglets.pack(side="left")
        self.ecrans = {}
        for ecran, nom in ((CASQUE, "Casque"), (MICRO, "Micro"), (PARTAGE, "Partage Discord")):
            self.ecrans[ecran] = Bouton(self.onglets, px, nom, lambda ecran=ecran: self.aller(ecran), hauteur=30)
            self.ecrans[ecran].pack(side="left", padx=(px(6), 0))
        self.autre = LeLien(self.champ.cote, px, "", self._montrer_appareils, "doux")
        self.moteur = Moteur(self)
        self.moteur.pack(side="bottom", fill="x", padx=px(28))
        self.zone = app.defilant(self)
        self.zone.pack(fill="both", expand=True, padx=px(28))
        z = self.zone.contenu

        self.haut = tk.Frame(z, bg=FOND)  # ce qui ne se montre qu'au besoin, au-dessus des presets
        self.haut.pack(fill="x")
        self.appareils = Flot(self.haut, px, self._choisir_appareil)
        self.quand = tk.Frame(self.haut, bg=FOND)
        app.texte(self.quand, "Tu règles le son", 10, couleur="doux").pack(side="left", padx=(0, px(10)))
        self.moments = Flot(self.quand, px, self._choisir_moment)
        self.moments.pack(side="left", fill="x", expand=True)
        self.presets = Rangees(z, app, self.choisir)
        self.presets.pack(fill="x")
        self.curseurs = Curseurs(z, px, self._regler)
        self.curseurs.pack(fill="x", pady=(px(10), 0))

        self.options = tk.Frame(z, bg=FOND)
        self.options.pack(fill="x", pady=(px(10), 0))
        self.du_casque, self.du_micro = tk.Frame(self.options, bg=FOND), tk.Frame(self.options, bg=FOND)
        ligne = tk.Frame(self.du_casque, bg=FOND)
        ligne.pack(fill="x")
        self.defauts = Coche(ligne, px, self._corriger)
        self.defauts.pack(side="left")
        self.modele = LeLien(ligne, px, "", self._montrer_modeles, "doux")
        self.modele.pack(side="left", padx=(px(10), 0))
        self.modeles = tk.Frame(self.du_casque, bg=FOND)
        self.cherche = Saisie(self.modeles, px, "Le nom de ton casque, par exemple : Cloud II", self._chercher)
        self.cherche.pack(fill="x", pady=(px(6), px(8)))
        self.trouves = Flot(self.modeles, px, self._choisir_modele)
        self.trouves.pack(fill="x", pady=(0, px(6)))
        self.auto = Coche(self.du_casque, px, self._basculer_auto)
        self.auto.pack(anchor="w", pady=(px(3), 0))
        ligne = tk.Frame(self.du_micro, bg=FOND)
        ligne.pack(fill="x")
        app.texte(ligne, "Volume du micro", 10).pack(side="left")
        self.volume = Glissiere(ligne, px, lambda v: self._ajuster(volume=v))
        self.volume.pack(side="left", padx=(px(10), px(6)))
        self.volume_dit = app.texte(ligne, "", 10, couleur="doux")
        self.volume_dit.pack(side="left")
        self.coupe = Coche(self.du_micro, px, lambda: self._ajuster(coupe=0 if self.reglage.coupe else 80))
        self.coupe.pack(anchor="w", pady=(px(3), 0))

        ligne = tk.Frame(z, bg=FOND)
        ligne.pack(fill="x", pady=(px(12), 0))
        self.entendre = Bouton(ligne, px, "", self._entendre, hauteur=30)
        self.entendre.pack(side="left")
        self.garder = LeLien(ligne, px, "Garder ce réglage", self._demander_nom, "doux")
        self.garder.pack(side="left", padx=(px(14), 0))
        self.jeter = LeLien(ligne, px, JETER, self._supprimer, "doux")
        self.nom = tk.Frame(z, bg=FOND)
        self.nouveau = Saisie(self.nom, px, "Son nom, par exemple : Valo du soir", valider=self._garder)
        self.nouveau.pack(side="left", fill="x", expand=True)
        Bouton(self.nom, px, "Garder", self._garder).pack(side="left", padx=(px(8), 0))
        self.note = app.texte(z, "", 9, couleur="doux")
        self.note.pack(fill="x", pady=(px(6), 0))
        self.zone.suivre(self.note, 0)

        app.grand(z, "Partager ce réglage", 13).pack(fill="x", pady=(px(12), px(8)))
        grille = tk.Frame(z, bg=FOND)
        grille.pack(fill="x")
        grille.columnconfigure(0, weight=1)
        self.code = Saisie(grille, px, lecture=True)
        self.recu = Saisie(grille, px, "Colle ici le code d'un pote", self._effacer_le_mot, self._ajouter)
        for rang, (saisie, texte, action) in enumerate(((self.code, "Copier mon code", self._copier), (self.recu, "Ajouter", self._ajouter))):
            saisie.grid(row=rang, column=0, sticky="ew", pady=(0, px(8)))
            Bouton(grille, px, texte, action, largeur=px(150)).grid(row=rang, column=1, sticky="e", padx=(px(8), 0), pady=(0, px(8)))
        self.mot = app.texte(z, "", 9, couleur="doux")
        self.mot.pack(fill="x", pady=(0, px(10)))
        self.zone.suivre(self.mot, 0)

        self.vide = tk.Frame(self, bg=FOND)  # à la place de tout, une fois éteint
        milieu = tk.Frame(self.vide, bg=FOND)
        milieu.place(relx=0.5, rely=0.42, anchor="center")
        tk.Label(milieu, text=MUET, font=icone(40), fg=COULEURS["doux"], bg=FOND, bd=0).pack()
        app.grand(milieu, "Cette fonctionnalité est désactivée", 15).pack(pady=(px(18), px(4)))
        app.texte(milieu, "Ton casque et ton micro ont leur son normal. Tes réglages sont gardés.", 10, couleur="doux").pack()
        Bouton(milieu, px, "Activer", self._basculer, principal=True, largeur=px(130)).pack(pady=(px(20), 0))
        self.erreur = app.texte(self, "", 9, couleur="alerte")
        if not self.choix.actif:
            self._ranger()

    # ------------------------------------------------------------ tout éteindre

    def _basculer(self):
        """Éteint, plus rien de cet écran n'agit sur le son. Rallumé, tout reprend comme avant."""
        if self.travail:  # Equalizer APO est en train de s'installer
            return
        try:
            if self.choix.actif:
                self._eteindre()
            else:
                self._rallumer()
        except OSError:
            self.erreur.configure(text="Vigie n'a pas pu changer le son du PC. Un antivirus la bloque peut-être : réessaie dans un instant.")
            self.erreur.pack(fill="x", padx=self.px(28), after=self.champ)
            return
        self.erreur.pack_forget()
        self.app.menu.eteindre("son", not self.choix.actif)
        self.interrupteur.montrer(self.choix.actif, lambda: fondre(self, self._ranger))

    def _eteindre(self):
        self._arreter_l_ecoute()
        if self.partage:
            self.partage.liberer()  # garde un volume qui vient de bouger
        self.choix.suivait = bool(apo.dossier() and apo.en_marche(apo.dossier()))
        apo.rendre()
        self.choix.actif = False
        self.choix.garder()
        if self.app.partage:
            self.app.partage.couper()

    def _rallumer(self):
        if self.choix.suivait and apo.dossier():
            apo.prendre(apo.dossier())
        self.choix.actif = True
        self.choix.garder()
        if self.choix.partage and self.choix.partage[0]:
            self.app.ouvrir_partage().activer(*self.choix.partage[1:])

    def _ranger(self):
        """Montre les réglages, ou l'écran vide."""
        if self.choix.actif:
            if self.en_partage:  # éteint puis rallumé d'un double-clic
                self._quitter_le_partage()
            self.vide.pack_forget()
            self.onglets.pack(side="left")
            self._poser_les_reglages()
            self.montrer()
            self._envoyer()
            return
        if self.en_partage:
            self._quitter_le_partage()
        for x in (self.moteur, self.zone, self.autre, self.onglets):
            x.pack_forget()
        self.champ.dire("", "", "doux")
        self.vide.pack(fill="both", expand=True)

    def _poser_les_reglages(self):
        self.moteur.pack(side="bottom", fill="x", padx=self.px(28))
        self.zone.pack(fill="both", expand=True, padx=self.px(28))

    def _quitter_le_partage(self):
        self.en_partage = False
        self.partage.liberer()
        self.partage.pack_forget()

    # ------------------------------------------------------------ ce qui se montre

    def _branche(self, ecran):
        """Celui que l'utilisateur a choisi, sinon celui dont Windows se sert ; None : rien de branché."""
        presents, voulu = self.presents[ecran], self.choix.appareils.get(ecran)
        return next((a for a in presents if a.guid == voulu), presents[0] if presents else None)

    @property
    def appareil(self):
        return self._branche(self.ecran)

    @property
    def reglage(self):
        return self.choix.du_casque(self.en_jeu) if self.ecran == CASQUE else self.choix.micro

    @property
    def occupee(self):
        """Vigie ne doit pas se relancer pour une mise à jour pendant ce temps."""
        return bool(self.travail or self.ecoute)

    def montrer(self):
        self.liberer()  # rouverte sans avoir été cachée : repartir du réglage du moment
        self.visible = True
        self.en_jeu = bool(self.app.surveillance.en_jeu)
        if not self.choix.actif:
            return
        self.presents = {ecran: son.appareils(ecran) for ecran in (CASQUE, MICRO)}
        self.connus = egaliseur.casques()
        if self.en_partage:
            self.partage.montrer()
        self._reconnaitre()
        self.dire("")
        self._montrer_le_mot("")
        self._regarder_le_moteur()
        self._tout_montrer()

    def liberer(self):
        """L'écran ne se voit plus : plus rien ne joue, et le casque retrouve le réglage du moment."""
        if not self.visible:
            return
        self.visible, self.rate = False, ""
        if self.partage:
            self.partage.liberer()
        self._arreter_l_ecoute()
        self.curseurs.liberer()
        en_jeu, self.en_jeu = self.en_jeu, bool(self.app.surveillance.en_jeu)
        if self.envoi or en_jeu != self.en_jeu:
            self._envoyer()
        self.connus = {}

    partir = liberer

    def jeu_change(self, en_jeu):
        """Un jeu commence ou finit pendant que l'écran est ouvert."""
        if self.visible and self.choix.auto and en_jeu != self.en_jeu:
            self.en_jeu = en_jeu
            self._tout_montrer()

    def aller(self, ecran):
        if ecran != (PARTAGE if self.en_partage else self.ecran):
            fondre(self, lambda: self._aller(ecran))

    def _aller(self, ecran):
        if ecran == PARTAGE:
            self._montrer_le_partage()
            return
        if self.en_partage:
            self._quitter_le_partage()
            self._poser_les_reglages()
            self._tout_montrer()
        if ecran != self.ecran:
            self._arreter_l_ecoute()
            self.ecran = ecran
            self.dire("")
            self._montrer_le_mot("")
            self._replier()
            self.zone.toile.yview_moveto(0)
            self._regarder_le_moteur()
            self._tout_montrer()

    def _montrer_le_partage(self):
        if self.en_partage:
            return
        self._arreter_l_ecoute()
        if not self.partage:
            from page_partage import PagePartage

            self.partage = PagePartage(self)
        self.en_partage = True
        for x in (self.moteur, self.zone, self.autre):
            x.pack_forget()
        self.partage.pack(fill="both", expand=True)
        self._colorer_les_ecrans()
        self.partage.montrer()

    def partage_change(self):
        if self.en_partage and self.visible:
            self.partage.dire_l_etat()

    def _colorer_les_ecrans(self):
        ici = PARTAGE if self.en_partage else self.ecran
        for ecran, bouton in self.ecrans.items():
            if bouton.principal != (ecran == ici):
                bouton.principal = ecran == ici
                bouton._suivre()

    def _replier(self):
        for x in (self.appareils, self.modeles, self.nom):
            x.pack_forget()

    def _tout_montrer(self):
        if self.en_partage or not self.choix.actif:
            return
        px, r, a, micro = self.px, self.reglage, self.appareil, self.ecran == MICRO
        rien = "Aucun micro branché" if micro else "Aucun casque branché"
        self.champ.dire("Ton micro" if micro else "Ton casque", f"{a.nom} · {lier(r.nom)}" if a else rien, "doux")
        self._colorer_les_ecrans()
        if len(self.presents[self.ecran]) > 1:
            self.autre.configure(text="Ce n'est pas le bon micro ?" if micro else "Ce n'est pas le bon casque ?")
            self.autre.pack(anchor="e", pady=(px(8), 0))
        else:
            self.autre.pack_forget()
        if not micro and self.choix.auto:
            self.moments.montrer([("en jeu", self.en_jeu, True), ("le reste du temps", not self.en_jeu, False)])
            self.quand.pack(fill="x", pady=(0, px(12)))
        else:
            self.quand.pack_forget()
        self._serrer()
        if r.nom == A_MOI:
            self.brouillons[self.ecran] = r
        siens = [*self.choix.miens[self.ecran], *filter(None, [self.brouillons[self.ecran]])]
        rangees = [*PRESETS[self.ecran].items(), *([(LES_TIENS, siens)] if siens else [])]
        self.presets.montrer([(usage, [(x.nom, x.nom == r.nom) for x in rangee]) for usage, rangee in rangees])
        self.curseurs.montrer(r.gains, not micro)
        self._montrer_options()
        self.code.mettre(egaliseur.coder(self.ecran, r))
        self.jeter.configure(text=JETER)
        if any(x.nom == r.nom for x in siens):
            self.jeter.pack(side="left", padx=(px(14), 0))
        else:
            self.jeter.pack_forget()
        self._montrer_l_ecoute()
        self.moteur.montrer()

    def _montrer_options(self):
        micro, r = self.ecran == MICRO, self.reglage
        for cadre, ici in ((self.du_casque, not micro), (self.du_micro, micro)):
            if ici:
                cadre.pack(fill="x")
            else:
                cadre.pack_forget()
        if micro:
            self.volume.montrer(r.volume)
            self.volume_dit.configure(text=f"{dire(r.volume)} dB")
            self.coupe.montrer(bool(r.coupe), "Couper les bruits graves (ventilateur, coups sur le bureau)")
            return
        modele = self.choix.modele
        self.defauts.montrer(bool(modele and self.choix.corriger), "Corriger d'abord les défauts du casque, mesurés en labo")
        self.modele.configure(text=modele or "Dis-moi lequel c'est")
        self.auto.montrer(self.choix.auto, lier(f"Changer tout seul : « {self.choix.jeu.nom} » en jeu, « {self.choix.reste.nom} » le reste du temps" if self.choix.auto else "Changer tout seul quand un jeu se lance"))

    def dire(self, phrase, couleur="doux"):
        self.note.configure(text=lier(phrase), fg=COULEURS[couleur])

    def _montrer_le_mot(self, phrase, couleur="ok"):
        self.mot.configure(text=lier(phrase), fg=COULEURS[couleur])

    def _effacer_le_mot(self):
        self._montrer_le_mot("")

    # ------------------------------------------------------------ choisir et régler

    def _mettre(self, r, message=""):
        """Ce réglage devient celui du casque ou du micro."""
        if self.ecran == MICRO:
            self.choix.micro = r
        elif self.choix.auto and self.en_jeu:
            self.choix.jeu = r
        else:
            self.choix.reste = r
        self.dire(message)
        self._tout_montrer()
        self._faire_entendre()
        self._envoyer_bientot()

    def choisir(self, nom):
        r = self.brouillons[self.ecran] if nom == A_MOI else self.choix.trouver(self.ecran, nom)
        self.nom.pack_forget()
        self._mettre(r)

    def _regler(self, gains):
        self._ajuster(gains=gains)

    def _ajuster(self, **change):
        """Un curseur a bougé : ce n'est plus tout à fait le même réglage."""
        r = self.reglage
        if r.nom != A_MOI:
            self.depart[self.ecran] = r.nom
        self._mettre(r._replace(nom=A_MOI, **change))

    def _choisir_moment(self, en_jeu):
        self.en_jeu = en_jeu
        self.nom.pack_forget()
        self._mettre(self.reglage)

    def _basculer_auto(self):
        if self.choix.auto:
            self.choix.reste = self.reglage  # ce qui s'entend reste ce qui s'entend
        self.choix.auto = not self.choix.auto
        self.en_jeu = False
        self._mettre(self.reglage)

    def _montrer_appareils(self):
        if self.appareils.winfo_manager():
            self.appareils.pack_forget()
            self._serrer()
            return
        ici = self.appareil
        self.appareils.montrer([(a.nom, a == ici, a.guid) for a in self.presents[self.ecran]])
        self.appareils.pack(fill="x", pady=(0, self.px(12)), before=self.quand if self.quand.winfo_manager() else None)
        self.zone.toile.yview_moveto(0)

    def _serrer(self):
        """Vidé, un cadre garde sinon sa dernière hauteur."""
        if not self.haut.pack_slaves():
            self.haut.configure(height=1)

    def _choisir_appareil(self, guid):
        autre = guid != self.appareil.guid
        self.choix.appareils[self.ecran] = guid
        self._montrer_appareils()
        if autre and self.ecran == CASQUE:
            self.choix.modele = None
            self._reconnaitre()
        self._regarder_le_moteur()
        self._mettre(self.reglage)

    # ------------------------------------------------------------ défauts du casque

    def _reconnaitre(self):
        """Une fois par casque ; ensuite, c'est l'utilisateur qui sait."""
        casque = self._branche(CASQUE)
        if self.choix.modele is None and casque:
            self.choix.modele = egaliseur.reconnaitre(casque.nom, self.connus)
        self.correction = self.choix.correction(self.connus)

    def _corriger(self):
        if not self.choix.modele:
            self._montrer_modeles()
            return
        self.choix.corriger = not self.choix.corriger
        self.correction = self.choix.correction(self.connus)
        self._mettre(self.reglage)

    def _montrer_modeles(self):
        if self.modeles.winfo_manager():
            self.modeles.pack_forget()
            return
        self.cherche.mettre("")
        self.trouves.montrer([])
        self.modeles.pack(fill="x", before=self.auto)
        self.cherche.entree.focus_set()

    def _chercher(self):
        texte = self.cherche.entree.get()
        trouves = egaliseur.chercher(texte, self.connus)
        self.trouves.montrer([(x, False, x) for x in trouves] or ([("Pas dans la liste : garder sans correction", False, "")] if texte.strip() else []))

    def _choisir_modele(self, modele):
        self.modeles.pack_forget()
        self.choix.modele, self.choix.corriger = modele, True
        self.correction = self.choix.correction(self.connus)
        self._mettre(self.reglage)

    # ------------------------------------------------------------ garder et partager

    def _demander_nom(self):
        if self.nom.winfo_manager():
            self.nom.pack_forget()
            return
        depart = self.depart[self.ecran]
        self.nouveau.mettre("" if self.reglage.nom != A_MOI or egaliseur.preset(self.ecran, depart) else depart)
        self.nom.pack(fill="x", pady=(self.px(8), 0), before=self.note)
        self.dire("")
        self.nouveau.entree.focus_set()

    def _garder(self):
        nom = egaliseur.propre(self.nouveau.entree.get())
        if not nom:
            self.dire("Donne-lui d'abord un nom.", "alerte")
        elif nom == A_MOI or egaliseur.preset(self.ecran, nom):
            self.dire("Ce nom est déjà pris par un réglage de Vigie.", "alerte")
        else:
            r = self.reglage._replace(nom=nom)
            self.choix.ajouter(self.ecran, r)
            if self.reglage.nom == A_MOI:
                self.brouillons[self.ecran] = None
            self.nom.pack_forget()
            self._mettre(r, f"« {nom} » est gardé, avec son code à partager.")

    def _supprimer(self):
        if self.jeter["text"] == JETER:
            self.jeter.configure(text="Clique encore pour le supprimer")
            return
        r, avant = self.reglage, None
        self.choix.retirer(self.ecran, r)
        if r.nom == A_MOI:
            self.brouillons[self.ecran] = None
            avant = self.choix.trouver(self.ecran, self.depart[self.ecran])
        self.nom.pack_forget()
        self._mettre(avant or self.reglage, f"« {r.nom} » est supprimé.")

    def _copier(self):
        self.clipboard_clear()
        self.clipboard_append(self.code.entree.get())
        self._montrer_le_mot("Copié : ton pote n'a plus qu'à le coller dans sa Vigie.")

    def _ajouter(self):
        texte = self.recu.entree.get()
        if not texte.strip():
            self._montrer_le_mot("Colle d'abord un code.", "alerte")
            return
        try:
            recus = egaliseur.lire(texte)
        except Refus as raison:
            self._montrer_le_mot(str(raison), "alerte")
            return
        for ecran, r in reversed(recus):  # s'il y en a deux, finir sur celui du casque
            self.aller(ecran)
            r = self.choix.recevoir(ecran, r)
            self._mettre(r)
        self._replier()
        self.recu.mettre("")
        self._montrer_le_mot(f"« {r.nom} » est ajouté et choisi.")

    # ------------------------------------------------------------ écouter

    def _filtres(self):
        """Ce que le moteur ne fait pas déjà."""
        if self.etat == EN_MARCHE:
            return []
        return egaliseur.filtres(self.correction, self.reglage.gains) if self.ecran == CASQUE else egaliseur.filtres_micro(self.reglage)

    def _faire_entendre(self):
        if isinstance(self.ecoute, son.Demo):
            self.ecoute.regler(self._filtres())

    def _entendre(self):
        if self.ecoute:
            self._arreter_l_ecoute()
            self.dire("")
            return
        self.presents = {ecran: son.appareils(ecran) for ecran in (CASQUE, MICRO)}  # leurs numéros changent quand on en débranche un
        self._regarder_le_moteur()
        self._tout_montrer()
        micro, ici = self.ecran == MICRO, self.appareil
        if not ici:
            self.dire("Branche d'abord un micro." if micro else "Branche d'abord un casque.", "alerte")
            return
        if micro:
            casque = self._branche(CASQUE)
            if not casque:
                self.dire("Branche un casque pour t'entendre.", "alerte")
                return
            self.ecoute = son.Essai(ici.numero, casque.numero, self._filtres(), 0 if self.etat == EN_MARCHE else self.reglage.volume)
            self.dire("Parle comme d'habitude : Vigie t'écoute 5 secondes, te rejoue, puis oublie tout.")
        else:
            self.ecoute = son.Demo(ici.numero, self._filtres())
            self.dire("Des pas derrière un grondement : essaie « Neutre », puis « Pas et tirs ».")
        self.ecoute.start()
        self._montrer_l_ecoute()
        self.after(SUIVRE_MS, self._suivre_l_ecoute, self.ecoute)

    def _montrer_l_ecoute(self):
        e = self.ecoute
        if self.ecran == CASQUE:
            texte = "Arrêter" if e else "Écouter la démo"
        else:
            texte = "M'écouter 5 secondes" if not e else f"Parle… {max(1, e.reste)}" if e.etape == son.PARLE else "Voilà ce qu'on entend…"
        if self.entendre["text"] != texte:
            self.entendre.configure(text=texte)

    def _suivre_l_ecoute(self, e):
        if e is not self.ecoute:
            return
        if e.is_alive():
            self._montrer_l_ecoute()
            self.after(SUIVRE_MS, self._suivre_l_ecoute, e)
            return
        self.ecoute = None
        self._montrer_l_ecoute()
        if e.rate:
            self.dire(RATE_MICRO if isinstance(e, son.Essai) else "Vigie n'arrive pas à jouer du son sur ton casque. Est-il branché ?", "alerte")
        elif isinstance(e, son.Essai):
            self.dire(*self._juger(*e.niveau))

    @staticmethod
    def _juger(niveau, ecrases):
        if niveau < -90:
            return "Silence complet : ton micro est coupé, ou Windows le bloque.", "alerte"
        if ecrases > 0.001:
            return "Ton micro sature, ta voix grésille : baisse son volume.", "alerte"
        if niveau < son.FAIBLE_DB:
            return "On t'entend à peine : monte le volume du micro, ou rapproche-le.", "alerte"
        return "Bon volume : ni trop fort, ni trop faible. Rien n'a été gardé.", "ok"

    def _arreter_l_ecoute(self):
        if self.ecoute:
            self.ecoute.arreter()
            self.ecoute = None
            self._montrer_l_ecoute()

    # ------------------------------------------------------------ moteur

    def _regarder_le_moteur(self):
        ou, a = apo.dossier(), self.appareil
        if not ou:
            self.etat = ABSENT
        elif a and not apo.branche(self.ecran, a.guid):
            self.etat = A_POSER
        else:
            suivi = not a or self.choix.appareils.get(self.ecran) == a.guid
            self.etat = EN_MARCHE if suivi and apo.en_marche(ou) else ARRETE

    def _envoyer_bientot(self):
        if self.envoi:
            self.after_cancel(self.envoi)
        self.envoi = self.after(ENVOYER_MS, self._envoyer)

    def _envoyer(self):
        """Garde les choix, et les donne au moteur s'il suit Vigie."""
        if self.envoi:
            self.after_cancel(self.envoi)
            self.envoi = None
        try:
            self.choix.garder()
            apo.appliquer(self.choix, self.en_jeu, self.correction)
        except OSError:
            self.dire("Ce réglage n'a pas pu être enregistré. Un antivirus bloque peut-être Vigie.", "alerte")

    def agir_sur_le_moteur(self):
        if self.travail:
            return
        self.rate = ""
        if self.etat == ARRETE:
            self._prendre_la_main()
            return
        self.travail, self.avance = (TELECHARGE if self.etat == ABSENT else INSTALLE), 0
        fenetre = ctypes.windll.user32.GetParent(self.winfo_toplevel().winfo_id())
        threading.Thread(target=self._installer, args=(self.etat, fenetre), daemon=True).start()
        self.moteur.montrer()
        self.after(SUIVRE_MS, self._suivre_le_moteur)

    def _installer(self, etat, fenetre):
        """À part : télécharger, puis attendre que l'utilisateur ait fini avec les fenêtres d'Equalizer APO."""
        raison = ""
        try:
            if etat == ABSENT:
                fichier = maj.prendre_le_moteur(self._avancer)
                if not fichier:
                    self.rate = "Le téléchargement a échoué. Vérifie ta connexion et réessaie."
                    return
                self.travail = INSTALLE
                raison = apo.installer(fichier, fenetre)
            else:
                raison = apo.brancher(fenetre)
            self.rate = {"": "", droits.REFUSE: "Tu n'as pas donné ton accord : rien n'a changé."}.get(raison, "Son installateur n'a pas pu se lancer. Un antivirus l'a peut-être bloqué.")
        except Exception:
            self.app.surveillance.journal.erreur()
            self.rate = "Ça n'a pas marché. Réessaie."
        finally:
            self.travail = ""

    def _avancer(self, _, fait, total):
        self.avance = round(100 * fait / max(1, total))

    def _suivre_le_moteur(self):
        if self.travail:
            if self.visible:
                self.moteur.montrer()
            self.after(SUIVRE_MS, self._suivre_le_moteur)
            return
        if apo.dossier() and not self.rate:
            self._prendre_la_main()
        else:
            self._regarder_le_moteur()
            self._tout_montrer()

    def _prendre_la_main(self):
        """Le moteur suit désormais Vigie, sur les appareils de cet écran."""
        if not self.visible:  # installé pendant qu'un autre écran se montrait
            self.en_jeu = bool(self.app.surveillance.en_jeu)
        for ecran in self.presents:
            if ici := self._branche(ecran):
                self.choix.appareils[ecran] = ici.guid
        try:
            apo.prendre(apo.dossier())
        except OSError:
            self.rate = "Vigie n'a pas pu changer les réglages d'Equalizer APO. Un antivirus la bloque peut-être."
        self._envoyer()
        self._regarder_le_moteur()
        self._tout_montrer()
        self._faire_entendre()

    def couper(self):
        try:
            apo.rendre()
        except OSError:
            self.rate = "Vigie n'a pas pu remettre le son d'avant. Réessaie dans un instant."
        self._regarder_le_moteur()
        self._tout_montrer()
        self._faire_entendre()
