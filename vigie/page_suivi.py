"""Démarrage : le chiffre qui compte d'abord, ce qui est à faire ensuite, le reste replié."""

import re
import tkinter as tk

from page_cartes import COCHE, Jauge, PageCartes, Pastille, Suivie

_MEMOIRE = re.compile(r"Utilise [\d,]+ [MG]o en ce moment\.\s*")


def _mo(mo):
    return f"{mo / 1024:.1f} Go".replace(".", ",") if mo >= 1000 else f"{mo} Mo"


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
