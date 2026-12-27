"""Écran qui lance une vérification et en montre le résultat : Pilotes, Plantages, Logiciels, Démarrage. Disques et Optimiser en héritent."""

import os
import queue
import threading
import time
import tkinter as tk
from collections import deque

from dessin import COULEURS, RONDS_PAR_RANGEE, TRAITS, Attente, Bandeau, Champ, anneau, chiffre, icone, lier, police
from lisse import Planche

PRESQUE_PLEIN = 0.9
FOND, DEPLIER, REPLIER = COULEURS["fond"], "\ue70d", "\ue70e"
EN_COURS = "Vérification en cours…"
GUETTER_MS = 100  # entre deux coups d'œil à une action en cours


class Carte:
    """Une ligne de la liste : son symbole, sa précision et son bouton, au courant de ce que fait celui-ci."""

    def __init__(self, page, symbole, detail, bouton):
        self.page, self.symbole, self.detail, self.bouton = page, symbole, detail, bouton

    def attendre(self, en_file):
        self.bouton.activer(False, "En attente…" if en_file else "En cours…")
        if self.page.pendant:
            self.detail.configure(text=self.page.pendant)

    def finir(self, reussi, phrase, suite=None):
        app = self.page.app
        self.dire(phrase)
        if reussi is not None:
            self.symbole.configure(text=app.VALIDE if reussi else app.ATTENTION, fg=app.c["ok" if reussi else "alerte"])
        if suite:
            texte, lien = suite
            self.bouton.configure(command=lambda: self.page.ouvrir(lien, self))
            self.bouton.activer(True, texte)
        elif reussi:
            self.bouton.pack_forget()
        else:
            self.bouton.activer(True, "Réessayer")

    def dire(self, phrase):
        self.detail.configure(text=lier(phrase))


class Titre(tk.Frame):
    """Un titre qui se déplie : un clic, Entrée ou Espace appelle `montrer(ouvert)`. La page retient ceux qui sont `ouverts`, par leur texte ou leur `cle`."""

    def __init__(self, page, parent, texte, montrer, gras=True, couleur="texte", devant=False, cle=None):
        px, c = page.app.px, COULEURS
        super().__init__(parent, bg=FOND, cursor="hand2", takefocus=True, highlightthickness=px(1), highlightbackground=FOND, highlightcolor=c["ok"])
        self.page, self.cle, self.montrer, self.ouvert = page, texte if cle is None else cle, montrer, False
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


