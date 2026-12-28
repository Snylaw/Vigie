"""Déduit les problèmes probables à partir des journaux, du Wi-Fi et du dernier test.

Chaque règle est une fonction qui renvoie des Constat ; aucune ne touche au réseau.
"""

import csv
import re
from collections import Counter, namedtuple
from datetime import datetime, timedelta
from pathlib import Path

import liaisons
import rythme
from bande import BON_SIGNAL, est_lente, meme_box
from moteur import ACCES, CAUSES, DATE, DNS, LIGNE, LOCAL, LOIN, OK, OPERATEUR, SERVICE, classer, nombre
from performances import LIBRE, PLAFOND, VERDICTS, Resume
from programmes import INCONNU

JOURS = 7
RECLAMER = "Si ça se répète, clique sur « Copier un bilan » et envoie-le à ton opérateur."
PROBLEME, CONSEIL, BIEN, INFO = range(4)  # aussi l'ordre d'affichage
HAUSSE_EN_CHARGE_MS = 50
DESCENTE_FAIBLE = 100  # Mbit/s : bas pour une fibre
PIC_MS = 100  # une box en bonne santé répond en moins de 20 ms
PIC_INTERNET_MS = 150
RETOUR_S = 30  # on signale un lag quelques secondes après l'avoir senti
ESSAI_MIN = 30  # minutes de mesures, avant comme après, pour comparer
ESSAI_LONG = 120  # minutes après lesquelles une absence de différence veut dire quelque chose
PC_SATURE, MEMOIRE_PLEINE = 90, 93  # %
PAS_LA_CONNEXION, CE_PC, TROP_TOT = "Pas la connexion", "Ce PC", "Pas assez de mesures"
RESEAU = "Réseau utilisé"  # n'entre pas dans le bilan : le nom d'un Wi-Fi peut dire où on habite
PART_PICS = 0.1  # part des minutes avec un pic à partir de laquelle on le ressent

# `faire` : étapes, dans l'ordre ; `innocents` : ce qui est hors de cause.
Constat = namedtuple("Constat", "gravite titre explication conseil faire innocents", defaults=["", (), ()])


class Historique:
    def __init__(self, incidents, minutes, lags=(), essai=None, avant=(0, 0), apres=(0, 0), rythme=None, duels=(), duel_essai=None):
        self.incidents = incidents  # lignes d'incidents.csv
        self.minutes = minutes  # temps surveillé, par heure et par liaison
        self.lags = lags  # lignes de lags.csv
        self.essai = essai  # ligne d'essai.csv, ou None
        self.rythme = rythme  # rythme.Rythme, sur quatre semaines
        self.duels = duels  # [liaisons.Duel], sur quatre semaines
        self.avant, self.apres = avant, apres  # (minutes surveillées, minutes avec un à-coup)
        self.duel_essai = duel_essai  # liaisons.Duel de l'avant et de l'après, s'ils ont assez d'heures en commun

    @property
    def heures(self):
        return sum(int(m["mesures"]) for m in self.minutes) / 3600


JEU_GO = 50  # pour dire un débit autrement qu'en Mbit/s
_ENTIER, _ENTIER_OU_RIEN = re.compile(r"[0-9]+"), re.compile(r"[0-9]*")
# Les colonnes que Vigie calcule. « fin » est vide pendant un essai.
FORMES = {
    "minute": DATE, "début": DATE, "heure": DATE, "fin": re.compile(f"({DATE.pattern})?"), "mesures": _ENTIER, "durée (s)": _ENTIER,
    "date": DATE, "descente (Mbit/s)": _ENTIER_OU_RIEN, "montée (Mbit/s)": _ENTIER_OU_RIEN,
    "box max (ms)": _ENTIER_OU_RIEN, "internet max (ms)": _ENTIER_OU_RIEN, "pire temps (ms)": _ENTIER_OU_RIEN, "images/s": _ENTIER_OU_RIEN, "images/s au pire": _ENTIER_OU_RIEN,
}


def _lire(chemin):
    """Les lignes d'un journal. Celles qu'une coupure de courant ou un tableur a abîmées sont sautées : une seule empêcherait Vigie de s'ouvrir."""
    try:
        with chemin.open(newline="", encoding="utf-8-sig", errors="replace") as f:
            lignes = csv.DictReader(f, delimiter=";", restval="")
            formes = [(nom, FORMES[nom]) for nom in lignes.fieldnames or () if nom in FORMES]
            if not any(forme is DATE for _, forme in formes):  # en-tête illisible
                return
            for x in lignes:
                if all(forme.fullmatch(x[nom]) for nom, forme in formes):
                    yield x
    except (OSError, csv.Error):
        return


