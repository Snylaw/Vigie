"""Ce qui se lance avec Windows, ce que ça coûte, et de quoi l'arrêter.

Arrêter un programme écrit la même marque que le Gestionnaire des tâches (StartupApproved) :
rien n'est supprimé, et tout se réactive d'ici ou de là-bas. Ceux qui se lancent pour tous les
comptes du PC demandent l'accord de Windows : corrections.py s'en charge.
"""

import ctypes
import os
import re
import struct
import subprocess
import time
import winreg
from collections import namedtuple
from ctypes import wintypes

import demarrage
from icones import PAQUET
from pilotes import DEBUT, Resultat, executer
from programmes import chemin_de, nom_lisible

_, A_VOIR, BIEN, NEUTRE = range(4)  # mêmes rangs que dans pilotes : la page est commune
LOURD_MO = 200
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN32 = r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"
MARQUES = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"
PAQUETS = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\SystemAppData"
ARRETE, ACTIF = 1, 2  # état d'une tâche de paquet

SOI = "Vigie"  # rubrique de Vigie, quand elle n'a pas encore son raccourci
PC = "PC "  # devant les rubriques qui valent pour tous les comptes : il faut l'accord de Windows

# `cle` : pour reconnaître le programme. `reglage` : (rubrique, nom) de ce qui l'arrête. Rubriques : Run, Run32 et StartupFolder
# (la marque de Windows), Paquet (programme du Microsoft Store et ses tâches), Tache (tâche planifiée, avec son chemin).
Lancement = namedtuple("Lancement", "nom cle chemin actif reglage")
Ligne = namedtuple("Ligne", "etat titre detail bouton lien icone mo", defaults=["", "", "", "", 0])  # `etat` None : intertitre ; `icone` : voir icones.lire

_SCRIPT = DEBUT + """
$sh=New-Object -ComObject WScript.Shell
foreach ($ou in 'Startup','CommonStartup') {
  Get-ChildItem ([Environment]::GetFolderPath($ou)) -File | Where-Object Name -ne 'desktop.ini' | ForEach-Object {
    $cible=if ($_.Extension -eq '.lnk') { $sh.CreateShortcut($_.FullName).TargetPath } else { $_.FullName }
    Dire 'raccourci' $ou $_.Name $cible }
}
Get-ScheduledTask | Where-Object { $_.TaskPath -notlike '\\Microsoft\\*' -and ($_.Triggers | Where-Object { $_.CimClass.CimClassName -in 'MSFT_TaskLogonTrigger','MSFT_TaskBootTrigger' }) } | ForEach-Object {
  Dire 'tache' $_.TaskName $_.State ($_.Actions | Select-Object -First 1).Execute $_.TaskPath }
Dire 'fin'
"""


def verifier():
    lancements, complet = lire()
    return _avec_vigie(analyser(lancements, memoires(), complet), demarrage.actif())


def _avec_vigie(r, lancee):
    """Vigie elle-même, quand rien ne la lance encore avec Windows : elle ne serait pas dans la liste."""
    if not lancee and not any(x.titre == "Vigie" for x in r.lignes):
        r.lignes.insert(0, Ligne(NEUTRE, "Vigie", "Elle ne se lance pas avec Windows : tant que tu ne l'ouvres pas, elle ne surveille rien.", "Lancer avec Windows", f"faire:activer\t{SOI}\t", str(demarrage.ICONE)))
    return r


# ---------------------------------------------------------------- lecture


def programme(commande):
    """Chemin du programme dans une ligne de commande, avec ou sans guillemets."""
    commande = os.path.expandvars(commande.strip())
    m = re.match(r'"([^"]+)"', commande) or re.match(r"(.+?\.exe)(?=\s|$)", commande, re.I)
    return os.path.normpath(m[1]) if m else commande


