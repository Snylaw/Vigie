"""Logiciels et Pilotes : des cartes côte à côte, ce qui est à faire avant le reste."""

import re
import tkinter as tk

from dessin import COULEURS, FOND, VITE, Panneau, chiffre, icone, lier, melange
from lisse import Planche
from mouvement import animer, arreter, defile, deplier, occupe
from page_disques import Puce, suivre_sa_largeur
from page_liste import Carte, PageListe, TeteRepliable
from pilote_maj import RETOUR
from pilotes import MAJ, PANNE

_VERSIONS = re.compile(r"(.*)Installé : (.+)\. Nouvelle version : (.+)\.")
_NVIDIA = re.compile(r"Installé : ([^,]+?)(?:, du [\d/]+)?\. NVIDIA propose la (.+)\.")
# Le dessin de chaque genre de pilote, dans la police d'icônes de Windows.
GENRES = {
    "Carte graphique": "\ue7f4", "Wi-Fi": "\ue701", "Réseau par câble": "\ue839", "Bluetooth": "\ue702", "Son": "\ue767",
    "Carte mère": "\ue950", "Stockage": "\ueda2", "Périphériques": "\ue962",
}
AUTRE = "\ue772"
COCHE = "\ue73e"


class Pastille(tk.Canvas):
    """Le dessin d'un pilote dans un rond de la couleur de son état ; des ondes s'il attend."""

    ONDES = 3  # puis il se tient tranquille

    def __init__(self, parent, app, symbole, couleur, taille=40, onde=False):
        cote = -(-app.px(taille) // 4) * 4
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, width=cote, height=cote)
        self.app, self.symbole, self.couleur, self.cote = app, symbole, couleur, cote
        self.onde, self.restantes, self.photo = 1.0, 0, None
        self.repeindre()
        if onde:
            self.bind("<Map>", lambda _: self.battre(self.ONDES))

    def configure(self, cnf=None, **options):
        r = super().configure(cnf, **options)
        if "bg" in options:  # sa tuile s'éclaire sous la souris : son image suit
            self.repeindre()
        return r

    def battre(self, fois):
        arreter(self, "onde")
        self.restantes, self.onde = fois - 1, 0.0
        animer(self, "onde", 1.0, self.repeindre, 0.9, lambda: self.restantes > 0 and self.battre(self.restantes))

    def repeindre(self):
        cote, teinte, fond = self.cote, COULEURS[self.couleur], self["bg"]
        milieu, rayon = cote / 2, cote * 0.38
        plan = Planche(cote, cote, fond)
        if self.onde < 1:
            plan.disque(milieu, milieu, rayon + (milieu - rayon) * self.onde, melange(fond, teinte, 0.35 * (1 - self.onde)))
        plan.disque(milieu, milieu, rayon, melange(fond, teinte, 0.18))
        self.photo = plan.vers(self.photo)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self.photo)
        self.create_text(milieu, milieu, text=self.symbole, font=icone(14 if cote > self.app.px(44) else 11), fill=teinte)


class Jauge(tk.Canvas):
    """Une barre fine aux bouts ronds, qui se remplit en douceur."""

    def __init__(self, parent, px, couleur, haut=6):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0, height=px(haut), width=px(40))
        self.couleur, self.haut, self.part = couleur, px(haut), 0.0
        self.bind("<Configure>", lambda _: self.repeindre())

    def viser(self, part):
        animer(self, "part", max(0.0, min(1.0, float(part))), self.repeindre, 0.6)

    def repeindre(self):
        large, r = self.winfo_width(), self.haut / 2
        self.delete("all")
        if large <= self.haut:
            return
        plan = Planche(large, self.haut, self["bg"])
        plan.rectangle(0, 0, large, self.haut, r, melange(self["bg"], COULEURS["texte"], 0.09))
        if self.part > 0:
            plan.rectangle(0, 0, self.haut + (large - self.haut) * self.part, self.haut, r, COULEURS[self.couleur])
        self.photo = plan.vers(getattr(self, "photo", None))
        self.create_image(0, 0, anchor="nw", image=self.photo)


class Suivie(Carte):
    """Une carte qui dit à sa page quand son action est finie."""

    def finir(self, reussi, phrase, suite=None):
        super().finir(reussi, phrase, suite)
        self.page._avancer(self, reussi)