def charger(dossier, maintenant=None, habitudes=True):
    """`habitudes` : relire aussi quatre semaines, pour les heures où ça bugue et la meilleure liaison."""
    depuis = ((maintenant or datetime.now()) - timedelta(days=JOURS)).strftime("%Y-%m-%d %H:%M")
    dossier = Path(dossier)
    essai = next(_lire(dossier / "essai.csv"), None)
    if essai and (essai["fin"] or essai["début"]) < depuis:
        essai = None
    cotes = {"avant": [0, 0], "apres": [0, 0]}
    # Cumulé au fil de la lecture : une semaine fait 10 000 lignes, inutile de les garder.
    temps, lignes, pics = Counter(), Counter(), Counter()
    temps_essai, pics_essai = Counter(), Counter()
    for chemin in sorted(dossier.glob("mesures-*.csv")):
        if chemin.stem[8:] >= depuis[:10]:
            for m in _lire(chemin):
                if m["minute"] >= depuis:
                    cle = m["minute"][:13], m["liaison"]
                    temps[cle] += int(m["mesures"])
                    lignes[cle] += 1
                    pics[cle] += _a_coup_local(m)
                    cote = essai and _cote(essai, m)
                    if cote:
                        a_coup = _a_coup_local(m) or int(m["internet max (ms)"] or PIC_INTERNET_MS) >= PIC_INTERNET_MS or m["internet pertes"] != "0"
                        cotes[cote][0] += 1
                        cotes[cote][1] += a_coup
                        temps_essai[m["minute"][:13], cote] += int(m["mesures"])
                        pics_essai[m["minute"][:13], cote] += a_coup
    minutes = [{"minute": c[0], "liaison": c[1], "mesures": n, "minutes": lignes[c], "pics": pics[c]} for c, n in temps.items()]
    incidents = list(_lire(dossier / "incidents.csv"))
    heures = rythme.calculer(dossier, incidents, maintenant) if habitudes else None
    duels = liaisons.comparer_tout(dossier, incidents, maintenant) if habitudes else ()
    incidents = [i for i in incidents if i["début"] >= depuis]
    lags = [x for x in _lire(dossier / "lags.csv") if x["heure"] >= depuis]
    return Historique(incidents, minutes, lags, essai, **cotes, rythme=heures, duels=duels, duel_essai=liaisons.comparer(temps_essai, pics_essai, "avant", "apres"))


def dernier_test(dossier):
    """(date, Mbit/s reçus, Mbit/s envoyés) du dernier test qui a donné les deux, ou None."""
    lus = [x for x in _lire(Path(dossier) / "tests.csv") if x.get("descente (Mbit/s)") and x.get("montée (Mbit/s)")]
    return (datetime.fromisoformat(lus[-1]["date"]), lus[-1]["descente (Mbit/s)"], lus[-1]["montée (Mbit/s)"]) if lus else None


def lire_parties(dossier):
    return list(_lire(Path(dossier) / "parties.csv"))


def comparer_wifi(dossier):
    """Le liaisons.Duel des deux bandes du Wi-Fi, ou None."""
    return _entre_bandes(liaisons.comparer_tout(dossier, _lire(Path(dossier) / "incidents.csv")))


def _entre_bandes(duels):
    return liaisons.entre(duels, liaisons.LENTE, liaisons.RAPIDE)


def vaut_le_5_ghz(duel):
    """Faut-il conseiller le 5 GHz contre les bugs ? Oui, sauf si les mesures d'ici disent qu'on n'y gagne rien."""
    return not duel or duel.net and duel.mieux == liaisons.RAPIDE


def _a_coup_local(m):
    return int(m["box max (ms)"] or PIC_MS) >= PIC_MS or m["box pertes"] != "0"


def _cote(essai, m):
    """De quel côté de l'essai tombe cette minute, ou None si elle ne compte pas."""
    # La minute du changement elle-même est à cheval : écartée.
    if m["minute"] < essai["début"][:16]:
        return "avant" if m["liaison"] == essai["liaison avant"] else None
    if m["minute"] > essai["début"][:16] and (not essai["fin"] or m["minute"] < essai["fin"][:16]):
        # Câble ou autre bande : ne compter qu'une fois le changement vraiment fait. Réglage du Wi-Fi : à bande égale.
        meme = m["liaison"] == essai["liaison avant"]
        return "apres" if {CABLE: not meme, BANDE: not meme, STABLE: meme}.get(essai["quoi"], True) else None
    return None


def _temps(heures):
    return f"{round(heures * 60)} min" if heures < 1 else f"{nombre(heures)} h"


def _fois(n, mot="incident"):
    return f"{n} {mot}{'s' if n > 1 else ''}"


# ---------------------------------------------------------------- le Wi-Fi


def regles_wifi(reseau, voisins, duel=None):
    wifi = reseau.get("wifi")
    if reseau.get("liaison") == "Câble":
        return [Constat(BIEN, "Ton PC est branché en câble", "C'est la liaison la plus stable : le Wi-Fi ne peut pas être en cause.")]
    if not wifi:
        return []
    constats = []
    signal = wifi["signal"] or 0
    if signal and signal < 60:
        constats.append(
            Constat(
                PROBLEME if signal < 40 else CONSEIL,
                f"Le signal Wi-Fi est {'très ' if signal < 40 else ''}faible ({signal} %)",
                "Plus le signal est faible, plus il y a de pertes et de ralentissements.",
                "Rapproche le PC de la box, dégage-la (pas dans un meuble), ou passe par un câble.",
            )
        )
    if not est_lente(wifi):
        return constats
    # Sous le même nom, c'est regles_reseau() qui l'explique : il n'y a rien à choisir dans Windows.
    rapides = [v for v in voisins if meme_box(v, wifi) and v["bande"].startswith("5") and v["ssid"] != wifi["ssid"]]
    if rapides and (rapides[0]["signal"] or 0) >= BON_SIGNAL and vaut_le_5_ghz(duel):
        constats.append(
            Constat(
                CONSEIL,
                "Ton PC est sur la bande Wi-Fi la plus encombrée",
                f"Il utilise le 2,4 GHz, partagé avec les voisins. Ta box propose aussi le 5 GHz, plus rapide, "
                f"et ton PC le capte à {rapides[0]['signal']} %.",
                f"Dans Optimisation, « Rester en 5 GHz » te met sur « {rapides[0]['ssid']} » et t'y garde, même après un démarrage.",
            )
        )
    # En 2,4 GHz, deux canaux séparés de moins de 5 se marchent dessus.
    autres = [v for v in voisins if v["canal"] and v["canal"] <= 14 and not meme_box(v, wifi) and (v["signal"] or 0) >= 20]
    if wifi["canal"] and autres:

        def gene(canal):
            return sum(v["signal"] for v in autres if abs(v["canal"] - canal) < 5)

        meilleur = min((1, 6, 11), key=gene)
        if gene(wifi["canal"]) >= 100 and gene(meilleur) * 2 <= gene(wifi["canal"]):
            constats.append(
                Constat(
                    CONSEIL,
                    f"Le canal Wi-Fi {wifi['canal']} est encombré",
                    "Des box voisines émettent sur le même canal ou juste à côté.",
                    f"Dans les réglages Wi-Fi de la box, choisis le canal {meilleur} en 2,4 GHz.",
                )
            )
    return constats


