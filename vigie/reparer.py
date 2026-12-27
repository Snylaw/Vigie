"""Faire réparer Windows par ses propres outils : ses fichiers, et le rangement de ses disques. Rien de l'utilisateur n'est touché.

Ces outils demandent l'administrateur : le second programme de corrections.py les lance, et la fenêtre lit ce qu'ils ont noté.
"""

import os
import re
import time

import corrections
import droits
from pilotes import DEBUT, executer

DUREE_MS = 2 * corrections.REPARER_S * 1000
JOURNAL = r"%SystemRoot%\Logs\CBS\CBS.log"
A_REPARER = {"53262", "53263"}  # état d'un disque : à réparer au prochain démarrage
_ETATS = DEBUT + """
Get-Volume | Where-Object DriveLetter | ForEach-Object { Dire 'volume' $_.DriveLetter $_.DriveType $_.FileSystemType ($_.CimInstanceProperties['OperationalStatus'].Value -join ',') }
Dire 'fin'
"""


def agir(demande):
    """« windows », « disque » et sa lettre (sans elle : tous), ou « redemarrer » et 0 ou 1. Renvoie (réussi, phrase, bouton suivant)."""
    quoi, _, choix = demande.partition("\t")
    if quoi == "redemarrer":
        return corrections.redemarrer(choix == "1")
    return windows() if quoi == "windows" else disques(choix)


# ---------------------------------------------------------------- fichiers de Windows


def lire_journal(debut, chemin=JOURNAL):
    """(Windows est-il allé au bout ?, fichiers qu'il a remplacés, fichiers qu'il n'a pas su réparer), notés depuis `debut`."""
    fini, remplaces, perdus = False, set(), set()
    with open(os.path.expandvars(chemin), encoding="utf-8", errors="replace") as f:
        for ligne in f:
            _, repere, dit = ligne.partition("[SR] ")
            if not repere or ligne[:19] < debut:
                continue
            fini |= dit.startswith("Verify complete")
            if re.match(r"Repairing (corrupted )?file", dit):
                remplaces.add(dit)
            elif dit.startswith("Cannot repair member file"):
                perdus.add(dit)
    return fini, len(remplaces), len(perdus)


def windows():
    debut = time.strftime("%Y-%m-%d %H:%M:%S")
    _, raison = corrections.en_administrateur([("windows", "reparer")], DUREE_MS)
    if raison == droits.REFUSE:
        return False, corrections.SANS_ACCORD
    try:
        fini, remplaces, perdus = lire_journal(debut)
    except OSError:
        fini = False
    if not fini:
        return False, "Windows n'est pas allé au bout de la vérification. Redémarre ton PC, puis réessaie."
    if perdus:
        return False, "Windows a des fichiers abîmés qu'il n'arrive pas à remplacer. Dans la page qui s'ouvre, « Résoudre les problèmes à l'aide de Windows Update » le réinstalle en gardant tes fichiers et tes jeux.", ("Ouvrir la réparation", "ms-settings:recovery")
    if remplaces:
        combien = "un de ses fichiers, qui était abîmé" if remplaces == 1 else f"{remplaces} de ses fichiers, qui étaient abîmés"
        return True, f"Windows a remplacé {combien} : c'était peut-être la cause. Redémarre ton PC pour finir.", corrections.REDEMARRER
    return True, "Tous les fichiers de Windows sont en bon état : la cause est ailleurs. Regarde plutôt les pilotes.", ("Voir les pilotes", "ecran:pilotes")


# ---------------------------------------------------------------- disques


def _volumes():
    """{lettre: {états}} des disques que Windows sait vérifier."""
    return {x[1]: set(x[4].split(",")) for x in executer(_ETATS) or [] if x[0] == "volume" and len(x) >= 5 and x[2] == "Fixed" and x[3] == "NTFS"}


def _noms(lettres):
    *debut, dernier = [f"{x}:" for x in sorted(lettres)]
    return f"{', '.join(debut)} et {dernier}" if debut else dernier


def disques(lettre=""):
    lettres = [lettre] if lettre else sorted(_volumes())
    if not lettres:
        return False, "Windows n'a pas dit quels disques il sait vérifier. Réessaie dans un instant."
    refusees, raison = corrections.en_administrateur([("disque", x) for x in lettres], DUREE_MS)
    if raison == droits.REFUSE:
        return False, corrections.SANS_ACCORD
    restent = [x for x, etats in _volumes().items() if x in lettres and etats & A_REPARER]
    if restent:
        return False, f"Windows a trouvé des erreurs sur {_noms(restent)} et les réparera au démarrage. Sauvegarde ce qui compte, puis redémarre.", corrections.REDEMARRER
    if refusees:
        return False, "Windows n'a pas pu tout vérifier. Redémarre ton PC, puis réessaie."
    return True, f"Plus aucune erreur de rangement sur {_noms(lettres)}. Si les plantages continuent, c'est le disque lui-même ou son câble.", ("Voir les disques", "ecran:disques")
