"""Écran Désinstaller : la liste et sa recherche, puis les restes d'un logiciel à cocher avant de les effacer."""

import ctypes
import os
import time
import tkinter as tk
from urllib.parse import quote_plus

import bruits
import desinstaller
from attente import Attente
from mascotte import Mascotte
from dessin import COULEURS, FOND, RAYON, Coche, Panneau, Planche, Saisie, avancement, chiffre, icone, lettre, lier, police
from liste_dessinee import Bloc, Case, Liste, Phrase, Piece, Puces, Rangee, Titre
from mouvement import LENT, NORMAL, animer, arreter, peindre, poser_bulle, regulier, retirer_bulle, succeder
from page_cartes import COCHE, Pastille
from page_liste import COTE, LOGICIEL, MARGE, PageListe, TeteRepliable
from plan_ecrans import Annonceur

DESINSTALLATION_S, EFFACEMENT_S = 30, 12  # ce qu'elles prennent d'habitude, pour la barre et le cercle
LOURD = 10 * 2**30  # au-delà, la taille est mise en évidence
TOUT, EN_FOND = "Tout", "En arrière-plan"
REINITIALISER = "Tout réinitialiser"
LARGE_OUVERTE = 240  # la recherche dépliée
COURTS = {desinstaller.STORE: "Store", desinstaller.LANCEURS: "Lanceurs", desinstaller.PILOTES: "Pilotes", desinstaller.COMPOSANTS: "Composants", EN_FOND: "En fond"}  # sur les filtres ; les intertitres disent tout
TRIS = {"taille": "Trié par taille", "nom": "Trié par nom", "date": "Trié par date"}


def _trier(texte):
    return "".join(x for x in texte.lower() if x.isalnum())


def _en_fond(x):
    """L'enlever rendrait le PC plus léger : il démarre avec lui ou occupe sa mémoire, sans être un pilote ni un composant."""
    return bool(x.demarre or x.memoire > 0) and x.categorie not in desinstaller.CONSEILS