def regles_reseau(reseau, voisins):
    """Le réseau et la bande, tels que Windows les annonce : beaucoup de box donnent le même nom à leurs deux bandes."""
    wifi = reseau.get("wifi")
    if not wifi or not wifi["bande"]:
        return []
    texte = f"D'après Windows : canal {wifi['canal']}, signal {wifi['signal']} %."
    conseil = ""
    autres = sorted({v["bande"].strip() for v in voisins if v["ssid"] == wifi["ssid"] and meme_box(v, wifi)} - {wifi["bande"], ""})
    if autres:
        texte += f" Ta box émet aussi en {' et '.join(autres)} sous ce même nom : c'est ton PC qui choisit, et il peut changer sans te prévenir."
        conseil = "Pour choisir toi-même, donne un nom différent à chaque bande dans les réglages de ta box."
    return [Constat(INFO, f"{RESEAU} : « {wifi['ssid']} », en {wifi['bande']}", texte, conseil)]


# ---------------------------------------------------------------- le test


def regles_test(test, duel=None):
    if not test:
        return []
    constats = []
    if test.descente.debit is None and test.montee.debit is None:
        return [Constat(INFO, "Le débit n'a pas pu être mesuré", "Le serveur de test n'a pas répondu.", "Relance le test dans quelques minutes.")]
    cable = test.liaison.startswith("Câble")
    mieux = "en 5 GHz ou en câble" if liaisons.nommer(test.liaison) == liaisons.LENTE and vaut_le_5_ghz(duel) else "en câble"
    for phase, quand, exemples in (
        (test.descente, "télécharge", "un téléchargement, une mise à jour de jeu"),
        (test.montee, "envoie des données", "une sauvegarde en ligne, un envoi de vidéo, un stream"),
    ):
        if phase.debit is None or phase.net is None or test.repos.net is None:
            continue
        hausse_box = (phase.box or 0) - (test.repos.box or 0)
        hausse_ligne = (phase.net - (phase.box or 0)) - (test.repos.net - (test.repos.box or 0))
        pertes = f", avec {round(phase.pertes * 100)} % de réponses perdues" if phase.pertes >= 0.05 else ""
        if hausse_box >= HAUSSE_EN_CHARGE_MS:
            constats.append(
                Constat(
                    PROBLEME,
                    f"{'La liaison avec la box' if cable else 'Le Wi-Fi'} sature quand ton PC {quand}",
                    f"La box répond en {test.repos.box} ms au repos, mais en {phase.box} ms pendant ce temps{pertes}. "
                    f"Les jeux, les appels et les pages web rament alors, même si la ligne va bien.",
                    f"Évite {exemples} pendant que tu joues ou que tu es en appel"
                    + ("." if cable else f", et passe {mieux}."),
                )
            )
        elif hausse_ligne >= HAUSSE_EN_CHARGE_MS:
            constats.append(
                Constat(
                    PROBLEME,
                    f"La ligne sature quand ton PC {quand}",
                    f"Internet répond en {test.repos.net} ms au repos, mais en {phase.net} ms pendant ce temps{pertes}. "
                    f"La box, elle, répond toujours bien.",
                    f"Limite la vitesse dans le logiciel concerné ({exemples}).",
                )
            )
    d, m = test.descente.debit, test.montee.debit
    mesures = f"Téléchargement {nombre(d) if d else '?'} Mbit/s, envoi {nombre(m) if m else '?'} Mbit/s ({test.liaison}, {test.date[11:]})."
    if d and d < DESCENTE_FAIBLE:
        cause = "Le Wi-Fi 2,4 GHz plafonne souvent à ce niveau." if "2,4" in test.liaison else "C'est peu si tu as la fibre."
        constats.append(Constat(CONSEIL, f"Débit limité : {nombre(d)} Mbit/s", f"{mesures} {cause}", "Vérifie que rien d'autre ne télécharge, puis refais le test." if cable else f"Refais le test {mieux} pour comparer."))
    else:
        constats.append(Constat(INFO, "Débit mesuré", mesures))
    if not any(c.gravite == PROBLEME for c in constats):
        constats.append(Constat(BIEN, "Ta connexion tient bien, même très utilisée", "Le temps de réponse reste correct pendant un gros téléchargement et un gros envoi."))
    return constats


