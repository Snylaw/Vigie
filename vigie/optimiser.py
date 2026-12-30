"""Tout ce qui peut rendre le PC plus rapide : réglages à activer, corrections en un clic, programmes à fermer et réglages des jeux.

Vigie ne change elle-même que ce qui se défait entièrement. Ce qui touche tout le PC passe par l'accord de Windows (corrections.py).
"""

import ctypes
import sys
import time
from collections import namedtuple
from datetime import datetime

import acces
import bascules
import controle
import corrections
import droits
import jeu
import lancements
import materiel
import optimiser_jeux
from bande import BON_SIGNAL, est_lente
from controle import GROS, Point
from corrections import SANS_ACCORD
from diagnostic import BANDE, STABLE, comparer_wifi, lire_parties
from jeu import A_VOIR, NEUTRE, Ligne
from liaisons import RAPIDE, dire
from moteur import en_meme_temps
from pilotes import Resultat
from priorites import AUTO, COUPE, MEILLEURES, TOUJOURS
from wifi import demandes, localisation

SOURIS_WINDOWS = (6, 10, 1)  # seuils et accélération d'origine
SANS_ACCELERATION = (0, 0, 0)
PAGE_POSITION = "ms-settings:privacy-location"
WIFI_PAR_POSITION = 26100  # Windows 11 24H2 : sans la localisation, il ne nomme plus les Wi-Fi à personne

# Un réglage et ses positions : un clic mène à la suivante, par son lien. `rang` : celle d'aujourd'hui.
Reglage = namedtuple("Reglage", "cle nom positions rang")
Position = namedtuple("Position", "mot allumee aide lien")
# `problemes` : des Point, les plus utiles d'abord ; `jeux` : optimiser_jeux.Jeux ; `bons` : {thème: [phrases]}.
Vue = namedtuple("Vue", "redemarrer reglages problemes jeux programmes bons laisser")
# Ce qu'une action peut demander à l'écran, en plus de sa phrase : tout relire, ou proposer de redémarrer.
RELIRE, A_REDEMARRER = "relire", "à redémarrer"


def verifier(surveillance):
    s = surveillance
    wifi = s.reseau["wifi"]
    parties = lire_parties(s.journal.dossier)
    faits, (souris, position, demandeurs), bandes = en_meme_temps(lambda f, *a: f(*a), [(controle.collecter, parties), (_lectures,), (_lire_bandes, s, wifi)])
    clics = etat_des_clics(s, faits["windows_11"])
    bande = _bande(s.bande, wifi, *bandes) or _cable(s.reseau["liaison"], materiel.vitesse_du_cable(s.reseau["index"]))
    j, regles = s.journal, faits["regles"]
    faits["tetus"] = optimiser_jeux.tetus(regles, j)
    jeux = optimiser_jeux.lignes(regles, [x.chemin for x in faits["ouverts"]], parties, faits["installes"], j, faits["ecrans"])
    faites, attente = corrections.faites(j), corrections.en_attente(j, faits["allume_j"] * 86400)
    corrigees = _corriges(faites, attente)
    corrigees += [_ecran_accelere(*x) for x in corrections.ecrans_regles(j).items()] + [_jeu_adapte(*x) for x in optimiser_jeux.adaptes(regles, j)]
    return conclure(
        s.reseau["liaison"], s.carte, souris, position, demandeurs, clics, controle.conclure(faits), puissance=(s.energie.choix, s.energie.dire()),
        bande=bande, corrigees=corrigees, faites=faites, attente=attente, jeux=jeux,
    )  # fmt: skip


def _lectures():
    return lire_souris(), localisation(), demandes()