def _valeurs(racine, chemin):
    """{nom: donnée} d'une clé du registre ; {} si elle n'existe pas."""
    try:
        with winreg.OpenKey(racine, chemin, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as cle:
            return {nom: valeur for nom, valeur, _ in (winreg.EnumValue(cle, i) for i in range(winreg.QueryInfoKey(cle)[1]))}
    except OSError:
        return {}


def _sous_cles(chemin):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, chemin) as cle:
            return [winreg.EnumKey(cle, i) for i in range(winreg.QueryInfoKey(cle)[0])]
    except OSError:
        return []


def permis(marque):
    """Pas de marque, ou premier octet pair : le programme se lance."""
    return not marque or marque[0] % 2 == 0


def lire():
    """([Lancement], complet) ; `complet` faux si les raccourcis et les tâches n'ont pas pu être lus."""
    trouves = []
    for racine, chemin, rubrique in ((winreg.HKEY_CURRENT_USER, RUN, "Run"), (winreg.HKEY_LOCAL_MACHINE, RUN, "Run"), (winreg.HKEY_LOCAL_MACHINE, RUN32, "Run32")):
        portee = "" if racine == winreg.HKEY_CURRENT_USER else PC
        marques = _valeurs(racine, rf"{MARQUES}\{rubrique}")
        for nom, commande in _valeurs(racine, chemin).items():
            if nom and isinstance(commande, str) and commande.strip():
                exe = programme(commande)
                trouves.append(Lancement(_nom(nom, exe), f"{nom} {exe}", exe, permis(marques.get(nom)), (portee + rubrique, nom)))
    for paquet in _sous_cles(PAQUETS):
        etats = {x: _valeurs(winreg.HKEY_CURRENT_USER, rf"{PAQUETS}\{paquet}\{x}").get("State") for x in _sous_cles(rf"{PAQUETS}\{paquet}")}
        taches = [x for x, etat in etats.items() if etat == ACTIF] or [x for x, etat in etats.items() if etat == ARRETE]
        if taches:  # sinon jamais activé, ou imposé par une entreprise : inutile d'en parler
            nom = paquet.rsplit("_", 1)[0].rsplit(".", 1)[-1]
            trouves.append(Lancement(nom, paquet, "", ACTIF in etats.values(), ("Paquet", "\\".join((paquet, *taches)))))
    reponse = executer(_SCRIPT)
    marques = {ou: _valeurs(racine, rf"{MARQUES}\StartupFolder") for ou, racine in (("Startup", winreg.HKEY_CURRENT_USER), ("CommonStartup", winreg.HKEY_LOCAL_MACHINE))}
    for x in reponse or []:
        if x[0] == "raccourci" and len(x) >= 4:
            _, ou, fichier, cible = x[:4]
            reglage = ("" if ou == "Startup" else PC) + "StartupFolder", fichier
            trouves.append(Lancement(_nom(fichier.rsplit(".", 1)[0], ""), f"{fichier} {cible}", cible, permis(marques[ou].get(fichier)), reglage))
        elif x[0] == "tache" and len(x) >= 5:
            exe = programme(x[3])
            trouves.append(Lancement(_nom(x[1], exe), f"{x[1]} {exe}", exe, x[2] != "Disabled", (PC + "Tache", x[4] + x[1])))
    return trouves, reponse is not None


def _nom(nom, exe):
    secours = re.sub(r"^electron\.app\.", "", nom)
    if not exe:
        return secours
    lisible, fichier = nom_lisible(exe), exe.rsplit("\\", 1)[-1].removesuffix(".exe")
    # « Blitz » plutôt que com.blitz.app, mais « Overwolf » plutôt que ow_launcher.
    return secours if lisible == fichier and "." not in secours else lisible


# ---------------------------------------------------------------- mémoire utilisée

_k, _p = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
_k.OpenProcess.restype = wintypes.HANDLE
_k.CloseHandle.argtypes = [wintypes.HANDLE]
_p.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]