def resumer_test(test):
    """Le résultat en un coup d'œil : (nombre, unité, titre, détail, couleur)."""
    d, m = test.descente.debit, test.montee.debit
    premier = regles_test(test)[0]
    if not d:
        pourquoi = f"Le serveur de test limite les essais : réessaie dans {test.attendre} min." if test.attendre else "Le serveur de test n'a pas répondu. Réessaie dans quelques minutes."
        return (nombre(m), "Mbit/s", "En envoi seulement", pourquoi, "alerte") if m else ("–", "", "Débit non mesuré", pourquoi, "alerte")
    lignes = ["En téléchargement. " + (f"Envoi : {nombre(m)} Mbit/s" if m else "Envoi non mesuré")]
    minutes = round(JEU_GO * 8000 / d / 60)
    lignes.append(f"Un jeu de {JEU_GO} Go : {f'{minutes // 60} h {minutes % 60:02d}' if minutes >= 60 else f'{max(1, minutes)} min'}")
    if premier.gravite == PROBLEME:
        return nombre(d), "Mbit/s", premier.titre, lignes[0], "alerte"
    return nombre(d), "Mbit/s", "Débit faible" if premier.gravite == CONSEIL else "Ta connexion tient bien", "\n".join(lignes), "alerte" if premier.gravite == CONSEIL else "ok"


# ---------------------------------------------------------------- l'historique


def _duree(secondes):
    return f"{round(secondes)} s" if secondes < 120 else f"{round(secondes / 60)} min"


def expliquer(i):
    """(résumé, explication, programme en cause) d'une ligne d'incidents.csv."""
    coupure = i["nature"] == "Coupure"
    cable = "Câble" in i["liaison"]
    d = _duree(int(i["durée (s)"]))
    programme = (i.get("programme") or "").removeprefix("sans doute ")
    if programme == INCONNU:
        programme = ""
    # Sans gros trafic, le programme le plus actif n'y est pour rien : ne pas l'accuser.
    coupable = ""
    if i["PC chargé"] == "oui":
        coupable = f"{programme or 'Non identifié'}, {i.get('programme (Mbit/s)') or '?'} Mbit/s"
    if i["cause"] == CAUSES[LOCAL]:
        if i["Wi-Fi coupé"] == "oui":
            return "Wi-Fi déconnecté", f"Ton PC a perdu le Wi-Fi pendant {d}. Ta ligne internet n'y est pour rien.", coupable
        if coupure:
            resume, texte = "Box injoignable", f"Pendant {d}, ta box ne répondait presque plus à ton PC."
        else:
            resume = "Box lente à répondre" if cable else "Wi-Fi ralenti"
            texte = f"Pendant {d}, ta box a mis jusqu'à {i['pire temps (ms)']} ms à répondre, au lieu de moins de 20 ms normalement."
        if i.get("recherche Wi-Fi"):
            qui = i["recherche Wi-Fi"]
            pourquoi = "" if qui == "oui" else f" : {qui} venait de demander où se trouve ton PC, et Windows le devine grâce aux Wi-Fi autour de toi"
            return "Recherche de réseaux", f"{texte} Ta carte Wi-Fi cherchait d'autres réseaux à ce moment-là{pourquoi}. Elle ne sait pas faire les deux à la fois.", coupable
        if coupable:
            suite = f"Au même moment, {programme or 'un programme'} utilisait beaucoup la connexion : c'est sans doute la cause."
        else:
            suite = f"Aucun programme n'en demandait trop : ça vient {'du câble ou de la box' if cable else 'du Wi-Fi (ou de la box)'}, pas de ta ligne internet."
        return resume, f"{texte} {suite}", coupable
    if i["cause"] == CAUSES[LIGNE]:
        ou = {
            ACCES: "Ça coinçait entre la box et ton opérateur (box, prise ou fibre).",
            OPERATEUR: "Ta ligne marchait : ça coinçait chez ton opérateur ou juste après.",
            LOIN: "Ta ligne et ton opérateur allaient bien : ça coinçait plus loin.",
        }.get(i.get("lieu"), "Ça coinçait après la box.")
        fait = "internet ne répondait plus" if coupure else f"internet a mis jusqu'à {i['pire temps (ms)']} ms à répondre"
        suite = f" {programme or 'Un programme'} utilisait beaucoup la connexion à ce moment-là." if coupable else ""
        return "Internet coupé" if coupure else "Internet ralenti", f"Pendant {d}, {fait}, alors que ta box répondait bien. {ou}{suite}", coupable
    if i["cause"] == CAUSES[SERVICE]:
        nom = i.get("lieu") or "Un service"
        fait = "ne répondait plus" if coupure else f"a mis jusqu'à {i['pire temps (ms)']} ms à répondre"
        return f"{nom} en panne" if coupure else f"{nom} ralenti", f"Pendant {d}, {nom} {fait}, alors que ta connexion allait bien. Le problème est chez {nom}, pas chez toi.", coupable
    return "Sites introuvables", f"Pendant {d}, internet marchait, mais le service qui trouve l'adresse des sites (DNS) ne répondait plus.", coupable


def _liaison(reseau):
    wifi = reseau.get("wifi")
    return f"{reseau.get('liaison') or ''} {wifi['bande'] if wifi else ''}".strip()


