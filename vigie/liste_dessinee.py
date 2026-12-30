"""Une longue liste et des rangées de puces, dessinées sur des toiles.

Des milliers de vraies pièces qu'on déplace laissent des traînées et font attendre : ici tout est un dessin, que Tk
repeint d'un seul coup. Elle défile, se filtre et se déplie sans rien perdre en route.
"""

import itertools
import math
import tkinter as tk
from tkinter import font as polices

from dessin import COULEURS, PETIT, RAYON, Defilant, Planche, case_a_cocher, icone, lettre, melange, police
from mouvement import APPUI, NORMAL, VITE, animer, arreter, en_route

_numeros = itertools.count()


_MESURES = {}  # {(toile, police, texte): sa largeur} ; {(toile, police): la police}


def _mesure(toile, lettres, texte):
    """La largeur de ce texte. Gardée : créer une police à chaque mesure coûtait l'essentiel d'un redessin."""
    cle = str(toile), lettres, texte
    if cle not in _MESURES:
        police_ = _MESURES.get(cle[:2]) or _MESURES.setdefault(cle[:2], polices.Font(toile, lettres))
        _MESURES[cle] = police_.measure(texte)
    return _MESURES[cle]


class _Images:
    """Les fonds arrondis, gardés : des centaines de boutons et de cartes partagent les mêmes."""

    def __init__(self):
        self.gardees = {}

    def arrondi(self, l, h, r, couleur, fond, creux=0, anneau=None):
        cle = l, h, r, couleur, fond, creux, anneau
        if cle not in self.gardees:
            if len(self.gardees) > 400:  # les couleurs intermédiaires d'un survol s'accumulent
                self.gardees.clear()
            plan = Planche(l, h, fond)
            large, bord = l, creux
            if anneau:
                plan.rectangle(bord, bord, large - 2 * bord, h - 2 * bord, r, anneau)
                bord += 2
            plan.rectangle(bord, bord, large - 2 * bord, h - 2 * bord, max(1, r - bord), couleur)
            self.gardees[cle] = plan.vers()
        return self.gardees[cle]


def _teintes(fond, principal, actif):
    """Le fond et le texte d'un bouton posé sur `fond`."""
    c = COULEURS
    gris = c["curseur" if fond in (c["carte_gain"], c["carte_critique"]) else "survol"]  # sur une carte teintée, le gris habituel ne se voit pas
    if not actif:
        return gris, c["doux"]
    return (c["accent"], c["sur_accent"]) if principal else (gris, c["texte"])


# ------------------------------------------------------------ la liste


class Bloc:
    """Un morceau de la liste, de haut en bas. `dessiner(liste, y, large)` pose ses dessins à partir de `y` et rend où il finit."""

    avant = apres = 0  # la place au-dessus et au-dessous, en points d'écran à 100 %

    def __init__(self):
        self.tag = f"b{next(_numeros)}"
        self.y = self.bas = 0