def memoires():
    """[(chemin en minuscules, Mo)] des programmes ouverts."""
    numeros, recus = (wintypes.DWORD * 4096)(), wintypes.DWORD()
    _p.EnumProcesses(numeros, ctypes.sizeof(numeros), ctypes.byref(recus))
    trouves, etat = [], ctypes.create_string_buffer(96)
    for numero in numeros[: recus.value // 4]:
        chemin = chemin_de(numero)
        poignee = chemin and _k.OpenProcess(0x1000, False, numero)
        if not poignee:
            continue
        # 96 octets : avec la mémoire propre au programme, comme le Gestionnaire des tâches. Ancien Windows : 72, sans elle.
        if _p.GetProcessMemoryInfo(poignee, etat, 96):
            octets = struct.unpack_from("<Q", etat, 80)[0]
        else:
            octets = struct.unpack_from("<Q", etat, 16)[0] if _p.GetProcessMemoryInfo(poignee, etat, 72) else 0
        _k.CloseHandle(poignee)
        trouves.append((chemin.lower(), octets / 2**20))
    return trouves


def memoire_de(chemin, ouverts):
    """Mo pris par un programme et tout ce qui tourne depuis son dossier, ou 0 s'il est fermé."""
    if "\\" not in chemin:
        return 0
    bas = chemin.lower()
    dossier = bas.rsplit("\\", 1)[0] + "\\"
    # Dossier partagé par des programmes sans rapport : ne compter que celui-là.
    commun = "\\windows\\" in dossier or dossier.count("\\") < 3
    return sum(mo for c, mo in ouverts if c == bas or (not commun and c.startswith(dossier)))


# ---------------------------------------------------------------- avis

_PLUS_TARD = "Tu l'ouvriras toi-même quand tu en auras besoin."
_LANCEUR = "Tes jeux se lancent très bien sans lui : il s'ouvrira avec eux."
TOUJOURS = 2  # à garder, et sans bouton : inutile d'y pousser
# (mots à trouver dans `cle`, nom à afficher ou "", à garder, avis). Le premier qui convient l'emporte.
CONNUS = (
    ("vigie.lnk", "Vigie", True, "Elle surveille ta connexion dès l'allumage."),
    ("securityhealth", "Icône de Sécurité Windows", TOUJOURS, "Elle montre l'état de l'antivirus, qui marche même sans elle."),
    ("vanguard vgtray", "Riot Vanguard", TOUJOURS, "L'anti-triche de Riot. Laisse-le : VALORANT et League of Legends peuvent refuser de démarrer sans lui."),
    ("rtkaud realtek ravcpl", "Realtek (son)", TOUJOURS, "Il gère le son et la détection du casque."),
    ("synaptics syntp elan etdctrl", "", TOUJOURS, "Il gère le pavé tactile."),
    ("nvidia nvcontainer nvbackend amdrsserv radeon", "", TOUJOURS, "Il accompagne la carte graphique."),
    ("lghub logitech razer synapse corsair icue steelseries", "", True, "Il applique les réglages de ta souris, de ton clavier ou de ton casque."),
    ("onedrive", "OneDrive", True, "Garde-le si tu y sauvegardes tes fichiers. Sinon, tu peux l'arrêter."),
    ("discord.exe", "Discord", False, "Sans lui, pas de messages ni d'appels tant que tu ne l'as pas ouvert."),
    ("wallpaper", "Wallpaper Engine", False, "Sans lui, ton fond d'écran animé ne revient pas tout seul."),
    ("riotclient", "Client Riot", False, _LANCEUR),
    ("steam.exe", "Steam", False, _LANCEUR),
    ("epicgameslauncher", "Epic Games", False, _LANCEUR),
    ("ealauncher eadesktop", "EA app", False, _LANCEUR),
    ("battle.net", "Battle.net", False, _LANCEUR),
    ("ubisoft upc.exe", "Ubisoft Connect", False, _LANCEUR),
    ("galaxyclient", "GOG Galaxy", False, _LANCEUR),
    ("roblox", "Roblox", False, _LANCEUR),
    ("pokebot", "PokéBot", False, "Sans lui, pas d'alertes sur ce PC tant que tu ne l'as pas ouvert."),
    ("figma_agent", "Figma (polices)", False, "Il sert seulement à utiliser tes polices dans Figma depuis le navigateur."),
    ("msedge.exe", "Microsoft Edge", False, _PLUS_TARD),
    ("chrome.exe", "Google Chrome", False, _PLUS_TARD),
    ("teams", "Microsoft Teams", False, "Sans lui, pas d'appels Teams tant que tu ne l'as pas ouvert."),
    ("officehub", "Microsoft 365", False, "Word et Excel marchent très bien sans lui."),
    ("startexperiences", "Actualités et widgets", False, "Il prépare les actualités du menu Widgets."),
    ("whatsapp", "WhatsApp", False, "Sans lui, pas de messages tant que tu ne l'as pas ouvert."),
    ("yourphone crossdevice", "Mobile connecté", False, "Il relie ton téléphone au PC. Inutile si tu ne t'en sers pas."),
    ("gamingapp", "Xbox", False, _LANCEUR),
    ("claude", "Claude", False, _PLUS_TARD),
    ("sandisk", "SanDisk Dashboard", False, "Il surveille ton SSD et prévient des mises à jour. Le SSD marche sans lui."),
    ("bluestacks", "BlueStacks", False, _PLUS_TARD),
    ("btweb bittorrent utorrent qbittorrent", "", False, "Il peut envoyer et recevoir en arrière-plan, et donc ralentir ta connexion. " + _PLUS_TARD),
    ("spotify notion curseforge overwolf blitz voicemod docker protonvpn skype opera brave firefox adobe ccleaner cortana copilot slack zoom telegram medal modrinth", "", False, _PLUS_TARD),
)
_INCONNU = "Vigie ne le connaît pas : arrête-le seulement si tu sais à quoi il sert."


def avis(x):
    """(nom, à garder, phrase, connu)."""
    bas = x.cle.lower()
    for mots, nom, garder, phrase in CONNUS:
        if any(m in bas for m in mots.split()):
            return nom or x.nom, garder, phrase, True
    return x.nom, False, _INCONNU, False


def _mo(mo):
    return f"{mo / 1024:.1f} Go".replace(".", ",") if mo >= 1000 else f"{round(mo)} Mo"


def _ligne(etat, nom, detail, x, actif, mo=0):
    accord = " Windows te demandera ton accord." if x.reglage[0].startswith(PC) else ""
    return Ligne(etat, nom, detail + accord, "Ne plus lancer" if actif else "Réactiver", "faire:" + "\t".join(("arreter" if actif else "activer", *x.reglage)), _icone(x), round(mo))


def _icone(x):
    if x.reglage[0] == "Paquet":
        return PAQUET + x.reglage[1].split("\\")[0]
    return x.chemin if ":\\" in x.chemin else ""


def analyser(lancements, ouverts, complet=True, existe=os.path.exists):
    arretables, gardes, arretes = [], [], []
    total = 0
    for x in lancements:
        nom, garder, phrase, connu = avis(x)
        if not x.actif:
            arretes.append((nom.lower(), _ligne(NEUTRE, nom, "Ne se lance plus avec Windows.", x, False)))
            continue
        # Les programmes du Microsoft Store ne donnent pas leur emplacement.
        mo = memoire_de(x.chemin, ouverts)
        if ":\\" in x.chemin and not existe(x.chemin):
            phrase, garder, connu = "Son programme n'existe plus sur le PC : c'est un reste, tu peux l'arrêter.", False, True
        detail = f"Utilise {_mo(mo)} en ce moment. {phrase}" if mo >= 1 else phrase
        if garder:
            gardes.append((-mo, Ligne(BIEN, nom, detail, icone=_icone(x)) if garder == TOUJOURS else _ligne(BIEN, nom, detail, x, True, mo)))
        else:
            total += mo
            arretables.append((-mo, _ligne(A_VOIR if connu and mo >= LOURD_MO else NEUTRE, nom, detail, x, True, mo)))
    lignes = []
    for titre, groupe in (("Tu peux les arrêter", arretables), ("À garder", gardes), ("Déjà arrêtés", arretes)):
        if groupe:
            lignes += [Ligne(None, titre)] + [ligne for _, ligne in sorted(groupe, key=lambda g: g[0])]
    n = len(arretables) + len(gardes)
    if not n:
        titre = "Rien ne se lance avec Windows"
    else:
        titre = f"{n} programme{'s se lancent' if n > 1 else ' se lance'} avec Windows"
    note = "Arrêter un programme ne le désinstalle pas : il ne s'ouvre plus tout seul, et tu peux le réactiver ici."
    if total >= LOURD_MO:
        note += f" Ceux que tu peux arrêter prennent {_mo(total)} de mémoire en ce moment."
    if not complet:
        note += " Liste incomplète : Windows n'a pas donné les raccourcis et les tâches."
    return Resultat(titre, lignes, note)


# ---------------------------------------------------------------- réglage


def marquer(rubrique, nom, arreter, compte=winreg.HKEY_CURRENT_USER, racine=MARQUES):
    """Comme le Gestionnaire des tâches : 3 et la date d'arrêt, ou 2 et des zéros."""
    marque = struct.pack("<IQ", 3, int((time.time() + 11644473600) * 1e7)) if arreter else struct.pack("<IQ", 2, 0)
    with winreg.CreateKeyEx(compte, rf"{racine}\{rubrique}", 0, winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as cle:
        winreg.SetValueEx(cle, nom, 0, winreg.REG_BINARY, marque)


def _marquer_paquet(noms, arreter, racine=PAQUETS):
    """Comme les Paramètres de Windows, pour un programme du Microsoft Store."""
    paquet, *taches = noms.split("\\")
    valeurs = {"State": ARRETE, "LastDisabledTime": int(time.time())} if arreter else {"State": ACTIF, "UserEnabledStartupOnce": 1}
    for tache in taches:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{racine}\{paquet}\{tache}", 0, winreg.KEY_SET_VALUE) as cle:
            for nom, valeur in valeurs.items():
                winreg.SetValueEx(cle, nom, 0, winreg.REG_DWORD, valeur)


def depart(rubrique, nom, arreter):
    """La demande à passer à corrections.en_administrateur pour un programme lancé chez tout le monde."""
    return "depart", "\t".join((rubrique.removeprefix(PC), nom, "non" if arreter else "oui"))


def _pour_tous(rubrique, nom, arreter):
    """"" si c'est fait, sinon la raison."""
    import corrections
    import droits

    refusees, raison = corrections.en_administrateur([depart(rubrique, nom, arreter)])
    if not refusees:
        return ""
    ou = "le logiciel lui-même" if rubrique == PC + "Tache" else "le Gestionnaire des tâches, onglet Démarrage"
    return corrections.SANS_ACCORD if raison == droits.REFUSE else f"Windows a refusé. Passe par {ou}."


def regler(demande):
    """« arreter » ou « activer », rubrique et nom, séparés par des tabulations ; renvoie (réussi, phrase, bouton pour annuler)."""
    action, rubrique, nom = demande.split("\t")
    arreter = action == "arreter"
    try:
        if rubrique == SOI:
            demarrage.desactiver() if arreter else demarrage.activer()
        elif rubrique.startswith(PC):
            refus = _pour_tous(rubrique, nom, arreter)
            if refus:
                return False, refus
        elif rubrique == "Paquet":
            _marquer_paquet(nom, arreter)
        else:
            marquer(rubrique, nom, arreter)
    except (OSError, subprocess.SubprocessError) as erreur:
        return False, f"Windows a refusé : {getattr(erreur, 'strerror', None) or erreur}. Passe par le Gestionnaire des tâches, onglet Démarrage."
    inverse = "faire:" + "\t".join(("activer" if arreter else "arreter", rubrique, nom))
    if arreter:
        return True, "Il ne se lancera plus avec Windows. S'il est ouvert, il le reste jusqu'à ce que tu le fermes.", ("Réactiver", inverse)
    return True, "Il se lancera au prochain démarrage de Windows.", ("Ne plus lancer", inverse)
