"""Plantages et Démarrage : le chiffre qui compte d'abord, ce qui est à faire ensuite, le reste replié."""

import re
import tkinter as tk
import tkinter.font
from datetime import date, timedelta

from dessin import COULEURS, FOND, VITE, Panneau, melange, police
from lisse import Planche
from mouvement import animer, arreter, regulier
from page_cartes import COCHE, Jauge, PageCartes, Pastille, Suivie
from plantages import ANCIEN, GRAVE, RECENT_J

_QUAND = re.compile(r"((?:Dernière fois le|Le) \d\d/\d\d/\d{4}(?: à \d\d:\d\d)?\.)\s*(.*)", re.S)
_MEMOIRE = re.compile(r"Utilise [\d,]+ [MG]o en ce moment\.\s*")
# Le dessin d'un plantage, d'après son titre, dans la police d'icônes de Windows.
GENRES = (("Écran bleu", "\ue7f4"), ("carte graphique", "\ue7f4"), ("disque", "\ueda2"), ("PC ", "\ue7e8"), ("mémoire", "\ue950"), ("pièce", "\ue950"), ("Windows", "\ue90f"))
PROGRAMME = "\ue7ba"


def _mo(mo):
    return f"{mo / 1024:.1f} Go".replace(".", ",") if mo >= 1000 else f"{mo} Mo"


class Frise(tk.Canvas):
    """Les trente derniers jours, un bâton par jour : on voit quand ça a planté. Sur un bâton, une bulle dit le jour."""

    def __init__(self, parent, app, ages):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, height=app.px(84), width=app.px(120))
        self.app, self.part, self.sous = app, 0.0, None
        self.dernier, self.place_bulle, self.voile = 0, 0.0, 0.0  # le bâton de la bulle, où elle est, ce qu'on en voit
        self.lettres = tkinter.font.Font(font=police(9, True))
        self.jours = [sum(x == age for x in ages) for age in range(RECENT_J - 1, -1, -1)]  # du plus ancien à aujourd'hui
        self.bind("<Configure>", lambda _: self.repeindre())
        self.bind("<Map>", lambda _: animer(self, "part", 1.0, self.repeindre, 0.8))
        self.bind("<Motion>", lambda e: self.viser(int(e.x * RECENT_J / max(1, self.winfo_width()))))
        self.bind("<Leave>", lambda _: self.viser(None))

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


class PagePlantages(PageCartes):
    def _etiquettes(self, r):
        app = self.app
        graves = sum(x.etat == GRAVE for x in r.lignes)
        autres = sum(x.etat == 1 for x in r.lignes)
        if not graves and not autres:
            return [(app.VALIDE, "Aucun plantage récent", "ok")] if self.champ.etat == "ok" else []
        puces = [(app.ERREUR, f"{graves} à régler", "panne")] if graves else []
        if autres:
            puces.append((app.ATTENTION, f"{autres} à surveiller", "alerte"))
        return puces

    def _remplir(self, lignes):
        self.zone.vider()
        app, px = self.app, self.app.px
        ages = self.resultat.barres if self.resultat else ()
        if lignes or ages:
            self._bilan(lignes, ages)
        parent, tuile = None, None
        for x in lignes:
            if x.etat is None:
                if x.titre.startswith("Il y a plus"):
                    parent = self._repli(x.titre, "Ce qui est passé, pour mémoire.", "\ue81c")
                else:
                    parent = None
                    self._titre(x.titre)
                tuile = None
            elif x.etat == GRAVE:
                self._grave(x)
            else:
                largeur = 1 if x.etat == ANCIEN and parent is None else 3  # « Faire réparer Windows » tient toute la ligne
                tuile = tuile or self._grille(280, largeur, parent)
                self._plantage(tuile(), x)

    def _bilan(self, lignes, ages):
        """Depuis quand c'est tranquille, la frise du mois, et de quoi demander de l'aide."""
        app, px = self.app, self.app.px
        haut = self._rangee()
        calme = min(ages, default=RECENT_J)
        couleur = "panne" if calme < 2 else "alerte" if calme < 7 else "ok"
        self._compte(haut, calme, f"jour{'s' * (calme > 1)} sans plantage", couleur)
        copier = app.bouton(haut, "Copier le rapport", None)
        copier.pack(side="right", anchor="s")

        def copie():
            self.clipboard_clear()
            self.clipboard_append("\n".join(x.titre if x.etat is None else f"{x.titre} — {x.detail}" for x in lignes))
            copier.activer(True, "Copié")
            copier.after(1800, lambda: copier.winfo_exists() and copier.activer(True, "Copier le rapport"))

        copier.configure(command=copie)
        panneau = Panneau(self.zone.contenu, px)
        panneau.pack(fill="x", pady=(0, px(14)))
        Frise(panneau, app, ages).pack(fill="x", padx=px(16), pady=px(12))

    @staticmethod
    def _symbole(titre):
        return next((dessin for mot, dessin in GENRES if mot in titre), PROGRAMME)

    def _corps(self, corps, x, principal):
        """Quand, pourquoi et quoi faire, puis le bouton."""
        app, px = self.app, self.app.px
        m = _QUAND.fullmatch(x.detail)
        if m:
            self._texte(corps, m[1].rstrip("."), 9, couleur="doux").pack(fill="x", pady=(px(2), 0))
        detail = self._texte(corps, m[2] if m else x.detail, couleur="texte" if principal else "doux")
        detail.pack(fill="x", pady=(px(8), 0))
        if x.bouton:
            bouton = app.bouton(corps, x.bouton, None, principal=principal)
            bouton.pack(side="bottom" if not principal else "top", anchor="w", pady=(px(12), 0))
            piece = Suivie(self, tk.Label(corps, text="", bg=corps["bg"]), detail, bouton)
            bouton.configure(command=lambda lien=x.lien: self.ouvrir(lien, piece))

    def _grave(self, x):
        app, px = self.app, self.app.px
        panneau, corps = self._large("panne")
        Pastille(panneau, app, self._symbole(x.titre), "panne", 48, onde=True).pack(side="left", anchor="n", padx=(px(12), px(14)), pady=px(18))
        corps.pack(side="left", fill="x", expand=True, padx=(0, px(18)), pady=px(16))
        self._texte(corps, x.titre, 13, True).pack(fill="x")
        self._corps(corps, x, True)
        self._vivre(panneau)

    def _plantage(self, corps, x):
        app, px = self.app, self.app.px
        tete = tk.Frame(corps, bg=corps["bg"])
        tete.pack(fill="x")
        couleur = "accent" if x.etat == ANCIEN else "alerte"
        Pastille(tete, app, self._symbole(x.titre), couleur).pack(side="left", anchor="n", padx=(0, px(10)))
        self._texte(tete, x.titre, 10, True).pack(fill="x", pady=(px(8), 0))
        self._corps(corps, x, False)
        self._vivre(corps.master)


