"""Ce que Vigie sait des plantages : lire leurs traces, et dire pourquoi et quoi faire. Le Centre des incidents (enquete.py) et l'écran Pilotes s'en servent.

Lecture seule et sans privilège.
"""

import os
import re
from collections import namedtuple
from datetime import datetime, timedelta

from pilotes import DEBUT
from programmes import nom_lisible

MEME_FOIS = timedelta(minutes=10)  # une panne écrit souvent plusieurs lignes d'affilée

BLEU, GRAPHIQUE = "bleu", "graphique"
Plantage = namedtuple("Plantage", "quand genre")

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
Lire 'System' "*[System[(Provider[@Name='Display'] and EventID=4101) or (Provider[@Name='nvlddmkm'] and (EventID=13 or EventID=153))]]"
Lire 'Application' "*[System[Provider[@Name='Windows Error Reporting'] and EventID=1001]]"
Dire 'fin'
"""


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


def ouvert_depuis(texte, quand):
    """Depuis combien de secondes ce programme était ouvert quand il a planté, d'après ce que Windows a noté ; None s'il ne le dit pas."""
    m = re.search(r"\b(?:0x)?0?(1d[0-9a-f]{13})\b", texte, re.I)
    return _duree(quand, m[1]) if m else None


def lire(lignes):
    """Les écrans bleus et les erreurs de la carte graphique, du plus ancien au plus récent, chacun compté une seule fois."""
    trouves, bleus, arrets = [], {}, []
    for x in lignes:
        if x[0] != "plantage" or len(x) < 4:
            continue
        quand, source = datetime.fromisoformat(x[1]), x[2]
        p = x[4:] + [""] * 18
        if source == "Microsoft-Windows-WER-SystemErrorReporting" or (source == "Windows Error Reporting" and p[2] == "BlueScreen"):
            fichier, jour = _date_du_fichier("\t".join(p))
            vrai = quand if not jour or jour.date() == quand.date() else jour
            bleus[fichier or vrai] = Plantage(vrai, BLEU)
        elif source == "Windows Error Reporting":
            fichier, jour = _date_du_fichier("\t".join(p))
            if p[5].lower() in ("117", "141"):  # la carte graphique ne répondait plus
                trouves.append(Plantage(jour or quand, GRAPHIQUE))
        elif source == "Microsoft-Windows-Kernel-Power":
            if p[0].isdigit() and p[0] != "0":
                trouves.append(Plantage(quand, BLEU))
        elif source == "EventLog":
            arrets.append((quand, _heure_d_arret(next((v for v in p if re.fullmatch(r"([0-9A-F]{2}-){15}[0-9A-F]{2}", v)), ""))))
        elif source in ("Display", "nvlddmkm"):
            trouves.append(Plantage(quand, GRAPHIQUE))

    def proche(a, b):
        return abs(a - b) <= MEME_FOIS

    # Un écran bleu laisse aussi une trace de coupure au redémarrage.
    bleus = list(bleus.values())
    trouves = [t for t in trouves if t.genre != BLEU or not any(proche(t.quand, b.quand) for b in bleus)] + bleus
    trouves.sort(key=lambda t: t.quand)
    uniques, dernier = [], None
    for t in trouves:
        if t.genre == GRAPHIQUE:
            suite, dernier = dernier and proche(t.quand, dernier), t.quand
            if suite:
                continue
        else:  # noté au redémarrage : retrouver l'heure de la panne
            vraie = next((arret for note, arret in arrets if arret and arret <= t.quand and proche(note, t.quand)), None)
            t = t._replace(quand=vraie or t.quand)
        uniques.append(t)
    return sorted(uniques, key=lambda t: t.quand)


# ---------------------------------------------------------------- explications

PILOTES = ("Voir les pilotes", "ecran:pilotes")
VERIFIER = ("Vérifier les disques", "faire:disque\t")
REPARER = ("Réparer Windows", "faire:windows\t")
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
        return "Ce programme fait partie de Windows.", "Une seule fois : rien à faire. Si ça se répète, fais réparer Windows.", REPARER
    if code in _MANQUANTS:
        return "Il lui manque un composant pour démarrer.", "Réinstalle-le.", RIEN
    reparer = "Mets-le à jour. Pour un jeu, lance la vérification de ses fichiers depuis Steam, Riot, Epic… ; sinon, réinstalle-le."
    if module == exe:
        return "L'erreur vient du programme lui-même.", reparer, RIEN
    if code in _ERREUR_INTERNE:
        return "Il s'est arrêté tout seul après une erreur interne.", reparer, RIEN
    return "Windows ne sait pas d'où vient l'erreur.", reparer, RIEN
