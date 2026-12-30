"""Le dessin des écrans de Paramètres : chacun à sa place et à sa taille, et une petite Vigie qui glisse sur celui où la fenêtre s'ouvrira.

Et « Identifier » : sur chaque vrai écran, Vigie surgit et annonce son numéro.
"""

import math
import ctypes
import ctypes.wintypes
import types
import tkinter as tk

import moniteurs
import ouverture
import mouvement
from dessin import COULEURS, Infobulle, police
from lisse import Planche
from mascotte import Marque, Mascotte, Visage, ressort
from mouvement import NORMAL, VITE, animer
from mouvement import entre as melange

HAUT, MARGE, ECART = 180, 10, 3  # du dessin ; autour ; entre deux écrans
IDENTIFIER_MS, TOUR_MS = 1800, 220  # à l'écran ; d'un écran au suivant
CARTE = 250, 270  # d'une annonce


class PlanEcrans(tk.Canvas):
    """Un clic sur un écran le choisit ; au clavier : les flèches."""

    def __init__(self, parent, px, action):
        super().__init__(parent, width=1, height=px(HAUT), bg=parent["bg"], highlightthickness=0, takefocus=True)
        self.px, self.action = px, action
        self.ecrans, self.cible, self.avec_souris = [], 0, False
        self.cases, self.dessus, self.lueur, self.glisse, self.venue = [], None, 0.0, 1.0, 1.0
        self.de = None  # la petite fenêtre part de là : (x, y, large, haut)
        self.photos, self.au_clic = {}, False  # pris d'un clic : pas besoin du cadre qui montre où est le clavier
        self.create_image(0, 0, anchor="nw", tags="ecrans")
        self.create_image(0, 0, anchor="nw", tags="fenetre")
        self.bind("<Configure>", lambda _: self.repeindre())
        self.bind("<Motion>", lambda e: self._survoler(self._sous(e.x, e.y)))
        self.bind("<Leave>", lambda _: self._survoler(None))
        self.bind("<Button-1>", self._cliquer)
        for touche, pas in (("<Left>", -1), ("<Up>", -1), ("<Right>", 1), ("<Down>", 1)):
            self.bind(touche, lambda _, pas=pas: self._pousser(pas))
        self.bind("<FocusIn>", lambda _: self.after_idle(self.repeindre))
        self.bind("<FocusOut>", lambda _: (setattr(self, "au_clic", False), self.after_idle(self.repeindre)))

    # ---- ce qu'il montre

    def montrer_ecrans(self, ecrans, cible, avec_souris=False):
        """`cible` : l'écran où la fenêtre s'ouvrira. La petite fenêtre y glisse s'il change."""
        nom = cible.nom
        rang = next((i for i, m in enumerate(ecrans) if m.nom == nom), 0)
        if ecrans != self.ecrans:  # branché, débranché, déplacé
            self.ecrans, self.cible, self.avec_souris = ecrans, rang, avec_souris
            self.dessus, self.glisse, self.de = None, 1.0, None
            self.repeindre()
        elif rang != self.cible:
            self.de = self._fenetre()
            self.cible, self.avec_souris = rang, avec_souris
            mouvement.arreter(self, "glisse")
            self.glisse = 0.0
            self.repeindre()  # les écrans, une seule fois : seule la petite fenêtre bouge ensuite
            animer(self, "glisse", 1.0, self._peindre_fenetre, NORMAL)
        elif avec_souris != self.avec_souris:
            self.avec_souris = avec_souris
            self._peindre_fenetre()

    def arriver(self):
        """Les écrans se posent l'un après l'autre."""
        mouvement.arreter(self, "venue")
        self.venue = 0.0
        animer(self, "venue", 1.0, self.repeindre, 0.6, allure=lambda t: t)

    # ---- la géométrie

    def _placer(self):
        """Où dessiner chaque écran : à l'échelle, l'ensemble au milieu."""
        l, h, m = self.winfo_width(), self.winfo_height(), self.px(MARGE)
        gauche, haut = (min(e.zone[i] for e in self.ecrans) for i in (0, 1))
        droite, bas = (max(e.zone[i] for e in self.ecrans) for i in (2, 3))
        echelle = min((l - 2 * m) / (droite - gauche), (h - 2 * m) / (bas - haut))
        x0, y0 = (l - (droite - gauche) * echelle) / 2, (h - (bas - haut) * echelle) / 2
        ecart = self.px(ECART)
        self.cases = []
        for e in self.ecrans:
            a, b, c, d = e.zone
            self.cases.append((x0 + (a - gauche) * echelle + ecart, y0 + (b - haut) * echelle + ecart, (c - a) * echelle - 2 * ecart, (d - b) * echelle - 2 * ecart))

    def _progres(self, rang):
        """Où en est l'arrivée de cet écran, de 0 à 1."""
        return mouvement.adoucir(min(1.0, max(0.0, self.venue * 1.6 - rang * 0.6 / max(1, len(self.ecrans) - 1))))

    def _case(self, rang):
        x, y, l, h = self.cases[rang]
        p = self._progres(rang)
        k = 0.85 + 0.15 * p
        return x + l * (1 - k) / 2, y + h * (1 - k) / 2 + self.px(14) * (1 - p), l * k, h * k

    def _fenetre_au_but(self):
        x, y, l, h = self._case(self.cible)
        dessus, dessous = self.px(24), self.px(18)  # le numéro, puis la barre des tâches
        libre = max(self.px(16), h - dessus - dessous)
        fl = min(l * 0.55, self.px(130), libre * 1.45)
        fh = fl / 1.45
        return x + (l - fl) / 2, y + dessus + (libre - fh) / 2, fl, fh

    def _fenetre(self):
        """La petite fenêtre, où elle est en ce moment : en route, elle fait un petit saut."""
        but = self._fenetre_au_but()
        if self.de is None or self.glisse >= 1:
            return but
        x, y, l, h = melange(self.de, but, self.glisse)
        saut = math.sin(math.pi * self.glisse)
        return x - l * 0.04 * saut, y - self.px(22) * saut - h * 0.04 * saut, l * (1 + 0.08 * saut), h * (1 + 0.08 * saut)

    # ---- dessin

    def _couleur_ecran(self, rang):
        c = COULEURS
        fond = melange(c["carte"], c["texte"], 0.04 + 0.05 * (self.lueur if rang == self.dessus else 0))
        return melange(fond, c["accent"], 0.16) if rang == self.cible else fond

    def repeindre(self):
        if not self.ecrans or self.winfo_width() < self.px(100):
            return
        self._placer()
        self._peindre_ecrans()
        self._peindre_fenetre()

    def _peindre_ecrans(self):
        if not self.cases:
            return
        px, c, fond = self.px, COULEURS, self["bg"]
        plan = Planche(self.winfo_width() // 4 * 4, self.winfo_height(), fond)
        self.delete("texte")
        for i, m in enumerate(self.ecrans):
            p = self._progres(i)
            if not p:
                continue
            x, y, l, h = self._case(i)
            choisi = float(i == self.cible)
            survole = self.lueur if i == self.dessus else 0.0
            y -= px(3) * survole
            teinte = self._couleur_ecran(i)
            if not any(autre[1] > y + h - 1 and autre[0] < x + l and autre[0] + autre[2] > x for autre in self.cases):  # un pied, si rien n'est dessous
                plan.rectangle(x + l / 2 - px(6), y + h - px(1), px(12), px(9), px(2), melange(fond, c["texte"], 0.2 * p))
                plan.rectangle(x + l / 2 - px(22), y + h + px(7), px(44), px(4), px(2), melange(fond, c["texte"], 0.2 * p))
            bord = melange(melange(fond, c["texte"], 0.3 + 0.2 * survole), c["accent"], choisi)
            e = px(2) + px(1.5) * choisi
            plan.rectangle(x, y, l, h, px(10), melange(fond, bord, p))
            plan.rectangle(x + e, y + e, l - 2 * e, h - 2 * e, px(10) - e / 2, melange(fond, teinte, p))
            a, b, d, f = m.zone
            bande = max(px(5), (f - m.libre[3]) / (f - b) * h)  # la barre des tâches, à sa place
            plan.rectangle(x + e + px(3), y + h - e - bande - px(2), l - 2 * e - px(6), bande, px(3), melange(fond, melange(teinte, c["texte"], 0.18), p))
            if p < 0.85:
                continue
            encre = c["texte"] if choisi > 0.5 else c["lu"]
            self.create_text(x + px(9), y + px(5), text=str(i + 1), font=police(12, True), fill=encre, anchor="nw", tags="texte")
            if m.principal and l > px(110):
                self.create_text(x + l - px(9), y + px(9), text="Principal", font=police(8, True), fill=c["accent"], anchor="ne", tags="texte")
        if self.focus_get() is self and not self.au_clic:
            plan.contour(px(1), px(1), plan.largeur - px(2), plan.hauteur - px(2), px(12), c["accent"], px(2))
        self.photos["ecrans"] = plan.vers(self.photos.get("ecrans"))
        self.itemconfigure("ecrans", image=self.photos["ecrans"])
        self.tag_raise("fenetre")

    def _peindre_fenetre(self):
        """La petite Vigie seule : elle bouge sans que les écrans soient redessinés."""
        if not self.cases:
            return
        px, c = self.px, COULEURS
        if self._progres(self.cible) < 1:
            self.itemconfigure("fenetre", state="hidden")
            return
        self.itemconfigure("fenetre", state="normal")
        x, y, l, h = self._fenetre()
        dehors = self._couleur_ecran(self.cible)
        ombre = px(3)
        large, haut = int(l) // 4 * 4 + 8, int(h) + ombre + 2
        plan = Planche(large, haut, dehors)
        fl, fh, r = large - 8, int(h), px(6)
        plan.rectangle(ombre, ombre, fl, fh, r, melange(dehors, "#000000", 0.18))
        plan.rectangle(0, 0, fl, fh, r, c["accent"])
        e = px(1.5)
        plan.rectangle(e, e, fl - 2 * e, fh - 2 * e, r - e, c["menu"])
        menu = fl * 0.24
        plan.rectangle(menu, px(5), fl - menu - px(5), fh - px(10), px(4), c["fond"])
        plan.rectangle(px(5), px(8), menu - px(10), px(3), px(1), c["accent"])
        for k in (1, 2):
            plan.rectangle(px(5), px(8) + k * px(7), menu - px(10), px(3), px(1), c["trait"])
        dx, dy, v = menu + (fl - menu) / 2, fh / 2, min(px(14), fh * 0.3)  # son V
        plan.courbe([(dx - v / 2, dy - v / 2), (dx, dy + v / 2), (dx + v / 2, dy - v / 2)], c["accent"], px(3))
        if self.avec_souris:  # la souris qui l'emmène
            sx, sy, s = fl - px(16), fh - px(19), px(1.5)
            fleche = [(sx, sy), (sx, sy + 10 * s), (sx + 3 * s, sy + 7 * s), (sx + 7 * s, sy + 7 * s), (sx, sy)]
            plan.courbe(fleche, c["texte"], px(2), c["carte"], sy + 7 * s)
        self.photos["fenetre"] = plan.vers(self.photos.get("fenetre"))
        self.itemconfigure("fenetre", image=self.photos["fenetre"])
        self.coords("fenetre", round(x), round(y))
        self.tag_raise("fenetre")

    def liberer(self):
        self.delete("texte")
        self.itemconfigure("ecrans", image="")
        self.itemconfigure("fenetre", image="")
        self.photos = {}

    # ---- la souris et le clavier

    def _sous(self, x, y):
        for i, (a, b, l, h) in enumerate(self.cases):
            if a <= x < a + l and b <= y < b + h:
                return i
        return None

    def _survoler(self, rang):
        self.configure(cursor="hand2" if rang is not None else "")
        if rang == self.dessus:
            return
        if rang is None:  # il redescend, puis on l'oublie
            animer(self, "lueur", 0.0, self._peindre_ecrans, VITE)
            if not mouvement.en_route(self, "lueur"):
                self.dessus = None
                self._peindre_ecrans()
            return
        mouvement.arreter(self, "lueur")
        self.dessus, self.lueur = rang, 0.0
        self._peindre_ecrans()
        animer(self, "lueur", 1.0, self._peindre_ecrans, NORMAL)

    def _cliquer(self, evenement):
        rang = self._sous(evenement.x, evenement.y)
        self.au_clic = True
        self.focus_set()
        if rang is not None:
            self.action(self.ecrans[rang].nom)

    def _pousser(self, pas):
        self.au_clic = False
        if self.ecrans:
            self.action(self.ecrans[max(0, min(len(self.ecrans) - 1, self.cible + pas))].nom)


class BoutonsEcrans(tk.Canvas):
    """En haut de la fenêtre : un petit écran par écran branché. Un clic y envoie Vigie ; celui où elle est déjà est allumé."""

    LARGE, HAUT = 26, 24  # d'un bouton

    def __init__(self, parent, px, action):
        super().__init__(parent, bg=parent["bg"], width=1, height=px(self.HAUT), highlightthickness=0, cursor="hand2", takefocus=True)
        self.px, self.action, self.infobulle = px, action, Infobulle(self)
        self.ecrans, self.actuel, self.dessus, self.photo = [], None, None, None
        self.create_image(0, 0, anchor="nw", tags="plan")
        self.bind("<Motion>", lambda e: self._survoler(self._sous(e.x, e.y)))
        self.bind("<Leave>", lambda _: self._survoler(None))
        self.bind("<Button-1>", lambda e: self._choisir(self._sous(e.x, e.y)))
        for touche, pas in (("<Left>", -1), ("<Up>", -1), ("<Right>", 1), ("<Down>", 1)):
            self.bind(touche, lambda _, pas=pas: self._survoler(((self.dessus if self.dessus is not None else self.actuel or 0) + pas) % len(self.ecrans)))
        for touche in ("<Return>", "<space>"):
            self.bind(touche, lambda _: self._choisir(self.dessus))
        self.bind("<FocusOut>", lambda _: self._survoler(None))
        self.bind("<Unmap>", lambda _: self.infobulle.cacher())

    def montrer(self, ecrans, actuel):
        if (ecrans, actuel) != (self.ecrans, self.actuel):
            self.ecrans, self.actuel = ecrans, actuel
            self._ranger()

    def _case(self, i):
        return self.px(i * (self.LARGE + 2)), 0

    def _sous(self, x, y):
        for i in range(len(self.ecrans)):
            gauche, haut = self._case(i)
            if gauche <= x < gauche + self.px(self.LARGE) and haut <= y < haut + self.px(self.HAUT):
                return i
        return None

    def _ranger(self):
        n = max(1, len(self.ecrans))
        self.configure(width=self.px(n * (self.LARGE + 2)))
        self._peindre()

    def _peindre(self):
        px, c, fond = self.px, COULEURS, self["bg"]
        self.delete("numero")
        if not self.ecrans:
            return
        plan = Planche(int(self["width"]) // 4 * 4 + 4, int(self["height"]) // 4 * 4 + 4, fond)
        for i, m in enumerate(self.ecrans):
            x, y = self._case(i)
            large, haut = px(self.LARGE), px(self.HAUT)
            if i == self.dessus:
                plan.rectangle(x, y, large, haut, px(6), c["survol"])
            a, b, d, f = m.zone
            l, h = (px(10), px(16)) if f - b > d - a else (px(18), px(12))  # debout ou couché, comme le vrai
            gauche, sommet = x + (large - l) // 2, y + (haut - h - px(2)) // 2  # au pixel près, sinon les côtés bavent
            ici = i == self.actuel
            plan.rectangle(gauche, sommet, l, h, px(3), c["accent"] if ici else c["doux"])
            if not ici:
                plan.rectangle(gauche + px(1), sommet + px(1), l - px(2), h - px(2), px(2), c["survol"] if i == self.dessus else fond)
            plan.rectangle(gauche + l // 2 - px(4), sommet + h + px(1), px(8), px(2), px(1), c["accent"] if ici else c["doux"])  # le pied
            self.create_text(gauche + l // 2, sommet + h // 2 - px(1), text=str(i + 1), font=police(7, True), fill=c["sur_accent"] if ici else c["texte"], tags="numero")
        self.photo = plan.vers(self.photo)
        self.itemconfigure("plan", image=self.photo)

    def _survoler(self, i):
        if i == self.dessus:
            return
        self.dessus = i
        self._peindre()
        if i is None:
            self.infobulle.cacher()
            return
        x, y = self._case(i)
        ou = moniteurs.situation(self.ecrans[i], self.ecrans)
        texte = f"Vigie est sur l'écran {i + 1} ({ou})" if i == self.actuel else f"Envoyer Vigie sur l'écran {i + 1} ({ou})"
        self.infobulle.montrer(texte, self.winfo_rootx() + x - self.px(200), self.winfo_rooty() + self.px(self.HAUT + 16))  # dessous, sans déborder à droite

    def _choisir(self, i):
        if i is not None and i != self.actuel:
            self.infobulle.cacher()
            self.action(self.ecrans[i])


class Annonceur(Visage, Mascotte):
    """Vigie qui parle : ses yeux et sa bouche, sans rien sous la souris."""

    def _peindre(self):
        if self.lu:
            self._prononcer(self.phrase)
        self._tracer()
        self.configure(image=self._en_photo())


class Annonce(tk.Toplevel):
    """Sur un écran : Vigie surgit, sa bulle aussi, elle dit le numéro, fait un clin d'œil et s'en va."""

    def __init__(self, racine, px, numero, legende, x, y, attente):
        c = COULEURS
        super().__init__(racine, bg=c["accent"])
        self.px, self.numero = px, numero
        self.overrideredirect(True)
        self.attributes("-topmost", True, "-alpha", 0.0)
        large, haut = (px(v) for v in CARTE)
        self.geometry(f"{large}x{haut}+{x}+{y}")
        self.toile = tk.Canvas(self, bg=c["carte"], highlightthickness=0)
        self.toile.pack(fill="both", expand=True, padx=px(3), pady=px(3))
        self.milieu = large // 2 - px(3)
        self.toile.create_image(self.milieu, 0, anchor="n", tags="bulle")
        self.toile.create_text(self.milieu, px(64), tags="numero", fill=c["sur_accent"])
        self.toile.create_text(self.milieu, haut - px(24), text=legende, font=police(10), fill=c["doux"])
        self.mascotte = Annonceur(self.toile, px, px(84))
        self.mascotte.px, self.mascotte.phrase = px, f"Écran {numero} !"
        self.toile.create_window(self.milieu, px(188), window=self.mascotte, tags="mascotte")
        for piece in (self.toile, self.mascotte):
            piece.bind("<Button-1>", lambda _: self.partir())
        self.opacite = self.surgit = self.bulle = 0.0
        self.photo = None
        self._bouger()
        self.apres = [self.after(attente, self.entrer)]

    def entrer(self):
        animer(self, "opacite", 1.0, self._voiler, VITE)
        animer(self, "surgit", 1.0, self._bouger, 0.32, allure=ressort)
        self.apres += [self.after(110, self.parler), self.after(850, self.mascotte._clin), self.after(IDENTIFIER_MS, self.partir)]
        self._voiler()

    def parler(self):
        visage = self.mascotte
        animer(self, "bulle", 1.0, self._bouger, 0.28, allure=ressort)
        animer(visage, "levres", 1.0, visage._peindre, 0.08)
        animer(visage, "lu", 1.0, visage._peindre, len(visage.phrase) / visage.LETTRES_S, self._se_taire, lambda t: t)

    def _se_taire(self):
        visage = self.mascotte
        animer(visage, "levres", 0.0, visage._peindre, VITE)
        visage._joie()

    def partir(self):
        if self.winfo_exists():
            animer(self, "surgit", 0.0, self._bouger, NORMAL)
            animer(self, "opacite", 0.0, self._voiler, NORMAL, self.destroy)

    def _voiler(self):
        self.attributes("-alpha", self.opacite)

    def _bouger(self):
        """Vigie monte du bas, et la bulle grandit depuis sa pointe, au-dessus d'elle."""
        px, c, k = self.px, COULEURS, max(0.0, self.bulle)
        self.toile.coords("mascotte", self.milieu, px(188) + round(px(70) * (1 - self.surgit)))
        self.toile.itemconfigure("numero", state="normal" if k > 0.2 else "hidden")
        if k <= 0.2:
            self.toile.itemconfigure("bulle", image="")
            return
        plan = Planche(px(200), px(136), c["carte"])
        l, h, bout = px(150) * k, px(92) * k, px(130)
        x, y = px(100) - l / 2, bout - px(16) * k - h
        plan.rectangle(x, y, l, h, px(24) * k, c["accent"])
        plan.courbe([(px(100) - px(12) * k, y + h - 1), (px(100), bout), (px(100) + px(12) * k, y + h - 1)], c["accent"], px(1), c["accent"], y + h - px(2))
        self.photo = plan.vers(self.photo)
        self.toile.itemconfigure("bulle", image=self.photo)
        self.toile.coords("numero", self.milieu, round(y + h / 2))
        self.toile.itemconfigure("numero", text=str(self.numero), font=police(max(1, round(46 * k)), True))

    def destroy(self):
        for x in self.apres:
            self.after_cancel(x)
        super().destroy()


def identifier(racine, px, ecrans):
    """Vigie au milieu de chaque écran, l'un après l'autre ; un clic la congédie."""
    for ancien in getattr(racine, "numeros", ()):
        if ancien.winfo_exists():
            ancien.destroy()
    racine.numeros = []
    for i, m in enumerate(ecrans):
        x, y = moniteurs.centre(m.libre, tuple(px(v) for v in CARTE))
        racine.numeros.append(Annonce(racine, px, i + 1, "principal" if m.principal else moniteurs.situation(m, ecrans), x, y, i * TOUR_MS))


class Pousseur:
    """L'icône du menu se lève, tourne sur elle-même en devenant Vigie, va au milieu du bord, pousse la fenêtre jusqu'à sa place en suant, puis redevient l'icône. Il est dessiné dans une fenêtre à lui, par-dessus tout."""

    DUREE = 3.0  # secondes, dont SORTIE pour se transformer à l'aller et autant au retour
    SORTIE = 0.32
    EAU = 0x8FD6FF

    def __init__(self, app, depart, arrivee, taille):
        """`depart`, `arrivee` : le coin de la fenêtre ; `taille` : (largeur, hauteur)."""
        self.app, self.depart, self.arrivee, self.taille = app, depart, arrivee, taille
        dx, dy = arrivee[0] - depart[0], arrivee[1] - depart[1]
        self.sens = (1 if dx >= 0 else -1, 0) if abs(dx) >= abs(dy) else (0, 1 if dy >= 0 else -1)
        self.zoom = app.px(96) / 240  # pixels pour une unité du logo
        cote = round(480 * self.zoom) // 4 * 4
        self.dessin = ouverture.Dessin(cote)
        self.fenetre = ouverture._u.CreateWindowExW(0x80000 | 0x8000000 | 0x80 | 0x20 | 0x8, "Static", "", 0x80000000, 0, 0, 0, 0, None, None, None, None)
        self.montre = False
        # D'où il part : le milieu de l'icône du menu, comptée depuis le coin de la fenêtre.
        marque, coin = app.marque, ctypes.wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(ctypes.wintypes.HWND(ctypes.windll.user32.GetParent(app.winfo_id())), ctypes.byref(coin))
        self.icone = (marque.winfo_rootx() + marque.winfo_width() / 2 - coin.left, marque.winfo_rooty() + marque.winfo_height() / 2 - coin.top)
        self.petit = marque.logo.width() / 256  # ses pixels pour une unité, au repos

    def avancer(self, p):
        """`p` : de 0 à 1 sur toute la durée. Place la fenêtre, puis Vigie contre elle."""
        sorti = max(0.0, min(1.0, p / self.SORTIE, (1 - p) / self.SORTIE))  # 0 : l'icône ; 1 : Vigie au travail
        trajet = mouvement.regulier(min(1.0, max(0.0, (p - self.SORTIE) / (1 - 2 * self.SORTIE))))
        x, y = mouvement.entre(list(self.depart), list(self.arrivee), trajet)
        hwnd = ctypes.wintypes.HWND(ctypes.windll.user32.GetParent(self.app.winfo_id()))
        ctypes.windll.user32.SetWindowPos(hwnd, None, round(x), round(y), 0, 0, 0x15)  # la position seule : rien n'est redessiné
        if not self.fenetre:
            return
        lever = mouvement.adoucir(min(1.0, sorti / 0.25))  # d'abord il quitte sa ligne
        tour = mouvement.regulier(min(1.0, max(0.0, (sorti - 0.2) / 0.5)))  # puis il tourne et grandit
        aller = mouvement.regulier(max(0.0, (sorti - 0.65) / 0.35))  # puis il va se placer
        zoom = melange(self.petit * (1 + 0.5 * lever), self.zoom, tour)
        self._dessiner(p, tour, aller, zoom)
        (sx, sy), (l, h), cote = self.sens, self.taille, self.dessin.cote
        # le milieu du bord qu'il pousse
        bx = x + (0 if sx > 0 else l if sx < 0 else l / 2)
        by = y + (0 if sy > 0 else h if sy < 0 else h / 2)
        cx, cy = mouvement.entre([x + self.icone[0], y + self.icone[1] - self.app.px(48) * lever], [bx - sx * 168 * self.zoom, by - sy * 168 * self.zoom], aller)
        ou = ctypes.wintypes.POINT(round(cx - cote / 2), round(cy - cote / 2))
        grand, source = ctypes.wintypes.SIZE(cote, cote), ctypes.wintypes.POINT(0, 0)
        mode = ctypes.wintypes.DWORD(255 << 16 | 1 << 24)
        ouverture._u.UpdateLayeredWindow(self.fenetre, None, ctypes.byref(ou), ctypes.byref(grand), self.dessin.image.dc, ctypes.byref(source), 0, ctypes.byref(mode), 2)
        if not self.montre:
            ouverture._u.ShowWindow(self.fenetre, 8)  # sans prendre le clavier
            self.montre = True
            self.app.marque.itemconfigure("logo", state="hidden")  # c'est lui, maintenant

    def _dessiner(self, p, tour, aller, zoom):
        g, o, (sx, sy) = ouverture._g, self.dessin, self.sens
        pousse = self.SORTIE <= p < 1 - self.SORTIE
        temps = p * self.DUREE
        ahan = abs(math.sin(temps * 13)) if pousse else 0.0  # à-coups de l'effort
        g.GdipGraphicsClear(o._graphe, 0)
        g.GdipResetWorldTransform(o._graphe)
        g.GdipTranslateWorldTransform(o._graphe, o.cote / 2, o.cote / 2, 0)
        g.GdipRotateWorldTransform(o._graphe, ctypes.c_float(360 * tour), 0)
        g.GdipScaleWorldTransform(o._graphe, zoom, zoom, 0)
        g.GdipTranslateWorldTransform(o._graphe, -128, -128, 0)

        def point(vers, travers):
            """`vers` : dans le sens de la poussée ; `travers` : à côté. Depuis le milieu du logo."""
            return 128 + sx * vers - sy * travers, 128 + sy * vers + sx * travers

        def forme(points):
            plat = [v for q in points for v in q]
            return (ouverture._F * len(plat))(*plat)

        def membre(a, b, gros):
            """Un trait aux bouts ronds."""
            angle = math.atan2(b[1] - a[1], b[0] - a[0])
            bout = lambda c, depuis: [(c[0] + gros * math.cos(angle + depuis + k * math.pi / 8), c[1] + gros * math.sin(angle + depuis + k * math.pi / 8)) for k in range(9)]
            o._uni(forme(bout(b, -math.pi / 2) + bout(a, math.pi / 2)), ouverture.BLEUS[-1][1], 1.0)

        penche = 14 * ahan
        pousses = aller  # bras et jambes sortent en chemin
        if sx and pousses:  # sur ses jambes, qui patinent
            for i, cote in enumerate((-55, 40)):
                pas = 30 * math.sin(temps * 15 + i * math.pi) if pousse else 0.0
                membre((128 + cote * sx, 215), (128 + (cote + (pas - 35) * pousses) * sx, 215 + 75 * pousses), 15 * pousses)
        for travers in (-48, 48) if pousses else ():  # les bras, jusqu'au bord
            main = 80 + (70 + 6 * ahan) * pousses
            membre(point(80, travers), point(main, travers * 1.15), 17 * pousses)
            membre(point(main + 2, travers * 1.15 - 18 * pousses), point(main + 2, travers * 1.15 + 18 * pousses), 16 * pousses)
        corps = [(x + sx * penche * (248 - y) / 240, y + sy * penche * (248 - x) / 240) for x, y in zip(ouverture.CARRE[::2], ouverture.CARRE[1::2])]
        o._degrade(forme(corps), (32, 8), (224, 248), [(ou, couleur, 1) for ou, couleur in ouverture.BLEUS])
        fini = p >= 1 - self.SORTIE
        g.GdipTranslateWorldTransform(o._graphe, sx * penche * 0.6, sy * penche * 0.6, 0)
        if tour < 1:  # entre l'icône et le visage : les barres du V se referment en yeux, comme au survol du menu
            t = melange(ouverture.POSE_S, Marque.OUVERTS, tour)
            v, w = ouverture._entre_deux(t, *ouverture.GAUCHE_S), ouverture._entre_deux(t, *ouverture.DROITE_S)
            (gx, dx) = ouverture.YEUX
            o._uni(ouverture.moitie(gx, ouverture.GAUCHE, v, True) if v else ouverture.oeil(gx, 1.0), 0xFFFFFF, melange(1.0, 0.45, v))
            o._degrade(ouverture.moitie(dx, ouverture.DROITE, w, False) if w else ouverture.oeil(dx, 1.0), (0, 50), (0, 200), [(0.0, 0xFFFFFF, 1.0), (1.0, 0xFFFFFF, melange(1.0, 0.62, w))])
        else:
            effort = aller
            visage = types.SimpleNamespace(regard=(sx * 0.9 * effort, sy * 0.9 * effort) if not fini else (0.0, 0.0), ouvert=0.42 if pousse else 1.0, battu=0.0, clin=0.0,
                                           joie=effort if fini else 0.0, levres=effort, voix=0.15 + 0.5 * ahan if pousse else 0.0)
            Visage._visage(visage, o)
        g.GdipTranslateWorldTransform(o._graphe, -sx * penche * 0.6, -sy * penche * 0.6, 0)
        if self.SORTIE + 0.05 <= p < 1 - self.SORTIE / 2:  # les gouttes : elles sautent du front et retombent derrière lui
            for i in range(4):
                age = (temps * 1.8 + i / 4) % 1.0
                cote = 1 if i % 2 else -1
                cx = 128 - sx * (90 + 90 * age) + (0 if sx else cote * (110 + 60 * age))
                cy = 40 - 80 * age + 190 * age * age - (sy * 40)
                r = 17 * (1 - 0.5 * age)
                goutte = [(cx, cy - 2.2 * r)] + [(cx + r * math.cos(a), cy + r * math.sin(a)) for a in (math.pi * (-0.15 + k * 1.3 / 12) for k in range(13))]
                o._uni(forme(goutte), self.EAU, 1 - age * age)

    def fermer(self):
        if self.fenetre:
            ouverture._u.DestroyWindow(self.fenetre)
            self.dessin.fermer()
            self.fenetre = None
            self.app.marque.itemconfigure("logo", state="normal")
