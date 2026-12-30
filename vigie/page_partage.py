"""Écran Son, « Partage Discord » : un volume pour toi, un autre pour ceux qui regardent, dès que tu partages quelque chose."""

import threading
import tkinter as tk

import partage
from dessin import FOND, Bouton, Flot, LeLien, lier
from page_son import Glissiere

RELIRE_MS, SUIVRE_MS, GARDER_MS = 1000, 80, 500  # les sorties et le volume de Windows ; ce qu'un fil prépare ; après le dernier geste
ACTIVER, COUPER = "Activer", "Désactiver"
PAR_DEFAUT = "Si ça ne suffit pas, remets sa sortie audio sur « par défaut » dans ses options."


class PagePartage(tk.Frame):
    def __init__(self, page):
        super().__init__(page, bg=FOND)
        self.page, self.app, self.px = page, page.app, page.px
        app, px = page.app, page.px
        self.vue = None  # partage.Vue ; None : pas encore lue
        self.libre, self.voulue = None, None  # la sortie empruntée ; celle que l'utilisateur a choisie, s'il l'a fait
        self.toi, self.autres = 100, 100
        self.visible, self.lecture, self.minuteurs = False, None, {}

        z = tk.Frame(self, bg=FOND)
        z.pack(fill="both", expand=True, padx=px(28))
        self.volumes = tk.Frame(z, bg=FOND)
        self.volumes.pack(fill="x")
        self.glissieres, self.dits, self.details = {}, {}, {}
        for rang, (qui, titre) in enumerate((("toi", "Toi"), ("autres", "Les autres"))):
            noms = tk.Frame(self.volumes, bg=FOND)
            noms.grid(row=rang, column=0, sticky="w", pady=px(8), padx=(0, px(18)))
            app.texte(noms, titre, 13, True).pack(anchor="w")
            self.details[qui] = app.texte(noms, "", 9, couleur="doux")
            self.details[qui].pack(anchor="w")
            self.glissieres[qui] = Glissiere(self.volumes, px, lambda v, qui=qui: self._regler(qui, v), bas=0, haut=100, longueur=340, pas=5)
            self.glissieres[qui].grid(row=rang, column=1, sticky="w")
            self.dits[qui] = app.grand(self.volumes, "", 17)
            self.dits[qui].grid(row=rang, column=2, sticky="w", padx=(px(12), 0))
        self.volumes.columnconfigure(0, minsize=px(220))  # le volume de Windows change de largeur : les curseurs, non

        ligne = tk.Frame(z, bg=FOND)
        ligne.pack(fill="x", pady=(px(18), 0))
        self.bouton = Bouton(ligne, px, ACTIVER, self._basculer, principal=True)
        self.bouton.pack(side="left")
        self.phrase = app.texte(ligne, "", 10)
        self.phrase.pack(side="left", fill="x", expand=True, padx=(px(16), 0))
        self.passe = tk.Frame(z, bg=FOND)
        self.passe.pack(fill="x", pady=(px(18), 0))
        self.par = app.texte(self.passe, "", 9, couleur="doux")
        self.par.pack(side="left")
        self.autre = LeLien(self.passe, px, "Choisir une autre sortie", self._montrer_les_sorties, "doux")
        self.sorties = Flot(z, px, self._prendre)
        self.savoir = app.texte(z, "", 9, couleur="doux")
        self.savoir.pack(fill="x", pady=(px(10), px(16)))
        for x in (self.phrase, self.savoir):
            x.bind("<Configure>", lambda e: e.widget.configure(wraplength=e.width))

    # ------------------------------------------------------------ ce qui se montre

    @property
    def partage(self):
        return self.app.ouvrir_partage()

    def montrer(self):
        if not self.visible and (dernier := self.page.choix.partage):
            self.toi, self.autres, self.voulue = round(100 * dernier[1]), round(100 * dernier[2]), dernier[3]
        self.visible = True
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
        """Dans un fil à part : Windows peut être lent à répondre."""
        if not self.lecture:
            lu = []
            self.lecture = threading.Thread(target=lambda: lu.append(partage.regarder()), daemon=True), lu
            self.lecture[0].start()
        self._dans(SUIVRE_MS, "lire", self._lue)

    def _lue(self):
        fil, lu = self.lecture
        if fil.is_alive():
            self._dans(SUIVRE_MS, "lire", self._lue)
            return
        self.lecture = None
        if lu:
            if self.partage.en_cours and self.vue:  # la sortie empruntée ne paraît plus libre
                lu[0] = lu[0]._replace(libres=self.vue.libres)
            self.vue = lu[0]
            libres = [s.ident for s in self.vue.libres]
            self.libre = self.voulue if self.voulue in libres else libres[0] if libres else None
        self.dire_l_etat()
        self._dans(RELIRE_MS, "lire", self._lire)

    def dire_l_etat(self):
        p, vue = self.partage, self.vue
        for qui in ("toi", "autres"):
            self.glissieres[qui].montrer(getattr(self, qui))
            self.dits[qui].configure(text=f"{getattr(self, qui)} %")
        volume = "" if not vue or vue.volume is None else f" ({round(100 * vue.volume)} %)"
        self.details["toi"].configure(text=f"100 % = ton volume Windows{volume}")
        self.details["autres"].configure(text="100 % = le son en entier")
        self.page.champ.dire("Ton partage", "Un volume pour toi, un autre pour ceux qui regardent", "doux")
        titre, couleur, phrase = self._phrase(p)
        self.phrase.configure(text=lier(f"{titre} {phrase}".strip()), fg=self.app.c[couleur])
        self.bouton.principal = not p.actif
        self.bouton.activer(bool(p.actif or self.libre), COUPER if p.actif else ACTIVER)
        self._dire_la_sortie(p)
        self.savoir.configure(text=lier(self._bon_a_savoir()))

    def _phrase(self, p):
        """(ce qui se passe, sa couleur, quoi faire)."""
        if p.en_cours:
            return {
                "marche": (f"Tu partages : tu entends à {self.toi} %, tes potes à {self.autres} %.", "ok", ""),
                "silence": ("Tu partages, mais rien ne joue de son pour l'instant.", "doux", ""),
                "relance": (f"Le son de {partage.nom_lisible(p.appli)} n'est pas passé dans le partage.", "alerte", f"Si c'est ce que tu partages, ferme-le et relance-le une fois. {PAR_DEFAUT}"),
                "sans_casque": ("Vigie ne trouve plus ton casque.", "alerte", "Ça reprendra dès qu'il sera rebranché."),
            }.get(p.etat, ("Un instant…", "doux", ""))
        if p.actif and p.etat == partage.PANNE:
            return "Ça n'a pas marché : le son est remis comme avant.", "panne", "Un autre logiciel réserve peut-être ton casque pour lui seul. Vigie réessaiera à ton prochain partage."
        if attendent := p.en_attente:
            return f"Quand tu rouvriras {' et '.join(attendent)}, son volume redeviendra normal.", "doux", "Si tu quittes Vigie avant et que tu ne l'entends plus, rouvre Vigie : le son revient aussitôt."
        if self.vue and not self.libre:
            return "Il manque une deuxième sortie audio que tu n'écoutes pas.", "alerte", ""
        if p.actif:
            return "C'est prêt.", "ok", f"Partage {'ton jeu ou ton écran' if not self.vue or self.vue.applis else 'ton écran entier'} sur Discord : ça se mettra en route tout seul."
        return "Active-le une fois : ensuite, ça se met en route tout seul à chaque partage sur Discord.", "doux", ""

    def _dire_la_sortie(self, p):
        libres = self.vue.libres if self.vue else []
        nom = next((s.nom for s in libres if s.ident == self.libre), "")
        self.par.configure(text=f"Le son partagé {'passe' if p.en_cours else 'passera'} par « {nom} », que tu n'écoutes pas." if nom else "")
        if len(libres) > 1 and not p.en_cours:
            self.autre.pack(side="left", padx=(self.px(10), 0))
        else:
            self.autre.pack_forget()
            self.sorties.pack_forget()

    def _bon_a_savoir(self):
        if not self.vue:
            return ""
        if not self.libre and not self.partage.en_cours:
            return "Une prise optique ou le son d'un écran suffit, même sans rien de branché derrière : ce PC n'en a pas de libre.\n\nSans elle, tu peux déjà t'en approcher : laisse le jeu à 100 % dans le mélangeur de Windows, baisse le volume de ton casque, puis remonte tes potes dans Discord avec un clic droit sur leur nom."
        casque = "Ton casque est en 7.1 : sans Vigie, Discord n'envoie à tes potes qu'un cinquième du son. " if self.vue.sept else ""
        applis = "" if self.vue.applis else "\n\nSur ce Windows, Vigie ne voit que les partages de l'écran entier."
        return f"{casque}Le temps d'un partage, tu entends tes jeux et tes applis en stéréo, avec 2 centièmes de seconde de retard. Discord ne change pas.\n\nSi tu partages l'écran entier, tes enregistrements (ShadowPlay, OBS…) peuvent perdre le son du jeu pendant ce temps.{applis}"

    # ------------------------------------------------------------ régler

    def _regler(self, qui, valeur):
        setattr(self, qui, valeur)
        self.partage.regler(self.toi / 100, self.autres / 100)
        self._dans(GARDER_MS, "garder", self._garder)
        self.dire_l_etat()

    def _garder(self):
        self.minuteurs.pop("garder", None)
        self.page.choix.partage = [self.partage.actif, self.toi / 100, self.autres / 100, self.voulue]
        self.page.choix.garder()

    def _basculer(self):
        if self.partage.actif:
            self.partage.couper()
        else:
            self._activer()
        self._garder()
        self.dire_l_etat()

    def _activer(self):
        self.partage.activer(self.toi / 100, self.autres / 100, self.voulue)

    def _montrer_les_sorties(self):
        if self.sorties.winfo_manager():
            self.sorties.pack_forget()
            return
        self.sorties.montrer([(s.nom, s.ident == self.libre, s.ident) for s in self.vue.libres])
        self.sorties.pack(fill="x", pady=(self.px(8), 0), after=self.passe)

    def _prendre(self, ident):
        self.libre = self.voulue = ident
        self.sorties.pack_forget()
        if self.partage.actif:
            self._activer()
        self._garder()
        self.dire_l_etat()
