"""Ce que ce PC gagnerait à changer : les pièces qui y entrent, ce qu'elles changent dans les jeux joués, et trois idées à trois prix.

Rien n'est lu ni mesuré ici : le PC vient de composants.py, les parties de diagnostic.py, les puissances et les prix de pieces.py.
Un gain est une estimation : la pièce qui limite le jeu aujourd'hui, multipliée par le rapport des puissances, jusqu'à ce que l'autre
limite à son tour.
"""

import re
from collections import namedtuple
from datetime import datetime, timedelta
from math import log

from composants import TOUR
from performances import CHAUD, FIL, GPU, LIBRE, MEMOIRE, PLAFOND, PROCESSEUR, VRAM, limite_probable

JOURS = 30  # les parties plus anciennes ne comptent que s'il n'y en a pas de récentes
JUSTE = 85  # % : au-delà, la mémoire est trop petite pour ce PC
BUDGETS = (300, 1500, 3000)  # euros au plus, pour chacune des trois idées
NOMS = ("Petit budget", "Équilibré", "Sans compter")
# Un gain se compte en points : 10 pour 10 % d'images en plus, 69 pour deux fois plus, 110 pour trois fois plus.
VALEUR = 17  # euros qu'on met volontiers dans un point
AISE = 25  # points d'une mémoire qui ne se remplit plus, ou de Windows sur un SSD

# Un jeu récent et exigeant, qualité haute : images par seconde pour 1 point de puissance, selon l'écran.
# Il pèse un cinquième dans les idées : les jeux d'aujourd'hui décident, mais une carte trop faible pour ceux de demain se voit.
LOURD_CPU, LOURD_GPU, PART_LOURD = 2.1, ((2_900_000, 2.0), (6_000_000, 1.6), (float("inf"), 0.95)), 0.2

ENTREE_DE_GAMME = {"A320", "A520", "A620", "H610", "H810"}  # cartes mères dont l'alimentation ne suit pas les gros processeurs
NEUVES = {"AM5", "LGA1851", "LGA1700"}  # prises pour lesquelles une carte mère neuve vaut encore le coup
DURABLES = {"AM5", "LGA1851"}  # celles qui recevront encore de nouveaux processeurs
VIEILLES_AM4 = {"A320", "B350", "X370"}  # les Ryzen 5000 n'y vont que si leur fabricant a fait la mise à jour
FROID = {"origine": 65, "grand": 180, "eau": 260}  # watts de processeur que chaque ventirad refroidit bien

Jeu = namedtuple("Jeu", "nom heures limite images gpu fil memoire")  # `images` : par seconde, None si Vigie ne les voyait pas ; `gpu`, `fil`, `memoire` en %
Effet = namedtuple("Effet", "avant apres part_gpu part_cpu sur")  # images par seconde (pour 100, si on ne les a pas vues) ; `part` : % de la pièce qui sert ; `sur` : False si c'est « jusqu'à »
Achat = namedtuple("Achat", "zone nom prix mots", defaults=[""])  # `mots` : ce qu'il faut taper dans une boutique, quand son nom n'y suffit pas
Option = namedtuple("Option", "cle prix puissance achats")  # `prix` : avec tout ce qu'elle oblige à changer
Idee = namedtuple("Idee", "nom choix achats prix gain conseil")  # `gain` : en points


# ---------------------------------------------------------------- jeux


def _nombre(partie, colonne):
    try:
        return float(partie.get(colonne) or "")
    except ValueError:
        return None


def _duree(parties):
    return sum(_nombre(p, "durée (s)") or 0 for p in parties)


def _moyenne(parties, colonne):
    """Selon la durée de chaque partie ; None si aucune ne l'a mesurée."""
    mesures = [(v, _nombre(p, "durée (s)") or 1) for p in parties if (v := _nombre(p, colonne)) is not None]
    return sum(v * d for v, d in mesures) / sum(d for _, d in mesures) if mesures else None


def _images(partie, limite):
    if limite == PLAFOND:
        tenue = re.match(r"\d+", partie.get("images/s le plus souvent") or "")
        return int(tenue[0]) if tenue else limite_probable(partie) or _nombre(partie, "images/s")
    return _nombre(partie, "images/s")


