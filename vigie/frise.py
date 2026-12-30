"""Depuis quand rien n'a planté, et les trente derniers jours, un bâton par jour : en tête du Centre des incidents."""

import tkinter as tk
import tkinter.font
from datetime import date, timedelta

from dessin import COULEURS, RAYON, VITE, melange, police
from lisse import Planche
from liste_dessinee import Bloc
from mouvement import animer, arreter, regulier

RECENT_J = 30
LARGE_COMPTE = 190  # la place du chiffre, à gauche de la frise


class Frise(tk.Canvas):
    """Les trente derniers jours, un bâton par jour : on voit quand ça a planté. Sur un bâton, une bulle dit le jour."""

    def __init__(self, parent, app, fond, ages=()):
        super().__init__(parent, bg=fond, highlightthickness=0, height=app.px(84), width=app.px(120))
        self.app, self.part, self.sous = app, 0.0, None
        self.dernier, self.place_bulle, self.voile = 0, 0.0, 0.0  # le bâton de la bulle, où elle est, ce qu'on en voit
        self.lettres = tkinter.font.Font(font=police(9, True))
        self.compter(ages)
        self.bind("<Configure>", lambda _: self.repeindre())
        self.bind("<Map>", lambda _: animer(self, "part", 1.0, self.repeindre, 0.8))
        self.bind("<Motion>", lambda e: self.viser(int(e.x * RECENT_J / max(1, self.winfo_width()))))
        self.bind("<Leave>", lambda _: self.viser(None))

    def compter(self, ages):
        self.jours = [sum(x == age for x in ages) for age in range(RECENT_J - 1, -1, -1)]  # du plus ancien à aujourd'hui

    def viser(self, jour):
        jour = None if jour is None else max(0, min(RECENT_J - 1, jour))
        if jour == self.sous:
            return
        self.sous = jour
        if jour is not None:
            self.dernier = jour
            if not self.voile:  # elle apparaît sur place ; ensuite elle glisse d'un bâton à l'autre
                arreter(self, "place_bulle")
                self.place_bulle = float(jour)
            animer(self, "place_bulle", float(jour), self.repeindre, VITE)
        animer(self, "voile", float(jour is not None), self.repeindre, 0.18 if jour is None else 0.26, allure=regulier)
        self.repeindre()

    def dit(self):
        n, jour = self.jours[self.dernier], date.today() - timedelta(RECENT_J - 1 - self.dernier)
        quand = "Aujourd'hui" if self.dernier == RECENT_J - 1 else f"Le {jour:%d/%m}"
        return f"{quand} : {f'{n} plantage' + 's' * (n > 1) if n else 'rien'}"

    def repeindre(self):
        px, large, haut = self.app.px, self.winfo_width(), int(self["height"])
        self.delete("all")
        if large < RECENT_J * 3:
            return
        pas, bas, fond = large / RECENT_J, haut - px(8), self["bg"]
        sommet, gros = max(1, max(self.jours)), min(px(12), pas * 0.6)
        longs = [max(0.01, (bas - px(40)) * n / sommet * self.part) for n in self.jours]
        plan = Planche(large, haut, fond)
        for i, (n, long) in enumerate(zip(self.jours, longs)):
            x = pas * (i + 0.5)
            couleur = COULEURS["panne"] if n else melange(fond, COULEURS["ok"], 0.55)
            proche = self.voile * max(0.0, 1 - abs(i - self.place_bulle))  # le bâton sous la bulle grossit et s'éclaire
            plan.traits([(x, bas, x, bas - long, melange(couleur, COULEURS["texte"], 0.35 * proche), 1)], gros + px(3) * proche)
        mot = self._bulle(plan, pas, bas - longs[self.dernier] - gros / 2) if self.voile else None
        self.photo = plan.vers(getattr(self, "photo", None))
        self.create_image(0, 0, anchor="nw", image=self.photo)
        if mot:
            self.create_text(*mot[:2], text=self.dit(), font=self.lettres, fill=mot[2])

    def _bulle(self, plan, pas, sommet):
        """Au-dessus de son bâton, sans dépasser des bords ; elle monte un peu en apparaissant."""
        px, fond, v = self.app.px, self["bg"], self.voile
        x, demi, rayon = pas * (self.place_bulle + 0.5), self.lettres.measure(self.dit()) / 2 + px(2), px(12)
        milieu = max(rayon + px(2), sommet - rayon - px(8)) + px(10) * (1 - v)
        centre = max(demi + rayon, min(self.winfo_width() - demi - rayon, x))
        teinte = melange(fond, COULEURS["texte"], 0.92 * v)
        large = (demi + rayon) * (0.8 + 0.2 * v)  # elle s'ouvre en montant
        plan.rectangle(centre - large, milieu - rayon, 2 * large, 2 * rayon, rayon, teinte)
        plan.polygone([(x - px(5), milieu + rayon - 1), (x + px(5), milieu + rayon - 1), (x, milieu + rayon + px(5))], teinte)
        return centre, milieu, melange(teinte, COULEURS["fond"], v)


class Bilan(Bloc):
    """Le chiffre et sa frise, sur une carte. `ages` : pour chaque plantage, combien de jours ont passé depuis."""

    apres = 6

    def __init__(self, app):
        super().__init__()
        self.app, self.ages, self.frise = app, (), None

    def compter(self, ages):
        self.ages = ages
        if self.frise:
            self.frise.compter(ages)
            self.frise.repeindre()

    def dessiner(self, liste, y, large):
        px, toile, fond, calme = liste.px, liste.toile, COULEURS["carte"], min(self.ages)
        haut, bord = px(108), px(18)
        liste.image(self.tag, 0, y, liste.images.arrondi(large, haut, px(RAYON), fond, COULEURS["fond"]))
        couleur = "panne" if calme < 2 else "alerte" if calme < 7 else "ok"
        toile.create_text(bord, y + px(40), text=str(calme), font=police(26, True), fill=COULEURS[couleur], anchor="w", tags=(self.tag, "bloc"))
        toile.create_text(bord, y + px(76), text=f"jour{'s' * (calme > 1)} sans plantage", font=police(10, True), fill=COULEURS["texte"], anchor="w", tags=(self.tag, "bloc"))
        if self.frise is None:
            self.frise = Frise(toile, self.app, fond, self.ages)
        toile.create_window(px(LARGE_COMPTE), y + px(12), window=self.frise, anchor="nw", width=max(1, large - px(LARGE_COMPTE) - bord), tags=(self.tag, "bloc"))
        return y + haut
