"""Pilotes installés, et ceux pour lesquels une version plus récente existe.

Deux sources sûres : Windows Update (pour tout) et NVIDIA (pour ses cartes graphiques,
que Windows Update sert souvent avec retard). Rien n'est téléchargé ni installé.
Le travail se fait dans PowerShell : aucune bibliothèque de plus dans la mémoire de l'outil.
"""

import re
import subprocess
import winreg
from collections import namedtuple
from datetime import date
from urllib.parse import quote

from moteur import en_meme_temps
from pilote_maj import apport, suspects, telechargeable

PANNE, MAJ, A_JOUR, RIEN = range(4)  # aussi l'ordre d'affichage
ANCIEN_ANS = 5
DELAI_S = 90
WINDOWS_UPDATE = "ms-settings:windowsupdate-optionalupdates"

Appareil = namedtuple("Appareil", "nom classe version date fournisseur materiel")


class Ligne(namedtuple("Ligne", "etat genre nom version detail bouton lien note alerte", defaults=["", "", "", ""])):
    __slots__ = ()

    @property
    def titre(self):
        return f"{self.genre} : {self.nom}"


# `barres` : (nom, part occupée de 0 à 1, place libre, taille), dessinées en rond sous le titre.
Resultat = namedtuple("Resultat", "titre lignes note barres", defaults=[()])

# Une ligne par élément, champs séparés par des tabulations.
DEBUT = """
$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
function Dire { ($args | ForEach-Object { "$_" -replace '\\s+',' ' }) -join "`t" }
function Jour($d) { if ($d) { $d.ToString('yyyy-MM-dd') } }
"""
_INVENTAIRE = DEBUT + """
Get-CimInstance Win32_PnPSignedDriver | Where-Object { $_.DriverVersion -and $_.DeviceName -and $_.DeviceClass } | ForEach-Object {
  Dire 'pilote' $_.DeviceName $_.DeviceClass $_.DriverVersion $_.InfName $_.DriverProviderName $_.HardWareID }
Get-CimInstance Win32_PnPEntity -Filter 'ConfigManagerErrorCode<>0' | ForEach-Object { Dire 'panne' $_.Name $_.ConfigManagerErrorCode }
$s=Get-CimInstance Win32_ComputerSystem; $c=Get-CimInstance Win32_BaseBoard
Dire 'pc' $s.Manufacturer $s.Model $c.Manufacturer $c.Product
try {  # quand le pilote graphique actuel a été installé ; la date du registre est celle de sa sortie
  $g=Get-CimInstance Win32_VideoController | Where-Object Name -like 'NVIDIA*' | Select-Object -First 1
  if ($g) { Dire 'installe' (Get-PnpDeviceProperty -InstanceId $g.PNPDeviceID -KeyName 'DEVPKEY_Device_InstallDate').Data.ToString('s') }
} catch {}
Dire 'fin'
"""
_WINDOWS = DEBUT + """
$r=(New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher().Search("IsInstalled=0 and Type='Driver'")
foreach ($u in $r.Updates) { Dire 'maj' $u.Title $u.DriverModel $u.DriverHardwareID (Jour $u.DriverVerDate) }
if ($r.ResultCode -eq 2) { Dire 'fin' }
"""
_NVIDIA = DEBUT + """
[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
$carte=Get-CimInstance Win32_VideoController | Where-Object Name -like 'NVIDIA*' | Select-Object -First 1
if ($carte) {
  Dire 'carte' $carte.DriverVersion
  $nom=$carte.Name -replace '^NVIDIA ','' -replace ' \\d+ ?GB$',''
  $liste=[xml](Invoke-WebRequest -UseBasicParsing -TimeoutSec 20 'https://www.nvidia.com/Download/API/lookupValueSearch.aspx?TypeID=3').Content
  $p=$liste.LookupValueSearch.LookupValues.LookupValue | Where-Object { $_.SelectSingleNode('Name').InnerText -replace '^NVIDIA ','' -eq $nom } | Select-Object -First 1
  if (-not $p) { Dire 'fin'; exit }
  $os=if ([Environment]::OSVersion.Version.Build -ge 22000) { 135 } else { 57 }
  $url="https://gfwsl.geforce.com/services_toolkit/services/com/nvidia/services/AjaxDriverService.php?func=DriverManualLookup&psfid=$($p.ParentID)&pfid=$($p.Value)&osID=$os&languageCode=1036&beta=0&isWHQL=1&dltype=-1&dch=1&upCRD=0&qnf=0&sort1=0&numberOfResults=1"
  $i=((Invoke-WebRequest -UseBasicParsing -TimeoutSec 20 $url).Content | ConvertFrom-Json).IDS[0].downloadInfo
  Dire 'nvidia' $i.Version $i.DetailsURL $i.DownloadURL $i.ReleaseNotes
}
Dire 'fin'
"""


