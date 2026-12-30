"""Le registre des incidents : une fiche par problème, et chacun de ses passages.

Tout tient dans un seul fichier (incidents.db), sur ce PC. Plusieurs programmes peuvent s'en servir à la fois :
chaque appel ouvre la base, fait une seule chose, et la referme.
"""

import sqlite3
from collections import namedtuple
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

FICHIER, ABIMEE = "incidents.db", "incidents-abimee.db"
CRITIQUE, ELEVEE, MOYENNE, MINEURE = range(4)
GRAVITES = ("Critique", "Élevée", "Moyenne", "Mineure")
NOUVEAU, EN_COURS, DE_RETOUR, RESOLU, IGNORE = "Nouveau", "En cours", "De retour", "Résolu", "Ignoré"
OUVERTS = (NOUVEAU, EN_COURS, DE_RETOUR)
ROUVERT = "Rouvert à la main"
EN_CAUSE = "Pilote sans doute en cause : "

# Les types de bugs, et la famille qui les réunit dans les filtres.
BLEU, ARRET, PLANTAGE, ERREUR_APPLI, BLOCAGE, LENTEUR = "Écran bleu", "Arrêt brutal du PC", "Plantage d'application", "Erreur d'application", "Blocage", "Ralentissement"
WINDOWS, SERVICE, MAJ, PILOTE, RESEAU, MATERIEL, SECURITE = "Erreur de Windows", "Service", "Mise à jour", "Pilote", "Réseau", "Matériel", "Sécurité"
FAMILLES = {
    "Le PC": (BLEU, ARRET, BLOCAGE, LENTEUR),
    "Applications": (PLANTAGE, ERREUR_APPLI),
    "Matériel": (MATERIEL, PILOTE),
    "Réseau": (RESEAU,),
    "Windows": (WINDOWS, SERVICE, MAJ, SECURITE),
}

PLANTAGES = (BLEU, ARRET, PLANTAGE, BLOCAGE)  # ce que compte « jours sans plantage »

MEME_FOIS = timedelta(minutes=10)  # une panne écrit souvent plusieurs lignes d'affilée
RECENT = timedelta(days=30)
REPETE = 3  # à partir de combien de fois, en 30 jours, un problème est dit récurrent
TEXTES = 50  # les détails techniques gardés par fiche : les plus récents. Les dates, elles, restent toutes
LONGUEUR = 12000

# Ce que l'enquête (enquete.py) sait dire d'un problème, à un moment donné.
#   cle : ce qui réunit deux passages du même problème ; repete : sa gravité s'il revient souvent
#   marque : reconnaît un rapport déjà lu ; ajout : ne fait que compléter un passage tout proche, s'il y en a un
#   etat : dure jusqu'à ce que finir(cle) dise que c'est passé ; groupe : plusieurs lignes de suite ne font qu'une fois
Constat = namedtuple(
    "Constat",
    "cle genre composant titre description cause gravite solution bouton lien quand texte rapports marque repete ajout etat groupe",
    defaults=["", "", None, "", "", "", None, False, False, True],
)
Fiche = namedtuple(
    "Fiche",
    "numero cle genre composant titre description cause gravite solution bouton lien statut premiere derniere fois recents retours resolu_le jours",
)
Passage = namedtuple("Passage", "quand fin lignes texte rapports")

_TABLES = """
create table if not exists incidents(
  numero integer primary key autoincrement, cle text unique not null, genre text, composant text, titre text, description text, cause text,
  base integer, repete integer, gravite integer, solution text, bouton text, lien text, statut text,
  premiere text, derniere text, fois integer default 0, recents integer default 0, jours integer default 0, retours integer default 0, resolu_le text);
create table if not exists passages(
  numero integer primary key autoincrement, incident integer not null, quand text not null, fin text, lignes integer default 1, texte text, rapports text, marque text);
create index if not exists par_incident on passages(incident, quand);
create index if not exists par_date on passages(quand);
create table if not exists suivi(incident integer not null, quand text not null, quoi text not null);
create table if not exists journaux(nom text primary key, dernier integer not null, lu text);
"""


def nommer(numero):
    """L'identifiant unique d'une fiche."""
    return f"INC-{numero:04d}"


def ecrire_date(quand):
    return quand.isoformat(sep=" ", timespec="seconds")


def _coller(ancien, neuf):
    """Ajoute un texte à un autre, sans répétition ni longueur sans fin."""
    if not neuf or neuf in (ancien or ""):
        return ancien or ""
    ensemble = f"{ancien}\n\n{neuf}" if ancien else neuf
    return ancien if len(ensemble) > LONGUEUR and ancien else ensemble[:LONGUEUR]


