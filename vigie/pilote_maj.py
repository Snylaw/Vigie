"""Le pilote NVIDIA : ce qu'apporte la nouvelle version, les plantages depuis celui qui est là, et sa mise à jour."""

import base64
import ctypes
import os
import re
from ctypes import wintypes
from datetime import datetime
from html import unescape
from urllib.parse import unquote

import droits

# La seule adresse que Vigie accepte de télécharger puis de lancer. Sans guillemet ni espace : elle entre telle quelle dans le script.
TELECHARGEMENT = re.compile(r"https://[a-z]{2}\.download\.nvidia\.com/Windows/[\d.]+/[\w.-]+\.exe")


RETOUR = "Dans la fenêtre ouverte : Cartes graphiques, ta carte, onglet Pilote, « Restaurer le pilote ». Bouton grisé : réinstalle une version d'avant depuis nvidia.com."


def telechargeable(url):
    return bool(TELECHARGEMENT.fullmatch(url))


def _meme(nom):
    return re.sub(r"[^a-z0-9]", "", nom.casefold())


def apport(notes, jeux=()):
    """Une ligne tirée des notes de NVIDIA (en anglais, codées comme une adresse). `jeux` : noms des jeux installés. "" si on n'y lit rien."""
    texte = unquote(notes)
    corriges = texte.partition("Fixed Gaming Bugs")[2].partition("Fixed General Bugs")[0]  # les bugs de jeu seulement
    corriges = [unescape(re.sub(r"<[^>]+>", "", x)).split(":")[0].strip() for x in re.findall(r"<li>(.*?)</li>", corriges, re.S)]
    suivis = re.search(r"\bincluding\s+(.+?)\.\s*(?:<|$)", texte, re.S)
    suivis = [x.strip() for x in re.split(r",\s*(?:and\s+)?|\s+and\s+", unescape(re.sub(r"<[^>]+>|[™®]", "", suivis[1]))) if x.strip()] if suivis else []
    miens = {_meme(x) for x in jeux} - {""}  # un titre sans lettre latine ne se compare pas
    for noms, phrase in ((corriges, "Corrige un bug dans {}, un jeu que tu as."), (suivis, "Optimisé pour {}, un jeu que tu as.")):
        mien = next((x for x in noms if _meme(x) in miens), None)
        if mien:
            return phrase.format(mien)
    morceaux = [f"Optimisé pour {', '.join(suivis[:3])}."] if suivis else []
    if corriges:
        s = "s" * (len(corriges) > 1)
        morceaux.append(f"Corrige {len(corriges)} bug{s} de jeu.")
    return " ".join(morceaux)


def suspects(journaux, installe, maintenant=None):
    """La phrase à dire si les plantages se sont multipliés depuis que ce pilote est là, sinon "".

    `journaux` : les lignes lues par plantages._JOURNAUX ; `installe` : « 2026-12-01T18:04:00 ».
    """
    from plantages import BLEU, GRAPHIQUE, lire

    if not journaux or not installe:
        return ""
    maintenant = maintenant or datetime.now()
    try:
        depuis = datetime.fromisoformat(installe)
    except ValueError:
        return ""
    pannes = [x for x in lire(journaux) if x.genre in (BLEU, GRAPHIQUE)]
    apres = [x for x in pannes if x.quand >= depuis]
    debut = depuis - (maintenant - depuis)  # la même durée, avant
    avant = sum(debut <= x.quand < depuis for x in pannes)
    if len(apres) < 2 or len(apres) <= avant:
        return ""
    quoi = "écrans bleus" if all(x.genre == BLEU for x in apres) else "plantages graphiques"
    # Un journal de Windows qui ne remonte pas assez loin ne permet pas de dire « aucun avant ».
    couvert = any(x[0] == "depuis" and len(x) > 1 and datetime.fromisoformat(x[1]) <= debut for x in journaux)
    contre = f" ({avant or 'aucun'} sur la même durée avant)" if avant or couvert else ""
    return f"{len(apres)} {quoi} depuis ce pilote, installé le {depuis:%d/%m}{contre}."


