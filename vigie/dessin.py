"""Couleurs, lettres et pièces communes à tous les écrans.

La direction artistique, la même sur tous les écrans, en clair et en sombre :
- le menu et la barre de titre sont d'un gris, la page d'un autre, posée dessus avec ses coins arrondis ;
- ce qui va ensemble est dans un Panneau ; ce qui se clique a des coins de RAYON points ;
- l'accent, la couleur choisie dans Windows, montre ce qui compte et ce qui se mesure ; un curseur gris, l'onglet choisi ;
- le vert, le jaune et le rouge ne disent qu'une chose : ça va, à voir, en panne ;
- un seul bouton plein par écran, celui qui compte ; les autres sont gris.

Les gris, le vert et le rouge viennent de Windows 11 (WinUI, Common_themeresources_any.xaml). Les formes
lisses viennent de lisse.py, les animations de mouvement.py. Les composants s'inspirent de ceux de shadcn/ui.
Ce qu'une mesure fait bouger chaque seconde n'est pas animé : Vigie doit rester légère pendant un jeu. Les images sont
rendues dès que la fenêtre se cache.
"""

import math
import struct
import sys
import time
import tkinter as tk
import weakref
import winreg
from collections import deque
from datetime import datetime
from tkinter import font as polices

import demarrage
import droits
import mouvement
import traceur
from lisse import Planche
from loupe import Loupe
from moteur import ACCES, BOX_LENTE_MS, DNS, INTERNET_LENT_MS, LIGNE, LOCAL, OK, OPERATEUR, RELAIS_LENT_MS, SERVICE, classer, nombre
from mouvement import APPUI, LENT, NORMAL, VITE, animer
from mouvement import entre as melange  # une couleur entre deux autres
from programmes import INCONNU

RECENTES = 300  # mesures prises en compte dans les « max » et « perdues »
RONDS_PAR_RANGEE = 3  # disques côte à côte
TRAITS = 60  # par disque
ROUGE = "#e5484d"  # ce qui barre une icône ; celui des thèmes, pâle en sombre, ne se verrait pas en si petit
RAYON, PETIT = 10, 8  # coins de ce qui se clique ; des plus petits
THEMES = {
    "sombre": {
        "menu": "#272727", "fond": "#1c1c1c", "carte": "#282828", "survol": "#373737", "trait": "#3d3d3d", "texte": "#ffffff", "doux": "#ababab",
        "ok": "#6ccb5f", "alerte": "#ffd45f", "panne": "#ff99a4", "panne_fond": "#442726", "accent": "#4cc2ff", "sur_accent": "#000000",
        # Des choix côte à côte : ce qui les porte, et ce qui montre celui qui est pris.
        "rail": "#303030", "curseur": "#4c4c4c",
        # Écran Composants : l'intérieur du PC ; ses bords ; ce que Windows ne voit pas.
        "caisse": "#181818", "bord": "#454545", "flou": "#767676",
        # Ce qui sert, sur la pièce qui freine ; puis, sur une pièce neuve, qui a la couleur du texte : les petits textes, ce qui sert.
        "chauffe": "#73643b", "encre": "#5c5c5c", "ombre": "#cfcfcf",
    },
    "clair": {
        "menu": "#eeeeee", "fond": "#fdfdfd", "carte": "#f3f3f3", "survol": "#e5e5e5", "trait": "#dadada", "texte": "#1b1b1b", "doux": "#5d5d5d",
        "ok": "#0f7b0f", "alerte": "#9d5d00", "panne": "#c42b1c", "panne_fond": "#fde7e9", "accent": "#0067c0", "sur_accent": "#ffffff",
        "rail": "#e6e6e6", "curseur": "#fefefe",
        "caisse": "#f7f7f7", "bord": "#c4c4c4", "flou": "#8a8a8a",
        "chauffe": "#ecd3a0", "encre": "#b5b5b5", "ombre": "#4a4a4a",
    },
}
COULEURS = dict(THEMES["sombre"])
FOND = COULEURS["fond"]
# Pastilles des relevés : (claire, foncée). L'une est le fond, l'autre le dessin, selon le thème.
PASTELS = {"trafic": ("#ffe08a", "#5a4500"), "box": ("#c2e8f5", "#124e5c"), "oper": ("#ffd9df", "#7d2940"), "net": ("#d3deff", "#2d3d80"), "service": ("#e8dafc", "#4d2f78"), "pertes": ("#c8f0c8", "#23512a")}
SYMBOLES = {"trafic": "\ue977", "box": "\ue80f", "oper": "\uec05", "net": "\ue774", "service": "\ue7fc", "pertes": "\ue9d9"}
_FAMILLES = {}


def _registre(cle, nom):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Windows\CurrentVersion\{cle}") as ouverte:
            return winreg.QueryValueEx(ouverte, nom)[0]
    except OSError:
        return None


def theme_de_windows():
    return "sombre" if _registre(r"Themes\Personalize", "AppsUseLightTheme") == 0 else "clair"


def _nuancer():
    """Ce qui est rempli, activé ou mesuré prend une nuance de l'accent. Écran Composants : ce qui sert, les images d'aujourd'hui ; écran Optimisation : une tuile activée."""
    c = COULEURS
    c.update(rempli=melange(c["carte"], c["accent"], 0.3), avant=melange(c["carte"], c["accent"], 0.55), allumee=melange(c["fond"], c["accent"], 0.16), lu=melange(c["carte"], c["texte"], 0.78))


_nuancer()


def choisir_theme(nom):
    """Change les couleurs. Ce qui est déjà affiché garde les siennes : voir reteindre()."""
    avant = COULEURS["fond"]
    COULEURS.update(THEMES[nom])
    # La couleur d'accent de Windows : 8 nuances de 4 octets, de la plus claire à la plus foncée. Il prend lui aussi la 2e en sombre et la 5e en clair.
    nuances = _registre(r"Explorer\Accent", "AccentPalette")
    if isinstance(nuances, bytes) and len(nuances) >= 20:
        debut = 4 if nom == "sombre" else 16
        COULEURS["accent"] = f"#{nuances[debut : debut + 3].hex()}"
    _nuancer()
    # shortcut: chaque écran a sa copie de FOND, prise à son chargement ; à retirer quand tous liront COULEURS["fond"].
    for module in list(sys.modules.values()):
        if getattr(module, "__dict__", {}).get("FOND") == avant:
            module.FOND = COULEURS["fond"]


OPTIONS = ("background", "foreground", "activebackground", "activeforeground", "highlightbackground", "highlightcolor", "insertbackground", "selectbackground", "selectforeground", "readonlybackground", "disabledforeground")


def reteindre(racine, nom):
    """Change les couleurs de tout ce qui est déjà affiché, sans rien reconstruire : ni textes, ni défilement, ni travail en cours n'y perdent.

    Une couleur est remplacée par celle qui a le même rôle : dans un thème, deux rôles n'ont donc jamais la même. Une pièce
    qui dessine ses images a une méthode `repeindre()`, appelée une fois toutes les couleurs changées : ce qu'elle dessine n'est pas teint deux fois."""
    mouvement.tout_finir(racine)
    avant = dict(COULEURS)
    choisir_theme(nom)
    _teindre(racine, avant)


def retarder(x):
    """Ce qui est recouvert garde ses couleurs au prochain reteindre(), jusqu'à rattraper()."""
    x.couleurs = getattr(x, "couleurs", None) or dict(COULEURS)


def rattraper(x):
    avant, x.couleurs = getattr(x, "couleurs", None), None
    if avant:
        _teindre(x, avant)


def _teindre(racine, avant):
    # L'accent est au choix de l'utilisateur : s'il est pareil à une autre couleur, c'est elle qui compte.
    table = {avant[k]: COULEURS[k] for k in sorted(avant, key=lambda k: k in THEMES["clair"] and k != "accent")}
    connues, a_repeindre = {}, []

    def neuve(v):
        return table.get(v, v) if isinstance(v, str) else [neuve(x) for x in v] if isinstance(v, list) and len(v) < 5 else v

    def suivre(x):
        siennes = connues.get(type(x))
        if siennes is None:
            siennes = connues[type(x)] = [o for o in OPTIONS if o in x.keys()]
        if change := {o: table[v] for o in siennes if (v := str(x.cget(o))) in table}:
            tk.Misc.configure(x, **change)
        if isinstance(x, tk.Canvas):
            for i in x.find_all():
                genre = x.type(i)
                for o in {"text": ("fill",), "line": ("fill",), "rectangle": ("fill", "outline"), "polygon": ("fill", "outline")}.get(genre, ()):
                    if (v := x.itemcget(i, o)) in table:
                        x.itemconfigure(i, **{o: table[v]})
        for cle, v in list(vars(x).items()):
            if isinstance(v, (str, list)) and (n := neuve(v)) != v:
                setattr(x, cle, n)
        if hasattr(x, "repeindre"):
            a_repeindre.append(x)
        for y in x.winfo_children():
            if not getattr(y, "couleurs", None):
                suivre(y)

    suivre(racine)
    for x in a_repeindre:
        if x.winfo_exists():
            x.repeindre()


def lier(texte):
    """Un guillemet ne reste jamais seul en bout de ligne."""
    return texte.replace("« ", "«\u00a0").replace(" »", "\u00a0»")


def preparer_polices(racine):
    """Les lettres de Windows 11, sinon celles de Windows 10."""
    presentes = set(polices.families(racine))
    for role, voulue, sinon in (("texte", "Segoe UI Variable Text", "Segoe UI"), ("gras", "Segoe UI Variable Text Semibold", "Segoe UI Semibold"), ("titre", "Segoe UI Variable Display Semib", "Segoe UI Semibold"), ("chiffre", "Segoe UI Variable Display Light", "Segoe UI Light"), ("icone", "Segoe Fluent Icons", "Segoe MDL2 Assets")):
        _FAMILLES[role] = voulue if voulue in presentes else sinon


def police(taille, gras=False):
    return (_FAMILLES["gras" if gras else "texte"], taille)


def lettre(taille):
    """Les titres."""
    return (_FAMILLES["titre"], taille)


def chiffre(taille):
    """Les grands nombres, en traits fins."""
    return (_FAMILLES["chiffre"], taille)


def icone(taille):
    return (_FAMILLES["icone"], taille)


def ms(v):
    return "pas de réponse" if v is None else f"{v} ms"


class Bouton(tk.Button):
    """Bouton arrondi, qui s'enfonce un peu sous le clic. Éteint, il reste « normal » pour tkinter, qui sinon hachurerait son image."""

    def __init__(self, parent, px, texte, action, principal=False, largeur=0, hauteur=38):
        super().__init__(parent, text=texte, command=self._agir, font=police(10 if hauteur > 32 else 9, True), compound="center", relief="flat", bd=0, padx=0, pady=0, highlightthickness=0, bg=parent["bg"], activebackground=parent["bg"])
        self.px, self.action, self.principal, self.largeur, self.hauteur = px, action, principal, largeur, hauteur
        self.actif, self.dessus, self.photo, self.appui = True, False, None, 0.0
        self.teintes = self._voulues()
        for evenement, dessus in (("<Enter>", True), ("<Leave>", False)):
            self.bind(evenement, lambda _, dessus=dessus: self._survoler(dessus))
        for evenement, appui, duree in (("<ButtonPress-1>", 1.0, APPUI), ("<ButtonRelease-1>", 0.0, VITE)):
            self.bind(evenement, lambda _, appui=appui, duree=duree: animer(self, "appui", appui * self.actif, self._peindre, duree))
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.bind(evenement, lambda _: self.after_idle(self._peindre))
        self._peindre()

    def _agir(self):
        if self.actif and self.action:
            self.action()

    def _survoler(self, dessus):
        self.dessus = dessus
        self._suivre()

    def configure(self, cnf=None, **options):
        if "command" in options:
            self.action = options.pop("command")
        reponse = super().configure(cnf, **options) if cnf or options else None
        if "text" in options:
            self._suivre()
            self._peindre()
        return reponse

    def activer(self, oui, texte=None):
        self.actif = oui
        self.configure(text=texte or self["text"])

    def _voulues(self):
        """Son fond et son texte."""
        c = COULEURS
        gris = c["trait" if self["bg"] == c["survol"] else "survol"]
        if not self.actif:
            return [gris, c["doux"]]
        fond, encre = (c["accent"], c["sur_accent"]) if self.principal else (gris, c["texte"])
        return [melange(fond, encre, 0.14) if self.dessus else fond, encre]

    def _suivre(self):
        animer(self, "teintes", self._voulues(), self._peindre, 0.12 if self.dessus else 0.2)

    def repeindre(self):
        self.teintes = self._voulues()
        self._peindre()

    def _peindre(self):
        c, px, (fond, encre) = COULEURS, self.px, self.teintes
        l, h, r, creux = max(self.largeur, polices.Font(self, self["font"]).measure(self["text"]) + px(self.hauteur - 6)), px(self.hauteur), px(RAYON if self.hauteur > 32 else PETIT), px(2) * 0.75 * self.appui
        plaque = Planche(l, h, self["bg"])
        l = plaque.largeur
        if self.focus_get() is self:
            plaque.rectangle(creux, creux, l - 2 * creux, h - 2 * creux, r, c["texte"])
            creux += px(2)
        plaque.rectangle(creux, creux, l - 2 * creux, h - 2 * creux, r - creux, fond)
        self.photo = plaque.vers(self.photo)
        super().configure(image=self.photo, fg=encre, activeforeground=encre, cursor="hand2" if self.actif else "")


