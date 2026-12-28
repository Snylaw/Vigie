"""La visite guidée : une fois par personne, elle montre à quoi sert Vigie, écran par écran.

Tout s'assombrit sauf ce dont on parle. Le logo quitte le menu et fait le tour : il vole d'un endroit à l'autre, regarde ce qu'il
montre et parle dans une bulle au-dessus de sa tête. Une barre se remplit, puis la visite avance seule.

À tenir à jour : une fonction ajoutée, déplacée, renommée ou retirée se corrige aussi dans ETAPES.

Le voile laisse passer la souris, et c'est une fenêtre invisible qui garde les clics (grab_set) : on ne touche pas à l'écran dessous, mais
la barre de titre répond toujours. Fermer Vigie coupe la visite, qui reprend au même endroit à la prochaine ouverture."""

import ctypes
import math
import random
import tkinter as tk
from collections import namedtuple
from ctypes import byref, wintypes

import bruits
import mouvement
from dessin import COULEURS, RAYON, Menu
from lisse import _F, _I, _P, _U, Planche, _g
from mascotte import Mascotte
from mouvement import LENT, NORMAL, VITE, animer, entre, regulier
from ouverture import MARGE as MARGE_LOGO
from ouverture import BLEUS, CARRE, CLIN_S, OMBRE as OMBRE_LOGO, POSE_S, RONDE, YEUX, Dessin, _entre_deux, oeil

_u = mouvement._u
_u.SetWindowLongPtrW.argtypes = _P, _I, _P
for _nom, *_arguments in (
    ("GdipSetCompositingMode", _P, _I),
    ("GdipFillRectangleI", _P, _P, _I, _I, _I, _I),
    ("GdipAddPathRectangle", _P, _F, _F, _F, _F),
    ("GdipAddPathPolygon", _P, _P, _I),
    ("GdipSetPathFillMode", _P, _I),
    ("GdipDrawImageRect", _P, _P, _F, _F, _F, _F),
    ("GdipSetInterpolationMode", _P, _I),
    ("GdipSetTextRenderingHint", _P, _I),
    ("GdipTranslateWorldTransform", _P, _F, _F, _I),
    ("GdipScaleWorldTransform", _P, _F, _F, _I),
    ("GdipRotateWorldTransform", _P, _F, _I),
    ("GdipResetWorldTransform", _P),
    ("GdipCreateFontFamilyFromName", ctypes.c_wchar_p, _P, _P),
    ("GdipCreateFont", _P, _F, _I, _I, _P),
    ("GdipStringFormatGetGenericTypographic", _P),
    ("GdipMeasureString", _P, ctypes.c_wchar_p, _I, _P, _P, _P, _P, _P, _P),
    ("GdipDrawString", _P, ctypes.c_wchar_p, _I, _P, _P, _P, _P),
    ("GdipDeleteFont", _P), ("GdipDeleteFontFamily", _P),
):
    getattr(_g, _nom).argtypes = _arguments

OMBRE = 0.62  # ce que le voile assombrit, de 0 à 1
GLISSER_S, BATTRE_S, BATTEMENTS = 0.55, 1.1, 2  # d'un endroit à l'autre ; une onde autour de lui, et combien
VOLER_S = 0.6  # Vigie, d'un endroit à l'autre
LIRE_S, LETTRE_S = 3.5, 0.07  # une fois le texte dit, avant de passer à la suite : au moins, et en plus pour chaque lettre
BORD, ECART, ROND = 14, 18, 12  # entre Vigie et le bord de la fenêtre ; entre elle et ce qu'elle montre ; coins de la zone éclairée


# ---------------------------------------------------------------- ce qu'on montre : (x, y, largeur, hauteur, rayon des coins) dans la fenêtre


def _autour(app, *pieces, marge=8):
    x, y = (min(f(p) for p in pieces) for f in (lambda p: p.winfo_rootx(), lambda p: p.winfo_rooty()))
    d, b = max(p.winfo_rootx() + p.winfo_width() for p in pieces), max(p.winfo_rooty() + p.winfo_height() for p in pieces)
    m = app.px(marge)
    return x - app.winfo_rootx() - m, y - app.winfo_rooty() - m, d - x + 2 * m, b - y + 2 * m, app.px(ROND)


def _cercle(app):
    c = app.cadran
    cote = min(c.winfo_width() - 2 * c.cotes, c.winfo_height())
    x, y = c.winfo_rootx() - app.winfo_rootx() + (c.winfo_width() - cote) / 2, c.winfo_rooty() - app.winfo_rooty() + (c.winfo_height() - cote) / 2
    return x, y, cote, cote, cote / 2


def _lignes(app, menu, haut, bas):
    x, y, l, _, r = _autour(app, menu, marge=0)
    m = app.px(4)
    return x - m, y + haut - m, l + 2 * m, bas - haut + 2 * m, r


def _ligne(app, menu, cle):
    haut = menu.lignes[cle][0]
    return _lignes(app, menu, haut, haut + app.px(Menu.LIGNE))


def _groupe(app, rang):
    menu, demi = app.menu, app.px(Menu.GROUPE) // 2
    hauts = [milieu - demi for milieu, *_ in menu.titres] + [menu.winfo_height()]
    return _lignes(app, menu, hauts[rang], hauts[rang + 1])


def _croix(app):
    if not app.cadre:
        return None
    x, y, l, h, _ = _autour(app, app.boutons_fenetre, marge=0)
    m = app.px(3)  # la lumière tient dans la fenêtre
    return x + l - app.cadre.bouton + m, y + m, app.cadre.bouton - 2 * m, h - 2 * m, app.px(8)


# ---------------------------------------------------------------- les étapes