def jeux(parties, maintenant=None):
    """Les Jeu du dernier mois, ou de toujours s'il n'y en a pas, du plus joué au moins joué."""
    depuis = f"{(maintenant or datetime.now()) - timedelta(days=JOURS):%Y-%m-%d}"
    parties = [p for p in parties if p.get("début") and p.get("jeu") and p.get("limite")]  # une ligne coupée par une panne de courant
    par_nom = {}
    for p in [p for p in parties if p["début"] >= depuis] or parties:
        par_nom.setdefault(p["jeu"], []).append(p)
    trouves = []
    for nom, toutes in par_nom.items():
        # Un cœur à fond sans images comptées ne prouve rien : dès qu'une partie du même jeu les a, elle seule décide.
        claires = [p for p in toutes if p["limite"] != FIL or p.get("images/s")] or toutes
        par_limite = {}
        for p in claires:
            limite = PLAFOND if limite_probable(p) else p["limite"]
            par_limite.setdefault(limite, []).append(p | {"images/s": _images(p, limite)})
        limite, siennes = max(par_limite.items(), key=lambda x: _duree(x[1]))  # ce qui l'a freiné le plus longtemps
        memoire = max((_nombre(p, "mémoire max (%)") or 0 for p in toutes), default=0)
        trouves.append(Jeu(nom, _duree(toutes) / 3600, limite, _moyenne(siennes, "images/s"), _moyenne(siennes, "carte graphique (%)"), _moyenne(siennes, "cœur le plus chargé (%)"), memoire))
    return sorted(trouves, key=lambda j: -j.heures)


def estimer(jeu, cpu, gpu, integree=False):
    """L'Effet sur ce jeu d'un processeur `cpu` fois plus puissant et d'une carte graphique `gpu` fois plus puissante."""
    avant = jeu.images or 100
    part = max(10, min(100, jeu.gpu or 100))
    if jeu.limite in (PLAFOND, LIBRE, MEMOIRE):  # ni l'un ni l'autre ne le freine
        return Effet(avant, avant, part / gpu, (jeu.fil or 50) / cpu, True)
    if jeu.limite in (FIL, PROCESSEUR):
        plafond_cpu, plafond_gpu, sur = avant * cpu, avant * 100 / part * gpu, True
    else:
        # Ce qu'il reste au processeur : ce que son cœur le plus chargé n'utilise pas. Sans l'avoir mesuré, on suppose un peu de marge.
        marge = 100 / max(20, min(100, jeu.fil)) if jeu.fil else 3 if integree else 1.5
        plafond_cpu, plafond_gpu, sur = avant * marge * cpu, avant * gpu, bool(jeu.fil)
    apres = min(plafond_cpu, plafond_gpu)
    return Effet(avant, apres, 100 * apres / plafond_gpu, 100 * apres / plafond_cpu, sur)


# ---------------------------------------------------------------- pièces


def cle_gpu(x):
    return f"{x.nom}|{x.go}"


def _depasse(o, autre):
    """À peine plus chère, et bien plus puissante."""
    return o.puissance > autre.puissance and o.puissance / autre.puissance - 1 > 2 * (o.prix / autre.prix - 1)


def _utiles(options, pas=1.04):
    """Des moins chères aux plus chères, sans celles qu'une moins chère égale ou presque, ni celles qu'une à peine plus chère dépasse de loin."""
    gardees = []
    for o in sorted(options, key=lambda o: (o.prix, -o.puissance)):  # à égalité, l'ordre du catalogue : la plus récente
        if not gardees or o.puissance >= gardees[-1].puissance * pas:
            while gardees and _depasse(o, gardees[-1]):
                gardees.pop()
            gardees.append(o)
    meilleure = max(options, key=lambda o: (o.puissance, -o.prix), default=None)
    return gardees + [meilleure] if meilleure and meilleure.puissance > gardees[-1].puissance else gardees


def _marque(gpu):
    return gpu.nom.split()[0]