class LeLien(tk.Label):
    """Un texte qui se clique."""

    def __init__(self, parent, px, texte, action, couleur="accent", fond=None):
        fond = fond or parent["bg"]
        super().__init__(parent, text=texte, font=police(9), fg=COULEURS[couleur], bg=fond, bd=0, padx=0, pady=0, cursor="hand2", takefocus=True, highlightthickness=1, highlightbackground=fond, highlightcolor=COULEURS["accent"])
        self.couleur, self.teinte = couleur, COULEURS[couleur]
        for evenement, voulue in (("<Enter>", "texte"), ("<Leave>", couleur)):
            self.bind(evenement, lambda _, voulue=voulue: animer(self, "teinte", COULEURS[voulue], lambda: self.configure(fg=self.teinte), VITE))
        for evenement in ("<Button-1>", "<Return>", "<space>"):
            self.bind(evenement, lambda _: action())

    def sur(self, fond):
        self.configure(bg=fond, highlightbackground=fond)


class Flot(tk.Frame):
    """Des boutons à la suite, sur autant de rangées qu'il en faut."""

    ECART = 8

    def __init__(self, parent, px, agir):
        super().__init__(parent, bg=FOND, height=1)
        self.px, self.agir, self.choix = px, agir, None
        self.bind("<Configure>", lambda e: self._ranger(e.width))

    def montrer(self, choix):
        """`choix` : [(texte, choisi, action)]."""
        if choix == self.choix:
            return
        boutons = self.winfo_children()
        for x in boutons[len(choix) :]:
            x.destroy()
        for i, (texte, choisi, action) in enumerate(choix):
            if i < len(boutons):
                boutons[i].principal = choisi
                boutons[i].configure(text=texte, command=lambda action=action: self.agir(action))
            else:
                Bouton(self, self.px, texte, lambda action=action: self.agir(action), principal=choisi, hauteur=30)
        self.choix = choix
        self._ranger(self.winfo_width())

    def _ranger(self, large):
        x = y = 0
        for b in self.winfo_children():
            l = b.winfo_reqwidth()
            if x and x + l > large > 1:
                x, y = 0, y + self.px(30 + self.ECART)
            b.place(x=x, y=y)
            x += l + self.px(self.ECART)
        self.configure(height=y + self.px(30) if self.winfo_children() else 1)


class Saisie(tk.Canvas):
    """Où taper ou coller un texte. `exemple` se lit tant qu'il est vide ; `change` à chaque frappe, `valider` avec Entrée. `lecture` : il se copie, sans se changer."""

    def __init__(self, parent, px, exemple="", change=lambda: None, valider=lambda: None, lecture=False):
        super().__init__(parent, bg=FOND, width=1, height=px(38), highlightthickness=0, cursor="xterm")
        c, self.px, self.photo, self.anneau = COULEURS, px, None, 0.0  # `anneau` : il a le clavier, de 0 à 1
        self.teinte = c["carte" if lecture else "survol"]
        self.create_image(0, 0, anchor="nw", tags="plaque")
        self.entree = tk.Entry(self, font=police(10), bg=self.teinte, readonlybackground=self.teinte, fg=c["texte"], insertbackground=c["texte"], selectbackground=c["accent"], selectforeground=c["sur_accent"], relief="flat", bd=0, highlightthickness=0, state="readonly" if lecture else "normal")
        self.exemple = tk.Label(self.entree, text=exemple, font=police(10), bg=self.teinte, fg=c["doux"], bd=0, padx=px(1), pady=0, cursor="xterm")
        self.create_window(px(14), px(19), anchor="w", window=self.entree, tags="entree")
        for x in (self, self.exemple):
            x.bind("<Button-1>", lambda _: self.entree.focus_set())
        self.entree.bind("<KeyRelease>", lambda _: (self._montrer_exemple(), change()))
        self.entree.bind("<<Paste>>", lambda _: self.after_idle(lambda: (self._montrer_exemple(), change())))
        self.entree.bind("<Return>", lambda _: valider())
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.entree.bind(evenement, lambda _: self.after_idle(self._viser))
        if lecture:
            self.entree.bind("<FocusIn>", lambda _: self.entree.selection_range(0, "end"), add=True)
        self.bind("<Configure>", lambda _: self.repeindre())
        self._montrer_exemple()

    def mettre(self, texte):
        etat = self.entree["state"]
        self.entree.configure(state="normal")
        self.entree.delete(0, "end")
        self.entree.insert(0, texte)
        self.entree.configure(state=etat)
        self._montrer_exemple()

    def _montrer_exemple(self):
        if self.entree.get():
            self.exemple.place_forget()
        else:
            self.exemple.place(x=self.px(2), rely=0.5, anchor="w")

    def _viser(self):
        animer(self, "anneau", float(self.focus_get() is self.entree), self.repeindre, VITE)

    def repeindre(self):
        l, h, r = self.winfo_width(), self.px(38), self.px(RAYON)
        if l < 40:
            return
        plan = Planche(l, h, FOND)
        plan.rectangle(0, 0, l, h, r, self.teinte)
        if self.anneau:
            plan.contour(0, 0, l, h, r, melange(self.teinte, COULEURS["accent"], self.anneau), self.px(2))
        self.photo = plan.vers(self.photo)
        self.itemconfigure("plaque", image=self.photo)
        self.itemconfigure("entree", width=l - 2 * self.px(14))