def conclure(liaison, carte, souris, position, demandeurs, clics, bilan, maintenant=None, puissance=(COUPE, ""), bande=None, corrigees=(), faites=(), attente=(), jeux=optimiser_jeux.AUCUN):
    """`clics` : etat_des_clics ; `bilan` : controle.conclure ; `puissance` : Energie.choix et Energie.dire() ; `bande` : _bande() ou _cable() ;
    `corrigees` : leurs Reglage ; `faites` et `attente` : corrections faites, et celles qui attendent un redémarrage ; `jeux` : optimiser_jeux.lignes()."""
    maintenant = maintenant or time.time()
    # Corrigé, mais Windows ne le voit pas avant d'avoir redémarré : ne pas le redemander.
    problemes = [p for p in bilan.points if not p.cles or not set(p.cles) <= set(attente)]
    reglages, deja = _clics(clics, puissance)
    reglages["souris"] = _souris(souris)
    laisser = list(bilan.laisser)
    for x in (bande, _wifi(liaison, carte, maintenant), _position(liaison, position, demandeurs, maintenant, "position" in faites)):
        if isinstance(x, Reglage):
            reglages[x.cle] = x
        elif isinstance(x, Point):
            problemes.append(x)
        elif x:
            laisser.insert(0, x)
    problemes.sort(key=lambda p: (p.ligne.etat, not en_un_clic(p.ligne), p.gain))
    bons = {**bilan.bons, "Windows et programmes": bilan.bons.get("Windows et programmes", []) + deja, "Carte graphique": bilan.bons.get("Carte graphique", []) + jeux.legers}
    siens = [reglages[x] for x in ORDRE if x in reglages]
    conseils = sum(conseille(x) for x in siens)
    total = len(problemes) + len(siens) + sum(map(len, bons.values()))
    note = f"{bilan.note}{total} points vérifiés. Ce que Vigie change s'annule quand tu veux."
    vue = Vue(bool(attente), siens + list(corrigees), problemes, jeux, bilan.programmes, {theme: x for theme, x in bons.items() if x}, laisser)
    return Resultat(intitule(len(problemes), conseils), vue, note)


def intitule(problemes, conseils):
    """Le titre de l'écran, selon ce qui reste à corriger et le nombre de réglages conseillés encore coupés."""
    if problemes:
        return f"{problemes} chose{'s' * (problemes > 1)} à corriger"
    return f"{conseils} réglage{'s' * (conseils > 1)} conseillé{'s' * (conseils > 1)} à activer" if conseils else "Ton PC est bien réglé"


def en_un_clic(ligne):
    """Vigie s'en charge-t-elle ? Sinon, son bouton mène à des étapes ou à une page."""
    return ligne.lien.startswith("faire:") and not ligne.lien.startswith("faire:bios")


def conseille(reglage):
    """À activer : sans rien perdre, et coupé en ce moment."""
    return reglage.cle in SANS_PERTE and not reglage.positions[reglage.rang].allumee


# ---------------------------------------------------------------- corrections

REDEMARRER = Ligne(A_VOIR, "Redémarre ton PC pour finir", "Certaines corrections ne comptent qu'après un redémarrage.", *corrections.REDEMARRER)
_PAGE_ENERGIE = "Ouvrir le réglage", "powercfg.cpl"
_PAGE_GRAPHIQUES = "Ouvrir le réglage", "ms-settings:display-advancedgraphics"
# Si Windows refuse : où le faire soi-même.
A_LA_MAIN = {
    "processeur": ("Dans la page qui s'ouvre : Modifier les paramètres du mode, Paramètres avancés, Gestion de l'alimentation du processeur, puis État maximal à 100 %.", *_PAGE_ENERGIE),
    "wifi_eco": ("Dans la page qui s'ouvre : Modifier les paramètres du mode, Paramètres avancés, Paramètres de la carte sans fil, puis Performances maximales.", *_PAGE_ENERGIE),
    "economie": ("Dans la page qui s'ouvre, choisis le mode normal ou performances.", "Ouvrir le réglage", "ms-settings:powersleep"),
    "petite_carte": ("Dans la page qui s'ouvre, choisis le jeu, puis « Performances élevées ».", *_PAGE_GRAPHIQUES),
    "planification": ("Active-la dans la page qui s'ouvre, puis redémarre.", *_PAGE_GRAPHIQUES),
    "gsync": ("Dans NVIDIA App ou le panneau de configuration NVIDIA, cherche « G-SYNC » et active-le pour ton écran.",),
    "partage": ("Dans la page qui s'ouvre, coupe les téléchargements à partir d'autres PC.", "Ouvrir le réglage", "ms-settings:delivery-optimization"),
    "echange": ("Dans la page qui s'ouvre : Performances, Avancé, Mémoire virtuelle, puis « Gestion automatique ».", "Ouvrir le réglage", "SystemPropertiesAdvanced.exe"),
}
# Corrigés d'un même clic : une seule tuile les annule.
ENSEMBLES = {("gsync", "gsync_commun"): "G-Sync", ("reception", "prechargement", "cache"): "Windows débridé"}
CORRIGE = "Corrigé par Vigie. Coupe-le pour revenir comme avant."
AIDES = {"images": "Vigie les compte à chaque partie, sans te demander l'accès complet. Coupe-le pour retirer cet accord."}


