"""L'écran Optimiser : une tuile par réglage, allumée quand il est activé ; dessous, ce qui reste à corriger et les jeux."""

import tkinter as tk
from tkinter import font as polices

from dessin import COULEURS, Bouton, icone, lier, melange, police
from jeu import A_VOIR
from lisse import Planche
from optimiser import A_REDEMARRER, ORDRE, REDEMARRER, RELIRE, Reglage, conseille, en_un_clic, intitule
from optimiser_jeux import EQUILIBRE, NIVEAUX
from page_liste import PageListe

# Pictogrammes présents dans les polices d'icônes de Windows 10 comme de Windows 11.
COCHE, OUTIL, DEPLIER, REPLIER = "\ue73e", "\ue90f", "\ue70d", "\ue70e"
ICONES = {
    "priorite": "\ue7fc", "energie": "\uecad", "fenetre": "\ue737", "modejeu": "\ue990", "souris": "\ue962", "enregistrement": "\ue714",
    "touches": "\ue765", "son": "\ue767", "transparence": "\ue771", "bande": "\ue701", "wifi": "\uec3b", "position": "\ue819",
}  # fmt: skip
FOND, ALLUMEE = COULEURS["fond"], "#25302a"  # `ALLUMEE` : fond d'une tuile activée
REPOS = "Clique sur une tuile pour l'activer ou la couper. Passe la souris dessus pour savoir ce qu'elle fait."
GAUCHE, ENTRE = 5 / 9, 26  # part de la largeur pour « À corriger », et l'espace avant « Tes jeux »
RETRAIT = 28  # du bord d'une rangée à son titre, pictogramme compris
SECONDE_MS = 1000


class Tuile(tk.Canvas):
    """Un réglage, allumé quand il est activé. Un clic, Entrée ou Espace passe à la position suivante."""

    HAUTEUR, MARGE, ROND = 92, 12, 14

    def __init__(self, grille, reglage):
        self.px = px = grille.page.app.px
        super().__init__(grille, bg=FOND, width=1, height=px(self.HAUTEUR), highlightthickness=0, cursor="hand2", takefocus=True)
        self.grille, self.page, self.reglage = grille, grille.page, reglage
        self.dessus = self.vise = False  # sous la souris, atteinte au clavier
        self.attend = ""
        haut = px(self.MARGE + self.ROND)
        self.create_image(0, 0, anchor="nw", tags="plaque")
        self.create_text(haut, haut, text=ICONES.get(reglage.cle, COCHE), font=icone(11), tags="icone")
        self.create_text(0, haut, anchor="e", font=police(9), tags="mot")
        self.create_text(px(self.MARGE), px(self.HAUTEUR - self.MARGE + 1), anchor="sw", font=police(10, True), tags="nom")
        for evenement, nom, oui in (("<Enter>", "dessus", True), ("<Leave>", "dessus", False), ("<FocusIn>", "vise", True), ("<FocusOut>", "vise", False)):
            self.bind(evenement, lambda _, nom=nom, oui=oui: self._viser(nom, oui))
        for evenement in ("<Button-1>", "<Return>", "<space>"):
            self.bind(evenement, lambda _: self.cliquer())

    @property
    def position(self):
        return self.reglage.positions[self.reglage.rang]

    @property
    def suivante(self):
        return (self.reglage.rang + 1) % len(self.reglage.positions)

    def _viser(self, nom, oui):
        setattr(self, nom, oui)
        self.peindre()
        self.page.expliquer(self if oui else None)

    def cliquer(self):
        lien = self.reglage.positions[self.suivante].lien
        if lien and not self.attend:
            self.page.ouvrir(lien, self)

    def peindre(self):
        c, px, allumee, large = COULEURS, self.px, self.position.allumee, self.grille.cote
        self.itemconfigure("plaque", image=self.grille.plaque(allumee, self.dessus, self.vise))
        self.itemconfigure("icone", fill=FOND if allumee else c["doux"])
        self.itemconfigure("mot", text=self.attend or self.position.mot, fill=c["ok" if allumee else "doux"])
        self.coords("mot", large - px(self.MARGE), px(self.MARGE + self.ROND))
        nom, ligne = self.reglage.nom, polices.Font(self, police(10, True)).metrics("linespace")
        self.itemconfigure("nom", text=nom, fill=c["texte" if allumee else "doux"], width=large - 2 * px(self.MARGE))
        while (boite := self.bbox("nom")) and boite[3] - boite[1] > 2.5 * ligne:  # deux lignes au plus
            nom = nom[:-1]
            self.itemconfigure("nom", text=f"{nom.rstrip()}…")

    # Ce que devient une action : voir PageListe.

    def attendre(self, en_file):
        self.attend = "En attente…" if en_file else "En cours…"
        self.peindre()

    def finir(self, reussi, phrase, *suites):
        self.attend = ""
        if reussi:
            self.reglage = self.reglage._replace(rang=self.suivante)
        self.page.recevoir(suites)
        self.peindre()
        self.page.annoncer(self, phrase, reussi)
        self.page.compter()

    def dire(self, phrase):
        self.page.annoncer(self, phrase, False)