class Coche(tk.Frame):
    """Une case à cocher et sa phrase : toute la ligne se clique."""

    def __init__(self, parent, px, action):
        super().__init__(parent, bg=FOND, cursor="hand2", takefocus=True, highlightthickness=1, highlightbackground=FOND, highlightcolor=COULEURS["accent"])
        self.px, self.coche, self.photo = px, False, None
        self.part = self.clair = 0.0  # cochée ; sous la souris
        self.case = tk.Label(self, bg=FOND, bd=0, padx=0, pady=0)
        self.case.pack(side="left", anchor="n", padx=(px(1), px(9)), pady=px(3))
        self.texte = tk.Label(self, font=police(10), fg=COULEURS["texte"], bg=FOND, bd=0, padx=0, pady=px(2), anchor="w", justify="left")
        self.texte.pack(side="left")
        for x in (self, self.case, self.texte):
            x.bind("<Button-1>", lambda _: action())
        self.bind("<space>", lambda _: action())
        for evenement, dessus in (("<Enter>", True), ("<Leave>", False)):
            self.bind(evenement, lambda _, dessus=dessus: animer(self, "clair", float(dessus), self.repeindre, VITE))
        self.repeindre()

    def montrer(self, coche, texte):
        self.texte.configure(text=texte)
        if coche != self.coche:
            self.coche = coche
            animer(self, "part", float(coche), self.repeindre)

    def repeindre(self):
        """La case se remplit depuis son centre, puis la coche se trace."""
        px, c, part = self.px, COULEURS, self.part
        cote = -(-px(16) // 4) * 4
        plan = Planche(cote, cote, FOND)
        if part < 1:
            plan.contour(0, 0, cote, cote, cote * 0.3, melange(c["doux"], c["texte"], self.clair), cote * 0.09)
        if part:
            bord = cote * 0.25 * (1 - part)
            plan.rectangle(bord, bord, cote - 2 * bord, cote - 2 * bord, cote * 0.3 - bord / 2, melange(c["accent"], c["texte"], 0.3 * self.clair))
            (xa, ya), (xb, yb), (xc, yc) = ((cote * x, cote * y) for x, y in ((0.27, 0.52), (0.43, 0.68), (0.74, 0.34)))
            trace = [(xa, ya), (melange(xa, xb, min(1, 3 * part)), melange(ya, yb, min(1, 3 * part)))]
            if part > 1 / 3:
                trace.append((melange(xb, xc, 1.5 * part - 0.5), melange(yb, yc, 1.5 * part - 0.5)))
            plan.courbe(trace, c["sur_accent"], cote * 0.12)
        self.photo = plan.vers(self.photo)
        self.case.configure(image=self.photo)


class Interrupteur(tk.Frame):
    """Un interrupteur, comme ceux de Windows, et son état écrit à côté. Au clavier : Espace."""

    def __init__(self, parent, px, action, allume=True):
        super().__init__(parent, bg=FOND, cursor="hand2", takefocus=True, highlightthickness=1, highlightbackground=FOND, highlightcolor=COULEURS["accent"])
        self.px, self.allume, self.photo = px, allume, None
        self.part, self.clair = float(allume), 0.0  # allumé ; sous la souris
        self.texte = tk.Label(self, font=police(10), fg=COULEURS["texte"], bg=FOND, bd=0, padx=0, pady=0)
        self.texte.pack(side="left", padx=(px(4), px(10)))
        self.bascule = tk.Label(self, bg=FOND, bd=0, padx=0, pady=0)
        self.bascule.pack(side="left", padx=(0, px(2)), pady=px(5))
        for x in (self, self.texte, self.bascule):
            x.bind("<Button-1>", lambda _: action())
        self.bind("<space>", lambda _: action())
        for evenement, dessus in (("<Enter>", True), ("<Leave>", False)):
            self.bind(evenement, lambda _, dessus=dessus: animer(self, "clair", float(dessus), self.repeindre, VITE))
        self._nommer()
        self.repeindre()

    def _nommer(self):
        self.texte.configure(text="Activé" if self.allume else "Désactivé")

    def montrer(self, allume, fin=None):
        """`fin` : à appeler une fois le rond arrivé de l'autre côté."""
        self.allume = allume
        self._nommer()
        animer(self, "part", float(allume), self.repeindre, VITE, fin)

    def repeindre(self):
        px, c, part = self.px, COULEURS, self.part
        l, h = px(40) // 4 * 4, px(20)
        plan, r = Planche(l, h, FOND), h / 2
        eteint = melange(c["doux"], c["texte"], self.clair)
        plan.rectangle(0, 0, l, h, r, melange(eteint, melange(c["accent"], c["texte"], 0.15 * self.clair), part))
        if part < 1:  # éteint, il est creux
            bord = px(1) + (r - px(1)) * part
            if h > 2 * bord:
                plan.rectangle(bord, bord, l - 2 * bord, h - 2 * bord, r - bord, melange(FOND, c["accent"], part))
        plan.disque(melange(r, l - r, part), r, h * (0.3 + 0.04 * self.clair), melange(eteint, c["sur_accent"], part))
        self.photo = plan.vers(self.photo)
        self.bascule.configure(image=self.photo)


class Champ(tk.Frame):
    """Le haut d'un écran : son nom, le verdict en couleur, puis un détail. Sans `nom`, le verdict prend la grande place."""

    TAILLES = (24, 22, 20, 18, 16)

    def __init__(self, parent, px, nom=""):
        super().__init__(parent, bg=FOND)
        self.px, self.etat = px, "doux"
        self.ligne = tk.Frame(self, bg=FOND)
        self.ligne.pack(fill="x", padx=px(28), pady=(px(20), px(12 if nom else 18)))
        self.cote = tk.Frame(self.ligne, bg=FOND)
        self.cote.pack(side="right", anchor="n", padx=(px(20), 0), pady=(px(4), 0))
        textes = tk.Frame(self.ligne, bg=FOND)
        textes.pack(side="left", fill="x", expand=True)
        self.nom = self.texte(textes, lettre(self.TAILLES[0]))
        if nom:
            self.nom.configure(text=nom)
            self.nom.pack(fill="x")
        self.titre = self.texte(textes, police(12, True) if nom else lettre(self.TAILLES[0]))
        self.titre.pack(fill="x", pady=(px(2) if nom else 0, 0))
        self.detail = self.texte(textes, police(10 if nom else 11), "doux")
        self.detail.pack(fill="x", pady=(px(3), 0))
        textes.bind("<Configure>", lambda e: self._ajuster(e.width))

    def texte(self, parent, lettres, couleur="texte"):
        return tk.Label(parent, font=lettres, fg=COULEURS[couleur], bg=FOND, anchor="w", justify="left", bd=0, padx=0, pady=0)

    def bouton(self, texte, action):
        return Bouton(self.cote, self.px, texte, action)

    def dire(self, titre, detail, etat):
        self.etat = etat
        self.titre.configure(fg=COULEURS[etat if etat in ("alerte", "panne") or etat == "ok" and self.nom["text"] else "texte"])
        if titre != self.titre["text"]:
            self.titre.configure(text=titre)
            self._ajuster(self.titre.master.winfo_width())
        if detail != self.detail["text"]:
            self.detail.configure(text=detail)

    def _ajuster(self, largeur):
        """La plus grande taille qui tient sur une ligne ; sinon la plus petite, sur deux."""
        if largeur < 50:
            return
        grand = self.nom if self.nom["text"] else self.titre
        texte = grand["text"]
        taille = next((t for t in self.TAILLES if polices.Font(self, lettre(t)).measure(texte) <= largeur), self.TAILLES[-1])
        grand.configure(font=lettre(taille))
        self.titre.configure(wraplength=largeur)
        self.detail.configure(wraplength=largeur)


class Rond(tk.Canvas):
    """Un tour de traits autour d'un nombre. Chaque seconde garde sa place : le point tourne et remplace les plus vieux.

    Sous la souris, un trait grandit, et ses deux voisins à moitié. Tant qu'ils bougent, ils sont dessinés sur une Loupe ; une fois posés, seul leur morceau du cercle est redessiné.
    """

    glisse, curseur = "centrer", ""

    TOUR = 180  # secondes
    VIDE = 7  # places laissées libres devant le point
    TITRE = 20  # taille du titre au centre
    GRANDIR = 46  # ce qu'un trait gagne en longueur sous la souris
    cotes = 0  # place laissée libre de chaque côté du cercle
    prevenir = ailleurs = None  # à appeler quand le trait visé change ; quand on clique à côté des traits
    cran = None  # à appeler quand la souris passe d'un trait à un autre
    ECARTER, PORTEE = 0.9, 7  # comme sous une loupe, il repousse les autres : de combien de places, et jusqu'à quelle distance
    lueur = "accent"  # couleur de son halo
    MONTER_S, DESCENDRE_S = 0.02, 0.045  # plus c'est court, plus un trait suit la souris de près ; plus il s'efface vite derrière elle
    DIRE_MS = 60  # entre deux changements des textes : personne ne lit plus vite

    def __init__(self, parent, px, **options):
        self.fond = parent["bg"]
        super().__init__(parent, bg=self.fond, highlightthickness=0, **options)
        self.px = px
        self.planche = self.photo = self.vise = self.decor = None
        self.traits = {}  # place : (part de 0 à 1, couleur, valeur montrée au survol)
        self.derniere = 0
        self.dessus = self.epingle = self.loupe = None  # rang du trait sous la souris ; de celui qu'un clic a gardé ; l'image de ceux qui ont grandi
        self.voile, self.en_retard = None, False  # la Loupe ; l'image dessous n'est plus à jour
        self.lignes, self.grands = {}, {}  # par rang : (rayon du bout, couleur, force) ; de combien il a grandi, de 0 à 1
        self.elan = 1.0  # où en est ce mouvement
        self.pas = self.vue_a = self.dit_a = 0.0  # quand il a avancé, quand la souris a changé de trait, quand les textes ont changé
        self.a_dire = None  # les textes changeront à ce moment-là
        self.create_image(0, 0, tags="image")
        self.create_image(0, 0, anchor="nw", tags="loupe")
        self.create_text(0, 0, anchor="w", tags="nombre")
        self.create_text(0, 0, anchor="sw", fill=COULEURS["doux"], tags="unite")
        self.create_text(0, 0, anchor="n", justify="center", tags="titre")
        self.create_text(0, 0, anchor="n", justify="center", fill=COULEURS["doux"], tags="detail")
        self.bind("<Configure>", lambda _: self.dessiner())
        self.bind("<Motion>", self._pointer)
        self.bind("<Leave>", lambda _: self._viser(self.epingle))
        self.bind("<Button-1>", self._cliquer)
        self.bind("<Destroy>", lambda _: self._fermer_le_voile())

    def liberer(self):
        """Rend la mémoire des images : appelé quand le cadran ne se voit plus."""
        mouvement.arreter(self, "elan")
        self._fermer_le_voile()
        for nom in ("image", "loupe"):
            self.itemconfigure(nom, image="")
        self.planche = self.photo = self.decor = self.loupe = self.dessus = self.epingle = self.vise = None
        self.grands = {}

    def repeindre(self):
        if self.planche:
            self.dessiner()

    def _poser_le_halo(self):
        """Ce qui ne change pas d'une mesure à l'autre n'est dessiné qu'une fois : une lumière qui s'éteint vers les bords, et le disque du centre."""
        c, plan, milieu, cle = COULEURS, self.planche, self.cote / 2, (self.cote, self.fond, COULEURS[self.lueur])
        if not self.decor or self.decor[0] != cle:
            plan.effacer(self.fond)
            plan.disque(milieu, milieu, milieu, melange(self.fond, c[self.lueur], 0.34), self.fond)
            plan.disque(milieu, milieu, self._rayon(180), melange(self.fond, c["texte"], 0.05), melange(self.fond, c[self.lueur], 0.16))
            plan.grainer(self.fond)
            for r in (235, 274):  # mi-hauteur et pleine hauteur
                plan.cercle(milieu, milieu, self._rayon(r), melange(c["trait"], c[self.lueur], 0.12))
            self.decor = cle, plan.octets.raw
            self._fermer_le_voile()
        plan.octets.raw = self.decor[1]

    def _rayon(self, part):
        return part * self.cote / 590

    def _point(self, place, rayon):
        angle = math.radians(place % self.TOUR * 360 / self.TOUR - 90)
        r, milieu = self._rayon(rayon), self.cote / 2
        return milieu + r * math.cos(angle), milieu + r * math.sin(angle)

    def dessiner(self):
        cote = min(self.winfo_width() - 2 * self.cotes, self.winfo_height()) // 4 * 4
        if cote < self.px(200):
            return
        self.cote, c = cote, COULEURS
        if not self.planche or self.planche.largeur != cote:
            self.planche, self.photo = Planche(cote, cote, self.fond), None
        plan, milieu = self.planche, cote / 2
        self._poser_le_halo()
        self.lignes = {i: (194, c["trait"], 1) for i in range(self.TOUR)}
        for place, (part, couleur, _) in self.traits.items():
            jeunesse = 1 - (self.derniere - place) / self.TOUR
            force = 0.25 + 0.75 * jeunesse if couleur in ("ok", "accent") else 0.55 + 0.45 * jeunesse
            self.lignes[place % self.TOUR] = 198 + 76 * part, c[couleur], force
        plan.traits([(*self._point(i, 192), *self._point(i, bout), teinte, force) for i, (bout, teinte, force) in self.lignes.items()], self._epaisseur)
        self._poser_le_point(plan)
        if self.voile:
            self._garder_les_traits()
        if self.voile and self.voile.visible:  # il cache le cercle, et reste à jour ; le reste attendra que la souris se pose
            self.en_retard = True
        else:
            self._rendre()
        self.vise = self._valeur(self.dessus)  # une mesure plus récente a pu prendre sa place
        if self.epingle is not None and not self._valeur(self.epingle):  # le point est repassé par là
            self.lacher()
        if not self.en_retard:
            self._grossir()
        self._ecrire()

    def _rendre(self):
        self.en_retard, self.photo = False, self.planche.vers(self.photo)
        self.itemconfigure("image", image=self.photo)
        self.coords("image", self.winfo_width() // 2, self.winfo_height() // 2)

    @property
    def _epaisseur(self):
        return self._rayon(3.4 * 180 / self.TOUR)

    def _poser_le_point(self, plan, x=0, y=0):
        if self.traits:
            a, b = self._point(self.derniere, 183)
            plan.disque(a - x, b - y, max(self.px(3), self._rayon(5)), COULEURS["texte"])

    # ------------------------------------------------------------ sous la souris

    def _valeur(self, rang):
        return None if rang is None else next((x[2] for place, x in self.traits.items() if place % self.TOUR == rang), None)

    def _balayer(self, avant, rang):
        """La souris a sauté des traits : ils se lèvent quand même sur son passage, comme une vague."""
        saut = (rang - avant + self.TOUR // 2) % self.TOUR - self.TOUR // 2
        for k in range(1, abs(saut)):
            i = (avant + (k if saut > 0 else -k)) % self.TOUR
            self.grands[i] = max(self.grands.get(i, 0.0), 0.3 + 0.5 * k / abs(saut))

    def _changer_les_grands(self):
        """Chaque trait rejoint sa taille depuis celle qu'il a. La souris peut changer de trait à chaque image : le mouvement continue, il ne recommence pas."""
        vise = self.dessus
        vises = {} if vise is None else {(self.dessus + i) % self.TOUR: g for i, g in ((-1, 0.5), (0, 1.0), (1, 0.5))}
        if not mouvement.en_route(self, "elan"):
            self.pas = time.perf_counter()

        def avancer():
            maintenant = time.perf_counter()
            s, self.pas = min(0.05, maintenant - self.pas), maintenant
            monter, descendre = (1 - math.exp(-s / x) for x in (self.MONTER_S, self.DESCENDRE_S))
            tailles = {}
            for i in {*self.grands, *vises}:
                g, but = self.grands.get(i, 0.0), vises.get(i, 0.0)
                g += (but - g) * (monter if but > g else descendre)
                tailles[i] = but if self.elan == 1 or abs(but - g) < 0.03 else g  # moins d'un point : ne se voit plus
            self.grands = {i: g for i, g in tailles.items() if g}
            if self.grands != vises and self._agiter():
                return
            self._grossir()
            if self.grands == vises and self.dessus == vise:  # tout est en place, et peindre() n'a pas laissé passer un geste de plus
                mouvement.arreter(self, "elan")
                self.elan = 1.0

        mouvement.arreter(self, "elan")
        self.elan = 0.0
        animer(self, "elan", 1.0, avancer, LENT)

    def _ecarts(self):
        """{rang: de combien de places ceux qui ont grandi le repoussent}, pour tous ceux dont ils sont assez près."""
        ecarts = dict.fromkeys(self.grands, 0.0)
        for i, g in self.grands.items():
            for d in range(1, self.PORTEE):
                pousse = g * self.ECARTER * (1 - d / self.PORTEE)
                apres, avant = (i + d) % self.TOUR, (i - d) % self.TOUR
                ecarts[apres] = ecarts.get(apres, 0.0) + pousse
                ecarts[avant] = ecarts.get(avant, 0.0) - pousse
        return ecarts

    def _trait(self, rang, ecart=0.0):
        """(x0, y0, x1, y1, couleur, force, épaisseur) de ce trait, tel qu'il est en ce moment."""
        (bout, teinte, force), g, place = self.lignes[rang], self.grands.get(rang, 0.0), rang + ecart
        if g:  # au carré : le trait visé se détache nettement de ses voisins
            bout, teinte, force = bout + g * min(self.GRANDIR, 290 - bout), melange(teinte, COULEURS["texte"], 0.6 * g * g), melange(force, 1.0, g)
        return *self._point(place, 192), *self._point(place, bout), teinte, force, self._epaisseur * (1 + 1.3 * g + 0.6 * g * g)

    def _fermer_le_voile(self):
        if self.voile:
            self.voile.fermer()
            self.voile = None

    def _garder_les_traits(self):
        epaisseur = self._epaisseur
        traits = [(*self._point(i, 192), *self._point(i, bout), teinte, force, epaisseur) for i, (bout, teinte, force) in self.lignes.items()]
        self.voile.garder(traits, [(*self._point(i - 0.5, 180), *self._point(i - 0.5, 280)) for i in range(self.TOUR)])

    def _agiter(self):
        """Une image du mouvement, sur la Loupe. Faux si elle ne peut pas se montrer : jamais par-dessus un autre programme, ni pendant un changement d'écran."""
        if not self.decor or not self.lignes or not mouvement.devant(self) or mouvement.occupe(self):
            return False
        if not self.voile:
            self.voile = Loupe(self, self.cote, self.decor[1][self.planche.entete :], self._rayon(176), self._rayon(283))  # au-delà, ce que Cadran dessine autour doit se voir
            self._garder_les_traits()
        point = (*self._point(self.derniere, 183), max(self.px(3), self._rayon(5)), COULEURS["texte"]) if self.traits else None
        self.voile.dessiner({i: self._trait(i, ecart) for i, ecart in self._ecarts().items()}, point)
        self.voile.montrer()
        return True

    def _grossir(self):
        """Redessine, par-dessus l'image, le morceau du cercle où des traits ont grandi. La Loupe, s'il y en a une, laisse la place."""
        if self.en_retard:
            self._rendre()
        self._grossir_ici()
        if self.voile and self.voile.visible:
            mouvement.peindre(self)  # d'abord dessous, sinon le cercle d'avant se verrait un instant
            if self.voile:  # une autre taille, reçue entre-temps, l'a peut-être fermé
                self.voile.cacher()

    def _grossir_ici(self):
        if not self.grands or not self.decor or not self.lignes:
            self.itemconfigure("loupe", image="")
            return
        points = [self._point(i + d, r) for i in self.grands for d in (-self.PORTEE, 0, self.PORTEE) for r in (178, 294)]
        gauche, haut = (max(0, int(min(x[k] for x in points)) // 32 * 32) for k in (0, 1))  # par pas de 32 : la même image ressert
        droite, bas = (min(self.cote, -(-int(max(x[k] for x in points) + 1) // 32) * 32) for k in (0, 1))
        plan = Planche(droite - gauche, bas - haut, self.fond)
        plan.copier(memoryview(self.decor[1])[self.planche.entete :], self.cote, gauche, haut)
        ecarts = self._ecarts()
        for i in self.lignes:
            (xa, ya), (xb, yb) = self._point(i, 192), self._point(i, 294)
            if max(xa, xb) < gauche - 9 or min(xa, xb) > droite + 9 or max(ya, yb) < haut - 9 or min(ya, yb) > bas + 9:
                continue
            xa, ya, xb, yb, teinte, force, epaisseur = self._trait(i, ecarts.get(i, 0.0))
            plan.traits([(xa - gauche, ya - haut, xb - gauche, yb - haut, teinte, force)], epaisseur)
        self._poser_le_point(plan, gauche, haut)
        self.loupe = plan.vers(self.loupe)
        self.itemconfigure("loupe", image=self.loupe)
        self.coords("loupe", self.winfo_width() // 2 - self.cote // 2 + gauche, self.winfo_height() // 2 - self.cote // 2 + haut)

    def _centrer(self, nombre, unite, titre, detail, vive, serre=False):
        """Place les textes au centre ; `serre` : un nombre plus petit, quand le texte est long."""
        px, rayon, court = self.px, self._rayon, len(titre) < 24
        self.itemconfigure("nombre", text=nombre, fill=vive, font=chiffre(-round(rayon(74 if serre else 112))))
        self.itemconfigure("unite", text=unite, font=chiffre(-round(rayon(22 if serre else 30))))
        self.itemconfigure("titre", text=titre, fill=vive, font=lettre(-max(px(self.TITRE if court else self.TITRE - 3), round(rayon(21 if court else 18)))), width=round(rayon(280)))
        self.itemconfigure("detail", text=detail, font=police(-max(px(13), round(rayon(14)))), width=round(rayon(262)))
        x, milieu = self.winfo_width() // 2, self.winfo_height() // 2

        def taille(nom):
            x0, y0, x1, y1 = self.bbox(nom)
            return x1 - x0, y1 - y0

        (ln, hn), (_, ht) = taille("nombre"), taille("titre")
        hd = taille("detail")[1] + px(4) if detail else 0
        lu = taille("unite")[0] + px(4) if unite else 0
        y = milieu - (hn + ht + hd) // 2 - px(4)
        self.coords("nombre", x - (ln + lu) // 2, y + hn // 2)
        self.coords("unite", x - (ln + lu) // 2 + ln + px(4), y + round(hn * 0.83))
        self.coords("titre", x, y + hn)
        self.coords("detail", x, y + hn + ht + px(4))

    def _pointer(self, e):
        rang = self._sous(e)
        curseur = "" if rang is None else "hand2"
        if curseur != self.curseur:  # le donner, même pareil, fait repeindre toute la toile
            self.curseur = curseur
            self.configure(cursor=curseur)
        if self.cran and rang not in (None, self.dessus):
            self.cran()
        self._viser(self.epingle if rang is None else rang)

    def _cliquer(self, e):
        """Garde le trait visé, même une fois la souris partie. Un second clic, ou un clic à côté, le rend."""
        rang = self._sous(e)
        self.epingle = None if rang == self.epingle else rang
        if rang is None:
            self._viser(None)
            if self.ailleurs:
                self.ailleurs()

    def lacher(self):
        self.epingle = None
        self._viser(None)

    def _sous(self, e):
        """Le rang du trait sous la souris, ou None."""
        if not self.planche:
            return None
        dx, dy = e.x - self.winfo_width() / 2, e.y - self.winfo_height() / 2
        if not self._rayon(170) <= math.hypot(dx, dy) <= self._rayon(300):
            return None
        place = round((math.degrees(math.atan2(dy, dx)) + 90) % 360 * self.TOUR / 360)
        pris = {x % self.TOUR for x in self.traits}
        return next((rang for ecart in (0, 1, -1, 2, -2) if (rang := (place + ecart) % self.TOUR) in pris), None)  # une seconde sans mesure : sa voisine

    def _viser(self, rang):
        if rang != self.dessus:
            avant, self.dessus, self.vise = self.dessus, rang, self._valeur(rang)
            anime, maintenant = mouvement.permis(self), time.perf_counter()
            if self.planche:
                if anime and None not in (avant, rang) and maintenant - self.vue_a < 0.1:
                    self._balayer(avant, rang)
                self._changer_les_grands()
            self.vue_a = maintenant
            if not anime or maintenant - self.dit_a > self.DIRE_MS / 1000:
                self._dire_le_vise()
            elif not self.a_dire:
                self.a_dire = self.after(self.DIRE_MS, self._dire_le_vise)

    def _dire_le_vise(self):
        if self.a_dire:
            self.after_cancel(self.a_dire)
            self.a_dire = None
        self.dit_a = time.perf_counter()
        if self.planche:
            self._ecrire()
        if self.prevenir:
            self.prevenir()


class Cadran(Rond):
    """Les 3 dernières minutes, en temps de réponse ; au centre, le dernier et le verdict. suivre() y montre une seule étape."""

    PLEIN_MS = 200  # temps qui donne un trait de toute la hauteur
    PLEIN_MBITS = 10  # au moins, pour le trafic
    LENTS = {"box": BOX_LENTE_MS, "oper": RELAIS_LENT_MS, "service": INTERNET_LENT_MS}
    ABSENTS = {
        "box": "Elle ignore les mesures. C'est sans gravité tant qu'internet répond.",
        "oper": "Ton opérateur ignore les mesures. C'est fréquent, et sans gravité.",
        "service": "Lance un jeu ou Discord : Vigie mesurera aussi son serveur.",
    }

    def __init__(self, parent, px):
        super().__init__(parent, px)
        self.traces = deque(maxlen=self.TOUR - self.VIDE)  # (place, mesure)
        self.dit = ("Première mesure…", "Vigie interroge ta box et internet.", "doux", None)
        self.etape, self.fiches = None, {}  # celle qu'on regarde ; ce que releves() dit de chacune
        self.montres, self.depart, self.fondu = {}, {}, 1.0  # part de chaque trait, telle qu'on la voit ; avant de changer d'étape ; où en est le passage
        self.essai = None  # un test de débit, à la place du direct : (nombre, None : en direct ; unité, titre, détail, couleur)
        self.vises = {}  # comme `traits`, une fois ce passage fini
        self.debit, self.muet = self.PLEIN_MBITS, True  # débit d'un trait de toute la hauteur ; l'opérateur n'a rien répondu. Revus à chaque dessin

    def ajouter(self, p):
        """À appeler pour chaque mesure, même fenêtre cachée."""
        place = 0
        if self.traces:
            derniere, avant = self.traces[-1]
            place = derniere + max(1, round(p.t - avant.t))
        self.traces.append((place, p))

    def dessiner(self):
        self.derniere = self.traces[-1][0] if self.traces else 0
        if not 0 < self.fondu < 1:
            self.muet = not any(p.operateur for _, p in self.traces)
            self.debit = max([self.PLEIN_MBITS, *(max(p.recu, p.envoye) for _, p in self.traces)])
            self.vises = {place: (*self._mesurer(p), p) for place, p in self.traces if self.derniere - place < self.TOUR - self.VIDE}
        self.traits = self.vises if self.fondu == 1 else {place: (melange(self.depart.get(place, 0.0), part, self.fondu), couleur, p) for place, (part, couleur, p) in self.vises.items()}
        self.montres = {place: x[0] for place, x in self.traits.items()}
        super().dessiner()

    @property
    def echelle(self):
        """Ce que vaut un trait de toute la hauteur."""
        return {"trafic": f"{nombre(self.debit)} Mbit/s", "pertes": "réponse perdue"}.get(self.etape, f"{self.PLEIN_MS} ms")

    def suivre(self, etape):
        """Les traits passent d'une étape à l'autre. `etape` None : le direct."""
        if etape == self.etape:
            return
        self.etape, self.depart = etape, self.montres
        mouvement.arreter(self, "fondu")
        self.fondu = 0.0
        self.dessiner()
        animer(self, "fondu", 1.0, self.dessiner, NORMAL)

    def temps(self, p):
        """En ms ; None : pas de réponse, False : pas mesuré."""
        if self.etape == "box":
            return False if p.box is None and p.net is not None else p.box
        if self.etape == "oper":
            return False if self.muet else p.operateur
        if self.etape == "service":
            return p.services.get(self.fiches["service"][0], False) if self.fiches else False
        return p.net

    def _mesurer(self, p):
        """(part de la hauteur, couleur) de son trait."""
        if self.etape == "trafic":
            return min(1, math.sqrt(max(p.recu, p.envoye) / self.debit)), "alerte" if p.pc_charge and not self.essai else "accent"
        if self.etape == "pertes":
            return (1, "panne") if p.net is None else (0, "accent")
        v = self.temps(p)
        if v is None or v is False:
            return (0, "trait") if v is False else (1, "panne")
        lent = v >= self.LENTS[self.etape] if self.etape in self.LENTS else classer(p)[0] != OK
        return min(1, math.sqrt(v / self.PLEIN_MS)), "alerte" if lent else "accent"

    def _raconter(self):
        """Au centre, pendant qu'on regarde une étape : (nombre, unité, titre, détail, en panne ?)."""
        titre, _, valeur, unite, panne = self.fiches[self.etape]
        p = self.traces[-1][1]
        if self.etape == "trafic":
            charge = "\nAssez pour gêner le reste." if p.pc_charge else ""
            return nombre(max(p.recu, p.envoye)), "Mbit/s", titre, f"↓ {nombre(p.recu)}   ↑ {nombre(p.envoye)}\nProcesseur {p.processeur} %, mémoire {p.memoire} %{charge}", panne
        if self.etape == "pertes":
            return valeur, "", titre, "en 5 minutes. Une réponse perdue, c'est une seconde sans internet.", panne
        temps = [v for _, x in self.traces if (v := self.temps(x)) is not None and v is not False]
        if not temps:
            return "–", "", titre, self.ABSENTS.get(self.etape, "Aucune réponse ces 3 dernières minutes."), panne
        lents = sum(couleur in ("alerte", "panne") for _, couleur, _ in self.traits.values())
        suite = f"{lents} seconde{'s' if lents > 1 else ''} trop lente{'s' if lents > 1 else ''}" if lents else "Aucun ralentissement"
        return valeur, unite, titre, f"Entre {min(temps)} et {max(temps)} ms\n{suite}", panne

    def ecrire(self):
        if self.planche:
            self._ecrire()

    def dire(self, titre, detail, etat, temps):
        self.dit, self.lueur = (titre, detail, etat, temps), etat if etat in ("alerte", "panne") else "accent"

    def _ecrire(self):
        if 0 < self.fondu < 1:  # les textes, déjà justes, coûteraient la fluidité des traits
            return
        titre, detail, etat, temps = self.dit
        if self.vise:
            p = self.vise
            titre, temps, etat = datetime.fromtimestamp(p.t).strftime("%H:%M:%S"), self.temps(p), "panne" if p.net is None else "ok"
            if self.etape == "trafic":
                self._centrer(nombre(max(p.recu, p.envoye)), "Mbit/s", titre, f"↓ {nombre(p.recu)}   ↑ {nombre(p.envoye)}", COULEURS["texte"])
                return
            if temps is False:
                temps, etat = None, "doux"
            detail = {OK: "Tout allait bien", LOCAL: "Souci entre ton PC et la box", LIGNE: "Souci sur la ligne internet", DNS: "Les sites ne s'ouvraient plus", SERVICE: f"{p.rame} ramait"}[classer(p)[0]]
        elif self.essai:
            valeur, unite, titre, detail, etat = self.essai
            p = self.traces[-1][1] if self.traces else None
            if valeur is None:
                valeur = "–" if p is None or (unite == "ms" and p.net is None) else str(p.net) if unite == "ms" else nombre(max(p.recu, p.envoye))
            self._centrer(valeur, unite if valeur != "–" else "", titre, detail, COULEURS[etat if etat in ("alerte", "panne") else "texte"], len(titre) > 40)
            return
        elif self.etape in self.fiches and self.traces:
            valeur, unite, titre, detail, panne = self._raconter()
            self._centrer(valeur, unite, titre, detail, COULEURS["panne" if panne else "texte"], len(detail) > 60)
            return
        vive = COULEURS[etat if etat in ("alerte", "panne") else "texte"]
        valeur = temps if temps is not None else "Coupé" if etat == "panne" else "–"
        self._centrer(valeur, "" if temps is None else "ms", titre, detail, vive, len(detail) > 60 or temps is None)


def releves(m, points, liaison, box, etat, lieu):
    """Pour chaque étape : (titre, précision, valeur, unité, en panne ?)."""
    recentes = [p for p in list(points)[-RECENTES:] if p]
    nom = m.programme[0].removeprefix("sans doute ") if m.programme else INCONNU
    nom = "" if nom == INCONNU else nom if len(nom) <= 16 else nom[:15] + "…"
    pertes = sum(p.net is None for p in recentes)
    fautif = {LOCAL: "box", LIGNE: {ACCES: "oper", OPERATEUR: "oper"}.get(lieu, "net"), DNS: "net"}.get(etat)
    recoit = m.recu >= m.envoye
    r = {"pc": ("Ce PC", nom, f"↓ {nombre(m.recu)}   ↑ {nombre(m.envoye)}", "Mbit/s", False)}
    for cle, titre, attribut in (("box", box, "box"), ("oper", "Opérateur", "operateur"), ("net", "Internet", "net")):
        pire = max((v for p in recentes if (v := getattr(p, attribut)) is not None and v is not False), default=None)
        v = getattr(m, attribut)
        note = liaison if cle == "box" else "pas de mesure" if pire is None else f"max {pire} ms"
        muet = v is None or v is False or (cle == "oper" and pire is None)
        r[cle] = (titre, note, "Rien" if v is None and pire is not None else "–" if muet else str(v), "" if muet else "ms", cle == fautif)
    r["trafic"] = ("Ce PC", nom or ("reçoit" if recoit else "envoie"), f"{'↓' if recoit else '↑'} {nombre(max(m.recu, m.envoye))}", "Mbit/s", False)
    service = m.rame or next((x for x in m.services if x != "Discord"), "Discord" if m.services else "")  # le jeu d'abord
    v = m.services.get(service, False)
    r["service"] = (service or "Jeu, Discord", f"et {len(m.services) - 1} autre{'s' if len(m.services) > 2 else ''}" if len(m.services) > 1 else "son serveur" if service else "rien d'ouvert", "–" if v is False else "Rien" if v is None else str(v), "ms" if v else "", etat == SERVICE)
    r["pertes"] = ("Pertes", "réponses, en 5 min", str(pertes), "", False)
    return r


def anneau(plan, couleurs, epaisseur):
    """Un tour de traits qui remplit la planche, un par couleur, en partant du haut."""
    cote, milieu, traits = plan.hauteur, plan.hauteur / 2, []
    for k, couleur in enumerate(couleurs):
        angle = math.radians(k * 360 / len(couleurs) - 90)
        traits.append((*(milieu + r * cote * f(angle) for r in (0.38, 0.47) for f in (math.cos, math.sin)), couleur, 1))
    plan.traits(traits, epaisseur)


def avancement(ecoule, duree):
    """Part à montrer après `ecoule` secondes d'un travail qui en prend `duree` d'habitude : 90 % à l'heure prévue, puis de plus en plus lent, sans jamais finir."""
    x = ecoule / duree
    return 0.9 * x if x < 1 else 0.99 - 0.09 * math.exp(1 - x)


def restant(secondes):
    """« Encore environ 8 s », d'après une durée habituelle : à une minute près au-delà d'une minute."""
    if secondes <= 0:
        return "Encore quelques instants"
    return f"Encore environ {math.ceil(secondes)} s" if secondes <= 60 else f"Encore environ {math.ceil(secondes / 60)} min"


class Progression(tk.Canvas):
    """Le cercle de Connexion, qui se remplit pendant un travail : ses traits se lèvent un à un, en partant du haut. Dessous, ce qui se passe et le temps restant.

    Rien ne se dessine quand il ne se voit pas.
    shortcut: Windows ne dit pas où il en est, la part suit donc la durée habituelle ; à remplacer si un travail sait compter ses étapes.
    """

    glisse = "centrer"

    COTE, HAUTEUR = 208, 272
    TOUR = 90  # traits
    TETE = 7  # traits plus hauts derrière le point : on voit où il en est
    PAS_MS, CACHE_MS = 15, 200  # entre deux regards ; quand il ne se voit pas
    REMPLIR = 0.6  # secondes pour finir le tour, une fois le travail fini

    def __init__(self, parent, px, duree, titre, debut=None, **options):
        """`debut` : quand le travail a commencé, d'après time.monotonic()."""
        super().__init__(parent, bg=COULEURS["fond"], highlightthickness=0, height=px(self.HAUTEUR), **options)
        self.px, self.duree, self.titre = px, duree, titre
        self.cote = px(self.COTE) // 4 * 4
        self.planche = Planche(self.cote, self.cote, self["bg"])
        self.photo = self.decor = self.minuteur = self.dessine = None
        self.create_image(0, 0, tags="cercle")
        self.create_text(0, 0, font=chiffre(30), fill=COULEURS["texte"], tags=("cercle", "part"))
        self.create_text(0, 0, font=lettre(15), fill=COULEURS["texte"], text=titre, tags="titre")
        self.create_text(0, 0, font=police(11), fill=COULEURS["accent"], tags="reste")
        self.bind("<Configure>", self._placer)
        self.repartir(time.monotonic() if debut is None else debut)

    def destroy(self):
        self.after_cancel(self.minuteur)
        mouvement.arreter(self, "part")
        super().destroy()

    def _placer(self, e):
        haut = max(0, e.height - self.px(self.HAUTEUR)) * 2 // 5
        for nom, y in (("cercle", self.COTE // 2), ("titre", 228), ("reste", 254)):
            for x in self.find_withtag(nom):
                self.coords(x, e.width // 2, haut + self.px(y))

    def repartir(self, debut):
        mouvement.arreter(self, "part")
        self.debut, self.part, self.fini, self.plein = debut, 0.0, False, False
        self._avancer()

    def finir(self):
        """Le travail est fini : le tour se termine. Renvoie True une fois qu'on l'a vu plein, ou s'il ne se voit pas."""
        if not self.fini:
            self.fini = True
            animer(self, "part", 1.0, self._dessiner, self.REMPLIR, lambda: setattr(self, "plein", True))
        return self.plein

    def _avancer(self):
        vu = mouvement.visible(self)
        if not self.fini:
            self.part = avancement(time.monotonic() - self.debut, self.duree)
            if vu:
                self._dessiner()
        if self.minuteur:
            self.after_cancel(self.minuteur)
        self.minuteur = self.after(self.PAS_MS if vu else self.CACHE_MS, self._avancer)

    def repeindre(self):
        self.decor = self.dessine = None
        self._dessiner()

    def _dessiner(self):
        textes = f"{int(100 * self.part)} %", "Terminé" if self.fini else self.titre, "" if self.fini else restant(self.duree - (time.monotonic() - self.debut))
        etat = round(self.part * self.TOUR * 12), textes
        if etat == self.dessine:  # rien n'a bougé d'assez pour se voir
            return
        self.dessine = etat
        for nom, texte in zip(("part", "titre", "reste"), textes):
            if texte != self.itemcget(nom, "text"):
                self.itemconfigure(nom, text=texte)
        c, plan, cote, fond = COULEURS, self.planche, self.cote, self["bg"]
        milieu, bout = cote / 2, self.part * self.TOUR

        def point(rang, rayon):
            angle = math.tau * rang / self.TOUR
            return milieu + rayon * cote * math.sin(angle), milieu - rayon * cote * math.cos(angle)

        if not self.decor:
            plan.effacer(fond)
            plan.disque(milieu, milieu, milieu, melange(fond, c["accent"], 0.26), fond)
            plan.disque(milieu, milieu, 0.31 * cote, melange(fond, c["texte"], 0.05), melange(fond, c["accent"], 0.14))
            plan.grainer(fond)
            self.decor = plan.octets.raw
        plan.octets.raw = self.decor
        reste, traits = min(1.0, (1 - self.part) * 10), []  # sur la fin, tous les traits se valent : le tour est plein
        for i in range(self.TOUR):
            leve = max(0.0, min(1.0, bout - i))
            tete = max(0.0, 1 - (bout - i) / self.TETE) * reste if leve else 0.0
            clair = melange(1.0, 0.4 + 0.6 * min(1.0, i / max(bout, 1)), reste)
            teinte = melange(c["trait"], melange(melange(fond, c["accent"], clair), c["texte"], 0.55 * tete), leve)
            traits.append((*point(i, 0.345), *point(i, 0.36 + leve * (0.075 + 0.05 * tete)), teinte, 1))
        plan.traits(traits, 0.0125 * cote)
        plan.disque(*point(bout, 0.325), max(self.px(3), 0.014 * cote), c["texte"])
        self.photo = plan.vers(self.photo)
        self.itemconfigure(self.find_withtag("cercle")[0], image=self.photo)


class Telechargement(tk.Frame):
    """Barre de petits traits, comme ceux du radar, qui se remplit. `proposer()` : une fois pleine, un bouton prend sa place."""

    LARGEUR, TRAITS_BARRE, PAS_MS = 142, 36, 40

    def __init__(self, parent, px, texte_bouton, action):
        super().__init__(parent, bg=parent["bg"])
        self.px, self.vise, self.montre, self.propose, self.bouton, self.minuteur = px, 0.0, 0.0, False, None, None
        self.texte_bouton, self.action = texte_bouton, action
        haut = tk.Frame(self, bg=self["bg"])
        haut.pack(fill="x")
        self.titre = tk.Label(haut, font=police(9), fg=COULEURS["texte"], bg=self["bg"], bd=0, padx=0, anchor="w")
        self.titre.pack(side="left")
        self.part = tk.Label(haut, font=police(9), fg=COULEURS["doux"], bg=self["bg"], bd=0, padx=0)
        self.part.pack(side="right")
        self.toile = tk.Canvas(self, width=px(self.LARGEUR), height=px(12), bg=self["bg"], highlightthickness=0)
        self.toile.pack(anchor="w", pady=(px(5), 0))
        pas = (px(self.LARGEUR) - px(2)) / (self.TRAITS_BARRE - 1)
        self.traits = [self.toile.create_rectangle(round(i * pas), 0, round(i * pas) + px(2), px(12), width=0, fill=COULEURS["trait"]) for i in range(self.TRAITS_BARRE)]
        self._avancer()

    def destroy(self):
        if self.minuteur:  # retirée en cours de route : la connexion a coupé
            self.after_cancel(self.minuteur)
        super().destroy()

    def suivre(self, titre, part):
        self.titre.configure(text=titre)
        self.vise = max(self.vise, min(1.0, part))

    @property
    def pleine(self):
        return self.montre >= 1

    def proposer(self):
        self.propose = True
        if self.pleine and not self.bouton:
            self._poser_bouton()

    def _poser_bouton(self):
        self.part.pack_forget()
        self.toile.pack_forget()
        self.bouton = Bouton(self, self.px, self.texte_bouton, self.action, principal=True, largeur=self.px(self.LARGEUR))
        self.bouton.pack(anchor="w", pady=(self.px(7), 0))

    def _avancer(self):
        """Rattrape le téléchargement en douceur : même très court, on le voit passer."""
        if self.montre < self.vise:
            avant, self.montre = self.montre, min(self.vise, self.montre + 0.035)
            for i in range(round(avant * self.TRAITS_BARRE), round(self.montre * self.TRAITS_BARRE)):
                self.toile.itemconfigure(self.traits[i], fill=COULEURS["accent"])
        self.part.configure(text=f"{round(100 * self.montre)} %")
        if self.minuteur:
            self.after_cancel(self.minuteur)
        self.minuteur = None if self.pleine else self.after(self.PAS_MS, self._avancer)
        if self.pleine and self.propose:
            self._poser_bouton()


class Heures(tk.Canvas):
    """Un trait par heure de la journée, d'autant plus haut que ça y bugue souvent. Survolé, il dit combien de jours."""

    glisse = "etirer"

    def __init__(self, parent, px, debut):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, width=px(340), height=px(78))
        self.px, self.ordre = px, [(debut + k) % 24 for k in range(24)]
        self.rythme = self.vise = None
        self.bind("<Motion>", lambda e: self._viser(self.ordre[min(23, max(0, e.x * 24 // max(1, self.winfo_width())))]))
        self.bind("<Leave>", lambda _: self._viser(None))
        self.bind("<Configure>", lambda _: self.dessiner())

    def montrer(self, rythme):
        if rythme != self.rythme:
            self.rythme = rythme
            self.dessiner()

    def _viser(self, heure):
        if heure != self.vise:
            self.vise = heure
            self.dessiner()

    def dessiner(self):
        self.delete("all")
        r, px, c = self.rythme, self.px, COULEURS
        if not r:
            return
        pas, sol = self.winfo_width() / 24, px(54)
        plage = [(r.plage[0] + k) % 24 for k in range((r.plage[1] - r.plage[0]) % 24)] if r.plage else []
        for i, h in enumerate(self.ordre):
            vus, bugues = r.surveillees[h], r.touchees[h]
            haut = px(3) + (sol - px(5)) * bugues / vus if vus else px(1)
            teinte = c["alerte"] if h in plage and bugues else c["doux"] if bugues else c["trait"]
            if h == self.vise:
                teinte = c["texte"]
            x = round((i + 0.5) * pas)
            self.create_rectangle(x - px(3), sol - round(haut), x + px(3), sol, width=0, fill=teinte)
            if h % 6 == 0 and self.vise is None:
                self.create_text(x, sol + px(6), text=f"{h} h", anchor="n", font=police(9), fill=c["doux"])
        if self.vise is not None:
            vus, bugues = r.surveillees[self.vise], r.touchees[self.vise]
            dit = f"ça a ramé {bugues} jour{'s' if bugues > 1 else ''} sur {vus}" if vus else "pas encore surveillé"
            self.create_text(self.winfo_width() // 2, sol + px(6), text=f"De {self.vise} h à {self.vise + 1} h : {dit}", anchor="n", font=police(9), fill=c["texte"])


class Panneau(tk.Frame):
    """Un cadre aux coins arrondis. Garder ce qu'on y met à quelques points de ses bords."""

    def __init__(self, parent, px, teinte="carte", rayon=14):
        super().__init__(parent, bg=COULEURS[teinte])
        self.px, self.vue, self.reactif = px, COULEURS[teinte], False
        self.coins = arrondir(self, self, px(rayon), self["bg"], parent["bg"])

    def teindre(self, couleur):
        """Change sa couleur, et celle de tout ce qu'il contient."""
        avant = self["bg"]
        if couleur == avant:
            return

        def peindre(x):
            if x["bg"] == avant:
                x.configure(bg=couleur)
            for y in x.winfo_children():
                peindre(y)

        peindre(self)
        for x in self.coins:
            x.dedans = couleur
            x.repeindre()

    def reagir(self):
        """S'éclaire sous la souris : il se clique."""
        if not self.reactif:
            self.reactif = True

            def suivre(x):
                x.bind("<Enter>", lambda _: self._survoler(), add=True)
                x.bind("<Leave>", lambda _: self.after_idle(self._survoler), add=True)
                for y in x.winfo_children():
                    suivre(y)

            suivre(self)

    def _survoler(self):
        sous = self.winfo_containing(*self.winfo_pointerxy())
        dessus = sous is not None and f"{sous}.".startswith(f"{self}.")
        animer(self, "vue", COULEURS["survol" if dessus else "carte"], lambda: self.teindre(self.vue), VITE)


class _Coin(tk.Canvas):
    """Un quart de disque posé sur un coin de `cadre`."""

    images = weakref.WeakValueDictionary()  # les mêmes servent à tous les cadres de mêmes couleurs

    def __init__(self, parent, cadre, rayon, dedans, dehors, x, y, ancre):
        super().__init__(parent, width=rayon, height=rayon, highlightthickness=0, bd=0)
        self.rayon, self.dedans, self.dehors = rayon, dedans, dehors
        self.create_image(-x * rayon, -y * rayon, anchor="nw", tags="image")
        self.repeindre()
        self.place(in_=cadre, relx=x, rely=y, anchor=ancre)

    def repeindre(self):
        r, cle = self.rayon, (self.tk, self.rayon, self.dedans, self.dehors)
        photo = self.images.get(cle)
        if not photo:
            plan = Planche(2 * r, 2 * r, self.dehors)
            plan.disque(r, r, r, self.dedans)
            self.images[cle] = photo = plan.vers()
        self.photo = photo  # tkinter efface une image que personne ne garde
        self.itemconfigure("image", image=photo)


def arrondir(parent, cadre, rayon, dedans, dehors):
    """Quatre petites images, enfants de `parent`, posées aux coins de `cadre` : elles ne pèsent rien et suivent sa taille toutes seules."""
    rayon = -(-rayon // 2) * 2
    return [_Coin(parent, cadre, rayon, dedans, dehors, x, y, ancre) for x, y, ancre in ((0, 0, "nw"), (1, 0, "ne"), (0, 1, "sw"), (1, 1, "se"))]


class Pastille(tk.Label):
    """Une icône dans un disque."""

    def __init__(self, parent, px, symbole, cote=36):
        super().__init__(parent, text=symbole, font=icone(12), compound="center", bd=0, padx=0, pady=0)
        self.cote = -(-px(cote) // 4) * 4

    def peindre(self, fond, disque, encre):
        plan = Planche(self.cote, self.cote, fond)
        plan.disque(self.cote / 2, self.cote / 2, self.cote / 2, disque)
        self.photo = plan.vers()
        self.configure(image=self.photo, bg=fond, fg=encre)


class Releves(tk.Frame):
    """Les étapes jusqu'à internet et leur temps de réponse, côte à côte : l'aperçu près de l'horloge."""

    def __init__(self, parent, px, cles):
        super().__init__(parent, bg=FOND)
        self.cases, self.vus = {}, {}
        for i, cle in enumerate(cles):
            case = tk.Frame(self, bg=FOND)
            case.grid(row=0, column=i, sticky="nsew", padx=(0, px(26)))
            self.columnconfigure(i, weight=1)
            haut, bas = tk.Frame(case, bg=FOND), tk.Frame(case, bg=FOND)
            haut.pack(fill="x")
            bas.pack(fill="x")
            pieces = [tk.Label(ou, bg=FOND, fg=COULEURS[teinte], font=f, bd=0, padx=0, pady=0) for ou, teinte, f in ((haut, "doux", police(10)), (haut, "doux", police(9)), (bas, "texte", chiffre(24)), (bas, "doux", chiffre(13)))]
            pieces[0].pack(side="left")
            pieces[1].pack(side="right", padx=(px(12), 0))
            pieces[2].pack(side="left")
            pieces[3].pack(side="left", anchor="s", padx=(px(4), 0), pady=(0, px(5)))
            self.cases[cle] = pieces

    def montrer(self, valeurs):
        for cle, pieces in self.cases.items():
            if self.vus.get(cle) == valeurs[cle]:
                continue
            *textes, panne = self.vus[cle] = valeurs[cle]
            for piece, texte in zip(pieces, textes):
                piece.configure(text=texte)
            pieces[0].configure(fg=COULEURS["panne" if panne else "doux"])
            pieces[2].configure(fg=COULEURS["panne" if panne else "texte"])


class Choix(tk.Canvas):
    """Plusieurs boutons en un, dont un seul est choisi : un clic, ou les flèches du clavier. `choix` : [(clé, icône ou "", texte)]."""

    CREUX = 3  # entre le rail et le curseur

    def __init__(self, parent, px, choix, action, largeur=0, hauteur=36):
        """`largeur` : partagée entre tous ; sinon chacun prend la place de son texte."""
        super().__init__(parent, height=px(hauteur), bg=parent["bg"], highlightthickness=0, cursor="hand2", takefocus=True)
        self.px, self.choix, self.action, self.largeur, self.hauteur = px, [list(x) for x in choix], action, largeur, px(hauteur)
        self.choisi = self.dessus = self.rail = self.photo = None
        self.bords, self.pouce, self.clartes = [], [0, 0], [0.0] * len(choix)  # `pouce` : bords du curseur ; `clartes` : de chaque texte
        for nom in ("rail", "curseur"):
            self.create_image(0, 0, anchor="nw", tags=nom)
        for i, (_, symbole, _) in enumerate(self.choix):
            self.create_text(0, self.hauteur // 2, text=symbole, font=icone(11), tags=f"icone{i}")
            self.create_text(0, self.hauteur // 2, font=police(10, True), tags=f"mot{i}")
        self.bind("<Button-1>", lambda e: self.action(self._sous(e.x)))
        self.bind("<Motion>", lambda e: self._survoler(self._sous(e.x)))
        self.bind("<Leave>", lambda _: self._survoler(None))
        for touche, pas in (("<Left>", -1), ("<Right>", 1)):
            self.bind(touche, lambda _, pas=pas: self._avancer(pas))
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.bind(evenement, lambda _: self.after_idle(self.repeindre))
        self._mesurer()

    def nommer(self, cle, texte):
        for x in self.choix:
            if x[0] == cle and x[2] != texte:
                x[2] = texte
                self._mesurer()

    def choisir(self, cle):
        premier, self.choisi = self.choisi is None, cle
        if premier:
            self.pouce = self._bornes()
            self._glisser()
        else:
            animer(self, "pouce", self._bornes(), self._glisser)
        self._eclairer()

    def _avancer(self, pas):
        cles = [x[0] for x in self.choix]
        self.action(cles[(cles.index(self.choisi) + pas) % len(cles)])

    def _sous(self, x):
        return next((c[0] for c, bord in zip(self.choix, self.bords[1:]) if x < bord), self.choix[-1][0])

    def _survoler(self, cle):
        if cle != self.dessus:
            self.dessus = cle
            self._eclairer()

    def _eclairer(self):
        animer(self, "clartes", [float(cle in (self.choisi, self.dessus)) for cle, _, _ in self.choix], self._colorer, VITE)

    def _bornes(self):
        i = next((i for i, x in enumerate(self.choix) if x[0] == self.choisi), 0)
        return [self.bords[i] + self.px(self.CREUX), self.bords[i + 1] - self.px(self.CREUX)]

    def _mesurer(self):
        px, self.bords = self.px, [0]
        lettres = polices.Font(self, police(10, True))
        for i, (_, symbole, texte) in enumerate(self.choix):
            mot, marque = lettres.measure(texte), px(22) if symbole else 0
            debut, large = self.bords[-1], self.largeur // len(self.choix) if self.largeur else mot + marque + px(28)
            self.bords.append(debut + large)
            self.itemconfigure(f"mot{i}", text=texte)
            self.coords(f"mot{i}", debut + (large + marque) // 2, self.hauteur // 2)
            self.coords(f"icone{i}", debut + (large - mot) // 2, self.hauteur // 2)
        self.configure(width=self.bords[-1])
        mouvement.arreter(self, "pouce")
        self.pouce = self._bornes()
        self.repeindre()

    def repeindre(self):
        c, l, h, r = COULEURS, self.bords[-1], self.hauteur, self.px(RAYON)
        plan = Planche(l, h, self["bg"])
        plan.rectangle(0, 0, l, h, r, c["rail"])
        if self.focus_get() is self:
            plan.contour(0, 0, l, h, r, c["accent"], self.px(2))
        self.rail, self.photo = plan.vers(self.rail), None
        self.itemconfigure("rail", image=self.rail)
        self._glisser()
        self._colorer()

    def _glisser(self):
        """Le curseur n'est redessiné que si sa largeur change."""
        gauche, droite = map(round, self.pouce)
        creux, c = self.px(self.CREUX), COULEURS
        l, h, r = (droite - gauche) // 4 * 4, self.hauteur - 2 * creux, self.px(RAYON) - creux
        if self.choisi is None or l < 8:
            return
        if not self.photo or self.photo.width() != l:
            plan = Planche(l, h, c["rail"])
            plan.rectangle(0, 0, l, h, r, melange(c["rail"], c["texte"], 0.14))
            plan.rectangle(0.8, 0.8, l - 1.6, h - 1.6, r - 0.8, c["curseur"])
            self.photo = plan.vers()
            self.itemconfigure("curseur", image=self.photo)
        self.coords("curseur", gauche + (droite - gauche - l) // 2, creux)

    def _colorer(self):
        for i, clarte in enumerate(self.clartes):
            teinte = melange(COULEURS["doux"], COULEURS["texte"], clarte)
            self.itemconfigure(f"mot{i}", fill=teinte)
            self.itemconfigure(f"icone{i}", fill=teinte)


class Infobulle:
    """Le nom de ce qui est sous la souris, à sa droite. D'une ligne à la suivante, elle glisse au lieu de clignoter."""

    def __init__(self, x):
        self.x, self.bulle, self.minuteur = x, None, None
        fenetre = x.winfo_toplevel()
        fenetre.bind("<Unmap>", lambda e: e.widget is fenetre and self.cacher(), add="+")  # Alt+F4, la souris dessus

    def montrer(self, texte, x, y, delai=80):
        """`x`, `y` : milieu de son bord gauche, à l'écran."""
        if self.minuteur:
            self.x.after_cancel(self.minuteur)
        self.minuteur = None if self.bulle else self.x.after(delai, lambda: self._ouvrir(texte, x, y))
        if self.bulle:
            self.mot.configure(text=texte)
            self.bulle.update_idletasks()
            animer(self.bulle, "ou", [x, y - self.bulle.winfo_reqheight() // 2], self.bulle.dessiner, VITE)

    def _ouvrir(self, texte, x, y):
        c, px = COULEURS, self.x.px
        self.minuteur, self.bulle = None, (b := tk.Toplevel(self.x, bg=c["texte"]))
        b.withdraw()
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        self.mot = tk.Label(b, text=texte, font=police(9), fg=c["fond"], bg=c["texte"], bd=0, justify="left", padx=px(10), pady=px(6))
        self.mot.pack()
        b.update_idletasks()
        mouvement.poser_bulle(b, x, y - b.winfo_reqheight() // 2, -px(6), 0, VITE)

    def cacher(self):
        if self.minuteur:
            self.x.after_cancel(self.minuteur)
            self.minuteur = None
        if self.bulle:
            mouvement.retirer_bulle(self.bulle)
            self.bulle = None


def logo(cote, panne=False):
    """Le logo, repris de l'icône de l'app : la plus grande de ses tailles qui tient dans `cote` points."""
    octets = (demarrage.ICONE_PANNE if panne else demarrage.ICONE).read_bytes()
    tailles = (struct.unpack_from("<B7xII", octets, 6 + 16 * i) for i in range(octets[4]))  # côté, poids, début ; 0 pour 256
    _, poids, debut = max(t for t in tailles if 0 < t[0] <= cote)
    return tk.PhotoImage(data=octets[debut : debut + poids])


class EnTete(tk.Canvas):
    """Le bouton qui réduit ou déplie le menu, au-dessus de ses lignes."""

    HAUTEUR, BOUTON = 40, 36
    PREVOIR_MS = 40  # une souris qui ne fait que passer ne compte pas

    def __init__(self, parent, px, action, aides):
        """`aides` : ce que fait le bouton, menu déplié puis réduit."""
        super().__init__(parent, bg=parent["bg"], width=px(self.HAUTEUR), height=px(self.HAUTEUR), highlightthickness=0, takefocus=True)
        self.px, self.action, self.aides, self.photo, self.infobulle = px, action, aides, None, Infobulle(self)
        self.pli, self.prevoir = False, None  # `prevoir()` : appelé quand la souris arrive sur le bouton, pour que le clic n'attende rien
        self.clair = self.appui = 0.0  # bouton sous la souris ; enfoncé
        self.dessus = False
        self.create_image(px(self.HAUTEUR) // 2, px(self.HAUTEUR) // 2, tags="bouton")
        self.tag_bind("bouton", "<Enter>", lambda _: self._survoler(True))
        self.tag_bind("bouton", "<Leave>", lambda _: self._survoler(False))
        self.tag_bind("bouton", "<ButtonPress-1>", lambda _: self._agir())
        for touche in ("<Return>", "<space>"):
            self.bind(touche, lambda _: self._agir())
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.bind(evenement, lambda _: self.after_idle(self.repeindre))
        self.bind("<ButtonRelease-1>", lambda _: animer(self, "appui", 0.0, self.repeindre, VITE))
        self.bind("<Configure>", lambda _: self.repeindre())
        self.bind("<Unmap>", lambda _: self.infobulle.cacher())

    def plier(self, pli):
        self.pli = pli
        self.repeindre()

    def _agir(self):
        self.infobulle.cacher()
        animer(self, "appui", 1.0, self.repeindre, APPUI)
        self.action()

    def _survoler(self, dessus):
        self.configure(cursor="hand2" if dessus else "")
        self.dessus = dessus
        animer(self, "clair", float(dessus), self.repeindre, VITE)
        if dessus and self.prevoir:
            self.after(self.PREVOIR_MS, lambda: self.dessus and not self.appui and self.prevoir())
        if dessus:
            self.infobulle.montrer(self.aides[self.pli], self.winfo_rootx() + self.winfo_width() + self.px(10), self.winfo_rooty() + self.px(self.HAUTEUR) // 2, 400)
        else:
            self.infobulle.cacher()

    def repeindre(self):
        """Une fenêtre et son volet de gauche. Sous la souris, le volet montre déjà ce que le clic va faire."""
        c, px, cote = COULEURS, self.px, -(-self.px(self.BOUTON) // 4) * 4
        plan, creux, encre = Planche(cote, cote, self["bg"]), px(2) * 0.75 * self.appui, melange(c["doux"], c["texte"], self.clair)
        if self.clair:
            plan.rectangle(creux, creux, cote - 2 * creux, cote - 2 * creux, px(PETIT), melange(c["menu"], c["texte"], 0.09 * self.clair))
        if self.focus_get() is self:
            plan.contour(0, 0, cote, cote, px(PETIT), c["accent"], px(2))
        l, h = px(18), px(16)
        x, y = (cote - l) / 2, (cote - h) / 2
        volet = x + l * (0.30 + 0.08 * self.clair if self.pli else 0.38 - 0.08 * self.clair)
        plan.contour(x, y, l, h, px(4), encre, px(3) / 2)
        plan.traits([(volet, y + px(1), volet, y + h - px(1), encre, 1)], px(3) / 2)
        self.photo = plan.vers(self.photo)
        self.itemconfigure("bouton", image=self.photo)


class BoutonsFenetre(tk.Canvas):
    """Réduire, agrandir et fermer la fenêtre, en haut à droite. La souris, c'est cadre.py qui la suit."""

    LARGEUR, COTE = 44, 34

    def __init__(self, parent, px, cadre):
        super().__init__(parent, bg=parent["bg"], width=3 * cadre.bouton, height=cadre.haut, highlightthickness=0)
        self.px, self.cadre, self.photos = px, cadre, {}
        self.fermer = self.agrandir = self.reduire = 0.0  # sous la souris
        for i, nom in enumerate(("reduire", "agrandir", "fermer")):
            x = cadre.bouton * i + cadre.bouton // 2
            self.create_image(x, cadre.haut // 2, tags=f"fond {nom}")
            self.create_text(x, cadre.haut // 2, font=icone(8), tags=f"signe {nom}")
        self.repeindre()
        cadre.peindre_sur(self)
        self.bind("<Expose>", lambda _: self._suivre())

    def _suivre(self):
        for nom in ("reduire", "agrandir", "fermer"):
            but = float(self.cadre.survol == nom)
            if but != getattr(self, nom):
                animer(self, nom, but, self.repeindre, VITE)
        etat = self.cadre.actif, self.cadre.agrandie, self.cadre.appui
        if etat != self.etat:
            self.repeindre()

    def repeindre(self):
        c, px, cote = COULEURS, self.px, -(-self.px(self.COTE) // 4) * 4
        self.etat = actif, agrandie, appui = self.cadre.actif, self.cadre.agrandie, self.cadre.appui
        for nom, signe in (("reduire", "\ue921"), ("agrandir", "\ue923" if agrandie else "\ue922"), ("fermer", "\ue8bb")):
            clair, rouge = getattr(self, nom), nom == "fermer"
            plan, creux = Planche(cote, cote, self["bg"]), px(2) * 0.75 * (appui == nom)
            if clair:
                plaque = melange(self["bg"], "#c42b1c", clair) if rouge else melange(self["bg"], c["texte"], 0.09 * clair)
                plan.rectangle(creux, creux, cote - 2 * creux, cote - 2 * creux, px(PETIT), plaque)
            self.photos[nom] = plan.vers(self.photos.get(nom))
            self.itemconfigure(f"fond&&{nom}", image=self.photos[nom])
            encre = c["texte"] if actif else melange(self["bg"], c["doux"], 0.7)
            self.itemconfigure(f"signe&&{nom}", text=signe, fill=melange(encre, "#ffffff" if rouge else c["texte"], clair))


class Menu(tk.Canvas):
    """Les lignes du menu de gauche, par groupes. Réduit, il ne reste que les icônes, et le nom se lit à côté quand la souris passe dessus.

    Une seule plaque montre la ligne choisie : elle glisse de l'une à l'autre. Au clavier : les flèches, puis Entrée."""

    glisse = 8  # le bout de la plaque ; voir mouvement.plier()

    LIGNE, ECART, GROUPE = 36, 2, 28
    VALIDE_MS = 1600  # la coche verte, avant de s'effacer
    TRACER = 0.6  # secondes : l'icône de l'écran qu'on ouvre se dessine

    def __init__(self, parent, px, groupes, action):
        """`groupes` : [(titre ou "", [(clé, icône, nom)])]."""
        super().__init__(parent, bg=parent["bg"], width=1, highlightthickness=0, takefocus=True)
        self.px, self.action, self.infobulle = px, action, Infobulle(self)
        self.eteints = set()  # les clés dont l'icône est barrée
        self.analyses = {}  # clé : l'attente avant d'effacer sa coche, ou None tant que ça tourne. Leurs trois valeurs animées sont dans "vu:clé", "part:clé" et "coche:clé"
        self.lignes, self.titres = {}, []  # clé : [haut, icône, nom, couleur de l'icône ou None] ; (haut, numéro, numéro du trait) de chaque titre
        self.photos, self.montres = {}, {}  # ce qui est à l'écran : seul ce qui change est redessiné, même à 165 images par seconde
        self.choisi = self.survole = self.vise = None
        self.formee, self.trace = None, 1.0  # la clé dont l'icône est en train de se dessiner, et où elle en est
        self.pli = False
        self.force = self.haut = self.lueur = self.haut_lueur = self.appui = 0.0
        for plaque in ("survol", "choix", "clavier"):
            self.create_image(0, 0, anchor="nw", tags=plaque)
        y = 0
        for titre, lignes in groupes:
            if titre:
                milieu = y + px(self.GROUPE) // 2
                self.titres.append((milieu, self.create_text(px(8), milieu, text=titre, font=police(9), anchor="w"), self.create_line(px(12), milieu, px(28), milieu, width=px(1), state="hidden")))
                y += px(self.GROUPE)
            for cle, symbole, nom in lignes:
                milieu = y + px(self.LIGNE) // 2
                self.create_text(px(20), milieu, font=icone(12), tags=f"i:{cle}")
                d = px(8)
                for trait, largeur in (("vide", 5), ("barre", 2)):  # la barre, et un vide autour qui la détache de l'icône
                    self.create_line(px(20) - d, milieu - d, px(20) + d, milieu + d, width=px(largeur), capstyle="round", state="hidden", tags=f"{trait}:{cle}")
                self.create_text(px(44), milieu, anchor="w", tags=f"n:{cle}")
                self.lignes[cle] = [y, symbole, nom, None]
                y += px(self.LIGNE + self.ECART)
        self.configure(height=y)
        self.bind("<Motion>", lambda e: self._survoler(self._sous(e.y)))
        self.bind("<Leave>", lambda _: self._survoler(None))
        self.bind("<ButtonPress-1>", self._cliquer)
        self.bind("<ButtonRelease-1>", lambda _: animer(self, "appui", 0.0, self.repeindre, VITE))
        for touche, pas in (("<Up>", -1), ("<Down>", 1)):
            self.bind(touche, lambda _, pas=pas: self._viser(pas))
        for touche in ("<Return>", "<space>"):
            self.bind(touche, lambda _: self.vise and self.action(self.vise))
        for evenement, pas in (("<FocusIn>", 0), ("<FocusOut>", None)):
            self.bind(evenement, lambda _, pas=pas: self._viser(pas))
        self.bind("<Configure>", lambda _: self.repeindre())
        self.bind("<Unmap>", lambda _: self.infobulle.cacher())

    def choisir(self, cle):
        """La ligne de l'écran ouvert ; None s'il n'est pas dans ce menu."""
        avant, self.choisi = self.choisi, cle if cle in self.lignes else None
        if self.choisi:
            if not avant and not self.force:  # rien n'était choisi : elle apparaît sur place
                self.haut = self.lignes[cle][0]
            animer(self, "haut", self.lignes[cle][0], self.repeindre, LENT)
        animer(self, "force", float(bool(self.choisi)), self.repeindre)
        self.repeindre()
        if self.choisi != avant:
            self._former(self.choisi)

    def _former(self, cle):
        """L'icône de l'écran qu'on ouvre se dessine une fois, puis ne bouge plus."""
        if self.formee:
            mouvement.arreter(self, "trace")
            self._figer()
        if cle and mouvement.permis(self):
            self.formee, self.trace = cle, 0.0
            self.itemconfigure(f"i:{cle}", state="hidden")
            self.create_image(self.coords(f"i:{cle}"), tags="trace")
            self.tag_lower("trace", f"vide:{cle}")  # si elle est barrée, la barre reste devant
            animer(self, "trace", 1.0, self._tracer, self.TRACER, self._figer, mouvement.regulier)

    def _tracer(self):
        numero = f"i:{self.formee}"
        ecrite, police = self.montres[numero], polices.Font(self, font=icone(12))
        dessin = traceur.dessiner(ecrite["text"], police.actual("family"), round(12 * self.tk.call("tk", "scaling")), police.metrics("linespace"), ecrite["fill"], self.trace)
        if dessin:
            self.photos["trace"] = tk.PhotoImage(master=self, data=dessin)
            self.itemconfigure("trace", image=self.photos["trace"])

    def _figer(self):
        self.itemconfigure(f"i:{self.formee}", state="normal")
        self.delete("trace")
        self.photos.pop("trace", None)
        self.formee = None

    def changer(self, cle, symbole=None, nom=None, couleur=None):
        """`couleur` : le nom de celle de l'icône, quand quelque chose ne va pas."""
        ligne = self.lignes[cle]
        neuve = [ligne[0], symbole or ligne[1], nom or ligne[2], couleur]
        if neuve != ligne:
            self.lignes[cle] = neuve
            self.repeindre()

    def eteindre(self, cle, oui):
        """Barre l'icône en rouge : l'utilisateur a éteint cet écran."""
        (self.eteints.add if oui else self.eteints.discard)(cle)
        for trait in ("vide", "barre"):
            self.itemconfigure(f"{trait}:{cle}", state="normal" if oui else "hidden")
        self.repeindre()

    # ---- ce qui tourne sur un écran qu'on ne regarde pas

    def analyser(self, cle, part):
        """Un petit cercle, au bout de sa ligne, montre où en est l'analyse."""
        if cle not in self.analyses or self.analyses[cle]:  # nouvelle, ou relancée pendant que la coche se montrait
            self.oublier(cle)
            self.create_image(0, 0, tags=f"a:{cle}")
            for nom, valeur in (("vu", 0.0), ("part", part), ("coche", 0.0)):
                setattr(self, f"{nom}:{cle}", valeur)
            self.analyses[cle] = None
            animer(self, f"vu:{cle}", 1.0, lambda: self._cercler(cle), NORMAL)
        if abs(part - getattr(self, f"part:{cle}")) > 1 / 60:  # moins, ça ne se verrait pas : entre deux pas, plus rien ne tourne
            animer(self, f"part:{cle}", part, lambda: self._cercler(cle), VITE)

    def valider(self, cle):
        """Elle est finie : le cercle se remplit, devient une coche verte, puis s'efface."""
        if self.analyses.get(cle, 1) is None:
            self.analyses[cle] = self.after(self.VALIDE_MS, self.retirer, cle)
            animer(self, f"part:{cle}", 1.0, lambda: self._cercler(cle), VITE, lambda: animer(self, f"coche:{cle}", 1.0, lambda: self._cercler(cle), LENT))

    def retirer(self, cle):
        if cle in self.analyses:
            animer(self, f"vu:{cle}", 0.0, lambda: self._cercler(cle), NORMAL, lambda: self.oublier(cle))

    def oublier(self, cle):
        if cle in self.analyses:
            if attente := self.analyses.pop(cle):
                self.after_cancel(attente)
            for nom in ("vu", "part", "coche"):
                mouvement.arreter(self, f"{nom}:{cle}")
            self.delete(f"a:{cle}")
            for x in (self.photos, self.montres):
                x.pop(f"a:{cle}", None)

    def _derriere(self, haut):
        """La couleur de cette ligne, sous la souris ou choisie."""
        ligne = self.px(self.LIGNE)
        choisie, survolee = (force * max(0.0, 1 - abs(ou - haut) / ligne) for force, ou in ((self.force, self.haut), (self.lueur, self.haut_lueur)))
        return melange(COULEURS["menu"], COULEURS["texte"], max(0.11 * choisie, 0.05 * survolee))

    def _cercler(self, cle):
        if cle not in self.analyses:
            return
        c, px, haut, nom = COULEURS, self.px, self.lignes[cle][0], f"a:{cle}"
        vu, part, coche = (getattr(self, f"{x}:{cle}") for x in ("vu", "part", "coche"))
        cote, fond = px(12 if self.pli else 16) // 4 * 4 + 4, self._derriere(haut)
        dessin = cote, fond, round(vu, 2), round(part, 3), round(coche, 2), c["accent"], c["ok"]
        if self.montres.get(nom) != dessin:
            self.montres[nom] = dessin
            plan, milieu, trait = Planche(cote, cote, fond), cote / 2, cote * 0.13
            r = (milieu - trait / 2 - 1) * (0.5 + 0.5 * vu) * (1 + 0.1 * math.sin(math.pi * coche))
            teinte = melange(fond, melange(c["accent"], c["ok"], min(1.0, 2 * coche)), vu)
            plan.cercle(milieu, milieu, r, melange(fond, c["texte"], 0.18 * vu), trait)
            n = max(1, round(40 * part))
            points = [(milieu + r * math.sin(math.tau * part * k / n), milieu - r * math.cos(math.tau * part * k / n)) for k in range(n + 1)]
            plan.traits([(*points[k], *points[k + 1], teinte, 1) for k in range(n)], trait)
            if coche:
                plan.disque(milieu, milieu, (r + trait / 2) * min(1.0, 1.6 * coche), teinte)
                trace = max(0.0, 2 * coche - 1)  # une fois le rond plein, la coche se trace
                (xa, ya), (xb, yb), (xc, yc) = ((milieu + (x - 0.5) * 2 * r, milieu + (y - 0.5) * 2 * r) for x, y in ((0.27, 0.52), (0.43, 0.68), (0.74, 0.34)))
                if trace:
                    debut, suite = min(1.0, 3 * trace), max(0.0, 1.5 * trace - 0.5)
                    points = [(xa, ya), (melange(xa, xb, debut), melange(ya, yb, debut)), *([(melange(xb, xc, suite), melange(yb, yc, suite))] if suite else [])]
                    plan.courbe(points, melange(fond, c["sur_accent"], vu), cote * 0.11)
            self.photos[nom] = plan.vers(self.photos.get(nom))
            self.itemconfigure(nom, image=self.photos[nom])
        milieu = haut + px(self.LIGNE) // 2
        self.coords(nom, *((px(31), milieu - px(9)) if self.pli else (self.winfo_width() - px(20), milieu)))

    def plier(self, pli):
        self.pli = pli
        for x in (*(numero for _, numero, _ in self.titres), *(f"n:{cle}" for cle in self.lignes)):
            self.itemconfigure(x, state="hidden" if pli else "normal")
        for *_, trait in self.titres:  # réduit, un trait garde la place du titre
            self.itemconfigure(trait, state="normal" if pli else "hidden")
        self.repeindre()

    def _sous(self, y):
        return next((cle for cle, (haut, *_) in self.lignes.items() if haut <= y < haut + self.px(self.LIGNE + self.ECART)), None)

    def _cliquer(self, e):
        if cle := self._sous(e.y):
            self.infobulle.cacher()
            animer(self, "appui", 1.0, self.repeindre, APPUI)
            self.action(cle)

    def _survoler(self, cle):
        if cle == self.survole:
            return
        avant, self.survole = self.survole, cle
        self.configure(cursor="hand2" if cle else "")
        if cle:
            if not avant and not self.lueur:
                self.haut_lueur = self.lignes[cle][0]
            animer(self, "haut_lueur", self.lignes[cle][0], self.repeindre, VITE)
        animer(self, "lueur", float(bool(cle)), self.repeindre, VITE)
        if cle and self.pli:
            self.infobulle.montrer(self.lignes[cle][2] + " (désactivé)" * (cle in self.eteints), self.winfo_rootx() + self.winfo_width() + self.px(10), self.winfo_rooty() + self.lignes[cle][0] + self.px(self.LIGNE) // 2)
        else:
            self.infobulle.cacher()

    def _viser(self, pas):
        cles = list(self.lignes)
        self.vise = None if pas is None else cles[max(0, min(len(cles) - 1, (cles.index(self.vise or self.choisi or cles[0])) + pas))]
        self.repeindre()

    def _plaque(self, nom, haut, *dessin):
        """Pose à cette hauteur une plaque de la taille d'une ligne : (largeur, fond, retrait, couleur, couleur du contour)."""
        if self.montres.get(nom) != dessin:
            self.montres[nom] = dessin
            l, fond, creux, couleur, contour = dessin
            h, r = self.px(self.LIGNE), self.px(PETIT)
            plan = Planche(l, h, fond)
            plan.rectangle(creux, creux, l - 2 * creux, h - 2 * creux, r, couleur)
            if contour:
                plan.contour(0, 0, l, h, r, contour, self.px(2))
            self.photos[nom] = plan.vers(self.photos.get(nom))
            self.itemconfigure(nom, image=self.photos[nom])
        if self.montres.get((nom, "haut")) != round(haut):
            self.montres[nom, "haut"] = round(haut)
            self.coords(nom, 0, round(haut))

    def _ecrire(self, numero, **options):
        if self.montres.get(numero) != options:
            self.montres[numero] = options
            self.itemconfigure(numero, **options)

    def repeindre(self):
        c, px, l, fond = COULEURS, self.px, self.winfo_width() // 4 * 4, self["bg"]
        if l < px(36) // 4 * 4:
            return
        ligne, loin = px(self.LIGNE), -2 * px(self.LIGNE)
        for nom, haut, force, teinte in (("survol", self.haut_lueur, self.lueur, 0.05), ("choix", self.haut, self.force, 0.11)):
            creux = px(2) * 0.75 * self.appui if self.survole and abs(haut - self.lignes[self.survole][0]) < 1 else 0
            self._plaque(nom, haut if force else loin, l, fond, creux, melange(c["menu"], c["texte"], teinte * force), None)
        vise = self.vise if self.vise and self.focus_get() is self else None
        self._plaque("clavier", self.lignes[vise][0] if vise else loin, l, fond, 0, melange(c["menu"], c["texte"], 0.11 if vise == self.choisi else 0.0), c["accent"])
        for _, titre, trait in self.titres:
            self._ecrire(titre, fill=c["doux"])
            self._ecrire(trait, fill=c["trait"])
        for cle, (haut, symbole, nom, couleur) in self.lignes.items():
            pres = self.force * max(0.0, 1 - abs(self.haut - haut) / ligne)
            clair = max(pres, self.lueur * max(0.0, 1 - abs(self.haut_lueur - haut) / ligne))
            self._ecrire(f"i:{cle}", text=symbole, fill=c[couleur] if couleur else melange(melange(c["doux"], c["texte"], clair), c["accent"], pres))
            if cle in self.eteints:
                self._ecrire(f"vide:{cle}", fill=self._derriere(haut))
                self._ecrire(f"barre:{cle}", fill=ROUGE)
            self._ecrire(f"n:{cle}", text=nom, font=police(9 if "\n" in nom else 10, cle == self.choisi), fill=melange(c["doux"], c["texte"], clair))
            self._cercler(cle)


class Barre(tk.Canvas):
    """Où en est une zone qui défile : un trait fin au bord de la page, qui se montre quand elle bouge, puis s'efface. Sous la souris, il s'élargit et se tire."""

    LARGE, REPOS_MS = 12, 900

    def __init__(self, parent, px, aller, page):
        """`aller(part)` : met ce point du contenu en haut ; `page(sens)` : avance ou recule d'un écran."""
        super().__init__(parent, bg=parent["bg"], width=px(self.LARGE), highlightthickness=0)
        self.px, self.aller, self.page = px, aller, page
        self.haut, self.bas = 0.0, 1.0
        self.force = self.epais = 0.0  # visible ; élargie
        self.dessus, self.tire, self.repos = False, None, None
        self.photo = self.dessinee = None
        self.create_image(0, 0, anchor="nw", tags="trait")
        self.bind("<Configure>", lambda _: self.repeindre())
        self.bind("<Enter>", lambda _: self._survoler(True))
        self.bind("<Leave>", lambda _: self._survoler(False))
        self.bind("<ButtonPress-1>", self._presser)
        self.bind("<B1-Motion>", self._tirer)
        self.bind("<ButtonRelease-1>", self._lacher)

    def destroy(self):
        if self.repos:
            self.after_cancel(self.repos)
        super().destroy()

    def set(self, haut, bas):
        """Appelé par la zone, comme une barre de tkinter."""
        self.haut, self.bas = float(haut), float(bas)
        self.repeindre()

    def montrer(self):
        if self.bas - self.haut >= 1:
            return
        tk.Misc.lift(self)
        if self.force < 1:
            animer(self, "force", 1.0, self.repeindre, VITE)
        if self.repos:
            self.after_cancel(self.repos)
        self.repos = self.after(self.REPOS_MS, self._effacer)

    def _effacer(self):
        self.repos = None
        if not self.dessus and not self.tire:
            animer(self, "force", 0.0, self.repeindre, LENT)

    def _survoler(self, dessus):
        self.dessus = dessus
        self.montrer()
        animer(self, "epais", float(dessus or bool(self.tire)), self.repeindre, VITE)

    def _presser(self, e):
        y0, y1 = self._bouts()
        if y0 <= e.y <= y1:
            self.tire = e.y - y0, y1 - y0
        else:
            self.page(1 if e.y > y1 else -1)

    def _tirer(self, e):
        if self.tire:
            ecart, long = self.tire
            course = max(1, self.winfo_height() - long)
            self.aller(max(0.0, min(1.0, (e.y - ecart) / course)) * (1 - (self.bas - self.haut)))

    def _lacher(self, _):
        self.tire = None
        self._survoler(self.dessus)

    def _bouts(self):
        """Le haut et le bas du trait : jamais trop court pour être attrapé."""
        h, part = self.winfo_height(), self.bas - self.haut
        long = min(h, max(self.px(36), round(h * part)))
        y0 = round((h - long) * self.haut / (1 - part)) if part < 1 else 0
        return y0, y0 + long

    def repeindre(self):
        y0, y1 = self._bouts()
        l, h = self.winfo_width() // 4 * 4, y1 - y0
        if l < 4 or h < 4 or not self.force or self.bas - self.haut >= 1:
            if self.dessinee:
                self.dessinee = self.photo = None
                self.itemconfigure("trait", image="")
            return
        teinte = melange(self["bg"], COULEURS["texte"], (0.34 + 0.14 * self.epais) * self.force)
        voulue = l, h, teinte, self.epais
        if voulue != self.dessinee:
            large, plan = self.px(3) + self.px(4) * self.epais, Planche(l, h, self["bg"])
            plan.rectangle(l - self.px(3) - large, 0, large, h, large / 2, teinte)
            self.photo, self.dessinee = plan.vers(self.photo if self.dessinee and self.dessinee[:2] == (l, h) else None), voulue
            self.itemconfigure("trait", image=self.photo)
        self.coords("trait", 0, y0)


class Defilant(tk.Frame):
    """Zone qui défile à la molette ; ses textes suivent la largeur de la fenêtre. Sa barre se pose par-dessus, au bord droit de `page`, sans prendre de place."""

    def __init__(self, parent, px, c, page=None):
        super().__init__(parent, bg=c["fond"])
        self.toile = tk.Canvas(self, bg=c["fond"], highlightthickness=0)
        self.haut = 0.0  # où en est un défilement en cours
        self.page = page or parent
        self.barre = Barre(self.page, px, self._tirer, lambda sens: self.molette(-8 * sens))
        self.toile.configure(yscrollcommand=self.barre.set)
        self.bind("<Configure>", lambda _: self._poser_la_barre())
        self.bind("<Unmap>", lambda _: self.barre.place_forget())
        self.bind("<Map>", lambda _: self._poser_la_barre())
        self.toile.pack(side="left", fill="both", expand=True)
        self.contenu = tk.Frame(self.toile, bg=c["fond"])
        self.interieur = self.toile.create_window(0, 0, window=self.contenu, anchor="nw")
        self.contenu.bind("<Configure>", lambda _: self.toile.configure(scrollregion=self.toile.bbox("all")))
        self.toile.bind("<Configure>", self._elargir)
        self.textes = {}  # étiquette : (largeur prise par le reste, part de la largeur où elle tient)

    def destroy(self):
        self.barre.destroy()  # elle est posée sur la page, qui peut rester
        super().destroy()

    def _poser_la_barre(self):
        if self.winfo_ismapped():
            haut = self.winfo_rooty() - self.page.winfo_rooty()
            self.barre.place(relx=1, x=0, y=haut, anchor="ne", height=self.winfo_height())
            tk.Misc.lift(self.barre)

    def _tirer(self, part):
        mouvement.arreter(self, "haut")
        self.toile.yview_moveto(part)
        mouvement.peindre(self.toile)

    def _elargir(self, e):
        self.toile.itemconfigure(self.interieur, width=e.width)
        self.textes = {x: y for x, y in self.textes.items() if x.winfo_exists()}  # un panneau refermé a emporté les siens
        for texte in self.textes:
            self._couper(texte, e.width)

    def _couper(self, texte, largeur):
        reserve, part = self.textes[texte]
        texte.configure(wraplength=max(120, round(largeur * part) - reserve))

    def suivre(self, texte, reserve, part=1):
        self.textes[texte] = reserve, part
        self._couper(texte, self.toile.winfo_width())

    def vider(self):
        self.textes = {}
        for x in self.contenu.winfo_children():
            x.destroy()
        self.toile.yview_moveto(0)

    def defiler(self, y):
        """Met ce point du contenu tout en haut, même si sa hauteur vient de changer."""
        self.update_idletasks()
        haut = max(1, self.contenu.winfo_reqheight())
        self.toile.configure(scrollregion=(0, 0, self.toile.winfo_width(), haut))
        self.toile.yview_moveto(y / haut)

    def molette(self, crans):
        """`crans` : une fraction, avec un pavé tactile. Plusieurs crans de suite s'ajoutent."""
        visible, total = self.toile.winfo_height(), max(1, self.contenu.winfo_height())
        if total <= visible:
            return
        ici = self.toile.canvasy(0)
        depart = self.vers if mouvement.en_route(self, "haut") else ici
        self.haut, self.vers = ici, max(0, min(total - visible, depart - crans * visible / 8))
        self.barre.montrer()

        def avancer():
            self.toile.yview_moveto(self.haut / total)
            mouvement.peindre(self.toile)

        animer(self, "haut", self.vers, avancer, LENT)


class Bandeau(Panneau):
    """Ce que cet écran ne peut pas montrer sans l'accord de Windows, et le bouton pour l'obtenir. `nom` : celui du bouton ; `action` : sinon, ouvrir l'accès complet."""

    def __init__(self, parent, app, manque="", nom="Débloquer", action=None):
        px, c = app.px, app.c
        super().__init__(parent, px)
        self.manque, self.nom = manque, nom
        tk.Label(self, text="\ue72e", font=icone(13), fg=c["texte"], bg=c["carte"], bd=0).pack(side="left", padx=(px(18), px(12)))
        self.bouton = app.bouton(self, nom, action or app.debloquer, principal=True)
        self.bouton.pack(side="right", padx=px(14), pady=px(10))
        self.texte = app.texte(self, manque, 10, fond="carte")
        self.texte.pack(side="left", fill="x", expand=True)
        self.texte.bind("<Configure>", lambda e: self.texte.configure(wraplength=e.width))

    def suivre(self, etat):
        attente = etat == droits.ATTENTE
        texte = {
            droits.ATTENTE: "Windows te demande ton accord dans une autre fenêtre.",
            droits.REFUSE: "Tu n'as pas donné ton accord : rien n'a changé.",
            droits.ECHEC: "Windows n'a pas pu garder l'accès complet. Réessaie : il durera jusqu'à ce que tu fermes Vigie.",
        }.get(etat, self.manque)
        self.texte.configure(text=texte)
        self.bouton.activer(not attente, "En attente…" if attente else "Réessayer" if etat in (droits.REFUSE, droits.ECHEC) else self.nom)