def _deux_positions(cle, nom, allumee, aide, oter, mettre, eteinte=""):
    """`oter` et `mettre` : les liens qui coupent et qui activent ; `eteinte` : l'explication quand c'est coupé, si elle change."""
    return Reglage(cle, nom, (Position("Coupé", False, eteinte or aide, oter), Position("Activé", True, aide, mettre)), int(allumee))


def _corriges(cles, attente=()):
    """[Reglage] de ce que Vigie a corrigé et peut remettre comme avant. La localisation a déjà sa tuile, et l'accès complet, son écran."""
    restent, reglages = [x for x in cles if x != "position" and not (x == "images" and acces.garde())], []
    while restent:
        groupe = next((g for g in ENSEMBLES if restent[0] in g), restent[:1])
        siennes = " ".join(x for x in groupe if x in restent)
        aide = AIDES.get(siennes, CORRIGE) + " Redémarre ton PC pour que ça compte." * bool(set(siennes.split()) & set(attente))
        nom = ENSEMBLES.get(tuple(groupe)) or corrections.CORRECTIONS[siennes].nom
        reglages.append(_deux_positions(siennes, nom, True, aide, f"faire:annuler\t{siennes}", f"faire:corriger\t{siennes}"))
        restent = [x for x in restent if x not in groupe]
    return reglages


def _ecran_accelere(ecran, hz):
    # Couper relit tout : l'écran redevient alors une chose à corriger, avec son essai de quelques secondes.
    return _deux_positions(f"ecran {ecran}", "Écran plus fluide", True, f"Il était réglé sur {hz} images par seconde. Coupe-le pour revenir comme avant.", f"faire:ecran\t{ecran} avant", "")


def _jeu_adapte(nom, quoi):
    return _deux_positions(f"{quoi} {nom}", f"{nom} {optimiser_jeux.NOMS[quoi]}", True, CORRIGE, f"faire:remettre\t{quoi}\t{nom}", f"faire:{quoi}\t{nom}")


def _corriger(cles, surveillance):
    faites, raison = corrections.corriger(cles, surveillance.journal)
    if len(faites) == len(cles):
        plus_tard = any(map(corrections.attend, cles))
        return True, f"C'est fait.{' Redémarre ton PC pour que ça compte.' * plus_tard}", *_corriges(cles, cles if plus_tard else ()), *[A_REDEMARRER] * plus_tard
    if raison == droits.REFUSE:
        return False, SANS_ACCORD
    phrase, *page = A_LA_MAIN.get(next(x for x in cles if x not in faites), ("Réessaie après un redémarrage.",))
    debut = "Windows n'a pas tout accepté" if faites else "Windows a refusé, et rien n'a changé"
    return False, f"{debut}. {phrase}", *([tuple(page)] if page else [])


def _annuler(cles, surveillance):
    faites, raison = corrections.annuler(cles, surveillance.journal)
    if len(faites) < len(cles):
        return False, SANS_ACCORD if raison == droits.REFUSE else "Windows a refusé. Réessaie après un redémarrage."
    if any(map(corrections.attend, cles)):
        return True, "Annulé : ce sera comme avant, après un redémarrage.", A_REDEMARRER
    return True, "Annulé : c'est revenu comme avant."


