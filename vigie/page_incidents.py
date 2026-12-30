"""Écran Centre des incidents : tous les problèmes du PC, leur recherche et leurs filtres, puis la fiche de chacun."""

import os
import time
import tkinter as tk
from datetime import datetime, timedelta
from pathlib import Path

import incidents
import plantages
from acces import annonce
from dessin import COULEURS, RAYON, icone, lier, melange, police
from frise import Bilan
from incidents import BLEU, CRITIQUE, DE_RETOUR, ELEVEE, EN_COURS, FAMILLES, GRAVITES, IGNORE, MINEURE, MOYENNE, NOUVEAU, OUVERTS, PLANTAGE, RESOLU, nommer, recurrent, sans_pilote
from liste_dessinee import Bloc, Liste, Phrase, Piece, Puces, Rangee, Titre
from mascotte import Mascotte
from mouvement import succeder
from page_desinstaller import Loupe, Modale
from page_liste import MARGE, PageListe
from pilotes import Resultat

NOM = "Centre des incidents"
A_TRAITER, RECURRENTS, RESOLUS, IGNORES, TOUS = "À traiter", "Récurrents", "Résolus", "Ignorés", "Tout l'historique"
VUES = {
    A_TRAITER: lambda f: f.statut in OUVERTS,
    RECURRENTS: lambda f: recurrent(f) and f.statut != IGNORE,
    RESOLUS: lambda f: f.statut == RESOLU,
    IGNORES: lambda f: f.statut == IGNORE,
    TOUS: lambda f: True,
}
GRAVE, RECENT, NOM_TRI = "gravité", "date", "nom"
TRIS = {GRAVE: "Trié par gravité", RECENT: "Trié par date", NOM_TRI: "Trié par nom"}
TEINTES = {CRITIQUE: "panne", ELEVEE: "alerte", MOYENNE: "accent", MINEURE: "doux"}  # la couleur dit la gravité, le mot aussi
ETATS = {NOUVEAU: "texte", EN_COURS: "alerte", DE_RETOUR: "alerte", RESOLU: "ok", IGNORE: "doux"}
MOIS = "janv. févr. mars avr. mai juin juil. août sept. oct. nov. déc.".split()
FOIS_MONTREES = 10
ILLISIBLE = "Microsoft-Windows-Diagnostics-Performance/Operational"
LARGE_NOM = 190  # la colonne des rubriques d'une fiche
MANQUE = "Écran bleu", "Vigie ne peut pas lire quel pilote a causé l'écran bleu. Windows réserve ces fichiers à l'administrateur."

# Ce qu'une réparation fait vraiment : dit avant, et rien ne part sans un oui.
ACCORDS = {
    "windows": ("Faire réparer Windows ?", "Windows compare ses propres fichiers aux originaux, et remplace ceux qui sont abîmés. Tes fichiers, tes jeux et tes réglages ne sont pas touchés. Compte 10 à 20 minutes, avec internet.", "Réparer"),
    "disque": ("Faire vérifier les disques ?", "Windows cherche les erreurs de rangement et corrige celles qu'il trouve. Rien n'est effacé. S'il en reste, il finira au prochain démarrage.", "Vérifier"),
    "redemarrer": ("Redémarrer le PC ?", "Enregistre d'abord ton travail : tout ce qui est ouvert sera fermé.", "Redémarrer"),
}


def dire_date(quand, maintenant=None):
    """« aujourd'hui à 14:02 », « hier à 9:30 », « le 3 mars à 18:00 »."""
    maintenant = maintenant or datetime.now()
    heure = f" à {quand.hour}:{quand:%M}"
    ecart = (maintenant.date() - quand.date()).days
    if ecart == 0:
        return f"aujourd'hui{heure}"
    if ecart == 1:
        return f"hier{heure}"
    annee = f" {quand.year}" if quand.year != maintenant.year else ""
    return f"le {quand.day}{'er' * (quand.day == 1)} {MOIS[quand.month - 1]}{annee}{heure}"


def dire_fois(f):
    if f.fois <= 1:
        return "Une seule fois"
    return f"{f.fois} fois" + (f", dont {f.recents} en 30 jours" if 0 < f.recents < f.fois else "")


def _chercher(texte):
    return " ".join(texte.lower().split())


