"""Le cœur de l'écran Connexion : un cercle, et autour les étapes jusqu'à internet. Et, en dessous, la semaine en petits traits.

Le cercle et ses cartes se répondent : sous la souris, une carte montre ses trois dernières minutes sur le cercle, et une
seconde du cercle remet les cartes à ce moment-là. Un clic garde ce qu'on regarde.
"""

import math
import tkinter as tk
from datetime import datetime, timedelta

from dessin import COULEURS, PASTELS, SYMBOLES, THEMES, Cadran, Infobulle, Panneau, Pastille, chiffre, melange, police, releves
from lisse import Planche
from moteur import classer
from mouvement import NORMAL, VITE, animer, arreter

GAUCHE, DROITE = ("trafic", "box", "oper"), ("net", "service", "pertes")
JOURS = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")


class Etape(Panneau):
    """La carte d'une étape : son nom, sa mesure, une précision. En panne, elle est toute rouge."""

    def __init__(self, parent, px, cle, viser, cliquer):
        super().__init__(parent, px)
        self.cle, self.panne, self.eclairee, self.vu = cle, False, False, None
        self.pack_propagate(False)
        corps = tk.Frame(self, bg=self["bg"])
        corps.pack(fill="x", expand=True, padx=px(14))
        haut, bas = tk.Frame(corps, bg=self["bg"]), tk.Frame(corps, bg=self["bg"])
        haut.pack(fill="x")
        bas.pack(fill="x", pady=(px(2), 0))
        self.pastille = Pastille(haut, px, SYMBOLES[cle], 28)
        self.pastille.pack(side="left", padx=(0, px(8)))
        self.titre, self.valeur, self.unite, self.note = (tk.Label(ou, bg=self["bg"], font=f, bd=0, padx=0, pady=0, anchor="w") for ou, f in ((haut, police(10)), (bas, chiffre(20)), (bas, chiffre(11)), (corps, police(9))))
        self.titre.pack(side="left")
        self.valeur.pack(side="left")
        self.unite.pack(side="left", anchor="s", padx=(px(4), 0), pady=(0, px(4)))
        self.note.pack(fill="x")

        def suivre(x):
            x.configure(cursor="hand2")
            x.bind("<Enter>", lambda _: viser(cle), add=True)
            x.bind("<Leave>", lambda _: self.after_idle(lambda: self._dessous() or viser(None)), add=True)
            x.bind("<Button-1>", lambda _: cliquer(cle), add=True)
            for y in x.winfo_children():
                suivre(y)

        suivre(self)
        self.configure(takefocus=True)  # au clavier : Tab l'éclaire, Entrée la garde
        self.bind("<FocusIn>", lambda _: viser(cle))
        self.bind("<FocusOut>", lambda _: viser(None))
        for touche in ("<Return>", "<space>"):
            self.bind(touche, lambda _: cliquer(cle))
        self.repeindre()

    def _dessous(self):
        """La souris est encore sur la carte, passée sur un de ses textes."""
        sous = self.winfo_containing(*self.winfo_pointerxy())
        return sous is not None and f"{sous}.".startswith(f"{self}.")

    def _voulue(self):
        c = COULEURS
        return melange(c["panne_fond"], c["panne"], 0.12 * self.eclairee) if self.panne else c["survol" if self.eclairee else "carte"]

    def montrer(self, vu):
        """`vu` : (titre, précision, valeur, unité, en panne ?), comme les donne releves()."""
        if vu == self.vu:
            return
        self.vu, self.panne, avant = vu, vu[-1], self.panne
        titre, *reste = vu[:-1]
        for x, texte in zip((self.titre, self.note, self.valeur, self.unite), (titre if len(titre) < 15 else titre[:13] + "…", *reste)):
            if x["text"] != texte:
                x.configure(text=texte)
        if self.panne != avant:
            animer(self, "vue", self._voulue(), self._peindre, VITE)

    def eclairer(self, oui):
        """D'un coup : le cercle, qui bouge au même moment, a besoin de tout le temps de l'image."""
        if oui != self.eclairee:
            self.eclairee = oui
            self.repeindre()

    def repeindre(self):
        arreter(self, "vue")
        self.vue = self._voulue()
        self._peindre()

    def _peindre(self):
        c = COULEURS
        self.teindre(self.vue)
        for x, role in ((self.titre, "doux"), (self.valeur, "texte"), (self.unite, "doux"), (self.note, "doux")):
            x.configure(fg=c["panne" if self.panne and x is not self.note else role])
        claire, foncee = PASTELS[self.cle]
        disque, encre = (claire, foncee) if c["fond"] == THEMES["clair"]["fond"] else (foncee, claire)
        self.pastille.peindre(self.vue, *((c["panne"], c["panne_fond"]) if self.panne else (disque, encre)))