def _tout_corriger(demandees, surveillance):
    """`demandees` : ce que feraient leurs boutons, un par un. Ici, Windows ne demande son accord qu'une fois."""
    cles, departs, autres, refus = [], {}, [], []
    for x in demandees:
        quoi, _, choix = x.partition("\t")
        if quoi == "corriger":
            cles += choix.split()
        elif quoi == "arreter" and choix.startswith(lancements.PC):
            rubrique, nom = choix.split("\t")
            departs[lancements.depart(rubrique, nom, True)] = nom
        else:
            autres.append(x)
    if cles or departs:
        faites, raison = corrections.corriger(cles, surveillance.journal, tuple(departs))
        ratees = [corrections.CORRECTIONS[x].nom for x in cles if x not in faites] + [nom for x, nom in departs.items() if x not in faites]
        if ratees:
            refus.append(f"{'Sans ton accord, Windows a laissé tel quel' if raison == droits.REFUSE else 'Windows a refusé'} : {', '.join(ratees)}.")
    reponses = [agir(x, surveillance) for x in autres]
    refus += [phrase for reussi, phrase, *_ in reponses if not reussi]
    return not refus, " ".join(refus) or "C'est fait. Vigie revérifie…", RELIRE


def _regler_ecran(ecran, voulu, surveillance):
    """`voulu` : images par seconde à essayer, puis « garder » ou « rendre » ; « avant » : ce qu'il y avait avant Vigie."""
    c = corrections
    if voulu == "garder":
        if c.garder_rythme(ecran, surveillance.journal):
            return True, "C'est gardé : ton écran restera à ce rythme.", _ecran_accelere(ecran, c.ecrans_regles(surveillance.journal)[ecran])
        return False, "Trop tard : l'écran était déjà revenu comme avant."
    if voulu == "rendre":
        c.rendre_rythme(ecran)
        return False, "Personne n'a cliqué sur « Garder » : l'écran est revenu comme avant."
    if voulu == "avant":
        return (True, "Annulé : l'écran est revenu comme avant.", RELIRE) if c.annuler_rythme(ecran, surveillance.journal) else (False, "Windows a refusé. Règle-le dans Paramètres, Système, Écran.")
    if not c.essayer_rythme(ecran, int(voulu)):
        return False, "Windows a refusé ce rythme. Essaie dans la page qui s'ouvre, Affichage avancé.", ("Régler l'écran", "ms-settings:display")
    return None, f"Ton écran est à {voulu} images par seconde. Si tout s'affiche bien, garde-le ; sinon, ne fais rien.", ("Garder", f"faire:ecran\t{ecran} garder", c.GARDER_S, f"faire:ecran\t{ecran} rendre")


def _aller_dans_le_bios(quoi):
    if quoi == "oui":
        reussi, raison = corrections.redemarrer_dans_le_bios()
        if reussi:
            return True, "Ton PC redémarre…"
        return False, SANS_ACCORD if raison == droits.REFUSE else "Ton PC ne sait pas ouvrir le BIOS tout seul. Redémarre-le, et appuie plusieurs fois sur Suppr (ou F2) dès qu'il se rallume."
    etapes = materiel.etapes(quoi, materiel.carte_mere().marque)
    detail = f"Prends ces lignes en photo avec ton téléphone. {etapes[0].upper()}{etapes[1:]} F10 enregistre et redémarre. Un nom peut varier un peu ; ne touche à rien d'autre. Avant de cliquer, enregistre ton travail."
    return None, detail, ("Redémarrer dans le BIOS", "faire:bios\toui")


def _jeu(quoi, choix, surveillance):
    """Régler l'image d'un jeu, ou l'accorder à l'écran."""
    j, noms = surveillance.journal, choix.split("\t")
    if quoi == "jeu":
        return optimiser_jeux.regler(*noms, j)
    if quoi == "remettre":
        quoi, *noms = noms
        return optimiser_jeux.adapter(quoi, noms, j, annuler=True)
    reussi, phrase = optimiser_jeux.adapter(quoi, noms, j)
    return reussi, phrase, *[_jeu_adapte(nom, quoi) for nom in noms if reussi]


# ---------------------------------------------------------------- réglages en un clic