def conclure(reseau, h):
    """Le problème principal, sur la liaison utilisée en ce moment."""
    liaison = _liaison(reseau)
    # Les bugs d'avant un passage en 5 GHz ou en câble ne disent rien de la situation actuelle.
    ici = [i for i in h.incidents if not liaison or i["liaison"] == liaison]
    temps = [m for m in h.minutes if not liaison or m["liaison"] == liaison]
    heures = sum(int(m["mesures"]) for m in temps) / 3600
    minutes = sum(m.get("minutes", 0) for m in temps)
    pics = sum(m.get("pics", 0) for m in temps)
    a_coups = minutes >= 20 and pics >= PART_PICS * minutes
    causes = Counter(i["cause"] for i in ici)
    services = [i for i in ici if i["cause"] == CAUSES[SERVICE]]
    ici = [i for i in ici if i["cause"] != CAUSES[SERVICE]]
    local, ligne, dns = (causes[CAUSES[c]] for c in (LOCAL, LIGNE, DNS))
    charges = [i for i in ici if i["PC chargé"] == "oui"]
    cable = liaison.startswith("Câble")
    entre = "La liaison avec la box" if cable else "Le Wi-Fi"
    contexte = f"en {_temps(heures)} de surveillance ({liaison or 'Wi-Fi et câble'})"
    innocents = [nom for nom, n in (("ta ligne internet et ton opérateur", ligne), ("le DNS", dns), ("tes programmes", len(charges))) if not n]

    if not ici and not a_coups:
        if heures < 0.5:
            return Constat(INFO, "Pas encore assez de mesures", f"Seulement {_temps(heures)} de surveillance ({liaison or 'Wi-Fi et câble'}).", faire=("Laisse Vigie tourner une heure ou deux, surtout quand tu joues ou que tu regardes des vidéos.",))
        if services:
            nom, fois = Counter(i.get("lieu") or "Un service" for i in services).most_common(1)[0]
            return Constat(INFO, f"{nom} a eu des ratés, pas ta connexion", f"{nom} ramait alors que le reste d'internet répondait bien : {_fois(fois)} {contexte}.", faire=(f"Rien à régler chez toi : attends, ou regarde si {nom} annonce une panne.",), innocents=("la liaison avec la box" if cable else "ton Wi-Fi", *innocents))
        return Constat(BIEN, "Ta connexion va bien", f"Aucun ralentissement ni coupure {contexte}.")

    if len(charges) * 2 > len(ici):
        noms = Counter((i.get("programme") or "").removeprefix("sans doute ") for i in charges)
        del noms[""], noms[INCONNU]
        nom = noms.most_common(1)[0][0] if noms else None
        return Constat(
            PROBLEME,
            f"C'est {nom} qui prend toute la connexion" if nom else "Un programme de ce PC prend toute la connexion",
            f"Il y avait un gros téléchargement ou un gros envoi pendant {len(charges)} incidents sur {len(ici)}, {contexte}.",
            faire=(
                f"Mets {nom or 'ce programme'} en pause quand tu joues ou que tu es en appel, ou limite sa vitesse dans ses réglages.",
                *(() if nom else ("Pour le trouver : Gestionnaire des tâches, onglet Processus, colonne Réseau.",)),
            ),
            innocents=[x for x in innocents if x != "tes programmes"],
        )

    if ligne > local and ligne >= dns:
        lieux = Counter(i.get("lieu") for i in ici if i["cause"] == CAUSES[LIGNE] and i.get("lieu"))
        lieu = lieux.most_common(1)[0][0] if lieux else None
        titre, faire = {
            ACCES: ("Ta ligne coupe entre la box et ton opérateur", ("Vérifie que le câble de la fibre (ou du téléphone) est bien enfoncé des deux côtés.", "Redémarre la box.", RECLAMER)),
            OPERATEUR: ("La panne est chez ton opérateur, pas chez toi", ("Rien à régler chez toi.", RECLAMER)),
            LOIN: ("La panne est plus loin sur internet, pas chez toi", ("Rien à faire : ça revient tout seul.",)),
        }.get(lieu, ("C'est la ligne internet qui coince, pas ton Wi-Fi", ("Redémarre la box.", RECLAMER)))
        situe = f", dont {lieux[lieu]} {lieu}" if lieu else ""
        secondes = sum(int(i["durée (s)"]) for i in ici if i["cause"] == CAUSES[LIGNE])
        return Constat(
            PROBLEME,
            titre,
            f"La box répondait bien, mais pas internet : {_fois(ligne)}{situe}, {_duree(secondes)} au total {contexte}.",
            faire=faire,
            innocents=[x for x in ("la liaison avec la box" if cable else "ton Wi-Fi", *innocents) if x != "ton Wi-Fi" or not local],
        )

    if dns > local:
        return Constat(
            PROBLEME,
            "Internet marche, mais les adresses des sites ne sont plus trouvées",
            f"Le service qui trouve l'adresse des sites (DNS) n'a pas répondu {dns} fois {contexte}.",
            faire=("Dans les réglages réseau de Windows, choisis un autre serveur DNS, par exemple 9.9.9.9.",),
            innocents=innocents,
        )

    # Reste la liaison avec la box : incidents francs, ou à-coups trop courts pour en être.
    preuves = []
    if local:
        pires = [int(i["pire temps (ms)"]) for i in ici if i["cause"] == CAUSES[LOCAL] and i["pire temps (ms)"]]
        jusqua = f", jusqu'à {max(pires)} ms de retard" if pires else ""
        preuves.append(f"Les échanges entre ce PC et la box ont traîné : {_fois(local)}{jusqua}, {contexte}.")
    if a_coups:
        preuves.append(f"Ta connexion a eu des à-coups pendant {pics} minutes sur {minutes}.")
    preuves.append("En jeu ou en appel, ça donne des saccades de quelques secondes.")
    wifi = reseau.get("wifi") or {}
    if cable:
        faire = ["Essaie un autre câble, puis une autre prise de la box.", "Redémarre la box."]
    else:
        faire = ["Branche ce PC à la box avec un câble, même une seule soirée. Si ça ne rame plus, c'est bien le Wi-Fi."]
        duel = _entre_bandes(h.duels)
        if duel and duel.net and duel.pire == liaisons.nommer(liaison):
            faire.append(f"Sans câble : passe sur le Wi-Fi {duel.mieux} de ta box, il rame moins chez toi.")
        elif not duel and wifi and est_lente(wifi):
            faire.append("Sans câble : passe sur le Wi-Fi 5 GHz de ta box.")
        elif wifi and not est_lente(wifi) and wifi.get("radio", "").endswith(("11n", "11a", "11g")):
            faire.append(f"Sans câble : change la carte Wi-Fi. La tienne ({wifi['carte'] or 'Wi-Fi 4'}) est d'une ancienne génération.")
        else:
            reste = f"reste en {duel.mieux}, qui rame moins chez toi, et " if duel and duel.net else ""
            faire.append(f"Sans câble : {reste}rapproche le PC et la box, sans meuble ni mur entre les deux si possible.")
        cherche = sum(bool(i.get("recherche Wi-Fi")) for i in ici)
        if cherche >= 2:
            preuves.append(f"{cherche} fois, ta carte cherchait d'autres réseaux à ce moment-là.")
            if reseau.get("localisation"):
                faire.insert(0, "Coupe la localisation de Windows : l'écran Optimisation t'y emmène.")
        faire.append("Quand ça rame, regarde si ton téléphone rame aussi en Wi-Fi. Si oui, c'est la box ; sinon, c'est ce PC.")
    return Constat(PROBLEME, f"{entre} a des ratés, ta ligne internet va bien" if not ligne else f"{entre} a des ratés", " ".join(preuves), faire=tuple(faire), innocents=innocents)