# `ou` : ce qui s'éclaire ; sans lui, Vigie est au milieu, en grand. `texte` : ses répliques, chacune avec le geste qui la suit.
# Deux lignes courtes au plus : personne ne lit un long texte.
Etape = namedtuple("Etape", "texte ecran ou suite", defaults=(None, "Suivant"))
ETAPES = (
    Etape((("Salut ! Moi, c'est Vigie.", "clin"), ("Je surveille ta connexion et ton PC.", ""), ("Si ça rame, je te dis pourquoi.", "joie"), ("Viens, je te fais visiter !", "")), "connexion", suite="C'est parti"),
    Etape((("Au fait, t'as vu\nla nouvelle interface ?", "decoller"), ("Elle est toute neuve !\nJe tiens plus en place !", "joie")), "connexion"),
    Etape((("Ta connexion, en direct.\nUn grand trait ? Ça ralentit !", "tour"),), "connexion", _cercle),
    Etape((("Ça rame ? Clique ici,\nje te dis d'où ça vient.", "clin"),), "connexion", lambda app: _autour(app, app.bouton_lag)),
    Etape((("Après chaque partie, je te dis\nce qui a freiné ton PC.", "joie"),), "performances", lambda app: _ligne(app, app.menu, "performances")),
    Etape((("Ton PC peut aller plus vite.\nUn clic suffit, et ça s'annule.", "clin"),), "optimiser", lambda app: _groupe(app, 1)),
    Etape((("Plantage, disque usé, vieux logiciel :\nje repère ce qui cloche.", ""),), "plantages", lambda app: _groupe(app, 2)),
    Etape((("Tu fermes ? Je veille encore,\nprès de l'horloge.", "veiller"),), "connexion", _croix),
    Etape((("Couleurs, sons, démarrage :\ntout se règle ici.", "clin"),), "parametres", lambda app: _ligne(app, app.pied, "parametres")),
    Etape((("Et voilà, tu sais tout !", "joie"), ("Je garde un œil sur ton PC.", "clin")), "connexion", suite="Terminer"),
)


def etapes(app):
    """Sans celle de la croix, pour qui a choisi qu'elle arrête Vigie."""
    return [e for e in ETAPES if e.ou is not _croix or app.reglages().get("croix") != "quitter"]


# ---------------------------------------------------------------- le voile


class Voile:
    """Un voile noir sur toute la fenêtre, percé d'une zone claire. À chaque image, seul ce qui change autour d'elle est redessiné."""

    def __init__(self, app):
        self.app, self.cadre, self.sale, self.vu = app, _u.GetParent(app.winfo_id()), None, None
        self.l, self.h = app.winfo_width(), app.winfo_height()
        self.image = mouvement.Image(self.l, self.h)
        self._bitmap, self._graphe = _P(), _P()
        _g.GdipCreateBitmapFromScan0(self.l, self.h, 4 * self.l, 0xE200B, self.image.bits, byref(self._bitmap))
        _g.GdipGetImageGraphicsContext(self._bitmap, byref(self._graphe))
        _g.GdipSetSmoothingMode(self._graphe, 4)
        _g.GdipSetPixelOffsetMode(self._graphe, 4)
        _g.GdipSetInterpolationMode(self._graphe, 6)
        _g.GdipSetTextRenderingHint(self._graphe, 4)
        # Les clics passent au travers ; elle appartient à la fenêtre, donc reste juste au-dessus d'elle.
        self.fenetre = _u.CreateWindowExW(0x80000 | 0x20 | 0x8000000 | 0x80, "Static", "", 0x80000000, 0, 0, 0, 0, self.cadre, None, None, None)
        if app.state() != "zoomed":  # sinon il cacherait les coins arrondis de la fenêtre
            rond = round(16 * app.winfo_fpixels("1i") / 96)
            _u.SetWindowRgn(self.fenetre, mouvement._g.CreateRoundRectRgn(0, 0, self.l + 1, self.h + 1, rond, rond), 0)

    def _remplir(self, chemin, force):
        pinceau = _P()
        _g.GdipCreateSolidFill(round(255 * force) << 24, byref(pinceau))
        _g.GdipFillPath(self._graphe, pinceau, chemin)
        _g.GdipDeleteBrush(pinceau)
        _g.GdipDeletePath(chemin)

    def _anneau(self, x, y, l, h, r, ecart, force, epaisseur):
        crayon, chemin = _P(), Planche._arrondi(None, x - ecart, y - ecart, l + 2 * ecart, h + 2 * ecart, r + ecart)
        _g.GdipCreatePen1(round(255 * force) << 24 | int(COULEURS["accent"][1:], 16), epaisseur, 2, byref(crayon))
        _g.GdipDrawPath(self._graphe, crayon, chemin)
        _g.GdipDeletePen(crayon)
        _g.GdipDeletePath(chemin)

    def dessiner(self, trou, onde, guide):
        """`trou` : (x, y, largeur, hauteur, rayon) ; `onde` : de 0 à 1, elle s'éloigne et s'efface ; `guide` : posé sur le voile."""
        px, (x, y, l, h, r) = self.app.px, trou
        r, m = max(0.5, min(r, l / 2, h / 2)), px(22)
        boite, z, vu = (int(x) - m, int(y) - m, int(x + l) + m, int(y + h) + m), guide.zone(), (*trou, onde)
        zones = [z, self.sale or (0, 0, self.l, self.h)]
        if self.vu and self.vu[0] != vu:
            zones += boite, self.vu[1]
        self.sale, self.vu = z, (vu, boite)
        a = max(0, min(b[0] for b in zones)), max(0, min(b[1] for b in zones)), min(self.l, max(b[2] for b in zones)), min(self.h, max(b[3] for b in zones))
        a = a[0], a[1], a[2] - a[0], a[3] - a[1]
        _g.GdipSetClipRectI(self._graphe, *a, 0)
        rien = _P()
        _g.GdipCreateSolidFill(_U(0), byref(rien))
        _g.GdipSetCompositingMode(self._graphe, 1)  # remplacer, au lieu de poser dessus
        _g.GdipFillRectangleI(self._graphe, rien, *a)
        _g.GdipSetCompositingMode(self._graphe, 0)
        _g.GdipDeleteBrush(rien)
        perce = min(l, h) > 2
        chemin = _P()
        if perce:
            chemin = Planche._arrondi(None, x, y, l, h, r)
        else:
            _g.GdipCreatePath(0, byref(chemin))
        _g.GdipAddPathRectangle(chemin, *a)
        self._remplir(chemin, OMBRE)
        if perce:
            self._anneau(x, y, l, h, r, px(1), min(1.0, min(l, h) / px(30)), px(2))
            if 0 < onde < 1:
                self._anneau(x, y, l, h, r, px(1) + px(16) * onde, 0.7 * (1 - onde), px(2))
        guide.poser_sur(self._graphe)
        _g.GdipResetClip(self._graphe)

    def montrer(self, force):
        ou, taille, source = wintypes.POINT(0, 0), wintypes.SIZE(self.l, self.h), wintypes.POINT(0, 0)
        _u.ClientToScreen(_P(self.app.winfo_id()), byref(ou))
        mode = wintypes.DWORD(round(255 * force) << 16 | 1 << 24)
        _u.UpdateLayeredWindow(self.fenetre, None, byref(ou), byref(taille), self.image.dc, byref(source), 0, byref(mode), 2)

    def afficher(self):
        _u.SetWindowPos(self.fenetre, None, 0, 0, 0, 0, 0x53)  # sans prendre le clavier

    def fermer(self):
        if self.fenetre:
            _u.DestroyWindow(self.fenetre)
            _g.GdipDeleteGraphics(self._graphe)
            _g.GdipDisposeImage(self._bitmap)
            self.image.fermer()
            self.fenetre = None


