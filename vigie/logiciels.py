"""Logiciels qui ont une version plus récente, et leur mise à jour à la demande.

Tout passe par winget, l'outil d'installation fourni avec Windows. Rien n'est installé sans
un clic, et Vigie n'accepte jamais une licence à la place de l'utilisateur.
"""

import ctypes
import re
import subprocess
from collections import namedtuple

import icones
from pilotes import Resultat

GRAVE, _, _, A_FAIRE = range(4)  # mêmes rangs que dans pilotes : la page est commune
DELAI_S = 90
MAGASIN = "ms-windows-store://pdp/?productid=9NBLGGH4NNS1"  # « Programme d'installation d'application », qui contient winget

Logiciel = namedtuple("Logiciel", "nom id version nouvelle")
Ligne = namedtuple("Ligne", "etat titre detail bouton lien icone", defaults=["", "", "", ""])  # `etat` None : intertitre ; `icone` : voir icones.lire, None si ce n'est pas un logiciel

# Versions dangereuses, vérifiées le 23/12/2026 : CVE-2025-8088 et CVE-2026-14191 (WinRAR), CVE-2025-11001 et la faille XZ corrigée en 26.02 (7-Zip).
_EXPLOITEE = "Ta version a une faille déjà utilisée par des pirates : ouvrir une archive piégée peut suffire à infecter le PC."
_CONNUE = "Ta version a une faille grave et connue : ouvrir une archive piégée peut suffire à infecter le PC."
FAILLES = {
    "RARLab.WinRAR": (((7, 13), _EXPLOITEE), ((7, 23), _CONNUE)),
    "7zip.7zip": (((25, 0), _EXPLOITEE), ((26, 2), _CONNUE)),
}
# Débuts d'identifiants winget.
SEULS = (
    "Google.Chrome", "Mozilla.Firefox", "Microsoft.Edge", "Brave.", "Opera.", "Vivaldi.", "Discord.", "Valve.", "EpicGames.", "ElectronicArts.", "Blizzard.", "Ubisoft.",
    "RockstarGames.", "RiotGames.", "Roblox.", "Cfx.re.", "GOG.", "Modrinth.", "Overwolf.", "Blitz.", "HearthSim.", "Spotify.", "Figma.", "Notion.", "Telegram.", "WhatsApp.", "OpenWhisperSystems.",
    "SlackTechnologies.", "Zoom.", "Microsoft.Teams", "Microsoft.Outlook", "Microsoft.OneDrive", "Microsoft.VisualStudioCode", "Logitech.GHUB", "Proton.", "CognitionAI.", "Anysphere.", "Anthropic.",
)
COMPOSANTS = ("Microsoft.VCRedist.", "Microsoft.DotNet.DesktopRuntime.", "Microsoft.DotNet.Runtime.", "Microsoft.DotNet.AspNetCore.", "Microsoft.DirectX", "Microsoft.XNA", "Microsoft.WindowsAppRuntime")
DEVELOPPEMENT = (
    "Git.", "GitHub.", "OpenJS.", "Python.", "Rustlang.", "Docker.", "Microsoft.DotNet.SDK.", "Microsoft.VisualStudio.", "Microsoft.WSL", "Microsoft.PowerShell", "GoLang.", "JetBrains.", "Kitware.", "EclipseAdoptium.",
)


