"""Ce qui a planté sur le PC, pourquoi, et quoi faire, d'après les journaux de Windows.

Lecture seule et sans privilège. Les fichiers d'écran bleu eux-mêmes sont réservés à
l'administrateur : sans l'accès complet (droits.py), on ne connaît que leur code.
"""

import os
import re
from collections import Counter, namedtuple
from datetime import datetime, timedelta

from acces import annonce
from pilotes import DEBUT, Resultat, executer
from programmes import nom_lisible

GRAVE, A_VOIR, _, ANCIEN = range(4)  # mêmes rangs que dans pilotes : la page est commune
Ligne = namedtuple("Ligne", "etat titre detail bouton lien", defaults=["", "", ""])  # `etat` None : intertitre
RECENT_J = 30
GARDER_J = 365
MEME_FOIS = timedelta(minutes=10)  # une panne écrit souvent plusieurs lignes d'affilée

BLEU, COUPURE, GRAPHIQUE, MATERIEL, DISQUE, APPLI, FIGE = "bleu", "coupure", "graphique", "matériel", "disque", "appli", "figé"
# `cle` : ce qui réunit deux plantages ; `duree` : secondes entre l'ouverture du programme et le plantage ; `windows` : il en fait partie.
Plantage = namedtuple("Plantage", "quand genre cle nom code module duree windows", defaults=["", "", "", None, False])

# Les conditions passent en XPath : -FilterHashtable échoue si une source n'existe pas sur ce PC.
_JOURNAUX = DEBUT + """
function Lire($journal, $filtre) {
  try { $liste=@(Get-WinEvent -LogName $journal -FilterXPath $filtre) }
  catch { if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound*') { return } else { throw } }
  foreach ($e in $liste) {
    $p=@($e.Properties | Select-Object -First 18 | ForEach-Object { if ($_.Value -is [byte[]]) { [BitConverter]::ToString($_.Value,0,[math]::Min(16,$_.Value.Length)) } else { $_.Value } })
    if ($e.ProviderName -eq 'Windows Error Reporting' -and $p[2] -notin 'BlueScreen','LiveKernelEvent') { continue }
    Dire 'plantage' $e.TimeCreated.ToString('s') $e.ProviderName $e.Id @p
  }
}
foreach ($j in 'System','Application') { Dire 'depuis' (Get-WinEvent -LogName $j -Oldest -MaxEvents 1).TimeCreated.ToString('s') }
Lire 'System' "*[System[(Provider[@Name='Microsoft-Windows-WER-SystemErrorReporting'] and EventID=1001) or (Provider[@Name='Microsoft-Windows-Kernel-Power'] and EventID=41) or (Provider[@Name='EventLog'] and EventID=6008)]]"
Lire 'System' "*[System[(Provider[@Name='Display'] and EventID=4101) or (Provider[@Name='nvlddmkm'] and (EventID=13 or EventID=153)) or (Provider[@Name='Microsoft-Windows-WHEA-Logger'] and (Level=1 or Level=2 or EventID=19))]]"
Lire 'System' "*[System[(Provider[@Name='disk'] and (EventID=7 or EventID=52 or EventID=153 or EventID=154)) or (Provider[@Name='Ntfs' or @Name='Microsoft-Windows-Ntfs'] and EventID=55)]]"
Lire 'Application' "*[System[(Provider[@Name='Application Error'] and EventID=1000) or (Provider[@Name='Application Hang'] and EventID=1002) or (Provider[@Name='Windows Error Reporting'] and EventID=1001)]]"
Dire 'fin'
"""


def verifier(pilotes=None):
    """`pilotes` : {fichier d'écran bleu: pilote impliqué}, avec l'accès complet."""
    return analyser(executer(_JOURNAUX), pilotes=pilotes)


# ---------------------------------------------------------------- lecture

NOMS = {"valorant-win64-shipping.exe": "VALORANT", "vgm.exe": "Riot Vanguard", "vgc.exe": "Riot Vanguard", "explorer.exe": "L'explorateur Windows", "dwm.exe": "L'affichage de Windows", "wallpaper32.exe": "Wallpaper Engine", "wallpaper64.exe": "Wallpaper Engine"}


def _nom(exe, chemin):
    if exe.lower() in NOMS:
        return NOMS[exe.lower()]
    secours = exe.removesuffix(".exe")
    nom = nom_lisible(chemin) if "\\" in chemin else secours
    # Sans fiche, le dossier d'installation parle souvent mieux : Blitz (game-shim).
    dossier = re.search(r"\\(?:AppData\\(?:Local|Roaming)|Program Files(?: \(x86\))?)\\([^\\]+)\\", chemin, re.I)
    if nom == secours and dossier and dossier[1].lower() not in (nom.lower(), "programs", "windowsapps"):
        return f"{dossier[1]} ({nom})"
    return nom