def des_l_ouverture(f, passages):
    """La phrase à dire si ce programme plante toujours juste après son ouverture, sinon ""."""
    vies = [plantages.ouvert_depuis(p.texte, p.quand) for p in passages if p.texte] if f.genre == PLANTAGE else []
    if len(vies) < 2 or any(v is None or v >= 60 for v in vies):
        return ""
    return f" {'À chaque fois' if len(vies) >= f.fois else f'Les {len(vies)} dernières fois'}, c'était dans la minute après son ouverture."


def rubriques(f, suivi=(), passages=()):
    """[(rubrique, texte, couleur)] : tout ce que dit une fiche, dans l'ordre."""
    recidive = dire_fois(f) + "." + des_l_ouverture(f, passages)
    if recurrent(f):
        recidive += f" Problème récurrent : il est arrivé sur {f.jours} jour{'s' * (f.jours > 1)} différent{'s' * (f.jours > 1)} ces 30 derniers jours." if f.recents else ""
    if f.retours:
        recidive += f" Il est revenu {f.retours} fois après avoir été résolu."
    statut = f.statut + (f" le {datetime.fromisoformat(f.resolu_le):%d/%m/%Y}" if f.resolu_le else "")
    return [
        ("Identifiant", nommer(f.numero), "texte"),
        ("Date et heure", f"{f.derniere:%d/%m/%Y à %H:%M:%S}" + (f"\nPremière fois : {f.premiere:%d/%m/%Y à %H:%M:%S}" if f.premiere != f.derniere else ""), "texte"),
        ("Type de bug", f.genre, "texte"),
        ("Logiciel ou composant", f.composant, "texte"),
        ("Description", f.description, "texte"),
        ("Cause probable", f.cause, "texte"),
        ("Niveau de gravité", GRAVITES[f.gravite], TEINTES[f.gravite]),
        ("Solution recommandée", f.solution, "texte"),
        ("Récidives", recidive, "texte"),
        ("Statut", "\n".join([statut] + [f"{quand:%d/%m/%Y %H:%M}  {quoi}" for quand, quoi in list(suivi)[-6:]]), ETATS[f.statut]),
    ]


def en_texte(f, passages, suivi=()):
    """La fiche entière, à coller dans un message."""
    lignes = [f"{nommer(f.numero)} — {f.titre}", ""] + [f"{nom} : {texte}" for nom, texte, _ in rubriques(f, suivi, passages)]
    lignes += ["", f"Dates ({len(passages)} dernières)"] + [f"- {p.quand:%d/%m/%Y %H:%M:%S}" + (f" ({p.lignes} lignes)" if p.lignes > 1 else "") for p in passages[:30]]
    detail = next((p for p in passages if p.texte), None)
    if detail:
        lignes += ["", "Journaux et rapports", detail.texte]
        if detail.rapports:
            lignes += ["", "Fichiers de rapport", detail.rapports]
    return "\n".join(lignes)


def liste_en_texte(titre, note, fiches):
    """Le rapport à coller dans un message : ce que la page montre, un problème par ligne."""
    lignes = [f"{nommer(f.numero)} — {f.titre} ({GRAVITES[f.gravite].lower()}, {f.statut.lower()}). {dire_fois(f)}, la dernière le {f.derniere:%d/%m/%Y à %H:%M}. {f.cause}" for f in fiches]
    return "\n".join([titre, note, "", *lignes])


# ---------------------------------------------------------------- ce qui se dessine