def a_chercher(kit):
    """« 16 Go de DDR4-3200, format portable » : une boutique comprend mieux « DDR4 3200 16 Go SODIMM »."""
    return re.sub(r"(\d+ Go) de (DDR\d)-(\d+)(, format portable)?", lambda t: f"{t[2]} {t[3]} {t[1]}" + " SODIMM" * bool(t[4]), kit)


class Configurateur:
    """Tout ce qui se calcule pour un PC, ses jeux, et ce que l'utilisateur a dit de son alimentation, de son boîtier et de son ventirad.

    Un choix est un dictionnaire, enregistré tel quel : {"cpu": nom, "gpu": « nom|Go », "ram": « DDR5 32 » ou « +16 », "ssd": « NVMe 1000 »}.
    `infos` : {"alimentation": watts, "boitier": [nom, mm pour la carte, mm pour le ventirad], "ventirad": « origine », « grand » ou « eau »}.
    """

    def __init__(self, catalogue, pc, jeux, infos=None):
        self.catalogue, self.pc, self.jeux, self.infos = catalogue, pc, jeux, infos if infos is not None else {}
        pixels = pc.ecran[0] * pc.ecran[1]
        self.colonne = "full_hd" if pixels < 2_900_000 else "qhd"
        self.lourd_gpu = next(images for jusqu_a, images in LOURD_GPU if pixels < jusqu_a)
        self.hz = pc.ecran[2] or 60
        self.prise = pc.cpu.prise if pc.cpu else None
        self.prises = {}
        for genre, cle in catalogue.pieces:
            if genre == "carte":
                prise, sorte = cle.split()
                self.prises.setdefault(prise, []).append(sorte)

    # -------- compatibilité

    def cpu(self, choix):
        """Le processeur choisi ; None s'il ne se vend plus, ou s'il est déjà dans le PC."""
        x = self.catalogue.cpu.get(choix.get("cpu"))
        return x if x and x.prix and x != self.pc.cpu else None

    def gpu(self, choix):
        nom, _, go = choix.get("gpu", "").rpartition("|")
        x = self.catalogue.gpu.get((nom, int(go))) if go.isdecimal() else None
        return x if x and x.prix and x != self.pc.gpu else None

    def valable(self, choix):
        """Ce choix, sans ce qui ne se vend plus ni ce qui est déjà dans le PC."""
        trouvees = {"cpu": self.cpu(choix), "gpu": self.gpu(choix), "ssd": self._piece("disque", choix.get("ssd")), "ram": True}
        return {zone: cle for zone, cle in choix.items() if trouvees[zone]}

    def force(self, gpu):
        return gpu and getattr(gpu, self.colonne)

    def accepte(self, cpu):
        """La carte mère actuelle prend-elle ce processeur ? None : non. Sinon ce qu'il faut faire : « », « bios », « verifier » ou « marque »."""
        mere = self.pc.mere
        if cpu.prise != self.prise:
            return None
        if mere.chipset in ENTREE_DE_GAMME and (cpu.watts >= 125 or cpu.coeurs > 8 and not cpu.nom.startswith("Core")):
            return None
        if mere.fermee:
            return "marque"
        if mere.chipset in VIEILLES_AM4:
            return "verifier"
        # Les cartes mères B450 et X470 n'ont connu les Ryzen 5000 que quelques mois après leur sortie.
        sortie = max(cpu.sortie or "", "2021-03" if mere.chipset in ("B450", "X470") else "")
        return "" if mere.bios and f"{mere.bios:%Y-%m}" > sortie else "bios"

    def garde_memoire(self, sorte):
        m = self.pc.memoire
        return bool(m.go) and m.sorte == sorte and not m.petites and not m.soudees

    def carte_neuve(self, cpu):
        """(prise, sorte de mémoire) de la carte mère à acheter avec ce processeur, ou None s'il n'en faut pas ou qu'aucune ne convient. Celle qui garde la mémoire d'abord."""
        if self.accepte(cpu) is not None or self.pc.mere.fermee or cpu.prise not in NEUVES | {self.prise}:
            return None
        sortes = self.prises.get(cpu.prise, [])
        return (cpu.prise, next((s for s in sortes if self.garde_memoire(s)), min(sortes))) if sortes else None

    def go_voulus(self):
        """Go d'un kit neuf : jamais moins qu'aujourd'hui, et assez pour le plus gourmand des jeux."""
        pic = max((j.memoire for j in self.jeux), default=0) / 100 * self.pc.memoire.go
        voulus = max(self.pc.memoire.go, pic * 100 / JUSTE)
        return next((go for go in (16, 32) if voulus <= go), 64)

    def montre(self, cpu):
        """Ce processeur sait-il afficher une image sans carte graphique ?"""
        if cpu.nom.startswith("Core"):
            return not cpu.nom.removesuffix(" Plus").endswith("F")
        return cpu.nom[-1] in "GTE" and "G" in cpu.nom[-3:] if cpu.prise == "AM4" else not cpu.nom.endswith("F")

    def entre(self, gpu):
        """Au moins un modèle de cette carte tient-il dans le boîtier indiqué ?"""
        place = (self.infos.get("boitier") or [None, None])[1]
        return not place or not gpu.court or gpu.court <= place

    def convient(self, gpu):
        """Les cartes Intel demandent beaucoup au processeur : avec un ancien, elles perdent une bonne part de leurs images."""
        return _marque(gpu) != "Arc" or self.pc.cpu is not None and (self.pc.cpu.puissance or 0) >= 60

    # -------- achats

    def _piece(self, genre, cle):
        return self.catalogue.pieces.get((genre, cle))

    def _au_moins(self, genre, voulu):
        """La plus petite pièce de ce genre qui suffit, ou la plus grande."""
        siennes = sorted((x for (g, _), x in self.catalogue.pieces.items() if g == genre), key=lambda x: int(x.cle))
        return next((x for x in siennes if int(x.cle) >= voulu), siennes[-1])

    def memoire_neuve(self, choix):
        """Ce choix change-t-il la mémoire, de lui-même ou avec la carte mère ?"""
        cpu = self.cpu(choix)
        neuve = cpu and self.carte_neuve(cpu)
        return bool(neuve) and not self.garde_memoire(neuve[1]) or any(o.cle == choix.get("ram") for o in self.memoires())

    def go(self, choix):
        """Go de mémoire en tout, après ce choix."""
        cpu, voulue = self.cpu(choix), choix.get("ram", "")
        neuve = cpu and self.carte_neuve(cpu)
        if neuve and not self.garde_memoire(neuve[1]):
            return int(voulue.split()[1]) if self._piece("memoire", voulue) and voulue.startswith(neuve[1]) else self.go_voulus()
        return next((m.puissance for m in self.memoires() if m.cle == voulue), self.pc.memoire.go)

    def achats(self, choix):
        """Tous les Achat de ce choix, y compris ce qu'il oblige à changer."""
        cpu, gpu, liste = self.cpu(choix), self.gpu(choix), []
        sorte = None  # de la mémoire à racheter avec la carte mère
        if cpu:
            liste.append(Achat("cpu", cpu.nom, cpu.prix))
            if neuve := self.carte_neuve(cpu):
                carte = self._piece("carte", " ".join(neuve))
                mini = self.pc.mere.mini
                liste.append(Achat("cm", carte.nom + (" mini-ITX" if mini else ""), carte.prix + (60 if mini else 0)))
                if not self.garde_memoire(neuve[1]):
                    sorte = neuve[1]
        if sorte:
            kit = self._piece("memoire", f"{sorte} {self.go(choix)}")
            liste.append(Achat("ram", kit.nom, kit.prix, a_chercher(kit.nom)))
        elif trouvee := next((m for m in self.memoires() if m.cle == choix.get("ram")), None):
            liste += trouvee.achats
        if gpu:
            liste.append(Achat("gpu", f"{gpu.nom} {gpu.go} Go", gpu.prix))
            a_lui = self.infos.get("alimentation")
            if a_lui and a_lui < (gpu.conseille or 0):
                x = self._au_moins("alimentation", gpu.conseille)
                liste.append(Achat("psu", x.nom, x.prix))
        if cpu and not cpu.livre and cpu.watts > FROID.get(self.infos.get("ventirad"), 999):
            x = self._au_moins("ventirad", cpu.watts)
            liste.append(Achat("ven", x.nom, x.prix))
        if disque := self._piece("disque", choix.get("ssd", "")):
            liste.append(Achat("ssd", disque.nom, disque.prix))
        return [a for a in liste if a.prix]  # une config enregistrée peut nommer une pièce qui ne se vend plus

    def prix(self, choix):
        return sum(a.prix for a in self.achats(choix))

    # -------- ce qui se propose

    def _option(self, choix, puissance):
        achats = self.achats(choix)
        return Option(next(iter(choix.values())), sum(a.prix for a in achats), puissance, achats)

    def processeurs(self):
        """[(carte mère à acheter ou None, [Option])] : d'abord ce que la carte mère actuelle accepte."""
        if self.pc.forme != TOUR:
            return []
        actuelle = self.pc.cpu.puissance if self.pc.cpu else 0
        sans_carte = self.pc.gpu is not None and not self.pc.gpu.go
        groupes = {None: []}
        for x in self.catalogue.cpu.values():
            if x.prix and x.puissance and x.puissance >= (actuelle or 0) * 1.05 and not (sans_carte and not self.montre(x)):
                neuve = self.carte_neuve(x)
                if neuve or self.accepte(x) is not None:
                    groupes.setdefault(neuve, []).append(self._option({"cpu": x.nom}, x.puissance))
        ici = _utiles(groupes.pop(None))
        # Changer aussi la carte mère n'a de sens que pour aller plus loin que ce qu'elle accepte.
        seuil = max((actuelle or 0) * 1.08, *(o.puissance * 1.04 for o in ici), 0)
        ailleurs = _utiles([o for liste in groupes.values() for o in liste if o.puissance >= seuil])
        rangees = [(neuve, [o for o in ailleurs if o in liste]) for neuve, liste in groupes.items()]
        return [(None, ici)] + sorted((x for x in rangees if x[1]), key=lambda x: x[1][0].prix)

    def cartes(self):
        """([Option], nombre de cartes trop longues pour le boîtier)."""
        if self.pc.forme != TOUR:
            return [], 0
        actuelle = self.force(self.pc.gpu) or 0
        mieux = [x for x in self.catalogue.gpu.values() if x.prix and (self.force(x) or 0) > actuelle * 1.15 and self.convient(x)]
        ici = [x for x in mieux if self.entre(x)]
        par_marque = {}
        for x in ici:
            par_marque.setdefault(_marque(x), []).append(self._option({"gpu": cle_gpu(x)}, self.force(x)))
        # Une carte d'une autre marque ne remplace pas tout à fait la sienne : la moins bonne affaire reste, sauf si une à peine plus chère la dépasse de loin.
        gardees = [o for liste in par_marque.values() for o in _utiles(liste)]
        gardees = [o for o in gardees if not any(_depasse(x, o) for x in gardees)]
        return sorted(gardees, key=lambda o: (o.prix, -o.puissance)), len(mieux) - len(ici)

    def memoires(self):
        """[Option] pour avoir plus de mémoire sans changer de carte mère. `puissance` : Go en tout."""
        m, liste = self.pc.memoire, []
        if m.soudees or not m.sorte or self.pc.forme != TOUR and not m.petites:
            return []
        suite = " portable" if m.petites else ""
        pleines, vides = [x for x in m.places if x], m.places.count(0)
        kit = lambda go: self._piece("memoire", f"{m.sorte} {go}{suite}")
        nouvelle = lambda cle, nom, prix, go, mots: liste.append(Option(cle, prix, go, [Achat("ram", nom, prix, mots)]))
        barrette = lambda go: f"{m.sorte} {go:g} Go" + " SODIMM" * m.petites
        if len(pleines) == 1 and vides and (double := kit(round(m.go * 2))):
            nouvelle(f"+{m.go:g}", f"Une deuxième barrette de {m.go:g} Go", round(double.prix / 2), m.go * 2, barrette(m.go))
        elif len(pleines) == 2 and vides >= 2 and m.sorte != "DDR5" and (autre := kit(round(m.go))):  # en DDR5, quatre barrettes tournent bien moins vite
            nouvelle(f"+{m.go:g}", f"Deux barrettes de {m.go / 2:g} Go en plus", autre.prix, m.go * 2, barrette(m.go / 2))
        for go in (16, 32, 64):
            if go > m.go and (x := kit(go)):
                nouvelle(x.cle, x.nom, x.prix, go, a_chercher(x.nom))
        return liste

    def disques(self):
        """[Option] : les SSD, le genre qui entre à coup sûr d'abord. `puissance` : Go."""
        deja = sum(d.genre == "SSD NVMe" for d in self.pc.disques)
        vieux = self.prise in ("LGA1150", "LGA1155", "LGA1156", "AM3+", "FM2", "FM2+") or self.pc.memoire.sorte == "DDR3"  # pas d'emplacement M.2
        genres = ("SATA",) if vieux else ("SATA", "NVMe") if deja >= 2 and self.pc.forme == TOUR else ("NVMe",)
        return [self._option({"ssd": x.cle}, int(x.cle.split()[1])) for g in genres for (genre, _), x in self.catalogue.pieces.items() if genre == "disque" and x.cle.startswith(g)]

    # -------- effets

    def rapports(self, choix):
        """Combien de fois plus puissants que les siens ; None : on ne connaît pas le sien."""
        cpu, gpu = self.cpu(choix), self.gpu(choix)
        r = lambda neuf, ancien: 1 if neuf is None else neuf / ancien if ancien else None
        # Une seule barrette bride le processeur : en avoir deux fait gagner de 10 à 20 % d'images.
        double = 1.1 if sum(1 for x in self.pc.memoire.places if x) == 1 and self.memoire_neuve(choix) else 1
        rc = r(cpu and cpu.puissance, self.pc.cpu and self.pc.cpu.puissance)
        return rc and rc * double, r(gpu and self.force(gpu), self.force(self.pc.gpu))

    def effet(self, jeu, choix):
        """L'Effet, ou None si le PC est trop mal connu pour l'estimer."""
        rc, rg = self.rapports(choix)
        return estimer(jeu, rc, rg, self.pc.gpu is not None and not self.pc.gpu.go) if rc and rg else None

    def lourd(self, choix):
        """L'Effet sur un jeu récent et exigeant, d'après les seules puissances."""
        ancien_cpu, ancien_gpu = self.pc.cpu and self.pc.cpu.puissance, self.force(self.pc.gpu)
        cpu, gpu = self.cpu(choix), self.gpu(choix)
        if not ancien_cpu or not ancien_gpu:
            return None
        images = lambda c, g: min(c * LOURD_CPU, g * self.lourd_gpu)
        c, g = cpu.puissance if cpu else ancien_cpu, self.force(gpu) if gpu else ancien_gpu
        apres = images(c, g)
        return Effet(images(ancien_cpu, ancien_gpu), apres, 100 * apres / (g * self.lourd_gpu), 100 * apres / (c * LOURD_CPU), True)

    def _points(self, effet, vues=True):
        """Les images que l'écran ne peut pas montrer comptent peu : le jeu répond un peu plus vite, et la pièce servira plus longtemps."""
        if effet is None:
            return 0
        montrees = min(effet.apres, max(self.hz, effet.avant)) if vues else effet.apres
        return 100 * log(montrees / effet.avant) + 15 * log(effet.apres / montrees)

    def gain(self, choix):
        """En points, selon le temps passé sur chaque jeu."""
        heures, total = sum(j.heures for j in self.jeux), 0
        for j in self.jeux if heures else ():
            total += j.heures / heures * self._points(self.effet(j, choix), j.images is not None)
            if j.limite == MEMOIRE and self.memoire_neuve(choix):
                total += j.heures / heures * AISE  # elle ne se remplit plus : moins de saccades, pas plus d'images
        lourd = self._points(self.lourd(choix))
        aise = AISE if choix.get("ssd") and self.windows_lent() else 0
        return aise + ((1 - PART_LOURD) * total + PART_LOURD * lourd if heures else lourd)

    def windows_lent(self):
        """Windows est-il sur un disque dur ?"""
        return any(d.windows and d.genre == "Disque dur" for d in self.pc.disques)

    # -------- les trois idées

    def _essais(self):
        """Toutes les combinaisons qui valent la peine d'être comparées."""
        # Un PC de grande marque refuse souvent un processeur que son fabricant n'a pas prévu : il se choisit à la main, pas sur un conseil.
        cpus = [{}] + [{"cpu": o.cle} for _, liste in self.processeurs() for o in liste if not self.pc.mere.fermee]
        gpus = [{}] + [{"gpu": o.cle} for o in self.cartes()[0]]
        manque = self.pc.memoire.go and max((j.memoire for j in self.jeux), default=0) >= JUSTE
        seule = sum(1 for x in self.pc.memoire.places if x) == 1
        rams = [{}] + ([{"ram": o.cle} for o in self.memoires()[:2]] if manque or seule else [])
        ssds = [{}] + ([{"ssd": self.disques()[0].cle}] if self.windows_lent() else [])
        essais = []
        for c in cpus:
            neuve = c and self.carte_neuve(self.cpu(c))
            siennes = rams
            if neuve and not self.garde_memoire(neuve[1]):  # la mémoire vient avec la carte mère : 32 Go valent parfois mieux que 16
                siennes = [{}] + ([{"ram": f"{neuve[1]} 32"}] if self.go(c) < 32 else [])
            essais += [x for g in gpus for r in siennes for s in ssds if (x := r | c | g | s)]
        return essais

    def _durable(self, choix):
        """Une carte mère neuve « sans compter » doit pouvoir servir longtemps, avec assez de mémoire."""
        cpu = self.cpu(choix)
        neuve = cpu and self.carte_neuve(cpu)
        return not neuve or neuve[0] in DURABLES and self.go(choix) >= 32

    def idees(self):
        """Les Idee, de la moins chère à la plus chère : trois, ou moins s'il n'y a rien d'utile à proposer."""
        essais = [Idee("", x, a, sum(y.prix for y in a), self.gain(x), False) for x in self._essais() if (a := self.achats(x))]
        rien = Idee(NOMS[0], {}, [], 0, 0, False)
        frein = self.frein()
        petite = max([i for i in essais if i.prix <= BUDGETS[0] and i.gain >= max(8, i.prix / 10)], key=lambda i: i.gain - i.prix / 10, default=rien)
        trouvees = [petite]
        utiles = [i for i in essais if petite.prix < i.prix <= BUDGETS[1] and i.gain >= max(8, petite.gain + 5)]
        # D'abord ce qui libère le jeu freiné, quand c'est possible.
        utiles = [i for i in utiles if frein and self._points(self.effet(frein, i.choix)) >= 10] or utiles
        if utiles:
            juste = max(utiles, key=lambda i: i.gain - i.prix / VALEUR)
            if juste.gain < juste.prix / VALEUR:  # rien n'est une vraie affaire : la moins mauvaise, en évitant de dépasser 1 000 €
                juste = max(utiles, key=lambda i: i.gain / i.prix * min(1, 1000 / i.prix))
            trouvees.append(juste)
            folles = [i for i in essais if juste.prix < i.prix <= BUDGETS[2] and i.gain >= juste.gain + 5 and self._durable(i.choix)]
            if folles:
                presque = max(i.gain for i in folles) - 4
                trouvees.append(min((i for i in folles if i.gain >= presque), key=lambda i: i.prix))
        sur = self._sur()
        conseil = max(trouvees, key=lambda i: 0 if not i.prix else i.gain - i.prix / VALEUR if sur and i.gain >= 10 else -1e9)
        return [i._replace(nom=nom, conseil=i is conseil) for nom, i in zip(NOMS, trouvees)]

    def _sur(self):
        """Peut-on conseiller un achat ? Pas à un PC qui a seulement trop chaud, ni sur un jeu dont on n'a pas vu les images : il était peut-être déjà à sa limite."""
        frein = self.frein()
        return frein is None or frein.limite != CHAUD and (frein.images is not None or frein.limite not in (FIL, PROCESSEUR))

    def frein(self):
        """Le jeu le plus joué que quelque chose freine vraiment, ou None."""
        for j in self.jeux:
            if j.limite == MEMOIRE or j.limite == CHAUD:
                return j
            if j.limite in (FIL, PROCESSEUR, GPU, VRAM) and (j.images is None or j.images < self.hz * 0.97):
                return j
        return None