# Tout se fait dans un seul programme élevé : une seule demande de Windows. Le point de restauration d'abord : long, il ne doit
# pas s'écouler entre la vérification de la signature et le lancement. Le dossier est fermé à tous sauf aux administrateurs.
_SCRIPT = """
$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
$code=12
$d=Join-Path "$env:SystemRoot\\Temp" ('vigie-pilote-'+[guid]::NewGuid().ToString('N'))
try {
  Checkpoint-Computer -Description 'Vigie : avant le pilote graphique' -RestorePointType DEVICE_DRIVER_INSTALL -WarningAction SilentlyContinue
  # Windows n'en fait qu'un par jour : celui des dernières 24 h convient.
  if (-not (Get-ComputerRestorePoint | Where-Object { $_.ConvertToDateTime($_.CreationTime) -gt (Get-Date).AddHours(-25) })) { throw 'point' }
  $code=10
  New-Item -ItemType Directory $d | Out-Null
  & "$env:SystemRoot\\System32\\icacls.exe" $d /inheritance:r /grant:r '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-18:(OI)(CI)F' | Out-Null
  if ($LASTEXITCODE -ne 0) { throw 'droits' }
  $f=Join-Path $d 'pilote.exe'
  (New-Object Net.WebClient).DownloadFile('@URL@',$f)
  $code=11
  $s=Get-AuthenticodeSignature $f
  if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch '(^|, )O=NVIDIA Corporation(,|$)') { throw 'signature' }
  $code=13
  if ((Start-Process $f -Wait -PassThru).ExitCode -eq 0) { $code=0 }
} catch {} finally { Remove-Item -Recurse -Force $d -ErrorAction SilentlyContinue }
exit $code
"""
_ECHECS = {
    10: "Le téléchargement a raté : vérifie ta connexion et la place libre, puis réessaie.",
    11: "Le fichier reçu n'est pas signé par NVIDIA : il n'a pas été lancé.",
    12: "Windows n'a pas pu faire de point de restauration : rien n'a été installé. Active la « protection du système » de ton disque C:, ou passe par le site de NVIDIA.",
    13: "L'installateur NVIDIA ne s'est pas terminé. Si l'affichage se comporte mal, reviens au point de restauration « Vigie : avant le pilote graphique ».",
}


def _attendre(processus):
    """Le code de sortie, une fois le programme élevé terminé."""
    noyau = ctypes.WinDLL("kernel32")
    noyau.WaitForSingleObject.argtypes = wintypes.HANDLE, wintypes.DWORD
    noyau.GetExitCodeProcess.argtypes = wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)
    noyau.CloseHandle.argtypes = [wintypes.HANDLE]
    code = wintypes.DWORD(1)
    noyau.WaitForSingleObject(processus, 0xFFFFFFFF)
    noyau.GetExitCodeProcess(processus, ctypes.byref(code))
    noyau.CloseHandle(processus)
    return code.value


def mettre_a_jour(url, lancer=droits.lancer_en_administrateur, attendre=_attendre):
    """Télécharge, vérifie, fait un point de restauration, lance l'installateur ; renvoie (réussi, phrase)."""
    if not telechargeable(url):
        return False, "Cette adresse n'est pas celle d'un pilote NVIDIA : rien n'a été téléchargé."
    dossier = ctypes.create_unicode_buffer(260)  # pas le PATH : il se change sans droits
    ctypes.windll.kernel32.GetSystemDirectoryW(dossier, 260)
    code = base64.b64encode(_SCRIPT.replace("@URL@", url).encode("utf-16-le")).decode()
    ctypes.windll.user32.AllowSetForegroundWindow(ctypes.c_ulong(0xFFFFFFFF))
    processus, _ = lancer(os.path.join(dossier.value, r"WindowsPowerShell\v1.0\powershell.exe"), f"-NoProfile -NonInteractive -EncodedCommand {code}")
    if not processus:
        return False, "Rien n'a été installé : Windows n'a pas eu ton accord."
    sortie = attendre(processus)
    if sortie:
        return False, _ECHECS.get(sortie, "La mise à jour n'a pas abouti.")
    return True, "Le pilote est installé. Redémarre le PC si NVIDIA le demande."