def _pastille(liste, bloc, droite, y, texte, couleur, fond):
    """Un mot dans un cadre arrondi, calé à droite. Rend sa gauche."""
    px, lettres = liste.px, police(9, True)
    l, h = liste.mesurer(texte, lettres) + px(18), px(24)
    liste.image(bloc.tag, droite - l, y, liste.images.arrondi(l, h, h // 2, COULEURS["survol"], fond))
    liste.toile.create_text(droite - l // 2, y + h // 2, text=texte, font=lettres, fill=COULEURS[couleur], tags=(bloc.tag, "bloc"))
    return droite - l


class Carte(Bloc):
    """Un incident dans la liste : toute la carte s'ouvre d'un clic."""

    apres = 8

    def __init__(self, page, f):
        super().__init__()
        self.page, self.f = page, f

    def dessiner(self, liste, y, large):
        px, f = liste.px, self.f
        fond = COULEURS["carte_critique" if f.gravite == CRITIQUE and f.statut in OUVERTS else "carte"]
        plaque = liste.image(self.tag, 0, y, "")
        bord, haut, point = px(MARGE), y + px(13), px(10)
        chevron = large - bord
        liste.toile.create_text(chevron, 0, text="\ue76c", font=icone(9), fill=COULEURS["doux"], anchor="e", tags=(self.tag, "bloc", f"suite{self.tag}"))
        gauche = _pastille(liste, self, chevron - px(24), haut, f.statut, ETATS[f.statut], fond)
        debut = bord + px(26)
        place = gauche - px(16) - debut
        liste.image(self.tag, bord, haut + px(6), liste.images.arrondi(point, point, point // 2, COULEURS[TEINTES[f.gravite]], fond))
        bas = liste.ecrire(self.tag, debut, haut, lier(f.titre), police(11, True), "texte", place)
        faits = [GRAVITES[f.gravite], f.genre] + ([f.composant] if f.composant and f.composant not in f.titre and f.composant != "PC" else [])
        faits += [dire_fois(f), dire_date(f.derniere)] + (["Récurrent"] if recurrent(f) else [])
        bas = liste.ecrire(self.tag, debut, bas + px(3), "  ·  ".join(faits), police(10), "doux", place)
        bas = liste.ecrire(self.tag, debut, bas + px(3), lier(f.cause), police(10), "doux", place)
        fin = bas + px(13)
        liste.toile.coords(f"suite{self.tag}", chevron, (y + fin) // 2)

        def peindre(clair, appui, vise):
            liste.montrer_image(plaque, liste.images.arrondi(large, fin - y, px(RAYON), melange(fond, COULEURS["texte"], 0.05 * clair), COULEURS["fond"], round(px(2) * 0.5 * appui), COULEURS["texte"] if vise else None))

        liste.zone(self, "ouvrir", (0, y, large, fin), lambda: self.page.voir(f.numero), peindre)
        return fin


class Rubriques(Bloc):
    """Une fiche : les rubriques à gauche, ce qu'elles disent à droite."""

    def __init__(self, lignes):
        super().__init__()
        self.lignes = lignes

    def dessiner(self, liste, y, large):
        px, bord, colonne = liste.px, liste.px(MARGE), liste.px(LARGE_NOM)
        plaque, bas = liste.image(self.tag, 0, y, ""), y + px(6)
        for rang, (nom, texte, couleur) in enumerate(self.lignes):
            if rang:
                liste.toile.create_line(bord, bas, large - bord, bas, fill=COULEURS["trait"], tags=(self.tag, "bloc"))
            haut = bas + px(9)
            nom_bas = liste.ecrire(self.tag, bord, haut, nom, police(10), "doux", colonne - px(12))
            bas = max(nom_bas, liste.ecrire(self.tag, bord + colonne, haut, lier(texte), police(10, couleur != "texte"), couleur, large - 2 * bord - colonne)) + px(9)
        fin = bas + px(6)
        liste.montrer_image(plaque, liste.images.arrondi(large, fin - y, px(RAYON), COULEURS["carte"], COULEURS["fond"]))
        return fin


class Journal(Bloc):
    """Le texte brut de Windows, en lettres de machine à écrire."""

    apres = 10

    def __init__(self, texte):
        super().__init__()
        self.texte = texte

    def dessiner(self, liste, y, large):
        px, bord = liste.px, liste.px(MARGE)
        plaque = liste.image(self.tag, 0, y, "")
        fin = liste.ecrire(self.tag, bord, y + px(12), self.texte, ("Consolas", 9), "texte", large - 2 * bord) + px(12)
        liste.montrer_image(plaque, liste.images.arrondi(large, fin - y, px(RAYON), COULEURS["carte"], COULEURS["fond"]))
        return fin


class Actions(Bloc):
    """Les boutons d'une fiche, puis ce que la réparation demandée est en train de faire. C'est lui que PageListe tient au courant."""

    apres = 12

    def __init__(self, page, f):
        super().__init__()
        self.page, self.f, self.phrase, self.couleur = page, f, "", "doux"
        self.lien = (f.bouton, f.lien) if f.bouton else None
        self.occupe = False

    def dessiner(self, liste, y, large):
        px, page, f = liste.px, self.page, self.f
        boutons = []
        if self.lien:
            texte, lien = self.lien
            boutons.append((texte, lambda: page.ouvrir(lien, self), True, not self.occupe))
        if f.genre == BLEU and self.lien != plantages.REPARER:  # quel que soit le pilote, des fichiers de Windows ont pu s'abîmer
            boutons.append((plantages.REPARER[0], lambda: page.ouvrir(plantages.REPARER[1], self), False, not self.occupe))
        if f.statut in OUVERTS:
            boutons += [("Marquer comme résolu", lambda: page.decider(f.numero, RESOLU), not self.lien, True), ("Ignorer", lambda: page.decider(f.numero, IGNORE), False, True)]
        else:
            boutons.append(("Rouvrir", lambda: page.decider(f.numero, NOUVEAU), False, True))
        boutons.append(("Copier la fiche", page.copier, False, True))
        x = 0
        for texte, action, principal, actif in boutons:
            l = liste.large_bouton(texte, 38)
            if x and x + l > large:
                x, y = 0, y + px(46)
            x += liste.bouton(self, texte, x, y, texte, action, COULEURS["fond"], principal, actif, hauteur=38) + px(8)
        y += px(38)
        return liste.ecrire(self.tag, 0, y + px(10), lier(self.phrase), police(10), self.couleur, large) if self.phrase else y

    def _dire(self, phrase, couleur="doux", occupe=False):
        self.phrase, self.couleur, self.occupe = phrase, couleur, occupe
        self.page.zone.maj(self)

    def attendre(self, en_file):
        self._dire("En attente…" if en_file else self.page.pendant, occupe=True)

    def finir(self, reussi, phrase, suite=None):
        if suite:
            self.lien = suite
        self._dire(phrase, "ok" if reussi else "alerte" if reussi is False else "doux")
        self.page.raconter(self.f.numero, f"Réparation demandée : {phrase}")

    def dire(self, phrase):
        self._dire(phrase, "alerte")


class Accord(Modale):
    """Avant toute réparation : ce qu'elle fait, et deux boutons. Fermer la carte, c'est dire non."""

    def __init__(self, page, titre, explication, verbe, oui):
        c = COULEURS
        super().__init__(page)
        px = self.px
        self.oui = oui
        self.voile.bind("<Button-1>", lambda _: self.fermer())
        corps = tk.Frame(self, bg=c["carte"])
        corps.pack(padx=px(26), pady=px(24))
        for texte, lettres, teinte, marge in ((titre, police(15, True), "texte", 0), (explication, police(10), "doux", px(8))):
            tk.Label(corps, text=lier(texte), font=lettres, fg=c[teinte], bg=c["carte"], bd=0, anchor="w", justify="left", wraplength=px(420)).pack(fill="x", pady=(marge, 0))
        self.boutons = Puces(corps, px, self._repondre, droite=True)
        self.boutons.configure(bg=c["carte"], width=px(430))
        self.boutons.pack(fill="x", pady=(px(20), 0))
        self.boutons.montrer([("annuler", "Annuler", False), ("oui", verbe, True)])
        self.bind("<Escape>", lambda _: self.fermer())
        self.surgir()

    def _repondre(self, cle):
        self.fermer()
        if cle == "oui":
            self.oui()


# ---------------------------------------------------------------- la page


class PageIncidents(PageListe):
    MONTE = 14
    TRANSITION = staticmethod(succeder)

    def __init__(self, parent, app, veille, agir):
        """`veille` : celle qui surveille le PC ; `agir(demande)` : une réparation, jamais lancée sans un oui."""
        self.veille, self.registre = veille, veille.registre
        super().__init__(parent, app, NOM, self._verifier, 0, agir, "C'est en cours, et ça peut prendre 20 minutes. Tu peux continuer à utiliser ton PC : ne l'éteins pas, c'est tout.", MANQUE, duree=4)
        px = app.px
        self.fiches, self.cartes = [], {}
        self.vue, self.familles, self.tri = A_TRAITER, set(), GRAVE
        self.replies = {MINEURE}  # les erreurs mineures sont là, comptées, sans prendre toute la place
        self.ouverte = None  # le numéro de la fiche ouverte ; None : la liste
        self.passages, self.depliees, self.combien = [], set(), FOIS_MONTREES
        self.vu = self.lue = None  # l'état de la base qui est affiché ; celui de la dernière vérification
        self.a_ouvrir = None  # une fiche demandée par une bulle, avant que la base ne soit lue
        self.retour_a = 0  # où en était la liste avant d'ouvrir une fiche
        self.actions = None
        self.bilan, self.copiee = Bilan(app), None  # `copiee` : le temps de dire que la liste est copiée
        self.puces = Puces(self, px, self._choisir_la_vue)
        self.saisie = Loupe(self.puces, px, "Problème, logiciel, numéro", self._chercher, lambda large: self.puces.avancer(large + px(8)))
        self.puces.create_window(0, 0, anchor="nw", window=self.saisie)
        self.puces.debut = px(38)
        self.puces.reserver(self.puces.debut)
        self.filtres = Puces(self, px, self._choisir_un_filtre)
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.saisie.entree.bind(evenement, lambda _: self.after_idle(self._suivre_la_recherche), add=True)
        self.saisie.entree.bind("<Escape>", lambda _: self._quitter_la_recherche())
        self.zone.toile.bind("<Escape>", lambda _: self.ouverte and self.revenir())
        self.winfo_toplevel().bind("<Button-1>", self._clic_ailleurs, add=True)

    def _zone(self):
        return Liste(self, self.app.px, self.app.c)

    # ------------------------------------------------------------ lire

    def _verifier(self):
        """À part : range d'abord ce que Windows a noté depuis la dernière fois."""
        self.veille.lire()
        self.veille.chercher_les_pilotes()
        self.lue = self.registre.signature()  # avant de lire : ce qui s'ajoute pendant la lecture sera relu
        fiches = self.registre.lister()
        return Resultat(self._titre(fiches), fiches, self._note(fiches))

    def _titre(self, fiches):
        ouverts = [f for f in fiches if f.statut in OUVERTS]
        graves = [f for f in ouverts if f.gravite <= ELEVEE]
        if not ouverts:
            return "Aucun incident à traiter"
        if graves:
            return f"{len(graves)} incident{'s' * (len(graves) > 1)} grave{'s' * (len(graves) > 1)} à regarder"
        moyens = sum(f.gravite == MOYENNE for f in ouverts)
        return f"{moyens} incident{'s' * (moyens > 1)} à regarder, rien de grave" if moyens else "Rien de grave : seulement des erreurs mineures"

    def _note(self, fiches):
        if not fiches:
            return "Vigie surveille : ce qui arrivera sera noté ici."
        depuis = min(f.premiere for f in fiches)
        mineurs = sum(f.gravite == MINEURE and f.statut in OUVERTS for f in fiches)
        fait = f"{len(fiches)} problème{'s' * (len(fiches) > 1)} noté{'s' * (len(fiches) > 1)} depuis le {depuis:%d/%m/%Y}"
        return f"{fait}, dont {mineurs} mineur{'s' * (mineurs > 1)} encore ouvert{'s' * (mineurs > 1)}. Vigie continue de surveiller." if mineurs else f"{fait}. Vigie continue de surveiller."

    def _etat(self, fiches):
        pire = min((f.gravite for f in fiches if f.statut in OUVERTS), default=None)
        return {CRITIQUE: "panne", ELEVEE: "alerte", None: "ok"}.get(pire, "doux")

    def montrer(self):
        if self.verifie is None:
            self.lancer()
        else:
            self.relire()

    def relire(self):
        """La base a changé, ou on revient sur l'écran : ce qui est affiché suit, sans rien faire bouger d'autre."""
        if self.occupee or self.verifie is None or self.vu == self.registre.signature():
            return
        self._prendre()

    def _prendre(self):
        self.vu = self.registre.signature()
        fiches = self.registre.lister()
        self.champ.dire(self._titre(fiches), self._note(fiches), self._etat(fiches))
        self.affiche = fiches
        self._remplir(fiches)
        self._montrer_bandeau()

    def _montrer_bandeau(self):
        """Seulement si donner l'accès apprendrait quelque chose : un écran bleu à traiter, ou celui qu'on regarde."""
        fiches = [self.cartes[self.ouverte].f] if self.ouverte in self.cartes else [f for f in self.fiches if f.statut in OUVERTS]
        if any(map(sans_pilote, fiches)) and not self.app.acces_complet:
            self.bandeau.pack(fill="x", padx=self.app.px(28), pady=(0, self.app.px(8)), after=self.champ)
        else:
            self.bandeau.pack_forget()

    def _recevoir(self, r):
        super()._recevoir(r)
        if not self.ratee:
            self.verifie = time.time()  # même sans aucun incident
            self.vu = self.lue
            if not r.lignes:
                self._remplir([])
            if not self.ouverte:  # rien de neuf : la liste n'a pas été refaite, et le cercle avait pris leur place
                self._montrer_les_filtres()
            if self.a_ouvrir:
                self.voir(self.a_ouvrir)

    def _montrer_progres(self):
        self._cacher_les_filtres()
        super()._montrer_progres()

    def _remplir(self, fiches):
        self.fiches = fiches
        self.cartes = {f.numero: Carte(self, f) for f in fiches}
        self.bilan.compter(self.registre.ages())
        if self.ouverte and self.ouverte in self.cartes:
            self._dessiner_la_fiche()
        else:
            self.ouverte = None
            self._montrer_les_filtres()
            self.filtrer()

    # ------------------------------------------------------------ recherche et filtres

    def _montrer_les_filtres(self):
        px = self.app.px
        self.puces.pack(fill="x", padx=px(28), pady=(px(4), 0), before=self.zone)
        self.filtres.pack(fill="x", padx=px(28), pady=(px(10), 0), before=self.zone)
        self._montrer_les_puces()

    def _cacher_les_filtres(self):
        self.puces.pack_forget()
        self.filtres.pack_forget()

    def _montrer_les_puces(self):
        self.puces.montrer([(vue, f"{vue} ({sum(map(garde, self.fiches))})", vue == self.vue) for vue, garde in VUES.items() if vue in (A_TRAITER, TOUS, self.vue) or any(map(garde, self.fiches))])
        dedans = [f for f in self.fiches if VUES[self.vue](f)]
        familles = [(nom, f"{nom} ({n})", nom in self.familles) for nom, genres in FAMILLES.items() if (n := sum(f.genre in genres for f in dedans)) or nom in self.familles]
        self.filtres.montrer(familles + [("trier", TRIS[self.tri], False), ("copier", "Copié : relis-le avant de l'envoyer" if self.copiee else "Copier le rapport", False)])

    def _choisir_la_vue(self, vue):
        self.vue = vue
        self._montrer_les_puces()
        self.filtrer(en_haut=True)

    def _choisir_un_filtre(self, cle):
        if cle == "copier":
            self.copier_la_liste()
            return
        if cle == "trier":
            self.tri = list(TRIS)[(list(TRIS).index(self.tri) + 1) % len(TRIS)]
        else:
            self.familles ^= {cle}
        self._montrer_les_puces()
        self.filtrer(en_haut=True)

    def _chercher(self):
        self.filtrer(en_haut=True)

    def _suivre_la_recherche(self):
        ouverte = self.focus_get() is self.saisie.entree or bool(self.saisie.entree.get())
        self.saisie.ouvrir(ouverte)
        self.puces.reserver(self.saisie.cible + self.app.px(8))

    def _quitter_la_recherche(self):
        self.saisie.mettre("")
        self._chercher()
        self.focus_set()

    def _clic_ailleurs(self, e):
        if self.saisie.winfo_exists() and not any(str(e.widget).startswith(str(x)) for x in (self.puces, self.filtres)) and self.winfo_toplevel().focus_get() is self.saisie.entree:
            self.focus_set()

    def _reinitialiser(self):
        self.familles.clear()
        self.vue = TOUS
        self.saisie.mettre("")
        self._montrer_les_puces()
        self._suivre_la_recherche()
        self.filtrer(en_haut=True)

    def choisies(self):
        """Les fiches que la vue, les filtres et la recherche laissent, dans l'ordre."""
        mots = _chercher(self.saisie.entree.get()).split()
        genres = {genre for nom in self.familles for genre in FAMILLES[nom]}

        def voulue(f):
            if not VUES[self.vue](f) or genres and f.genre not in genres:
                return False
            texte = _chercher(" ".join((nommer(f.numero), f.titre, f.composant, f.genre, f.description, f.cause, f.solution, GRAVITES[f.gravite], f.statut, f.cle)))
            return all(mot in texte for mot in mots)

        voulues = [f for f in self.fiches if voulue(f)]  # déjà de la plus récente à la plus ancienne
        if self.tri == NOM_TRI:
            voulues.sort(key=lambda f: f.titre.lower())
        elif self.tri == GRAVE:
            voulues.sort(key=lambda f: f.gravite)
        return voulues

    def filtrer(self, en_haut=False):
        voulues = self.choisies()
        cherche = bool(self.saisie.entree.get().strip())
        blocs = [self.bilan] if self.bilan.ages and self.vue in (A_TRAITER, TOUS) and not self.familles and not cherche else []
        if not voulues:
            self.zone.poser(blocs + self._rien(), en_haut=True)
            return
        if self.tri == GRAVE:
            for gravite in range(len(GRAVITES)):
                groupe = [f for f in voulues if f.gravite == gravite]
                if groupe:
                    titre = Titre(f"{GRAVITES[gravite]} ({len(groupe)})", lambda g=gravite: self._replier(g))
                    # Chercher, ou n'avoir que ça à montrer, déplie tout.
                    titre.ouvert = gravite not in self.replies or cherche or len(groupe) == len(voulues)
                    blocs += [titre] + ([self.cartes[f.numero] for f in groupe] if titre.ouvert else [])
        else:
            blocs += [self.cartes[f.numero] for f in voulues]
        if ILLISIBLE not in self.registre.journaux():
            blocs.append(Phrase("Le journal des démarrages lents n'est pas lu : Windows le réserve à l'administrateur."))
        self.zone.poser(blocs, en_haut=en_haut)

    def _replier(self, gravite):
        self.replies ^= {gravite}
        self.filtrer()

    def _rien(self):
        app, px = self.app, self.app.px
        vide = self.vue == A_TRAITER and not self.familles and not self.saisie.entree.get()
        titre, texte = ("Rien à traiter", "Vigie continue de surveiller. L'historique garde tout ce qui est déjà arrivé.") if vide else ("Aucun incident trouvé", "Rien ne correspond à ta recherche ou à tes filtres.")
        return [
            Piece(lambda toile: Mascotte(toile, px, px(96)), avant=28, apres=12),
            Piece(lambda toile: app.grand(toile, titre, 14), apres=6),
            Piece(lambda toile: app.texte(toile, texte, couleur="doux"), apres=14),
            Rangee([("Voir tout l'historique", self._reinitialiser, False)], avant=0, centre=True),
        ]

    # ------------------------------------------------------------ une fiche

    def voir(self, numero):
        """Ouvre une fiche, à la place de la liste."""
        if numero not in self.cartes:
            self.relire()
            if numero not in self.cartes:
                return
        if self.ouverte is None:
            self.retour_a = self.zone.toile.canvasy(0)
        self.a_ouvrir = None
        self.ouverte, self.depliees, self.combien, self.actions = numero, {0}, FOIS_MONTREES, None
        self._cacher_les_filtres()
        self._montrer_bandeau()
        self._dessiner_la_fiche(en_haut=True)

    def voir_bientot(self, numero):
        """Depuis une bulle : tout de suite si la liste est lue, sinon dès qu'elle l'est."""
        if self.occupee or self.verifie is None:
            self.a_ouvrir = numero
        else:
            self.voir(numero)

    def revenir(self):
        self.ouverte = self.actions = None
        self._montrer_bandeau()
        self._montrer_les_filtres()
        self.filtrer()
        self.zone.finir_de_dessiner()
        self.zone.toile.yview_moveto(self.retour_a / max(1, self.zone.hauteur_totale()))

    def _dessiner_la_fiche(self, en_haut=False):
        f = self.cartes[self.ouverte].f
        self.passages, self.suivi = self.registre.passages(f.numero), self.registre.suivi(f.numero)
        if self.actions is None or self.actions.f.numero != f.numero:
            # Une réparation lancée depuis cette fiche tourne peut-être encore.
            self.actions = next((x for _, x in self.file if x.f.numero == f.numero), None) or Actions(self, f)
        self.actions.f = f  # une réparation en cours garde sa phrase
        blocs = [
            Rangee([("‹  Retour à la liste", self.revenir, False)], avant=0),
            Titre(f.titre, taille=16, avant=16, apres=12),
            Rubriques(rubriques(f, self.suivi, self.passages)),
            self.actions,
            Titre("Journaux et rapports", avant=14, apres=2),
            Phrase("Chaque fois que c'est arrivé, et ce que Windows a noté. Tout reste sur ton PC.", apres=6),
        ]
        self.actions.avant = 14
        for rang, p in enumerate(self.passages[: self.combien]):
            suite = f"  ·  {p.lignes} lignes à la suite" if p.lignes > 1 else ""
            if p.fin and p.fin - p.quand >= timedelta(minutes=1):
                suite += f"  ·  jusqu'à {p.fin:%H:%M}" if p.fin.date() == p.quand.date() else f"  ·  jusqu'au {p.fin:%d/%m à %H:%M}"
            titre = Titre(f"{p.quand:%d/%m/%Y à %H:%M:%S}{suite}", lambda rang=rang: self._deplier(rang), taille=10, avant=4, apres=6)
            titre.ouvert = rang in self.depliees
            blocs.append(titre)
            if titre.ouvert:
                blocs += self._details(p)
        reste = min(f.fois, len(self.passages)) - self.combien
        if reste > 0:
            blocs.append(Rangee([(f"Voir {min(reste, 50)} dates de plus", self._en_voir_plus, False)], avant=6))
        elif f.fois > len(self.passages):
            blocs.append(Phrase(f"Les {len(self.passages)} dernières sur {f.fois}."))
        self.zone.poser(blocs, en_haut=en_haut)

    def _details(self, p):
        blocs = [Journal(p.texte) if p.texte else Phrase(f"Vigie garde le détail des {incidents.TEXTES} dernières fois. De celle-ci, il reste la date.")]
        if p.rapports:
            blocs.append(Journal("Fichiers de rapport\n" + p.rapports))
            dossiers = [str(Path(x).parent) for x in p.rapports.splitlines() if ":\\" in x and Path(x).suffix]
            dossier = next((x for x in dossiers if os.path.isdir(x)), None)
            if dossier:
                blocs.append(Rangee([("Ouvrir leur dossier", lambda: self.ouvrir(dossier, self.actions), False)], avant=0))
        return blocs

    def _deplier(self, rang):
        self.depliees ^= {rang}
        self._dessiner_la_fiche()

    def _en_voir_plus(self):
        self.combien += 50
        self._dessiner_la_fiche()

    def copier(self):
        f = self.cartes[self.ouverte].f
        self.clipboard_clear()
        self.clipboard_append(en_texte(f, self.passages, self.suivi))
        self.actions._dire("Fiche copiée. Relis-la avant de l'envoyer : elle peut contenir le nom de ton compte Windows ou de ton Wi-Fi.")

    def copier_la_liste(self):
        self.clipboard_clear()
        self.clipboard_append(liste_en_texte(self._titre(self.fiches), self._note(self.fiches), self.choisies()))
        if self.copiee:
            self.after_cancel(self.copiee)

        def oublier():
            self.copiee = None
            self._montrer_les_puces()

        self.copiee = self.after(3000, oublier)
        self._montrer_les_puces()

    def decider(self, numero, statut):
        """Résolu, ignoré ou rouvert : c'est la personne qui le dit."""
        self.registre.decider(numero, statut)
        self._prendre()

    def raconter(self, numero, quoi):
        self.registre.raconter(numero, quoi)

    # ------------------------------------------------------------ réparer

    def ouvrir(self, lien, piece):
        """Une réparation ne part qu'après un oui, même avec l'accès complet : Windows ne redemanderait alors rien."""
        if not lien.startswith("faire:"):
            super().ouvrir(lien, piece)
            return
        quoi = lien.removeprefix("faire:").partition("\t")[0]
        titre, explication, verbe = ACCORDS[quoi]
        if quoi == "redemarrer":  # la carte tient lieu de premier clic
            lien = "faire:redemarrer\t1"
        else:
            explication += annonce(" Windows te demandera aussi son accord.")
        Accord(self, titre, explication, verbe, lambda: PageListe.ouvrir(self, lien, piece))