def _winget(*arguments, sortie=True):
    """(code de retour, texte), ou None si winget est absent ou muet."""
    try:
        r = subprocess.run(
            ["winget", *arguments, "--source", "winget", "--disable-interactivity"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if sortie else subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=DELAI_S if sortie else None, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return r.returncode & 0xFFFFFFFF, (r.stdout or b"").decode("utf-8", "replace")


def verifier():
    return analyser(_winget("upgrade"), {nom_court(nom).lower(): fichier for nom, fichier in icones.des_logiciels().items()})


# ---------------------------------------------------------------- liste

_LIGNE = re.compile(r"(.+?)\s+(\S+)\s+((?:[<>] )?\S+)\s+(\S+)")


def lire(texte):
    """Logiciels du tableau de winget. Seules les lignes sous un trait comptent : le reste est du texte traduit."""
    trouves, dedans = {}, False
    for ligne in texte.splitlines():  # une animation peut précéder le texte, séparée par des \r
        ligne = ligne.rstrip()
        if ligne.startswith("-----"):
            dedans = True
            continue
        m = dedans and _LIGNE.fullmatch(ligne)
        if not m or not re.search(r"\d", m[4]) or not re.search(r"\d", m[3]):
            continue
        if m[3][0] not in "<>":  # version approximative : impossible de comparer
            trouves.setdefault(m[2], Logiciel(nom_court(m[1]), *m.groups()[1:]))
    return list(trouves.values())


def nom_court(nom):
    """« 7-Zip » plutôt que « 7-Zip 23.01 (x64) »."""
    court = re.sub(r"\s*\((?:x64|x86|arm64|user|64-bit|32-bit)[^)]*\)", "", nom, flags=re.I)
    court = re.sub(r"(?:\s+-)?\s+v?\d+(?:\.\d+)+\b", "", court).strip()
    return court or nom


def _nombres(version):
    return tuple(int(x) for x in re.findall(r"\d+", version))


def faille(x):
    return next((texte for corrigee, texte in FAILLES.get(x.id, ()) if _nombres(x.version) < corrigee), None)


def _noms(liste):
    return ", ".join(dict.fromkeys(x.nom for x in liste))


def _bouton(*liste):
    # Un identifiant coupé par « … » ne désignerait rien.
    ids = [x.id for x in liste if "…" not in x.id]
    return {"bouton": "Mettre à jour" if len(liste) == 1 else "Tout mettre à jour", "lien": "faire:" + ",".join(ids)} if ids else {}


def _icone(x, dessins):
    """`dessins` : {nom en minuscules: fichier}. winget coupe les noms trop longs par « … »."""
    nom = x.nom.lower()
    trouve = dessins.get(nom) or nom.endswith("…") and next((y for n, y in dessins.items() if n.startswith(nom[:-1])), "")
    return trouve or icones.PAQUET + x.id


def analyser(reponse, dessins={}):
    if reponse is None or (reponse[0] == 0x8A150002):  # absent, ou trop vieux pour comprendre la demande
        aide = Ligne(A_FAIRE, "Il manque un outil de Windows", "C'est lui qui trouve et installe les nouvelles versions. Il s'appelle « Programme d'installation d'application » dans le Microsoft Store.", "Ouvrir le Store", MAGASIN, None)
        return Resultat("Impossible de vérifier", [aide], "L'outil d'installation de Windows ne répond pas sur ce PC.")
    code, texte = reponse
    liste = lire(texte)
    if not liste and code not in (0, 0x8A15002B, 0x8A150014):
        return Resultat("La vérification a échoué", [], f"Windows n'a pas pu répondre (code {code:X}). Vérifie ta connexion et réessaie.")
    urgents, autres, dev, composants, seuls = ([] for _ in range(5))
    for x in sorted(liste, key=lambda x: x.nom.lower()):
        if faille(x):
            urgents.append(x)
        elif x.id.startswith(COMPOSANTS):
            composants.append(x)
        elif x.id.startswith(SEULS):
            seuls.append(x)
        else:
            (dev if x.id.startswith(DEVELOPPEMENT) else autres).append(x)

    def ligne(x, etat=A_FAIRE, avant=""):
        return Ligne(etat, x.nom, f"{avant}Installé : {x.version}. Nouvelle version : {x.nouvelle}.", **_bouton(x), icone=_icone(x, dessins))

    lignes = [ligne(x, GRAVE, f"{faille(x)} ") for x in urgents]
    if autres:
        lignes += [Ligne(None, "Quand tu as le temps")] * bool(urgents) + [ligne(x) for x in autres]
    if composants:
        lignes.append(Ligne(A_FAIRE, f"Composants pour les jeux et programmes ({len(composants)})", f"{_noms(composants)}. Windows peut demander ton accord pour chacun.", **_bouton(*composants)))
    if dev:
        lignes += [Ligne(None, "Outils de développement : vérifie d'abord que tes projets suivent")] + [ligne(x) for x in dev]
    if seuls:
        lignes += [Ligne(None, "Se mettent à jour tout seuls"), Ligne(A_FAIRE, f"{len(seuls)} logiciel{'s' * (len(seuls) > 1)} : rien à faire ici", f"{_noms(seuls)}. Ouvre-les de temps en temps : c'est là qu'ils se mettent à jour.")]

    n, reste = len(urgents), len(autres) + len(composants) + len(dev)
    if urgents:
        titre = f"{n} logiciel{'s' * (n > 1)} à mettre à jour d'urgence"
    elif reste:
        titre = f"{reste} mise{'s' * (reste > 1)} à jour disponible{'s' * (reste > 1)}"
    else:
        titre = "Tes logiciels sont à jour"
    note = "D'après l'outil d'installation de Windows."
    if n or reste:
        note += " Ferme le logiciel avant de le mettre à jour. Windows peut te demander ton accord : regarde aussi la barre des tâches."
    return Resultat(titre, lignes, note)


# ---------------------------------------------------------------- mise à jour

_FERMER = "Il est ouvert : ferme-le complètement, puis réessaie."
_ERREURS = {
    0x8A150101: _FERMER,
    0x8A150103: _FERMER,
    0x8A150111: _FERMER,
    0x8A150102: "Windows installe déjà autre chose. Réessaie dans quelques minutes.",
    0x8A150105: "Il n'y a plus assez de place sur le disque.",
    0x8A150107: "Pas de connexion internet.",
    0x8A15010A: "Il faut d'abord redémarrer le PC.",
    0x8A15010C: "Tu as annulé la mise à jour.",
    0x8A15010F: "Ce PC interdit cette installation.",
    0x8A150011: "Le fichier téléchargé ne correspond pas à celui attendu : Windows l'a refusé, par sécurité. Réessaie demain.",
    0x8A150041: "Il faut accepter sa licence : mets-le à jour depuis le logiciel lui-même.",
    0x8A15002B: "Windows ne sait pas remplacer cette installation : mets-le à jour depuis le logiciel lui-même.",
    0x8A150014: "Windows ne le trouve plus sur ce PC.",
}
_REDEMARRER = (0x8A150109, 0x8A15010B)


def mettre_a_jour(ids):
    """Met à jour un ou plusieurs logiciels (« id1,id2 ») ; renvoie (réussi, phrase)."""
    # Laisse la demande d'accord de Windows passer devant au lieu de clignoter dans la barre des tâches.
    ctypes.windll.user32.AllowSetForegroundWindow(ctypes.c_ulong(0xFFFFFFFF))
    codes = {}
    for x in ids.split(","):
        r = _winget("upgrade", "--id", x, "--exact", sortie=False)
        codes[x] = r[0] if r else None
    return bilan(codes)


def bilan(codes):
    rates = {x: c for x, c in codes.items() if c != 0 and c not in _REDEMARRER}
    redemarrer = " Redémarre le PC pour terminer." if any(c in _REDEMARRER for c in codes.values()) else ""
    if not rates:
        return True, ("C'est à jour." if len(codes) == 1 else "Tout est à jour.") + redemarrer
    code = next(iter(rates.values()))
    raison = _ERREURS.get(code) or ("L'outil d'installation de Windows ne répond pas." if code is None else f"L'installation n'a pas abouti (code {code:X}). Si tu as refusé l'accord demandé par Windows, réessaie ; sinon, mets-le à jour depuis le logiciel lui-même.")
    if len(codes) > 1:
        raison = f"{len(codes) - len(rates)} sur {len(codes)} à jour. Pour {', '.join(rates)} : {raison[0].lower()}{raison[1:]}"
    return False, raison + redemarrer