class Tiroir(Panneau):
    """Un groupe fermé : son rond, son nom, un aperçu de ce qu'il contient. Un clic, Entrée ou Espace l'ouvre."""

    def __init__(self, page, parent, titre, apercu, symbole, couleur, images, montrer):
        app, px = page.app, page.app.px
        super().__init__(parent, px)
        fond = self["bg"]
        self.configure(cursor="hand2", takefocus=True, highlightthickness=px(1), highlightbackground=parent["bg"], highlightcolor=COULEURS["accent"])
        self.page, self.cle, self.montrer, self.ouvert = page, titre, montrer, False
        self.part, self.photo = 0.0, None  # le chevron, de fermé à ouvert
        Pastille(self, app, symbole, couleur).pack(side="left", padx=(px(14), px(12)), pady=px(12))
        self.chevron = tk.Label(self, bg=fond, bd=0, padx=0, pady=0)
        self.chevron.pack(side="right", padx=(px(14), px(18)))
        for png in reversed(images[:5]):
            x = tk.Label(self, bg=fond, bd=0, padx=0, pady=0)
            x.image = tk.PhotoImage(master=self, data=png)  # tkinter efface une image que personne ne garde
            x.configure(image=x.image)
            x.pack(side="right", padx=px(3))
        corps = tk.Frame(self, bg=fond)
        corps.pack(side="left", fill="x", expand=True)
        app.texte(corps, titre, 11, True, fond="carte").pack(fill="x")
        if apercu:
            # Une seule ligne : un aperçu, coupé proprement plutôt que renvoyé à la ligne.
            app.texte(corps, apercu if len(apercu) <= 70 else apercu[:68].rstrip(" ,") + "…", 9, couleur="doux", fond="carte").pack(fill="x")
        self.repeindre()

        def cliquer(x):
            x.bind("<Button-1>", lambda _: self.basculer(), add=True)
            for y in x.winfo_children():
                cliquer(y)

        cliquer(self)
        for touche in ("<Return>", "<space>"):
            self.bind(touche, lambda _: self.basculer())
        page._vivre(self)

    def basculer(self):
        self.afficher(not self.ouvert)
        (self.page.ouverts.add if self.ouvert else self.page.ouverts.discard)(self.cle)
        if self.ouvert:  # ce qui s'ouvre sous le bas de l'écran ne se verrait pas : la vue suit, une fois le dépliage fini
            self.after(30, self._montrer_le_contenu)

    def _montrer_le_contenu(self):
        if not self.winfo_exists() or not self.ouvert:
            return
        if occupe(self):  # la photo du dépliage est encore devant : défiler dessous montrerait des lignes en double
            self.after(30, self._montrer_le_contenu)
            return
        zone = self.page.zone
        zone.update_idletasks()
        haut = self.master.winfo_rooty() - zone.contenu.winfo_rooty()  # le groupe : son titre et ce qu'il contient
        bas, visible, ici = haut + self.master.winfo_height(), zone.toile.winfo_height() - zone.couvert, zone.toile.canvasy(0)
        if bas > ici + visible:
            zone.mener(min(haut - self.page.app.px(8), bas - visible))

    def afficher(self, ouvert):
        self.ouvert = ouvert
        animer(self, "part", float(ouvert), self.repeindre)
        self.montrer(ouvert)

    def repeindre(self):
        cote = -(-self.page.app.px(16) // 4) * 4
        fond = self.chevron["bg"]
        plan, bout, pointe = Planche(cote, cote, fond), melange(0.38, 0.62, self.part) * cote, melange(0.62, 0.38, self.part) * cote
        plan.courbe([(0.2 * cote, bout), (0.5 * cote, pointe), (0.8 * cote, bout)], COULEURS["doux"], self.page.app.px(3) / 2)
        self.photo = plan.vers(self.photo)
        self.chevron.configure(image=self.photo)


class PageCartes(TeteRepliable, PageListe):
    """Le verdict en étiquettes, des tuiles qui vivent sous la souris, des groupes qui se déplient."""

    MONTE = 14

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.puces = tk.Frame(self.champ.titre.master, bg=FOND)
        self.ouverts = set()  # les groupes dépliés, gardés d'une vérification à l'autre
        self.resultat = None
        self.lot, self.faits_du_lot = [], 0  # ce qu'un bouton « Tout » a mis en file
        self._replier_la_tete()

    def _zone(self):
        self.corps = tk.Frame(self, bg=self.app.c["fond"])  # le bandeau et la zone qui défile
        return self.app.defilant(self.corps)

    def _montrer_bandeau(self):
        super()._montrer_bandeau()
        if self.bandeau.winfo_manager():  # sur le panneau, avec ce qui glisse
            self.bandeau.pack(in_=self.corps, before=self.zone, pady=(self.app.px(10), 0))
            self.bandeau.lift()
        self._placer_le_corps()  # avec ou sans bandeau, le panneau ne se pose pas au même endroit

    def lancer(self, cacher=False):
        if not self.occupee:
            self._entete(None)
        super().lancer(cacher)

    def _recevoir(self, r):
        if not isinstance(r, Exception):
            self.resultat = r
        super()._recevoir(r)
        if not self.ratee:
            self._entete(r)

    def _etiquettes(self, r):
        """[(symbole, texte, couleur)] ; vide : le titre de la vérification."""
        return []

    def _entete(self, r):
        """Le verdict en étiquettes, comme sur Disques. `r` à None : le titre et le détail ordinaires reviennent."""
        champ, app, px = self.champ, self.app, self.app.px
        for x in self.puces.winfo_children():
            x.destroy()
        self.puces.pack_forget()
        champ.titre.pack_forget()
        champ.detail.pack_forget()
        if r is None:
            champ.titre.pack(fill="x", pady=(px(2), 0))
            champ.detail.pack(fill="x", pady=(px(3), 0))
            return
        puces = self._etiquettes(r) or [(app.ATTENTION, r.titre, champ.etat if champ.etat in ("alerte", "panne") else "doux")]
        self.puces.pack(fill="x", pady=(px(16), px(4)))
        for symbole, texte, couleur in puces:
            Puce(self.puces, app, symbole, texte, couleur).pack(side="left", padx=(0, px(8)))
        champ.detail.pack(fill="x", pady=(px(8), 0))

    # ------------------------------------------------------------ briques

    def _grille(self, largeur, colonnes, parent=None):
        """Un cadre qui range ses tuiles sur `colonnes` colonnes au plus, moins si elles passaient sous `largeur` points. Renvoie de quoi en ajouter une."""
        px, tuiles, mises = self.app.px, [], [None]
        grille = tk.Frame(parent or self.zone.contenu, bg=FOND)
        grille.pack(fill="x")

        def marges(x):
            i, n = tuiles.index(x), mises[0][0]
            x.grid_configure(padx=(px(2) if i % n == 0 else px(5), px(2) if i % n == n - 1 else px(5)), pady=(px(2), px(8)))

        def ranger(large):
            if large < 40:
                return
            n = max(1, min(colonnes, large // px(largeur)))
            if mises[0] == (n, len(tuiles)):
                return  # redimensionner sans changer de colonnes ne coûte rien
            mises[0] = n, len(tuiles)
            for i in range(colonnes):
                grille.columnconfigure(i, weight=int(i < n), uniform="tuile" if i < n else "")
            for i, x in enumerate(tuiles):
                x.grid(row=i // n, column=i % n, sticky="nsew")
                marges(x)

        grille.bind("<Configure>", lambda e: ranger(e.width))

        def tuile():
            x = Panneau(grille, px)
            tuiles.append(x)
            x.corps = tk.Frame(x, bg=x["bg"])
            x.corps.pack(fill="both", expand=True, padx=px(14), pady=px(12))
            ranger(self.zone.toile.winfo_width())
            return x.corps

        return tuile

    def _vivre(self, panneau):
        """Sous la souris il s'éclaire, et son rond bat une fois."""
        panneau.reagir()
        dessus = [False]

        def voir():
            if not panneau.winfo_exists():
                return
            if defile(panneau):
                panneau.after(120, voir)
                return
            sous = panneau.winfo_containing(*panneau.winfo_pointerxy())
            ici = sous is not None and f"{sous}.".startswith(f"{panneau}.")
            if ici == dessus[0]:
                return
            dessus[0] = ici
            if ici:
                for x in pastilles:
                    x.battre(1)

        pastilles = []

        def suivre(x):
            if isinstance(x, Pastille):
                pastilles.append(x)
            x.bind("<Enter>", lambda _: voir(), add=True)
            x.bind("<Leave>", lambda _: panneau.after_idle(voir), add=True)
            for y in x.winfo_children():
                suivre(y)

        suivre(panneau)

    def _large(self, couleur):
        """Une carte sur toute la largeur, un filet de couleur au bord. Renvoie (la carte, où mettre son texte)."""
        px = self.app.px
        panneau = Panneau(self.zone.contenu, px)
        panneau.pack(fill="x", pady=(0, px(8)))
        tk.Frame(panneau, bg=COULEURS[couleur], width=px(4)).pack(side="left", fill="y", padx=(px(8), 0), pady=px(16))
        corps = tk.Frame(panneau, bg=panneau["bg"])
        return panneau, corps

    def _texte(self, parent, texte, taille=9, gras=False, couleur="texte"):
        """Un texte qui passe à la ligne à la largeur de sa tuile."""
        x = self.app.texte(parent, lier(texte), taille, gras, couleur, "carte")
        suivre_sa_largeur(x)
        return x

    def _titre(self, texte):
        self.app.grand(self.zone.contenu, texte, 13).pack(fill="x", pady=(self.app.px(14), self.app.px(8)))

    def _repli(self, texte, apercu="", symbole=AUTRE, couleur="accent", images=()):
        """Un tiroir fermé qu'un clic ouvre, en douceur. Renvoie où mettre son contenu."""
        bloc = tk.Frame(self.zone.contenu, bg=FOND)
        bloc.pack(fill="x", pady=(self.app.px(8), 0))
        dedans = tk.Frame(bloc, bg=FOND)
        tiroir = Tiroir(self, bloc, texte, apercu, symbole, couleur, [x for x in images if x], lambda ouvert: deplier(dedans, ouvert, lambda: dedans.pack(fill="x", pady=(self.app.px(8), 0)), dedans.pack_forget))
        tiroir.pack(fill="x")
        if texte in self.ouverts:
            tiroir.afficher(True)
        return dedans

    def _compte(self, parent, valeur, texte, couleur, ecrire=str):
        """Le grand chiffre de la page, qui monte jusqu'à sa valeur."""
        app, px = self.app, self.app.px
        nombre = tk.Label(parent, font=chiffre(32), fg=COULEURS[couleur], bg=parent["bg"], bd=0, pady=0)
        nombre.pack(side="left", anchor="s")
        nombre.valeur = 0.0
        montrer = lambda: nombre.configure(text=ecrire(round(nombre.valeur)))
        montrer()
        nombre.bind("<Map>", lambda _: animer(nombre, "valeur", float(valeur), montrer, 0.7))
        if not valeur:
            nombre.configure(text=ecrire(0))
        app.texte(parent, texte, 13, True).pack(side="left", anchor="s", padx=(px(12), 0), pady=(0, px(8)))

    def _rangee(self, pady=(0, 10)):
        rangee = tk.Frame(self.zone.contenu, bg=FOND)
        rangee.pack(fill="x", pady=tuple(self.app.px(x) for x in pady))
        return rangee

    # ------------------------------------------------------------ tout d'un coup

    def _tout(self, parent, texte, cartes):
        """Un bouton qui presse ceux des `cartes`, une à la fois, avec une barre qui avance."""
        px = self.app.px
        bloc = tk.Frame(parent, bg=FOND)
        bloc.pack(side="right", anchor="s")
        bouton = self.app.bouton(bloc, texte, None, principal=True)
        bouton.pack(anchor="e")
        suivi = self.app.texte(bloc, "", 9, couleur="doux")
        jauge = Jauge(bloc, px, "ok")

        def lancer():
            self.lot = [x for x in cartes if x.bouton.winfo_manager() and x.bouton.actif]
            if not self.lot:
                return
            self.faits_du_lot, self.suivi = 0, (bouton, suivi, jauge)
            bouton.activer(False)
            suivi.pack(anchor="e", pady=(px(6), px(3)))
            jauge.pack(fill="x")
            self._dire_lot()
            for x in list(self.lot):
                x.bouton.invoke()

        bouton.configure(command=lancer)
        return bouton

    def _avancer(self, carte, reussi):
        if carte in self.lot:
            self.faits_du_lot += 1
            self._dire_lot()

    def _dire_lot(self):
        bouton, suivi, jauge = self.suivi
        if not suivi.winfo_exists():
            return
        fini = self.faits_du_lot == len(self.lot)
        suivi.configure(text=f"{self.faits_du_lot} sur {len(self.lot)}" + (" : terminé" if fini else "…"))
        jauge.viser(self.faits_du_lot / len(self.lot))
        if fini:  # tout réussi : plus rien à presser ; sinon pour les ratés
            rates = any(x.bouton["text"] == "Réessayer" for x in self.lot)
            bouton.activer(True, "Réessayer") if rates else bouton.pack_forget()


class PageLogiciels(PageCartes):
    def _etiquettes(self, r):
        app = self.app
        a_faire = [x for x in r.lignes if x.etat is not None and x.bouton.startswith(("Mettre", "Tout"))]
        urgents = sum(x.etat == 0 for x in a_faire)
        autres = sum(len(x.lien.split(",")) for x in a_faire if x.etat != 0)
        if not r.lignes:
            return [(app.VALIDE, "Tout est à jour", "ok")] if self.champ.etat == "ok" else []
        puces = [(app.ERREUR, f"{urgents} urgent{'s' * (urgents > 1)}", "panne")] if urgents else []
        if autres:
            puces.append((app.ATTENTION, f"{autres} à mettre à jour", "alerte"))
        return puces

    def _remplir(self, lignes):
        self.zone.vider()
        app, px = self.app, self.app.px
        self.lot = []
        a_jour = [x for x in lignes if x.etat is not None and x.bouton.startswith(("Mettre", "Tout"))]
        haut = self._rangee()
        cartes, tuile, parent, developpement = [], None, None, False
        total = sum(len(x.lien.split(",")) for x in a_jour)
        if total:
            self._compte(haut, total, f"mise{'s' * (total > 1)} à jour", "alerte")
        elif not lignes:
            Pastille(haut, app, COCHE, "ok", 60, onde=True).pack(side="left", padx=(0, px(14)))
            app.grand(haut, "Tous tes logiciels sont à jour", 13).pack(side="left")
        for i, x in enumerate(lignes):
            if x.etat is None:
                suite = []  # ce que contient ce groupe
                for y in lignes[i + 1 :]:
                    if y.etat is None:
                        break
                    suite.append(y)
                noms, images = ", ".join(y.titre for y in suite), [self.icones.get(y.icone) for y in suite if y.icone]
                developpement = "développement" in x.titre
                if developpement:
                    parent = self._repli(f"Outils de développement ({len(suite)})", "Vérifie que tes projets suivent avant de les mettre à jour.", "\ue943", "accent", images)
                elif x.titre.startswith("Se mettent"):
                    parent = self._repli(x.titre, suite[0].detail if suite else noms, COCHE, "ok")
                else:
                    parent = None
                    self._titre(x.titre)
                tuile = None
            elif x.etat == 0 and x.icone is not None:
                cartes.append(self._urgent(x))
                tuile = None
            elif x.icone is None and parent is None:  # les composants groupés : sur toute la largeur
                self._ajouter([x]) if not x.bouton.startswith(("Mettre", "Tout")) else cartes.append(self._urgent(x))
                tuile = None
            elif x.icone is None:
                self._texte_seul(parent, x)
            else:
                tuile = tuile or self._grille(240, 3, parent)
                carte = self._logiciel(tuile(), x)
                if carte and not developpement:  # ceux-là se décident un par un
                    cartes.append(carte)
        cartes = [x for x in cartes if x]
        if len(cartes) > 1:
            n = sum(len(x.id.split(",")) for x in cartes)  # les composants groupés comptent chacun
            self._tout(haut, f"Tout mettre à jour ({n})", cartes)
            if total > n:  # le grand chiffre compte aussi les outils, que le bouton laisse
                app.texte(haut, "Sans les outils de développement", 9, couleur="doux").pack(side="right", anchor="s", padx=(0, px(12)), pady=(0, px(10)))

    def _texte_seul(self, parent, x):
        self._texte(parent, x.detail, couleur="doux").pack(fill="x")

    def _urgent(self, x):
        app, px = self.app, self.app.px
        couleur = "panne" if x.etat == 0 else "alerte"
        panneau, corps = self._large(couleur)
        if x.icone is None:
            Pastille(panneau, app, AUTRE, couleur, 40).pack(side="left", anchor="n", padx=(px(12), px(14)), pady=px(18))
        else:
            tete = tk.Frame(panneau, bg=panneau["bg"])
            tete.pack(side="left", anchor="n", padx=(px(14), 0), pady=px(20))
            self._poser_icone(tete, self.icones.get(x.icone))
        corps.pack(side="left", fill="x", expand=True, padx=(0, px(18)), pady=px(16))
        self._texte(corps, x.titre, 12, True).pack(fill="x")
        m = _VERSIONS.fullmatch(x.detail)
        if m and m[1]:
            self._texte(corps, m[1].strip(), 9, True, couleur).pack(fill="x", pady=(px(4), 0))
        detail = self._texte(corps, f"{m[2]} → {m[3]}" if m else x.detail, couleur="doux")
        detail.pack(fill="x", pady=(px(4), 0))
        self._vivre(panneau)
        if not x.bouton:
            return None
        bouton = app.bouton(corps, "Mettre à jour", None, principal=True)
        bouton.pack(anchor="w", pady=(px(12), 0))
        return self._carte(corps, detail, bouton, x.lien)

    def _carte(self, corps, detail, bouton, lien, marque=None):
        carte = Suivie(self, marque or tk.Label(corps, text="", bg=corps["bg"]), detail, bouton)
        carte.id = lien.removeprefix("faire:")
        bouton.configure(command=lambda: self.ouvrir(lien, carte))
        return carte

    def _logiciel(self, corps, x):
        """La tuile d'un logiciel ; renvoie sa Carte s'il a un bouton."""
        app, px, c = self.app, self.app.px, COULEURS
        fond = corps["bg"]
        tete = tk.Frame(corps, bg=fond)
        tete.pack(fill="x")
        self._poser_icone(tete, self.icones.get(x.icone))
        marque = tk.Label(tete, text=app.ATTENTION if x.etat <= 1 else "", bg=fond, bd=0, fg=c["panne" if x.etat == 0 else "ok"])
        marque.pack(side="right", anchor="n")
        self._texte(tete, x.titre, 10, True).pack(fill="x")
        m = _VERSIONS.fullmatch(x.detail)
        detail = self._texte(corps, f"{m[1]}{m[2]} → {m[3]}" if m else x.detail, couleur="doux")
        detail.pack(fill="x", pady=(px(6), px(10)))
        carte = None
        if x.bouton:
            bouton = app.bouton(corps, "Mettre à jour", None, principal=x.etat <= 1)  # « Tout » est déjà en haut
            bouton.pack(side="bottom", anchor="w")
            carte = self._carte(corps, detail, bouton, x.lien, marque)
        self._vivre(corps.master)
        return carte


class PagePilotes(PageCartes):
    """Ce qui est à faire en grand et en orange ; ce qui est à vérifier en bleu ; ce qui est à jour en vert."""

    def _etiquettes(self, r):
        app = self.app
        _, a_verifier, a_jour = self._trier(r.lignes)
        if self.champ.etat != "ok" and not any(x.etat <= MAJ for x in r.lignes):
            return []
        puces = [(app.VALIDE, f"{len(a_jour)} à jour", "ok")] if a_jour else []
        if a_verifier:
            puces.append((app.INFORMATION, f"{len(a_verifier)} à vérifier", "accent"))
        return puces

    @staticmethod
    def _trier(lignes):
        """À faire, à vérifier chez le fabricant, à jour."""
        a_faire = [x for x in lignes if x.etat <= MAJ]
        reste = [x for x in lignes if x.etat > MAJ]
        return a_faire, [x for x in reste if x.bouton], [x for x in reste if not x.bouton]

    def _remplir(self, lignes):
        self.zone.vider()
        app, px = self.app, self.app.px
        a_faire, a_verifier, a_jour = self._trier(lignes)
        if a_faire:
            n = len(a_faire)
            self._compte(self._rangee(), n, f"pilote{'s' * (n > 1)} à mettre à jour", "alerte")
            for x in a_faire:
                self._urgent(x)
        for titre, groupe in (("À vérifier chez le fabricant", a_verifier), ("À jour", a_jour)):
            if not groupe:
                continue
            self._titre(titre)
            tuile = self._grille(240, 3)
            for x in groupe:
                self._pilote(tuile(), x)

    def _urgent(self, x):
        """Sur toute la largeur, un filet de couleur au bord ; les boutons côte à côte sous le texte."""
        app, px = self.app, self.app.px
        couleur = "panne" if x.etat == PANNE else "alerte"
        panneau, corps = self._large(couleur)
        fond = panneau["bg"]
        Pastille(panneau, app, GENRES.get(x.genre, AUTRE), couleur, 48, onde=True).pack(side="left", anchor="n", padx=(px(12), px(14)), pady=px(18))
        corps.pack(side="left", fill="x", expand=True, padx=(0, px(18)), pady=px(16))
        app.texte(corps, x.genre, 9, couleur="doux", fond="carte").pack(fill="x")
        self._texte(corps, x.nom, 13, True).pack(fill="x")
        m = _NVIDIA.fullmatch(x.detail)
        detail = self._texte(corps, f"{m[1]} → {m[2]}" if m else x.detail, 11 if m else 9, bool(m), couleur if m else "doux")
        detail.pack(fill="x", pady=(px(4), 0))
        if x.note:
            self._texte(corps, x.note, 9, couleur="doux").pack(fill="x", pady=(px(4), 0))
        self._alerte(corps, x)
        rangee = tk.Frame(corps, bg=fond)
        rangee.pack(fill="x", pady=(px(14), 0))
        bouton = app.bouton(rangee, x.bouton, None, principal=True)
        bouton.pack(side="left", padx=(0, px(10)))
        marque = tk.Label(corps, text="", bg=fond)
        bouton.configure(command=lambda lien=x.lien, piece=Carte(self, marque, detail, bouton): self.ouvrir(lien, piece))
        if x.alerte:
            self._retour(rangee, corps)
        self._vivre(panneau)

    def _alerte(self, corps, x):
        """Des plantages depuis ce pilote : le dire."""
        if x.alerte:
            self._texte(corps, x.alerte, 9, True, "panne").pack(fill="x", pady=(self.app.px(10), 0))

    def _retour(self, rangee, corps):
        """Ouvre là où l'on revient au pilote d'avant ; la marche à suivre n'apparaît qu'au clic."""
        bouton = self.app.bouton(rangee, "Revenir à l'ancien", None)
        bouton.pack(side="left")
        aide = self._texte(corps, "", 9, couleur="doux")
        piece = Carte(self, tk.Label(corps, text="", bg=corps["bg"]), aide, bouton)

        def ouvrir():
            aide.configure(text=RETOUR)
            aide.pack(fill="x", pady=(self.app.px(8), 0))
            self.ouvrir("devmgmt.msc", piece)

        bouton.configure(command=ouvrir)

    def _pilote(self, corps, x):
        app, px = self.app, self.app.px
        fond = corps["bg"]
        tete = tk.Frame(corps, bg=fond)
        tete.pack(fill="x")
        Pastille(tete, app, GENRES.get(x.genre, AUTRE), "accent" if x.bouton else "ok").pack(side="left", anchor="n", padx=(0, px(10)))
        if not x.bouton:  # à jour : une coche à plat, dans le coin de la carte
            tk.Label(tete, text=COCHE, font=icone(11), bg=fond, bd=0, padx=0, pady=0, fg=COULEURS["ok"]).pack(side="right", anchor="n", padx=(px(8), 0))
        app.texte(tete, x.genre, 9, couleur="doux", fond="carte").pack(fill="x")
        self._texte(tete, x.nom, 10, True).pack(fill="x")
        # « Windows n'a rien de plus récent » : dit pour presque tous, le titre du groupe suffit.
        detail = self._texte(corps, x.detail.replace(" Windows n'a rien de plus récent.", ""), couleur="doux")
        detail.pack(fill="x", pady=(px(8), 0))
        self._alerte(corps, x)
        if x.alerte:
            rangee = tk.Frame(corps, bg=fond)
            rangee.pack(fill="x", pady=(px(10), 0))
            self._retour(rangee, corps)
        if x.bouton:
            bouton = app.bouton(corps, x.bouton, None)
            bouton.pack(side="bottom", anchor="w", pady=(px(10), 0))
            marque = tk.Label(corps, text="", bg=fond)
            bouton.configure(command=lambda lien=x.lien, piece=Carte(self, marque, detail, bouton): self.ouvrir(lien, piece))
        self._vivre(corps.master)
