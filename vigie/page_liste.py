"""Écran qui lance une vérification et en montre le résultat : Pilotes, Logiciels, Démarrage, Centre des incidents. Disques et Optimisation en héritent."""

import os
import queue
import threading
import time
import tkinter as tk
from collections import deque

import icones
from attente import Attente
from dessin import COULEURS, Bandeau, Champ, Panneau, avancement, icone, lier, melange
from lisse import Planche
from mouvement import LENT, NORMAL, animer, fondre, occupe, peindre

COTE = 24  # d'une icône de logiciel
MARGE = 18  # entre le bord d'un panneau et ce qu'il contient
EN_COURS = "Vérification en cours…"
LOGICIEL = "\uecaa"  # à la place d'une icône que Windows n'a pas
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
        super().__init__(parent, bg=parent["bg"], cursor="hand2", takefocus=True, highlightthickness=px(1), highlightbackground=parent["bg"], highlightcolor=c["accent"])
        self.page, self.cle, self.montrer, self.ouvert = page, texte if cle is None else cle, montrer, False
        self.part, self.photo = 0.0, None  # le chevron, de fermé à ouvert
        self.nom = page.app.texte(self, lier(texte), 10, gras, couleur)
        self.chevron = tk.Label(self, bg=self["bg"], bd=0, padx=0, pady=0)
        self.repeindre()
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
        animer(self, "part", float(ouvert), self.repeindre)
        self.montrer(ouvert)

    def repeindre(self):
        cote = -(-self.page.app.px(12) // 4) * 4
        plan, bout, pointe = Planche(cote, cote, self["bg"]), melange(0.36, 0.64, self.part) * cote, melange(0.64, 0.36, self.part) * cote
        plan.courbe([(0.2 * cote, bout), (0.5 * cote, pointe), (0.8 * cote, bout)], COULEURS["doux"], self.page.app.px(3) / 2)
        self.photo = plan.vers(self.photo)
        self.chevron.configure(image=self.photo)

    def reprendre(self):
        """Comme l'utilisateur l'avait laissé avant la dernière vérification."""
        if self.cle in self.page.ouverts:
            self.afficher(True)


class TeteRepliable:
    """Pour une PageListe : le titre et son bouton s'effacent quand on descend, et reviennent dès qu'on remonte.

    Ce qui suit le titre est sur un même panneau (`self.corps`, à créer dans `_zone()`), qui glisse par-dessus lui : une seule
    pièce bouge, rien n'est remis en page, donc rien ne traîne ni ne rame. `socle` : ce qui reste collé en bas, s'il y en a un.
    """

    socle = None

    def _replier_la_tete(self):
        """À appeler une fois tout construit."""
        self.entete_cachee, self.cache = False, 0.0
        self.zone.pack_configure(pady=(self.app.px(10), 0 if self.socle else self.app.px(16)))  # avec un socle, c'est lui qui donne l'air du bas
        self.corps.place(x=0, y=0, relwidth=1)
        self.corps.lift()
        pieces = [self, self.champ]
        if self.socle:
            self.socle.lift()
            pieces.append(self.socle)
        for piece in pieces:
            for evenement in ("<Configure>", "<Map>", "<Unmap>"):
                piece.bind(evenement, lambda _: self._placer_le_corps(), add=True)
        self.bouton.bind("<FocusIn>", lambda _: self._cacher_la_tete(False), add=True)
        self.bind("<Configure>", lambda _: self._cacher_la_tete(False), add=True)  # fenêtre redimensionnée : il peut ne plus rien y avoir à faire défiler
        self.zone.sens = self._suivre_le_sens

    def _suivre_le_sens(self, sens):
        if sens < 0:
            self._cacher_la_tete(False)
        elif self.zone.hauteur_totale() - self.zone.toile.winfo_height() > self.app.px(8):  # tout se voit déjà : rien à gagner
            self._cacher_la_tete(True)

    def _cacher_la_tete(self, cacher):
        if cacher != self.entete_cachee:
            self.entete_cachee = cacher
            self._placer_le_corps()  # ce que la liste a de couvert change tout de suite : elle ne sautera pas à l'arrivée

            def avancer():
                self._placer_le_corps()
                peindre(self.corps)  # la bande découverte en bas est peinte tout de suite, sinon elle traîne

            animer(self, "cache", float(cacher), avancer, NORMAL)

    def _placer_le_corps(self):
        """Le panneau garde sa hauteur : descendu sous le titre, son bas passe sous le bord de la page."""
        # caché, le panneau laisse de l'air à un bandeau, qui sinon colle au bord ; visible, il le reprend sur le vide sous le titre
        marge = self.app.px(10) if self.bandeau and self.bandeau.winfo_manager() else 0
        haut = self.champ.winfo_height() - marge
        bas = self.socle.winfo_height() if self.socle and self.socle.winfo_ismapped() else 0
        self.corps.place_configure(y=round(haut * (1 - self.cache)), height=max(1, self.winfo_height() - bas))
        self.zone.couvrir(0 if self.entete_cachee else haut)
        if self.progres and self.progres.winfo_exists():  # le titre change de hauteur pendant une vérification
            self._sur_ce_qui_se_voit(self.app.px(10))

    def lancer(self, cacher=False):
        self._cacher_la_tete(False)  # une vérification s'annonce dans le titre
        super().lancer(cacher)

    def _montrer_progres(self):
        self._cacher_la_tete(False)
        super()._montrer_progres()
        self._sur_ce_qui_se_voit(self.app.px(10))

    def _sur_ce_qui_se_voit(self, haut):
        """Le cercle se centre sur ce qui se voit de la zone, pas sur sa partie couverte."""
        marge = 0 if self.socle else self.app.px(16)  # sous la zone : elle passe la première sous le bord
        self.progres.place_configure(height=haut - max(0, self.zone.couvert - marge))


class PageListe(tk.Frame):
    """`verifier()` tourne à part et renvoie un Resultat ; l'écran la relance si `refaire_s` est passé.

    `agir(texte)` sert aux boutons dont le lien est « faire:texte » ; il renvoie (réussi, ou None si rien n'est encore fait, phrase),
    et au besoin le bouton (texte, lien) qui remplace celui qu'on vient d'utiliser. `pendant` : ce qui s'affiche s'il est long.
    Ce qui a été cliqué suit son action : `attendre(en_file)`, puis `finir(*réponse)` ; `dire(phrase)` si un lien ne s'ouvre pas.
    `manque` : (début de titre, texte) d'un bandeau à montrer si une ligne commence ainsi et que l'accès complet n'est pas ouvert.
    Une ligne qui a un champ `icone` montre celle de ce logiciel, et son état à côté de son nom.
    `duree` : secondes que prend d'habitude une vérification, pour le cercle de progression.
    """

    MONTE = 0  # de combien de points le résultat monte en arrivant
    TRANSITION = staticmethod(fondre)  # d'un état de l'écran au suivant

    def __init__(self, parent, app, nom, verifier, refaire_s, agir=None, pendant="", manque=None, duree=10):
        super().__init__(parent, bg=app.c["fond"])
        self.app, px = app, app.px
        self.verifier, self.refaire_s = verifier, refaire_s
        self.agir, self.pendant = agir, pendant
        self.file, self.faits = deque(), queue.Queue()  # (action, ce qui a été cliqué), une à la fois ; ce qu'elle a donné
        self.demandes = self.lues = 0  # actions demandées depuis le début ; avant la dernière vérification
        self.reponse = queue.Queue()
        self.verifie = None  # heure de la dernière vérification
        self.affiche = None
        self.icones = {}  # {fichier: son icône en PNG}
        self.en_cours = self.a_relire = self.ratee = False  # `ratee` : la dernière vérification a échoué
        self.progres, self.duree = None, duree
        self.champ = Champ(self, px, nom)
        self.champ.pack(fill="x")
        self.bouton = self.champ.bouton("Vérifier maintenant", lambda: self.lancer(cacher=True))
        self.bouton.pack()
        self.manque = manque
        self.bandeau = Bandeau(self, app, manque[1]) if manque else None
        self.zone = self._zone()
        self.zone.pack(fill="both", expand=True, padx=px(28), pady=(px(10), px(16)))

    def _zone(self):
        return self.app.defilant(self)

    @property
    def occupee(self):
        """Une vérification ou une action tourne : Vigie ne doit pas se relancer pour une mise à jour."""
        return self.en_cours or bool(self.file)

    @property
    def analyse(self):
        """Où en est la vérification, de 0 à 1 ; None : aucune ne tourne."""
        return avancement(time.monotonic() - self.debut, self.duree) if self.en_cours else None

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

    def lancer(self, cacher=False):
        """`cacher` : le cercle prend la place du résultat d'avant, qui sinon reste lisible."""
        if self.occupee:
            return
        self.en_cours, self.lues = True, self.demandes
        self.bouton.activer(False)
        self.debut = time.monotonic()
        if self.progres:  # relancée en cours de route
            self.progres.repartir(self.debut)
        elif cacher:
            self.TRANSITION(self, self._montrer_progres)
        elif not self.zone.contenu.winfo_children():
            self._montrer_progres()
        else:
            self.champ.dire(EN_COURS, "", "doux")
        threading.Thread(target=self._travailler, daemon=True).start()
        self.after(200, self._attendre)

    def _montrer_progres(self):
        """Le cercle dit tout : ni titre au-dessus, ni bouton à côté."""
        haut = self.app.px(10)
        self.progres = Attente(self, self.app.px, self.duree, EN_COURS, self.debut)
        self.progres.place(in_=self.zone, y=-haut, relwidth=1, relheight=1, height=haut)
        self.champ.dire("", "", "doux")
        self.bouton.pack_forget()

    def _travailler(self):
        try:
            r = self.verifier()
            self.fin = time.monotonic()
            for x in r.lignes:
                if (source := getattr(x, "icone", "")) and source not in self.icones:
                    self.icones[source] = icones.lire(source, self.app.px(COTE))
            self.reponse.put(r)
        except Exception as erreur:  # affichée : sans ça, l'écran attendrait pour toujours
            self.reponse.put(erreur)

    def _attendre(self):
        if occupe(self) or self.reponse.empty():
            self.after(50, self._attendre)
            return
        if self.lues != self.demandes:  # un clic entre-temps : ce qui vient d'être lu date d'avant
            self.reponse.get()
            self.en_cours = False
            self.a_relire = bool(self.file)
            self.lancer()
            return
        if self.progres and not self.progres.finir():
            self.after(50, self._attendre)
            return
        r = self.reponse.get()
        self.en_cours = False
        self.TRANSITION(self, lambda: self._recevoir(r), LENT, monte=self.MONTE)

    def _recevoir(self, r):
        if self.progres:
            self.progres.destroy()
            self.progres = None
            self.bouton.pack()
        self.bouton.activer(True)
        self.ratee = isinstance(r, Exception)
        if self.ratee:
            self.champ.dire("La vérification a échoué", f"{type(r).__name__} : {r}", "alerte")
            return
        self.duree = max(1, self.fin - self.debut)  # la prochaine fois, le cercle ira à ce rythme
        if r.lignes:
            self.verifie = time.time()
        self.champ.dire(r.titre, r.note, self._etat(r.lignes))
        if r.lignes != self.affiche:  # rien de neuf : ne pas ramener la liste en haut
            self.affiche = r.lignes
            self._remplir(r.lignes)
        if self.bandeau:
            self._montrer_bandeau()

    def _etat(self, lignes):
        pire = min((x.etat for x in lignes if x.etat is not None), default=2)
        if pire == 3 and any(getattr(x, "bouton", "") for x in lignes):  # il reste à faire, sans urgence : ni alerte, ni « tout va bien »
            return "doux"
        return "panne" if pire == 0 else "alerte" if pire == 1 else "ok"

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

    def _poser_icone(self, carte, png):
        px, c = self.app.px, self.app.c
        case = tk.Frame(carte, bg=c["carte"], width=px(COTE), height=px(COTE))  # même place, avec ou sans vraie icône
        case.pack(side="left", padx=(0, px(16)))
        x = tk.Label(case, bg=c["carte"], bd=0, padx=0, pady=0)
        if png:
            x.image = tk.PhotoImage(master=self, data=png)  # tkinter efface une image que personne ne garde
            x.configure(image=x.image)
        else:
            x.configure(text=LOGICIEL, font=icone(16), fg=c["doux"])
        x.place(relx=0.5, rely=0.5, anchor="center")

    def _ajouter(self, lignes):
        app, c, px = self.app, self.app.c, self.app.px
        styles = ((app.ERREUR, "panne"), (app.ATTENTION, "alerte"), (app.VALIDE, "ok"), (app.INFORMATION, "doux"))
        panneau = None  # un par intertitre ; un filet entre deux lignes
        for x in lignes:
            if x.etat is None:  # simple intertitre
                app.grand(self.zone.contenu, x.titre, 13).pack(fill="x", pady=(px(20), px(6)))
                panneau = None
                continue
            if panneau:
                tk.Frame(panneau, bg=c["trait"], height=1).pack(fill="x", padx=px(MARGE))
            else:
                panneau = Panneau(self.zone.contenu, px)
                panneau.pack(fill="x")
            symbole, couleur = styles[x.etat]
            carte = tk.Frame(panneau, bg=c["carte"])
            carte.pack(fill="x", padx=px(MARGE), pady=px(2))
            source = getattr(x, "icone", None)  # None : ce n'est pas un logiciel
            if source is None:
                marque = tk.Label(carte, text=symbole, font=icone(14), fg=c[couleur], bg=c["carte"], bd=0)
                marque.pack(side="left", anchor="n", padx=(0, px(16)), pady=px(14))
            else:
                self._poser_icone(carte, self.icones.get(source))
            reserve = 56
            if x.bouton:
                bouton = app.bouton(carte, x.bouton, None, principal=x.etat <= 1)
                bouton.pack(side="right", padx=(px(16), 0))
                reserve = 240
            corps = tk.Frame(carte, bg=c["carte"])
            corps.pack(fill="x", pady=px(11))
            if source is None:
                app.texte(corps, x.titre, 11, True).pack(fill="x")
            else:
                tete = tk.Frame(corps, bg=c["carte"])
                tete.pack(fill="x")
                app.texte(tete, x.titre, 11, True).pack(side="left")
                marque = tk.Label(tete, text=symbole if x.etat < 3 else "", font=icone(11), fg=c[couleur], bg=c["carte"], bd=0)
                marque.pack(side="left", padx=(px(8), 0))
            detail = app.texte(corps, lier(x.detail), 10, couleur="doux")
            detail.pack(fill="x", pady=(px(1), 0))
            self.zone.suivre(detail, px(reserve + 2 * MARGE))
            if x.bouton:
                bouton.configure(command=lambda lien=x.lien, piece=Carte(self, marque, detail, bouton): self.ouvrir(lien, piece))
