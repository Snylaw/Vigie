"""Le logo qui ouvre les yeux : en grand dans Paramètres, et dans le menu, où il ne le dit à personne. Et son visage, quand il parle."""

import ctypes
import math
import random
import tkinter as tk

import mouvement
from lisse import _F, en_image
from mouvement import animer
from ouverture import CLIN_S, GAUCHE_S, MARGE, POSE_S, RONDE, YEUX, YEUX_S, Dessin, oeil


def ressort(t):
    """Dépasse un peu, puis revient."""
    return 1 + 2.7 * (t - 1) ** 3 + 1.7 * (t - 1) ** 2


class _Vivant:
    """Le logo. Sous la souris, son V redevient deux yeux ; un clic, et il fait un clin d'œil."""

    OUVERTS, FERME = YEUX_S[1] + 0.1, GAUCHE_S[0]  # les yeux juste ouverts, avant le clin d'œil ; puis après, avant que le V se forme
    OMBREE = True

    def _naitre(self):
        self.temps, self.eveille, self.outil, self.photo = POSE_S, False, None, None
        for evenement, action in (("<Enter>", self.eveiller), ("<Leave>", self.endormir), ("<Button-1>", self.cligner)):
            self.bind(evenement, lambda _, action=action: action())

    def eveiller(self):
        self.eveille = True
        if self.temps > self.FERME:
            animer(self, "temps", self.FERME, self._peindre, 0.45, self._reveille)

    def _reveille(self):
        self._yeux_ouverts()

    def _yeux_ouverts(self):
        self.temps = self.OUVERTS

    def endormir(self):
        self.eveille = False
        self.temps = max(self.temps, self.FERME)
        animer(self, "temps", POSE_S, self._peindre, 0.7)

    def cligner(self):
        """Puis le V se reforme si la souris est partie."""
        mouvement.arreter(self, "temps")
        self.temps = CLIN_S[0]
        animer(self, "temps", CLIN_S[-1], self._peindre, CLIN_S[-1] - CLIN_S[0], self._yeux_ouverts if self.eveille else self.endormir, lambda t: t)

    def _preparer(self, cote):
        """La couleur de derrière vient peut-être de changer."""
        if self.outil:
            self.outil.fermer()
        r, v, b = (x // 256 for x in self.winfo_rgb(self["bg"]))
        self.outil = Dessin(cote, 0xFF << 24 | r << 16 | v << 8 | b, self.OMBREE)

    def _en_photo(self):
        n = self.outil.cote
        points, image = ctypes.string_at(self.outil.image.bits, 4 * n * n), bytearray(3 * n * n)
        for canal in range(3):  # Windows range les couleurs dans l'autre sens
            image[canal::3] = points[2 - canal :: 4]
        self.photo = en_image(b"P6 %d %d 255\n" % (n, n) + image, n, n, self.photo)
        return self.photo

    def destroy(self):
        if self.outil:
            self.outil.fermer()
            self.outil = None
        super().destroy()


class Visage:
    """Quand il parle : des yeux et une bouche qu'il bouge à volonté. À mettre devant l'une des classes de ce module."""

    LETTRES_S = 26  # dites par seconde
    regard, ouvert, battu, clin, joie = (0.0, 0.0), 1.0, 0.0, 0.0, 0.0  # battu : les deux yeux fermés ; clin : le droit seul ; joie : plissés
    levres = voix = lu = 0.0

    @property
    def attentes(self):
        """Ce qu'il fera plus tard, à oublier s'il disparaît."""
        return self.__dict__.setdefault("_attentes", set())

    def dans(self, ms, action):
        def faire():
            self.attentes.discard(numero)
            action()

        numero = self.after(ms, faire)
        self.attentes.add(numero)
        return numero

    def _oublier(self, numero):
        if numero:
            self.after_cancel(numero)
            self.attentes.discard(numero)

    def destroy(self):
        for x in self.attentes:
            self.after_cancel(x)
        super().destroy()

    def _viser(self, dx, dy):
        """Il regarde par là, d'autant plus de côté que c'est loin."""
        loin = max(self.px(160), math.hypot(dx, dy))
        but = [round(dx / loin, 2), round(dy / loin, 2)]
        if but != self.regard:
            animer(self, "regard", but, self._peindre, 0.22)

    def _prononcer(self, texte):
        """Ce qu'il en a déjà dit, d'après `lu` ; sa bouche suit."""
        k, t = round(self.lu * len(texte)), self.lu * len(texte) / self.LETTRES_S
        muet = texte[max(0, k - 1) : k] in (".", "!", "?", ":", "\n")
        self.voix = 0.0 if muet or self.lu >= 1 else abs(math.sin(11 * t)) * (0.55 + 0.45 * math.sin(4.3 * t))
        return texte[:k]

    def _cligner_parfois(self):
        self.dans(random.randint(1800, 4600), self._cligner_parfois)
        self._battre()

    def _aller_retour(self, nom, ferme, reste_ms, rouvre):
        animer(self, nom, 1.0, self._peindre, ferme, lambda: self.dans(reste_ms, lambda: animer(self, nom, 0.0, self._peindre, rouvre)))

    def _battre(self):
        self._aller_retour("battu", 0.07, 30, 0.14)

    def _clin(self):
        self._aller_retour("clin", 0.1, 260, 0.18)

    def _joie(self):
        self._aller_retour("joie", 0.14, 1300, 0.22)

    def _tracer(self):
        o, n = self.outil, self.cote
        if not o._fond:
            o.dessiner(POSE_S, n)  # le carré, une fois pour toutes, et où il se place
        ctypes.memmove(o.image.bits, o._fond, 4 * n * n)
        self._visage(o)

    def _visage(self, o):
        gx, gy = 24 * self.regard[0], 15 * self.regard[1]
        for x, clin in zip(YEUX, (0.0, self.clin)):
            rire = max(clin, self.joie)
            forme = oeil(x + gx, self.ouvert * (1 - max(self.battu, rire)), rire**4)
            for i in range(1, len(forme), 2):
                forme[i] += gy
            o._uni(forme, 0xFFFFFF, 1.0)
        if self.levres > 0.02:
            l, h, plat = 19 - 6 * self.voix * (1 - self.joie), 4 + 11 * self.voix, 1 - 0.85 * self.joie  # content, le haut est presque droit : il sourit
            bouche = [v for c, s in RONDE for v in (128 + gx + l * c, 190 + 0.6 * gy + h * s * (plat if s < 0 else 1 + 0.5 * self.joie))]
            o._uni((_F * len(bouche))(*bouche), 0xFFFFFF, self.levres)


class Mascotte(_Vivant, tk.Label):
    """En grand, avec son ombre."""

    def __init__(self, parent, px, cote):
        super().__init__(parent, bg=parent["bg"], bd=0, padx=0, pady=0, cursor="hand2")
        self.cote = round(cote * (1 + 2 * MARGE)) // 4 * 4
        self._naitre()
        self.repeindre()

    def repeindre(self):
        self._preparer(self.cote)
        self._peindre()

    def _peindre(self):
        self.outil.dessiner(self.temps, self.cote)
        self.configure(image=self._en_photo())

    def liberer(self):
        self.configure(image="")
        self.photo = None


class Marque(_Vivant, tk.Canvas):
    """Celui du menu. Au repos, l'icône de Vigie ; elle ne s'anime que sous la souris, et rien ne l'annonce : c'est une surprise."""

    glisse = "centrer"  # voir mouvement.plier() : il monte en rapetissant

    def __init__(self, parent):
        super().__init__(parent, bg=parent["bg"], highlightthickness=0)
        self.create_image(0, 0, anchor="nw", tags="logo")
        self.logo = None
        self._naitre()

    def poser(self, logo):
        """`logo` : l'icône, à la bonne taille."""
        self.logo, cote = logo, logo.width()
        mouvement.arreter(self, "temps")
        self.temps = POSE_S
        self.configure(width=cote, height=cote)
        self._peindre()

    def _reveille(self):
        self._yeux_ouverts()
        self.after(180, lambda: self.eveille and self.cligner())

    def repeindre(self):
        if self.outil:
            self._peindre(True)

    def _peindre(self, neuf=False):
        if self.temps >= POSE_S:
            if self.outil:
                self.outil.fermer()
                self.outil = None
            self.itemconfigure("logo", image=self.logo)
            self.coords("logo", 0, 0)
            return
        cote = self.logo.width()
        taille = cote * (1 + 2 * MARGE)  # l'ombre dépasse, hors de la toile
        if neuf or not self.outil:
            self._preparer(math.ceil(taille / 4) * 4)
        self.outil.dessiner(self.temps, taille)
        self.itemconfigure("logo", image=self._en_photo())
        self.coords("logo", *2 * [round((cote - taille) / 2)])