class Fiche(Bloc):
    """La carte d'un logiciel : son nom, ce qu'il rapporte de l'enlever, ce qu'il pèse, et ce qu'on peut en faire."""

    apres = 10

    def __init__(self, page, x):
        super().__init__()
        self.page, self.x, self.numero = page, x, x.lien.partition("\t")[2]
        # Le fond dit ce qu'on risque : rouge, un pilote ou un composant dont d'autres ont besoin ; vert, le PC y gagne ; sinon, de la place seulement.
        self.role = "critique" if x.categorie in desinstaller.CONSEILS else "gain" if _en_fond(x) else ""
        *self.lieu, self.phrase = x.detail.split("\n")
        self.bouton = (x.bouton, x.lien, True)  # (texte, lien, actif) ; None : plus rien à faire
        self.jauge = None  # de 0 à 1 pendant la désinstallation

    @property
    def fond(self):
        return COULEURS[f"carte_{self.role}" if self.role else "carte"]

    @property
    def titre(self):
        return self.x.titre

    def dessiner(self, liste, y, large):
        px, page, x, fond = liste.px, self.page, self.x, self.fond
        posee = liste.image(self.tag, 0, y, "")
        bord, haut = px(MARGE), y + px(16)
        droite = large - bord
        place_bouton = liste.large_bouton(self.bouton[0], 38) if self.bouton else 0
        gauche_bouton = droite - place_bouton
        fin_poids = gauche_bouton - (px(16) if self.bouton else 0)
        debut_poids = fin_poids - liste.mesurer("0" * 8, chiffre(16))
        debut = bord + px(28) + px(COTE) + px(16)
        place = debut_poids - px(12) - debut
        bas = liste.ecrire(self.tag, debut, haut, x.titre, police(11, True), "texte", place)
        couleur = {"critique": "panne", "gain": "ok"}.get(self.role, "doux")
        for texte, teinte in (*((t, "doux") for t in self.lieu), (self.phrase, couleur)):
            bas = liste.ecrire(self.tag, debut, bas + px(3), texte, police(10), teinte, place)
        if self.jauge is not None:
            self.barre = liste.image(self.tag, debut, bas + px(8), "")
            self.large_jauge = max(px(40), place)  # sous le texte : le poids et le bouton sont à côté
            self._peindre_la_jauge()
            bas += px(14)
        bas = self._liens(liste, debut, bas + px(8), droite)
        fin = bas + px(16)
        liste.toile.itemconfigure(posee, image=liste.images.arrondi(large, fin - y, px(RAYON), fond, COULEURS["fond"]))
        milieu = (y + fin) // 2
        if x.categorie != desinstaller.STORE:  # Windows les enlève en entier, il n'y a rien à forcer : la place reste, pour l'alignement
            liste.case(self, bord, milieu - px(8), self.numero in page.choisis, fond)
            liste.zone(self, "choisir", (bord - px(6), milieu - px(14), bord + px(22), milieu + px(14)), lambda: page._choisir_celui(self.numero))
        image = page._image(x.icone)
        if image:
            liste.toile.create_image(bord + px(28) + px(COTE) // 2, milieu, image=image, tags=(self.tag, "bloc"))
        else:
            liste.toile.create_text(bord + px(28) + px(COTE) // 2, milieu, text=LOGICIEL, font=icone(16), fill=COULEURS["doux"], tags=(self.tag, "bloc"))
        poids = desinstaller.taille(x.taille) if x.taille else "inconnue"
        liste.ecrire(self.tag, fin_poids, milieu, poids, chiffre(16), "alerte" if x.taille >= LOURD else "doux", liste.mesurer(poids, chiffre(16)) + 4, "e")
        if self.bouton:
            texte, lien, actif = self.bouton
            liste.bouton(self, "action", gauche_bouton, milieu - px(19), texte, lambda: page.ouvrir(lien, self), fond, actif=actif, hauteur=38)
        return fin

    def _liens(self, liste, gauche, y, droite):
        """Ce qu'on peut faire d'autre, en petits boutons sous la carte."""
        px, page, x, numero = liste.px, self.page, self.x, self.numero
        liens = []
        if x.categorie != desinstaller.STORE:
            liens.append(("Supprimer de force", lambda: page.ouvrir(f"faire:forcer\t{numero}", self)))
            if x.dossier:
                liens.append(("Dossier", lambda: page.ouvrir(x.dossier, self)))
            liens.append(("Registre", lambda: page._registre(numero, self)))
        if x.site.lower().startswith(("http://", "https://")):
            liens.append(("Site web", lambda: page.ouvrir(x.site, self)))
        liens.append(("Google", lambda: page.ouvrir(f"https://www.google.com/search?q={quote_plus(x.titre)}", self)))
        ou = gauche
        for texte, action in liens:
            if ou > gauche and ou + liste.large_bouton(texte, 30) > droite:
                ou, y = gauche, y + px(36)
            ou += liste.bouton(self, texte, ou, y, texte, action, self.fond) + px(8)
        return y + px(30)

    # ---------------- ce que PageListe attend de ce qui a été cliqué

    def attendre(self, en_file):
        self.bouton = ("En attente…" if en_file else "En cours…", self.bouton and self.bouton[1], False)
        if self.page.pendant:
            self.phrase = self.page.pendant
        self.page.zone.maj(self)

    def finir(self, reussi, phrase, suite=None):
        self.phrase = lier(phrase)
        if suite:
            self.bouton = (suite[0], suite[1], True)
        else:
            self.bouton = None if reussi else ("Réessayer", self.bouton and self.bouton[1], True)
        self.page.zone.maj(self)

    def dire(self, phrase):
        self.phrase = lier(phrase)
        self.page.zone.maj(self)

    # ---------------- la barre

    def viser(self, part):
        """Amène la barre à cette part ; None : elle disparaît."""
        toile, attribut = self.page.zone.toile, f"jauge_{self.tag}"
        if part is None or self.jauge is None:
            arreter(toile, attribut)
            self.jauge = None if part is None else 0.0
            setattr(toile, attribut, 0.0)
            self.page.zone.maj(self)
        if part is not None:
            animer(toile, attribut, float(part), self._peindre_la_jauge, LENT)

    def _peindre_la_jauge(self):
        liste, px = self.page.zone, self.page.app.px
        if self.jauge is None:
            return
        self.jauge = getattr(liste.toile, f"jauge_{self.tag}", self.jauge)
        if self not in liste.blocs or not hasattr(self, "barre"):
            return
        h = px(6)
        plan = Planche(self.large_jauge, h, self.fond)
        plan.rectangle(0, 0, plan.largeur, h, h / 2, COULEURS["curseur"])
        plan.rectangle(0, 0, max(h, plan.largeur * self.jauge), h, h / 2, COULEURS["accent"])
        self.image_jauge = plan.vers()
        liste.toile.itemconfigure(self.barre, image=self.image_jauge)


class Suivi:
    """Une fiche pendant sa désinstallation : une barre qui avance, l'étape en cours, puis l'alerte."""

    def __init__(self, page, fiche):
        self.page, self.fiche, self.en_cours = page, fiche, False

    def attendre(self, en_file):
        self.fiche.attendre(en_file)
        if en_file:
            return
        desinstaller.etape = ""
        self.page.debut_travail = self.debut = time.monotonic()
        self.en_cours = True
        self.fiche.viser(0.0)
        self._avancer()

    def _avancer(self):
        if not self.en_cours or not self.page.winfo_exists():
            return
        if desinstaller.etape and desinstaller.etape != self.fiche.phrase:
            self.fiche.dire(desinstaller.etape)
        self.fiche.viser(avancement(time.monotonic() - self.debut, DESINSTALLATION_S))
        self.page.after(200, self._avancer)

    def finir(self, reussi, phrase, suite=None):
        self.en_cours = False
        self.page.debut_travail = None
        self.fiche.finir(reussi, phrase, suite)
        self.fiche.viser(1.0)
        self.page.after(700, lambda: self.page.winfo_exists() and not self.en_cours and self.fiche.viser(None))
        self.page.prevenir(phrase, reussi)
        if reussi:
            self.page.partis.append(self.fiche.numero)
        if suite and suite[1].startswith("voir:"):
            self.page.a_voir.append(self.fiche.numero)
        self.page.after(900, self.page._suite)  # le temps de voir la barre arriver au bout

    def dire(self, phrase):
        self.fiche.dire(phrase)


def _rattacher(fenetre, a):
    """Au-dessus de Vigie et avec elle, jamais au-dessus des autres logiciels. Sans cadre, Tk ne le fait pas : le demander à Windows."""
    u = ctypes.windll.user32
    u.SetWindowLongPtrW.argtypes = ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p
    u.SetWindowLongPtrW(int(fenetre.frame(), 16), -8, u.GetParent(a.winfo_toplevel().winfo_id()))


class Flottante(tk.Toplevel):
    """Une petite fenêtre posée sur celle de Vigie, aux coins arrondis par Windows : elle la suit, et s'en va en fondu."""

    def __init__(self, page, fond):
        super().__init__(page, bg=fond)
        self.withdraw()
        self.overrideredirect(True)
        self.page, self.px, self.finie = page, page.app.px, False

    def arriver(self, dx=0, dy=0):
        self.update_idletasks()
        poser_bulle(self, *self.place_voulue(), dx, dy)
        _rattacher(self, self.page)
        self.lift()  # changer de propriétaire ne la remonte pas
        self._suivre()

    def _suivre(self):
        if self.finie or not self.winfo_exists():
            return
        if not self.page.winfo_viewable():  # Vigie s'est cachée, ou on est passé à un autre écran : elle resterait seule sur le bureau
            self.fermer()
            return
        ou = list(self.place_voulue())
        if ou != self.ou:  # la fenêtre a bougé ou changé de taille
            self.ou = ou
            self.dessiner()
        self.after(30, self._suivre)

    def fermer(self):  # « partir » est pris par poser_bulle
        if not self.finie and self.winfo_exists():
            self.finie = True
            retirer_bulle(self)


class Confirmation(Flottante):
    """En bas de la liste : Vigie, qui sourit, dit que c'est fait. Un trait se vide, puis elle redescend."""

    DUREE_MS = 4500

    def __init__(self, page, texte):
        c = COULEURS
        super().__init__(page, c["carte"])
        px = self.px
        ligne = tk.Frame(self, bg=c["carte"])
        ligne.pack(fill="x", padx=px(14), pady=(px(10), px(8)))
        self.vigie = Annonceur(ligne, px, px(52))
        self.vigie.px, self.vigie.phrase = px, ""
        self.vigie.pack(side="left")
        mots = tk.Frame(ligne, bg=c["carte"])
        mots.pack(side="left", padx=(px(10), px(18)))
        tk.Label(mots, text="Désinstallation confirmée", font=police(11, True), fg=c["texte"], bg=c["carte"], anchor="w").pack(fill="x")
        tk.Label(mots, text=lier(texte), font=police(10), fg=c["doux"], bg=c["carte"], anchor="w", justify="left", wraplength=px(340)).pack(fill="x", pady=(px(2), 0))
        croix = tk.Label(ligne, text="\ue711", font=icone(9), fg=c["doux"], bg=c["carte"], cursor="hand2")
        croix.pack(side="right", anchor="n")
        self.reste = 1.0
        self.trait = tk.Canvas(self, height=px(4), width=1, bg=c["carte"], highlightthickness=0)
        self.trait.pack(fill="x", padx=px(16), pady=(0, px(6)))
        self.trait.create_line(0, 0, 0, 0, fill=c["ok"], width=px(3), capstyle="round", tags="reste")
        for x in (self, ligne, self.vigie, mots, croix, *mots.winfo_children()):
            x.bind("<Button-1>", lambda _: self.fermer())
        self.arriver(dy=px(56))
        animer(self, "reste", 0.0, self._vider, self.DUREE_MS / 1000, allure=regulier)
        self.after(280, self.vigie._joie)
        self.after(800, self.vigie._clin)
        self.after(self.DUREE_MS, self.fermer)

    def place_voulue(self):
        p = self.page
        return p.winfo_rootx() + (p.winfo_width() - self.winfo_reqwidth()) // 2, p.winfo_rooty() + p.winfo_height() - self.winfo_reqheight() - self.px(72)

    def _vider(self):
        y, bout = self.px(2), self.px(2)
        self.trait.coords("reste", bout, y, bout + max(0, self.trait.winfo_width() - 2 * bout) * self.reste, y)


class GardeFou(Flottante):
    """Avant d'agir sur plusieurs logiciels : la fenêtre s'assombrit, et une carte les nomme. Au-delà de quelques-uns, une case à cocher."""

    BEAUCOUP, MONTRES, VOILE = 5, 5, 0.6

    def __init__(self, page, titre, explication, fiches, verbe, oui):
        c = COULEURS
        super().__init__(page, c["carte"])
        px = self.px
        self.oui, self.verbe, self.n = oui, verbe, len(fiches)
        self.accord = self.n < self.BEAUCOUP

        self.voile = tk.Toplevel(self, bg="#000000")
        self.voile.withdraw()
        self.voile.overrideredirect(True)
        self.voile.bind("<Button-1>", lambda _: self.fermer())

        def mot(parent, texte, lettres, teinte, fond=None, **place):
            x = tk.Label(parent, text=texte, font=lettres, fg=teinte, bg=fond or parent["bg"], bd=0, anchor="w", justify="left", wraplength=px(420))
            x.pack(**place)
            return x

        corps = tk.Frame(self, bg=c["carte"])
        corps.pack(padx=px(26), pady=px(24))
        mot(corps, lier(titre), police(15, True), c["texte"], fill="x")
        mot(corps, lier(explication), police(10), c["doux"], fill="x", pady=(px(8), 0))

        liste = Panneau(corps, px, "fond", 12)
        liste.pack(fill="x", pady=(px(16), 0))
        for i, f in enumerate(fiches[: self.MONTRES]):
            rang = tk.Frame(liste, bg=c["fond"], height=px(36), width=px(430))
            rang.pack(fill="x", padx=px(12), pady=(px(6) if not i else 0, 0))
            rang.pack_propagate(False)
            image = page._image(f.x.icone)
            vignette = tk.Label(rang, bg=c["fond"], bd=0, image=image) if image else tk.Label(rang, bg=c["fond"], bd=0, text=LOGICIEL, font=icone(13), fg=c["doux"])
            case = tk.Frame(rang, bg=c["fond"], width=px(30), height=px(30))
            case.pack(side="left")
            vignette.place(in_=case, relx=0.5, rely=0.5, anchor="center")
            vignette.lift()
            if f.x.taille:
                mot(rang, desinstaller.taille(f.x.taille), police(10), c["doux"], side="right")
            mot(rang, f.titre if len(f.titre) <= 40 else f.titre[:39] + "…", police(10), c["texte"], side="left", padx=(px(10), 0))
        autres = self.n - self.MONTRES
        mot(liste, f"et {autres} autre{'s' * (autres > 1)}" if autres > 0 else "", police(9), c["doux"], fill="x", padx=px(12), pady=(px(2), px(8)))

        risques = sum(f.role == "critique" for f in fiches)
        if risques:
            bandeau = Panneau(corps, px, "panne_fond", 12)
            bandeau.pack(fill="x", pady=(px(12), 0))
            mot(bandeau, "\ue7ba", icone(12), c["panne"], side="left", anchor="n", padx=(px(12), px(10)), pady=px(11))
            tk.Label(bandeau, text=lier(f"{risques} pilote{'s' * (risques > 1)} ou composant{'s' * (risques > 1)} dont ton PC ou d'autres logiciels ont besoin."), font=police(10), fg=c["texte"], bg=c["panne_fond"], anchor="w", justify="left", wraplength=px(370)).pack(side="left", fill="x", pady=px(10))

        self.case = None
        if not self.accord:
            self.case = Coche(corps, px, self._accorder)
            self.case.configure(bg=c["carte"])
            for x in self.case.winfo_children():
                x.configure(bg=c["carte"])
            self.case.pack(anchor="w", pady=(px(16), 0))
        self.boutons = Puces(corps, px, self._repondre, droite=True)
        self.boutons.configure(bg=c["carte"], width=px(430))
        self.boutons.pack(fill="x", pady=(px(20), 0))
        self._montrer()

        self.ombre = 0.0
        self.bind("<Escape>", lambda _: self.fermer())
        self.update_idletasks()
        self._poser_le_voile()
        self.voile.deiconify()
        self.voile.update_idletasks()
        _rattacher(self.voile, page)
        self.voile.lift()
        animer(self, "ombre", self.VOILE, self._poser_le_voile, NORMAL)
        self.arriver(dy=px(28))
        self.lift()
        self.focus_force()  # Entrée ou Espace ne valident rien
        try:
            self.grab_set()  # rien d'autre ne se clique tant qu'elle est là
        except tk.TclError:
            pass  # pas affichée

    def place_voulue(self):
        f = self.page.winfo_toplevel()
        return f.winfo_rootx() + (f.winfo_width() - self.winfo_reqwidth()) // 2, f.winfo_rooty() + (f.winfo_height() - self.winfo_reqheight()) // 2

    def _poser_le_voile(self):
        f = self.page.winfo_toplevel()
        self.voile.geometry(f"{f.winfo_width()}x{f.winfo_height()}+{f.winfo_rootx()}+{f.winfo_rooty()}")
        self.voile.attributes("-alpha", self.ombre)

    def _suivre(self):
        if not self.finie and self.winfo_exists():
            self._poser_le_voile()
        super()._suivre()

    def fermer(self):  # « partir » est pris par poser_bulle
        if not self.finie:
            self.grab_release()
            animer(self, "ombre", 0.0, self._poser_le_voile, NORMAL * 0.7)
            super().fermer()

    def _montrer(self):
        if self.case:
            self.case.montrer(self.accord, f"J'ai vérifié la liste des {self.n} logiciels")
        boutons = [("annuler", "Annuler", False)]
        if self.accord:
            boutons.append(("oui", f"{self.verbe} ({self.n})", True))
        self.boutons.montrer(boutons)

    def _accorder(self):
        self.accord = not self.accord
        self._montrer()

    def _repondre(self, cle):
        self.fermer()
        if cle == "oui":
            self.oui()


class Loupe(Saisie):
    """Un bouton avec une loupe, qui s'étire en barre de recherche quand on s'en sert. `avance(largeur)` à chaque image."""

    def __init__(self, parent, px, exemple, change, avance):
        super().__init__(parent, px, exemple, change=change, hauteur=30)
        self.change, self.avance, self.large, self.cible = change, avance, float(px(30)), px(30)
        self.create_text(px(15), px(15), text="\ue721", font=icone(11), fill=COULEURS["texte"])
        d = px(20)
        plan = Planche(d, d, self.teinte)
        plan.rectangle(0, 0, d, d, d / 2, COULEURS["curseur"])
        self.disque = plan.vers()
        self.create_image(0, px(15), tags=("croix", "rond"), state="hidden")
        self.create_text(0, px(15), text="\ue711", font=icone(9), fill=COULEURS["doux"], tags=("croix", "glyphe"), state="hidden")
        self.tag_bind("croix", "<Button-1>", lambda _: self.effacer())
        self.tag_bind("croix", "<Enter>", lambda _: self._survoler_la_croix(True))
        self.tag_bind("croix", "<Leave>", lambda _: self._survoler_la_croix(False))
        self.configure(width=px(30), cursor="hand2")

    def _survoler_la_croix(self, dessus):
        self.itemconfigure("rond", image=self.disque if dessus else "")
        self.itemconfigure("glyphe", fill=COULEURS["texte" if dessus else "doux"])
        self.configure(cursor="hand2" if dessus else "xterm")

    def effacer(self):
        self._survoler_la_croix(False)
        self.mettre("")
        self.change()
        self.entree.focus_set()

    def _montrer_exemple(self):
        super()._montrer_exemple()
        if self.find_withtag("croix"):
            self.repeindre()

    def ouvrir(self, ouverte):
        self.cible = self.px(LARGE_OUVERTE if ouverte else 30)

        def dessiner():
            self.configure(width=round(self.large))
            self.avance(round(self.large))
            peindre(self.master)  # sinon ce qu'elle découvre garde les traces des puces un instant

        animer(self, "large", float(self.cible), dessiner, NORMAL)

    def repeindre(self):
        super().repeindre()
        px, l = self.px, self.winfo_width()
        efface = bool(self.entree.get()) and l > px(100)
        for piece in ("rond", "glyphe"):
            self.coords(piece, l - px(16), px(15))
        self.itemconfigure("croix", state="normal" if efface else "hidden")
        place = l - px(30) - px(12) - px(20) * efface  # ce qui reste au texte, entre la loupe et la croix
        replie = place < px(20)  # la saisie reste là, d'un pixel et de la couleur du fond : elle peut toujours recevoir le clavier
        self.coords("entree", l - px(4) if replie else px(30), px(15))
        self.itemconfigure("entree", width=1 if replie else place)
        self.configure(cursor="hand2" if replie else "xterm")


class PageDesinstaller(TeteRepliable, PageListe):
    MONTE = 14
    TRANSITION = staticmethod(succeder)  # jamais deux textes l'un sur l'autre

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        px = self.app.px
        self.cartes = []  # [(la ligne, sa fiche)]
        self.titres = {}  # {catégorie: son intertitre}
        self.images = {}  # {fichier d'icône: son image}
        self.choix, self.tri = set(), "taille"  # les filtres allumés ; aucun : tout
        self.replies = set()  # les catégories refermées d'un clic sur leur titre
        self.montres = None  # (fiches montrées, catégories refermées) : ce qui est affiché
        self.vue = None  # le logiciel dont les restes sont montrés ; None : la liste
        self.debut_travail = None  # une désinstallation ou un effacement tourne
        self.a_voir, self.partis = [], []  # désinstallés : restes à montrer, cartes à retirer
        self.dernier = self.toast = None
        self.choisis, self.visibles = [], []  # les logiciels à forcer ensemble ; ceux qu'on peut cocher parmi les montrés
        self.puces = Puces(self.corps, px, self._choisir)  # la recherche, puis les filtres
        self.saisie = Loupe(self.puces, px, "Logiciel, jeu ou éditeur", self._chercher, self._la_recherche_avance)
        self.puces.create_window(0, 0, anchor="nw", window=self.saisie)
        self.puces.debut = px(30) + px(8)
        self.puces.reserver(self.puces.debut)
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.saisie.entree.bind(evenement, lambda _: self.after_idle(self._suivre_la_recherche), add=True)
        self.saisie.entree.bind("<Escape>", lambda _: self._quitter_la_recherche(vider=True))
        self.winfo_toplevel().bind("<Button-1>", self._clic_ailleurs, add=True)
        self.socle = tk.Frame(self, bg=FOND)  # sa hauteur ne change pas en défilant : la liste n'est pas remise en page
        self.sommaire = Puces(self.socle, px, self.aller_a)  # en bas : les catégories qui suivent
        self.sommaire.fixe = True
        self.sommaire.pack(fill="x", pady=(px(12), px(14)))
        self.sommaire.bind("<Configure>", lambda e: self._mesurer_le_sommaire(e.width), add=True)
        self.outils = tk.Frame(self.corps, bg=FOND)  # sous les filtres : tout cocher à gauche, les boutons à droite
        self.tout = Coche(self.outils, px, self._cocher_tout)
        self.tout.pack(side="left", anchor="n", pady=(px(4), 0))
        self.actions = Puces(self.outils, px, self._agir_sur_la_liste, droite=True)
        self.actions.pack(side="right", fill="x", expand=True, padx=(px(12), 0))
        self.groupes, self.prevu = [], False  # [(catégorie, combien)] de la liste montrée ; le sommaire va se mettre à jour
        self.collant = tk.Label(self.zone, font=police(10, True), bg=FOND, fg=COULEURS["texte"], anchor="w", padx=px(28 + MARGE), pady=px(8), cursor="hand2")
        tk.Frame(self.collant, bg=COULEURS["trait"], height=1).place(relx=0, rely=1.0, relwidth=1, anchor="sw")
        self.collant.bind("<Button-1>", lambda _: self.aller_a(self.collee))
        self.collee = None  # la catégorie dont le nom reste en haut
        self.zone.toile.configure(yscrollcommand=self._defile)
        self._replier_la_tete()

    def _zone(self):
        self.corps = tk.Frame(self, bg=self.app.c["fond"])  # les filtres et la liste
        return Liste(self.corps, self.app.px, self.app.c)

    def _image(self, source):
        if source not in self.images:
            png = self.icones.get(source)
            self.images[source] = png and tk.PhotoImage(master=self, data=png)  # tkinter efface une image que personne ne garde
        return self.images[source]

    @property
    def analyse(self):
        """Le menu montre aussi où en est une désinstallation, depuis un autre écran."""
        if self.debut_travail is not None:
            return avancement(time.monotonic() - self.debut_travail, DESINSTALLATION_S)
        return super().analyse

    def montrer(self):
        if self.vue is None:  # ne pas remplacer une liste de restes en cours de lecture
            super().montrer()

    def prevenir(self, phrase, reussi=None):
        """Un son, et une bulle si la personne regarde ailleurs."""
        bruits.fini()
        if not (self.winfo_viewable() and self.focus_displayof()):
            titre = {True: "C'est désinstallé", False: "La désinstallation n'est pas finie"}.get(reussi, "Il reste des choses à vérifier")
            self.app._montrer_bulle(titre, f"{phrase} Clique ici pour voir.", lambda: (self.app.ouvrir(), self.app.aller("desinstaller")))

    # ------------------------------------------------------------ après une désinstallation

    def _suite(self):
        """La file est vide : montrer les restes à cocher s'il y en a, sinon retirer les cartes et le confirmer."""
        if not self.winfo_exists() or self.file or self.vue is not None:
            return
        a_voir, self.a_voir = self.a_voir, []
        if a_voir:
            numero = desinstaller.reunir(a_voir)
            if any(desinstaller.trouves(numero)):
                succeder(self, lambda: self.voir(numero), monte=self.MONTE)
                return
            self.partis += a_voir
        self._retirer()

    def _retirer(self):
        demandes, self.partis = dict.fromkeys(self.partis), []
        partis = [n for n in demandes if desinstaller.parti(n)]
        sortants = [(x, f) for x, f in self.cartes if f.numero in partis]
        if not sortants:
            return
        noms = [f.titre for _, f in sortants]
        sous = self.titres.get(sortants[0][0].categorie)
        self.cartes = [c for c in self.cartes if c not in sortants]
        self.choisis = [n for n in self.choisis if n not in partis]
        if self.dernier:
            self.champ.dire(desinstaller.titre([x for x, _ in self.cartes]), self.dernier.note, self._etat(self.dernier.lignes))
        self._montrer_puces()
        self.filtrer(anime=False, sous=sous if sous in self.zone.blocs else None)  # ce qui suit remonte
        if self.toast and self.toast.winfo_exists():
            self.toast.destroy()
        texte = f"{noms[0]} n'est plus sur ton PC." if len(noms) == 1 else f"{len(noms)} logiciels ne sont plus sur ton PC."
        self.toast = Confirmation(self, texte)

    def _revenir_a_la_liste(self):
        self.vue = None
        self.zone.vider()
        self.montres = None
        self._montrer_saisie()
        self._montrer_puces()
        self.filtrer(anime=False)
        self.after(350, self._suite)

    # ------------------------------------------------------------ liste, catégories et recherche

    def _la_recherche_avance(self, large):
        """La loupe en est là : les filtres la suivent."""
        self.puces.avancer(large + self.app.px(8))

    def _chercher(self):
        self._montrer_puces()  # « Tout réinitialiser » vient avec la saisie
        self.filtrer(anime=False)  # à chaque frappe : un fondu ferait clignoter

    def _reinitialiser(self):
        self.choix.clear()
        self.saisie.mettre("")
        self._choisir()

    def _suivre_la_recherche(self):
        self._ouvrir_la_recherche(self.focus_get() is self.saisie.entree or bool(self.saisie.entree.get()))

    def _ouvrir_la_recherche(self, ouverte):
        self.saisie.ouvrir(ouverte)
        self.puces.reserver(self.saisie.cible + self.app.px(8))

    def _quitter_la_recherche(self, vider=False):
        if vider:
            self.saisie.mettre("")
            self._chercher()
        self.focus_set()

    def _clic_ailleurs(self, e):
        """Tk garde le clavier à la saisie : un clic ailleurs le lui retire, pour qu'elle se replie."""
        gardent = self.puces, self.outils, self.socle, self.collant  # filtrer ou descendre ne la referme pas
        if self.saisie.winfo_exists() and not any(str(e.widget).startswith(str(x)) for x in gardent) and self.winfo_toplevel().focus_get() is self.saisie.entree:
            self._quitter_la_recherche()

    def _montrer_saisie(self):
        px = self.app.px
        self.puces.pack(fill="x", padx=px(28), pady=(px(10), 0), before=self.zone)
        self.outils.pack(fill="x", padx=(px(28 + MARGE), px(28)), pady=(px(22), 0), before=self.zone)

    def _cacher_saisie(self):
        self.collant.place_forget()
        self.puces.pack_forget()
        self.outils.pack_forget()
        self.socle.pack_forget()

    def _montrer_sommaire(self, groupes):
        """`groupes` : [(catégorie, combien)] de la liste montrée."""
        self.groupes = groupes
        if len(groupes) > 1:
            self.update_idletasks()
            self._mesurer_le_sommaire(self.zone.winfo_width())
            self.socle.pack(side="bottom", fill="x", padx=self.app.px(28))
        else:
            self.socle.pack_forget()
        self._prevoir_le_sommaire()

    def _mesurer_le_sommaire(self, large):
        """La place de toutes les puces qu'il pourra proposer : elle ne change qu'avec la liste ou la largeur."""
        self.sommaire.configure(height=self.sommaire.hauteur([f"{c} · {n} ↓" for c, n in self.groupes[1:]], large))

    def _defile(self, debut, fin):
        self.zone.barre.set(debut, fin)
        self.zone.suivre_la_souris()
        self._coller()
        self._prevoir_le_sommaire()

    def _coller(self):
        """Au milieu d'une catégorie, son nom reste en haut de la liste."""
        haut, dite = self.zone.toile.canvasy(0), None
        if self.vue is None and self.cartes:
            for categorie, _ in self.groupes:
                if self.titres[categorie].y < haut:
                    dite = categorie
        if dite is None:
            self.collee = None
            self.collant.place_forget()
            return
        self.collee = dite
        texte = self.titres[dite].texte
        if self.collant["text"] != texte or not self.collant.winfo_manager():
            self.collant.configure(text=texte)
            self.collant.place(in_=self.zone.toile, x=0, y=0, relwidth=1)
            self.collant.lift()

    def _prevoir_le_sommaire(self):
        if not self.prevu:  # une seule fois, quand tout est en place
            self.prevu = True
            self.after_idle(self._suivre_le_sommaire)

    def _suivre_le_sommaire(self):
        """Ne propose que les catégories pas encore atteintes : ni celle qu'on lit, ni les précédentes. Tout en bas, plus aucune."""
        self.prevu = False
        self._coller()
        px, toile = self.app.px, self.zone.toile
        haut = toile.canvasy(0) + px(60)
        suite = []
        if self.vue is None and self.cartes and toile.yview()[1] < 0.999:
            suite = [(c, n) for c, n in self.groupes if self.titres[c].y > haut]
        self.sommaire.montrer([(c, f"{c} · {n} ↓", False) for c, n in suite])

    def aller_a(self, categorie):
        """Fait défiler en douceur jusqu'à cette catégorie, et la déplie."""
        if categorie in self.replies:
            self._replier(categorie)
        self.zone.finir_de_dessiner()
        self.zone.mener(self.titres[categorie].y)

    def lancer(self, cacher=False):
        super().lancer(cacher=True)  # la liste d'avant laisse toujours la place au cercle

    def _montrer_progres(self):
        self._cacher_saisie()
        super()._montrer_progres()

    def _recevoir(self, r):
        super()._recevoir(r)
        if not self.ratee:
            self.dernier = r
        if self.vue is None and self.cartes:
            self._montrer_saisie()
            self.montres = None  # le sommaire revient avec le reste
            self._montrer_le_choix()
            self.filtrer()

    def _choisir(self, choix=None, tri=None):
        """Un clic allume ou éteint un filtre ; plusieurs s'ajoutent. « Tout » les éteint."""
        if choix == TOUT:
            self.choix.clear()
        elif choix:
            self.choix ^= {choix}
        self.tri = tri or self.tri
        self._montrer_puces()  # le filtre choisi s'allume tout de suite, avant que la liste change
        self.update_idletasks()
        self.filtrer()

    def _montrer_puces(self):
        presentes = [c for c in desinstaller.CATEGORIES if any(x.categorie == c for x, _ in self.cartes)]
        combien = {TOUT: len(self.cartes), EN_FOND: sum(_en_fond(x) for x, _ in self.cartes), **{c: sum(x.categorie == c for x, _ in self.cartes) for c in presentes}}
        puces = [(x, f"{COURTS.get(x, x)} ({combien[x]})", x in self.choix or x == TOUT and not self.choix) for x in (TOUT, *presentes, EN_FOND)]
        self.puces.montrer(puces)
        self._montrer_le_choix()

    def _trier_autrement(self):
        self._choisir(tri=list(TRIS)[(list(TRIS).index(self.tri) + 1) % len(TRIS)])

    def _marquer(self, numero):
        for _, fiche in self.cartes:
            if fiche.numero == numero:
                self.zone.cocher(fiche, numero in self.choisis)

    def _montrer_le_tout(self):
        choisis = set(self.choisis)
        tous = bool(self.visibles) and choisis.issuperset(self.visibles)
        self.tout.montrer(tous, f"Tout sélectionner ({len(self.visibles)})", moins=not tous and bool(choisis))

    def _cocher_tout(self):
        """Coche les cartes montrées, ou les décoche si elles le sont toutes : la recherche et la catégorie comptent."""
        if set(self.choisis).issuperset(self.visibles):
            self.choisis = [n for n in self.choisis if n not in self.visibles]
        else:
            self.choisis += [n for n in self.visibles if n not in self.choisis]
        for numero in self.visibles:
            self._marquer(numero)
        self._montrer_le_choix()

    def _choisir_celui(self, numero):
        self.choisis.remove(numero) if numero in self.choisis else self.choisis.append(numero)
        self._marquer(numero)
        self._montrer_le_choix()

    def _montrer_le_choix(self, recherche=False):
        """Les boutons à droite : le tri, l'export et, dès qu'une case est cochée, ce qu'on peut faire du choix."""
        self._montrer_le_tout()
        boutons = [("trier", TRIS[self.tri], False), ("exporter", "Exporter la liste", False)]
        if self.choix or self.saisie.entree.get():  # à gauche des autres, qui ne bougent pas
            boutons.insert(0, ("reinitialiser", REINITIALISER, False))
        if recherche:
            boutons += [("decocher", "Tout désélectionner", False), ("forcer", "Recherche des traces…", True)]
        elif self.choisis:
            n = len(self.choisis)
            boutons += [("decocher", "Tout désélectionner", False), ("forcer", f"Supprimer de force ({n})", False), ("desinstaller", f"Désinstaller ({n})", True)]
        self.actions.montrer(boutons)

    def _agir_sur_la_liste(self, cle):
        {"reinitialiser": self._reinitialiser, "trier": self._trier_autrement, "exporter": self._exporter, "decocher": self._tout_decocher, "forcer": self._confirmer_le_forcage, "desinstaller": self._confirmer_la_desinstallation}[cle]()

    def _tout_decocher(self):
        anciens, self.choisis = self.choisis, []
        for numero in anciens:
            self._marquer(numero)
        self._montrer_le_choix()

    def _fiches_choisies(self):
        return [f for _, f in self.cartes if f.numero in self.choisis]

    def _confirmer_la_desinstallation(self):
        fiches = self._fiches_choisies()

        def oui():
            self._tout_decocher()
            for fiche in fiches:
                self.ouvrir(f"faire:desinstaller\t{fiche.numero}", fiche)

        GardeFou(self, f"Désinstaller {len(fiches)} logiciel{'s' * (len(fiches) > 1)} ?", "Ils partent l'un après l'autre, chacun avec son désinstallateur. Ensuite, Vigie cherche leurs restes.", fiches, "Désinstaller", oui)

    def _confirmer_le_forcage(self):
        fiches = self._fiches_choisies()
        GardeFou(self, f"Supprimer de force {len(fiches)} logiciel{'s' * (len(fiches) > 1)} ?", "Leur désinstallateur ne sera pas lancé : Vigie cherche leurs traces et te les montre à cocher. Rien n'est effacé avant ta validation. À garder pour ceux qui refusent de se désinstaller.", fiches, "Chercher leurs traces", self._forcer_les_choisis)

    def _forcer_les_choisis(self):
        """Cherche les traces de tous, puis les montre ensemble : rien n'est effacé sans la liste à cocher."""
        if self.file:  # une recherche ou une désinstallation tourne déjà
            return
        page, numero = self, desinstaller.SEPARE.join(self.choisis)

        class Recherche:
            def attendre(self, en_file):
                page._montrer_le_choix(recherche=True)

            def finir(self, reussi, phrase, suite=None):
                page.choisis = []
                page._montrer_le_choix()
                succeder(page, lambda: page.voir(numero), monte=page.MONTE)

            def dire(self, phrase):
                page.champ.dire("La recherche a échoué", phrase, "alerte")

        PageListe.ouvrir(self, f"faire:forcer\t{numero}", Recherche())

    def _registre(self, numero, fiche):
        try:
            desinstaller.ouvrir_le_registre(numero)
        except OSError as erreur:
            fiche.dire(f"Impossible de l'ouvrir : {erreur.strerror}.")

    def _exporter(self):
        try:
            os.startfile(desinstaller.exporter([x for x, _ in self.cartes]))
        except OSError as erreur:
            self.champ.dire("L'export a échoué", str(erreur), "alerte")

    def _remplir(self, lignes):
        self.vue = None
        self.zone.vider()
        self.images = {}
        presents = {x.lien.partition("\t")[2] for x in lignes}
        self.choisis = [n for n in self.choisis if n in presents]
        self.cartes = [(x, Fiche(self, x)) for x in lignes]
        self.titres = {c: Titre("", lambda c=c: self._replier(c)) for c in desinstaller.CATEGORIES}
        self.montres = None
        self._montrer_puces()
        self.filtrer()

    def _rien(self):
        """Quand la recherche et les filtres ne laissent rien."""
        px = self.app.px
        return [
            Piece(lambda toile: Mascotte(toile, px, px(96)), avant=28, apres=12),
            Piece(lambda toile: self.app.grand(toile, "Aucun logiciel trouvé", 14), apres=6),
            Piece(lambda toile: self.app.texte(toile, "Rien ne correspond à ta recherche ou à tes filtres.", couleur="doux"), apres=14),
            Rangee([(REINITIALISER, self._reinitialiser, False)], avant=0, centre=True),
        ]

    def _replier(self, categorie):
        """La catégorie se referme ou se déplie : ce qui la suit glisse par-dessus ses cartes, ou les découvre."""
        self.zone.finir_de_glisser()
        titre = self.titres[categorie]
        self.replies ^= {categorie}
        self.filtrer(anime=False, sous=titre if titre in self.zone.blocs else None)

    def filtrer(self, anime=True, sous=None):
        """Les fiches sont gardées : on choisit seulement lesquelles dessiner, et dans quel ordre."""
        if self.vue is not None or not self.cartes:
            return
        cherche = _trier(self.saisie.entree.get())

        def voulu(x):
            dedans = not self.choix or x.categorie in self.choix or EN_FOND in self.choix and _en_fond(x)
            return dedans and cherche in _trier(f"{x.titre} {x.detail.splitlines()[0]}")

        montres = [(x, f) for x, f in self.cartes if voulu(x)]
        replies = set() if cherche or self.choix else set(self.replies)  # chercher ou filtrer montre tout ce qui répond
        self.visibles = [f.numero for x, f in montres if x.categorie not in replies and x.categorie != desinstaller.STORE]  # rien de caché n'est coché
        self._montrer_le_tout()
        rang = desinstaller.CATEGORIES.index
        montres.sort(key=lambda y: rang(y[0].categorie))
        if self.tri == "nom":
            montres.sort(key=lambda y: (rang(y[0].categorie), y[0].titre.lower()))
        elif self.tri == "date":  # les plus récents d'abord ; sans date, à la fin
            montres.sort(key=lambda y: (rang(y[0].categorie), -int(y[0].date if y[0].date.isdecimal() else 0)))
        ordre = [f for _, f in montres], replies
        if ordre == self.montres:
            return
        memes = bool(self.montres) and self.montres[0] == ordre[0]  # replier une catégorie laisse la liste où elle est
        blocs, groupes = [], []
        for categorie in dict.fromkeys(x.categorie for x, _ in montres):
            groupe = [(x, f) for x, f in montres if x.categorie == categorie]
            poids = sum(x.taille for x, _ in groupe)
            titre = self.titres[categorie]
            titre.ouvert = categorie not in replies
            titre.texte = f"{categorie} ({len(groupe)}" + (f" - {desinstaller.taille(poids)}" if poids else "") + ")"
            blocs.append(titre)
            groupes.append((categorie, len(groupe)))
            if categorie not in replies:
                blocs += [f for _, f in groupe]

        def ranger():
            if sous:  # une catégorie se plie : seul ce qui est dessous bouge
                self.zone.plier(blocs, sous)
            else:
                self.zone.poser(blocs or self._rien(), en_haut=not memes)
            self._montrer_sommaire(groupes)

        premier, self.montres = self.montres is None, ordre
        ranger() if premier or memes or not anime else succeder(self, ranger, monte=self.app.px(16), boite=self._sous_les_outils())

    def _sous_les_outils(self):
        """La liste et la barre du bas, sur l'écran : la barre qui s'en va rend sa place à la liste, qui se montrerait là trop tôt."""
        x, y = self.zone.winfo_rootx(), self.zone.winfo_rooty()
        return x, y, x + self.zone.winfo_width(), self.winfo_rooty() + self.winfo_height()

    def ouvrir(self, lien, piece):
        if lien.startswith("voir:"):
            succeder(self, lambda: self.voir(lien.removeprefix("voir:")), monte=self.MONTE)
            return
        if lien.startswith(("faire:desinstaller", "faire:forcer")) and isinstance(piece, Fiche):
            piece = Suivi(self, piece)
        super().ouvrir(lien, piece)

    # ------------------------------------------------------------ restes

    def voir(self, numero, phrase=""):
        app, px = self.app, self.app.px
        self.vue, self.affiche = numero, None
        self._cacher_saisie()
        sur, doute = desinstaller.trouves(numero)
        cases = {}  # {numéro du reste: son bloc}
        blocs = [Titre(f"Restes de {desinstaller.noms(numero)}", avant=0, apres=6), Phrase(phrase or ("Coche ce qui doit partir. Les fichiers vont à la corbeille." if sur or doute else "Plus aucune trace."))]
        if not sur and not doute:
            blocs.append(Piece(lambda toile: Pastille(toile, app, COCHE, "ok", 60, onde=True), centre=False))

        def cocher(cle):
            cases[cle].cocher(self.zone, not cases[cle].coche)

        for titre, liste, coche in (("", sur, True), ("À vérifier : décoché, rien ne part sans ton choix", doute, False)):
            if titre and liste:
                blocs.append(Titre(titre, taille=11, avant=14, apres=6))
            for reste in liste:
                cle, texte = desinstaller.numeroter(reste), desinstaller.en_clair(reste)
                if desinstaller.sauvegarde(reste):
                    texte = f"⚠ Sauvegardes de jeu : {texte}"
                cases[cle] = Case(texte, coche, lambda cle=cle: cocher(cle))
                blocs.append(cases[cle])

        page = self

        class Effacement:
            """Ce que PageListe attend de ce qui a été cliqué : le cercle prend la place de la liste."""

            def attendre(self, en_file):
                page.debut_travail = time.monotonic()

                def couvrir():
                    haut = px(10)
                    page.progres = Attente(page, px, EFFACEMENT_S, "Effacement, puis nouvelle recherche…", page.debut_travail)
                    page.progres.place(in_=page.zone, y=-haut, relwidth=1, relheight=1, height=haut)
                    page._sur_ce_qui_se_voit(haut)

                succeder(page, couvrir)

            def finir(self, reussi, phrase, suite=None):
                if page.progres and not page.progres.finir():
                    page.after(50, self.finir, reussi, phrase, suite)
                    return
                page.debut_travail = None

                def montrer_le_resultat():
                    if page.progres:
                        page.progres.destroy()
                        page.progres = None
                    if page.vue != numero:
                        return
                    if reussi:  # fait : retour à la liste, sans page de résultat
                        page.partis += numero.split(desinstaller.SEPARE)
                        page._revenir_a_la_liste()
                    else:
                        page.voir(numero, phrase)

                succeder(page, montrer_le_resultat, monte=page.MONTE)
                page.prevenir(phrase, reussi)

        def lancer():
            voulus = [c for c, bloc in cases.items() if bloc.coche]
            if voulus and not page.file:  # un seul effacement à la fois
                page.ouvrir(f"faire:effacer\t{numero}\t{','.join(voulus)}", Effacement())

        def revenir():
            if page.file:  # un effacement tourne : son résultat arrive sur cet écran
                return

            page.partis += numero.split(desinstaller.SEPARE)  # seuls ceux qui ne sont plus installés partent
            succeder(page, page._revenir_a_la_liste)

        boutons = [("Effacer la sélection", lancer, True)] if cases else []
        blocs.append(Rangee([*boutons, ("Retour à la liste", revenir, False)]))
        self.zone.poser(blocs, en_haut=True)