def executer(script):
    """Lance un script PowerShell qui finit par « Dire 'fin' ». Lignes renvoyées par le script, ou None s'il n'est pas allé au bout."""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=DELAI_S, creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lignes = [x.split("\t") for x in r.stdout.splitlines() if x]
    return lignes[:-1] if lignes and lignes[-1] == ["fin"] else None


def dates_des_pilotes():
    """{(fichier .inf, version): "2024-07-01"}, d'après le registre.

    WMI donne aussi la date, mais en français il inverse le jour et le mois quand il peut.
    """
    dates = {}
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Class") as racine:
        for i in range(winreg.QueryInfoKey(racine)[0]):
            try:
                with winreg.OpenKey(racine, winreg.EnumKey(racine, i)) as classe:
                    for j in range(winreg.QueryInfoKey(classe)[0]):
                        try:
                            with winreg.OpenKey(classe, winreg.EnumKey(classe, j)) as cle:
                                inf, version, jour = (winreg.QueryValueEx(cle, x)[0] for x in ("InfPath", "DriverVersion", "DriverDate"))
                            m, j_, a = (int(x) for x in jour.split("-"))
                            dates[inf.lower(), version] = f"{a:04}-{m:02}-{j_:02}"
                        except (OSError, ValueError):
                            pass  # réservé à l'administrateur, ou fiche incomplète
            except OSError:
                pass
    return dates


def verifier():
    """Interroge Windows et NVIDIA (une dizaine de secondes)."""
    from plantages import _JOURNAUX  # plantages s'appuie sur ce module

    inventaire, windows, nvidia, journaux = en_meme_temps(executer, [(_INVENTAIRE,), (_WINDOWS,), (_NVIDIA,), (_JOURNAUX,)])
    return analyser(inventaire, windows, nvidia, dates_des_pilotes(), journaux=journaux, jeux=jeux_installes())


def jeux_installes():
    from reglages_jeux import installes

    try:
        return [nom for nom, _ in installes()]
    except (OSError, ValueError):
        return []


def nouveau_nvidia():
    """(version, ce qu'elle apporte) si NVIDIA propose plus récent que le pilote installé, sinon None."""
    lignes = executer(_NVIDIA) or []
    carte = next((x[1] for x in lignes if x[0] == "carte" and len(x) > 1), "")
    derniere = next((x for x in lignes if x[0] == "nvidia" and len(x) >= 3), None)
    if not carte or not derniere or _nombres(derniere[1]) <= _nombres(version_nvidia(carte)):
        return None
    return derniere[1], apport(derniere[4] if len(derniere) > 4 else "", jeux_installes())


# ---------------------------------------------------------------- tri

MARQUES = (
    ("nvidia", "NVIDIA"), ("advanced micro", "AMD"), ("amd", "AMD"), ("intel", "Intel"), ("realtek", "Realtek"), ("qualcomm", "Qualcomm"), ("mediatek", "MediaTek"),
    ("logitech", "Logitech"), ("micron", "Micron"), ("samsung", "Samsung"), ("microsoft", "Microsoft"),
)
GENRES = ("Carte graphique", "Wi-Fi", "Réseau par câble", "Bluetooth", "Son", "Carte mère", "Stockage", "Périphériques", "Autres")
CLASSES = {
    "DISPLAY": "Carte graphique", "BLUETOOTH": "Bluetooth", "MEDIA": "Son", "SYSTEM": "Carte mère", "SECURITYDEVICES": "Carte mère", "SCSIADAPTER": "Stockage", "HDC": "Stockage",
    "USB": "Périphériques", "HIDCLASS": "Périphériques", "MOUSE": "Périphériques", "KEYBOARD": "Périphériques", "MONITOR": "Périphériques",
}
ACCESSOIRES = ("SOFTWARECOMPONENT", "AUDIOPROCESSINGOBJECT", "EXTENSION")  # livrés avec le pilote principal
CARTES_VIRTUELLES = ("virtual", "miniport", "kernel debug", "vpn", "tap-", "wintun", "hyper-v")
SITES = {
    "AMD": "https://www.amd.com/fr/support/download/drivers.html",
    "Intel": "https://www.intel.fr/content/www/fr/fr/support/detect.html",
    "NVIDIA": "https://www.nvidia.com/fr-fr/drivers/",
}
PANNES = {"10": "ne démarre pas", "22": "est désactivé", "28": "n'a pas de pilote", "31": "ne fonctionne pas", "43": "a signalé un problème et a été arrêté"}


def marque(fournisseur):
    bas = fournisseur.lower()
    return next((nom for debut, nom in MARQUES if debut in bas), fournisseur or "Inconnu")