ETEINT, PAR_VIGIE, DEJA = range(3)  # à activer, activé par Vigie (donc annulable), déjà bon sans elle
# clé : (nom, ce que ça fait, ce qu'on en dit quand c'était déjà bon). Le nom dit ce qu'on gagne : « Activé » est alors toujours la bonne nouvelle.
CLICS = {
    "priorite": ("Priorité au jeu", "Fait passer ton navigateur, les lanceurs et les synchronisations après ton jeu. Rien n'est fermé, et Discord n'est jamais ralenti.", ""),
    "energie": ("Pleine puissance", "", "alimentation au maximum"),
    "fenetre": ("Jeux en fenêtre plus réactifs", "Fait réagir plus vite les jeux en fenêtre ou en plein écran fenêtré, dès leur prochain lancement.", "jeux en fenêtre optimisés"),
    "modejeu": ("Mode Jeu de Windows", "Empêche Windows d'installer ou de travailler en arrière-plan pendant une partie.", "Mode Jeu activé"),
    "enregistrement": ("Bloquer l'enregistrement vidéo", "Empêche Windows de filmer tes parties en continu. Tu n'auras plus la capture des dernières minutes.", "pas d'enregistrement permanent"),
    "touches": ("Touche Maj sans interruption", "Empêche Windows d'ouvrir une fenêtre sur ta partie quand tu appuies 5 fois sur Maj, ou que tu la gardes 8 secondes.", "pas de fenêtre en appuyant sur Maj"),
    "son": ("Son du jeu intact en appel", "Empêche Windows de baisser le son du jeu pendant un appel. Discord a son propre réglage, à part.", "son du jeu jamais baissé en appel"),
    "transparence": ("Menus de Windows allégés", "Enlève la transparence des menus et de la barre des tâches : un tout petit gain.", "transparence coupée"),
}
ORDRE = ("priorite", "energie", "fenetre", "modejeu", "souris", "enregistrement", "touches", "son", "transparence", "bande", "wifi", "position")
PUISSANCE = {
    COUPE: ("Coupé", "Vigie ne touche pas à l'alimentation. En Auto, elle donne toute la puissance aux jeux que ton processeur freine, et seulement à eux."),
    AUTO: ("Auto", "Donne toute la puissance seulement aux jeux que ton processeur freine, et arrête si un portable chauffe trop. Clique pour « Toujours »."),
    TOUJOURS: ("Toujours", "Donne toute la puissance dès qu'un jeu est lancé, même léger : un portable chauffera plus. Sur batterie, Vigie n'y touche pas."),
}
SANS_PERTE = ("priorite", "energie", "fenetre", "modejeu")  # conseillés : ils ne retirent rien, ni capture vidéo, ni apparence de Windows


def etat_des_clics(surveillance, windows_11=True):
    """{clé: ETEINT, PAR_VIGIE ou DEJA} des réglages que ce PC accepte."""
    s, choix = surveillance, surveillance.journal.reglages()
    mode = s.energie.lire()
    etats = {"priorite": PAR_VIGIE if s.priorites.actif else ETEINT}
    if mode is not None:
        etats["energie"] = PAR_VIGIE if s.energie.choix else DEJA if mode == MEILLEURES else ETEINT
    for x in bascules.TOUTES:
        if x != "fenetre" or windows_11:
            etats[x] = ETEINT if not bascules.bon(x) else PAR_VIGIE if f"avant_{x}" in choix else DEJA
    return etats


def _clics(etats, puissance=(COUPE, "")):
    """({clé: Reglage}, [phrases] de ce qui était déjà bon)."""
    reglages, deja = {}, []
    for x, (nom, aide, bon) in CLICS.items():
        etat = etats.get(x)
        if etat == DEJA:
            deja.append(bon)
        elif x == "energie" and etat is not None:
            choisi, dit = puissance
            positions = [Position(mot, bool(cle), f"{dit} {phrase}".strip() if cle == choisi else phrase, f"faire:energie\t{cle}") for cle, (mot, phrase) in PUISSANCE.items()]
            reglages[x] = Reglage(x, nom, tuple(positions), list(PUISSANCE).index(choisi))
        elif etat is not None:
            eteinte = f"Conseillé, et sans rien perdre. {aide}" if x in SANS_PERTE else ""
            reglages[x] = _deux_positions(x, nom, etat == PAR_VIGIE, aide, f"faire:{x}\t0", f"faire:{x}\t1", eteinte)
    return reglages, deja


def _puissance(choix, surveillance):
    surveillance.journal.regler("energie", choix)
    surveillance.energie.choix = choix  # suivi à la prochaine mesure, dans la seconde
    return True, PUISSANCE[choix][1]


