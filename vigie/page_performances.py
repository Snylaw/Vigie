"""Écran « Performances » : le PC en direct, et ce qui a limité chaque partie."""

import tkinter as tk
from datetime import datetime
from tkinter import ttk

import comparaison
import diagnostic
from dessin import COULEURS, Bandeau, Champ, Panneau, Rond, chiffre, melange
from droits import ABSENT, BIENTOT, DONNE, SANS_EFFET
from lisse import Planche
from moteur import nombre
from performances import CHAUD, FIL, GPU, LIBRE, PLAFOND, VERDICTS, Resume, cadence, limite_probable, nom_du_processeur

COURBE = 120  # secondes affichées
RECENTES = 30  # secondes prises en compte dans le verdict en direct
CHUTE = 0.6  # sous cette part de la cadence habituelle, le trait passe à l'orange
# Tant que Vigie ne compte pas seule : (ce qu'en dit le bandeau, son bouton, ce qu'en dit la comparaison)
ACCORDS = {
    ABSENT: ("Vigie ne voit pas les images par seconde de tes jeux. Donne ton accord une seule fois, et elle les comptera à chaque partie.", "Autoriser", "Autorise d'abord Vigie à compter les images par seconde, en haut de cet écran."),
    BIENTOT: ("C'est accordé : dès le prochain démarrage de ton PC, Vigie comptera les images par seconde de tes jeux sans rien te demander.", "Dès maintenant", "Vigie comptera les images par seconde dès le prochain démarrage de ton PC."),
    SANS_EFFET: ("Vigie ne voit pas les images par seconde de tes jeux. Windows réserve cette mesure à l'administrateur.", "Débloquer", "Ouvre l'accès complet pour que Vigie voie les images par seconde."),
}
JUSQU_A_SA_FERMETURE = "Vigie compte les images par seconde, mais seulement jusqu'à ce que tu la fermes. Donne ton accord une seule fois, et elle les comptera à chaque partie."


def expliquer(partie):
    """Ce qui limitait cette partie, et quoi faire."""
    jeu, limite = partie["jeu"], partie["limite"]
    if limite == FIL and not partie.get("images/s le plus souvent"):
        images = int(partie.get("images/s") or 0)
        if proche := limite_probable(partie):
            return f"{jeu} : un cœur du processeur était à fond, mais avec {images} images par seconde, le jeu était sans doute à sa limite de {proche}. Dans ce cas, rien ne le freinait, et baisser la qualité n'y changerait rien."
        if not images:
            return f"{jeu} : un cœur du processeur était à fond, mais Vigie ne voyait pas les images par seconde. Si le jeu était déjà à sa limite, rien ne le freinait ; sinon, baisse les ombres et la distance d'affichage."
    titre, conseil = VERDICTS.get(limite, ("", ""))
    return f"{jeu} : {titre[:1].lower() + titre[1:]}. {conseil}"


class Jauge(Panneau):
    """Un chiffre en grand, sa courbe des 2 dernières minutes et une précision."""

    def __init__(self, parent, app, titre):
        c, px = app.c, app.px
        super().__init__(parent, px)
        self.photo = self.dernier = None
        app.texte(self, titre, 10, couleur="doux").pack(fill="x", padx=px(16), pady=(px(9), 0))
        self.valeur = app.texte(self, "–")
        self.valeur.configure(font=chiffre(20))
        self.valeur.pack(fill="x", padx=px(16))
        self.toile = tk.Canvas(self, height=px(24), bg=c["carte"], highlightthickness=0)
        self.toile.pack(fill="x", padx=px(16), pady=(0, px(4)))
        self.toile.create_image(0, 0, anchor="nw", tags="courbe")
        self.toile.bind("<Configure>", lambda _: self.repeindre())
        self.detail = app.texte(self, "", 9, couleur="doux")
        self.detail.pack(fill="x", padx=px(16), pady=(0, px(9)))
        self.detail.bind("<Configure>", lambda e: self.detail.configure(wraplength=e.width))

    def repeindre(self):
        if self.dernier:
            self.montrer(*self.dernier)

    def montrer(self, valeur, detail, serie):
        """`serie` : pourcentages, du plus ancien au plus récent ; None pour un trou."""
        self.dernier = valeur, detail, serie
        self.valeur.configure(text=valeur)
        self.detail.configure(text=detail)
        largeur, hauteur = self.toile.winfo_width() // 4 * 4, self.toile.winfo_height()
        if largeur < 40:
            return
        plan, pas, marge = Planche(largeur, hauteur, self["bg"]), largeur / (COURBE - 1), self.px(2)
        points = [(largeur - i * pas, hauteur - marge - min(v, 100) / 100 * (hauteur - 2 * marge)) for i, v in enumerate(reversed(serie)) if v is not None]
        plan.courbe([(0, hauteur - marge), (largeur, hauteur - marge)], COULEURS["trait"], 1)
        if len(points) > 1:
            plan.courbe(points[::-1], COULEURS["accent"], self.px(2) * 0.8, melange(self["bg"], COULEURS["accent"], 0.14))
        self.photo = plan.vers(self.photo)
        self.toile.itemconfigure("courbe", image=self.photo)