def genre(a):
    classe = a.classe.upper()
    if marque(a.fournisseur) == "Logitech":  # casque, souris et pièces de G HUB : un seul ensemble
        return "Périphériques"
    if classe == "NET":
        return "Wi-Fi" if any(x in a.nom.lower() for x in ("wireless", "wi-fi", "wifi", "802.11", "wlan")) else "Réseau par câble"
    return CLASSES.get(classe, "Autres")


def version_nvidia(version):
    """32.0.16.1664 pour Windows, 616.64 pour NVIDIA."""
    chiffres = "".join(version.split(".")[-2:])[-5:]
    return f"{chiffres[:3]}.{chiffres[3:]}" if len(chiffres) == 5 and chiffres.isdigit() else version


def _nombres(version):
    return [int(x) for x in version.split(".") if x.isdigit()]


def _jour(texte):
    return f"{texte[8:10]}/{texte[5:7]}/{texte[:4]}" if len(texte) == 10 else ""


def page_chipset(carte):
    """(chipset, sa page chez AMD) d'après le nom de la carte mère, sinon ("", "")."""
    m = re.search(r"\b(A320|B350|X370|B450|X470|A520|B550|X570|A620|B650E?|X670E?|B840|B850|X870E?)(?=M?\b|M?-|I\b)", carte.upper())
    if not m:
        return "", ""
    socle = "am4" if m[1][1:] in ("320", "350", "370", "450", "470", "520", "550", "570") else "am5"
    return m[1], f"https://www.amd.com/fr/support/downloads/drivers.html/chipsets/{socle}/{m[1].lower()}.html"


def page_du_pc(pc):
    """(nom du PC ou de sa carte mère, recherche de sa page de pilotes)."""
    fabricant, modele, carte_fab, carte = (pc + [""] * 4)[:4]
    # PC monté : le modèle est vide, générique ou identique à celui de la carte mère.
    monte = not modele or modele == carte or any(x in modele.lower() for x in ("o.e.m", "system product", "default", "ms-7"))
    nom = f"{carte_fab.split()[0] if carte_fab else ''} {carte}".strip() if monte else f"{fabricant} {modele}".strip()
    return nom, f"https://www.google.com/search?q={quote(nom + ' support pilotes site officiel')}" if nom else ""