def _un_clic(cle, oui, surveillance):
    s = surveillance
    if cle == "priorite":
        s.journal.regler(cle, "1" if oui else "")
        s.priorites.actif = oui  # suivi à la prochaine mesure, dans la seconde
    else:
        (bascules.activer if oui else bascules.annuler)(cle, s.journal)
        if oui and not bascules.bon(cle):
            return False, "Windows a refusé ce réglage. Rien n'a changé."
        if not oui and s.journal.reglages().get(f"avant_{cle}"):
            return False, "Windows a refusé de remettre ce réglage comme avant."
    if oui:
        return True, "C'est activé, dès ton prochain jeu." if cle in SANS_PERTE else "C'est activé."
    return True, "C'est coupé : tout est comme avant."


# ---------------------------------------------------------------- Wi-Fi


def _lire_bandes(s, wifi):
    """(ce que rend Bande.voir(), le duel mesuré des deux Wi-Fi, celui d'aujourd'hui a-t-il été choisi à la main)"""
    vues = s.bande.voir(wifi)
    return (vues, comparer_wifi(s.journal.dossier), s.bande.choisie()) if vues else (None, None, False)


def _bande(bande, wifi, vues, duel=None, voulu=False):
    """Rester en 5 GHz : un Reglage, ou un Point si le PC est sur le Wi-Fi lent ; None si la box n'a pas deux réseaux. Le reste : _lire_bandes()."""
    lente = bool(wifi and est_lente(wifi))
    aide = "Ramène ton PC sur le Wi-Fi rapide si Windows le remet en 2,4 GHz, jamais pendant une partie ou un appel."
    bugue_plus = duel and duel.net and duel.pire == RAPIDE
    if bande.active:
        if bugue_plus:
            aide = f"Chez toi, {dire(duel)}. Coupe ce réglage, puis choisis « {vues.lente} » dans les Wi-Fi de Windows."
        elif lente and bande.echecs:
            aide = "Ton PC est en 2,4 GHz : le 5 GHz n'a pas tenu, et Vigie réessaiera. Si ça se répète, tu es peut-être trop loin de la box."
        elif lente:
            aide = "Ton PC est en 2,4 GHz pour l'instant. Vigie reviendra en 5 GHz dès que ça ne coupera ni partie, ni appel, ni téléchargement."
    elif not vues or vues.signal < BON_SIGNAL:
        return None
    elif bugue_plus:
        aide = f"Pas conseillé chez toi : aux mêmes heures, {dire(duel)}."
    elif lente and voulu and duel and not duel.net:
        aide = f"Plus rapide, mais pas plus stable chez toi : aux mêmes heures, {dire(duel)}."
    elif lente:
        constat = f"Ton PC est sur le Wi-Fi lent : « {vues.lente} », en 2,4 GHz. Ta box propose aussi « {vues.rapide} », en 5 GHz : plus rapide, moins encombré, et ton PC le capte à {vues.signal} %."
        if not vues.connues:
            return Point(GROS, Ligne(A_VOIR, "Wi-Fi lent : tu es en 2,4 GHz", f"{constat} Connecte-toi une fois à ce réseau, avec le mot de passe de ta box : Vigie pourra ensuite t'y garder.", "Voir les réseaux", "ms-availablenetworks:"))
        if duel and duel.beaucoup:
            constat += f" Et aux mêmes heures, {dire(duel)}." if duel.net else " Pour la stabilité, tes mesures ne montrent pas de vraie différence."
        detail = f"{constat} Vigie peut t'y mettre et t'y garder, même après un démarrage."
        return Point(GROS, Ligne(A_VOIR, "Wi-Fi lent : tu es en 2,4 GHz", detail, "Passer en 5 GHz", "faire:bande\t1", note="Ta connexion se coupe une seconde ou deux."), tout=not voulu)
    return _rester_en_5_ghz(bande.active, aide)


def _rester_en_5_ghz(active, aide):
    return _deux_positions("bande", "Rester en 5 GHz", active, aide, "faire:bande\t0", "faire:bande\t1")