class PageDemarrage(PageCartes):
    def _groupes(self, lignes):
        """(avant le premier intertitre, à arrêter, à garder, arrêtés)."""
        seuls, groupes, ou = [], {"Tu peux": [], "À garder": [], "Déjà": []}, None
        for x in lignes:
            if x.etat is None:
                ou = next((cle for cle in groupes if x.titre.startswith(cle)), None)
            else:
                (groupes[ou] if ou else seuls).append(x)
        return (seuls, *groupes.values())

    def _etiquettes(self, r):
        app = self.app
        _, arretables, gardes, arretes = self._groupes(r.lignes)
        puces = [(app.ATTENTION, f"{len(arretables)} à arrêter", "alerte")] if arretables else []
        if gardes:
            puces.append((app.VALIDE, f"{len(gardes)} à garder", "ok"))
        if arretes:
            puces.append((app.INFORMATION, f"{len(arretes)} arrêté{'s' * (len(arretes) > 1)}", "accent"))
        return puces

    def _remplir(self, lignes):
        self.zone.vider()
        app, px = self.app, self.app.px
        self.lot = []
        seuls, arretables, gardes, arretes = self._groupes(lignes)
        if seuls:
            self._ajouter(seuls)
        cartes = []
        if arretables:
            libre = sum(x.mo for x in arretables)
            haut = self._rangee()
            if libre:
                self._compte(haut, libre, "de mémoire à libérer", "alerte", _mo)
            else:
                self._compte(haut, len(arretables), "programmes que tu peux arrêter", "alerte")
            tuile = self._grille(240, 3)
            sommet = max(x.mo for x in arretables) or 1
            for x in arretables:
                carte = self._programme(tuile(), x, sommet)
                # Les gros que Vigie connaît, et qui ne demandent pas d'accord : un bouton les arrête tous.
                if x.etat == 1 and "accord" not in x.detail:
                    cartes.append(carte)
            if len(cartes) > 1:
                self._tout(haut, f"Arrêter les {len(cartes)} plus lourds", cartes)
        elif not seuls:
            haut = self._rangee()
            Pastille(haut, app, COCHE, "ok", 60, onde=True).pack(side="left", padx=(0, px(14)))
            app.grand(haut, "Rien d'inutile au démarrage", 13).pack(side="left")
        for titre, groupe, symbole, couleur in (("À garder", gardes, COCHE, "ok"), ("Déjà arrêtés", arretes, "\ue7e8", "accent")):
            if groupe:
                images = [self.icones.get(x.icone) for x in groupe if x.icone]
                tuile = self._grille(240, 3, self._repli(f"{titre} ({len(groupe)})", ", ".join(x.titre for x in groupe), symbole, couleur, images))
                for x in groupe:
                    self._programme(tuile(), x)

    def _programme(self, corps, x, sommet=0):
        app, px = self.app, self.app.px
        fond = corps["bg"]
        tete = tk.Frame(corps, bg=fond)
        tete.pack(fill="x")
        self._poser_icone(tete, self.icones.get(x.icone))
        marque = tk.Label(tete, text="", bg=fond, bd=0)
        marque.pack(side="right", anchor="n")
        self._texte(tete, x.titre, 10, True).pack(fill="x")
        if sommet and x.mo:
            self._texte(corps, _mo(x.mo), 13, True, "alerte" if x.etat == 1 else "texte").pack(fill="x", pady=(px(10), px(4)))
            jauge = Jauge(corps, px, "alerte" if x.etat == 1 else "accent", 5)
            jauge.pack(fill="x")
            jauge.bind("<Map>", lambda _: jauge.viser(x.mo / sommet))
        detail = self._texte(corps, _MEMOIRE.sub("", x.detail), couleur="doux")
        detail.pack(fill="x", pady=(px(8), px(10)))
        carte = None
        if x.bouton:
            bouton = app.bouton(corps, x.bouton, None)
            bouton.pack(side="bottom", anchor="w")
            carte = Suivie(self, marque, detail, bouton)
            bouton.configure(command=lambda lien=x.lien: self.ouvrir(lien, carte))
        self._vivre(corps.master)
        return carte