def _de_windows(chemin):
    bas = chemin.lower()
    return bas.startswith(os.environ.get("SystemRoot", r"C:\Windows").lower() + "\\") and "\\driverstore\\" not in bas


def _date_du_fichier(texte):
    """(nom, date) du fichier de plantage : Windows signale parfois une panne des mois après."""
    m = re.search(r"\\((\d\d)(\d\d)(\d\d)-\d+-\d+\.dmp)", texte, re.I)
    if m:
        return m[1], datetime(2000 + int(m[4]), int(m[2]), int(m[3]))
    m = re.search(r"\\([\w-]+-(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)\.dmp)", texte, re.I)
    return (m[1], datetime(*(int(x) for x in m.groups()[1:]))) if m else ("", None)


def _heure_d_arret(octets):
    """Dernier signe de vie avant une coupure (structure SYSTEMTIME), sinon None."""
    try:
        o = bytes.fromhex(octets.replace("-", ""))
        a, m, _, j, h, mn, s, _ = (o[i] + 256 * o[i + 1] for i in range(0, 16, 2))
        return datetime(a, m, j, h, mn, s)
    except (ValueError, IndexError):
        return None


def _duree(quand, ouverture):
    """Secondes écoulées depuis l'ouverture du programme (date Windows, en décimal ou en hexadécimal)."""
    try:
        depart = int(ouverture) if ouverture.isdigit() and len(ouverture) == 18 else int(ouverture, 16)
        secondes = quand.timestamp() - (depart / 1e7 - 11644473600)
    except (ValueError, OverflowError):
        return None
    return round(secondes) if 0 <= secondes < 30 * 86400 else None


def lire(lignes, pilotes=None):
    """Plantages du plus ancien au plus récent, chacun compté une seule fois."""
    trouves, bleus, arrets = [], {}, []
    for x in lignes:
        if x[0] != "plantage" or len(x) < 4:
            continue
        quand, source, numero = datetime.fromisoformat(x[1]), x[2], x[3]
        p = x[4:] + [""] * 18
        if source == "Microsoft-Windows-WER-SystemErrorReporting" or (source == "Windows Error Reporting" and p[2] == "BlueScreen"):
            fichier, jour = _date_du_fichier("\t".join(p))
            code = p[0].split(" ")[0] if source.startswith("Microsoft") else p[5]
            vrai = quand if not jour or jour.date() == quand.date() else jour
            code = code.lower().removeprefix("0x").lstrip("0")
            bleus[fichier or vrai] = Plantage(vrai, BLEU, code, code=code, module=(pilotes or {}).get(fichier.lower(), ""))
        elif source == "Windows Error Reporting":
            fichier, jour = _date_du_fichier("\t".join(p))
            if p[5].lower() in ("117", "141"):  # la carte graphique ne répondait plus
                trouves.append(Plantage(jour or quand, GRAPHIQUE, ""))
        elif source == "Microsoft-Windows-Kernel-Power":
            code = f"{int(p[0]):x}" if p[0].isdigit() and p[0] != "0" else ""
            bouton = p[15] == "True" or p[6] not in ("", "0")
            trouves.append(Plantage(quand, BLEU, code, code=code) if code else Plantage(quand, COUPURE, "bouton" if bouton else ""))
        elif source == "EventLog":
            arrets.append((quand, _heure_d_arret(next((v for v in p if re.fullmatch(r"([0-9A-F]{2}-){15}[0-9A-F]{2}", v)), ""))))
        elif source in ("Display", "nvlddmkm"):
            trouves.append(Plantage(quand, GRAPHIQUE, ""))
        elif source == "Microsoft-Windows-WHEA-Logger":
            trouves.append(Plantage(quand, MATERIEL, ""))
        elif source in ("disk", "Ntfs", "Microsoft-Windows-Ntfs"):
            trouves.append(Plantage(quand, DISQUE, "usé" if numero == "52" else ""))
        elif source == "Application Error":
            trouves.append(Plantage(quand, APPLI, p[0].lower(), _nom(p[0], p[10]), p[6].lower().removeprefix("0x"), p[3].lower(), _duree(quand, p[9]), _de_windows(p[10])))
        elif source == "Application Hang":
            trouves.append(Plantage(quand, FIGE, p[0].lower(), _nom(p[0], p[5]), windows=_de_windows(p[5])))

    def proche(a, b):
        return abs(a - b) <= MEME_FOIS

    # Un écran bleu laisse aussi une trace de coupure au redémarrage.
    bleus = list(bleus.values())
    trouves = [t for t in trouves if t.genre not in (BLEU, COUPURE) or not any(proche(t.quand, b.quand) for b in bleus)] + bleus
    trouves.sort(key=lambda t: t.quand)
    uniques, derniers = [], {}
    for t in trouves:
        sorte = t.genre, t.cle
        if t.genre in (GRAPHIQUE, MATERIEL, DISQUE) and sorte in derniers and proche(t.quand, derniers[sorte]):
            derniers[sorte] = t.quand
            continue
        derniers[sorte] = t.quand
        if t.genre in (BLEU, COUPURE):  # noté au redémarrage : retrouver l'heure de la panne
            vraie = next((arret for note, arret in arrets if arret and arret <= t.quand and proche(note, t.quand)), None)
            t = t._replace(quand=vraie or t.quand)
        uniques.append(t)
    return sorted(uniques, key=lambda t: t.quand)