class Orbite(tk.Frame):
    """Le cercle au milieu, trois étapes de chaque côté, reliées à lui."""

    ECART, MINI, MAXI, HAUT = 12, 168, 240, 124  # entre les cartes ; leur largeur, au moins et au plus ; leur hauteur, au moins s'il y a la place
    PIED = 26  # sous le cercle : deux légendes

    def __init__(self, parent, px):
        super().__init__(parent, bg=parent["bg"])
        self.px, self.recu = px, None
        self.sous = self.epinglee = self.minuteur = None  # l'étape sous la souris ; celle qu'un clic a gardée
        self.essai, self.fini = None, True  # ce que le centre dit du test de débit, voir Cadran.essai ; s'il est terminé
        self.cadran = Cadran(self, px)
        self.cadran.cotes = px(self.MINI + self.ECART)
        self.cadran.prevenir, self.cadran.ailleurs = self._remplir, self.lacher
        self.cadran.place(relwidth=1, relheight=1, height=-px(self.PIED))
        self.pied = tk.Frame(self, bg=self["bg"], height=px(self.PIED))
        self.pied.place(relx=0, rely=1, anchor="sw", relwidth=1)
        self.duree, self.plein = (tk.Label(self.pied, bg=self["bg"], fg=COULEURS["doux"], font=police(9), bd=0, padx=0, pady=0) for _ in range(2))
        self.cartes = {cle: Etape(self, px, cle, self.viser, self.epingler) for cle in (*GAUCHE, *DROITE)}
        for cle in self.cartes:
            self.cadran.create_line(0, 0, 0, 0, tags=f"fil {cle}")
            self.cadran.create_oval(0, 0, 0, 0, width=0, tags=f"bout {cle}")
        self.bind("<Configure>", lambda _: self._ranger())
        self._colorer()

    # ------------------------------------------------------------ place

    def _ranger(self):
        px, large, haut = self.px, self.winfo_width(), self.winfo_height() - self.px(self.PIED)
        cote = min(large - 2 * self.cadran.cotes, haut) // 4 * 4
        if cote < px(200):
            return
        ecart, milieu = px(self.ECART), haut / 2
        l = min(px(self.MAXI), round((large - cote) / 2) - ecart)
        h = min(max(px(self.HAUT), cote * 26 // 100), (haut - 2 * ecart) // 3)
        rayon = 292 * cote / 590
        bord = round(large / 2 - cote / 2 - ecart - l)
        for x, ou, ancre in ((self.duree, bord, "sw"), (self.plein, large - bord, "se")):
            x.place(x=ou, rely=1, y=-px(2), anchor=ancre)
        for cles, sens in ((GAUCHE, -1), (DROITE, 1)):
            for i, cle in enumerate(cles):
                y = round(milieu + (i - 1) * (h + ecart))
                bord = large / 2 + sens * (cote / 2 + ecart)  # le côté de la carte qui regarde le cercle
                self.cartes[cle].place(x=round(bord if sens > 0 else bord - l), y=y - h // 2, width=l, height=h)
                bout, r = round(large / 2 + sens * math.sqrt(max(0, rayon**2 - (y - milieu) ** 2))), px(2)
                self.cadran.coords(f"fil&&{cle}", bord, y, bout, y)
                self.cadran.coords(f"bout&&{cle}", bout - r, y - r, bout + r + 1, y + r + 1)

    def _colorer(self):
        for cle, carte in self.cartes.items():
            teinte = COULEURS["panne" if carte.panne else "accent" if carte.eclairee else "trait"]
            for quoi in ("fil", "bout"):
                self.cadran.itemconfigure(f"{quoi}&&{cle}", fill=teinte)

    def repeindre(self):
        self._colorer()

    # ------------------------------------------------------------ mesures

    def montrer(self, m, points, liaison, box, etat, lieu):
        self.recu = m, points, liaison, box, etat, lieu
        self._remplir()

    def _remplir(self):
        """Ce qui se passe maintenant ou, une seconde du cercle étant sous la souris, ce qui se passait alors."""
        if not self.recu:
            return
        m, points, liaison, box, etat, lieu = self.recu
        p = self.cadran.vise
        maintenant = releves(m, points, liaison, box, etat, lieu)
        vus = releves(p, points, liaison, box, classer(p)[0], p.lieu) if p else maintenant
        self.cadran.fiches = maintenant
        for cle, carte in self.cartes.items():
            carte.montrer(vus[cle])
        self._colorer()
        self._legender()

    def _legender(self):
        c = self.cadran
        for x, texte in ((self.duree, "Gardé. Échap pour revenir" if self.epinglee or c.epingle is not None else "Résultat du test. Échap pour fermer" if self.essai and self.fini else "3 dernières minutes"), (self.plein, f"Trait plein : {c.echelle}")):
            if x["text"] != texte:
                x.configure(text=texte)

    # ------------------------------------------------------------ test de débit

    def tester(self, titre, detail, unite):
        """Le test prend le centre du cercle, et le débit monte sur les traits."""
        self.essai, self.fini = (None, unite, titre, detail, "texte"), False
        self.epinglee = None
        self.cadran.lacher()
        self._suivre()

    def preciser(self, detail):
        """La suite du test, sans reprendre le cercle à qui regarde une étape."""
        self.essai = (*self.essai[:3], detail, self.essai[4])
        self._suivre()

    def conclure(self, nombre, unite, titre, detail, couleur):
        """Son résultat reste là jusqu'à un clic à côté ou Échap."""
        self.essai, self.fini = (nombre, unite, titre, detail, couleur), True
        self._suivre()

    # ------------------------------------------------------------ souris

    def viser(self, cle):
        """`cle` None : la souris est partie. Le cercle attend un instant, le temps de passer d'une carte à l'autre."""
        if self.minuteur:
            self.after_cancel(self.minuteur)
            self.minuteur = None
        if cle is None:
            self.minuteur = self.after(90, self._quitter)
        else:
            self.sous = cle
            self._suivre()

    def _quitter(self):
        self.sous = self.minuteur = None
        self._suivre()

    def epingler(self, cle):
        """Un clic garde l'étape sur le cercle ; un second la rend."""
        self.epinglee = None if cle == self.epinglee else cle
        self._suivre()

    def lacher(self):
        """Échap, ou un clic à côté : retour au direct. Renvoie False s'il n'y avait rien à lâcher."""
        garde = self.epinglee is not None or self.cadran.epingle is not None
        if not garde and self.fini:
            garde, self.essai = self.essai is not None, None
        self.epinglee = None
        self.cadran.lacher()
        self._suivre()
        return garde

    def _suivre(self):
        montree = self.sous or self.epinglee
        for cle, carte in self.cartes.items():
            carte.eclairer(cle == montree)
        self._colorer()
        self.cadran.essai = None if montree else self.essai
        self.cadran.suivre(montree or ("trafic" if self.essai and self.essai[1] == "Mbit/s" else None))
        self.cadran.ecrire()
        self._legender()


class Semaine(tk.Canvas):
    """Sept jours, un trait par tranche de deux heures. Les grands traits sont des incidents : survolés, ils disent quoi ; cliqués, pourquoi."""

    glisse = "etirer"

    TRANCHES = 12  # par jour
    HAUT = 40  # des traits

    def __init__(self, parent, px, ouvrir):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, width=px(200), height=px(self.HAUT + 24), cursor="hand2")
        self.px, self.ouvrir = px, ouvrir
        self.incidents, self.heures = [], set()  # [(quand, ligne, texte, couleur)] ; « 2026-12-28 21 », surveillées
        self.dessus, self.photo = None, None
        self.tailles = [0.0] * (7 * self.TRANCHES)  # de combien chacun a grandi
        self.bulle = Infobulle(parent.winfo_toplevel())
        self.create_image(0, 0, anchor="nw", tags="image")
        for i in range(7):
            self.create_text(0, 0, anchor="n", font=police(9), tags=f"jour{i}")
        self.bind("<Configure>", lambda _: self.dessiner())
        self.bind("<Motion>", lambda e: self._viser(self._sous(e.x)))
        self.bind("<Button-1>", lambda _: self._cliquer())
        for evenement in ("<Leave>", "<Unmap>"):
            self.bind(evenement, lambda _: self._viser(None))

    def ajouter(self, quand, ligne, texte, couleur):
        self.incidents.append((quand, ligne, texte, couleur))
        self.dessiner()

    def surveiller(self, heures):
        if heures != self.heures:
            self.heures = heures
            self.dessiner()

    def compter(self):
        return sum(rang is not None for rang in (self._rang(x[0]) for x in self.incidents))

    # ------------------------------------------------------------ temps

    def _premier(self):
        return datetime.now().date() - timedelta(6)

    def _rang(self, quand):
        """La place d'un moment, ou None s'il est trop vieux."""
        jour = (quand.date() - self._premier()).days
        return jour * self.TRANCHES + quand.hour * self.TRANCHES // 24 if 0 <= jour < 7 else None

    def _debut(self, rang):
        jour, tranche = divmod(rang, self.TRANCHES)
        return datetime.combine(self._premier() + timedelta(jour), datetime.min.time()) + timedelta(hours=tranche * 24 // self.TRANCHES)

    def _dans(self, rang):
        return [x for x in self.incidents if self._rang(x[0]) == rang]

    # ------------------------------------------------------------ dessin

    def _x(self, rang):
        jour, tranche = divmod(rang, self.TRANCHES)
        large = (self.winfo_width() + self.px(12)) / 7
        return jour * large + (tranche + 0.5) * (large - self.px(12)) / self.TRANCHES

    def repeindre(self):
        self.dessiner()

    def dessiner(self):
        px, c, large = self.px, COULEURS, self.winfo_width() // 4 * 4
        if large < px(100):
            return
        plan, sol, traits = Planche(large, px(self.HAUT), self["bg"]), px(self.HAUT - 2), []
        maintenant = self._rang(datetime.now())
        pires = {}
        for quand, _, _, couleur in self.incidents:
            if (rang := self._rang(quand)) is not None:
                n, pire = pires.get(rang, (0, "alerte"))
                pires[rang] = n + 1, "panne" if "panne" in (couleur, pire) else "alerte"
        for rang, grandi in enumerate(self.tailles):
            debut, x = self._debut(rang), self._x(rang)
            if rang in pires:
                n, role = pires[rang]
                haut, force = 20 + 5 * min(n, 2), 1.0
            elif rang <= maintenant and any(f"{debut + timedelta(hours=k):%Y-%m-%d %H}" in self.heures for k in range(24 // self.TRANCHES)):
                haut, role, force = 12, "accent", 0.5
            else:
                haut, role, force = 4, "trait", 1.0
            haut += (36 - haut) * 0.45 * grandi
            traits.append((x, sol, x, sol - px(1) * haut, melange(c[role], c["texte"], 0.5 * grandi), min(1.0, force + grandi / 2)))
        plan.traits(traits, px(1) * 2.6)
        self.photo = plan.vers(self.photo)
        self.itemconfigure("image", image=self.photo)
        for i in range(7):
            jour, ici = self._premier() + timedelta(i), i == 6
            self.itemconfigure(f"jour{i}", text="Aujourd'hui" if ici else f"{JOURS[jour.weekday()][:3]}. {jour.day}", fill=c["texte" if ici else "doux"])
            x0, _, x1, _ = self.bbox(f"jour{i}")
            milieu = (self._x(i * self.TRANCHES) + self._x((i + 1) * self.TRANCHES - 1)) / 2
            self.coords(f"jour{i}", round(min(milieu, large - (x1 - x0) / 2)), px(self.HAUT + 6))

    # ------------------------------------------------------------ souris

    def _sous(self, x):
        """Le trait le plus proche, ou l'incident juste à côté ; rien pour ce qui n'est pas encore arrivé."""
        rang = min(range(len(self.tailles)), key=lambda i: abs(self._x(i) - x))
        rang = next((i for i in (rang, rang - 1, rang + 1) if 0 <= i < len(self.tailles) and self._dans(i)), rang)
        return rang if rang <= self._rang(datetime.now()) else None

    def _dire(self, rang):
        debut = self._debut(rang)
        lignes = [f"{JOURS[debut.weekday()]} {debut.day}, de {debut.hour} h à {debut.hour + 24 // self.TRANCHES} h"]
        dedans = self._dans(rang)
        lignes += [f"{quand:%H:%M}  {texte}" for quand, _, texte, _ in dedans[-4:]]
        if len(dedans) > 4:
            lignes.append(f"et {len(dedans) - 4} de plus")
        if not dedans:
            vue = any(f"{debut + timedelta(hours=k):%Y-%m-%d %H}" in self.heures for k in range(24 // self.TRANCHES))
            lignes.append("Aucun incident" if vue else "Vigie ne tournait pas")
        return "\n".join(lignes)

    def _viser(self, rang):
        if rang == self.dessus:
            return
        self.dessus = rang
        animer(self, "tailles", [0.0 if rang is None else {0: 1.0, 1: 0.45}.get(abs(i - rang), 0.0) for i in range(len(self.tailles))], self.dessiner, VITE if rang is not None else NORMAL)
        if rang is None:
            self.bulle.cacher()
        else:
            dit = self._dire(rang)  # au-dessus : sous la souris, elle lui cacherait la frise et s'effacerait aussitôt
            self.bulle.montrer(dit, self.winfo_rootx() + round(self._x(rang)) - self.px(40), self.winfo_rooty() - self.px(14) - self.px(8) * (dit.count("\n") + 1))

    def _cliquer(self):
        dedans = self._dans(self.dessus) if self.dessus is not None else []
        self.bulle.cacher()
        self.dessus = None  # elle reviendra au prochain geste, même sur le même trait
        self.ouvrir(dedans[-1][1] if dedans else None)