class Registre:
    def __init__(self, dossier):
        self.fichier = Path(dossier) / FICHIER

    def _ouvrir(self):
        self.fichier.parent.mkdir(parents=True, exist_ok=True)
        try:
            return self._preparer()
        except sqlite3.OperationalError:  # occupée, ou disque plein : elle n'est pas abîmée
            raise
        except sqlite3.DatabaseError:  # abîmée, par un disque mourant par exemple : mise de côté, et les journaux de Windows en refont une
            self.fichier.replace(self.fichier.with_name(ABIMEE))
            return self._preparer()

    def _preparer(self):
        base = sqlite3.connect(self.fichier, timeout=15, isolation_level=None)
        try:
            base.row_factory = sqlite3.Row
            if base.execute("pragma user_version").fetchone()[0] == 0:
                base.executescript(_TABLES + "pragma user_version=1;")
        except BaseException:
            base.close()
            raise
        return base

    def _ecrire(self, faire):
        """Tout ou rien : une coupure de courant ne laisse pas une fiche à moitié écrite."""
        with closing(self._ouvrir()) as base:
            base.execute("begin immediate")
            try:
                reponse = faire(base)
            except BaseException:
                base.execute("rollback")
                raise
            base.execute("commit")
            return reponse

    # ------------------------------------------------------------ noter

    def journaux(self):
        """{journal de Windows: numéro du dernier évènement lu}"""
        with closing(self._ouvrir()) as base:
            return {x["nom"]: x["dernier"] for x in base.execute("select * from journaux")}

    def noter(self, constats, lus=None, avant=None, maintenant=None):
        """Range ces constats, du plus ancien au plus récent. Rend les numéros des fiches qui ont un nouveau passage.

        `lus` : {journal: dernier numéro lu}, écrit avec eux ; `avant` : ce qu'il était au moment de lire. Si un autre
        Vigie est passé entre-temps, rien n'est écrit : tout serait compté deux fois."""
        maintenant = maintenant or datetime.now()

        def faire(base):
            if avant is not None and {x["nom"]: x["dernier"] for x in base.execute("select * from journaux")} != avant:
                return []
            touchees = {}
            for constat in sorted(constats, key=lambda x: x.quand):
                numero = self._ranger(base, constat)
                if numero:
                    touchees[numero] = None
            for nom, dernier in (lus or {}).items():
                base.execute("insert into journaux values(?,?,?) on conflict(nom) do update set dernier=excluded.dernier, lu=excluded.lu", (nom, dernier, ecrire_date(maintenant)))
            self._juger(base, touchees, maintenant)
            return list(touchees)

        return self._ecrire(faire)

    def _ranger(self, base, c):
        """Un passage de plus, ou un complément du dernier. Rend le numéro de la fiche s'il s'agit d'un nouveau passage."""
        quand = ecrire_date(c.quand)
        fiche = base.execute("select * from incidents where cle=?", (c.cle,)).fetchone()
        if fiche:
            numero = fiche["numero"]
            if c.marque:
                connu = base.execute("select numero, texte, rapports from passages where incident=? and marque=?", (numero, c.marque)).fetchone()
                if connu:
                    if c.ajout:
                        base.execute("update passages set texte=?, rapports=? where numero=?", (_coller(connu["texte"], c.texte), _coller(connu["rapports"], c.rapports), connu["numero"]))
                    return None
            if c.etat and fiche["statut"] in (EN_COURS, IGNORE):
                return None  # toujours le même, ou elle ne veut plus en entendre parler
            revenu = fiche["statut"] == RESOLU and (c.etat or quand > (fiche["resolu_le"] or ""))
            debut, fin = ecrire_date(c.quand - MEME_FOIS), ecrire_date(c.quand + MEME_FOIS)
            if c.groupe or c.ajout:
                proche = base.execute(
                    "select * from passages where incident=? and quand<=? and coalesce(fin, quand)>=? order by abs(julianday(quand)-julianday(?)) limit 1", (numero, fin, debut, quand)
                ).fetchone()
                distincts = proche and c.marque and proche["marque"]  # deux rapports différents sont deux passages
                if proche and not distincts and not (revenu and not c.etat):
                    base.execute(
                        "update passages set quand=min(quand,?), fin=max(coalesce(fin,quand),?), lignes=lignes+?, texte=?, rapports=?, marque=coalesce(nullif(marque,''),?) where numero=?",
                        (quand, quand, 0 if c.ajout else 1, _coller(proche["texte"], c.texte) if c.ajout else proche["texte"], _coller(proche["rapports"], c.rapports), c.marque, proche["numero"]),
                    )
                    base.execute("update incidents set derniere=max(derniere,?) where numero=?", (quand, numero))
                    if c.etat and revenu:
                        base.execute("update incidents set statut=?, resolu_le=null where numero=?", (EN_COURS, numero))
                    return None
        else:
            numero = base.execute("insert into incidents(cle, statut, premiere, derniere) values(?,?,?,?)", (c.cle, EN_COURS if c.etat else NOUVEAU, quand, quand)).lastrowid
        if not fiche or quand >= fiche["derniere"]:  # ce qu'on en sait de plus récent
            base.execute(
                "update incidents set genre=?, composant=?, titre=?, description=?, cause=?, base=?, repete=?, solution=?, bouton=?, lien=? where numero=?",
                (c.genre, c.composant, c.titre, c.description, c.cause, c.gravite, c.gravite if c.repete is None else c.repete, c.solution, c.bouton, c.lien, numero),
            )
        base.execute("insert into passages(incident, quand, texte, rapports, marque) values(?,?,?,?,?)", (numero, quand, (c.texte or "")[:LONGUEUR], c.rapports or "", c.marque or ""))
        base.execute("update incidents set premiere=min(premiere,?), derniere=max(derniere,?) where numero=?", (quand, quand, numero))
        if fiche and revenu:
            base.execute("update incidents set statut=?, retours=retours+1, resolu_le=null where numero=?", (EN_COURS if c.etat else DE_RETOUR, numero))
            base.execute("insert into suivi values(?,?,?)", (numero, quand, "De retour après avoir été résolu"))
        elif fiche and c.etat:
            base.execute("update incidents set statut=? where numero=?", (EN_COURS, numero))
        return numero

    def _juger(self, base, numeros, maintenant):
        """Compte les passages, revoit la gravité, et classe ce qui n'est pas revenu depuis 30 jours."""
        limite = ecrire_date(maintenant - RECENT)
        for numero in numeros:
            base.execute(
                """update incidents set fois=(select count(*) from passages where incident=:n), recents=(select count(*) from passages where incident=:n and quand>=:l),
                jours=(select count(distinct substr(quand,1,10)) from passages where incident=:n and quand>=:l) where numero=:n""",
                {"n": numero, "l": limite},
            )
            base.execute("update incidents set gravite=case when recents>=? then min(base,repete) else base end where numero=?", (REPETE, numero))
            base.execute(
                "update passages set texte='' where incident=? and texte<>'' and numero not in (select numero from passages where incident=? order by quand desc limit ?)", (numero, numero, TEXTES)
            )
        passes = [x["numero"] for x in base.execute("select numero from incidents where statut in (?,?) and derniere<? and numero not in (select incident from suivi where quoi=?)", (NOUVEAU, DE_RETOUR, limite, ROUVERT))]  # rouvert à la main : à elle de le refermer
        for numero in passes:
            self._classer(base, numero, RESOLU, "Classé par Vigie : pas revenu depuis 30 jours", maintenant)

    def _classer(self, base, numero, statut, quoi, maintenant):
        base.execute("update incidents set statut=?, resolu_le=? where numero=?", (statut, ecrire_date(maintenant) if statut == RESOLU else None, numero))
        base.execute("insert into suivi values(?,?,?)", (numero, ecrire_date(maintenant), quoi))

    def entretenir(self, maintenant=None):
        """Une fois par jour : les fiches vieillissent même quand rien n'arrive."""
        maintenant = maintenant or datetime.now()
        self._ecrire(lambda base: self._juger(base, [x["numero"] for x in base.execute("select numero from incidents where recents>0").fetchall()], maintenant))

    def finir(self, cles, pourquoi="Résolu : Vigie ne voit plus le problème", maintenant=None):
        """Ces problèmes qui duraient sont passés."""
        maintenant = maintenant or datetime.now()

        def faire(base):
            for cle in cles:
                x = base.execute("select numero from incidents where cle=? and statut=?", (cle, EN_COURS)).fetchone()
                if x:
                    base.execute("update passages set fin=? where numero=(select max(numero) from passages where incident=?)", (ecrire_date(maintenant), x["numero"]))
                    self._classer(base, x["numero"], RESOLU, pourquoi, maintenant)

        if cles:
            self._ecrire(faire)

    def en_cours(self, debut=""):
        """Les clés des problèmes qui durent encore, d'après la base."""
        with closing(self._ouvrir()) as base:
            return {x["cle"] for x in base.execute("select cle from incidents where statut=?", (EN_COURS,)) if x["cle"].startswith(debut)}

    def donner_les_pilotes(self, pilotes):
        """L'accès complet est arrivé après coup : les écrans bleus déjà notés disent enfin quel pilote. `pilotes` : {fichier d'écran bleu: pilote}."""

        def faire(base):
            for f in [x for x in self._fiches(base, "where genre=?", BLEU) if sans_pilote(x)]:
                marques = base.execute("select marque from passages where incident=? order by quand desc", (f.numero,))
                pilote = next((pilotes[x["marque"]] for x in marques if pilotes.get(x["marque"])), "")
                if pilote:
                    base.execute("update incidents set cause=?, composant=? where numero=?", (f"{EN_CAUSE}{pilote}. {f.cause}", pilote, f.numero))

        self._ecrire(faire)

    # ------------------------------------------------------------ ce que décide la personne

    def decider(self, numero, statut, maintenant=None):
        """Résolu, ignoré ou rouvert à la main."""
        quoi = {RESOLU: "Marqué comme résolu", IGNORE: "Ignoré", NOUVEAU: ROUVERT}[statut]
        self._ecrire(lambda base: self._classer(base, numero, statut, quoi, maintenant or datetime.now()))

    def raconter(self, numero, quoi, maintenant=None):
        """Une ligne de plus dans le suivi d'une fiche : ce que la personne a fait faire."""
        self._ecrire(lambda base: base.execute("insert into suivi values(?,?,?)", (numero, ecrire_date(maintenant or datetime.now()), quoi)))

    # ------------------------------------------------------------ lire

    def _fiches(self, base, suite, *valeurs):
        champs = ", ".join(Fiche._fields)
        return [
            Fiche(**{**dict(x), "premiere": datetime.fromisoformat(x["premiere"]), "derniere": datetime.fromisoformat(x["derniere"])}) for x in base.execute(f"select {champs} from incidents {suite}", valeurs)
        ]

    def lister(self):
        """Toutes les fiches, la plus récente d'abord."""
        with closing(self._ouvrir()) as base:
            return self._fiches(base, "order by derniere desc, numero desc")

    def fiche(self, numero):
        with closing(self._ouvrir()) as base:
            return next(iter(self._fiches(base, "where numero=?", numero)), None)

    def passages(self, numero, combien=200):
        """Chaque fois que c'est arrivé, la plus récente d'abord."""
        with closing(self._ouvrir()) as base:
            lus = base.execute("select * from passages where incident=? order by quand desc, numero desc limit ?", (numero, combien))
            return [Passage(datetime.fromisoformat(x["quand"]), datetime.fromisoformat(x["fin"]) if x["fin"] else None, x["lignes"], x["texte"] or "", x["rapports"] or "") for x in lus]

    def suivi(self, numero):
        """[(quand, ce qui a changé)] du plus ancien au plus récent."""
        with closing(self._ouvrir()) as base:
            return [(datetime.fromisoformat(x["quand"]), x["quoi"]) for x in base.execute("select * from suivi where incident=? order by quand, rowid", (numero,))]

    def autour(self, debut, fin):
        """[(quand, genre, titre)] : ce qui s'est passé entre ces deux moments."""
        with closing(self._ouvrir()) as base:
            return [
                (datetime.fromisoformat(x["quand"]), x["genre"], x["titre"])
                for x in base.execute("select p.quand, i.genre, i.titre from passages p join incidents i on i.numero=p.incident where p.quand between ? and ? order by p.quand", (ecrire_date(debut), ecrire_date(fin)))
            ]

    def ages(self, maintenant=None):
        """Pour chaque plantage de l'année, combien de jours ont passé depuis. Ce qu'elle a choisi d'ignorer ne compte pas."""
        jour = (maintenant or datetime.now()).date()
        with closing(self._ouvrir()) as base:
            lus = base.execute(
                f"select substr(p.quand,1,10) as jour from passages p join incidents i on i.numero=p.incident where i.genre in ({','.join('?' * len(PLANTAGES))}) and i.statut<>? and p.quand>=? order by p.quand desc",
                (*PLANTAGES, IGNORE, (jour - timedelta(days=365)).isoformat()),
            )
            return tuple(max(0, (jour - date.fromisoformat(x["jour"])).days) for x in lus)

    def signature(self):
        """Change dès que la base change : la page ne relit que quand il le faut."""
        try:
            etat = self.fichier.stat()
            return etat.st_mtime_ns, etat.st_size
        except OSError:
            return None


def sans_pilote(fiche):
    """Un écran bleu dont on ne sait pas encore quel pilote l'a causé."""
    return fiche.genre == BLEU and EN_CAUSE not in fiche.cause


def recurrent(fiche):
    return fiche.recents >= REPETE and fiche.jours >= 2 or fiche.retours > 0