def regles_historique(h, liaison=""):
    """`liaison` : celle utilisée en ce moment."""
    return regles_lags(h) + _heures_chargees(h) + _comparer_liaisons(h, liaisons.nommer(liaison))


# ---------------------------------------------------------------- « Expliquer un lag »


def expliquer_lag(mesures, maintenant, recherche=False):
    """Fiche d'un lag signalé à la main, d'après les dernières secondes de mesures ; `recherche` : la carte Wi-Fi cherchait des réseaux."""
    recentes = [m for m in mesures if m and 0 <= maintenant - m.t <= RETOUR_S]
    fiche = {"heure": datetime.fromtimestamp(maintenant).strftime("%Y-%m-%d %H:%M:%S"), "liaison": recentes[-1].liaison if recentes else ""}

    def rendre(cause, explication):
        return {**fiche, "cause": cause, "explication": explication}

    if len(recentes) < 5:
        return rendre(TROP_TOT, "Vigie vient de démarrer, ou le PC sortait de veille. Clique encore la prochaine fois que ça rame.")

    cable = "Câble" in fiche["liaison"]
    lien = "Le câble ou la box" if cable else "Le Wi-Fi"
    etats = [(m, classer(m)[0]) for m in recentes]
    # Seuils plus bas que pour un incident : ici, on sait que tu as senti quelque chose.
    etats = [(m, e if e != OK else LOCAL if (m.box or 0) >= 50 else LIGNE if m.net - (m.box or 0) >= 80 else OK) for m, e in etats]
    mauvais = Counter(e for _, e in etats if e != OK)
    if mauvais:
        cause = max((LOCAL, LIGNE, DNS, SERVICE), key=lambda e: mauvais[e])
        touchees = [m for m, e in etats if e == cause]
        quand = f"il y a {max(1, round(maintenant - touchees[-1].t))} s"
        if cause == LOCAL:
            pire = max((m.box or 0 for m in touchees), default=0)
            perdues = sum(m.box is None for m in touchees)
            fait = f"n'a pas répondu {perdues} fois" if perdues else f"a mis jusqu'à {pire} ms à répondre, au lieu de moins de 20 ms"
            texte = f"Ta box {fait} ({quand}). Ta ligne internet et le jeu n'y sont pour rien."
            if recherche and not cable:
                texte += " Ta carte Wi-Fi cherchait d'autres réseaux juste à ce moment-là."
        elif cause == LIGNE:
            lieu = Counter(m.lieu for m in touchees if m.lieu).most_common(1)
            texte = f"Ta box répondait bien, mais pas internet ({quand}){', ça coinçait ' + lieu[0][0] if lieu else ''}."
        elif cause == DNS:
            texte = "Internet marche, mais le service qui trouve l'adresse des sites (DNS) ne répondait plus."
        else:
            nom = touchees[-1].rame
            return rendre(nom, f"{nom} rame ({quand}) alors que le reste d'internet répond bien. Rien à régler chez toi.")
        if sum(m.pc_charge for m in touchees) * 2 > len(touchees):
            noms = Counter(m.programme[0].removeprefix("sans doute ") for m in touchees if m.programme and m.programme[0] != INCONNU)
            texte += f" Au même moment, {noms.most_common(1)[0][0] if noms else 'un programme'} utilisait beaucoup la connexion."
        return rendre({LOCAL: lien, LIGNE: CAUSES[LIGNE], DNS: "DNS"}[cause], texte)

    if sum(m.processeur >= PC_SATURE for m in recentes) >= 3:
        return rendre(CE_PC, "Ta connexion allait bien, mais le processeur du PC était à fond. Ferme ce qui tourne à côté du jeu.")
    if recentes[-1].memoire >= MEMOIRE_PLEINE:
        return rendre(CE_PC, f"Ta connexion allait bien, mais la mémoire du PC est pleine à {recentes[-1].memoire} %. Ferme des programmes ou des onglets.")
    etats = [m.pc for m in recentes if m.pc]
    marge = ""
    if len(etats) >= 5:
        r = Resume(etats)
        limite = r.limite()
        titre, conseil = VERDICTS[limite]
        if limite not in (LIBRE, PLAFOND):
            return rendre(CE_PC, f"Ta connexion allait bien. {titre} ({f'{r.gpu} % en moyenne, ' if r.gpu is not None else ''}processeur {r.processeur} %). {conseil}")
        marge = f" Le PC aussi avait de la marge (carte graphique {r.gpu} %, processeur {r.processeur} %)." if r.gpu is not None else ""
    pires = {nom: max(v for m in recentes if (v := m.services.get(nom)) is not None) for nom in recentes[-1].services if any(m.services.get(nom) is not None for m in recentes)}
    details = "".join(f", {nom} {v} ms" for nom, v in pires.items())
    return rendre(
        PAS_LA_CONNEXION,
        f"Ces {RETOUR_S} dernières secondes, tout répondait vite (au pire : box {max(m.box or 0 for m in recentes)} ms, internet {max(m.net for m in recentes)} ms{details})."
        + (f"{marge} Cherche plutôt du côté du jeu ou de son serveur." if marge else " Cherche plutôt du côté du jeu, de son serveur ou de la carte graphique."),
    )