def analyser(inventaire, windows, nvidia, dates, aujourdhui=None, journaux=None, jeux=()):
    """Resultat à afficher ; `None` à la place d'une source : elle n'a pas répondu."""
    if inventaire is None:
        return Resultat("La vérification a échoué", [], "Windows n'a pas donné la liste des pilotes. Réessaie dans un instant.")
    aujourdhui = aujourdhui or date.today()
    appareils = [
        Appareil(nom, classe, version, dates.get((inf.lower(), version), ""), fournisseur, materiel)
        for x in inventaire
        if x[0] == "pilote" and len(x) >= 7
        for nom, classe, version, inf, fournisseur, materiel in [x[1:7]]
    ]
    pc = next((x[1:] for x in inventaire if x[0] == "pc"), [])
    nom_pc, recherche = page_du_pc(pc)
    lignes = [
        Ligne(PANNE, "En panne", x[1] or "Appareil inconnu", "", f"Cet appareil {PANNES.get(x[2], 'ne marche pas correctement')} (code {x[2]}).", "Windows Update", WINDOWS_UPDATE)
        for x in inventaire
        if x[0] == "panne" and x[2] != "22"  # désactivé : un choix, pas une panne
    ]

    groupes = {}
    fournis = 0  # pilotes livrés et suivis par Windows lui-même
    for a in appareils:
        g, m = genre(a), marque(a.fournisseur)
        if a.classe.upper() in ACCESSOIRES or (a.classe.upper() == "NET" and any(x in a.nom.lower() for x in CARTES_VIRTUELLES)):
            continue
        if m == "Microsoft" and g not in ("Carte graphique", "Wi-Fi", "Réseau par câble"):
            fournis += 1
            continue
        groupes.setdefault((g, m), []).append(a)

    if ("Carte graphique", "NVIDIA") in groupes:
        groupes.pop(("Son", "NVIDIA"), None)  # installé avec le pilote de la carte graphique

    proposees = [x[1:5] for x in windows or [] if x[0] == "maj" and len(x) >= 5]
    derniere = next((x[1:5] for x in nvidia or [] if x[0] == "nvidia" and len(x) >= 3), None)
    installe = next((x[1] for x in inventaire if x[0] == "installe" and len(x) > 1), "")
    for (g, m), membres in groupes.items():
        principal = max(membres, key=lambda a: a.date)
        version = version_nvidia(principal.version) if (g, m) == ("Carte graphique", "NVIDIA") else principal.version
        noms = list(dict.fromkeys(a.nom for a in membres))
        nom = noms[0] if len(noms) == 1 else f"{m} ({len(noms)} appareils)"
        mienne = next((p for p in proposees if any(p[2] and a.materiel.lower().startswith(p[2].lower()) for a in membres)), None)
        du = f" du {_jour(principal.date)}" if principal.date else ""
        depuis = f"Installé : {version}{',' if du else ''}{du}" if len(noms) == 1 else f"{len(membres)} pilotes{', le plus récent' if du else ''}{du}"
        if (g, m) == ("Carte graphique", "NVIDIA") and derniere:
            nouvelle, lien, fichier, notes = (list(derniere) + ["", ""])[:4]
            alerte = suspects(journaux, installe)
            if _nombres(nouvelle) > _nombres(version):
                lien = lien if lien.startswith("https://www.nvidia.com/") else SITES["NVIDIA"]
                bouton, lien = ("Mettre à jour", f"faire:{fichier}") if telechargeable(fichier) else ("Voir chez NVIDIA", lien)
                lignes.append(Ligne(MAJ, g, nom, version, f"{depuis}. NVIDIA propose la {nouvelle}.", bouton, lien, apport(notes, jeux), alerte))
            else:
                lignes.append(Ligne(A_JOUR, g, nom, version, f"{depuis}. C'est la dernière version de NVIDIA.", alerte=alerte))
            continue
        if mienne:
            proposees.remove(mienne)
            lignes.append(Ligne(MAJ, g, nom, version, f"{depuis}. Windows en propose un du {_jour(mienne[3])}.", "Windows Update", WINDOWS_UPDATE))
            continue
        detail = depuis + ("." if windows is None else ". Windows n'a rien de plus récent.")
        ancien = principal.date and aujourdhui.year - int(principal.date[:4]) >= ANCIEN_ANS
        bouton, lien = "", ""
        if m == "Logitech":
            detail += " Logitech G HUB s'en occupe."
        elif m == "AMD" and g == "Carte mère" and page_chipset((pc + [""] * 4)[3])[0]:
            chipset, lien = page_chipset(pc[3])
            detail += f" Ta carte : {pc[3]}. Sur la page, prends « AMD Chipset Drivers »."
            bouton = f"Page de ton {chipset}"
        elif m in SITES and g in ("Carte graphique", "Carte mère"):
            detail += f" {m} peut en avoir un plus récent."
            bouton, lien = f"Voir chez {m}", SITES[m]
        elif g == "Wi-Fi" and ancien:
            detail += " Vieux pilote : le fabricant ne suit sans doute plus cette carte."
        elif ancien and m != "Microsoft" and g in ("Son", "Réseau par câble", "Bluetooth") and recherche:
            detail += f" La page de ton {nom_pc} peut en avoir un plus récent."
            bouton, lien = "Chercher sa page", recherche
        lignes.append(Ligne(RIEN, g, nom, version, detail, bouton, lien))

    # Proposés par Windows pour un appareil que l'on n'a pas su relier.
    lignes += [Ligne(MAJ, "Windows Update", p[1] or p[0], "", f"Windows propose un pilote du {_jour(p[3])}.", "Windows Update", WINDOWS_UPDATE) for p in proposees]
    rang = {g: i for i, g in enumerate(GENRES)}
    lignes.sort(key=lambda x: (x.etat if x.etat <= MAJ else A_JOUR, rang.get(x.genre, 0), x.nom))

    a_nvidia = ("Carte graphique", "NVIDIA") in groupes
    muettes = [nom for nom, absente in (("Windows Update", windows is None), ("NVIDIA", a_nvidia and derniere is None)) if absente]
    pannes, majs = (sum(x.etat == e for x in lignes) for e in (PANNE, MAJ))
    sources = [nom for nom, reponse in (("Windows Update", windows), ("NVIDIA", derniere)) if reponse is not None]
    if pannes:
        titre = f"{pannes} appareil{'s' if pannes > 1 else ''} en panne"
    elif majs:
        titre = f"{majs} pilote{'s' if majs > 1 else ''} à mettre à jour"
    elif sources and not muettes:
        titre = "Rien à mettre à jour"
    elif sources:
        titre = "Rien trouvé, mais la vérification est incomplète"
    else:
        titre = "Impossible de savoir si tout est à jour"
    note = f"D'après {' et '.join(sources)}." if sources else "Aucune réponse : vérifie ta connexion et réessaie."
    if sources:
        note += "".join(f" {nom} n'a pas répondu." for nom in muettes)
    if fournis:
        s = fournis > 1
        note += f" {fournis} autre{'s' * s} pilote{'s' * s} {'sont' if s else 'est'} fourni{'s' * s} par Windows, qui {'les' if s else 'le'} met à jour lui-même."
    return Resultat(titre, lignes, note)
