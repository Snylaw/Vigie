"""Ce que l'écran Composants dit et ce qu'on y fait, sans rien dessiner : page_config.py n'a plus qu'à le montrer.

Le volet de droite est une suite de Carte, Ligne, Legende, Pilules et Lien. Chacun porte une action, un tuple que
la page rend tel quel à agir() quand on clique dessus.
"""

import json
from collections import namedtuple
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

import pieces
from composants import PORTABLE, TOUR
from configurateur import FROID, JUSTE, VALEUR, Configurateur, a_chercher
from performances import CHAUD, FIL, GPU, LIBRE, MEMOIRE, PLAFOND, PROCESSEUR, VRAM

FICHIER = "config.json"
BOUTIQUE = "https://www.idealo.fr/prechcat.html?q="
SOURCE = "https://github.com/buildcores/buildcores-open-db"
COURTES = 6  # cartes graphiques montrées avant « Voir les autres »

FREIN, NEUF, INCONNU, FIXE = "frein", "neuf", "inconnu", "fixe"  # `FIXE` : ne se change pas sur ce PC
Zone = namedtuple("Zone", "titre valeur part etat")  # `part` : % rempli, ou None ; `etat` : « » ou l'un des quatre
Volet = namedtuple("Volet", "titre note retour blocs")  # `note` : à droite du titre s'il n'y a pas de `retour`, sinon dessous
Carte = namedtuple("Carte", "nom conseil prix detail textes barre choisie action lignes")  # `barre` : (avant, après) en part de la plus longue ; `lignes` : [(nom, prix, action)]
Ligne = namedtuple("Ligne", "nom detail prix choisie action boutique", defaults=[None])
Legende = namedtuple("Legende", "texte")
Pilules = namedtuple("Pilules", "choix")  # [(texte, choisie, action)]
Lien = namedtuple("Lien", "texte action")
Recherche = namedtuple("Recherche", "texte")
PIECES = ("cpu", "gpu", "ram", "ssd")  # ce qui se choisit ; la carte mère, l'alimentation et le ventirad suivent

VENTIRADS = {"origine": "D'origine", "grand": "Grand ventirad", "eau": "Refroidissement à eau"}
WATTS = (450, 550, 650, 750, 850, 1000)
# Quoi faire sans rien acheter, selon ce qui freine le jeu.
GRATUIT = {
    FIL: "baisse les ombres et la distance d'affichage.",
    PROCESSEUR: "ferme ce qui tourne à côté pendant que tu joues.",
    GPU: "baisse la qualité graphique d'un cran.",
    VRAM: "baisse la qualité des textures.",
    MEMOIRE: "ferme des programmes et des onglets avant de jouer.",
    CHAUD: "dépoussière ton PC, il ralentit pour se protéger.",
}


# ---------------------------------------------------------------- mots


def euros(n):
    return f"{n:,}".replace(",", "\u202f") + "\u00a0€"


def nombre(x):
    """« 8 », « 2,5 »."""
    return f"{round(x, 1):g}".replace(".", ",")


def taille(octets):
    go = octets / 1e9
    return f"{nombre(go / 1000)} To" if go >= 950 else f"{round(go)} Go"


def arrondi(images, avant=0):
    x = 5 * round(images / 5)
    return x if x > avant else round(images)


def fois(rapport, environ="environ"):
    if rapport >= 5:
        return "au moins 5 fois plus d'images"
    if rapport >= 1.9:
        return f"{environ} {nombre(round(2 * rapport) / 2)} fois plus d'images"
    return f"{environ} {5 * round(20 * (rapport - 1))} % d'images en plus"


def court_cpu(nom):
    """Ce qui tient dans le cadran : « 5800X3D », « R5 3600 », « i5-12400F », « Ultra 265K »."""
    mots = nom.split()
    if mots[0] == "Ryzen" and len(mots) > 2:
        return mots[-1] if len(mots[-1]) > 4 else f"R{mots[1]} {mots[-1]}"
    if nom.startswith("Core Ultra"):
        return f"Ultra {mots[3]}"
    return " ".join(mots[1:] or mots)[:12]


def court_gpu(nom):
    return " ".join(x for x in nom.split() if x not in ("GeForce", "Radeon", "Graphics", "Laptop", "GPU")) or nom


def _liste(noms):
    return noms[0] if len(noms) == 1 else f"{', '.join(noms[:-1])} et {noms[-1]}"


# ---------------------------------------------------------------- ce qui est gardé


def _choix_lisible(x):
    return isinstance(x, dict) and all(k in PIECES and isinstance(v, str) for k, v in x.items())


def lire(dossier):
    """{"infos": ce que l'utilisateur a dit de son PC, "configs": celles qu'il a enregistrées, "choix": celui qu'il avait à l'écran}."""
    try:
        x = json.loads((Path(dossier) / FICHIER).read_text("utf-8"))
        infos, configs, choix = x.get("infos"), x.get("configs"), x.get("choix")
    except (OSError, ValueError, AttributeError):
        infos = configs = choix = None
    infos = infos if isinstance(infos, dict) else {}
    boitier = infos.get("boitier")
    justes = {
        "alimentation": infos.get("alimentation") in WATTS,
        "ventirad": isinstance(infos.get("ventirad"), str) and infos["ventirad"] in VENTIRADS,
        "boitier": isinstance(boitier, list) and len(boitier) == 3 and isinstance(boitier[0], str) and all(m is None or isinstance(m, int) for m in boitier[1:]),
    }
    bonnes = [c for c in configs if isinstance(c, dict) and _choix_lisible(c.get("choix")) and isinstance(c.get("prix"), int) and isinstance(c.get("nom"), str)] if isinstance(configs, list) else []
    return {"infos": {k: infos[k] for k, juste in justes.items() if juste}, "configs": bonnes, "choix": choix if _choix_lisible(choix) else {}}