class Images(Rond):
    """Les images par seconde des 2 dernières minutes, ou l'effort de la carte graphique hors d'un jeu."""

    TOUR, VIDE, TITRE = COURBE, 5, 15

    def __init__(self, parent, px):
        super().__init__(parent, px)
        self.vue = None  # heure de la dernière mesure dessinée
        self.dit = ("–", "", "")

    def montrer(self, points, serie, plafond, unite, titre):
        """`serie` : une valeur ou None par mesure de `points`. Une chute brutale passe à l'orange."""
        dernier = next(p for p in reversed(points) if p)
        self.derniere += max(1, round(dernier.t - self.vue)) if self.vue and dernier.t != self.vue else 0
        self.vue = dernier.t
        if titre != self.dit[2]:  # le jeu vient de s'ouvrir ou de se fermer : l'ancienne valeur n'a plus la même unité
            self.vise = None
        connus = sorted(v for v in serie if v is not None)
        seuil = connus[len(connus) // 2] * CHUTE if unite == "" and connus else 0
        self.traits = {}
        for i, (p, v) in enumerate(zip(reversed(points), reversed(serie))):
            if v is not None and i < self.TOUR - self.VIDE:
                self.traits[self.derniere - i] = (min(1, v / plafond), "alerte" if v < seuil else "accent", (v, p.t))
        actuel = next((v for v in reversed(serie[-5:]) if v is not None), None)
        self.dit = ("–" if actuel is None else actuel, unite, titre)
        self.dessiner()

    def _ecrire(self):
        nombre, unite, titre = self.dit
        if self.vise:
            nombre, titre = self.vise[0], datetime.fromtimestamp(self.vise[1]).strftime("%H:%M:%S")
        self._centrer(nombre, unite, titre, "", COULEURS["texte"])


class AvantApres(tk.Frame):
    """Ce que le dernier changement de réglage a donné, pour le jeu de la partie choisie."""

    def __init__(self, parent, app):
        c, px = app.c, app.px
        super().__init__(parent, bg=c["fond"])
        self.c = c
        chiffres = tk.Frame(self, bg=c["fond"])
        chiffres.pack(side="right", padx=(px(24), px(14)))
        self.cases = []
        for colonne, quand in ((0, "avant"), (2, "après")):
            case = [app.texte(chiffres, "", taille, couleur="doux") for taille in (9, 9, 9)]
            case[1].configure(font=chiffre(22))
            for ligne, x in enumerate(case):
                x.grid(row=ligne, column=colonne, sticky="w")
            self.cases.append((quand, case))
        self.fleche = app.texte(chiffres, "", couleur="doux")
        self.fleche.configure(font=chiffre(16))
        self.fleche.grid(row=1, column=1, padx=px(14))
        self.titre = app.grand(self, "", 13)
        self.titre.pack(fill="x")
        self.detail = app.texte(self, "", 10, couleur="doux")
        self.detail.pack(fill="x", pady=(px(3), 0))
        for x in (self.titre, self.detail):
            x.bind("<Configure>", lambda e: e.widget.configure(wraplength=e.width))

    def montrer(self, r):
        """`r` : une Comparaison."""
        self.titre.configure(text=r.titre)
        self.detail.configure(text=r.detail)
        for (quand, (haut, milieu, bas)), cote, teinte in zip(self.cases, (r.avant, r.apres), ("doux", {"doux": "texte"}.get(r.etat, r.etat))):
            haut.configure(text=f"{quand if r.avant else 'images/s'}" if cote else "")
            milieu.configure(text=cote.moyenne if cote else "", fg=self.c[teinte])
            bas.configure(text=f"au pire {cote.pire}" if cote else "")
        self.fleche.configure(text="→" if r.avant else "")


class PagePerformances(tk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, bg=app.c["fond"])
        self.app, px = app, app.px
        self.processeur = nom_du_processeur()
        self.fiches = {}
        self.champ = champ = Champ(self, px, "Performances")
        champ.pack(fill="x")
        champ.dire("Mesure en cours…", "Quelques secondes suffisent.", "doux")
        self.bandeau = Bandeau(self, app, action=self._autoriser)

        milieu = tk.Frame(self, bg=app.c["fond"])
        milieu.pack(fill="x", padx=px(28), pady=(px(12), 0))
        carte = Panneau(milieu, px, rayon=24)
        carte.pack(side="left", fill="y")
        self.cadran = Images(carte, px)
        self.cadran.pack(expand=True, padx=px(12), pady=px(8))
        # Le cadran grandit avec la fenêtre, sans écraser la liste des parties.
        self.bind("<Configure>", lambda e: self.cadran.configure(width=(cote := max(px(230), min(px(460), round(e.height * 0.35)))), height=cote))
        grille = tk.Frame(milieu, bg=app.c["fond"])
        grille.pack(side="left", fill="both", expand=True, padx=(px(12), 0))
        self.jauges = {}
        for i, (cle, titre) in enumerate((("gpu", "Carte graphique"), ("processeur", "Processeur"), ("vram", "Mémoire graphique"), ("memoire", "Mémoire du PC"))):
            j = self.jauges[cle] = Jauge(grille, app, titre)
            j.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0, px(10)) if i % 2 == 0 else 0, pady=(0, px(10)) if i < 2 else 0)
            grille.rowconfigure(i // 2, weight=1)
            grille.columnconfigure(i % 2, weight=1, uniform="jauge")

        app.grand(self, "Tes parties", 13).pack(fill="x", padx=px(28), pady=(px(10), px(4)))
        colonnes = (("debut", "Début", 110), ("jeu", "Jeu", 170), ("duree", "Durée", 95), ("images", "Images/s", 130), ("gpu", "Carte graphique", 125), ("limite", "Ce qui freinait", 180))
        self.explication = app.texte(self, "", 10, height=2)
        self.explication.configure(anchor="nw")
        self.explication.pack(side="bottom", fill="x", padx=px(28), pady=(px(4), px(12)))
        self.explication.bind("<Configure>", lambda e: self.explication.configure(wraplength=e.width))
        self.comparaison = AvantApres(self, app)
        self.comparaison.pack(side="bottom", fill="x", padx=px(28), pady=(px(10), px(4)))
        carte = Panneau(self, px)
        carte.pack(fill="both", expand=True, padx=px(28))
        self.liste = ttk.Treeview(carte, columns=[x[0] for x in colonnes], show="headings", height=3)
        for cle, nom, largeur in colonnes:
            self.liste.heading(cle, text=nom, anchor="w")
            self.liste.column(cle, width=px(largeur), anchor="w")
        self.liste.pack(fill="both", expand=True, padx=px(16), pady=px(8))
        self.liste.bind("<<TreeviewSelect>>", self._expliquer)
        self.droits_changes(app.droits.visible)

    def droits_changes(self, etat):
        self.accord, complet = self.app.droits.accord, self.app.acces_complet
        if self.app.droits.garde or self.accord == DONNE or complet and self.accord != ABSENT:
            self.bandeau.pack_forget()
            return
        self.bandeau.manque, self.bandeau.nom, _ = ACCORDS[self.accord]
        if complet:
            self.bandeau.manque = JUSQU_A_SA_FERMETURE
        self.bandeau.suivre(etat)
        self.bandeau.pack(fill="x", padx=self.app.px(28), after=self.champ)

    def _autoriser(self):
        self.app.debloquer(toujours=self.accord == ABSENT)

    def montrer(self):
        self.droits_changes(self.app.droits.visible)  # l'accord a pu être retiré dans Optimisation
        self.remplir()

    def liberer(self):
        self.cadran.liberer()

    def remplir(self):
        """Relit les parties : à l'ouverture de l'écran, et quand l'une d'elles se termine."""
        self.liste.delete(*self.liste.get_children())
        self.fiches = {}
        self.finies = diagnostic.lire_parties(self.app.dossier)
        parties = [(x, False) for x in self.finies[-100:]]
        en_cours = self.app.surveillance.parties.en_cours()
        if en_cours:
            parties.append((en_cours, True))
        for x, encore in parties:
            debut = datetime.strptime(x["début"], "%Y-%m-%d %H:%M:%S").strftime("%d/%m %H:%M")
            temp = f", {x['température max (°C)']} °C" if x["température max (°C)"] else ""
            gpu = f"{x['carte graphique (%)']} %{temp}" if x["carte graphique (%)"] else "–"
            # Colonnes absentes des parties d'avant la 3.0, et vides quand Vigie ne pouvait pas compter.
            moyenne, basse = x.get("images/s"), x.get("images/s au pire")
            images = f"{moyenne}, au pire {basse}" if moyenne else "–"
            duree = self.app.duree(x["durée (s)"])
            ligne = self.liste.insert("", 0, values=(debut, x["jeu"], "En cours" if encore else duree, images, gpu, x["limite"]))
            self.fiches[ligne] = x
        if self.fiches:
            self.liste.selection_set(self.liste.get_children()[0])
        else:
            self.explication.configure(text="Joue au moins 2 minutes : Vigie suit la partie toute seule et te dit ici ce qui freinait le jeu.")
            self.comparaison.montrer(comparaison.comparer([], ""))

    def _expliquer(self, _):
        choix = self.liste.selection()
        if choix:
            x = self.fiches[choix[0]]
            self.explication.configure(text=expliquer(x))
            r = comparaison.comparer(self.finies, x["jeu"])
            if r.apres is None and self.accord != DONNE and not self.app.acces_complet:
                r = r._replace(detail=f"{ACCORDS[self.accord][2]} {r.detail}")
            self.comparaison.montrer(r)

    def mesure(self, points):
        """À chaque mesure, tant que l'écran est visible."""
        derniers = [p.pc if p else None for p in list(points)[-COURBE:]]
        connus = [e for e in derniers if e]
        if not connus:
            return
        e = connus[-1]
        recents = [x for x in derniers[-RECENTES:] if x]
        if len(recents) >= 5:
            limite = Resume(recents).limite()
            titre, conseil = VERDICTS[limite]
            # Une carte graphique à fond est normale en jeu ; le reste mérite un coup d'œil.
            self.champ.dire(f"{titre} en ce moment", conseil, "panne" if limite == CHAUD else "ok" if limite in (LIBRE, GPU, PLAFOND) else "alerte")
        mesures = list(points)[-COURBE:]
        cadences = [cadence(x.images) if x else None for x in derniers]
        if any(cadences[-5:]):  # un jeu tourne
            self.cadran.montrer(mesures, cadences, max(60, *(v for v in cadences if v)), "", "images par seconde")
        else:
            self.cadran.montrer(mesures, [x.gpu if x else None for x in derniers], 100, "%", "carte graphique")

        def montrer(cle, valeur, detail, lire):
            self.jauges[cle].montrer(valeur, detail, [lire(x) if x else None for x in derniers])

        carte = self.app.surveillance.sonde.carte
        temp = f"{e.temp} °C (limite {e.temp_limite})" if e.temp else ""
        video = f"partager ou filmer l'écran : {e.video} %" if (e.video or 0) >= 5 else ""
        nom = carte.nom.removeprefix("NVIDIA ").removeprefix("AMD ") if carte else ""
        montrer("gpu", "–" if e.gpu is None else f"{e.gpu} %", " · ".join(x for x in (temp, video) if x) or nom or "Pas de carte graphique reconnue", lambda x: x.gpu)
        montrer("processeur", f"{e.processeur} %", self.processeur, lambda x: x.processeur)
        montrer("memoire", f"{e.memoire} %", f"{nombre(self.app.memoire_go * e.memoire / 100)} Go utilisés sur {round(self.app.memoire_go)}", lambda x: x.memoire)
        if e.vram_total:
            montrer("vram", f"{round(100 * e.vram / e.vram_total)} %", f"{nombre(e.vram)} Go utilisés sur {round(e.vram_total)} · {nom}", lambda x: x.vram and 100 * x.vram / x.vram_total)
        else:
            montrer("vram", "–", "Partagée avec la mémoire du PC", lambda _: None)