class PageListe(tk.Frame):
    """`verifier()` tourne à part et renvoie un Resultat ; l'écran la relance si `refaire_s` est passé.

    `agir(texte)` sert aux boutons dont le lien est « faire:texte » ; il renvoie (réussi, ou None si rien n'est encore fait, phrase),
    et au besoin le bouton (texte, lien) qui remplace celui qu'on vient d'utiliser. `pendant` : ce qui s'affiche s'il est long.
    Ce qui a été cliqué suit son action : `attendre(en_file)`, puis `finir(*réponse)` ; `dire(phrase)` si un lien ne s'ouvre pas.
    `manque` : (début de titre, texte) d'un bandeau à montrer si une ligne commence ainsi et que l'accès complet n'est pas ouvert.
    `ronds`, `boutons` et `tuiles` : ce que montre la silhouette pendant la première vérification.
    """

    def __init__(self, parent, app, verifier, attente, refaire_s, agir=None, pendant="", manque=None, ronds=0, boutons=True, tuiles=0):
        super().__init__(parent, bg=app.c["fond"])
        self.app, px = app, app.px
        self.verifier, self.attente, self.refaire_s = verifier, attente, refaire_s
        self.agir, self.pendant = agir, pendant
        self.file, self.faits = deque(), queue.Queue()  # (action, ce qui a été cliqué), une à la fois ; ce qu'elle a donné
        self.demandes = self.lues = 0  # actions demandées depuis le début ; avant la dernière vérification
        self.reponse = queue.Queue()
        self.verifie = None  # heure de la dernière vérification
        self.affiche = None
        self.en_cours = self.a_relire = False
        self.silhouette, self.attendus = None, (ronds, boutons, tuiles)
        self.champ = Champ(self, px)
        self.champ.pack(fill="x")
        self.bouton = self.champ.bouton("Vérifier maintenant", self.lancer)
        self.bouton.pack()
        self.barres = tk.Canvas(self.champ, height=0, bg=app.c["fond"], highlightthickness=0)
        self.barres.bind("<Configure>", lambda _: self._dessiner_barres())
        self.places = ()
        self.manque = manque
        self.bandeau = Bandeau(self, app, manque[1]) if manque else None
        self.zone = app.defilant(self)
        self.zone.pack(fill="both", expand=True, padx=(px(28), px(18)), pady=(px(10), px(16)))

    @property
    def occupee(self):
        """Une vérification ou une action tourne : Vigie ne doit pas se relancer pour une mise à jour."""
        return self.en_cours or bool(self.file)

    def montrer(self):
        """Appelé à chaque ouverture de l'écran."""
        if not self.occupee and (self.verifie is None or time.time() - self.verifie > self.refaire_s):
            self.lancer()

    def droits_changes(self, etat):
        """L'accès complet vient de s'ouvrir ou de se fermer."""
        if not self.bandeau:
            return
        self.bandeau.suivre(etat)
        self._montrer_bandeau()
        if self.app.acces_complet and self.verifie:
            self.verifie = None
            if self.app.ecran_affiche is self:
                self.lancer()

    def _montrer_bandeau(self):
        utile = self.affiche and any(x.titre.startswith(self.manque[0]) for x in self.affiche) and not self.app.acces_complet
        if utile:
            self.bandeau.pack(fill="x", padx=self.app.px(28), after=self.champ)
        else:
            self.bandeau.pack_forget()

    def lancer(self):
        if self.occupee:
            return
        self.en_cours, self.lues = True, self.demandes
        self.bouton.activer(False)
        self.debut = time.monotonic()
        self.champ.dire(EN_COURS, self.attente, "doux")
        # Seulement quand il n'y a rien à lire : sinon le résultat d'avant reste affiché.
        if not self.zone.contenu.winfo_children():
            haut = self.app.px(10)
            self.silhouette = Attente(self, self.app.px, *self.attendus)
            self.silhouette.place(in_=self.zone, y=-haut, relwidth=1, relheight=1, height=haut)
        threading.Thread(target=self._travailler, daemon=True).start()
        self.after(200, self._attendre)

    def _travailler(self):
        try:
            self.reponse.put(self.verifier())
        except Exception as erreur:  # affichée : sans ça, l'écran attendrait pour toujours
            self.reponse.put(erreur)

    def _attendre(self):
        try:
            r = self.reponse.get_nowait()
        except queue.Empty:
            ecoule = int(time.monotonic() - self.debut)
            if ecoule >= 3:
                self.champ.dire(f"{EN_COURS} {ecoule} s", self.attente, "doux")
            self.after(200, self._attendre)
            return
        self.en_cours = False
        if self.lues != self.demandes:  # un clic entre-temps : ce qui vient d'être lu date d'avant
            self.a_relire = bool(self.file)
            self.lancer()
            return
        if self.silhouette:
            self.silhouette.destroy()
            self.silhouette = None
        self.bouton.activer(True)
        if isinstance(r, Exception):
            self.champ.dire("La vérification a échoué", f"{type(r).__name__} : {r}", "alerte")
            return
        if r.lignes:
            self.verifie = time.time()
        self.champ.dire(r.titre, r.note, self._etat(r.lignes))
        self._montrer_barres(r.barres)
        if r.lignes != self.affiche:  # rien de neuf : ne pas ramener la liste en haut
            self.affiche = r.lignes
            self._remplir(r.lignes)
        if self.bandeau:
            self._montrer_bandeau()

    def _etat(self, lignes):
        pire = min((x.etat for x in lignes if x.etat is not None), default=2)
        return "panne" if pire == 0 else "alerte" if pire == 1 else "ok"

    # ------------------------------------------------------------ disques, un rond chacun

    def _montrer_barres(self, places):
        """`places` : (nom, part occupée de 0 à 1, place libre, taille)."""
        self.places = places
        if places:
            self.barres.configure(height=self.app.px(150) * -(-len(places) // RONDS_PAR_RANGEE))
            self.barres.pack(fill="x", padx=self.app.px(28))
            self._dessiner_barres()
        else:
            self.barres.pack_forget()

    def _dessiner_barres(self):
        px, c, toile = self.app.px, self.app.c, self.barres
        toile.delete("all")
        self.ronds = []  # tkinter efface une image que personne ne garde
        colonne = toile.winfo_width() // max(1, min(RONDS_PAR_RANGEE, len(self.places)))
        for i, (nom, part, libre, taille) in enumerate(self.places):
            x, y, cote = i % RONDS_PAR_RANGEE * colonne, i // RONDS_PAR_RANGEE * px(150), px(136)
            plein = "alerte" if part > PRESQUE_PLEIN else "ok"
            plan, milieu = Planche(cote, cote, c["fond"]), cote / 2
            anneau(plan, [c[plein if k < round(part * TRAITS) else "trait"] for k in range(TRAITS)], px(3))
            self.ronds.append(plan.vers())
            toile.create_image(x, y, anchor="nw", image=self.ronds[-1])
            nombre, unite = libre.split()
            toile.create_text(x + milieu, y + milieu - px(7), text=nombre, font=chiffre(24), fill=c["texte"])
            toile.create_text(x + milieu, y + milieu + px(20), text=f"{unite} libres", font=police(9), fill=c["doux"])
            # Un nom trop long passe à la ligne vers le haut, sans recouvrir la suite.
            for bas, ancre, texte, lettres, teinte in ((-7, "sw", nom, police(12, True), "texte"), (3, "w", f"{round(100 * part)} % plein", police(10), plein if part > PRESQUE_PLEIN else "doux"), (22, "w", f"sur {taille}", police(10), "doux")):
                toile.create_text(x + cote + px(16), y + milieu + px(bas), text=texte, anchor=ancre, font=lettres, fill=c[teinte], width=max(px(60), colonne - cote - px(24)))

    # ------------------------------------------------------------ actions

    def ouvrir(self, lien, piece):
        """Suit le lien d'un bouton. `piece` : ce qui a été cliqué."""
        if lien.startswith("faire:"):
            self.file.append((lien.removeprefix("faire:"), piece))
            self.demandes += 1
            self.bouton.activer(False)
            piece.attendre(len(self.file) > 1)
            if len(self.file) == 1:
                self._commencer()
        elif lien.startswith("ecran:"):
            self.app.aller(lien.removeprefix("ecran:"))
        else:
            try:
                os.startfile(lien)
            except OSError as erreur:
                piece.dire(f"Impossible de l'ouvrir : {erreur.strerror}.")

    def _commencer(self):
        threading.Thread(target=self._executer, args=(self.file[0][0],), daemon=True).start()
        self.after(GUETTER_MS, self._suivre)

    def _executer(self, demande):
        try:
            self.faits.put(self.agir(demande))
        except Exception as erreur:  # affichée : sans ça, le bouton attendrait pour toujours
            self.faits.put((False, f"{type(erreur).__name__} : {erreur}"))

    def _suivre(self):
        if self.faits.empty():
            self.after(GUETTER_MS, self._suivre)
            return
        self.file[0][1].finir(*self.faits.get())
        self.file.popleft()
        if self.file:
            self.file[0][1].attendre(False)
            self._commencer()
            return
        self.bouton.activer(not self.en_cours)
        self.affiche = None  # la prochaine vérification doit tout redessiner
        if self.a_relire:
            self.a_relire = False
            self.lancer()

    # ------------------------------------------------------------ liste

    def _remplir(self, lignes):
        self.zone.vider()
        self._ajouter(lignes)

    def _ajouter(self, lignes):
        app, c, px = self.app, self.app.c, self.app.px
        styles = ((app.ERREUR, "panne"), (app.ATTENTION, "alerte"), (app.VALIDE, "ok"), (app.INFORMATION, "doux"))
        trait = False  # un filet entre deux lignes, jamais sous un intertitre
        for x in lignes:
            if x.etat is None:  # simple intertitre
                app.grand(self.zone.contenu, x.titre, 13).pack(fill="x", pady=(px(20), px(6)))
                trait = False
                continue
            if trait:
                tk.Frame(self.zone.contenu, bg=c["trait"], height=1).pack(fill="x")
            trait = True
            symbole, couleur = styles[x.etat]
            carte = tk.Frame(self.zone.contenu, bg=c["fond"])
            carte.pack(fill="x")
            marque = tk.Label(carte, text=symbole, font=icone(14), fg=c[couleur], bg=c["fond"], bd=0)
            marque.pack(side="left", anchor="n", padx=(0, px(16)), pady=px(14))
            reserve = 50
            if x.bouton:
                bouton = app.bouton(carte, x.bouton, None, principal=x.etat <= 1)
                bouton.pack(side="right", padx=(px(16), 0))
                reserve = 240
            corps = tk.Frame(carte, bg=c["fond"])
            corps.pack(fill="x", pady=px(11))
            app.texte(corps, x.titre, 11, True).pack(fill="x")
            detail = app.texte(corps, lier(x.detail), 10, couleur="doux")
            detail.pack(fill="x", pady=(px(1), 0))
            self.zone.suivre(detail, px(reserve))
            if x.bouton:
                bouton.configure(command=lambda lien=x.lien, piece=Carte(self, marque, detail, bouton): self.ouvrir(lien, piece))