# ---------------------------------------------------------------- Vigie, qui fait visiter


def ressort(t):
    """Dépasse un peu, puis revient."""
    return 1 + 2.7 * (t - 1) ** 3 + 1.7 * (t - 1) ** 2


_COINS = list(zip(CARRE[::2], CARRE[1::2]))
_COTES = [entre(a, b, k / 8) for a, b in zip(_COINS, _COINS[1:] + _COINS[:1]) for k in range(8 if math.dist(a, b) > 20 else 1)]  # les longs côtés en morceaux, pour pouvoir les courber


def _effiler(part):
    """Du carré du logo (0) à la fusée (1), le nez en haut."""
    points = []
    for x, y in _COTES:
        u, v = (x - 128) / 120, (y - 128) / 120
        large = 0.74 * (max(0.0, 1 - (-v) ** 2.6) ** 0.7 if v < 0 else 1 - 0.2 * v * v)
        points += 128 + 120 * u * entre(1, large, part), 128 + 120 * v * entre(1, 1.4 if v < 0 else 1.2, part)
    return (_F * len(points))(*points)


class Guide(Mascotte):
    """Le logo, les yeux ouverts, posé sur le voile. Il regarde ce dont il parle, puis suit la souris.

    Le widget lui-même ne se voit pas : il ne sert qu'aux animations."""

    LETTRES_S = 26  # dites par seconde
    ENTRE_MS = 1900  # entre deux répliques
    GRAND, PETIT = 150, 104  # du logo, au milieu de la fenêtre ; à côté de ce qu'il montre
    LETTRES, LIGNE, BORDS, HAUT, POINTE = 18, 25, 26, 18, 13  # taille du texte ; d'une ligne à l'autre ; autour du texte, à côté et au-dessus ; ce qui relie la bulle à lui
    FUSEE_S, TOURS, DEPART, TRAINEE = 3.8, 4, (0.13, 0.83), 0.15  # la fusée : combien de temps, de tours ; quand elle décolle et se pose, et ce que sa traînée retient du vol
    BOUTON, DESSOUS, BARRE = 38, 18, 5  # hauteur d'un bouton ; entre lui et ses boutons ; épaisseur de la barre

    def __init__(self, visite, lieu):
        """`lieu` : (milieu x, milieu y, côté de l'image) dans la fenêtre, d'où il part."""
        px, self.visite, self.lieu = visite.px, visite, list(lieu)
        self.px, self.attentes = px, set()
        self.regard, self.ouvert, self.battu, self.clin, self.joie = [0.0, 0.0], 0.0, 0.0, 0.0, 0.0  # battu : les deux yeux fermés ; clin : le droit seul ; joie : plissés
        self.levres = self.voix = self.lu = 0.0
        self.parle = self.rond = self.vivant = self.rentre = self.content = False
        self.vol = self.forme = self.cap = self.tasse = 0.0  # la fusée : où il en est ; du carré (0) à la fusée (1) ; vers où, en degrés ; tassé avant de partir
        self.trainee = []
        self.finale = None  # chez lui, il refait la fin de l'ouverture de Vigie : l'instant où il en est
        self.bulle = self.touche = self.sur_suite = self.sur_retour = 0.0  # la bulle et les boutons, de cachés à là ; sous la souris
        self.taille, self.saut, self.haut_saut, self.dit = [0.0, 0.0], 1.0, 0, ""  # `taille` : du texte dans la bulle
        self.repliques, self.rang, self.minuteur, self.portees = (), -1, None, {}
        self.famille, self.lettres, self.petites, self.format = _P(), _P(), _P(), _P()
        _g.GdipCreateFontFamilyFromName("Segoe UI Semibold", None, byref(self.famille))
        _g.GdipCreateFont(self.famille, px(self.LETTRES), 0, 2, byref(self.lettres))
        _g.GdipCreateFont(self.famille, px(14), 0, 2, byref(self.petites))
        _g.GdipStringFormatGetGenericTypographic(byref(self.format))  # commun à tous : il ne se jette pas
        super().__init__(visite, px, px(self.GRAND))

    def eveiller(self):
        pass

    endormir = cligner = eveiller

    def repeindre(self):
        if not self.outil:
            self.outil = Dessin(self.cote)  # sans fond
        self._peindre()

    def _peindre(self):
        self.visite._peindre()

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
        for jeter, x in ((_g.GdipDeleteFont, self.lettres), (_g.GdipDeleteFont, self.petites), (_g.GdipDeleteFontFamily, self.famille)):
            jeter(x)
        super().destroy()

    # ------------------------------------------------------------ ce qu'il fait

    def aller(self, vers, repliques):
        """Il vole jusque-là, puis parle."""
        self.taire()
        self.repliques, self.rang = repliques, -1
        if math.dist(vers[:2], self.lieu[:2]) > 1:  # déjà sur place, il parle tout de suite
            bruits.visite("glisse")
        self._bondir(VOLER_S, 34)
        animer(self, "ouvert", 1.0, self._peindre, LENT)
        animer(self, "lieu", [float(v) for v in vers], self._peindre, VOLER_S, self.suivante, regulier)
        if mouvement.permis(self) and not self.vivant:
            self.vivant = True
            self._regarder()
            self.dans(2500, self._cligner_parfois)

    def rentrer(self, vers, arrive):
        """Il se pose sur sa place du menu, à la taille du logo, fait un clin d'œil, et ses yeux redeviennent le V, comme au démarrage.

        `arrive()` : il est redevenu le logo."""

        def redevenir():
            bruits.visite("clin")
            self.finale = CLIN_S[0]
            animer(self, "finale", POSE_S, self._peindre, POSE_S - CLIN_S[0], arrive, lambda t: t)

        self.taire()
        self.rentre = True
        bruits.visite("glisse")
        self._bondir(VOLER_S, 34)
        animer(self, "regard", [0.0, 0.0], self._peindre, VOLER_S)
        animer(self, "lieu", [float(v) for v in vers], self._peindre, VOLER_S, lambda: self.dans(180, redevenir) if mouvement.permis(self) else redevenir(), regulier)

    def taire(self):
        self._oublier(self.minuteur)
        self.minuteur, self.parle = None, False
        self._se_calmer()
        for nom in ("lu", "lieu"):
            mouvement.arreter(self, nom)
        for nom in ("bulle", "touche", "levres"):
            animer(self, nom, 0.0, self._peindre, 0.12)

    def _bondir(self, duree, haut):
        mouvement.arreter(self, "saut")
        self.saut, self.haut_saut = 0.0, haut
        animer(self, "saut", 1.0, self._peindre, duree, allure=lambda t: t)

    @property
    def derniere(self):
        return self.rang == len(self.repliques) - 1

    @property
    def pret(self):
        """Ses boutons sont là. Avant, rien ne le coupe."""
        return self.derniere and self.touche > 0.5

    def suivante(self):
        self._oublier(self.minuteur)
        self.minuteur = None
        if self._se_calmer():
            animer(self, "lieu", [float(v) for v in self.visite._viser()], self._peindre, NORMAL)
        self.rang += 1
        texte, geste = self.repliques[self.rang]
        bruits.visite("mot")
        self.dit, taille = "", [float(v) for v in self.mesurer(texte)]
        if self.rang:
            self._bondir(0.42, 12)
        if self.bulle < 0.02:
            self.taille = taille
        animer(self, "taille", taille, self._peindre, NORMAL)
        animer(self, "bulle", 1.0, self._peindre, 0.32, allure=ressort)
        if self.visite.rang and self.derniere:
            self._montrer_les_boutons()
        self._parler(texte, geste)

    def _montrer_les_boutons(self):
        animer(self, "touche", 1.0, self._peindre, 0.32, allure=ressort)

    def _parler(self, texte, geste):
        mouvement.arreter(self, "lu")  # il parlait encore
        self.lu, self.parle = 0.0, True

        def avancer():
            k = round(self.lu * len(texte))
            muet = texte[max(0, k - 1) : k] in (".", "!", "?", ":", "\n")
            t = self.lu * len(texte) / self.LETTRES_S
            self.dit, self.voix = texte[:k], 0.0 if muet or self.lu >= 1 else abs(math.sin(11 * t)) * (0.55 + 0.45 * math.sin(4.3 * t))
            self._peindre()

        def finir():
            self.parle = False
            animer(self, "levres", 0.0, self._peindre, NORMAL)
            if mouvement.permis(self):
                self.dans(150, getattr(self, "_" + geste) if geste else self._battre)
            if not self.derniere:
                self.minuteur = self.dans(self.ENTRE_MS, self.suivante)
            elif self.visite.rang:
                self.visite.compter(texte)
            else:  # l'accueil attend qu'on soit prêt
                self._montrer_les_boutons()

        def tout_dire():
            mouvement.arreter(self, "lu")
            self.lu = 1.0
            avancer()
            finir()

        self.tout_dire = tout_dire
        animer(self, "levres", 1.0, self._peindre, NORMAL)
        animer(self, "lu", 1.0, avancer, len(texte) / self.LETTRES_S, finir, lambda t: t)

    def _regarder(self):
        self.dans(70, self._regarder)
        if self.rond or self.rentre:
            return
        app, montre = self.visite.app, self.visite.montre()
        x, y = montre if montre and (self.parle or self.rang < 0) else (self.winfo_pointerx() - app.winfo_rootx(), self.winfo_pointery() - app.winfo_rooty())
        dx, dy = x - self.lieu[0], y - self.lieu[1]
        loin = max(self.px(160), math.hypot(dx, dy))
        but = [round(dx / loin, 2), round(dy / loin, 2)]
        if but != self.regard:
            animer(self, "regard", but, self._peindre, 0.22)

    def _cligner_parfois(self):
        self.dans(random.randint(1800, 4600), self._cligner_parfois)
        self._battre()

    def _aller_retour(self, nom, ferme, reste_ms, rouvre):
        animer(self, nom, 1.0, self._peindre, ferme, lambda: self.dans(reste_ms, lambda: animer(self, nom, 0.0, self._peindre, rouvre)))

    def _battre(self):
        self._aller_retour("battu", 0.07, 30, 0.14)

    def _clin(self):
        bruits.visite("clin")
        self._aller_retour("clin", 0.1, 260, 0.18)

    def _joie(self):
        self._aller_retour("joie", 0.14, 1300, 0.22)

    def _veiller(self):
        """Il ne dort que d'un œil."""
        self._aller_retour("clin", 0.35, 2200, 0.3)

    def _decoller(self):
        """Trop content pour tenir en place : toute l'interface s'allume, il en fait le tour en fusée, puis revient parler."""
        if self.rang or self.parle:  # on l'a déjà fait passer à la suite
            return
        self._oublier(self.minuteur)
        self.minuteur, self.content = self.dans(600, self._partir), True
        animer(self, "joie", 1.0, self._peindre, 0.14)

    def _partir(self):
        """Il se tasse, file en tourbillon du milieu vers les bords et retour, puis se repose en tournant sur lui-même."""
        bruits.visite("fusee")  # il suit le vol, tour par tour : outils/bruits.py
        self.minuteur, self.rond, self.vol = None, True, 0.0
        app, (x, y, cote) = self.visite.app, self.lieu
        large, haut = app.winfo_width() / 2, app.winfo_height() / 2
        depart, arrivee = self.DEPART

        def ou(q):
            """Où il est, à cette part du tourbillon, et à quelle distance du milieu, de 0 à 1."""
            q = regulier(min(1.0, max(0.0, q)))
            loin, angle = math.sin(math.pi * q), math.tau * self.TOURS * q
            return x + loin * (large - self.px(95)) * math.sin(angle), entre(y, haut, loin) - loin * (haut - self.px(95)) * math.cos(angle), loin

        def voler():
            k = self.vol
            if k >= depart and not self.trainee:
                self.visite.eclairer()
            q, pose = (k - depart) / (arrivee - depart), _entre_deux(k, arrivee, 1)
            (a, b, loin), prise = ou(q), _entre_deux(k, 0, 0.7 * depart) - _entre_deux(k, 0.7 * depart, depart)
            self.lieu = [a, b, cote * (1 - 0.35 * loin)]
            self.forme = regulier(_entre_deux(k, 0.6 * depart, 1.5 * depart)) * (1 - regulier(min(1.0, 1.6 * pose)))
            self.tasse = regulier(prise)
            if pose:
                self.cap = entre(180.0, 720.0, 1 - (1 - pose) ** 3)  # il arrive tête en bas
            elif q > 0.01:
                (c, d, _), (e, f, _) = ou(q - 0.004), ou(q + 0.004)
                self.cap = math.degrees(math.atan2(e - c, d - f))
            self.trainee = [ou(q - self.TRAINEE * i / 36) for i in range(37)] if k >= depart else []
            self.regard = [0.0, -0.5 * self.forme]
            self.voix = 0.5 + 0.5 * abs(math.sin(24 * k))  # il rit
            self._peindre()

        def finir():
            self.cap = 0.0  # deux tours entiers
            self.suivante()

        mouvement.arreter(self, "regard")
        animer(self, "bulle", 0.0, self._peindre, 0.12)
        animer(self, "levres", 1.0, self._peindre, NORMAL)
        animer(self, "vol", 1.0, voler, self.FUSEE_S, finir, lambda t: t)

    def _se_calmer(self):
        """Vrai s'il volait, ou allait le faire."""
        if not self.content:
            return False
        mouvement.arreter(self, "vol")
        self.content, self.rond, self.trainee, self.cap = False, False, [], (self.cap + 180) % 360 - 180  # par le plus court
        for nom in ("joie", "forme", "tasse", "cap"):
            animer(self, nom, 0.0, self._peindre, 0.22)
        return True

    def _tour(self):
        """Ses yeux font le tour du cercle."""
        self.rond, self.angle = True, 0.0

        def tourner():
            self.regard = [math.sin(self.angle), -math.cos(self.angle)]
            self._peindre()

        def finir():
            self.rond = False

        mouvement.arreter(self, "regard")
        animer(self, "angle", math.tau, tourner, 1.3, finir, regulier)

    # ------------------------------------------------------------ sa place

    def mesurer(self, texte, petites=False):
        """Largeur et hauteur de ce texte."""
        if texte not in self.portees:
            boite, trouvee, large = (_F * 4)(0, 0, 4000, 200), (_F * 4)(), 0.0
            for ligne in texte.split("\n"):
                _g.GdipMeasureString(self.visite.voile._graphe, ligne, len(ligne), self.petites if petites else self.lettres, boite, self.format, trouvee, None, None)
                large = max(large, trouvee[2])
            self.portees[texte] = large, self.px(self.LIGNE) * (texte.count("\n") + 1)
        return self.portees[texte]

    def _demi(self, cote):
        """Du milieu au bord du carré ; `cote` : celui de l'image, ombre comprise."""
        return cote / (1 + 2 * MARGE_LOGO) * 240 / 256 / 2

    def image(self, logo):
        return self.px(logo) * (1 + 2 * MARGE_LOGO)

    def place_prise(self, repliques):
        """Largeur et hauteur de tout ce qu'il occupe à côté de ce qu'il montre, et où il s'y trouve."""
        px, tailles = self.px, [self.mesurer(x) for x, _ in repliques]
        l = max(max(x for x, _ in tailles) + 2 * px(self.BORDS), sum(b[2] for b in self._boutons()) + px(8))
        demi = self._demi(self.image(self.PETIT))
        milieu = max(y for _, y in tailles) + 2 * px(self.HAUT) + px(self.POINTE + 14) + demi
        return l, milieu + demi + px(self.DESSOUS + self.BOUTON + 12 + self.BARRE), l / 2, milieu

    def _boutons(self):
        """[(nom, x, largeur)] : « Retour », puis la suite."""
        px, noms = self.px, [("suite", self.visite.etape.suite)]
        if self.visite.rang:
            noms.insert(0, ("retour", "Retour"))
        larges = [self.mesurer(nom, True)[0] + 2 * px(20) for _, nom in noms]
        x, places = self.lieu[0] - (sum(larges) + px(8) * (len(larges) - 1)) / 2, []
        for (cle, _), l in zip(noms, larges):
            places.append((cle, x, l))
            x += l + px(8)
        return places

    def _haut_des_boutons(self):
        return self.lieu[1] + self._demi(self.lieu[2]) + self.px(self.DESSOUS)

    def bouton_sous(self, x, y):
        haut = self._haut_des_boutons()
        if self.pret and haut <= y < haut + self.px(self.BOUTON):
            return next((cle for cle, g, l in self._boutons() if g <= x < g + l), None)

    def survoler(self, x, y):
        ici = self.bouton_sous(x, y)
        for cle in ("suite", "retour"):
            animer(self, "sur_" + cle, float(ici == cle), self._peindre, VITE)

    def zone(self):
        """Ce qu'il faut redessiner autour de lui, un peu large : tout y rebondit."""
        px, (x, y, cote) = self.px, self.lieu
        demi, haut, bas = cote / 2, y - cote / 2 - px(40), y + cote / 2 + px(4)
        if self.bulle:
            demi, haut = max(demi, 1.15 * (self.taille[0] / 2 + px(self.BORDS))), haut - 1.15 * (self.taille[1] + 2 * px(self.HAUT) + px(self.POINTE))
        if self.touche:
            demi, bas = max(demi, px(150)), bas + px(100)
        if self.forme or self.trainee:  # la flamme dépasse, dans tous les sens
            loin, xs, ys = 1.3 * cote, [x, *(p[0] for p in self.trainee)], [y, *(p[1] for p in self.trainee)]
            return int(min(xs) - loin), int(min(ys) - loin), int(max(xs) + loin), int(max(ys) + loin)
        return int(x - demi) - 2, int(haut) - 2, int(x + demi) + 3, int(bas) + 2

    # ------------------------------------------------------------ son dessin

    def _tracer(self):
        o, n = self.outil, self.cote
        if self.finale is not None:
            o.dessiner(self.finale, n)
            return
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

    def _ecrire(self, graphe, texte, x, y, lettres, couleur):
        pinceau = _P()
        _g.GdipCreateSolidFill(0xFF << 24 | int(couleur[1:], 16), byref(pinceau))
        _g.GdipDrawString(graphe, texte, len(texte), lettres, (_F * 4)(x, y, 0, 0), self.format, pinceau)
        _g.GdipDeleteBrush(pinceau)

    def _grandir_de(self, graphe, x, y, zoom):
        """Ce qui suit grandit depuis ce point."""
        _g.GdipTranslateWorldTransform(graphe, x, y, 0)
        _g.GdipScaleWorldTransform(graphe, zoom, zoom, 0)
        _g.GdipTranslateWorldTransform(graphe, -x, -y, 0)

    def _plein(self, graphe, chemin, couleur, force=1.0):
        pinceau = _P()
        _g.GdipCreateSolidFill(round(255 * force) << 24 | int(couleur[1:], 16), byref(pinceau))
        _g.GdipFillPath(graphe, pinceau, chemin)
        _g.GdipDeleteBrush(pinceau)
        _g.GdipDeletePath(chemin)

    def _poser_la_fusee(self, graphe):
        """Le carré s'effile en fusée, des ailerons et une flamme lui poussent, et sa traînée dessine le tourbillon."""
        o, (x, y, cote), f = self.outil, self.lieu, self.forme
        for part, force in ((1.0, 0.16), (0.66, 0.2), (0.33, 0.28)):  # de plus en plus vive vers lui
            points, bords = self.trainee[: 1 + round(36 * part)], []
            for i, (a, b, loin) in enumerate(points):
                (c, d, _), (e, g, _) = points[max(0, i - 1)], points[min(len(points) - 1, i + 1)]
                long, l = math.hypot(e - c, g - d), 0.2 * cote * min(1.0, 4 * loin) * (1 - i / (len(points) - 1))
                if long > 0.01:
                    bords.append(((a + l * (d - g) / long, b + l * (e - c) / long), (a - l * (d - g) / long, b - l * (e - c) / long)))
            if len(bords) > 2:
                contour, chemin = [v for p in (*(g for g, _ in bords), *(d for _, d in reversed(bords))) for v in p], _P()
                _g.GdipCreatePath(1, byref(chemin))
                _g.GdipAddPathPolygon(chemin, (_F * len(contour))(*contour), len(contour) // 2)
                self._plein(graphe, chemin, "#4CC8F4", force)
        zoom, bas = cote / (256 * (1 + 2 * MARGE_LOGO)), 1 - 0.24 * self.tasse
        _g.GdipTranslateWorldTransform(graphe, x, y + 120 * zoom * (1 - bas), 0)  # tassé, ses pieds ne bougent pas
        _g.GdipRotateWorldTransform(graphe, self.cap, 0)
        _g.GdipScaleWorldTransform(graphe, zoom * (1 + 0.14 * self.tasse), zoom * bas, 0)
        _g.GdipTranslateWorldTransform(graphe, -128, -128, 0)
        vrai, o._graphe = o._graphe, graphe  # le crayon du logo, sur le voile
        try:
            if f:
                for large, long, couleur in ((52, 190, 0xFF7A1A), (30, 120, 0xFFD75E)):
                    long *= f * random.uniform(0.8, 1.1)
                    flamme = [(-large, 0), (-1.1 * large, 0.25 * long), (-0.55 * large, 0.65 * long), (0, long), (0.55 * large, 0.65 * long), (1.1 * large, 0.25 * long), (large, 0)]
                    o._uni((_F * 14)(*(v for a, b in flamme for v in (128 + f * a, 268 + b))), couleur, f)
                for sens in (-1, 1):
                    aileron = (40, 165), (80 + 62 * f, 250), (80 + 62 * f, 300), (40, 272)
                    o._uni((_F * 8)(*(v for a, b in aileron for v in (128 + sens * a, 128 + (b - 128) * entre(0.7, 1, f)))), 0x0B46B4, f)
            if f < 1:
                for ombre in OMBRE_LOGO:
                    o._uni(ombre, 0, 0.028 * (1 - f))
            o._degrade(_effiler(f), (32, 8), (224, 248), [(ou, couleur, 1) for ou, couleur in BLEUS])
            self._visage(o)
        finally:
            o._graphe = vrai
            _g.GdipResetWorldTransform(graphe)

    def poser_sur(self, graphe):
        px, (x, y, cote) = self.px, self.lieu
        if self.forme or self.tasse or self.cap:
            self._poser_la_fusee(graphe)
            return
        self._tracer()
        bond = math.sin(math.pi * self.saut)
        l, h = cote * (1 - 0.05 * bond), cote * (1 + 0.06 * bond)
        _g.GdipDrawImageRect(graphe, self.outil._bitmap, x - l / 2, y + cote / 2 - h - px(self.haut_saut) * bond, l, h)
        if self.bulle > 0.02:
            self._poser_la_bulle(graphe, x, y - self._demi(cote) - px(14))
        if self.touche > 0.02:
            self._poser_les_boutons(graphe, x)

    def _poser_la_bulle(self, graphe, x, bout):
        """`bout` : le bas de la pointe, juste au-dessus de sa tête."""
        px, (large, haut), pointe = self.px, self.taille, self.px(self.POINTE)
        large, haut = large + 2 * px(self.BORDS), haut + 2 * px(self.HAUT)
        gauche, dessus = x - large / 2, bout - pointe - haut
        self._grandir_de(graphe, x, bout, self.bulle)
        chemin = Planche._arrondi(None, gauche, dessus, large, haut, px(20))
        _g.GdipSetPathFillMode(chemin, 1)  # la pointe et la bulle se recouvrent
        _g.GdipAddPathPolygon(chemin, (_F * 6)(x - pointe, bout - pointe - 1, x + pointe, bout - pointe - 1, x, bout), 3)
        self._plein(graphe, chemin, "#ffffff")
        for i, ligne in enumerate(self.dit.split("\n")):
            if ligne:
                self._ecrire(graphe, ligne, gauche + px(self.BORDS), dessus + px(self.HAUT) + i * px(self.LIGNE) - px(1), self.lettres, "#1b1b1b")
        _g.GdipResetWorldTransform(graphe)

    def _poser_les_boutons(self, graphe, x):
        c, px, haut, h, places = COULEURS, self.px, self._haut_des_boutons(), self.px(self.BOUTON), self._boutons()
        self._grandir_de(graphe, x, haut + h / 2, self.touche)
        for cle, g, l in places:
            fond, encre, nom = (c["accent"], c["sur_accent"], self.visite.etape.suite) if cle == "suite" else (c["survol"], c["texte"], "Retour")
            self._plein(graphe, Planche._arrondi(None, g, haut, l, h, px(RAYON)), entre(fond, encre, 0.14 * getattr(self, "sur_" + cle)))
            self._ecrire(graphe, nom, g + px(20), haut + h / 2 - px(14) * 0.68, self.petites, encre)
        if self.visite.rang:  # un trait par étape ; celui d'ici, plus long, se remplit, puis la visite avance
            e, ecart, n = px(self.BARRE), px(4), len(self.visite.etapes) - 1
            gauche, droite = places[0][1], places[-1][1] + places[-1][2]
            court, y, g = px(8), haut + h + px(12), gauche
            for i in range(n):
                part = min(1.0, max(0.0, self.visite.rang - 1 - i + self.visite.temps))
                l = droite - gauche - (n - 1) * (court + ecart) if i == self.visite.rang - 1 else court
                self._plein(graphe, Planche._arrondi(None, g, y, l, e, e / 2), "#ffffff", 0.25)
                if part * l > 1:
                    self._plein(graphe, Planche._arrondi(None, g, y, part * l, e, min(e, part * l) / 2), "#ffffff")
                g += l + ecart
        _g.GdipResetWorldTransform(graphe)


# ---------------------------------------------------------------- la visite


class Visite(tk.Toplevel):
    """Une fenêtre invisible qui garde la souris et le clavier, le voile et le guide. `fin()` : la visite a été faite jusqu'au bout. `rang` : l'étape où commencer."""

    def __init__(self, app, fin, rang=0):
        super().__init__(app)
        bruits.preparer_la_visite()
        self.withdraw()
        self.overrideredirect(True)
        self.app, self.px, self.fin, self.etapes = app, app.px, fin, etapes(app)
        self.rang, self.change, self.a_peindre, self.compte = min(rang, len(self.etapes) - 1), False, None, None
        self.voilee = self.onde = self.temps = 0.0  # `temps` : de 0 à 1, puis la visite avance seule
        self.trou = self._milieu()
        self.protocol("WM_DELETE_WINDOW", app.fermer)  # Alt+F4
        for touche in ("<Return>", "<space>", "<Right>"):
            self.bind(touche, lambda _: self.avancer())
        self.bind("<Left>", lambda _: self.avancer(-1))
        self.bind("<Button-1>", lambda e: self._cliquer(*self._ici(e)))
        self.bind("<Button-3>", lambda _: self.guide.parle and self.guide.tout_dire())  # la fin de sa phrase, sans attendre ; jamais la suivante
        self.bind("<Motion>", lambda e: self.guide.survoler(*self._ici(e)))
        self.attributes("-alpha", 0.0)
        self.geometry(f"1x1+{app.winfo_rootx()}+{app.winfo_rooty()}")
        self.deiconify()
        self.update_idletasks()
        self.numero = int(self.frame(), 16)
        _u.SetWindowLongPtrW(self.numero, -8, _u.GetParent(app.winfo_id()))  # elle appartient à la fenêtre, et la suit partout
        self.voile = Voile(app)
        self.guide = Guide(self, self._chez_lui())
        self.guide.place(x=0, y=0, width=1, height=1)
        app.marque.itemconfigure("logo", state="hidden")  # c'est lui qui fait visiter
        self.voile.afficher()
        self.wait_visibility()
        self.grab_set()
        self.focus_force()
        animer(self, "voilee", 1.0, self._montrer_le_voile, LENT)
        self._arriver()

    @property
    def etape(self):
        return self.etapes[self.rang]

    def _ici(self, e):
        return e.x_root - self.app.winfo_rootx(), e.y_root - self.app.winfo_rooty()

    # ------------------------------------------------------------ d'une étape à l'autre

    def avancer(self, sens=1):
        if self.change or self.rang + sens < 0 or not self.guide.pret:
            return
        self._arreter_le_compte()
        if self.rang + sens == len(self.etapes):
            self.change = True
            self.guide.rentrer(self._chez_lui(), self._s_effacer)
            return
        self.rang += sens
        self._arriver()

    def _arriver(self):
        self.change, self.temps = True, 0.0  # changer d'écran laisse passer des clics
        self._ouvrir(self.etape.ecran)
        self.change = False
        self.guide.aller(self._viser(), self.etape.texte)

    def _ouvrir(self, ecran):
        """Sans la transition habituelle : elle passerait par-dessus le voile."""
        horloge = mouvement._horloge(self.app)
        horloge.photographie = True
        try:
            if self.app.ecran != ecran:
                self.app.aller(ecran)
            if ecran == "connexion" and self.app.onglet != "direct":
                self.app.choisir("direct")
            mouvement.peindre(self.app)  # tout de suite : les animations feraient attendre le reste
        finally:
            horloge.photographie = False

    def _s_effacer(self):
        self.app.marque.itemconfigure("logo", state="normal")  # le vrai logo est dessous, au même endroit
        animer(self, "voilee", 0.0, self._montrer_le_voile, 1.4 * LENT, self._finir, lambda t: t * t)

    def _finir(self):
        self.fermer()
        self.fin()

    # ------------------------------------------------------------ elle avance seule

    def compter(self, texte):
        """Le temps de lire, puis la suite. Elle attend si tu regardes une autre fenêtre."""
        duree, vue = LIRE_S + LETTRE_S * len(texte), [0]

        def suivre():
            if not self._regardee():
                mouvement.arreter(self, "temps")
                self.compte = self.after(300, reprendre)
            elif (pas := int(120 * self.temps)) != vue[0]:  # la barre est courte : la redessiner à chaque image ne se verrait pas
                vue[0] = pas
                self._peindre()

        def reprendre():
            self.compte = None
            if not self._regardee():
                self.compte = self.after(300, reprendre)
            elif mouvement.permis(self):
                animer(self, "temps", 1.0, suivre, duree * (1 - self.temps), self.avancer, lambda t: t)
            else:  # sans animations : le même temps, sans la barre
                self.compte = self.after(round(1000 * duree), finir)

        def finir():
            self.compte = None
            if self._regardee():
                self.avancer()
            else:
                self.compte = self.after(300, finir)

        reprendre()

    def _regardee(self):
        return _u.GetForegroundWindow() in (self.numero, _u.GetParent(self.app.winfo_id()))

    def _arreter_le_compte(self):
        mouvement.arreter(self, "temps")
        if self.compte:
            self.after_cancel(self.compte)
            self.compte = None

    # ------------------------------------------------------------ la zone éclairée, et Vigie à côté

    def montre(self):
        """Le milieu de ce qui est éclairé."""
        x, y, l, h, _ = self.trou
        return (x + l / 2, y + h / 2) if l else None

    def _milieu(self):
        return [self.app.winfo_width() / 2, self.app.winfo_height() / 2, 0.0, 0.0, 0.0]

    def _chez_lui(self):
        """La place du logo, dans le menu."""
        e = self.app.marque
        cote = e.winfo_width()
        return e.winfo_rootx() - self.app.winfo_rootx() + cote / 2, e.winfo_rooty() - self.app.winfo_rooty() + cote / 2, cote * (1 + 2 * MARGE_LOGO)

    def _viser(self):
        """La lumière va sur ce dont on parle. Renvoie où Vigie se place : là où elle le cache le moins."""
        app, px, ou = self.app, self.px, self.etape.ou
        large, haut, bord = app.winfo_width(), app.winfo_height(), px(BORD)
        cible = ou and ou(app)
        if cible:
            x, y, tl, th, _ = cible = [float(v) for v in cible]
            l, h, dx, dy = self.guide.place_prise(self.etape.texte)
            sommet, e, places = app.cadre.haut + px(4) if app.cadre else bord, px(ECART), []  # la barre de titre reste libre
            essais = [(x + tl + e, y + th / 2 - h / 2), (x - e - l, y + th / 2 - h / 2), (x + tl / 2 - l / 2, y + th + e), (x + tl / 2 - l / 2, y - e - h)]
            if x > large / 2 and y + th < haut / 4:  # en haut à droite : plutôt dessous
                essais.insert(0, essais.pop(2))
            for gauche, dessus in essais:
                a, b = max(bord, min(gauche, large - bord - l)), max(sommet, min(dessus, haut - bord - h))
                cache = max(0, min(a + l, x + tl) - max(a, x)) * max(0, min(b + h, y + th) - max(b, y))
                places.append((cache, len(places), a + dx, b + dy))
            lieu = (*min(places)[2:], self.guide.image(self.guide.PETIT))
        else:
            cible, lieu = self._milieu(), (large / 2, haut / 2 + px(24), self.guide.image(self.guide.GRAND))
        mouvement.arreter(self, "onde")
        self.onde = 0.0
        if not self.trou[2]:  # rien n'était éclairé : la lumière s'ouvre sur place
            self.trou = [cible[0] + cible[2] / 2, cible[1] + cible[3] / 2, 0.0, 0.0, cible[4]]
        elif not cible[2]:
            x, y, tl, th, r = self.trou
            cible = [x + tl / 2, y + th / 2, 0.0, 0.0, r]
        animer(self, "trou", cible, self._peindre, GLISSER_S, lambda: self._battre(BATTEMENTS), regulier)
        return lieu

    def eclairer(self):
        """Toute la fenêtre sort de l'ombre, depuis son milieu."""
        m = self.px(80)
        animer(self, "trou", [-m, -m, self.app.winfo_width() + 2 * m, self.app.winfo_height() + 2 * m, self.px(200)], self._peindre, 0.9, allure=regulier)

    def _battre(self, fois=1):
        """Une onde part de la zone éclairée : c'est là qu'il faut regarder."""
        if fois and self.trou[2] and mouvement.permis(self):
            self.onde = 0.0
            animer(self, "onde", 1.0, self._peindre, BATTRE_S, lambda: self._battre(fois - 1))

    def _peindre(self):
        """Une seule fois par image, même quand tout bouge ensemble."""
        self.a_peindre = self.a_peindre or self.after_idle(self._dessiner)

    def _dessiner(self):
        self.a_peindre = None
        self.voile.dessiner(self.trou, self.onde, self.guide)
        self._montrer_le_voile()

    def _montrer_le_voile(self):
        self.voile.montrer(self.voilee)

    def _cliquer(self, a, b):
        """Seuls les boutons font avancer ; à côté, la lumière se rappelle à toi."""
        self.focus_force()
        bouton = self.guide.bouton_sous(a, b)
        if bouton == "retour":
            self.avancer(-1)
        elif bouton:
            self.avancer()
        elif not mouvement.en_route(self, "onde"):
            self._battre()

    # ------------------------------------------------------------ la fenêtre dessous

    def suivre(self):
        """La fenêtre a bougé, ou changé de taille."""
        if (self.app.winfo_width(), self.app.winfo_height()) == (self.voile.l, self.voile.h):
            self._montrer_le_voile()
            return
        self.voile.fermer()
        self.voile = Voile(self.app)
        self._peindre()
        self.voile.afficher()
        self.app.after_idle(self._se_replacer)  # la page a fini de se ranger

    def _se_replacer(self):
        if self.voile.fenetre and not self.change:
            lieu = [float(v) for v in self._viser()]
            if self.guide.rang < 0:  # il volait : il repart vers la bonne place
                self.guide.aller(lieu, self.etape.texte)
            elif self.guide.content:
                self.guide.suivante()
            else:
                animer(self.guide, "lieu", lieu, self._peindre, NORMAL)

    def fermer(self):
        """Tout de suite, sans animation."""
        for nom in ("voilee", "trou", "onde"):
            mouvement.arreter(self, nom)
        self._arreter_le_compte()
        if self.guide.content:  # coupé en plein vol
            bruits.taire()
        if self.a_peindre:
            self.after_cancel(self.a_peindre)
        self.app.marque.itemconfigure("logo", state="normal")
        self.voile.fermer()
        self.destroy()