def regles_lags(h):
    lags = [x for x in h.lags if x["cause"] != TROP_TOT]
    if len(lags) < 3:
        return []
    cause, fois = Counter(x["cause"] for x in lags).most_common(1)[0]
    if fois * 2 <= len(lags):
        return [Constat(INFO, "Tes ralentissements n'ont pas tous la même cause", f"{len(lags)} ralentissements signalés : {', '.join(f'{c} ({n})' for c, n in Counter(x['cause'] for x in lags).most_common())}.")]
    if cause == PAS_LA_CONNEXION:
        return [Constat(CONSEIL, "La plupart de tes ralentissements ne viennent pas d'internet", f"{fois} fois sur {len(lags)}, ta connexion répondait vite quand tu as signalé un ralentissement.", "Baisse les graphismes du jeu, mets à jour le pilote de la carte graphique et regarde si d'autres joueurs se plaignent du serveur.")]
    if cause == CE_PC:
        return [Constat(CONSEIL, "La plupart de tes ralentissements viennent de ce PC", f"{fois} fois sur {len(lags)}, le PC était saturé quand tu as signalé un ralentissement.", "Ferme les programmes inutiles pendant que tu joues.")]
    return [Constat(INFO, f"Tes ralentissements signalés confirment la cause : {cause}", f"C'était le cas {fois} fois sur {len(lags)}.")]


# ---------------------------------------------------------------- essai avant/après


CABLE, BANDE = "le câble", "une autre bande Wi-Fi"
STABLE = "le Wi-Fi plus stable"  # commencé par l'écran Optimisation
CHANGEMENTS = (CABLE, BANDE, "la box ou le PC déplacé", "une autre carte Wi-Fi", "un autre changement")


def liaison_avant(minutes, actuelle, quoi):
    """Liaison à comparer. Le câble est peut-être déjà branché : prendre alors la dernière en Wi-Fi."""
    if quoi == CABLE and "Câble" in actuelle:
        return next((m["liaison"] for m in reversed(minutes) if "Câble" not in m["liaison"]), actuelle)
    return actuelle