def _regler_bande(oui, surveillance):
    s = surveillance
    if not oui:
        remis = s.bande.annuler()
        s.sorties.put(("essai", BANDE, False))
        if not remis:
            return True, "C'est coupé, mais Windows a refusé de remettre tes réseaux dans leur ordre d'avant."
        return True, "C'est coupé : Windows a retrouvé son ordre d'avant. Ton PC reste où il est jusqu'à la prochaine connexion."
    wifi = s.reseau["wifi"]
    vues = s.bande.voir(wifi)
    if not vues or not vues.connues:
        return False, "Les deux réseaux de ta box ne sont plus visibles. Réessaie dans un moment."
    s.bande.ranger(vues)
    if est_lente(wifi):
        avant = s.liaison()
        if not s.bande.passer(vues):
            s.bande.annuler()
            return False, f"Windows n'a pas réussi à se connecter à « {vues.rapide} ». Ton PC revient sur « {vues.lente} », et rien n'est activé."
        s.sorties.put(("essai", BANDE, True, avant))
    s.bande.activer(vues)
    return True, f"C'est fait : ton PC est sur « {vues.rapide} », en 5 GHz, et Vigie t'y gardera.", _bande(s.bande, None, vues)


def _cable(liaison, vitesse):
    """Un câble réseau trop lent pour une fibre ; None si tout va bien."""
    if liaison == "Câble" and vitesse and vitesse <= 100:
        return Point(GROS, Ligne(A_VOIR, f"Câble réseau bridé à {vitesse} Mbit/s", "Il devrait monter à 1000. C'est souvent un fil abîmé ou un vieux câble : prends-en un marqué « Cat 5e » ou « Cat 6 », et essaie une autre prise de la box."))


def _position(liaison, active, demandeurs, maintenant, par_vigie=False, version=None):
    """Bloquer la localisation : un Reglage, une Ligne s'il vaut mieux la garder, ou None si elle ne gêne pas."""
    aveugle = liaison == "Wi-Fi" and (version or sys.getwindowsversion().build) >= WIFI_PAR_POSITION
    nom, aide = "Bloquer la localisation", "Empêche les programmes de demander où tu es : à chaque fois, le Wi-Fi rame environ 4 secondes."
    if not active:
        if aveugle:
            aide += " En échange, Windows ne dit plus à Vigie le nom de ton Wi-Fi ni les réseaux autour."
        if not par_vigie:
            aide += " Tu l'as coupée dans Windows : un clic ouvre la page pour la remettre."
        return _deux_positions("position", nom, True, aide, "faire:annuler\tposition" if par_vigie else PAGE_POSITION, "faire:corriger\tposition")
    if aveugle:
        return Ligne(NEUTRE, "Localisation de Windows : activée", "Un site qui demande où tu es fait ramer le Wi-Fi quelques secondes. Mais sans elle, ta version de Windows cache à Vigie le nom de ton Wi-Fi et les réseaux autour : garde-la, et refuse plutôt quand un site te demande ta position.")
    if liaison != "Wi-Fi":
        return None
    if demandeurs:
        heure, qui = demandeurs[0]
        quand = datetime.fromtimestamp(heure)
        jour = "" if quand.date() == datetime.fromtimestamp(maintenant).date() else f"le {quand:%d/%m} "
        aide += f" La dernière fois : {qui}, {jour}à {quand:%H:%M}."
    return _deux_positions("position", nom, False, aide, "faire:annuler\tposition", "faire:corriger\tposition")


def _wifi(liaison, carte, maintenant):
    aide = f"Empêche Windows de chercher d'autres réseaux alors que tu es connecté. Selon la carte, ça change beaucoup ou rien. {_compte(carte, maintenant)}"
    if carte.stable and carte.accepte is False:
        aide = "Ta carte Wi-Fi ou Windows n'accepte pas ce réglage : rien n'a changé."
    elif not carte.stable and liaison != "Wi-Fi":
        return None
    return _deux_positions("wifi", "Wi-Fi plus stable", carte.stable and carte.accepte is not False, aide, "faire:wifi\t0", "faire:wifi\t1")


ACTIF = "Windows n'en cherche plus de lui-même tant que Vigie tourne. La comparaison avant/après est dans Connexion, carte Conseils."