# ---------------------------------------------------------------- explications

PILOTES = ("Voir les pilotes", "ecran:pilotes")
VERIFIER = ("Vérifier les disques", "faire:disque\t")
RIEN = ("", "")
_PILOTE_FAUTIF = "Un pilote a fait une erreur.", "Mets tes pilotes à jour, et retire le dernier appareil ou programme de protection ajouté si ça a commencé avec lui.", PILOTES
_MEMOIRE = "Windows a trouvé des données abîmées en mémoire : une barrette défectueuse, un réglage trop poussé ou un pilote.", "Windows sait la tester : il redémarre, et ça prend une vingtaine de minutes. Si tu as poussé le processeur ou la mémoire, remets d'abord les réglages d'origine.", ("Tester la mémoire", "mdsched.exe")
_CARTE = "La carte graphique ou son pilote ne répondait plus.", "Mets à jour le pilote de la carte graphique et annule ses réglages poussés, s'il y en a.", PILOTES
_PIECE = "Le processeur ou une autre pièce a signalé une erreur.", "Remets les réglages d'origine si tu as poussé le PC (overclocking), et vérifie qu'il ne chauffe pas. Si ça revient, une pièce est sans doute en cause.", RIEN
_STOCKAGE = "Windows n'arrivait plus à lire ou à écrire sur le disque.", "Sauvegarde tes fichiers importants dès maintenant, puis laisse Windows vérifier ses disques : quelques minutes, sans rien effacer.", VERIFIER
_BLEUS = (
    ("9f", "Un appareil n'a pas suivi quand le PC entrait en veille ou en sortait. C'est presque toujours un pilote : réseau, USB ou carte graphique.", "Mets tes pilotes à jour.", PILOTES),
    ("116 117 119 10e 113 141", *_CARTE),
    ("124 101 9c", *_PIECE),
    ("1a 4e 50 c2 19 12b 109 c5", *_MEMOIRE),
    ("24 7a 77 f4 ed 154", *_STOCKAGE),
    ("a d1 7e 7f 1e 3b 139 133 1000007e c4 c9 18 be fc", *_PILOTE_FAUTIF),
)
_BLEU_INCONNU = "Windows s'est arrêté pour se protéger.", "Mets Windows et tes pilotes à jour.", PILOTES

_SURCOUCHES = {
    "discordhook": "Discord", "gameoverlayrenderer": "Steam", "rtsshooks": "RivaTuner", "nvspcap": "NVIDIA", "overwolf": "Overwolf", "medal": "Medal", "eosovh": "Epic Games", "graphics-hook": "OBS",
}
_PILOTES_GRAPHIQUES = ("nvwgf2", "nvoglv", "nvd3d", "nvcuda", "atidxx", "amdxx", "amdxc", "atio6", "amdvlk", "igd", "igc", "igxe")
_GRAPHISME = ("d3d9", "d3d10", "d3d11", "d3d12", "dxgi", "vulkan")
_MANQUANTS = ("c0000135", "c0000142", "c000007b", "c0000139")
_MEMOIRE_PLEINE = ("c00001ad", "c0000017", "e0000008")
_ERREUR_INTERNE = ("c0000409", "c0000602")
_MEMOIRE_ABIMEE = ("c0000005", "c0000374", "c000001d")


_REPARABLE = "Fais réparer Windows, plus bas."


