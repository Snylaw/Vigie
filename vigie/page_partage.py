"""Écran Son, « Partage Discord » : le son d'une appli à un volume pour toi, à un autre pour ceux qui regardent ton partage."""

import threading
import tkinter as tk

import partage
from dessin import FOND, Bouton, Flot, LeLien, lier
from page_son import Glissiere

RELIRE_MS, SUIVRE_MS, GARDER_MS = 3000, 80, 500  # les applis ouvertes ; ce qu'un fil prépare ; après le dernier geste
APPLIS_MAX = 8
UN_INSTANT = "Un instant…"
SEPARER, REMETTRE = "Séparer le son", "Remettre comme avant"


class PagePartage(tk.Frame):
    def __init__(self, page):
        super().__init__(page, bg=FOND)
        self.page, self.app, self.px = page, page.app, page.px
        app, px = page.app, page.px
        self.applis, self.libres, self.sept = None, [], False  # None : pas encore lues ; `sept` : le casque est en 5.1 ou en 7.1
        self.chemin = self.libre = None
        self.toi, self.autres = 100, 100
        self.visible, self.travail, self.lecture, self.minuteurs = False, False, None, {}

        z = tk.Frame(self, bg=FOND)
        z.pack(fill="both", expand=True, padx=px(28))
        app.texte(z, "Ce que tu partages sur Discord", 10, couleur="doux").pack(fill="x", pady=(0, px(8)))
        self.choix = Flot(z, px, self._choisir)
        self.choix.pack(fill="x")
        self.rien = app.texte(z, "", 10)
        self.rien.pack(fill="x")

        self.volumes = tk.Frame(z, bg=FOND)
        self.volumes.pack(fill="x", pady=(px(8), 0))
        self.glissieres, self.dits = {}, {}
        for rang, (qui, titre, detail) in enumerate((("toi", "Toi", "ce que tu entends"), ("autres", "Les autres", "ce que tes potes entendent"))):
            noms = tk.Frame(self.volumes, bg=FOND)
            noms.grid(row=rang, column=0, sticky="w", pady=px(8), padx=(0, px(18)))
            app.texte(noms, titre, 13, True).pack(anchor="w")
            app.texte(noms, detail, 9, couleur="doux").pack(anchor="w")
            self.glissieres[qui] = Glissiere(self.volumes, px, lambda v, qui=qui: self._regler(qui, v), bas=0, haut=100, longueur=420, pas=5)
            self.glissieres[qui].grid(row=rang, column=1, sticky="w")
            self.dits[qui] = app.grand(self.volumes, "", 17)
            self.dits[qui].grid(row=rang, column=2, sticky="w", padx=(px(12), 0))

        ligne = tk.Frame(z, bg=FOND)
        ligne.pack(fill="x", pady=(px(18), 0))
        self.bouton = Bouton(ligne, px, SEPARER, self._basculer, principal=True)
        self.bouton.pack(side="left")
        self.phrase = app.texte(ligne, "", 10)
        self.phrase.pack(side="left", fill="x", expand=True, padx=(px(16), 0))
        self.passe = tk.Frame(z, bg=FOND)
        self.passe.pack(fill="x", pady=(px(18), 0))
        self.par = app.texte(self.passe, "", 9, couleur="doux")
        self.par.pack(side="left")
        self.autre = LeLien(self.passe, px, "En prendre une autre", self._montrer_les_sorties, "doux")
        self.sorties = Flot(z, px, self._prendre)
        self.savoir = app.texte(z, "", 9, couleur="doux")
        self.savoir.pack(fill="x", pady=(px(10), px(16)))
        for x in (self.rien, self.phrase, self.savoir):
            x.bind("<Configure>", lambda e: e.widget.configure(wraplength=e.width))

    # ------------------------------------------------------------ ce qui se montre

    @property
    def partage(self):
        return self.app.ouvrir_partage()

    @property
    def appli(self):
        return next((a for a in self.applis or () if a.chemin.lower() == self.chemin), None)

    @property
    def nom(self):
        return self.appli.nom if self.appli else partage.nommer(self.chemin) if self.chemin else ""

    def montrer(self):
        self.visible = True
        if self.chemin is None and (dernier := self.page.choix.partage):
            self.chemin, self.toi, self.autres = dernier[0], round(100 * dernier[1]), round(100 * dernier[2])
        self.dire_l_etat()
        self._lire()

    def liberer(self):
        self.visible = False
        for x in self.minuteurs.values():
            self.after_cancel(x)
        if "garder" in self.minuteurs:
            self._garder()
        self.minuteurs = {}

    def _dans(self, delai, quoi, action):
        """Une seule attente à la fois pour chaque chose."""
        if quoi in self.minuteurs:
            self.after_cancel(self.minuteurs[quoi])
        self.minuteurs[quoi] = self.after(delai, action)

    def _lire(self):
        """Les applis et les sorties, dans un fil à part : Windows peut être lent à répondre."""
        if not self.lecture:
            lu = []
            self.lecture = threading.Thread(target=lambda: lu.append(partage.regarder()), daemon=True), lu
            self.lecture[0].start()
        self._dans(SUIVRE_MS, "lire", self._lues)

    def _lues(self):
        fil, lu = self.lecture
        if fil.is_alive():
            self._dans(SUIVRE_MS, "lire", self._lues)
            return
        self.lecture = None
        self.applis, libres, self.sept = lu[0] if lu else ([], [], False)
        if not self.partage.en_cours:  # pendant un partage, la sortie empruntée ne paraît plus libre
            self.libres = libres
            if not any(s.ident == self.libre for s in libres):
                self.libre = libres[0].ident if libres else None
        if self.chemin is None and self.applis and self.applis[0].jeu:
            self._viser(self.applis[0])
        self.dire_l_etat()
        self._dans(RELIRE_MS, "lire", self._lire)

    def dire_l_etat(self):
        p, nom = self.partage, self.nom
        proposees = [(a.nom, a.chemin.lower() == self.chemin, a.chemin.lower()) for a in (self.applis or ())[:APPLIS_MAX]]
        if self.chemin and not any(x[1] for x in proposees):
            proposees.insert(0, (nom, True, self.chemin))
        self.choix.montrer(proposees)
        self.rien.configure(text="" if proposees else UN_INSTANT if self.applis is None else lier("Aucune appli ne joue de son. Lance ton jeu : il apparaîtra ici."))
        for qui in ("toi", "autres"):
            self.glissieres[qui].montrer(getattr(self, qui))
            self.dits[qui].configure(text=f"{getattr(self, qui)} %")
        titre, couleur, phrase = self._phrase(p, nom)
        self.page.champ.dire("Ton partage", f"{nom} · toi {self.toi} %, les autres {self.autres} %" if p.en_cours else "Un volume pour toi, un autre pour ceux qui regardent", "doux")
        self.phrase.configure(text=lier(f"{titre} {phrase}".strip()), fg=self.app.c[couleur])
        possible = bool(p.en_cours or (self.chemin and self.libre))
        self.bouton.principal = not p.en_cours
        self.bouton.activer(possible and not self.travail, UN_INSTANT if self.travail else REMETTRE if p.en_cours else SEPARER)
        self._dire_la_sortie(p)
        self.savoir.configure(text=lier(self._bon_a_savoir()))

    def _phrase(self, p, nom):
        """(ce qui se passe, sa couleur, quoi faire)."""
        if self.travail:
            return "", "doux", ""
        if p.en_cours:
            return {
                "marche": (f"C'est séparé : tu entends {nom} à {self.toi} %, tes potes à {self.autres} %.", "ok", ""),
                "silence": (f"C'est prêt : {nom} ne joue rien pour l'instant.", "doux", ""),
                "fermee": (f"{nom} est fermé.", "doux", "Relance-le, tes deux volumes reviendront tout seuls."),
                "relance": (f"{nom} joue encore à l'ancien endroit.", "alerte", "Ferme-le et relance-le une fois. S'il ne suit toujours pas, remets sa sortie audio sur « par défaut » dans ses options."),
                "sans_casque": ("Je ne trouve plus ton casque.", "alerte", "Ça reprendra dès qu'il sera rebranché."),
            }.get(p.etat, ("", "doux", UN_INSTANT))
        if p.etat == "panne":
            return "Ça n'a pas marché : le son est remis comme avant.", "panne", "Un autre logiciel réserve peut-être ton casque pour lui seul."
        if attendent := p.en_attente:
            return f"Quand tu rouvriras {' et '.join(attendent)}, son volume redeviendra normal.", "doux", "Garde Vigie ouverte jusque-là, même fenêtre fermée."
        if self.applis is not None and not self.libre:
            return "Il manque une deuxième sortie audio que tu n'écoutes pas.", "alerte", ""
        return "", "doux", ""

    def _dire_la_sortie(self, p):
        nom = next((s.nom for s in self.libres if s.ident == self.libre), "")
        self.par.configure(text=f"Le jeu {'passe' if p.en_cours else 'passera'} par « {nom} », que tu n'écoutes pas." if nom else "")
        if len(self.libres) > 1 and not p.en_cours:
            self.autre.pack(side="left", padx=(self.px(10), 0))
        else:
            self.autre.pack_forget()
            self.sorties.pack_forget()

    def _bon_a_savoir(self):
        if self.applis is not None and not self.libre and not self.partage.en_cours:
            return "Une prise optique ou le son d'un écran suffit, même sans rien de branché derrière : ce PC n'en a pas de libre.\n\nSans elle, tu peux déjà t'en approcher : laisse le jeu à 100 % dans le mélangeur de Windows, baisse le volume de ton casque, puis remonte tes potes dans Discord avec un clic droit sur leur nom."
        casque = "Ton casque est en 7.1 : sans cette séparation, Discord n'envoie à tes potes qu'un cinquième du son du jeu. " if self.sept else ""
        return f"{casque}Pendant ce temps, tu entends le jeu en stéréo, avec 2 centièmes de seconde de retard. Le reste du PC ne change pas, Discord non plus."

    # ------------------------------------------------------------ choisir et régler

    def _viser(self, a):
        """Elle garde son volume du moment, et les autres l'entendent en entier."""
        self.chemin, self.toi, self.autres = a.chemin.lower(), round(100 * a.volume), 100

    def _choisir(self, chemin):
        if chemin == self.chemin or self.travail:
            return
        dernier = self.page.choix.partage
        if dernier and dernier[0] == chemin:
            self.chemin, self.toi, self.autres = chemin, round(100 * dernier[1]), round(100 * dernier[2])
        elif a := next((a for a in self.applis or () if a.chemin.lower() == chemin), None):
            self._viser(a)
        if self.partage.en_cours:
            self._commencer()
        self.dire_l_etat()

    def _regler(self, qui, valeur):
        setattr(self, qui, valeur)
        if self.partage.en_cours:
            self.partage.regler(self.toi / 100, self.autres / 100)
        self._dans(GARDER_MS, "garder", self._garder)
        self.dire_l_etat()

    def _garder(self):
        self.minuteurs.pop("garder", None)
        if self.chemin:
            self.page.choix.partage = [self.chemin, self.toi / 100, self.autres / 100]
            self.page.choix.garder()

    def _montrer_les_sorties(self):
        if self.sorties.winfo_manager():
            self.sorties.pack_forget()
            return
        self.sorties.montrer([(s.nom, s.ident == self.libre, s.ident) for s in self.libres])
        self.sorties.pack(fill="x", pady=(self.px(8), 0), after=self.passe)

    def _prendre(self, ident):
        self.libre = ident
        self.sorties.pack_forget()
        self.dire_l_etat()

    # ------------------------------------------------------------ séparer et remettre

    def _basculer(self):
        if self.partage.en_cours:
            self._faire(self.partage.arreter)
        else:
            self._commencer()

    def _commencer(self):
        self._garder()
        appli = next((a.chemin for a in self.applis or () if a.chemin.lower() == self.chemin), self.chemin)
        self._faire(lambda: self.partage.commencer(appli, self.libre, self.toi / 100, self.autres / 100))

    def _faire(self, action):
        """Une demi-seconde de travail : pas dans le fil de la fenêtre, elle se figerait."""
        self.travail = True
        fil = threading.Thread(target=action, daemon=True)
        fil.start()
        self._attendre(fil)
        self.dire_l_etat()

    def _attendre(self, fil):
        if fil.is_alive():
            self.after(SUIVRE_MS, lambda: self._attendre(fil))
            return
        self.travail = False
        self.dire_l_etat()