def regles_essai(h, reseau):
    if not h.essai:
        return []
    quoi, fini = h.essai["quoi"], h.essai["fin"]
    (n1, k1), (n2, k2) = h.avant, h.apres
    nom = f"Essai avec {quoi}"
    if quoi in (CABLE, BANDE) and not n2 and not fini and _liaison(reseau) == h.essai["liaison avant"]:
        faire = "Branche le câble entre le PC et la box." if quoi == CABLE else "Choisis l'autre réseau de ta box dans la liste des Wi-Fi de Windows."
        return [Constat(CONSEIL, f"{nom} : pas encore commencé", f"Ce PC est toujours branché de la même façon ({_liaison(reseau)}).", f"{faire} La comparaison démarrera toute seule.")]
    if n1 < ESSAI_MIN:
        return [Constat(INFO, f"{nom} : pas de point de comparaison", f"Il n'y a que {n1} min de mesures avant le changement, il en faut {ESSAI_MIN}.", "Reviens à l'ancienne installation, laisse tourner Vigie une heure, puis recommence l'essai.")]
    if n2 < ESSAI_MIN:
        suite = "L'essai a été arrêté trop tôt pour conclure." if fini else f"Encore {ESSAI_MIN - n2} min avant une première réponse."
        return [Constat(INFO, f"{nom} : {'trop court' if fini else 'en cours'}", f"{n2} min mesurées depuis le changement. {suite}", "" if fini else "Joue ou regarde des vidéos comme d'habitude, pour que la comparaison soit juste.")]
    avant, apres, d, ou = k1 / n1, k2 / n2, h.duel_essai, ""
    if d:  # assez d'heures en commun : ne comparer que celles-là, pour qu'une mauvaise nuit d'un seul côté ne décide pas
        avant, apres = (x / 60 for x in ((d.peu, d.beaucoup) if d.mieux == "avant" else (d.beaucoup, d.peu)))
        net, ou = d.sur, ", aux mêmes heures de la journée"
    else:  # écart comparé au hasard : 2 fois l'écart type d'une différence de proportions
        commun = (k1 + k2) / (n1 + n2)
        net = abs(avant - apres) > 2 * (commun * (1 - commun) * (1 / n1 + 1 / n2)) ** 0.5
    chiffres = f"Minutes avec un à-coup{ou} : {_pourcent(avant)} avant, {_pourcent(apres)} après ({_temps(n1 / 60)} et {_temps(n2 / 60)} mesurées)."
    if net and apres <= avant / 2:
        reste = " Il en reste, mais nettement moins." if apres >= 0.05 else ""
        return [Constat(BIEN, f"{nom} : ça marche", chiffres + reste, "Garde ce changement.")]
    if net and apres < avant:
        return [Constat(BIEN, f"{nom} : c'est mieux, sans tout régler", chiffres, "Garde ce changement et essaie autre chose en plus.")]
    if net:
        return [Constat(PROBLEME, f"{nom} : c'est pire", chiffres, "Reviens à l'ancienne installation.")]
    if n2 < ESSAI_LONG and not fini:
        return [Constat(INFO, f"{nom} : pas encore de différence nette", chiffres, "Laisse tourner encore un peu, surtout aux heures où ça rame d'habitude.")]
    if avant < 0.05:
        return [Constat(INFO, f"{nom} : rien à améliorer", chiffres + " Il n'y avait presque pas d'à-coups avant.")]
    return [Constat(CONSEIL, f"{nom} : ça ne change rien", chiffres, "La cause est ailleurs : essaie un autre changement.")]


def _pourcent(part):
    return f"{round(part * 100)} %"


def _heures_chargees(h):
    """Rien tant qu'aucune plage ne ressort : le détail des 7 derniers jours dit où on en est."""
    if not h.rythme or h.rythme.etat != rythme.PLAGE:
        return []
    titre, explication, conseil = rythme.dire(h.rythme)
    return [Constat(CONSEIL, titre, f"Ces {rythme.JOURS // 7} dernières semaines : {explication}", conseil)]


def _comparer_liaisons(h, ici):
    # Celle utilisée d'abord : savoir qu'une autre fait mieux sert plus que l'inverse.
    d = min((d for d in h.duels if d.beaucoup and ici in (None, d.mieux, d.pire)), key=lambda d: (not d.net, d.pire != ici), default=None)
    if not d:
        return []
    texte = f"Aux mêmes heures de la journée, {liaisons.dire(d)}."
    if not d.net:
        return [Constat(INFO, f"Pas de vraie différence entre {d.mieux} et {d.pire}", texte)]
    if ici != d.pire:
        return [Constat(CONSEIL, f"Ta connexion marche mieux en {d.mieux}", texte, f"Reste en {d.mieux}.")]
    comment = {
        liaisons.CABLE: "Rebranche le câble entre ce PC et la box.",
        liaisons.RAPIDE: "Dans Optimisation, « Rester en 5 GHz » t'y met et t'y garde.",
    }.get(d.mieux, f"Choisis le réseau {d.mieux} de ta box dans la liste des Wi-Fi de Windows, et coupe « Rester en 5 GHz » dans Optimisation s'il est activé.")
    return [Constat(CONSEIL, f"Ta connexion marche mieux en {d.mieux}", texte, comment)]


# ---------------------------------------------------------------- ensemble


def diagnostiquer(reseau, voisins, historique, test=None):
    """La conclusion d'abord, puis les détails du plus grave au moins grave."""
    duel = _entre_bandes(historique.duels)
    details = regles_test(test, duel) + regles_historique(historique, _liaison(reseau)) + regles_wifi(reseau, voisins, duel) + regles_reseau(reseau, voisins)
    # L'essai est ce que l'utilisateur attend de savoir : juste après la conclusion.
    return [conclure(reseau, historique), *regles_essai(historique, reseau), *sorted(details, key=lambda c: c.gravite)]


def bilan(constats, historique, maintenant=None):
    """Texte à coller dans un message, par exemple à l'opérateur."""
    lignes = [
        f"Bilan de ma connexion, le {(maintenant or datetime.now()):%d/%m/%Y à %H:%M}",
        f"{_temps(historique.heures)} de surveillance ces {JOURS} derniers jours, {_fois(len(historique.incidents))}.",
        "",
        *(f"- {c.titre}. {c.explication}" + (f" Hors de cause : {', '.join(c.innocents)}." if c.innocents else "") for c in constats if not c.titre.startswith(RESEAU)),
    ]
    if historique.incidents:
        lignes += ["", "Derniers incidents :"]
        for i in historique.incidents[-20:]:
            lieu = f", {i['lieu']}" if i.get("lieu") else ""
            lignes.append(f"{i['début']} : {expliquer(i)[0]} pendant {i['durée (s)']} s{lieu} ({i['liaison']})")
    return "\n".join(lignes)