def expliquer_appli(exe, code, module, windows=False):
    """(explication, conseil, bouton) pour un programme qui a planté. `windows` : il en fait partie."""
    if code in _MEMOIRE_PLEINE:
        return "Le PC n'avait plus de mémoire libre.", "Ferme des programmes ou des onglets avant de le relancer. L'écran Performances montre la mémoire utilisée.", ("Voir la mémoire", "ecran:performances")
    surcouche = next((nom for debut, nom in _SURCOUCHES.items() if module.startswith(debut)), None)
    if surcouche:
        return f"L'erreur est arrivée dans l'affichage que {surcouche} ajoute par-dessus les jeux.", f"Désactive cet affichage (« overlay ») dans les réglages de {surcouche}.", RIEN
    if module.startswith(_PILOTES_GRAPHIQUES):
        return "L'erreur est arrivée dans le pilote de la carte graphique.", "Mets ce pilote à jour.", PILOTES
    if module.startswith(_GRAPHISME):
        return "L'erreur est arrivée dans l'affichage 3D.", "Mets à jour le pilote de la carte graphique, puis le programme.", PILOTES
    if windows:
        return "Ce programme fait partie de Windows.", _REPARABLE, RIEN
    if code in _MANQUANTS:
        return "Il lui manque un composant pour démarrer.", "Réinstalle-le.", RIEN
    reparer = "Mets-le à jour. Pour un jeu, lance la vérification de ses fichiers depuis Steam, Riot, Epic… ; sinon, réinstalle-le."
    if module == exe:
        return "L'erreur vient du programme lui-même.", reparer, RIEN
    if code in _ERREUR_INTERNE:
        return "Il s'est arrêté tout seul après une erreur interne.", reparer, RIEN
    return "Windows ne sait pas d'où vient l'erreur.", reparer, RIEN


def _expliquer(groupe):
    """(titre, explication, conseil, bouton) d'un groupe de plantages semblables."""
    t, n = groupe[-1], len(groupe)
    fois = f"{n} fois"
    if t.genre == BLEU:
        texte = next((x[1:] for x in _BLEUS if t.code in x[0].split()), _BLEU_INCONNU)
        cause = f"{texte[0]} Code {t.code.upper()}." if t.code else texte[0]
        pilote = next((x.module for x in reversed(groupe) if x.module), "")
        return f"Écran bleu, {fois}", f"Pilote sans doute en cause : {pilote}. {cause}" if pilote else cause, *texte[1:]
    if t.genre == COUPURE and t.cle == "bouton":
        return f"PC éteint avec le bouton, {fois}", "Windows n'a pas pu s'arrêter normalement : le PC était sans doute figé.", "S'il se fige souvent, commence par mettre tes pilotes à jour.", PILOTES
    if t.genre == COUPURE:
        conseil = "Ça se répète : regarde si le PC chauffe, puis fais vérifier son alimentation." if n > 1 else "Coupure de courant ou prise débranchée : rien à faire. Sinon, surveille si ça revient."
        return f"PC coupé d'un coup, {fois}", "Windows n'a pas eu le temps de noter une erreur : courant coupé, alimentation, surchauffe ou PC figé puis éteint.", conseil, RIEN
    if t.genre == GRAPHIQUE:
        return f"Pilote de la carte graphique en erreur, {fois}", "L'écran a pu se figer ou devenir noir un instant.", _CARTE[1], PILOTES
    if t.genre == MATERIEL:
        return f"Erreur d'une pièce du PC, {fois}", *_PIECE
    if t.genre == DISQUE:
        if t.cle == "usé":
            return "Un disque annonce sa panne", "Il se surveille lui-même et pense lâcher bientôt.", "Sauvegarde tes fichiers importants dès maintenant, puis remplace-le.", ("Voir les disques", "ecran:disques")
        return f"Erreur de lecture d'un disque, {fois}", "Un disque a mal répondu ; ça peut aussi être une clé USB retirée trop tôt.", "Si ce n'était pas une clé USB, sauvegarde tes fichiers importants, puis laisse Windows vérifier ses disques : quelques minutes, sans rien effacer.", VERIFIER
    if t.genre == FIGE:
        return f"{t.nom} : figé {fois}", "Il ne répondait plus et a dû être fermé.", (_REPARABLE if n > 1 else "Si ça revient, fais réparer Windows, plus bas.") if t.windows else "Si ça revient, mets-le à jour ou réinstalle-le.", RIEN
    # La cause la plus fréquente ; à égalité, la plus récente.
    explication, conseil, bouton = Counter(expliquer_appli(t.cle, x.code, x.module, x.windows) for x in reversed(groupe)).most_common(1)[0][0]
    durees = [x.duree for x in groupe]
    if n > 1 and all(d is not None and d < 60 for d in durees):
        explication = "À chaque fois dans la minute après son ouverture. " + explication
    return f"{t.nom} : {n} plantage{'s' * (n > 1)}", explication, conseil if n > 1 else f"Une seule fois : rien à faire. Si ça revient : {conseil[0].lower()}{conseil[1:]}", bouton