class Grille(tk.Frame):
    """Les tuiles, sur autant de colonnes que la largeur en permet. Celles de même aspect partagent leur image."""

    LARGEUR, ECART = 160, 8  # d'une tuile au moins ; entre deux

    def __init__(self, page, parent, reglages):
        super().__init__(parent, bg=FOND)
        self.page, self.large, self.cote, self.plaques = page, 0, 0, {}
        self.tuiles = [Tuile(self, x) for x in reglages]
        self.bind("<Configure>", lambda e: self._ranger(e.width))

    def _ranger(self, large):
        if large != self.large:
            self.large, self.plaques = large, {}
            self._placer()

    def _placer(self):
        px = self.page.app.px
        pas, haut = self.large + px(self.ECART), px(Tuile.HAUTEUR + self.ECART)
        colonnes = max(1, pas // px(self.LARGEUR + self.ECART))
        self.cote = pas // colonnes - px(self.ECART)
        for i, x in enumerate(self.tuiles):
            x.place(x=i % colonnes * pas // colonnes, y=i // colonnes * haut)
            x.configure(width=self.cote)
            x.peindre()
        self.configure(height=-(-len(self.tuiles) // colonnes) * haut)

    def recevoir(self, reglage):
        """Un réglage qui vient de changer, ou de s'ajouter."""
        sienne = next((x for x in self.tuiles if x.reglage.cle == reglage.cle), None)
        if sienne:
            sienne.reglage = reglage
            sienne.peindre()
        else:
            self.tuiles.append(Tuile(self, reglage))
            self.tuiles.sort(key=lambda x: ORDRE.index(x.reglage.cle) if x.reglage.cle in ORDRE else len(ORDRE))
            self._placer()

    def plaque(self, allumee, dessus, vise):
        cle = allumee, dessus, vise
        if cle not in self.plaques:
            px, c, l, h, r = self.page.app.px, COULEURS, self.cote, self.page.app.px(Tuile.HAUTEUR), self.page.app.px(12)
            fond = (melange(ALLUMEE, c["ok"], 0.09) if dessus else ALLUMEE) if allumee else c["carte"] if dessus else FOND
            bord = px(2) if vise else 0 if allumee else px(1)
            plan = Planche(l, h, FOND)
            if bord:
                plan.rectangle(0, 0, l, h, r, c["ok" if vise else "trait"])
            plan.rectangle(bord, bord, l - 2 * bord, h - 2 * bord, r - bord, fond)
            milieu = px(Tuile.MARGE + Tuile.ROND)
            plan.disque(milieu, milieu, px(Tuile.ROND), c["ok" if allumee else "trait"])
            self.plaques[cle] = plan.vers()
        return self.plaques[cle]


class Titre(tk.Frame):
    """Un titre qui se déplie : un clic, Entrée ou Espace appelle `montrer(ouvert)`. La page retient ceux qui sont ouverts."""

    def __init__(self, page, parent, texte, montrer, gras=True, couleur="texte", devant=False):
        px, c = page.app.px, COULEURS
        super().__init__(parent, bg=FOND, cursor="hand2", takefocus=True, highlightthickness=px(1), highlightbackground=FOND, highlightcolor=c["ok"])
        self.page, self.cle, self.montrer, self.ouvert = page, texte, montrer, False
        self.nom = page.app.texte(self, lier(texte), 10, gras, couleur)
        self.chevron = tk.Label(self, text=DEPLIER, font=icone(8), fg=c["doux"], bg=FOND, bd=0, padx=0, pady=0)
        if devant:
            self.chevron.pack(side="left", padx=(px(3), px(13)))
        self.nom.pack(side="left")
        if not devant:
            self.chevron.pack(side="left", padx=px(8), pady=(px(2), 0))
        for x in (self, self.nom, self.chevron):
            x.bind("<Button-1>", lambda _: self.basculer())
        for touche in ("<Return>", "<space>"):
            self.bind(touche, lambda _: self.basculer())

    def basculer(self):
        self.afficher(not self.ouvert)
        (self.page.ouverts.add if self.ouvert else self.page.ouverts.discard)(self.cle)

    def afficher(self, ouvert):
        self.ouvert = ouvert
        self.chevron.configure(text=REPLIER if ouvert else DEPLIER)
        self.montrer(ouvert)

    def reprendre(self):
        """Comme l'utilisateur l'avait laissé avant la dernière vérification."""
        if self.cle in self.page.ouverts:
            self.afficher(True)


class Repli(tk.Frame):
    """Ce qui n'a pas besoin d'être vu tout de suite. `construire(cadre)` le remplit à la première ouverture."""

    def __init__(self, page, parent, texte, construire, part=1):
        px = page.app.px
        super().__init__(parent, bg=FOND)
        self.pack(fill="x")
        tk.Frame(self, bg=COULEURS["trait"], height=1).pack(fill="x")
        self.construire, self.cadre = construire, None
        self.titre = Titre(page, self, texte, self._montrer, gras=False, couleur="doux", devant=True)
        self.titre.pack(fill="x", pady=px(11))
        page.suivre(self.titre.nom, px(RETRAIT + 2), part)
        self.titre.reprendre()

    def _montrer(self, ouvert):
        if not self.cadre:
            self.cadre = tk.Frame(self, bg=FOND)
            self.construire(self.cadre)
        self.cadre.pack(fill="x") if ouvert else self.cadre.pack_forget()


class Rangee(tk.Frame):
    """Une chose à corriger, ou un programme ouvert : le bouton agit, un clic sur le titre explique."""

    def __init__(self, page, parent, ligne, symbole="", couleur="doux", part=1, tout=False):
        px, c = page.app.px, COULEURS
        super().__init__(parent, bg=FOND)
        self.pack(fill="x")
        self.page, self.ligne, self.lien, self.part, self.tout = page, ligne, ligne.lien, part, tout
        self.avant, self.faite, self.compte = (symbole, c[couleur]), False, None
        self.columnconfigure(0, minsize=px(RETRAIT))
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, minsize=px(44))
        tk.Frame(self, bg=c["trait"], height=1).grid(row=0, column=0, columnspan=3, sticky="ew")
        self.marque = tk.Label(self, text=symbole, font=icone(13), fg=c[couleur], bg=FOND, bd=0, padx=0)
        self.marque.grid(row=1, column=0, sticky="w")
        textes = tk.Frame(self, bg=FOND)
        textes.grid(row=1, column=1, sticky="ew", pady=px(6))
        self.titre = Titre(page, textes, ligne.titre, self._montrer) if ligne.detail else None
        self.nom = self.titre.nom if self.titre else page.app.texte(textes, lier(ligne.titre), 10, True)
        (self.titre or self.nom).pack(anchor="w", padx=(0 if self.titre else px(1), 0))  # l'épaisseur du cadre d'un Titre
        self.note = page.app.texte(textes, lier(ligne.note), 9, couleur="doux")
        if ligne.note:
            self.note.pack(anchor="w", padx=(px(1), 0))
        self.detail = page.app.texte(self, lier(ligne.detail), 10, couleur="doux")
        page.suivre(self.detail, px(RETRAIT), part)
        self.bouton = None
        if ligne.bouton:
            self.bouton = page.petit(self, ligne.bouton, lambda: page.ouvrir(self.lien, self))
            self.bouton.grid(row=1, column=2, padx=(px(10), 0))
        self._serrer()
        if self.titre:
            self.titre.reprendre()

    def _serrer(self):
        """Le titre s'arrête avant le bouton, dont la largeur change avec le texte."""
        px = self.page.app.px
        pris = px(RETRAIT) + (self.bouton.winfo_reqwidth() + px(10) if self.bouton and self.bouton.winfo_manager() else 0)
        self.page.suivre(self.nom, pris + px(26), self.part)
        self.page.suivre(self.note, pris, self.part)

    def _montrer(self, ouvert):
        if ouvert:
            self.detail.grid(row=2, column=1, columnspan=2, sticky="w", padx=(self.page.app.px(1), 0), pady=(0, self.page.app.px(11)))
        else:
            self.detail.grid_remove()

    def _proposer(self, texte, lien, libre=True):
        self.lien = lien
        self.bouton.activer(libre, texte)
        self._serrer()

    # Ce que devient une action : voir PageListe.

    def attendre(self, en_file):
        if self.compte:
            self.after_cancel(self.compte)
            self.compte = self.page.essai = None
            self.lien = self.ligne.lien  # l'essai est fini : « Réessayer » en recommence un
        self._proposer("En attente…" if en_file else "En cours…", self.lien, False)

    def finir(self, reussi, phrase, *suites):
        ici = self.winfo_rooty()
        suite = self.page.recevoir(suites)
        if reussi:
            self.faite = not self.faite  # « Réactiver » et « Rouvrir » reviennent en arrière
            symbole, couleur = (self.page.app.VALIDE, COULEURS["ok"]) if self.faite else self.avant
            self.marque.configure(text=symbole, fg=couleur)
        self.dire(phrase, "alerte" if reussi is False else "doux")
        if suite:
            texte, lien, *sinon = suite
            self._proposer(texte, lien)
            if sinon:
                self._compter(texte, *sinon)
        elif reussi:
            self.bouton.grid_remove()
            self._serrer()
        else:
            self._proposer("Réessayer", self.lien)
        self.page.compter()
        self.page.tenir(self, ici)

    def dire(self, phrase, couleur="alerte"):
        self.note.pack_forget()
        self.detail.configure(text=lier(phrase), fg=COULEURS[couleur])
        (self.titre.afficher if self.titre else self._montrer)(True)

    def _compter(self, texte, reste, sinon):
        """Sans clic à temps, c'est l'autre lien qui est suivi."""
        if reste:
            self._proposer(f"{texte} ({reste})", self.lien)
            self.page.essai, self.compte = self, self.after(SECONDE_MS, self._compter, texte, reste - 1, sinon)
        else:
            self.page.ouvrir(sinon, self)


class Accord(tk.Frame):
    """Ce que « Tout corriger » va faire, à confirmer avant."""

    def __init__(self, page, parent, rangees, part):
        px, fond = page.app.px, COULEURS["carte"]
        super().__init__(parent, bg=FOND)
        self.page, self.rangees = page, rangees
        self.fond = tk.Label(self, bg=FOND, bd=0)
        self.fond.place(x=0, y=0)
        self.bind("<Configure>", self._arrondir)
        # Une seule fois chaque avertissement, et le plus complet quand l'un commence comme un autre.
        notes = dict.fromkeys(x.strip(" .") for r in rangees for x in r.ligne.note.split(". ") if x)
        notes = [x for x in notes if not any(y != x and y.startswith(x) for y in notes)]
        texte = "\n".join(["Vigie va corriger :", *(f"•  {r.ligne.titre}" for r in rangees)])
        self.textes = [page.app.texte(self, lier(texte), 10, fond="carte"), page.app.texte(self, lier(". ".join(notes) + "." if notes else ""), 9, couleur="doux", fond="carte")]
        for x in self.textes[: 1 + bool(notes)]:
            x.pack(fill="x", padx=px(14), pady=(px(10), 0))
            page.suivre(x, px(28), part)
        bas = tk.Frame(self, bg=fond)
        bas.pack(fill="x", padx=px(14), pady=px(12))
        lien = "faire:tout\t" + "\n".join(r.lien.removeprefix("faire:") for r in rangees)
        self.oui = page.petit(bas, "Tout corriger", lambda: page.ouvrir(lien, self), principal=True)
        self.oui.pack(side="left")
        self.non = page.petit(bas, "Annuler", self.fermer)
        self.non.pack(side="left", padx=px(8))

    def _arrondir(self, e):
        plan = Planche(e.width, e.height, FOND)
        plan.rectangle(0, 0, e.width, e.height, self.page.app.px(12), COULEURS["carte"])
        self.image = plan.vers()  # tkinter efface une image que personne ne garde
        self.fond.configure(image=self.image)

    def fermer(self):
        self.page.accord = None
        self.page.compter()
        self.destroy()

    def attendre(self, en_file):
        self.oui.activer(False, "En attente…" if en_file else "En cours…")
        self.non.pack_forget()
        for r in self.rangees:
            r.attendre(True)

    def finir(self, reussi, phrase, *suites):
        self.page.recevoir(suites)
        self.page.raison = "" if reussi else phrase
        self.oui.activer(False, "Je revérifie…")

    def dire(self, phrase):
        self.textes[0].configure(text=lier(phrase))


class Niveaux(tk.Canvas):
    """Les niveaux d'image d'un jeu, côte à côte : un seul est choisi. Les flèches du clavier passent de l'un à l'autre."""

    HAUTEUR = 28

    def __init__(self, jeu, choix):
        self.px = px = jeu.page.app.px
        super().__init__(jeu, bg=FOND, width=1, height=px(self.HAUTEUR), highlightthickness=0, cursor="hand2", takefocus=True)
        self.jeu, self.choix, self.dessus, self.vise = jeu, choix, None, False
        self.pris = next((i for i, (_, _, pris) in enumerate(choix) if pris), None)
        self.create_image(0, 0, anchor="nw", tags="plaque")
        for i, (nom, _, _) in enumerate(choix):
            self.create_text(0, px(self.HAUTEUR) // 2, text=nom, font=police(9, True), tags=f"nom{i}")
        self.bind("<Configure>", lambda _: self.peindre())
        self.bind("<Motion>", lambda e: self._viser(self._rang(e.x), self.vise))
        self.bind("<Leave>", lambda _: self._viser(None, self.vise))
        self.bind("<FocusIn>", lambda _: self._viser(self.dessus, True))
        self.bind("<FocusOut>", lambda _: self._viser(self.dessus, False))
        self.bind("<Button-1>", lambda e: jeu.choisir(self._rang(e.x)))
        for touche, pas in (("<Left>", -1), ("<Right>", 1)):
            self.bind(touche, lambda _, pas=pas: jeu.choisir(min(len(choix) - 1, max(0, (self.pris or 0) + pas))))

    def _rang(self, x):
        return min(len(self.choix) - 1, max(0, x * len(self.choix) // max(1, self.winfo_width())))

    def _viser(self, dessus, vise):
        if (dessus, vise) != (self.dessus, self.vise):
            self.dessus, self.vise = dessus, vise
            self.peindre()

    def montrer(self, rang):
        self.pris = rang
        self.peindre()

    def peindre(self):
        large, n = self.winfo_width(), len(self.choix)
        if large < 9 * n:  # pas encore à l'écran
            return
        c, dessus = COULEURS, None if self.dessus == self.pris else self.dessus
        self.itemconfigure("plaque", image=self.jeu.page.image((large, n, self.pris, dessus, self.vise), self._dessiner))
        for i in range(n):
            self.coords(f"nom{i}", round((i + 0.5) * large / n), self.px(self.HAUTEUR) // 2)
            self.itemconfigure(f"nom{i}", fill=FOND if i == self.pris else c["texte"])

    def _dessiner(self, large, n, pris, dessus, vise):
        c, h, bord, part = COULEURS, self.px(self.HAUTEUR), self.px(2), large / n
        plan = Planche(large, h, FOND)
        plan.rectangle(0, 0, large, h, h / 2, c["ok" if vise else "trait"])
        if vise:
            plan.rectangle(bord, bord, large - 2 * bord, h - 2 * bord, h / 2 - bord, c["trait"])
        for rang, teinte in ((dessus, melange(c["trait"], c["texte"], 0.1)), (pris, c["texte"])):
            if rang is not None:
                plan.rectangle(rang * part + bord * vise, bord * vise, part - 2 * bord * vise, h - 2 * bord * vise, h / 2 - bord * vise, teinte)
        return plan


class Jeu(tk.Frame):
    """Un jeu et ses niveaux d'image. Un clic sur son nom montre ce que Vigie en a vu, et ce qui baisserait."""

    def __init__(self, page, parent, ligne, part):
        px = page.app.px
        super().__init__(parent, bg=FOND)
        self.pack(fill="x")
        self.page, self.ligne, self.libre = page, ligne, True
        tk.Frame(self, bg=COULEURS["trait"], height=1).pack(fill="x")
        haut = tk.Frame(self, bg=FOND)
        haut.pack(fill="x", pady=(px(7), px(5)))
        self.titre = Titre(page, haut, ligne.titre, self._montrer)
        self.titre.pack(side="left")
        self.fait = page.app.texte(haut, "", 9, couleur="ok")
        self.fait.pack(side="right")
        self.detail = page.app.texte(self, lier(ligne.detail), 10, couleur="doux")
        page.suivre(self.detail, 0, part)
        self.niveaux = Niveaux(self, ligne.choix)
        self.niveaux.pack(fill="x", pady=(0, px(11)))
        self.note = page.app.texte(self, lier(ligne.note), 9, couleur="doux")
        page.suivre(self.note, 0, part)
        if ligne.note:
            self.note.pack(fill="x", pady=(0, px(10)))
        self.titre.reprendre()

    def _montrer(self, ouvert):
        if ouvert:
            self.detail.pack(fill="x", pady=(0, self.page.app.px(8)), before=self.niveaux)
        else:
            self.detail.pack_forget()

    @property
    def choisi(self):
        return None if self.niveaux.pris is None else self.ligne.choix[self.niveaux.pris][0]

    def choisir(self, rang):
        if self.libre and rang != self.niveaux.pris:
            self.libre, self.avant = False, self.niveaux.pris
            self.niveaux.montrer(rang)
            self.page.ouvrir(self.ligne.choix[rang][1], self)

    def equilibrer(self):
        self.choisir(next(i for i, (nom, _, _) in enumerate(self.ligne.choix) if nom == NIVEAUX[EQUILIBRE]))

    # Ce que devient une action : voir PageListe.

    def attendre(self, en_file):
        self.fait.configure(text="En attente…" if en_file else "En cours…", fg=COULEURS["doux"])

    def finir(self, reussi, phrase, *suites):
        self.libre = True
        self.page.recevoir(suites)
        if reussi:
            self.note.pack_forget()
            self.fait.configure(text=phrase, fg=COULEURS["ok"])
        else:
            self.niveaux.montrer(self.avant)
            self.dire(phrase)
        self.page.compter()

    def dire(self, phrase):
        self.fait.configure(text="")
        self.note.configure(text=lier(phrase), fg=COULEURS["alerte"])
        self.note.pack(fill="x", pady=(0, self.page.app.px(10)))


class PageOptimiser(PageListe):
    def __init__(self, parent, app, verifier, agir):
        super().__init__(parent, app, verifier, "Je passe ton PC en revue : matériel, carte graphique, Windows, programmes et disques.", 60, agir, tuiles=8)
        self.bouton.principal = False  # ici, c'est « Tout corriger » qui compte
        self.bouton._peindre()
        self.ouverts = set()  # titres de ce qui est déplié, gardés d'une vérification à l'autre
        self.raison = ""  # ce que « Tout corriger » n'a pas pu faire, à dire une fois la page relue
        self.essai = self.redemarrage = None  # la rangée qui attend « Garder » ; la proposition de redémarrer
        self.images = {}

    @property
    def occupee(self):
        return super().occupee or bool(self.essai)

    def lancer(self):
        if self.essai:  # l'écran est à l'essai : sa rangée doit rester là pour le confirmer
            self.a_relire = True
        super().lancer()

    def _etat(self, vue):
        return "alerte" if any(p.ligne.etat == A_VOIR for p in vue.problemes) else "ok"

    # ------------------------------------------------------------ construction

    def _remplir(self, vue):
        zone, px = self.zone, self.app.px
        haut = zone.toile.canvasy(0)
        zone.vider()
        self.rangees, self.jeux, self.images, self.accord = [], [], {}, None
        self._reglages(vue.reglages)
        a_deux = bool(vue.jeux.lignes)
        colonnes = tk.Frame(zone.contenu, bg=FOND)
        if vue.problemes or a_deux:
            colonnes.pack(fill="x", pady=(px(8), 0))
        for i, (part, remplir) in enumerate(((GAUCHE, self._a_corriger), (1 - GAUCHE, self._tes_jeux)) if a_deux else ((1, self._a_corriger),)):
            colonnes.columnconfigure(i, weight=round(9 * part), uniform="colonne")
            colonne = tk.Frame(colonnes, bg=FOND)
            colonne.grid(row=0, column=i, sticky="new", padx=((0, px(ENTRE) // 2) if part == GAUCHE else (px(ENTRE) // 2, 0)) if a_deux else 0)
            remplir(colonne, vue, part)
        self._le_reste(vue)
        self._proposer_de_redemarrer(vue.redemarrer)
        self.compter()
        zone.defiler(haut)

    def suivre(self, texte, reserve, part=1):
        """Le texte va à la ligne au bord de sa colonne, qui prend `part` de la largeur."""
        self.zone.suivre(texte, reserve + (self.app.px(ENTRE) // 2 if part < 1 else 0), part)

    def petit(self, parent, texte, action, principal=False):
        return Bouton(parent, self.app.px, texte, action, principal, hauteur=30)

    def image(self, cle, dessiner):
        """Les images des niveaux, partagées par les jeux ; celles d'une autre largeur ne servent plus."""
        if cle not in self.images:
            self.images = {x: y for x, y in self.images.items() if x[0] == cle[0]}
            self.images[cle] = dessiner(*cle).vers()
        return self.images[cle]

    def _tete(self, parent, titre, dessus=12):
        """Le titre d'une partie, avec la place d'un bouton même quand il n'y en a pas."""
        px = self.app.px
        tete = tk.Frame(parent, bg=FOND)
        tete.pack(fill="x", pady=(px(dessus), px(10)))
        tk.Frame(tete, bg=FOND, height=px(30)).pack(side="left")
        self.app.grand(tete, titre, 13).pack(side="left")
        return tete

    def _reglages(self, reglages):
        px, contenu = self.app.px, self.zone.contenu
        tete = self._tete(contenu, "Réglages", 0)
        self.nombre = self.app.texte(tete, "", 10, couleur="doux")
        self.nombre.pack(side="left", padx=px(12), pady=(px(3), 0))
        self.conseilles = self.petit(tete, "Activer les conseillés", self._activer_les_conseilles)
        self.grille = Grille(self, contenu, reglages)
        self.grille.pack(fill="x")
        cadre = tk.Frame(contenu, bg=FOND)
        cadre.pack(fill="x", pady=(px(2), 0))
        cadre.rowconfigure(0, minsize=px(38))  # deux lignes : la suite ne bouge pas quand le texte change
        self.aide = self.app.texte(cadre, REPOS, 10, couleur="doux")
        self.aide.grid(sticky="nw")
        self.suivre(self.aide, 0)
        self.annonce, self.visee = (REPOS, "doux"), None  # ce qui vient de changer ; la tuile que l'on montre

    def _a_corriger(self, colonne, vue, part):
        self.part, self.tete = part, self._tete(colonne, "À corriger" if vue.problemes else "Rien à corriger")
        self.tout = self.petit(self.tete, "Tout corriger", self._demander_l_accord, principal=True)
        if self.raison:
            dit = self.app.texte(colonne, lier(self.raison), 10, couleur="alerte")
            dit.pack(fill="x", pady=(0, self.app.px(10)))
            self.suivre(dit, 0, part)
            self.raison = ""
        presses = [p for p in vue.problemes if p.ligne.etat == A_VOIR]
        autres = [p for p in vue.problemes if p.ligne.etat != A_VOIR]
        for p in presses or autres:
            self._ranger(colonne, p, part)
        if presses and autres:
            cadre = Repli(self, colonne, f"{len(autres)} autre{'s' * (len(autres) > 1)}", None, part)
            cadre.titre.cle = "autres"  # leur nombre change
            cadre.cadre = tk.Frame(cadre, bg=FOND)
            for p in autres:
                self._ranger(cadre.cadre, p, part)
            cadre.titre.reprendre()

    def _ranger(self, parent, point, part):
        clic, ligne = en_un_clic(point.ligne), point.ligne
        presse = ligne.etat == A_VOIR
        self.rangees.append(Rangee(self, parent, ligne, self.app.ATTENTION if presse and clic else OUTIL, "alerte" if presse and clic else "doux", part, point.tout))

    def _tes_jeux(self, colonne, vue, part):
        self.equilibre = self.petit(self._tete(colonne, "Tes jeux"), "Tous en Équilibré", self._tout_equilibrer)
        self.a_equilibrer = vue.jeux.ensemble
        dit = self.app.texte(colonne, lier("Équilibré baisse ce qui coûte cher et se voit peu. Max d'images va plus loin. « Mes réglages » remet tout comme avant."), 9, couleur="doux")
        dit.pack(fill="x", pady=(0, self.app.px(10)))
        self.suivre(dit, 0, part)
        self.jeux = [Jeu(self, colonne, x, part) for x in vue.jeux.lignes]

    def _dire_en_plus(self, parent, titre, paragraphes):
        """Un repli de textes : [(intertitre ou "", texte)]."""

        def construire(cadre):
            px = self.app.px
            for nom, texte in paragraphes:
                if nom:
                    self.app.texte(cadre, lier(nom), 10, True).pack(fill="x", padx=(px(RETRAIT + 1), 0))
                dit = self.app.texte(cadre, lier(texte), 10, couleur="doux")
                dit.pack(fill="x", padx=(px(RETRAIT + 1), 0), pady=(0, px(11)))
                self.suivre(dit, px(RETRAIT + 1))

        Repli(self, parent, titre, construire)

    def _le_reste(self, vue):
        bas = tk.Frame(self.zone.contenu, bg=FOND)
        bas.pack(fill="x", pady=(self.app.px(20), 0))
        self.programmes = None
        if vue.programmes:
            tete, *lignes = vue.programmes
            self.programmes = Repli(self, bas, tete.titre, lambda cadre: [Rangee(self, cadre, x._replace(note=x.detail, detail=""), self.app.ATTENTION if x.etat == A_VOIR else "", "alerte") for x in lignes])
        if vue.jeux.ailleurs:
            conseil = "Vigie ne touche pas à leurs fichiers. Baisse d'abord les ombres, puis les effets et les reflets : c'est ce qui coûte le plus."
            self._dire_en_plus(bas, f"À régler dans le menu du jeu : {', '.join(vue.jeux.ailleurs)}", [("", conseil)])
        bons = sum(map(len, vue.bons.values()))
        paragraphes = [(theme, f"{x[0][0].upper()}{', '.join(x)[1:]}.") for theme, x in vue.bons.items()] + [(x.titre, x.detail) for x in vue.laisser]
        if paragraphes:
            self._dire_en_plus(bas, f"{bons} point{'s' * (bons > 1)} déjà au mieux", paragraphes)

    def _proposer_de_redemarrer(self, oui):
        """Tout en bas, hors de ce qui défile : rien ne bouge sous la souris quand il arrive."""
        if self.redemarrage:
            self.redemarrage.destroy()
            self.redemarrage = None
        if oui:
            px = self.app.px
            self.redemarrage = tk.Frame(self, bg=FOND)
            self.redemarrage.pack(side="bottom", fill="x", padx=px(28), pady=(0, px(12)), before=self.zone)
            Rangee(self, self.redemarrage, REDEMARRER, self.app.INFORMATION, "alerte")

    # ------------------------------------------------------------ actions

    def tenir(self, rangee, ici):
        """Une tuile de plus peut pousser la suite vers le bas : ce qui est sous la souris reste où il était."""
        self.update_idletasks()
        pousse = rangee.winfo_rooty() - ici
        if pousse:
            self.zone.defiler(self.zone.toile.canvasy(0) + pousse)

    def ouvrir(self, lien, piece):
        if lien == "voir:programmes":
            self._voir_les_programmes()
        else:
            super().ouvrir(lien, piece)

    def recevoir(self, suites):
        """Range ce qu'une action demande à la page ; renvoie le bouton qui remplace le sien, s'il y en a un."""
        bouton = None
        for x in suites:
            if isinstance(x, Reglage):
                self.grille.recevoir(x)
            elif x == RELIRE:
                self.a_relire = True
            elif x == A_REDEMARRER:
                if not self.redemarrage:
                    self._proposer_de_redemarrer(True)
            else:
                bouton = x
        return bouton

    def compter(self):
        """Accorde le titre, les nombres et les boutons d'ensemble à ce qui vient de changer."""
        reglages = [x.reglage for x in self.grille.tuiles]
        allumes, conseils = sum(x.positions[x.rang].allumee for x in reglages), sum(map(conseille, reglages))
        coupes, s = len(reglages) - allumes, "s" * (conseils > 1)
        self.nombre.configure(text=f"{allumes} activé{'s' * (allumes > 1)}" + f", {coupes} coupé{'s' * (coupes > 1)}" * bool(coupes))
        self.conseilles.configure(text=f"Activer le{s} conseillé{s}")
        restent = [r for r in self.rangees if not r.faite]
        boutons = [(self.conseilles, conseils), (self.tout, len(self._en_lot()) > 1 and not self.accord)]
        if self.jeux:
            boutons.append((self.equilibre, len(self._a_equilibrer()) > 1))
        for bouton, utile in boutons:
            bouton.pack(side="right") if utile else bouton.pack_forget()
        if not self.en_cours:
            self.champ.dire(intitule(len(restent), conseils), self.champ.detail["text"], "alerte" if any(r.ligne.etat == A_VOIR for r in restent) else "ok")

    def expliquer(self, tuile):
        """Sous les tuiles : ce que fait celle que l'on montre, sinon ce qui vient de changer."""
        texte, couleur = (tuile.position.aide, "doux") if tuile else self.annonce
        self.visee = tuile
        self.aide.configure(text=lier(texte), fg=COULEURS[couleur])

    def annoncer(self, tuile, phrase, reussi):
        self.annonce = f"{tuile.reglage.nom} : {phrase[0].lower()}{phrase[1:]}" if self.visee is not tuile else phrase, "texte" if reussi else "alerte"
        if self.visee in (None, tuile):
            self.expliquer(None)
            self.visee = tuile if self.visee else None

    def _activer_les_conseilles(self):
        for x in self.grille.tuiles:
            if conseille(x.reglage):
                x.cliquer()

    def _en_lot(self):
        return [r for r in self.rangees if r.tout and not r.faite]

    def _demander_l_accord(self):
        self.accord = Accord(self, self.tete.master, self._en_lot(), self.part)
        self.accord.pack(fill="x", pady=(0, self.app.px(10)), after=self.tete)
        self.compter()

    def _a_equilibrer(self):
        return [x for x in self.jeux if x.ligne.titre in self.a_equilibrer and x.choisi == NIVEAUX[""]]

    def _tout_equilibrer(self):
        for x in self._a_equilibrer():
            x.equilibrer()

    def _voir_les_programmes(self):
        if self.programmes:
            if not self.programmes.titre.ouvert:
                self.programmes.titre.basculer()
            self.update_idletasks()
            self.zone.defiler(self.programmes.winfo_rooty() - self.zone.contenu.winfo_rooty())
