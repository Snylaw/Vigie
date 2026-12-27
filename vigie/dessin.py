"""Couleurs, lettres et pièces communes à tous les écrans.

Le parti pris est celui d'un instrument : un fond noir chaud, des chiffres fins, et une seule couleur
vive à la fois, qui signale ce qui ne va pas. Les formes lisses viennent de lisse.py. Seule l'attente est
animée, et les images sont rendues dès que la fenêtre se cache.
"""

import math
import time
import tkinter as tk
from collections import deque
from datetime import datetime
from tkinter import font as polices
from tkinter import ttk

import droits
from lisse import Planche
from moteur import ACCES, DNS, LIGNE, LOCAL, OK, OPERATEUR, classer, nombre
from programmes import INCONNU

RECENTES = 300  # mesures prises en compte dans les « max » et « perdues »
RONDS_PAR_RANGEE = 3  # disques côte à côte
TRAITS = 60  # par disque
FOND = "#151513"
COULEURS = {"fond": FOND, "carte": "#1e1d1a", "survol": "#2d2c28", "trait": "#2b2a26", "texte": "#f1eee6", "doux": "#a09c91", "ok": "#bfe3c6", "alerte": "#ff9d5c", "panne": "#ff5a48"}
_FAMILLES = {}


def melange(a, b, part):
    """Couleur entre `a` et `b` ; `part` 1 donne `b`."""
    x, y = (tuple(int(c[i : i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
    return "#" + "".join(f"{round(p + (q - p) * part):02x}" for p, q in zip(x, y))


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
    """Bouton arrondi. Éteint, il reste « normal » pour tkinter, qui sinon hachurerait son image."""

    def __init__(self, parent, px, texte, action, principal=False, largeur=0, hauteur=38):
        super().__init__(parent, text=texte, command=self._agir, font=police(10 if hauteur > 32 else 9, True), compound="center", relief="flat", bd=0, padx=0, pady=0, highlightthickness=0, bg=parent["bg"], activebackground=parent["bg"])
        self.px, self.action, self.principal, self.largeur, self.hauteur = px, action, principal, largeur, hauteur
        self.actif, self.dessus, self.photo = True, False, None
        for evenement, dessus in (("<Enter>", True), ("<Leave>", False)):
            self.bind(evenement, lambda _, dessus=dessus: self._survoler(dessus))
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.bind(evenement, lambda _: self.after_idle(self._peindre))
        self._peindre()

    def _agir(self):
        if self.actif and self.action:
            self.action()

    def _survoler(self, dessus):
        self.dessus = dessus
        self._peindre()

    def configure(self, cnf=None, **options):
        if "command" in options:
            self.action = options.pop("command")
        reponse = super().configure(cnf, **options) if cnf or options else None
        if "text" in options:
            self._peindre()
        return reponse

    def activer(self, oui, texte=None):
        self.actif = oui
        self.configure(text=texte or self["text"])

    def _peindre(self):
        c, px = COULEURS, self.px
        fond, encre = (c["texte"], c["fond"]) if self.principal else (c["survol"], c["texte"])
        if not self.actif:
            fond, encre = c["survol"], c["doux"]
        elif self.dessus:
            fond = melange(fond, encre, 0.14)
        l, h = max(self.largeur, polices.Font(self, self["font"]).measure(self["text"]) + px(self.hauteur - 2)), px(self.hauteur)
        plaque = Planche(l, h, self["bg"])
        if self.focus_get() is self:
            plaque.rectangle(0, 0, plaque.largeur, h, h / 2, c["ok"])
            plaque.rectangle(px(2), px(2), plaque.largeur - 2 * px(2), h - 2 * px(2), h / 2 - px(2), fond)
        else:
            plaque.rectangle(0, 0, plaque.largeur, h, h / 2, fond)
        self.photo = plaque.vers()
        super().configure(image=self.photo, fg=encre, activeforeground=encre, cursor="hand2" if self.actif else "")


class LeLien(tk.Label):
    """Un texte qui se clique."""

    def __init__(self, parent, px, texte, action, couleur="ok", fond=FOND):
        super().__init__(parent, text=texte, font=police(9), fg=COULEURS[couleur], bg=fond, bd=0, padx=0, pady=0, cursor="hand2", takefocus=True, highlightthickness=1, highlightbackground=fond, highlightcolor=COULEURS["ok"])
        self.couleur = couleur
        self.bind("<Enter>", lambda _: self.configure(fg=COULEURS["texte"]))
        self.bind("<Leave>", lambda _: self.configure(fg=COULEURS[couleur]))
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
        c, self.px, self.photo = COULEURS, px, None
        self.teinte = c["carte" if lecture else "survol"]
        self.create_image(0, 0, anchor="nw", tags="plaque")
        self.entree = tk.Entry(self, font=police(10), bg=self.teinte, readonlybackground=self.teinte, fg=c["texte"], insertbackground=c["texte"], selectbackground=c["ok"], selectforeground=FOND, relief="flat", bd=0, highlightthickness=0, state="readonly" if lecture else "normal")
        self.exemple = tk.Label(self.entree, text=exemple, font=police(10), bg=self.teinte, fg=c["doux"], bd=0, padx=px(1), pady=0, cursor="xterm")
        self.create_window(px(16), px(19), anchor="w", window=self.entree, tags="entree")
        for x in (self, self.exemple):
            x.bind("<Button-1>", lambda _: self.entree.focus_set())
        self.entree.bind("<KeyRelease>", lambda _: (self._montrer_exemple(), change()))
        self.entree.bind("<<Paste>>", lambda _: self.after_idle(lambda: (self._montrer_exemple(), change())))
        self.entree.bind("<Return>", lambda _: valider())
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.entree.bind(evenement, lambda _: self.after_idle(self._peindre))
        if lecture:
            self.entree.bind("<FocusIn>", lambda _: self.entree.selection_range(0, "end"), add=True)
        self.bind("<Configure>", lambda _: self._peindre())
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

    def _peindre(self):
        l, h = self.winfo_width(), self.px(38)
        if l < 40:
            return
        plan = Planche(l, h, FOND)
        plan.rectangle(0, 0, l, h, h / 2, self.teinte)
        if self.focus_get() is self.entree:
            plan.contour(0, 0, l, h, h / 2, COULEURS["ok"], self.px(2))
        self.photo = plan.vers()
        self.itemconfigure("plaque", image=self.photo)
        self.itemconfigure("entree", width=l - 2 * self.px(16))


class Coche(tk.Frame):
    """Une case à cocher et sa phrase : toute la ligne se clique."""

    def __init__(self, parent, px, action):
        super().__init__(parent, bg=FOND, cursor="hand2", takefocus=True, highlightthickness=1, highlightbackground=FOND, highlightcolor=COULEURS["ok"])
        self.px, self.coche, self.dessus, self.photo = px, False, False, None
        self.case = tk.Label(self, bg=FOND, bd=0, padx=0, pady=0)
        self.case.pack(side="left", anchor="n", padx=(px(1), px(9)), pady=px(3))
        self.texte = tk.Label(self, font=police(10), fg=COULEURS["texte"], bg=FOND, bd=0, padx=0, pady=px(2), anchor="w", justify="left")
        self.texte.pack(side="left")
        for x in (self, self.case, self.texte):
            x.bind("<Button-1>", lambda _: action())
        self.bind("<space>", lambda _: action())
        for evenement, dessus in (("<Enter>", True), ("<Leave>", False)):
            self.bind(evenement, lambda _, dessus=dessus: self._survoler(dessus))
        self._peindre()

    def _survoler(self, dessus):
        self.dessus = dessus
        self._peindre()

    def montrer(self, coche, texte):
        self.texte.configure(text=texte)
        if coche != self.coche:
            self.coche = coche
            self._peindre()

    def _peindre(self):
        px, c = self.px, COULEURS
        cote = -(-px(16) // 4) * 4
        plan = Planche(cote, cote, FOND)
        if self.coche:
            plan.rectangle(0, 0, cote, cote, cote * 0.3, melange(c["ok"], c["texte"], 0.5) if self.dessus else c["ok"])
            plan.courbe([(cote * x, cote * y) for x, y in ((0.27, 0.52), (0.43, 0.68), (0.74, 0.34))], FOND, cote * 0.12)
        else:
            plan.contour(0, 0, cote, cote, cote * 0.3, c["texte" if self.dessus else "doux"], cote * 0.09)
        self.photo = plan.vers()
        self.case.configure(image=self.photo)


class Champ(tk.Frame):
    """Le haut d'un écran : le verdict, coloré seulement quand quelque chose ne va pas."""

    TAILLES = (22, 20, 18, 16)

    def __init__(self, parent, px):
        super().__init__(parent, bg=FOND)
        self.px, self.etat = px, "doux"
        self.ligne = tk.Frame(self, bg=FOND)
        self.ligne.pack(fill="x", padx=px(28), pady=(px(26), px(18)))
        self.cote = tk.Frame(self.ligne, bg=FOND)
        self.cote.pack(side="right", anchor="n", padx=(px(20), 0), pady=(px(4), 0))
        textes = tk.Frame(self.ligne, bg=FOND)
        textes.pack(side="left", fill="x", expand=True)
        self.titre = self.texte(textes, lettre(self.TAILLES[0]))
        self.titre.pack(fill="x")
        self.detail = self.texte(textes, police(11), "doux")
        self.detail.pack(fill="x", pady=(px(3), 0))
        textes.bind("<Configure>", lambda e: self._ajuster(e.width))

    def texte(self, parent, lettres, couleur="texte"):
        return tk.Label(parent, font=lettres, fg=COULEURS[couleur], bg=FOND, anchor="w", justify="left", bd=0, padx=0, pady=0)

    def bouton(self, texte, action):
        return Bouton(self.cote, self.px, texte, action, principal=True)

    @property
    def accent(self):
        return COULEURS[self.etat]

    def dire(self, titre, detail, etat):
        self.etat = etat
        self.titre.configure(fg=self.accent if etat in ("alerte", "panne") else COULEURS["texte"])
        if titre != self.titre["text"]:
            self.titre.configure(text=titre)
            self._ajuster(self.titre.master.winfo_width())
        if detail != self.detail["text"]:
            self.detail.configure(text=detail)

    def _ajuster(self, largeur):
        """La plus grande taille qui tient sur une ligne ; sinon la plus petite, sur deux."""
        if largeur < 50:
            return
        texte = self.titre["text"]
        taille = next((t for t in self.TAILLES if polices.Font(self, lettre(t)).measure(texte) <= largeur), self.TAILLES[-1])
        self.titre.configure(font=lettre(taille), wraplength=largeur)
        self.detail.configure(wraplength=largeur)


class Rond(tk.Canvas):
    """Un tour de traits autour d'un nombre. Chaque seconde garde sa place : le point tourne et remplace les plus vieux."""

    TOUR = 180  # secondes
    VIDE = 7  # places laissées libres devant le point
    TITRE = 20  # taille du titre au centre

    def __init__(self, parent, px, **options):
        super().__init__(parent, bg=FOND, highlightthickness=0, **options)
        self.px = px
        self.planche = self.photo = self.vise = None
        self.traits = {}  # place : (part de 0 à 1, couleur, valeur montrée au survol)
        self.derniere = 0
        self.create_image(0, 0, tags="image")
        self.create_text(0, 0, anchor="w", tags="nombre")
        self.create_text(0, 0, anchor="sw", fill=COULEURS["doux"], tags="unite")
        self.create_text(0, 0, anchor="n", justify="center", tags="titre")
        self.create_text(0, 0, anchor="n", justify="center", fill=COULEURS["doux"], tags="detail")
        self.bind("<Configure>", lambda _: self.dessiner())
        self.bind("<Motion>", self._pointer)
        self.bind("<Leave>", lambda _: self._viser(None))

    def liberer(self):
        """Rend la mémoire des images : appelé quand le cadran ne se voit plus."""
        self.itemconfigure("image", image="")
        self.planche = self.photo = None

    def _rayon(self, part):
        return part * self.cote / 590

    def _point(self, place, rayon):
        angle = math.radians(place % self.TOUR * 360 / self.TOUR - 90)
        r, milieu = self._rayon(rayon), self.cote / 2
        return milieu + r * math.cos(angle), milieu + r * math.sin(angle)

    def dessiner(self):
        cote = min(self.winfo_width(), self.winfo_height()) // 4 * 4
        if cote < self.px(200):
            return
        self.cote, c = cote, COULEURS
        if not self.planche or self.planche.largeur != cote:
            self.planche, self.photo = Planche(cote, cote, FOND), None
        plan, milieu = self.planche, cote / 2
        plan.effacer(FOND)
        plan.disque(milieu, milieu, self._rayon(180), "#26251f", "#1a1917")
        for r in (235, 274):  # mi-hauteur et pleine hauteur
            plan.cercle(milieu, milieu, self._rayon(r), c["trait"])
        prises = {place % self.TOUR for place in self.traits}
        lignes = [(*self._point(i, 192), *self._point(i, 194), c["trait"], 1) for i in range(self.TOUR) if i not in prises]
        for place, (part, couleur, _) in self.traits.items():
            jeunesse = 1 - (self.derniere - place) / self.TOUR
            force = 0.25 + 0.75 * jeunesse if couleur == "ok" else 0.55 + 0.45 * jeunesse
            lignes.append((*self._point(place, 192), *self._point(place, 198 + 76 * part), c[couleur], force))
        plan.traits(lignes, self._rayon(3.4 * 180 / self.TOUR))
        if self.traits:
            plan.disque(*self._point(self.derniere, 183), max(self.px(3), self._rayon(5)), c["texte"])
        self.photo = plan.vers(self.photo)
        self.itemconfigure("image", image=self.photo)
        self.coords("image", self.winfo_width() // 2, self.winfo_height() // 2)
        self._ecrire()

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
        if not self.planche:
            return
        dx, dy = e.x - self.winfo_width() / 2, e.y - self.winfo_height() / 2
        if not self._rayon(180) <= math.hypot(dx, dy) <= self._rayon(285):
            self._viser(None)
            return
        place = round((math.degrees(math.atan2(dy, dx)) + 90) % 360 * self.TOUR / 360) % self.TOUR
        self._viser(next((x[2] for q, x in self.traits.items() if q % self.TOUR == place), None))

    def _viser(self, valeur):
        if valeur is not self.vise:
            self.vise = valeur
            if self.planche:
                self._ecrire()


class Cadran(Rond):
    """Les temps de réponse des 3 dernières minutes ; au centre, le dernier et le verdict."""

    PLEIN_MS = 200  # temps qui donne un trait de toute la hauteur

    def __init__(self, parent, px):
        super().__init__(parent, px)
        self.traces = deque(maxlen=self.TOUR - self.VIDE)  # (place, mesure)
        self.dit = ("Première mesure…", "Vigie interroge ta box et internet.", "doux", None)
        for nom, texte in (("duree", "3 dernières minutes"), ("plein", f"{self.PLEIN_MS} ms")):
            self.create_text(0, 0, anchor="sw", text=texte, font=police(9), fill=COULEURS["doux"], tags=nom)

    def ajouter(self, p):
        """À appeler pour chaque mesure, même fenêtre cachée."""
        place = 0
        if self.traces:
            derniere, avant = self.traces[-1]
            place = derniere + max(1, round(p.t - avant.t))
        self.traces.append((place, p))

    def dessiner(self):
        self.derniere = self.traces[-1][0] if self.traces else 0
        self.traits = {}
        for place, p in self.traces:
            if self.derniere - place < self.TOUR - self.VIDE:
                part = 1 if p.net is None else min(1, math.sqrt(p.net / self.PLEIN_MS))
                self.traits[place] = (part, "panne" if p.net is None else "ok" if classer(p)[0] == OK else "alerte", p)
        super().dessiner()
        if self.planche:
            x, y = self.winfo_width() // 2, self.winfo_height() // 2
            self.coords("duree", x - self.cote // 2, y + self.cote // 2 - self.px(4))
            self.coords("plein", x + self._rayon(205), y + self._rayon(215))

    def dire(self, titre, detail, etat, temps):
        self.dit = (titre, detail, etat, temps)

    def _ecrire(self):
        titre, detail, etat, temps = self.dit
        if self.vise:
            p = self.vise
            titre, temps = datetime.fromtimestamp(p.t).strftime("%H:%M:%S"), p.net
            detail, etat = f"Box : {ms(p.box)}\nInternet : {ms(p.net)}", "panne" if p.net is None else "ok"
        vive = COULEURS[etat if etat in ("alerte", "panne") else "texte"]
        nombre = temps if temps is not None else "Coupé" if etat == "panne" else "–"
        self._centrer(nombre, "" if temps is None else "ms", titre, detail, vive, len(detail) > 60 or temps is None)


def releves(m, points, liaison, box, etat, lieu):
    """Pour chaque étape : (titre, précision, valeur, unité, en panne ?)."""
    recentes = [p for p in list(points)[-RECENTES:] if p]
    nom = m.programme[0].removeprefix("sans doute ") if m.programme else INCONNU
    pertes = sum(p.net is None for p in recentes)
    fautif = {LOCAL: "box", LIGNE: {ACCES: "oper", OPERATEUR: "oper"}.get(lieu, "net"), DNS: "net"}.get(etat)
    r = {"pc": ("Ce PC, en Mbit/s", "" if nom == INCONNU else nom if len(nom) <= 16 else nom[:15] + "…", f"↓ {nombre(m.recu)}   ↑ {nombre(m.envoye)}", "", False)}
    for cle, titre, attribut in (("box", box, "box"), ("oper", "Opérateur", "operateur"), ("net", "Internet", "net")):
        pire = max((v for p in recentes if (v := getattr(p, attribut)) is not None and v is not False), default=None)
        v = getattr(m, attribut)
        note = liaison if cle == "box" else "pas de mesure" if pire is None else f"max {pire} ms"
        muet = v is None or v is False or (cle == "oper" and pire is None)
        r[cle] = (titre, note, "Rien" if v is None and pire is not None else "–" if muet else str(v), "" if muet else "ms", cle == fautif)
    r["pertes"] = ("Réponses perdues", "en 5 min", str(pertes), "", False)
    return r


def anneau(plan, couleurs, epaisseur):
    """Un tour de traits qui remplit la planche, un par couleur, en partant du haut."""
    cote, milieu, traits = plan.hauteur, plan.hauteur / 2, []
    for k, couleur in enumerate(couleurs):
        angle = math.radians(k * 360 / len(couleurs) - 90)
        traits.append((*(milieu + r * cote * f(angle) for r in (0.38, 0.47) for f in (math.cos, math.sin)), couleur, 1))
    plan.traits(traits, epaisseur)


class Attente(tk.Canvas):
    """La silhouette de ce qui va s'afficher, parcourue par une lumière : on voit que ça travaille.

    `ronds` et `tuiles` : combien en montrer au-dessus des lignes. Rien ne bouge quand elle ne se voit pas.
    """

    PAS_MS = 80
    TOUR_S = 1.6  # un passage de la lumière
    LIGNE = 62  # hauteur d'une ligne de PageListe
    LARGEURS = ((0.30, 0.62), (0.22, 0.48), (0.36, 0.70), (0.26, 0.55))  # titre et précision

    def __init__(self, parent, px, ronds=0, boutons=True, tuiles=0, **options):
        super().__init__(parent, bg=FOND, highlightthickness=0, **options)
        self.px, self.ronds, self.boutons, self.tuiles = px, ronds, boutons, tuiles
        self.planche = self.photo = None
        self.lignes = 0
        self.bind("<Configure>", lambda _: self._tracer())
        self.minuteur = self.after(self.PAS_MS, self._tourner)

    def destroy(self):
        self.after_cancel(self.minuteur)
        super().destroy()

    def _barre(self, x0, x1, y, epaisseur, rang):
        r = epaisseur / 2
        self.create_line(x0 + r, y, max(x0 + r, x1 - r), y, width=epaisseur, capstyle="round", tags=f"ligne{rang}")

    def _tracer(self):
        px, largeur, y = self.px, self.winfo_width() - self.px(18), 0
        self.delete("all")
        if self.ronds:
            cote, colonne = px(136), (largeur + px(8)) // min(RONDS_PAR_RANGEE, self.ronds)
            self.planche = self.planche or Planche(cote, cote, FOND)
            for i in range(self.ronds):
                x, haut = i % RONDS_PAR_RANGEE * colonne, i // RONDS_PAR_RANGEE * px(150)
                self.create_image(x, haut, anchor="nw", tags="rond")
                for bas, long in ((-18, 84), (3, 64), (22, 72)):
                    self._barre(x + cote + px(16), x + cote + px(16 + long), haut + cote / 2 + px(bas), px(9), 0)
            y = haut + px(150)
        if self.tuiles:
            colonnes, r = max(1, (largeur + px(8)) // px(168)), px(12)
            cote, y = (largeur + px(8)) // colonnes - px(8), px(50)
            self._barre(0, px(78), px(25), px(13), 0)
            for i in range(self.tuiles):
                x, haut = i % colonnes * (cote + px(8)), y + i // colonnes * px(100)
                coins = (x + r, haut + r, x + cote - r, haut + r, x + cote - r, haut + px(92) - r, x + r, haut + px(92) - r)
                self.create_polygon(*coins, width=2 * r, joinstyle="round", tags="tuile")
            y = haut + px(150)
        y += px(10)
        self.lignes = max(1, -(-(self.winfo_height() - y) // px(self.LIGNE)))
        for i in range(self.lignes):
            haut, (titre, detail) = y + i * px(self.LIGNE), self.LARGEURS[i % len(self.LARGEURS)]
            place = largeur - px(35) - (px(190) if self.boutons else 0)
            self._barre(0, px(19), haut + px(24), px(19), i)
            self._barre(px(35), px(35) + titre * place, haut + px(22), px(11), i)
            self._barre(px(35), px(35) + detail * place, haut + px(42), px(9), i)
            if self.boutons:
                self._barre(largeur - px(128), largeur, haut + px(31), px(38), i)
        self._eclairer()

    def _eclairer(self):
        moment = time.monotonic() / self.TOUR_S
        for i in range(self.lignes):  # de haut en bas, de plus en plus effacé
            force = 0.08 + 0.17 * max(0, math.cos(math.tau * (moment - i * 0.09)))
            self.itemconfigure(f"ligne{i}", fill=melange(FOND, COULEURS["texte"], force * (1 - 0.8 * i / self.lignes)))
        teinte = melange(FOND, COULEURS["texte"], 0.05 + 0.07 * max(0, math.cos(math.tau * (moment + 0.09))))
        self.itemconfigure("tuile", fill=teinte, outline=teinte)
        if self.planche:
            forces = (0.09 + 0.5 * max(0, 1 - 2.5 * ((moment - k / TRAITS) % 1)) for k in range(TRAITS))
            self.planche.effacer(FOND)
            anneau(self.planche, [melange(FOND, COULEURS["texte"], f) for f in forces], self.px(3))
            self.photo = self.planche.vers(self.photo)
            self.itemconfigure("rond", image=self.photo)

    def _tourner(self):
        if self.winfo_viewable():
            self._eclairer()
        self.minuteur = self.after(self.PAS_MS, self._tourner)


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
                self.toile.itemconfigure(self.traits[i], fill=COULEURS["ok"])
        self.part.configure(text=f"{round(100 * self.montre)} %")
        if self.minuteur:
            self.after_cancel(self.minuteur)
        self.minuteur = None if self.pleine else self.after(self.PAS_MS, self._avancer)
        if self.pleine and self.propose:
            self._poser_bouton()


class Heures(tk.Canvas):
    """Un trait par heure de la journée, d'autant plus haut que ça y bugue souvent. Survolé, il dit combien de jours."""

    def __init__(self, parent, px, debut):
        super().__init__(parent, bg=FOND, highlightthickness=0, width=px(340), height=px(78))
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
            dit = f"ça a bugué {bugues} jour{'s' if bugues > 1 else ''} sur {vus}" if vus else "pas encore surveillé"
            self.create_text(self.winfo_width() // 2, sol + px(6), text=f"De {self.vise} h à {self.vise + 1} h : {dit}", anchor="n", font=police(9), fill=c["texte"])


class Releves(tk.Frame):
    """Les étapes jusqu'à internet et leur temps de réponse, en colonne ou en ligne."""

    def __init__(self, parent, px, cles, en_ligne=False):
        super().__init__(parent, bg=FOND)
        c = COULEURS
        self.cases, self.vus = {}, {}
        for i, cle in enumerate(cles):
            case = tk.Frame(self, bg=FOND)
            if en_ligne:
                case.grid(row=0, column=i, sticky="nsew", padx=(0, px(26)))
                self.columnconfigure(i, weight=1)
            else:
                if i:
                    tk.Frame(self, bg=c["trait"], height=1).pack(fill="x", pady=px(13))
                case.pack(fill="x")
            haut, bas = tk.Frame(case, bg=FOND), tk.Frame(case, bg=FOND)
            haut.pack(fill="x")
            bas.pack(fill="x")
            pieces = [tk.Label(ou, bg=FOND, fg=c[teinte], font=f, bd=0, padx=0, pady=0) for ou, teinte, f in ((haut, "doux", police(10)), (haut, "doux", police(9)), (bas, "texte", chiffre(24)), (bas, "doux", chiffre(13)))]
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


class Defilant(tk.Frame):
    """Zone qui défile à la molette ; ses textes suivent la largeur de la fenêtre."""

    def __init__(self, parent, px, c):
        super().__init__(parent, bg=c["fond"])
        self.toile = tk.Canvas(self, bg=c["fond"], highlightthickness=0)
        barre = ttk.Scrollbar(self, command=self.toile.yview)
        self.toile.configure(yscrollcommand=barre.set)
        barre.pack(side="right", fill="y", padx=(px(10), 0))
        self.toile.pack(side="left", fill="both", expand=True)
        self.contenu = tk.Frame(self.toile, bg=c["fond"])
        self.interieur = self.toile.create_window(0, 0, window=self.contenu, anchor="nw")
        self.contenu.bind("<Configure>", lambda _: self.toile.configure(scrollregion=self.toile.bbox("all")))
        self.toile.bind("<Configure>", self._elargir)
        self.textes = {}  # étiquette : (largeur prise par le reste, part de la largeur où elle tient)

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
        if self.contenu.winfo_height() > self.toile.winfo_height():
            self.toile.yview_scroll(-crans, "units")


class Bandeau(tk.Frame):
    """Ce que cet écran ne peut pas montrer sans l'accord de Windows, et le bouton pour l'obtenir. `nom` : celui du bouton ; `action` : sinon, ouvrir l'accès complet."""

    def __init__(self, parent, app, manque="", nom="Débloquer", action=None):
        px, c = app.px, app.c
        super().__init__(parent, bg=c["carte"])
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