class Titre(Bloc):
    def __init__(self, texte, action=None, taille=13, avant=18, apres=10):
        super().__init__()
        self.texte, self.action, self.taille, self.avant, self.apres = texte, action, taille, avant, apres
        self.ouvert = True

    def dessiner(self, liste, y, large):
        if not self.action:
            return liste.ecrire(self.tag, 0, y, self.texte, lettre(self.taille), "texte", large)
        px, toile, fond = liste.px, liste.toile, COULEURS["fond"]
        cote, r = px(30), px(PETIT)
        plaque = toile.create_image(0, y, anchor="nw", tags=(self.tag, "bloc"))
        toile.create_text(cote // 2, y + cote // 2, text="\ue70d" if self.ouvert else "\ue76c", font=icone(9), fill=COULEURS["texte"], tags=(self.tag, "bloc"))
        liste.ecrire(self.tag, cote + px(12), y + cote // 2, self.texte, lettre(self.taille), "texte", large - cote - px(12), ancre="w")

        def peindre(clair, appui, vise):
            couleur = melange(COULEURS["survol"], COULEURS["texte"], 0.18 * clair)
            liste.montrer_image(plaque, liste.images.arrondi(cote, cote, r, couleur, fond, round(px(2) * 0.75 * appui), COULEURS["texte"] if vise else None))

        liste.zone(self, "titre", (0, y, large, y + cote), self.action, peindre)
        return y + cote


class Phrase(Bloc):
    def __init__(self, texte, couleur="doux", apres=8):
        super().__init__()
        self.texte, self.couleur, self.apres = texte, couleur, apres

    def dessiner(self, liste, y, large):
        return liste.ecrire(self.tag, 0, y, self.texte, police(10), self.couleur, large)


class Case(Bloc):
    """Une case à cocher et sa phrase : toute la ligne se clique."""

    def __init__(self, texte, coche, action):
        super().__init__()
        self.texte, self.coche, self.action, self.apres = texte, coche, action, 2

    def dessiner(self, liste, y, large):
        px = liste.px
        liste.case(self, px(1), y + px(3), self.coche, COULEURS["fond"])
        bas = max(liste.ecrire(self.tag, px(26), y + px(2), self.texte, police(10), "texte", large - px(26)), y + px(20)) + px(2)
        liste.zone(self, "case", (0, y, large, bas), self.action)
        return bas

    def cocher(self, liste, coche):
        self.coche = coche
        liste.cocher(self, coche)


class Rangee(Bloc):
    """Des boutons à la suite : [(texte, action, principal)]."""

    def __init__(self, boutons, avant=14, centre=False):
        super().__init__()
        self.boutons, self.avant, self.centre = boutons, avant, centre

    def dessiner(self, liste, y, large):
        px = liste.px
        x = (large - sum(liste.large_bouton(t, 38) for t, _, _ in self.boutons) - px(8) * (len(self.boutons) - 1)) // 2 if self.centre else 0
        for texte, action, principal in self.boutons:
            x += liste.bouton(self, texte, x, y, texte, action, COULEURS["fond"], principal, hauteur=38) + px(8)
        return y + px(38)


class Piece(Bloc):
    """Une vraie pièce au milieu de la liste : la mascotte, une pastille."""

    def __init__(self, fabriquer, avant=4, apres=8, centre=True):
        super().__init__()
        self.fabriquer, self.avant, self.apres, self.centre, self.piece = fabriquer, avant, apres, centre, None

    def dessiner(self, liste, y, large):
        if self.piece is None or not self.piece.winfo_exists():
            self.piece = self.fabriquer(liste.toile)
        liste.toile.create_window(large // 2 if self.centre else 0, y, window=self.piece, anchor="n" if self.centre else "nw", tags=(self.tag, "bloc"))
        return y + self.piece.winfo_reqheight()


class _Toile(tk.Canvas):
    glisse = 300  # menu plié ou déplié : la droite des cartes (poids et bouton) suit le bord droit, voir mouvement.plier()

    def __init__(self, parent, liste, **options):
        super().__init__(parent, **options)
        self.liste, self.px = liste, liste.px

    def repeindre(self):
        self.liste.redessiner()


class Liste(Defilant):
    """Une zone qui défile dont tout est dessiné. `poser(blocs)` la remplit ; `maj(bloc)` n'en redessine qu'un."""

    def __init__(self, parent, px, c):
        super().__init__(parent, px, c)
        self.px, self.blocs, self.zones, self.total, self.images = px, [], {}, 0, _Images()
        self.sous = self.appuye = self.vise = None  # les clés des zones sous la souris, enfoncée, désignée au clavier
        self.tenues = {}  # {dessin: son image} : Tk efface une image que plus personne ne garde, même affichée
        self.large_dessine = 0
        self.apres_le_glissement = None  # ce qui reste à faire quand des blocs ont fini de glisser
        self.a_dessiner, self.suite_prevue, self.fin_dessinee = [], None, 0  # les blocs sous ce qui se voit, pas encore posés
        ancienne = self.toile
        self.toile = _Toile(self, self, bg=c["fond"], highlightthickness=0, takefocus=True)
        ancienne.destroy()
        self.toile.pack(side="left", fill="both", expand=True)
        self.toile.configure(yscrollcommand=self.barre.set)
        self.contenu = tk.Frame(self.toile, bg=c["fond"])  # vide : PageListe demande s'il a des enfants
        self.toile.bind("<Configure>", self._elargir)
        self.toile.bind("<Motion>", lambda e: self._survoler(self._sous(e.x, e.y)))
        self.toile.bind("<Leave>", lambda _: self._survoler(None))
        self.toile.bind("<ButtonPress-1>", self._appuyer)
        self.toile.bind("<ButtonRelease-1>", self._relacher)
        self.toile.bind("<Tab>", lambda _: self._viser(1))
        for touche in ("<Shift-Tab>",):
            self.toile.bind(touche, lambda _: self._viser(-1))
        for touche in ("<Return>", "<space>"):
            self.toile.bind(touche, lambda _: self.vise in self.zones and self.zones[self.vise][1]())
        self.toile.bind("<FocusOut>", lambda _: self._designer(None))

    # ---------------- contenu

    def poser(self, blocs, en_haut=False):
        blocs = list(blocs)
        for bloc in self.blocs:  # les vraies pièces qui s'en vont ne restent pas cachées derrière
            if isinstance(bloc, Piece) and bloc.piece and bloc not in blocs:
                bloc.piece.destroy()
        self.blocs = blocs
        arreter(self.toile, "decalage")
        self.apres_le_glissement = None  # un nouveau contenu remplace ce qui glissait
        if en_haut:
            arreter(self, "haut")
        self.redessiner()
        if en_haut:
            self.toile.yview_moveto(0)
            if self.sens:
                self.sens(-1)

    def vider(self):
        self.poser([], en_haut=True)

    def redessiner(self):
        self.finir_de_glisser()  # ce qui était prévu après le glissement est fait avant de tout refaire
        toile, large = self.toile, max(self.toile.winfo_width(), 1)
        ici = toile.canvasy(0)
        for cle in (self.sous, self.appuye):  # ce qui était sous la souris n'y est plus forcément
            if cle:
                for nom in ("clair", "appui"):
                    arreter(toile, f"{nom}_{cle}")
                    setattr(toile, f"{nom}_{cle}", 0.0)
        self.sous = self.appuye = None
        toile.delete("all")
        self.tenues = {}
        toile.configure(bg=COULEURS["fond"])
        self.zones, self.large_dessine, self.fin_dessinee = {}, large, 0
        self.a_dessiner = list(self.blocs) if large > 1 else []
        for bloc in self.a_dessiner:
            bloc.y = bloc.bas = float("inf")  # pas encore atteint
        self._avancer_le_dessin(jusqu_a=ici + 2 * toile.winfo_height())  # ce qui se voit, et une page d'avance
        self._borner(ici)
        self._montrer_la_visee()
        self.suivre_la_souris()

    PAQUET = 4  # blocs posés ensuite à chaque fois : assez peu pour ne pas retenir une image

    def _avancer_le_dessin(self, combien=None, jusqu_a=float("inf")):
        """Pose les blocs qui attendent ; le reste viendra un peu plus tard, sous ce qui se voit."""
        if self.suite_prevue:
            self.after_cancel(self.suite_prevue)
            self.suite_prevue = None
        poses = 0
        while self.a_dessiner and self.fin_dessinee < jusqu_a and (combien is None or poses < combien):
            bloc = self.a_dessiner.pop(0)
            self.fin_dessinee = self._poser_bloc(bloc, self.fin_dessinee + self.px(bloc.avant), self.large_dessine) + self.px(bloc.apres)
            poses += 1
        faits = len(self.blocs) - len(self.a_dessiner)
        self.total = self.fin_dessinee
        if self.a_dessiner:  # hauteur prévue : l'ascenseur ne saute pas quand la suite arrive
            self.total += len(self.a_dessiner) * self.fin_dessinee // max(1, faits)
            self.suite_prevue = self.after(16, self._dessiner_la_suite)

    def _dessiner_la_suite(self):
        self.suite_prevue = None
        if self.apres_le_glissement:  # rien ne se pose pendant un mouvement
            return
        self._avancer_le_dessin(self.PAQUET)
        self._borner(self.toile.canvasy(0))

    def finir_de_dessiner(self):
        """Tout poser maintenant : pour aller à un endroit de la liste, il faut savoir où il est."""
        if self.a_dessiner:
            self._avancer_le_dessin()
            self._borner(self.toile.canvasy(0))

    def destroy(self):
        if self.suite_prevue:
            self.after_cancel(self.suite_prevue)
        super().destroy()

    def _poser_bloc(self, bloc, y, large):
        bloc.y = y
        bloc.bas = bloc.dessiner(self, y, large)
        return bloc.bas

    def _borner(self, ici):
        """La nouvelle hauteur, sans perdre où on en était."""
        visible = self.toile.winfo_height()
        total = self.total + self.couvert
        haut = max(total, visible, 1)
        self.toile.configure(scrollregion=(0, 0, self.large_dessine, haut))
        self.toile.yview_moveto(max(0, min(ici, total - visible)) / haut)

    def _region(self):
        self._borner(self.toile.canvasy(0))

    def couvrir(self, points):
        if points != self.couvert and self.large_dessine <= 1:
            self.couvert = points
        else:
            super().couvrir(points)

    def maj(self, bloc):
        """Ce bloc a changé. S'il a changé de hauteur, tout ce qui le suit bouge : la liste est refaite."""
        if bloc not in self.blocs or self.large_dessine <= 1 or bloc in self.a_dessiner:  # il sera posé à jour
            return
        haut = bloc.bas
        self._effacer(bloc)
        if self._poser_bloc(bloc, bloc.y, self.large_dessine) != haut:
            self.redessiner()
        else:
            self._montrer_la_visee()

    def plier(self, blocs, titre):
        """`blocs` remplace la liste : sous `titre`, des blocs s'en vont ou arrivent. Ce qui suit glisse, et les recouvre ou les découvre.

        Rien au-dessus n'est redessiné, et dessous seulement ce qui se voit : c'est ce qui rend le clic immédiat.
        """
        self.finir_de_glisser()
        if self.large_dessine <= 1 or titre not in self.blocs or titre not in blocs or titre in self.a_dessiner:
            self.poser(blocs)
            return
        toile, anciens, blocs = self.toile, self.blocs, list(blocs)
        ici, visible = toile.canvasy(0), toile.winfo_height()
        self._avancer_le_dessin(jusqu_a=ici + visible)
        if self.suite_prevue:
            self.after_cancel(self.suite_prevue)
            self.suite_prevue = None
        rang = anciens.index(titre) + 1
        charniere = next((b for b in anciens[rang:] if b in blocs), None)  # le premier bloc qui reste, sous ce qui change
        partants = anciens[rang:anciens.index(charniere) if charniere else None]
        arrivants = blocs[blocs.index(titre) + 1:blocs.index(charniere) if charniere else None]
        suivants = anciens[anciens.index(charniere):] if charniere else []
        debut, total = titre.bas + self.px(titre.apres), self.total
        self._effacer(titre)
        self._poser_bloc(titre, titre.y, self.large_dessine)
        self.blocs = blocs
        reste = blocs[blocs.index(titre) + 1:]
        voile = toile.create_rectangle(0, debut, self.large_dessine, total + 3 * visible, fill=COULEURS["fond"], width=0, tags="voile")
        if partants:  # ils restent affichés, sans plus répondre, tant que la suite ne les a pas recouverts
            for bloc in partants:
                toile.addtag_withtag("ancien", bloc.tag)
                self._oublier_les_zones(bloc)
            for bloc in suivants:
                self._effacer(bloc)
            haut = charniere.y - self.px(charniere.avant) if charniere and charniere.y != float("inf") else ici + visible
            course = max(0, min(haut, ici + visible) - debut)
            self.a_dessiner, self.fin_dessinee = list(reste), debut
            self._avancer_le_dessin(jusqu_a=ici + 2 * visible)
            nouveau_total, depart, arrivee = self.total, course, 0
            suite = [b for b in reste if b not in self.a_dessiner]
        else:  # les nouveaux sont posés sous le voile, ce qui suivait part de là et descend
            self.a_dessiner, self.fin_dessinee = list(arrivants), debut
            cible = titre.y - self.px(10) if debut - ici > visible // 2 else ici  # un titre en bas d'écran remonte, pour montrer ce qu'il ouvre
            self._avancer_le_dessin(jusqu_a=cible + visible)
            course = max(0, min(self.fin_dessinee, cible + visible) - debut)
            suite = [b for b in suivants if b.y != float("inf")]
            nouveau_total = total + (self.total - debut)
            depart, arrivee = 0, course
        if self.suite_prevue:
            self.after_cancel(self.suite_prevue)
            self.suite_prevue = None
        for bloc in suite:
            toile.addtag_withtag("suite", bloc.tag)
        toile.tag_raise(voile)
        toile.tag_raise("suite")
        # la vue ne saute pas quand la liste raccourcit : elle remonte avec le mouvement
        vise = max(0, min(ici if partants else cible, nouveau_total + self.couvert - visible))
        self.total = max(total, nouveau_total)
        toile.configure(scrollregion=(0, 0, self.large_dessine, max(self.total + self.couvert, visible, 1)))
        toile.decalage, toile.pose = float(depart), 0

        def placer(dy):
            toile.move("suite", 0, dy - toile.pose)
            toile.move("voile", 0, dy - toile.pose)
            toile.pose = dy

        def avancer():
            placer(round(toile.decalage))
            if vise != ici and course:
                part = abs(toile.decalage - depart) / course
                toile.yview_moveto((ici + (vise - ici) * part) / max(self.total + self.couvert, visible, 1))

        def poser():
            self.apres_le_glissement = None
            placer(0)
            toile.delete("voile", "ancien")
            toile.dtag("suite", "suite")
            if not partants:  # ce qui suit est reposé à sa vraie place, sous les nouveaux
                for bloc in suivants:
                    self._effacer(bloc)
                fait = blocs.index(titre) + 1 + len(arrivants) - len(self.a_dessiner)
                self.a_dessiner = blocs[fait:]
            self.total = nouveau_total
            self._avancer_le_dessin(jusqu_a=vise + 2 * visible)
            self._borner(vise)
            self._montrer_la_visee()
            self.suivre_la_souris()

        toile.pose = 0
        if not partants:  # la suite est à son ancienne place : elle est prise comme point de départ
            decale = suivants[0].y - self.px(suivants[0].avant) - debut if suite else 0
            toile.move("suite", 0, -decale)
        else:
            placer(depart)
        self.apres_le_glissement = poser
        if not course:
            poser()
            return
        animer(toile, "decalage", float(arrivee), avancer, NORMAL, poser)

    def finir_de_glisser(self):
        if self.apres_le_glissement:
            arreter(self.toile, "decalage")
            self.apres_le_glissement()

    def _oublier_les_zones(self, bloc):
        for cle in [c for c in self.zones if c.startswith(f"{bloc.tag}:")]:
            del self.zones[cle]

    def _effacer(self, bloc):
        self.toile.delete(bloc.tag)
        self._oublier_les_zones(bloc)

    # ---------------- ce que les blocs dessinent

    def ecrire(self, tag, x, y, texte, lettres, couleur, large, ancre="nw"):
        """Rend le bas du texte, plié à `large`."""
        i = self.toile.create_text(x, y, text=texte, font=lettres, fill=COULEURS[couleur], anchor=ancre, width=max(large, 40), tags=(tag, "bloc"))
        return self.toile.bbox(i)[3]

    def mesurer(self, texte, lettres):
        return _mesure(self.toile, lettres, texte)

    def image(self, tag, x, y, image):
        i = self.toile.create_image(x, y, anchor="nw", tags=(tag, "bloc"))
        self.montrer_image(i, image)
        return i

    def montrer_image(self, dessin, image):
        self.tenues[dessin] = image
        self.toile.itemconfigure(dessin, image=image)

    def large_bouton(self, texte, hauteur):
        return self.mesurer(texte, police(10 if hauteur > 32 else 9, True)) + self.px(hauteur - 6)

    def bouton(self, bloc, nom, x, y, texte, action, fond, principal=False, actif=True, hauteur=30, tourne=False):
        """Rend sa largeur. `tourne` : un rond qui tourne, à droite du texte : ça travaille."""
        place = self.px(22) * tourne
        l, h = self.large_bouton(texte, hauteur) + place, self.px(hauteur)
        r = self.px(RAYON if hauteur > 32 else PETIT)
        plaque = self.toile.create_image(x, y, anchor="nw", tags=(bloc.tag, "bloc"))
        ecrit = self.toile.create_text(x + (l - place) // 2, y + h // 2, text=texte, font=police(10 if hauteur > 32 else 9, True), tags=(bloc.tag, "bloc"))

        def peindre(clair, appui, vise):
            couleur, encre = _teintes(fond, principal, actif)
            if actif:
                couleur = melange(couleur, encre, 0.14 * clair)
            self.montrer_image(plaque, self.images.arrondi(l, h, r, couleur, fond, round(self.px(2) * 0.75 * appui), COULEURS["texte"] if vise else None))
            self.toile.itemconfigure(ecrit, fill=encre)

        if actif:
            self.zone(bloc, nom, (x, y, x + l, y + h), action, peindre)
        else:
            peindre(0, 0, False)
        if tourne:
            self._faire_tourner(self.toile.create_image(x + l - self.px(27), y + h // 2 - self.px(8), anchor="nw", tags=(bloc.tag, "bloc")), _teintes(fond, principal, actif)[0])
        return l

    def _faire_tourner(self, dessin, fond, pas=0):
        if not self.toile.winfo_exists() or not self.toile.type(dessin):  # la carte a été redessinée, ou retirée
            return
        cle = "rond", fond, pas % 12
        if cle not in self.images.gardees:
            cote = -(-self.px(16) // 4) * 4
            plan, m, r = Planche(cote, cote, fond), cote / 2, cote / 2 - self.px(2)
            angles = [pas % 12 / 12 * 2 * math.pi + i / 24 * 1.5 * math.pi for i in range(25)]
            plan.traits([(m + r * math.cos(a), m + r * math.sin(a), m + r * math.cos(b), m + r * math.sin(b), COULEURS["accent"], 1) for a, b in zip(angles, angles[1:])], self.px(2))
            self.images.gardees[cle] = plan.vers()
        self.montrer_image(dessin, self.images.gardees[cle])
        self.toile.after(60, self._faire_tourner, dessin, fond, pas + 1)

    def case(self, bloc, x, y, coche, fond):
        """La case de `bloc` ; cocher() l'anime ensuite."""
        cle = f"part_{bloc.tag}"
        if not en_route(self.toile, cle):
            setattr(self.toile, cle, float(coche))
        bloc.case_posee = self.image(bloc.tag, x, y, "")
        bloc.case_fond = fond
        self._peindre_case(bloc)

    def _peindre_case(self, bloc):
        plan = case_a_cocher(self.px, bloc.case_fond, getattr(self.toile, f"part_{bloc.tag}"), 0.0)
        bloc.case_image = plan.vers()
        self.toile.itemconfigure(bloc.case_posee, image=bloc.case_image)

    def cocher(self, bloc, coche):
        if bloc in self.blocs and hasattr(bloc, "case_posee"):
            animer(self.toile, f"part_{bloc.tag}", float(coche), lambda: self._peindre_case(bloc))

    # ---------------- souris et clavier

    def zone(self, bloc, nom, boite, action, peindre=None):
        cle = f"{bloc.tag}:{nom}"
        self.zones[cle] = boite, action, peindre
        if peindre:
            self._peindre(cle)

    def _peindre(self, cle):
        if cle in self.zones and self.zones[cle][2]:
            self.zones[cle][2](getattr(self.toile, f"clair_{cle}", 0.0), getattr(self.toile, f"appui_{cle}", 0.0), cle == self.vise)

    def _animer(self, cle, nom, cible, duree):
        attribut = f"{nom}_{cle}"
        if not hasattr(self.toile, attribut):
            setattr(self.toile, attribut, 0.0)
        animer(self.toile, attribut, cible, lambda: self._peindre(cle), duree)

    def _sous(self, x, y):
        y = self.toile.canvasy(y)
        trouve = None
        for cle, ((x0, y0, x1, y1), _, _) in self.zones.items():
            if x0 <= x < x1 and y0 <= y < y1:
                trouve = cle  # la dernière posée est au-dessus : le bouton d'une carte, pas la carte
        return trouve

    def _survoler(self, cle):
        if cle == self.sous:
            return
        avant, self.sous = self.sous, cle
        self.toile.configure(cursor="hand2" if cle else "")
        for x, cible in ((avant, 0.0), (cle, 1.0)):
            if x:
                self._animer(x, "clair", cible, VITE)

    def _appuyer(self, e):
        self.focus_set()  # la recherche perd le clavier, et se replie
        self.finir_de_glisser()  # un clic pendant le mouvement vise ce qui sera là
        self.appuye = self._sous(e.x, e.y)
        if self.appuye:
            self._animer(self.appuye, "appui", 1.0, APPUI)

    def _relacher(self, e):
        cle, self.appuye = self.appuye, None
        if not cle:
            return
        self._animer(cle, "appui", 0.0, VITE)
        if cle == self._sous(e.x, e.y) and cle in self.zones:
            self.zones[cle][1]()

    def suivre_la_souris(self):
        """La liste a bougé sous une souris immobile : c'est un autre bouton qu'elle survole."""
        toile = self.toile
        x, y = toile.winfo_pointerx() - toile.winfo_rootx(), toile.winfo_pointery() - toile.winfo_rooty()
        dedans = toile.winfo_viewable() and 0 <= x < toile.winfo_width() and 0 <= y < toile.winfo_height()
        self._survoler(self._sous(x, y) if dedans else None)

    def _viser(self, sens):
        """Tab passe d'un bouton au suivant, de haut en bas ; au bout, il quitte la liste."""
        cles = sorted(self.zones, key=lambda c: (self.zones[c][0][1] + self.zones[c][0][3], self.zones[c][0][0]))
        rang = cles.index(self.vise) + sens if self.vise in cles else (0 if sens > 0 else len(cles) - 1)
        if not 0 <= rang < len(cles):
            self._designer(None)
            return None
        self._designer(cles[rang])
        (_, y0, _, y1), _, _ = self.zones[cles[rang]]
        haut, visible = self.toile.canvasy(0), self.toile.winfo_height() - self.couvert
        if y0 < haut or y1 > haut + visible:
            self.mener(y0 - visible // 3)
        return "break"

    def _designer(self, cle):
        avant, self.vise = self.vise, cle
        self._peindre(avant)
        self._montrer_la_visee()

    def _montrer_la_visee(self):
        """Un bouton dessine son anneau ; une ligne ou un titre reçoit un contour."""
        self.toile.delete("visee")
        if self.vise not in self.zones:
            return
        boite, _, peindre = self.zones[self.vise]
        if peindre:
            self._peindre(self.vise)
        else:
            self.toile.create_rectangle(*boite, outline=COULEURS["accent"], width=self.px(1), tags="visee")

    # ---------------- défilement

    def hauteur_totale(self):
        return self.total + self.couvert

    def _elargir(self, e):
        if e.width != self.large_dessine:
            self.redessiner()
        else:
            self._borner(self.toile.canvasy(0))


# ------------------------------------------------------------ les rangées de puces


class Puces(tk.Canvas):
    """Des puces à la suite, sur autant de rangées qu'il en faut : celle qui s'en va sort, les autres glissent à leur place.

    `montrer([(clé, texte, allumée)])` ; `agir(clé)` au clic. `droite` : elles se calent à droite, et entrent par là.
    `debut` : la place prise à gauche par une autre pièce, qui peut changer en route.
    """

    ECART = 8
    GLISSE_S = 0.4
    fixe = False  # True : sa hauteur est décidée par la page, pas par ce qu'elle montre

    def __init__(self, parent, px, agir, droite=False, hauteur=30, fond=None):
        super().__init__(parent, bg=fond or COULEURS["fond"], width=1, height=px(hauteur), highlightthickness=0, takefocus=True)
        self.px, self.agir, self.droite, self.h = px, agir, droite, hauteur
        self.debut = self.debut_prevu = self.large_vue = 0
        self.haut_vu = float(px(hauteur))
        self.puces, self.voulus = {}, []  # {clé: [rang, texte, largeur, allumée, rangée, image]} ; ce qu'on veut voir
        self.sous = self.vise = None
        self.images = _Images()
        for touche, sens in (("<Left>", -1), ("<Right>", 1)):
            self.bind(touche, lambda _, sens=sens: self._viser(sens))
        for touche in ("<Return>", "<space>"):
            self.bind(touche, lambda _: self._agir(self.vise))
        for evenement in ("<FocusIn>", "<FocusOut>"):
            self.bind(evenement, lambda _: self.after_idle(self.repeindre))
        self.bind("<Configure>", self._elargir)

    @property
    def glisse(self):
        return 400 if self.droite else "gauche"  # voir mouvement.plier()

    def _police(self):
        return police(9, True)

    def _large(self, texte):
        return _mesure(self, self._police(), texte) + self.px(24)

    def hauteur(self, textes, large):
        """Ce qu'il faut pour ces puces-là, sur cette largeur."""
        x, rangees = 0, 1
        for texte in textes:
            l = self._large(texte)
            if x and x + l > large > 1:
                x, rangees = 0, rangees + 1
            x += l + self.px(self.ECART)
        return rangees * self.px(self.h + self.ECART) - self.px(self.ECART)

    def reserver(self, debut):
        """Une autre largeur pour la pièce de gauche : les rangées sont prévues pour elle."""
        if debut != self.debut_prevu:
            self.debut_prevu = debut
            self._ranger()

    def avancer(self, debut):
        """La pièce de gauche en est là."""
        self.debut = debut
        for cle in self.puces:
            self._placer(cle)

    def montrer(self, voulus):
        if voulus == self.voulus:
            return
        premier, self.voulus = not self.voulus, list(voulus)
        restent = {cle for cle, _, _ in voulus}
        if self.vise not in restent:
            self.vise = None
        vues = {cle for cle, p in self.puces.items() if self.itemcget(f"t{p[0]}", "state") != "hidden"}
        dernier = max((getattr(self, f"x{self.puces[c][0]}") for c in vues & restent), default=None)  # où commence la dernière qui reste
        for cle in vues - restent:
            rang = self.puces[cle][0]
            x = getattr(self, f"x{rang}")
            animer(self, f"x{rang}", self._dehors(x, dernier), lambda cle=cle: self._placer(cle), self.GLISSE_S, lambda cle=cle, rang=rang: cle in {c for c, _, _ in self.voulus} or self.itemconfigure(f"p{rang}", state="hidden"))
        self._ranger(saut=premier)

    def _dehors(self, x, dernier):
        """Juste hors de la toile, du côté où elle ne croise personne. Celles qui partent ensemble gardent leurs écarts."""
        large = max(self.winfo_width(), 1) + self.px(40)
        return float(x + large if self.droite and (dernier is None or x > dernier) else x - large)

    def _elargir(self, e):
        if e.width != self.large_vue:  # la fenêtre change : elles suivent sans traîner
            self.large_vue = e.width
            self._ranger(saut=True)

    def _ranger(self, saut=False):
        large, rangees, x = self.winfo_width(), [[]], 0
        for cle, texte, allumee in self.voulus:
            p = self.puces.get(cle)
            if not p:
                rang = len(self.puces)
                self.create_image(0, 0, anchor="nw", tags=(f"p{rang}", f"i{rang}"))
                self.create_text(0, 0, font=self._police(), tags=(f"p{rang}", f"t{rang}"))
                self.tag_bind(f"p{rang}", "<Button-1>", lambda _, cle=cle: self._agir(cle))
                self.tag_bind(f"p{rang}", "<Enter>", lambda _, cle=cle: self._survoler(cle))
                self.tag_bind(f"p{rang}", "<Leave>", lambda _: self._survoler(None))
                p = self.puces[cle] = [rang, None, 0, False, 0, None]
                self.itemconfigure(f"p{rang}", state="hidden")
            if (p[1], p[3]) != (texte, allumee):
                p[1], p[3], p[2] = texte, allumee, self._large(texte)
                self.itemconfigure(f"t{p[0]}", text=texte)
                self._dessiner(cle)
            if x and x + p[2] > large - self.debut_prevu > 1:
                x = 0
                rangees.append([])
            rangees[-1].append((cle, x))
            x += p[2] + self.px(self.ECART)
        dernier = None  # où finira la dernière de celles qu'on voit déjà
        for rangee in rangees:
            recul = large - (rangee[-1][1] + self.puces[rangee[-1][0]][2]) if self.droite and rangee and large > 1 else 0
            for cle, x in rangee:
                if self.itemcget(f"t{self.puces[cle][0]}", "state") != "hidden":
                    dernier = max(x + recul, dernier if dernier is not None else x + recul)
        for y, rangee in enumerate(rangees):
            recul = large - (rangee[-1][1] + self.puces[rangee[-1][0]][2]) if self.droite and rangee and large > 1 else 0
            for cle, x in rangee:
                p = self.puces[cle]
                rang, avant = p[0], p[4]
                p[4] = y
                if self.itemcget(f"t{rang}", "state") == "hidden":
                    setattr(self, f"x{rang}", self._dehors(x + recul, dernier))
                    self.itemconfigure(f"p{rang}", state="normal")
                elif y != avant:  # changée de rangée : elle entre par le bord, sans traverser les autres
                    arreter(self, f"x{rang}")
                    setattr(self, f"x{rang}", float(x + recul + (large if y < avant else -large)))
                if saut:
                    arreter(self, f"x{rang}")
                    setattr(self, f"x{rang}", float(x + recul))
                self._placer(cle)
                animer(self, f"x{rang}", float(x + recul), lambda cle=cle: self._placer(cle), self.GLISSE_S)
        if self.voulus and not self.fixe:  # une rangée de plus ou de moins : la liste d'en dessous descend en douceur
            haut = float(len(rangees) * self.px(self.h + self.ECART) - self.px(self.ECART))
            if saut:
                arreter(self, "haut_vu")
                self.haut_vu = haut
                self.configure(height=round(haut))
            else:
                animer(self, "haut_vu", haut, lambda: self.configure(height=round(self.haut_vu)), NORMAL)

    def _placer(self, cle):
        rang, _, large, _, y, _ = self.puces[cle]
        if not hasattr(self, f"x{rang}"):
            return
        x, y = round(self.debut + getattr(self, f"x{rang}")), y * self.px(self.h + self.ECART)
        self.coords(f"i{rang}", x, y)
        self.coords(f"t{rang}", x + large // 2, y + self.px(self.h) // 2)

    def _dessiner(self, cle):
        p, c, h = self.puces[cle], COULEURS, self.px(self.h)
        eclaire = cle == self.sous
        fond, encre = (c["accent"], c["sur_accent"]) if p[3] else (c["survol"], c["texte"])
        if eclaire:
            fond = melange(fond, encre, 0.14)
        anneau = c["texte"] if cle == self.vise and self.focus_get() is self else None
        p[5] = self.images.arrondi(p[2], h, self.px(PETIT), fond, self["bg"], anneau=anneau)
        self.itemconfigure(f"i{p[0]}", image=p[5])
        self.itemconfigure(f"t{p[0]}", fill=encre)

    def repeindre(self):
        for cle in self.puces:
            self._dessiner(cle)

    def _survoler(self, cle):
        avant, self.sous = self.sous, cle
        self.configure(cursor="hand2" if cle else "")
        for x in (avant, cle):
            if x in self.puces:
                self._dessiner(x)

    def _agir(self, cle):
        if any(c == cle for c, _, _ in self.voulus):  # pas une puce en train de sortir
            self.agir(cle)

    def _viser(self, sens):
        cles = [cle for cle, _, _ in self.voulus]
        if cles:
            self.vise = cles[(cles.index(self.vise) + sens) % len(cles) if self.vise in cles else 0]
            self.repeindre()