def _compte(carte, maintenant):
    n = sum(q >= carte.depuis for q in list(carte.recherches))
    minutes = max(1, round((maintenant - carte.depuis) / 60))
    temps = f"{minutes} min" if minutes < 60 else f"{round(minutes / 60)} h"
    return f"{n or 'Aucune'} recherche{'s' * (n > 1)} depuis {temps}."


def _regler_wifi(oui, surveillance):
    carte = surveillance.carte
    surveillance.journal.regler("wifi", "1" if oui else "")
    carte.stable, carte.accepte = oui, None
    carte.tenir()
    if oui and carte.accepte is False:
        surveillance.journal.regler("wifi", "")
        carte.stable = False
        carte.tenir()
        return False, "Ta carte Wi-Fi ou Windows n'accepte pas ce réglage. Rien n'a changé."
    surveillance.sorties.put(("essai", STABLE, oui))
    return True, f"C'est activé. {ACTIF}" if oui else "C'est coupé : Windows a repris ses réglages."


# ---------------------------------------------------------------- souris


def lire_souris():
    valeurs = (ctypes.c_int * 3)()
    ctypes.WinDLL("user32").SystemParametersInfoW(3, 0, valeurs, 0)
    return tuple(valeurs)


def ecrire_souris(valeurs):
    """Comme la case « Améliorer la précision du pointeur » : gardé par Windows après un redémarrage."""
    return bool(ctypes.WinDLL("user32").SystemParametersInfoW(4, 0, (ctypes.c_int * 3)(*valeurs), 3))


def _souris(valeurs):
    aide = "Enlève l'accélération de Windows : le même geste donne toujours la même distance. VALORANT et beaucoup de jeux de tir l'ignorent déjà."
    return _deux_positions("souris", "Souris plus précise", not valeurs[2], aide, "faire:souris\t0", "faire:souris\t1")


def _regler_souris(oui, surveillance):
    """`oui` : sans accélération."""
    journal, avant = surveillance.journal, surveillance.journal.reglages().get("souris", "")
    if oui:
        journal.regler("souris", " ".join(map(str, lire_souris())))
    if not ecrire_souris(SANS_ACCELERATION if oui else tuple(map(int, avant.split())) if avant else SOURIS_WINDOWS):
        return False, "Windows a refusé ce réglage."
    return True, "C'est activé. Laisse-toi quelques parties pour t'y habituer." if oui else "C'est coupé : l'accélération est revenue comme avant."


# ---------------------------------------------------------------- actions


def agir(demande, surveillance):
    """Ce que demande un bouton : une action et ce qu'elle vise, séparés par une tabulation.

    Renvoie (réussi, ou None si rien n'est encore fait, phrase), et parfois ensuite : le bouton suivant (texte, lien), des Reglage
    qui viennent de s'activer, RELIRE ou A_REDEMARRER. Un bouton (texte, lien, secondes, autre lien) suit l'autre lien si personne n'a cliqué à temps.
    """
    quoi, _, choix = demande.partition("\t")
    if quoi in ("fermer", "ouvrir"):
        return jeu.agir(demande)
    if quoi in ("arreter", "activer"):  # au démarrage de Windows
        return lancements.regler(demande)
    if quoi in ("corriger", "annuler"):
        return (_corriger if quoi == "corriger" else _annuler)(choix.split(), surveillance)
    if quoi == "tout":
        return _tout_corriger(choix.split("\n"), surveillance)
    if quoi == "navigateur":
        from navigateurs import rendre_la_carte

        return rendre_la_carte(choix)
    if quoi == "ecran":
        return _regler_ecran(*choix.rsplit(" ", 1), surveillance)
    if quoi == "bios":
        return _aller_dans_le_bios(choix)
    if quoi == "energie":
        return _puissance(choix, surveillance)
    if quoi in ("jeu", "remettre", *optimiser_jeux.ECRAN):
        return _jeu(quoi, choix, surveillance)
    if quoi == "redemarrer":
        return corrections.redemarrer(choix == "1")
    if quoi in CLICS:
        return _un_clic(quoi, choix == "1", surveillance)
    return {"bande": _regler_bande, "wifi": _regler_wifi, "souris": _regler_souris}[quoi](choix == "1", surveillance)