def ecrire(dossier, garde):
    chemin = Path(dossier) / FICHIER
    neuf = chemin.with_suffix(".tmp")
    neuf.write_text(json.dumps(garde, ensure_ascii=False, indent=1), "utf-8")
    neuf.replace(chemin)


# ---------------------------------------------------------------- écran


class Atelier:
    def __init__(self, catalogue, pc, jeux, garde, dossier, vue=""):
        self.garde, self.dossier = garde, dossier
        self.pc, self.jeux = pc, jeux
        self.calcul = Configurateur(catalogue, pc, jeux, garde["infos"])
        self.choix, self.vue, self.cherche, self.tout = self.calcul.valable(garde["choix"]), vue, "", False
        self._ranger()
        self.frein = self.calcul.frein()
        self.vedette = self.frein or next(iter(jeux), None)  # le jeu qui sert d'exemple partout
        self._idees = None

    @property
    def infos(self):
        return self.garde["infos"]

    @property
    def idees(self):
        if self._idees is None:
            self._idees = self.calcul.idees()
        return self._idees

    def _marque(self):
        return self.pc.mere.marque or "ta marque"

    def _date(self):
        a, m, j = self.calcul.catalogue.releve.split("-")
        return f"{j}/{m}" if a == str(datetime.now().year) else f"{j}/{m}/{a}"

    # -------- en-tête

    def entete(self):
        """(titre, phrase, « » ou « alerte »)."""
        j, f = self.vedette, self.frein
        if j is None:
            return "Voici ton PC", "Joue au moins 2 minutes avec Vigie ouverte : elle te dira quelle pièce changer en premier.", ""
        heures = sum(x.heures for x in self.jeux)
        dit = [f"D'après tes {round(heures)} h de jeu." if heures >= 1.5 else f"D'après tes {max(1, round(60 * heures))} min de jeu."]
        if f is None:
            if j.limite in (PLAFOND, LIBRE):
                dit.append(f"{j.nom} est déjà à son maximum : une pièce plus puissante n'y changerait rien." if j.limite == PLAFOND else f"Dans {j.nom}, ton PC a de la marge.")
            else:
                dit.append(f"{j.nom} dépasse déjà les {self.calcul.hz} images par seconde que ton écran sait montrer.")
            return "Rien ne freine tes jeux", " ".join(dit), ""
        doute = " sans doute" if f.images is None and f.limite == FIL else ""
        if f.limite in (FIL, PROCESSEUR):
            titre = f"Ton processeur freine{doute} {f.nom}"
            ici = self.calcul.processeurs()[0][1] if self.pc.forme == TOUR else []
            if self.pc.forme != TOUR:
                dit.append(f"Sur {self._genre()}, il ne se change pas.")
            elif ici and ici[-1].puissance >= 1.15 * (self.pc.cpu.puissance or 0 if self.pc.cpu else 0):
                dit.append(f"{self._marque()} en a peut-être prévu un meilleur pour ta carte mère." if self.pc.mere.fermee else "Ta carte mère en accepte un bien meilleur : une seule pièce à changer.")
            else:
                dit.append("Il n'y a pas mieux pour ta carte mère." if self._vivante() else "Plus aucun processeur neuf ne va sur ta carte mère.")
        elif f.limite == GPU and self._integree():
            titre = "Il manque une carte graphique à ton PC"
            dit.append(f"C'est le processeur qui dessine {f.nom}" + (f", à {round(f.images)} images par seconde." if f.images else "."))
        elif f.limite == GPU:
            titre = f"Ta carte graphique freine {f.nom}"
            dit.append("Elle est à fond" + (f", à {round(f.images)} images par seconde." if f.images else "."))
        elif f.limite == VRAM:
            titre, _ = f"Ta carte graphique manque de mémoire dans {f.nom}", dit.append(f"Ses {self.pc.gpu_go} Go sont pleins.")
        elif f.limite == MEMOIRE:
            titre, _ = f"Ton PC manque de mémoire dans {f.nom}", dit.append(f"Ses {nombre(self.pc.memoire.go)} Go sont pleins : Windows passe alors par le disque, bien plus lent.")
        else:
            titre, _ = f"Ton PC chauffe trop dans {f.nom}", dit.append("Il ralentit pour se protéger : dépoussière-le avant d'acheter quoi que ce soit.")
        if finis := [x.nom for x in self.jeux[:4] if x.limite == PLAFOND]:
            dit.append(f"{_liste(finis[:2])} {'est' if len(finis) == 1 else 'sont'} déjà au maximum.")
        return titre, " ".join(dit), "alerte"

    def _vivante(self):
        """Se vend-il encore des processeurs neufs pour sa carte mère ?"""
        return self.pc.cpu is not None and any(x.prix and x.prise == self.pc.cpu.prise for x in self.calcul.catalogue.cpu.values())

    def _genre(self):
        return "un PC portable" if self.pc.forme == PORTABLE else "un mini PC"

    # -------- plan

    def zones(self):
        """{pièce: Zone}. Sur un portable, l'alimentation, le boîtier et le ventirad n'y sont pas."""
        c, pc, f = self.calcul, self.pc, self.frein
        cpu, gpu, achats = c.cpu(self.choix), c.gpu(self.choix), {a.zone: a for a in c.achats(self.choix)}
        e = self.vedette and c.effet(self.vedette, self.choix)
        limite = f.limite if f else None
        etat = lambda zone, freine=False: NEUF if zone in achats else FREIN if freine else ""
        fixe = "" if pc.forme == TOUR else FIXE
        freine_cpu, freine_gpu = limite in (FIL, PROCESSEUR), limite in (GPU, VRAM, CHAUD)
        pic = max((j.memoire for j in self.jeux), default=0) / 100 * pc.memoire.go
        go = c.go(self.choix)
        x = {
            "cpu": Zone("Processeur", court_cpu(cpu.nom if cpu else pc.cpu_nom), e and min(100, round(e.part_cpu)), etat("cpu", freine_cpu) or fixe),
            "gpu": Zone("Carte graphique", court_gpu(gpu.nom if gpu else pc.gpu_nom) if gpu or not self._integree() else "Celle du processeur", e and min(99, round(e.part_gpu)), etat("gpu", freine_gpu) or fixe),
            "ram": Zone("Mémoire", f"{nombre(go)} Go", min(100, round(100 * pic / go)) if go and pic else None, etat("ram", limite == MEMOIRE)),
            "ssd": Zone("Disques", self._disques(achats), None, NEUF if "ssd" in achats else ""),
        }
        if pc.forme == TOUR:
            mere = c.cpu(self.choix) and c.carte_neuve(c.cpu(self.choix))
            x |= {
                "cm": Zone("Carte mère", achats["cm"].nom.removeprefix("Carte mère ").split()[0] if mere else pc.mere.chipset or pc.mere.marque, None, etat("cm")),
                "psu": Zone("Alimentation", achats["psu"].nom.removeprefix("Alimentation de ") if "psu" in achats else f"{self.infos['alimentation']} W" if "alimentation" in self.infos else "À préciser", None, etat("psu") or ("" if "alimentation" in self.infos else INCONNU)),
                "boi": Zone("Boîtier", self.infos["boitier"][0] if "boitier" in self.infos else "À préciser", None, "" if "boitier" in self.infos else INCONNU),
                "ven": Zone("Ventirad", "Ventirad neuf" if "ven" in achats else {"origine": "Ventirad d'origine"}.get(v := self.infos.get("ventirad"), VENTIRADS.get(v, "Ventirad ?")), None, etat("ven") or ("" if v else INCONNU)),
            }
        return x

    def places(self):
        """Les emplacements de mémoire du plan : lesquels sont pleins, après ce choix."""
        c, siennes, voulue = self.calcul, self.pc.memoire.places, self.choix.get("ram", "")
        cpu = c.cpu(self.choix)
        neuve = cpu and c.carte_neuve(cpu)
        paire = lambda n: [True] * n if n < 4 else [False, True, False, True]
        if neuve and not c.garde_memoire(neuve[1]):
            return paire(2 if self.pc.mere.mini else 4)
        if not siennes:
            return paire(4)
        if voulue.startswith("+"):
            pleins, a_poser = [bool(x) for x in siennes[:4]], 1 if sum(1 for x in siennes if x) == 1 else 2
            for i in [i for i, x in enumerate(pleins) if not x][:a_poser]:
                pleins[i] = True
            return pleins
        return paire(min(4, len(siennes))) if c.go(self.choix) != self.pc.memoire.go else [bool(x) for x in siennes[:4]]

    def _disques(self, achats):
        """[(nom, % rempli, neuf)], deux au plus."""
        siens = [("SSD" if d.genre != "Disque dur" else "Disque") + " " + taille(d.taille) for d in self.pc.disques]
        parts = [round(100 * (1 - d.libre / d.taille)) if d.taille else 0 for d in self.pc.disques]
        liste = [(n, p, False) for n, p in zip(siens, parts)]
        return liste[: 1 if "ssd" in achats else 2] + ([(achats["ssd"].nom.replace(" NVMe", "").replace(" SATA", ""), 0, True)] if "ssd" in achats else [])

    def _integree(self):
        return self.pc.gpu is not None and not self.pc.gpu.go

    # -------- gains

    def _gain(self, jeu, choix, court=False):
        """« ROB RUN 117 → environ 150 images/s »."""
        e = self.calcul.effet(jeu, choix)
        if e is None:
            return f"{jeu.nom} : gain inconnu"
        environ = "environ" if e.sur else "jusqu'à"
        if e.apres < 1.03 * e.avant:
            if jeu.limite == MEMOIRE and self.calcul.memoire_neuve(choix):
                return f"{jeu.nom} ne saccadera plus quand la mémoire se remplit"
            fini = "à son maximum" if jeu.limite == PLAFOND else "rien de plus"
            return f"{jeu.nom} : {fini}" if jeu.images is None else f"{jeu.nom} {round(e.avant)}, {fini}"
        if jeu.images is None:
            return f"{jeu.nom} : {fois(e.apres / e.avant, environ)}"
        return f"{jeu.nom} {round(e.avant)} → {environ} {arrondi(e.apres, e.avant)}" + ("" if court else " images/s")

    def _lourd(self, choix):
        """Ce que ce choix change pour un jeu récent et exigeant, ou None si c'est trop peu pour en parler."""
        e = self.calcul.lourd(choix)
        return f"Jeux récents exigeants : {fois(e.apres / e.avant)}" if e and e.apres >= 1.1 * e.avant else None

    def _textes(self, choix):
        """Les lignes de gain d'une idée, la plus parlante d'abord."""
        if not choix:
            return [f"{self.vedette.nom} {round(self.vedette.images)} images/s"] if self.vedette and self.vedette.images else []
        textes = [self._gain(self.vedette, choix)] if self.vedette else []
        if choix.get("gpu") or not textes:
            textes += [x] if (x := self._lourd(choix)) else []
        if choix.get("ssd") and self.calcul.windows_lent():
            textes.append("Windows et tes jeux s'ouvriront bien plus vite")
        return textes

    # -------- volet

    def volet(self):
        return getattr(self, f"_volet_{self.vue or 'idees'}")()

    def _ligne(self, zone, nom, detail, prix, cle, boutique=None):
        """Une pièce à choisir. `cle` None : on garde la sienne."""
        choisie = self.choix.get(zone) == cle
        return Ligne(nom, detail, prix, choisie, ("choisir", zone, cle), ("boutique", boutique) if boutique and choisie else None)

    def _volet_idees(self):
        rang = {i.nom: n for n, i in enumerate(self.idees)}
        blocs, sommet = [], 0
        for i in self.idees:
            e = self._repere(i.choix)
            sommet = max(sommet, e.apres if e else 0)
        for i in self.idees:
            e, choisie = self._repere(i.choix), i.choix == self.choix
            if i.achats:
                detail = "" if choisie else ", ".join(a.nom for a in i.achats)
            elif self.frein:
                detail = f"Rien à acheter : {GRATUIT[self.frein.limite]}"
            else:
                detail = "Rien à acheter : rien ne freine tes jeux." if self.vedette else "Rien à acheter tant que tes jeux tournent bien."
            blocs.append(Carte(i.nom if len(self.idees) > 1 else "Ne change rien", i.conseil, i.prix, detail, self._textes(i.choix), (e.avant / sommet, e.apres / sommet) if e and sommet else None, choisie, ("idee", rang[i.nom]), [(a.nom, a.prix, ("boutique", a.mots or a.nom)) for a in i.achats] if choisie else []))
        if self.pc.forme != TOUR:
            quoi = "seuls la mémoire et le disque se changent" if self.calcul.memoires() else "seul le disque se change"
            blocs.append(Legende(f"Sur {self._genre()}, {quoi}. Clique dessus pour voir ce qui va."))
        elif self.pc.mere.fermee:
            blocs.append(Legende(f"Les PC {self._marque()} ont souvent une carte mère et une alimentation à eux : vérifie auprès de la marque avant d'acheter."))
        if a_verifier := self._a_verifier():
            blocs.append(Legende(f"À vérifier avant d'acheter : {_liste(a_verifier)}. Clique dessus sur le plan pour le dire à Vigie."))
        if self.vedette and self.vedette.images and any((e := self.calcul.effet(self.vedette, i.choix)) and e.apres > self.calcul.hz * 1.05 for i in self.idees):
            blocs.append(Legende(f"Ton écran montre {self.calcul.hz} images par seconde au plus : au-delà, le jeu répond mieux mais n'est pas plus fluide."))
        blocs.append(Legende("Les gains sont des estimations, tirées de tests publics. Pièces : BuildCores OpenDB, licence CC BY-NC-SA 4.0."))
        blocs.append(Lien("Voir d'où viennent les pièces", ("source",)))
        n = len(self.idees)
        titre = f"{n} idées pour {'tes jeux' if self.vedette else 'ton PC'}" if n > 1 else "Rien de mieux à acheter"
        return Volet(titre, f"Prix approximatifs du {self._date()}", False, blocs)

    def _a_verifier(self):
        """Ce que les idées demandent à des pièces que Windows ne voit pas, tant que l'utilisateur ne les a pas indiquées."""
        cartes = [x for i in self.idees if (x := self.calcul.gpu(i.choix))]
        froids = [x for i in self.idees if (x := self.calcul.cpu(i.choix)) and not x.livre]
        dit = []
        if cartes and "alimentation" not in self.infos:
            forte = max(cartes, key=lambda x: x.conseille or 0)
            dit.append(f"ton alimentation ({forte.conseille} W conseillés pour la {court_gpu(forte.nom)})")
        if froids and "ventirad" not in self.infos:
            dit.append(f"ton ventirad (le {froids[0].nom} est vendu sans)")
        return dit

    def _repere(self, choix):
        """L'Effet que montre la barre : celui du jeu vedette, ou d'un jeu exigeant si rien n'y change jamais."""
        if self.vedette and any((e := self.calcul.effet(self.vedette, i.choix)) and e.apres > 1.03 * e.avant for i in self.idees):
            return self.calcul.effet(self.vedette, choix)
        return self.calcul.lourd(choix)

    # -------- processeur

    def _volet_cpu(self):
        c, j, limite = self.calcul, self.vedette, self.vedette and self.vedette.limite
        if self.pc.forme != TOUR:
            return Volet("Processeur", f"Sur {self._genre()}, il ne se change pas.", True, [Ligne(self.pc.cpu_nom, "Le tien", None, True, None)])
        groupes = c.processeurs()
        if self.pc.cpu is None:
            dit = "Vigie ne connaît pas encore le tien : elle ne peut pas estimer ce que tu y gagnerais."
        elif j is None:
            dit = "Joue au moins 2 minutes avec Vigie ouverte pour savoir s'il freine tes jeux."
        elif limite == FIL and j.images is None:
            dit = f"Un de ses cœurs est à fond dans {j.nom}. Vigie n'a pas vu les images par seconde : le jeu était peut-être déjà à sa limite."
        elif limite in (FIL, PROCESSEUR):
            dit = f"Un de ses cœurs est à fond dans {j.nom}, pendant que la carte graphique attend." if limite == FIL else f"Il est à fond dans {j.nom}."
            dit += self._relais("cpu", [o for _, liste in groupes for o in liste], "de la carte graphique")
        elif limite in (GPU, VRAM, CHAUD) and self.choix.get("gpu"):
            e = c.effet(j, {"gpu": self.choix["gpu"]})
            dit = f"Avec la nouvelle carte graphique, c'est lui qui limiterait {j.nom}." if e and e.part_cpu >= 97 else f"Avec la nouvelle carte graphique, il suivrait encore dans {j.nom}."
        else:
            dit = "Il suit : ce n'est pas lui qui freine tes jeux." + (" Tu n'y gagnerais qu'en changeant aussi de carte graphique." if limite in (GPU, VRAM) else "")
        blocs = [self._ligne("cpu", self.pc.cpu_nom, "Le tien", 0, None)]
        remarques = {c.accepte(c.catalogue.cpu[o.cle]) for o in groupes[0][1]}
        if not groupes[0][1]:
            blocs.append(Legende("Sur ta carte mère : aucun ne fait mieux pour jouer" if self._vivante() else "Sur ta carte mère : plus aucun ne se vend neuf"))
        elif "marque" in remarques:
            blocs.append(Legende(f"Sur ta carte mère, à vérifier auprès de {self._marque()}"))
        elif "verifier" in remarques:
            blocs.append(Legende("Sur ta carte mère, si son fabricant a prévu la mise à jour du BIOS"))
        else:
            blocs.append(Legende("Sur ta carte mère" + (", après une mise à jour du BIOS" if "bios" in remarques else "")))
        for neuve, options in groupes:
            if neuve:
                carte = c.catalogue.pieces["carte", " ".join(neuve)].nom.replace("Carte", "carte")
                kit = next((a.nom for a in options[0].achats if a.zone == "ram"), None)
                blocs.append(Legende(f"Avec une {carte} et {kit}, comptées dans le prix" if kit else f"Avec une {carte}, comptée dans le prix : ta mémoire va dessus"))
            for o in options:
                cpu = c.catalogue.cpu[o.cle]
                dit_plus = self._plus("cpu", o.cle, o.puissance, self.pc.cpu and self.pc.cpu.puissance, "le tien")
                if any(a.zone == "ven" for a in o.achats):
                    dit_plus += ". Ventirad compris"
                elif not cpu.livre and "ventirad" not in self.infos:
                    dit_plus += ". Vendu sans ventirad"
                blocs.append(self._ligne("cpu", o.cle, dit_plus, o.prix, o.cle, o.cle))
        return Volet("Processeur", dit, True, blocs)

    def _relais(self, zone, options, autre):
        """À partir de combien d'images ce serait au tour de l'`autre` pièce de limiter, si la plus puissante de ces options y arrive."""
        if not options or self.vedette.images is None:
            return ""
        meilleure = max(options, key=lambda o: o.puissance)
        e = self.calcul.effet(self.vedette, {k: v for k, v in self.choix.items() if k != zone} | {zone: meilleure.cle})
        fini = e and (e.part_cpu if zone == "gpu" else e.part_gpu) >= 99 and e.apres >= 1.03 * e.avant
        return f" Vers {arrondi(e.apres)} images par seconde, ce serait au tour {autre} de limiter." if fini else ""

    def _plus(self, zone, cle, neuve, ancienne, que):
        """Ce que cette pièce ajoute au reste du choix dans le jeu vedette ; sa puissance si elle n'ajoute rien, ou si l'autre pièce limite déjà."""
        sans = {k: v for k, v in self.choix.items() if k != zone}
        effet = lambda choix: self.calcul.effet(self.vedette, choix) if self.vedette else None
        e, e_sans = effet(sans | {zone: cle}), effet(sans)
        if e and e_sans and e.apres >= 1.03 * e_sans.apres and (e.part_cpu if zone == "gpu" else e.part_gpu) < 99:
            return self._gain(self.vedette, sans | {zone: cle})
        if not ancienne:
            return "Bien plus puissant" + ("e" if que.endswith("la tienne") else "")
        r, e_ = neuve / ancienne, "e" if que.endswith("la tienne") else ""
        return f"{nombre(round(r) if r >= 4 else round(2 * r) / 2)} fois plus puissant{e_} que {que}" if r >= 1.9 else f"{5 * round(20 * (r - 1))} % plus puissant{e_} que {que}"

    # -------- carte graphique

    def _volet_gpu(self):
        c, j, limite = self.calcul, self.vedette, self.vedette and self.vedette.limite
        options, trop_longues = c.cartes()
        if self.pc.forme != TOUR:
            return Volet("Carte graphique", f"Sur {self._genre()}, elle ne se change pas.", True, [Ligne(self.pc.gpu_nom, "La tienne", None, True, None)])
        if self._integree():
            dit = "Ton PC n'en a pas : c'est le processeur qui dessine tes jeux. C'est la pièce qui changerait tout." + (self._relais("gpu", options, "du processeur") if j else "")
        elif self.pc.gpu is None or not c.force(self.pc.gpu):
            dit = "Vigie ne connaît pas encore la tienne : elle ne peut pas estimer ce que tu y gagnerais."
        elif j is None:
            dit = "Joue au moins 2 minutes avec Vigie ouverte pour savoir si elle freine tes jeux."
        elif limite in (FIL, PROCESSEUR) and self.choix.get("cpu"):
            part = c.effet(j, {"cpu": self.choix["cpu"]}).part_gpu
            dit = f"Avec le nouveau processeur, elle servirait à {round(part)} % dans {j.nom} : elle suffit." if part < 95 else f"Avec le nouveau processeur, c'est elle qui limiterait {j.nom}."
        elif limite in (FIL, PROCESSEUR):
            dit = f"Elle ne sert qu'à {round(j.gpu)} % dans {j.nom} : en changer n'ajouterait rien, elle attend le processeur." if j.gpu else f"Dans {j.nom}, elle attend le processeur : en changer n'ajouterait rien."
        elif limite == VRAM:
            dit = f"Sa mémoire est pleine dans {j.nom} : il lui faut plus que {self.pc.gpu_go} Go."
        elif limite == CHAUD:
            dit = f"Elle chauffe trop dans {j.nom} : dépoussière ton PC avant d'en changer."
        elif self.frein and limite == GPU:
            dit = f"Elle est à fond dans {j.nom} : c'est elle qui décide du nombre d'images." + self._relais("gpu", options, "du processeur")
        else:
            dit = "Elle suit : ce n'est pas elle qui freine tes jeux."
        montrees = options
        if len(options) > COURTES + 1 and not self.tout:
            meilleures = sorted(options, key=lambda o: c.gain({"gpu": o.cle}) * VALEUR - o.prix, reverse=True)[:COURTES]
            montrees = [o for o in options if o in meilleures or self.choix.get("gpu") == o.cle]
        watts, boitier = self.infos.get("alimentation"), self.infos.get("boitier")
        blocs = [self._ligne("gpu", f"{self.pc.gpu_nom} {self.pc.gpu_go} Go" if self.pc.gpu_go else self.pc.gpu_nom, "Celle du processeur" if self._integree() else "La tienne", 0, None)]
        if options:
            blocs.append(Legende(f"Compatibles, à vérifier : les PC {self._marque()} ont souvent une alimentation juste" if self.pc.mere.fermee else "Compatibles avec ton PC" if watts and boitier else "Compatibles, si " + _liste([x for x, su in (("ton alimentation", watts), ("ton boîtier", boitier)) if not su]) + (" suit" if watts or boitier else " suivent")))
        else:
            blocs.append(Legende("Aucune carte en vente ne fait nettement mieux."))
        for o in montrees:
            gpu = c.gpu({"gpu": o.cle})
            details = [self._plus("gpu", o.cle, o.puissance, c.force(self.pc.gpu), "la tienne")]
            alim = next((a.nom for a in o.achats if a.zone == "psu"), None)
            details.append(f"{alim} comprise" if alim else "Ton alimentation suffit" if watts else f"{gpu.conseille} W conseillés")
            place = boitier and boitier[1]
            if place and place < 360:  # les plus longues en font autant
                details.append(f"prends un modèle de moins de {place} mm")
            blocs.append(self._ligne("gpu", f"{gpu.nom} {gpu.go} Go", ". ".join(details), o.prix, o.cle, f"{gpu.nom} {gpu.go} Go"))
        if len(montrees) < len(options):
            blocs.append(Lien(f"Voir les {len(options) - len(montrees)} autres", ("tout",)))
        if trop_longues:
            blocs.append(Legende(f"{trop_longues} carte{'s' if trop_longues > 1 else ''} de plus, trop longue{'s' if trop_longues > 1 else ''} pour ton boîtier."))
        if options and not watts:
            blocs.append(Lien("Dis-moi ton alimentation pour vérifier", ("vue", "psu")))
        elif options and not boitier:
            blocs.append(Lien("Dis-moi ton boîtier pour vérifier", ("vue", "boi")))
        return Volet("Carte graphique", dit, True, blocs)

    # -------- mémoire, carte mère, disques

    def _volet_ram(self):
        c, m = self.calcul, self.pc.memoire
        cpu = c.cpu(self.choix)
        neuve = cpu and c.carte_neuve(cpu)
        sienne = f"{nombre(m.go)} Go" + (f" {m.sorte}" if m.sorte else "") + (f"-{m.vitesse}" if m.vitesse and m.sorte else "")
        if neuve and not c.garde_memoire(neuve[1]):
            blocs = []
            for go in (16, 32, 64):
                if x := c.catalogue.pieces.get(("memoire", f"{neuve[1]} {go}")):
                    choisie = c.go(self.choix) == go
                    blocs.append(Ligne(x.nom, "Ajoutée avec le processeur" if choisie else "Moins qu'aujourd'hui" if go < m.go else "", x.prix, choisie, ("choisir", "ram", x.cle), ("boutique", a_chercher(x.nom)) if choisie else None))
            return Volet("Mémoire", f"La {c.catalogue.pieces['carte', ' '.join(neuve)].nom.replace('Carte', 'carte').split(' DDR')[0]} demande de la {neuve[1]} : la tienne ne va pas dessus.", True, blocs)
        pic = round(max((j.memoire for j in self.jeux), default=0))
        pleines, vides = [x for x in m.places if x], m.places.count(0)
        dit = []
        if not pic:
            dit.append("Joue au moins 2 minutes avec Vigie ouverte pour savoir si elle suffit.")
        elif pic >= JUSTE:
            gourmand = max(self.jeux, key=lambda j: j.memoire).nom
            dit.append(f"Remplie à {pic} % dans {gourmand} : " + ("il t'en faut plus." if pic >= 93 else "elle est juste."))
        else:
            dit.append(f"Remplie à {pic} % au plus dans tes jeux : elle suffit.")
        if m.soudees:
            dit.append("Une partie est soudée : la fiche de ton PC dit quelle barrette tu peux y mettre." if m.petites or vides else "Elle est soudée : elle ne se change pas.")
        elif len(pleines) == 1 and vides:
            dit.append("Elle tient en une seule barrette : une deuxième, identique, ferait souvent gagner de 10 à 20 % d'images.")
        elif vides:
            dit.append(f"Il reste {vides} emplacement{'s libres' if vides > 1 else ' libre'}.")
        blocs, options = [self._ligne("ram", sienne, "La tienne", 0, None)], c.memoires()
        if options:
            blocs.append(Legende("Si tu en veux plus"))
        elif m.sorte == "DDR3":
            blocs.append(Legende("La DDR3 ne se vend presque plus neuve : si tu en veux plus, regarde d'occasion."))
        for o in options:
            detail = f"{nombre(o.puissance)} Go en tout. Prends-{'la' if len(pleines) == 1 else 'les'} comme {'la tienne' if len(pleines) == 1 else 'les tiennes'}" if o.cle[0] == "+" else f"À la place de{'s tiennes' if len(pleines) > 1 else ' la tienne'}"
            blocs.append(self._ligne("ram", o.achats[0].nom, detail, o.prix, o.cle, o.achats[0].mots))
        return Volet("Mémoire", " ".join(dit), True, blocs)

    def _volet_cm(self):
        c, m = self.calcul, self.pc.mere
        cpu, prise = c.cpu(self.choix), self.pc.cpu.prise if self.pc.cpu else ""
        detail = ", ".join(["La tienne"] + ([f"prise {prise}"] if prise else []) + ([f"mémoire {self.pc.memoire.sorte}"] if self.pc.memoire.sorte else []))
        if achat := next((a for a in c.achats(self.choix) if a.zone == "cm"), None):
            neuve = c.carte_neuve(cpu)
            dit = "Ajoutée avec le processeur : le nouveau n'entre pas sur la tienne."
            blocs = [Ligne(achat.nom, f"Prise {neuve[0]}, mémoire {neuve[1]}", achat.prix, True, None, ("boutique", achat.nom))]
        else:
            ici = c.processeurs()[0][1]
            mieux = ici[-1].puissance / (self.pc.cpu.puissance or 1) if ici and self.pc.cpu else 0
            dit = f"Elle accepte peut-être un meilleur processeur : {self._marque()} dit lesquels sur la fiche de ton PC." if mieux and m.fermee else f"Elle accepte un {'bien meilleur processeur' if mieux >= 1.15 else 'processeur un peu meilleur'} que le tien." if mieux else "Elle porte déjà le meilleur processeur pour jouer qu'elle accepte." if self._vivante() else "Plus aucun processeur neuf ne va dessus."
            blocs = [Ligne(f"{m.marque} {m.nom.split(' (MS-')[0]}".strip(), detail, 0, True, None)]
        return Volet("Carte mère", dit, True, [*blocs, Lien("Voir les processeurs", ("vue", "cpu"))])

    def _volet_ssd(self):
        c, disques = self.calcul, self.pc.disques
        libre = sum(d.libre for d in disques)
        windows = next((d for d in disques if d.windows), None)
        if c.windows_lent():
            dit = "Windows est sur un disque dur : sur un SSD, ton PC et tes jeux s'ouvriraient bien plus vite."
        elif libre < 60e9:
            dit = f"Il ne te reste que {taille(libre)} : un disque de plus te donnerait de la place."
        elif windows and windows.libre < 25e9:
            dit = f"Il te reste {taille(libre)}, mais le disque de Windows est presque plein : fais-y de la place dans « Disques »."
        else:
            dit = f"Il te reste {taille(libre)} : rien à changer pour l'instant."
        blocs = [Ligne(f"{d.genre} de {taille(d.taille)}", f"Rempli à {round(100 * (1 - d.libre / d.taille)) if d.taille else 0} %" + (", avec Windows" if d.windows and len(disques) > 1 else ""), None, None, None) for d in disques]
        blocs.append(Legende("Pour plus de place"))
        blocs.append(self._ligne("ssd", "Rien de plus", "", 0, None))
        for o in c.disques():
            sata = o.cle.startswith("SATA")
            detail = "Se branche sur n'importe quel PC fixe" if sata else "À la place du tien, avec un boîtier USB pour copier" if self.pc.forme != TOUR else "S'il reste un emplacement M.2 sur ta carte mère"
            blocs.append(self._ligne("ssd", o.achats[0].nom, detail, o.prix, o.cle, o.achats[0].nom))
        return Volet("Disques", dit, True, blocs)

    # -------- ce que Windows ne voit pas

    def _volet_psu(self):
        c, watts = self.calcul, self.infos.get("alimentation")
        blocs = [Pilules([(f"{w} W", w == watts, ("info", "alimentation", w)) for w in WATTS])]
        if watts:
            cartes = [(c.gpu({"gpu": o.cle}), o.puissance) for o in c.cartes()[0]]
            nomme = lambda liste, choisir: court_gpu("{0.nom} {0.go} Go".format(choisir(liste, key=lambda x: x[1])[0]))
            vont, trop = ([x for x in cartes if ((x[0].conseille or 0) <= watts) is assez] for assez in (True, False))
            if vont and trop:
                blocs.append(Legende(f"Assez pour une {nomme(vont, max)}, trop juste pour une {nomme(trop, min)}."))
            elif cartes:
                blocs.append(Legende("Assez pour toutes les cartes proposées ici." if vont else "Trop juste pour les cartes qui feraient mieux que la tienne : Vigie en compte une meilleure dans le prix."))
        if achat := next((a for a in c.achats(self.choix) if a.zone == "psu"), None):
            blocs.append(Ligne(achat.nom, "Ajoutée avec la carte graphique", achat.prix, True, None, ("boutique", achat.nom)))
        return Volet("Alimentation", "Windows ne la voit pas. La puissance est écrite sur son étiquette, ou sur ta facture.", True, blocs)

    def _volet_boi(self):
        boitier, blocs = self.infos.get("boitier"), [Recherche(self.cherche)]
        for x in pieces.chercher_boitiers(self.dossier, self.cherche) if self.cherche.strip() else ():
            blocs.append(Ligne(x.nom, self._place(x), None, bool(boitier) and boitier[0] == x.nom, ("boitier", x.nom, x.carte, x.ventirad)))
        if self.cherche.strip() and len(blocs) == 1:
            blocs.append(Legende("Vigie n'en connaît pas de ce nom. Essaie avec moins de mots, par exemple le modèle seul."))
        elif boitier and not self.cherche.strip():
            blocs.append(Ligne(boitier[0], self._place(pieces.Boitier(*boitier)), None, True, None))
            blocs.append(Lien("Ce n'est plus le bon", ("info", "boitier", None)))
        return Volet("Boîtier", "Windows ne le voit pas. Tape son nom : Vigie saura quelles cartes y rentrent.", True, blocs)

    def _place(self, x):
        dit = [t for mm, t in ((x.carte, f"Cartes jusqu'à {x.carte} mm"), (x.ventirad, f"ventirads jusqu'à {x.ventirad} mm")) if mm]
        return ", ".join(dit).capitalize() if dit else "Dimensions inconnues"

    def _volet_ven(self):
        c, sien = self.calcul, self.infos.get("ventirad")
        blocs = [Pilules([(nom, cle == sien, ("info", "ventirad", cle)) for cle, nom in VENTIRADS.items()])]
        if sien:
            blocs.append(Legende(f"Assez pour un processeur de {FROID[sien]} W." + (" Au-delà, Vigie en compte un meilleur dans le prix." if sien != "eau" else "")))
        if achat := next((a for a in c.achats(self.choix) if a.zone == "ven"), None):
            haut = (self.infos.get("boitier") or [None] * 3)[2]
            blocs.append(Ligne(achat.nom, f"Ajouté avec le processeur. Prends-en un de moins de {haut} mm de haut" if haut and haut < 170 else "Ajouté avec le processeur", achat.prix, True, None, ("boutique", achat.nom)))
        return Volet("Ventirad", "C'est ce qui refroidit le processeur. Windows ne le voit pas. Un processeur plus puissant peut en demander un meilleur.", True, blocs)

    # -------- bas de page

    def bilan(self):
        """(total, phrase)."""
        achats = self.calcul.achats(self.choix)
        if not self.choix:
            return 0, "Rien de changé. Clique sur une pièce du plan, ou sur une idée."
        if not achats:
            return 0, "Ces pièces ne se vendent plus, ou sont déjà dans ton PC."
        dit = [f"{len(achats)} pièce{'s' if len(achats) > 1 else ''}"] + [self._gain(j, self.choix, court=True) for j in self.jeux[:3]]
        if (choix := self.choix).get("gpu") and (x := self._lourd(choix)):
            dit.append(x)
        return sum(a.prix for a in achats), ". ".join(dit) + "."

    def configs(self):
        """[(texte, choisie, action)] : celles qui sont enregistrées, au prix d'aujourd'hui."""
        x = []
        for n, c in enumerate(self.garde["configs"]):
            prix, change = self.calcul.prix(c["choix"]), self.calcul.valable(c["choix"]) != c["choix"]
            ecart = prix - c["prix"]
            suite = " de pièces encore à trouver" if change else f" ({euros(abs(ecart))} de {'plus' if ecart > 0 else 'moins'})" if abs(ecart) >= 5 else ""
            x.append((f"{c['nom']}, {euros(prix)}{suite}", c["choix"] == self.choix, ("reprendre", n)))
        return x

    def enregistree(self):
        return any(c["choix"] == self.choix for c in self.garde["configs"])

    # -------- actions

    def agir(self, action):
        """Applique une action. Rend l'adresse à ouvrir dans le navigateur, ou None."""
        quoi, *reste = action
        if quoi == "boutique":
            return BOUTIQUE + quote_plus(reste[0])
        if quoi == "source":
            return SOURCE
        if quoi == "vue":  # un deuxième clic sur la même pièce referme son volet
            self.vue, self.cherche, self.tout = "" if reste[0] == self.vue else reste[0], "", False
        elif quoi == "retour":
            self.vue = ""
        elif quoi == "tout":
            self.tout = True
        elif quoi == "idee":
            self.choix = dict(self.idees[reste[0]].choix)
        elif quoi == "choisir":
            zone, cle = reste
            self.choix = {k: v for k, v in self.choix.items() if k != zone} | ({zone: cle} if cle else {})
            self._ranger()
        elif quoi == "zero":
            self.choix = {}
        elif quoi == "info":
            cle, valeur = reste
            if valeur is None or self.infos.get(cle) == valeur:
                self.infos.pop(cle, None)
            else:
                self.infos[cle] = valeur
            self._idees = None
            self._garder()
        elif quoi == "boitier":
            self.infos["boitier"], self.cherche, self._idees = list(reste), "", None
            self._garder()
        elif quoi == "chercher":
            self.cherche = reste[0]
        elif quoi == "garder" and self.choix:
            if self.enregistree():
                self.garde["configs"] = [c for c in self.garde["configs"] if c["choix"] != self.choix]
            else:
                pris = {c.get("nom") for c in self.garde["configs"]}
                nom = next(f"Configuration {n}" for n in range(1, 1000) if f"Configuration {n}" not in pris)
                self.garde["configs"].append({"nom": nom, "date": f"{datetime.now():%Y-%m-%d}", "choix": dict(self.choix), "prix": self.calcul.prix(self.choix)})
            self._garder()
        elif quoi == "reprendre":
            self.choix, self.vue = dict(self.garde["configs"][reste[0]]["choix"]), ""
        if self.choix != self.garde["choix"]:  # retrouvé à la prochaine ouverture, même sans l'avoir enregistré
            self.garde["choix"] = self.choix
            self._garder()
        return None

    def _ranger(self):
        """Oublie une mémoire qui n'apporte rien : elle ne va pas sur la carte mère choisie, ou elle viendrait avec elle de toute façon."""
        sans = {k: v for k, v in self.choix.items() if k != "ram"}
        if self.calcul.go(sans) == self.calcul.go(self.choix):
            self.choix = sans

    def _garder(self):
        try:
            ecrire(self.dossier, self.garde)
        except OSError:
            pass  # disque plein ou protégé : le choix reste à l'écran jusqu'à la fermeture