def _quand(d):
    # Minuit pile : seul le jour est connu.
    return f"le {d:%d/%m/%Y}" + (f" à {d:%H:%M}" if (d.hour, d.minute) != (0, 0) else "")


def _ligne(groupe, etat):
    titre, explication, conseil, (bouton, lien) = _expliquer(groupe)
    dates = f"Dernière fois {_quand(groupe[-1].quand)}." if len(groupe) > 1 else f"{_quand(groupe[0].quand)}.".capitalize()
    if etat == ANCIEN:
        return Ligne(etat, titre, detail=f"{dates} {explication}")
    accord = annonce(" Il te demandera ton accord.") if (bouton, lien) == VERIFIER else ""
    return Ligne(etat, titre, detail=f"{dates} {explication} {conseil}{accord}", bouton=bouton, lien=lien)


def _grouper(plantages):
    groupes = {}
    for t in plantages:
        groupes.setdefault((t.genre, t.cle), []).append(t)
    return sorted(groupes.values(), key=lambda g: g[-1].quand, reverse=True)


def _grave(groupe):
    genre = groupe[-1].genre
    return genre in (BLEU, MATERIEL, DISQUE) or (genre in (COUPURE, GRAPHIQUE) and len(groupe) > 1) or (genre == APPLI and len(groupe) >= 3)


def analyser(lignes, maintenant=None, pilotes=None):
    """Resultat à afficher ; `None` : Windows n'a pas répondu."""
    if lignes is None:
        return Resultat("La lecture a échoué", [], "Windows n'a pas donné sa liste d'erreurs. Réessaie dans un instant.")
    maintenant = maintenant or datetime.now()
    plantages = [t for t in lire(lignes, pilotes) if maintenant - t.quand < timedelta(days=GARDER_J)]
    limite = maintenant - timedelta(days=RECENT_J)
    recents, anciens = [t for t in plantages if t.quand >= limite], [t for t in plantages if t.quand < limite]
    groupes = sorted(_grouper(recents), key=lambda g: not _grave(g))  # le tri garde l'ordre des dates
    sortie = [_ligne(g, GRAVE if _grave(g) else A_VOIR) for g in groupes]

    # Des programmes sans rapport qui plantent pareil : la cause est commune.
    touches = {t.nom for t in recents if t.genre == APPLI and t.code in _MEMOIRE_ABIMEE}
    if len(touches) >= 3:
        detail = f"{len(touches)} programmes sans rapport ont planté sur une erreur de mémoire : la cause est peut-être commune. {_MEMOIRE[1]}"
        sortie.insert(0, Ligne(GRAVE, "Piste : la mémoire du PC", detail, *_MEMOIRE[2]))
    if any(t.genre == BLEU or t.windows for t in recents):
        detail = "Il compare ses propres fichiers aux originaux et remplace ceux qui sont abîmés, sans toucher aux tiens. Compte 10 à 20 minutes, avec internet." + annonce(" Windows te demandera ton accord.")
        sortie += [Ligne(None, "Si ça continue"), Ligne(ANCIEN, "Faire réparer Windows", detail, "Réparer Windows", "faire:windows\t")]
    if anciens:
        sortie.append(Ligne(None, f"Il y a plus de {RECENT_J} jours"))
        sortie += [_ligne(g, ANCIEN) for g in _grouper(anciens)]

    if recents:
        n = len(recents)
        titre = f"{n} plantage{'s' * (n > 1)} en {RECENT_J} jours"
    elif anciens:
        titre = f"Aucun plantage depuis {(maintenant - anciens[-1].quand).days} jours"
    else:
        titre = "Aucun plantage"
    debuts = [datetime.fromisoformat(x[1]) for x in lignes if x[0] == "depuis"]
    note = "D'après ce que Windows a noté" + (f" depuis le {max(debuts):%d/%m/%Y}." if debuts else ".")
    if not plantages:
        note += " Rien à faire."
    return Resultat(titre, sortie, note, tuple((maintenant.date() - x.quand.date()).days for x in plantages))
