"""D'un évènement noté par Windows à une explication : ce que c'est, d'où ça vient, si c'est grave, et quoi faire.

Rien n'est réparé ici : une solution est un texte, et parfois un bouton que seule la personne peut presser.
Ce que Vigie ne connaît pas est noté quand même, et elle le dit au lieu d'inventer une cause.
"""

import ctypes
import os
import re
import winreg
from collections import namedtuple
from datetime import timedelta
from pathlib import Path

import plantages
from incidents import (
    ARRET, BLEU, BLOCAGE, CRITIQUE, ELEVEE, EN_CAUSE, ERREUR_APPLI, LENTEUR, MAJ, MATERIEL, MINEURE, MOYENNE, PILOTE, PLANTAGE, RESEAU, SECURITE, SERVICE, WINDOWS, Constat,
)  # fmt: skip
from plantages import PILOTES, REPARER, RIEN, VERIFIER

MISES_A_JOUR = ("Voir les mises à jour", "ms-settings:windowsupdate")
PROTECTION = ("Ouvrir Sécurité Windows", "windowsdefender://threat")
RESEAUX = ("Ouvrir les réglages réseau", "ms-settings:network")
MEMOIRE = ("Voir la mémoire", "ecran:performances")
DISQUES = ("Voir les disques", "ecran:disques")
SANS_SUITE = "Rien à faire : c'est noté pour garder une trace."
AVANT = timedelta(minutes=10)  # ce qu'on regarde avant un arrêt du PC
RAPPORTS_WINDOWS = r"C:\Windows\Minidump"

# Les textes reçoivent les valeurs de l'évènement : {0}, {1}… `cle` : ce qui distingue deux problèmes du même numéro.
Regle = namedtuple("Regle", "genre composant titre description cause gravite solution bouton cle repete", defaults=[RIEN, "", None])


# ---------------------------------------------------------------- ce que Windows ne dit pas clairement


def _bruit(composant, titre, description, genre=WINDOWS, cle=""):
    """Une erreur que presque tous les PC notent, sans effet connu."""
    return Regle(genre, composant, titre, description, "Windows la note sur beaucoup de PC en bonne santé. Aucune conséquence connue.", MINEURE, SANS_SUITE, cle=cle)


def _phrase(numero):
    """La phrase de Windows pour un numéro d'erreur, ou ""."""
    texte = ctypes.FormatError(ctypes.c_long(numero & 0xFFFFFFFF).value).strip().rstrip(".")
    return "" if texte.startswith("<") else texte


def _erreur(code):
    """La phrase de Windows pour un code comme %%1053."""
    m = re.fullmatch(r"%%(\d+)", code)
    if not m:
        return code
    texte = _phrase(int(m[1]))
    return f"{texte} (code {m[1]})" if texte else f"code {m[1]}"


def nom_d_appareil(identifiant):
    """Le nom d'un appareil, comme dans le Gestionnaire de périphériques ; à défaut, son identifiant."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SYSTEM\CurrentControlSet\Enum\{identifiant}") as cle:
            for champ in ("FriendlyName", "DeviceDesc"):
                try:
                    return str(winreg.QueryValueEx(cle, champ)[0]).rpartition(";")[2] or identifiant
                except OSError:
                    pass
    except OSError:
        pass
    return identifiant


def _disque(chemin):
    """« Disque 1 », comme dans la Gestion des disques, d'après \\Device\\Harddisk1\\DR1."""
    m = re.search(r"harddisk(\d+)", chemin, re.I)
    return f"Disque {m[1]}" if m else "Disque"


# ---------------------------------------------------------------- les règles, par source et par numéro

_DEMARRAGE = Regle(
    SERVICE, "{0}", "Le service {0} ne démarre pas", "Windows a voulu lancer ce programme de fond, sans y arriver.", "Raison donnée par Windows : {1}.", MINEURE,
    "Si le programme auquel il appartient marche, rien à faire. Sinon, mets ce programme à jour ou réinstalle-le.", cle="service:{0}:démarrage", repete=MOYENNE,
)  # fmt: skip
_ARRET = Regle(
    SERVICE, "{0}", "Le service {0} s'est arrêté", "Ce programme de fond s'est arrêté sans qu'on le lui demande.", "Raison donnée par Windows : {1}.", MOYENNE,
    "Windows le relance souvent tout seul. Si ça se répète, mets à jour ou réinstalle le programme auquel il appartient.", cle="service:{0}:arrêt",
)  # fmt: skip
_LECTURE = Regle(
    MATERIEL, "{0}", "{0} : erreur de lecture", "Le disque a mal répondu à Windows.", "Un disque qui s'use, un câble mal branché, ou une clé USB retirée trop tôt.", ELEVEE,
    "Si ce n'était pas une clé USB, sauvegarde tes fichiers importants, puis laisse Windows vérifier ses disques : quelques minutes, sans rien effacer.", VERIFIER, "disque:{0}", CRITIQUE,
)  # fmt: skip
_LENT = Regle(
    MATERIEL, "Disque", "Un disque n'a pas répondu à temps", "Windows a dû relancer la liaison avec un disque : le PC a pu se figer quelques secondes.", "Un disque, son câble ou son pilote de contrôleur.", MOYENNE,
    "Regarde la santé de tes disques et mets à jour les pilotes de la carte mère. Pour un disque branché par câble, change le câble.", DISQUES, "disque:lent", ELEVEE,
)  # fmt: skip
_RANGEMENT = Regle(
    MATERIEL, "Disque", "Le rangement d'un disque est abîmé", "Windows a trouvé une erreur dans la façon dont les fichiers sont rangés.", "Souvent une coupure pendant une écriture ; parfois un disque qui s'use.", ELEVEE,
    "Sauvegarde tes fichiers importants, puis laisse Windows vérifier ses disques : quelques minutes, sans rien effacer.", VERIFIER, "disque:rangement",
)  # fmt: skip
CARTE_GRAPHIQUE = Regle(
    PILOTE, "Carte graphique", "Le pilote de la carte graphique a eu une erreur", "L'écran a pu se figer ou devenir noir un instant.", plantages._CARTE[0], MOYENNE, plantages._CARTE[1], PILOTES, "carte-graphique", ELEVEE,
)  # fmt: skip
_PORTS = Regle(
    RESEAU, "Connexion", "Trop de connexions ouvertes en même temps", "Windows n'avait plus de place pour ouvrir une nouvelle connexion : des pages ou des jeux ont pu ne plus répondre.",
    "Un programme ouvre des connexions sans les refermer.", MOYENNE, "Redémarre le PC : tout est libéré. Si ça revient, ferme tes programmes un par un pour trouver lequel, à commencer par les VPN, le partage de fichiers et les outils de test.", cle="reseau:ports",
)  # fmt: skip
_CARTE_RESEAU = Regle(
    RESEAU, "Carte réseau", "La carte réseau s'est relancée", "La connexion s'est coupée quelques secondes.", "Le pilote de la carte réseau a eu une erreur, ou la carte ne répondait plus.", MOYENNE,
    "Mets à jour le pilote de ta carte réseau. En câble, essaie aussi un autre câble.", PILOTES, "reseau:carte", ELEVEE,
)  # fmt: skip
_CORRIGEE = Regle(
    MATERIEL, "Processeur ou carte", "Une pièce a corrigé une erreur", "Une pièce du PC a fait une erreur et l'a réparée toute seule : rien n'a été perdu.", "Un réglage trop poussé, la chaleur, ou une carte mal enfoncée.", MINEURE,
    "Rien à faire si c'est rare. Si ça se répète, remets les réglages d'origine du PC et vérifie qu'il ne chauffe pas.", cle="materiel:corrigée", repete=MOYENNE,
)  # fmt: skip
_PIECE = Regle(MATERIEL, "Processeur ou carte", "Erreur d'une pièce du PC", "Une pièce a signalé une erreur qu'elle n'a pas pu corriger.", plantages._PIECE[0], CRITIQUE, plantages._PIECE[1], cle="materiel:erreur")
_RESTAURATION = Regle(
    WINDOWS, "Points de restauration", "Des points de restauration ont été perdus", "Windows a effacé d'anciennes copies de sauvegarde du disque {1}.", "Il n'avait plus assez de place pour elles, ou le disque était trop occupé.", MINEURE,
    "Rien à faire si tu ne t'en sers pas. Sinon, libère de la place sur ce disque.", DISQUES, "restauration:{1}",
)  # fmt: skip
_PUCE = Regle(
    MATERIEL, "Puce de sécurité (TPM)", "La puce de sécurité a eu une erreur", "Windows n'a pas pu se servir un moment de la puce qui protège tes clés et ton code PIN.", "Son programme interne ou celui de la carte mère (BIOS).", MOYENNE,
    "Si Windows te demande de refaire ton code PIN, ou si BitLocker te réclame sa clé, mets à jour le BIOS de la carte mère. Garde d'abord ta clé BitLocker de côté. Sinon, surveille si ça revient.", cle="tpm",
)  # fmt: skip
_CONTROLE = Regle(WINDOWS, "Démarrage du PC", "Démarrage lent de Windows", "Windows a mis plus de temps que d'habitude à démarrer ou à s'éteindre.", "Le détail technique, plus bas, nomme parfois ce qui l'a ralenti.", MINEURE, "Retire du démarrage ce qui ne sert pas tous les jours.", ("Voir le démarrage", "ecran:demarrage"), "lenteur:démarrage", MOYENNE)._replace(genre=LENTEUR)
_COPIE = _bruit("Copies de sauvegarde", "Une copie de sauvegarde n'a pas abouti", "Un programme a demandé une copie de tes fichiers pendant que Windows s'éteignait, ou sans pouvoir la finir.", cle="copie")
_DCOM = _bruit("Composants de Windows", "Un composant de Windows n'a pas répondu à temps", "Windows a voulu réveiller un de ses composants, qui ne s'est pas présenté.", cle="composant:lent")
_HEURE = _bruit("Heure du PC", "L'heure n'a pas pu être vérifiée", "Windows n'a pas joint le serveur qui donne l'heure exacte. Il réessaie tout seul.", cle="heure")
_RECHERCHE = Regle(WINDOWS, "Recherche de Windows", "La recherche de Windows a eu une erreur", "La liste des fichiers que Windows garde pour chercher vite est abîmée ou occupée.", "Souvent un arrêt brutal pendant son écriture.", MINEURE, "Si la recherche du menu Démarrer ne trouve plus rien, fais refaire cette liste dans les réglages de la recherche.", ("Ouvrir ses réglages", "ms-settings:search"), "recherche")

REGLES = {
    ("Service Control Manager", 7000): _DEMARRAGE,
    ("Service Control Manager", 7001): _DEMARRAGE._replace(cause="Il dépend du service {1}, qui n'a pas démarré : {2}."),
    ("Service Control Manager", 7009): _DEMARRAGE._replace(composant="{1}", titre="Le service {1} ne démarre pas", cause="Il n'a pas répondu dans le temps prévu.", cle="service:{1}:démarrage"),
    ("Service Control Manager", 7022): _DEMARRAGE._replace(cause="Il est resté bloqué pendant son démarrage."),
    ("Service Control Manager", 7038): _DEMARRAGE._replace(cause="Windows n'a pas pu ouvrir le compte dont il se sert : {2}."),
    ("Service Control Manager", 7041): _DEMARRAGE._replace(cause="Le compte dont il se sert n'a pas le droit de lancer un service."),
    ("Service Control Manager", 7011): _ARRET._replace(composant="{1}", titre="Le service {1} ne répond plus", description="Ce programme de fond a mis trop longtemps à répondre à Windows.", cause="Il était bloqué ou le PC était très occupé.", cle="service:{1}:arrêt", gravite=MINEURE, repete=MOYENNE),
    ("Service Control Manager", 7023): _ARRET,
    ("Service Control Manager", 7024): _ARRET,
    ("Service Control Manager", 7031): _ARRET._replace(cause="Il a planté. Windows a prévu de le relancer."),
    ("Service Control Manager", 7032): _ARRET._replace(composant="Services de Windows", titre="Un service n'a pas pu être relancé", cause="Windows a essayé de réparer un service arrêté, sans succès.", cle="service:relance"),
    ("Service Control Manager", 7034): _ARRET._replace(cause="Il a planté sans dire pourquoi."),
    ("Service Control Manager", 7043): _ARRET._replace(titre="Le service {0} s'est mal fermé", description="Il n'a pas fini à temps quand Windows s'éteignait.", cause="Il était encore occupé.", gravite=MINEURE, cle="service:{0}:fermeture"),
    ("Service Control Manager", 7026): Regle(PILOTE, "Pilotes", "Un pilote ne s'est pas chargé au démarrage", "Pilotes concernés : {0}.", "Le programme ou l'appareil auquel il appartient n'est sans doute plus là.", MINEURE, "Rien à faire si tout marche. Sinon, réinstalle le programme ou l'appareil concerné.", cle="pilote:démarrage"),
    ("Microsoft-Windows-DistributedCOM", 10016): _bruit("Composants de Windows", "Droits d'un composant de Windows", "Un composant a voulu en lancer un autre sans en avoir le droit. Microsoft dit de l'ignorer."),
    ("Microsoft-Windows-DistributedCOM", 10010): _DCOM,
    ("Microsoft-Windows-DistributedCOM", 10005): _DCOM,
    ("Microsoft-Windows-DistributedCOM", 10001): _DCOM,
    ("LsaSrv", 6155): _bruit("Protection des mots de passe", "Protection des mots de passe incomplète", "Un module de connexion de Windows n'est pas signé comme cette protection le voudrait."),
    ("LsaSrv", 6147): _bruit("Protection des mots de passe", "Credential Guard n'est pas compris dans cette édition", "Cette protection est réservée aux éditions d'entreprise de Windows."),
    ("TPM", 14): _PUCE,
    ("TPM", 15): _PUCE,
    ("Microsoft-Windows-TPM-WMI", 1801): Regle(SECURITE, "Démarrage sécurisé", "Les certificats du démarrage sécurisé sont à renouveler", "Windows a de nouveaux certificats pour vérifier son propre démarrage, et ne les a pas encore installés.", "Il attend une mise à jour de Windows ou de la carte mère.", MINEURE, "Installe les mises à jour de Windows. Si ça reste après plusieurs semaines, cherche un BIOS plus récent chez le fabricant de ta carte mère.", MISES_A_JOUR),
    ("Tcpip", 4231): _PORTS,
    ("Tcpip", 4266): _PORTS,
    ("Tcpip", 4227): _PORTS,
    ("Tcpip", 4199): Regle(RESEAU, "Connexion", "Deux appareils ont la même adresse", "Un autre appareil de chez toi se sert de l'adresse de ce PC : la connexion peut couper.", "Une adresse fixée à la main, ou une box qui s'est trompée.", MOYENNE, "Redémarre la box, puis le PC. Si une adresse a été fixée à la main, remets-la en automatique.", RESEAUX, "reseau:adresse"),
    ("Microsoft-Windows-DNS-Client", 1014): Regle(RESEAU, "Connexion", "Une adresse internet n'a pas été trouvée", "Le PC a demandé où se trouve {0}, et personne n'a répondu à temps.", "La connexion était coupée ou très chargée à ce moment, ou le PC sortait de veille.", MINEURE, "Rien à faire si c'est rare. L'écran Connexion montre si elle coupe.", ("Voir la connexion", "ecran:connexion"), "reseau:noms"),
    ("Microsoft-Windows-Dhcp-Client", 1001): Regle(RESEAU, "Connexion", "La box n'a pas donné d'adresse au PC", "Sans adresse, le PC n'a pas internet.", "La box ne répondait pas, ou le câble ou le Wi-Fi était coupé.", MOYENNE, "Redémarre la box. En câble, vérifie qu'il est bien enfoncé.", RESEAUX, "reseau:adresse-absente"),
    ("Microsoft-Windows-WLAN-AutoConfig", 4003): Regle(RESEAU, "Wi-Fi", "Le Wi-Fi était relié, mais presque sans internet", "Windows a relancé la carte Wi-Fi pour rétablir la connexion.", "Un signal faible, une box occupée ou le pilote Wi-Fi.", MINEURE, "Si ça se répète, rapproche-toi de la box ou mets à jour le pilote Wi-Fi.", PILOTES, "wifi:limité", MOYENNE),
    ("Microsoft-Windows-WLAN-AutoConfig", 8002): Regle(RESEAU, "Wi-Fi", "La connexion au Wi-Fi a échoué", "Le PC n'a pas réussi à rejoindre « {4} ».", "Raison donnée par Windows : {6}.", MINEURE, "Rien à faire si le PC s'est relié ensuite. Sinon, oublie ce réseau dans Windows, puis reconnecte-toi avec son mot de passe.", ("Ouvrir le Wi-Fi", "ms-settings:network-wifi"), "wifi:{4}", MOYENNE),
    ("Microsoft-Windows-NDIS", 10400): _CARTE_RESEAU,
    ("Microsoft-Windows-NDIS", 10317): _CARTE_RESEAU,
    ("disk", 7): _LECTURE,
    ("disk", 11): _LECTURE,
    ("disk", 51): _LECTURE,
    ("disk", 153): _LECTURE._replace(titre="{0} : lecture recommencée", description="Windows a dû s'y reprendre à deux fois pour lire ou écrire.", gravite=MOYENNE, repete=ELEVEE),
    ("disk", 154): _LECTURE,
    ("disk", 52): Regle(MATERIEL, "{0}", "{0} annonce sa panne", "Ce disque se surveille lui-même, et pense lâcher bientôt.", "Il est usé ou abîmé.", CRITIQUE, "Sauvegarde tes fichiers importants dès maintenant, puis remplace-le.", DISQUES, "disque:{0}:usé"),
    ("disk", 157): Regle(MATERIEL, "{0}", "{0} a été retiré d'un coup", "Un disque ou une clé USB a disparu sans être éjecté.", "Il a été débranché, ou son câble a bougé.", MINEURE, "Éjecte une clé avant de la retirer. Si personne n'y a touché, vérifie son câble.", RIEN, "disque:retiré", MOYENNE),
    ("Ntfs", 55): _RANGEMENT,
    ("Microsoft-Windows-Ntfs", 55): _RANGEMENT,
    ("Microsoft-Windows-Ntfs", 98): _RANGEMENT,
    ("Microsoft-Windows-Ntfs", 137): _RANGEMENT,
    ("Microsoft-Windows-Ntfs", 140): _RANGEMENT,
    ("Volsnap", 25): _RESTAURATION,
    ("Volsnap", 36): _RESTAURATION,
    ("volmgr", 46): _bruit("Rapport de plantage", "Aucun rapport ne pourra être gardé en cas d'écran bleu", "Windows n'a pas pu préparer la place de ce rapport au démarrage."),
    ("volmgr", 161): _bruit("Rapport de plantage", "Le rapport d'un plantage n'a pas pu être écrit", "Le PC s'est arrêté avant la fin : Vigie en sait moins sur ce plantage-là."),
    ("volmgr", 162): _bruit("Rapport de plantage", "Windows a gardé le rapport d'un plantage", "Il accompagne la fiche de l'écran bleu."),
    ("Microsoft-Windows-Kernel-Processor-Power", 37): Regle(LENTEUR, "Processeur", "Le processeur a été ralenti", "Il tourne moins vite que prévu, sur ordre de la carte mère.", "La chaleur, une alimentation trop juste, ou un mode économie.", MOYENNE, "Vérifie que l'air circule et que les ventilateurs tournent. Sur un portable, branche le chargeur d'origine.", ("Voir les performances", "ecran:performances"), "processeur:ralenti", ELEVEE),
    ("Microsoft-Windows-Kernel-PnP", 219): Regle(PILOTE, "{1}", "Un pilote ne s'est pas chargé", "Appareil : {1}.", "Le pilote {4} n'a pas démarré à temps, souvent au démarrage du PC.", MINEURE, "Si l'appareil marche, rien à faire. Sinon, débranche-le et rebranche-le, puis mets son pilote à jour.", PILOTES, "pilote:chargement:{1}"),
    ("Microsoft-Windows-Kernel-PnP", 225): Regle(PILOTE, "Appareils", "Un programme empêchait de retirer un appareil", "Programme : {2}. Appareil : {4}.", "Il s'en servait encore.", MINEURE, "Ferme ce programme avant de débrancher l'appareil.", cle="appareil:retenu"),
    ("Microsoft-Windows-Kernel-PnP", 411): Regle(PILOTE, "{0}", "Un appareil n'a pas démarré : {0}", "Windows a voulu le mettre en route, sans y arriver.", "Son pilote ({1}) a renvoyé une erreur ({7}).", MINEURE, "Si l'appareil marche, rien à faire. Sinon, mets son pilote à jour.", PILOTES, "appareil:{0}:démarrage", MOYENNE),
    ("Microsoft-Windows-DriverFrameworks-UserMode", 10110): Regle(PILOTE, "Appareils", "Le pilote d'un appareil a planté", "Un appareil USB ou Bluetooth a pu cesser de répondre.", "Une erreur dans son pilote.", MOYENNE, "Débranche-le et rebranche-le. Si ça se répète, mets son pilote à jour.", PILOTES, "pilote:planté", ELEVEE),
    ("Microsoft-Windows-DriverFrameworks-UserMode", 10111): Regle(PILOTE, "Appareils", "Le pilote d'un appareil a planté", "Un appareil USB ou Bluetooth a pu cesser de répondre.", "Une erreur dans son pilote.", MOYENNE, "Débranche-le et rebranche-le. Si ça se répète, mets son pilote à jour.", PILOTES, "pilote:planté", ELEVEE),
    ("Microsoft-Windows-WHEA-Logger", 17): _CORRIGEE,
    ("Microsoft-Windows-WHEA-Logger", 19): _CORRIGEE,
    ("Microsoft-Windows-WHEA-Logger", 47): _CORRIGEE._replace(composant="Mémoire", titre="La mémoire a corrigé une erreur", cle="materiel:mémoire-corrigée"),
    ("Microsoft-Windows-WHEA-Logger", 46): _PIECE._replace(composant="Mémoire", titre="Erreur d'une barrette de mémoire", solution=plantages._MEMOIRE[1], bouton=plantages._MEMOIRE[2], cle="materiel:mémoire"),
    ("Microsoft-Windows-MemoryDiagnostics-Results", 1102): _PIECE._replace(composant="Mémoire", titre="Le test de la mémoire a trouvé des erreurs", cause="Une barrette est défectueuse ou mal enfoncée.", solution="Éteins le PC, retire les barrettes, puis refais le test avec une seule à la fois pour trouver la mauvaise. Elle est souvent garantie à vie.", cle="materiel:mémoire"),
    ("Microsoft-Windows-Time-Service", 134): _HEURE,
    ("Microsoft-Windows-Time-Service", 36): _HEURE,
    ("Microsoft-Windows-Time-Service", 47): _HEURE,
    ("Microsoft-Windows-Bits-Client", 16392): _bruit("Téléchargements de Windows", "Les téléchargements de Windows n'ont pas démarré", "Ce service sert surtout aux mises à jour. Il repart au prochain besoin.", SERVICE),
    ("Microsoft-Windows-System-Restore", 8303): _bruit("Points de restauration", "Un point de restauration n'a pas pu être mesuré", "Windows n'a pas su dire ce qu'il contient."),
    ("Microsoft-Windows-Search", 3602): _RECHERCHE,
    ("Microsoft-Windows-Search", 7042): _RECHERCHE,
    ("Microsoft-Windows-Search", 7040): _RECHERCHE,
    ("Microsoft-Windows-RestartManager", 10010): _bruit("Installations", "Un programme ouvert n'a pas pu être relancé après une installation", "Une mise à jour a voulu le fermer puis le rouvrir : {3}.", ERREUR_APPLI),
    (".NET Runtime", 1000): _bruit("Applications .NET", "Une application a laissé un message", "Son texte est dans le détail technique.", ERREUR_APPLI),
    ("Dwminit", 0): Regle(WINDOWS, "Affichage de Windows", "L'affichage de Windows a redémarré", "L'écran a pu devenir noir un instant.", "Le plus souvent, plus assez de mémoire libre, ou une erreur du pilote de la carte graphique ({2}). Code {0}.", MOYENNE, plantages._CARTE[1], PILOTES, "affichage", ELEVEE),
    ("VSS", 13): _COPIE,
    ("VSS", 8193): _COPIE,
    ("VSS", 8194): _COPIE,
    ("Schannel", 36887): _bruit("Connexions protégées", "Une connexion protégée a été refusée", "Un site ou un serveur n'a pas accepté la façon dont le PC voulait la chiffrer.", RESEAU),
    ("Schannel", 36874): _bruit("Connexions protégées", "Une connexion protégée a été refusée", "Un site ou un serveur n'a pas accepté la façon dont le PC voulait la chiffrer.", RESEAU),
    ("Microsoft-Windows-User Profiles Service", 1511): Regle(WINDOWS, "Ton compte", "Windows a ouvert un compte provisoire", "Ton bureau et tes réglages ont pu sembler vides.", "Windows n'a pas pu lire ton profil.", ELEVEE, "Redémarre le PC. Ne range rien d'important sur ce bureau provisoire : il est effacé à la fermeture.", cle="profil"),
    ("Microsoft-Windows-User Profiles Service", 1515): Regle(WINDOWS, "Ton compte", "Windows a mis de côté un compte abîmé", "Il en a fait une copie avant d'en ouvrir un neuf.", "Windows n'a pas pu lire ton profil.", ELEVEE, "Redémarre le PC. Tes fichiers sont encore dans le dossier Utilisateurs.", cle="profil"),
    ("Microsoft-Windows-Windows Defender", 1002): _bruit("Antivirus de Windows", "Une analyse de l'antivirus a été arrêtée avant la fin", "Le PC a été éteint, ou l'analyse a été reportée. La protection en direct, elle, reste active.", SECURITE),
    ("Microsoft-Windows-Windows Defender", 1005): Regle(SECURITE, "Antivirus de Windows", "Une analyse de l'antivirus a échoué", "Elle s'est arrêtée sur une erreur.", "Le détail technique donne son code.", MOYENNE, "Relance une analyse depuis Sécurité Windows.", PROTECTION, "antivirus:analyse"),
    ("Microsoft-Windows-Windows Defender", 1116): Regle(SECURITE, "{7}", "L'antivirus a trouvé une menace : {7}", "Fichier : {21}.", "Vigie ne juge pas le fichier : c'est l'antivirus de Windows qui l'a reconnu.", ELEVEE, "Ouvre Sécurité Windows et vérifie que la menace est bien en quarantaine ou supprimée.", PROTECTION, "menace:{7}"),
    ("Microsoft-Windows-Windows Defender", 1118): Regle(SECURITE, "{7}", "L'antivirus n'a pas pu retirer une menace", "Menace : {7}. Fichier : {21}.", "Le fichier était sans doute ouvert.", CRITIQUE, "Ouvre Sécurité Windows, lance une analyse complète, puis redémarre.", PROTECTION, "menace:{7}"),
    ("Microsoft-Windows-Windows Defender", 1119): Regle(SECURITE, "{7}", "L'antivirus n'a pas pu retirer une menace", "Menace : {7}. Fichier : {21}.", "Le fichier était sans doute ouvert.", CRITIQUE, "Ouvre Sécurité Windows, lance une analyse complète, puis redémarre.", PROTECTION, "menace:{7}"),
    ("Microsoft-Windows-Windows Defender", 2001): Regle(SECURITE, "Antivirus de Windows", "L'antivirus n'a pas pu se mettre à jour", "Il garde sa liste précédente de menaces.", "Le plus souvent, pas de connexion à ce moment-là. Windows réessaie tout seul.", MINEURE, "Si ça dure plusieurs jours, cherche les mises à jour à la main.", MISES_A_JOUR, "antivirus:maj", MOYENNE),
    ("Microsoft-Windows-Windows Defender", 3002): Regle(SECURITE, "Antivirus de Windows", "La protection en direct de l'antivirus s'est arrêtée", "Les fichiers que tu ouvres ne sont plus vérifiés.", "Une erreur de l'antivirus de Windows.", ELEVEE, "Redémarre le PC, puis vérifie dans Sécurité Windows que la protection est active.", PROTECTION, "antivirus:direct"),
}
_CARTES_GRAPHIQUES = ("nvlddmkm", "Display", "amdkmdag", "amdwddmg", "amduw23g", "igfxn", "igfx", "dxgkrnl")
_CONTROLEURS = ("stornvme", "storahci", "iaStorAC", "iaStorAVC", "iaStorVD", "nvme", "secnvme")

# Codes d'échec des mises à jour : ce que Windows ne traduit pas.
_MAJ_CODES = {
    "0xc1900208": ("Un programme installé n'est pas compatible avec cette version.", "Mets à jour ou désinstalle l'antivirus, le VPN ou l'outil ancien qui la bloque, puis relance la mise à jour."),
    "0x80073d02": ("L'application était ouverte.", "Rien à faire : elle se mettra à jour une fois fermée."),
    "0x80070643": ("L'installateur de la mise à jour a échoué.", "Redémarre, puis relance la mise à jour. Si ça revient, fais réparer Windows."),
    "0x800f0922": ("La place réservée au démarrage est trop petite, ou un VPN bloquait.", "Coupe le VPN, puis relance la mise à jour."),
    "0x80070070": ("Il n'y a plus assez de place sur le disque.", "Libère de la place, puis relance la mise à jour."),
    "0x8024402c": ("Le PC n'avait pas internet.", "Relance la mise à jour une fois connecté."),
    "0x80240034": ("Le téléchargement ne s'est pas fini.", "Relance la mise à jour."),
}


# ---------------------------------------------------------------- mettre un évènement en fiche


def _tel_quel(regle):
    """Ses textes sont déjà prêts : une accolade venue de Windows n'y est pas une valeur à remplacer."""
    return regle._replace(**{x: getattr(regle, x).replace("{", "{{").replace("}", "}}") for x in ("composant", "titre", "description", "cause", "cle")})


def _coupe(texte, longueur):
    texte = " ".join(texte.split())
    return texte if len(texte) <= longueur else texte[: longueur - 1].rstrip() + "…"


def technique(e):
    """L'évènement tel que Windows l'a noté, pour qui voudra creuser."""
    niveau = {1: "critique", 2: "erreur", 3: "avertissement"}.get(e.niveau, "information")
    lignes = [f"{e.quand:%d/%m/%Y %H:%M:%S}  ·  journal {e.journal}  ·  {e.source}  ·  n° {e.id}  ·  {niveau}  ·  enregistrement {e.numero}"]
    if e.texte:
        lignes.append(e.texte)
    valeurs = [x for x in e.donnees if x]
    if valeurs and (not e.texte or any(x not in e.texte for x in valeurs)):
        lignes.append("Valeurs : " + " | ".join(valeurs))
    return "\n".join(lignes)


def _valeurs(e):
    """Les valeurs de l'évènement, prêtes à entrer dans une phrase."""
    valeurs = [_erreur(x) for x in e.donnees]
    if e.source == "Service Control Manager":  # « NomDuService_8136d » : la fin change à chaque séance
        valeurs = [re.sub(r"_[0-9a-f]{4,8}$", "", x).removeprefix("Service ") for x in valeurs]
    elif e.source == "disk" and valeurs:
        valeurs[0] = _disque(valeurs[0])
    elif e.source == "Microsoft-Windows-Kernel-PnP":
        valeurs = [nom_d_appareil(x) if x.count("\\") == 2 and e.id != 225 else x for x in valeurs]
        if e.id == 225 and len(valeurs) > 4:
            valeurs[2], valeurs[4] = valeurs[2].rpartition("\\")[2], nom_d_appareil(valeurs[4])
    return [x.strip().rstrip(".") for x in valeurs] + ["inconnu"] * (24 - len(valeurs))


def _source(nom):
    return nom.removeprefix("Microsoft-Windows-").replace("-", " ")


def _inconnu(e):
    """Vigie ne connaît pas cette erreur : elle la garde, et le dit."""
    source = _source(e.source)
    phrase = _coupe(e.texte.split("\n\n")[0] or " ".join(x for x in e.donnees if x), 300)
    sorte = {1: "erreur critique", 2: "erreur"}.get(e.niveau, "avertissement")
    de_windows = e.source.startswith("Microsoft-Windows-") or e.journal != "Application"
    return Regle(
        WINDOWS if de_windows else ERREUR_APPLI, source, f"{_coupe(source, 40)} : {sorte} n° {e.id}", phrase or "Windows n'a gardé aucun texte.",
        "Windows ne dit pas d'où ça vient, et Vigie ne connaît pas cette erreur.", ELEVEE if e.niveau == 1 else MINEURE,
        "Rien à faire si tout marche. Si tu remarques un souci au même moment, copie cette fiche et montre-la à quelqu'un qui s'y connaît.",
    )  # fmt: skip


def _mise_a_jour(e):
    code, nom = e.donnees[0].lower(), re.sub(r"^9[A-Z0-9]{11}-", "", e.donnees[1])
    explication, conseil = _MAJ_CODES.get(code, ("", ""))
    if not explication:
        texte = _phrase(int(code, 16)) if re.fullmatch(r"0x[0-9a-f]{8}", code) else ""
        explication = f"Raison donnée par Windows : {texte}." if texte else "Windows n'explique pas ce code."
        conseil = "Windows réessaie tout seul. Si ça dure, redémarre puis relance la mise à jour à la main."
    appli = nom != e.donnees[1]
    cle = re.sub(r"\d[\d.]*", "#", nom)
    return Regle(MAJ, nom, f"Mise à jour ratée : {_coupe(nom, 60)}", f"Windows n'a pas pu l'installer (code {e.donnees[0]}).", explication, MINEURE, conseil, MISES_A_JOUR, f"maj:{cle}", MINEURE if appli else MOYENNE)


def _memoire_pleine(e):
    gros = re.findall(r"([^\s:,;\\/]+\.exe|vmmem\w*) \(\d+\)", e.texte)
    noms = ", ".join(dict.fromkeys(gros)) or "Windows ne dit pas lesquels"
    return Regle(LENTEUR, "Mémoire", "Le PC n'avait plus de mémoire libre", f"Des programmes ont pu ralentir, se figer ou se fermer. Les plus gros : {noms}.", "Trop de programmes ouverts à la fois, ou un seul qui garde de plus en plus de mémoire.", ELEVEE, "Ferme ce dont tu ne te sers pas, à commencer par les plus gros. Si c'est toujours le même programme, mets-le à jour.", MEMOIRE, "memoire:pleine")


def _retarde(e):
    exe = e.donnees[0].rpartition("\\")[2]
    nom = plantages._nom(exe, e.donnees[0])
    return _bruit(nom, f"{nom} retardait l'arrêt du PC", "Il n'avait pas fini quand Windows s'est éteint.")._replace(cle=f"arret-lent:{exe.lower()}", cause="Il était encore occupé.", genre=LENTEUR)


def _message(e):
    """Un programme qui écrit lui-même dans le journal, sans phrase de Windows."""
    if e.source == "Application" and e.donnees:
        return _inconnu(e)._replace(composant=e.donnees[0], titre=f"{_coupe(e.donnees[0], 40)} a noté une erreur", genre=ERREUR_APPLI, cle=f"message:{e.donnees[0]}", description=_coupe(" ".join(e.donnees[1:]), 300) or "Sans détail.")
    return None


def _regle(e):
    """La règle de cet évènement."""
    if e.source in _CARTES_GRAPHIQUES:
        return CARTE_GRAPHIQUE
    if e.source in _CONTROLEURS:
        return _LENT
    if e.source == "Microsoft-Windows-WHEA-Logger" and ("Microsoft-Windows-WHEA-Logger", e.id) not in REGLES:
        return _PIECE if e.niveau in (1, 2) else _CORRIGEE
    if e.source == "Microsoft-Windows-WindowsUpdateClient" and e.id == 20 and len(e.donnees) > 1:
        return _tel_quel(_mise_a_jour(e))
    if e.source == "Microsoft-Windows-Resource-Exhaustion-Detector" and e.id == 2004:
        return _tel_quel(_memoire_pleine(e))
    if e.source == "winsrvext" and e.donnees and "\\" in e.donnees[0]:
        return _tel_quel(_retarde(e))
    if e.source == "Microsoft-Windows-Diagnostics-Performance":
        return _CONTROLE
    return REGLES.get((e.source, e.id)) or _tel_quel(_message(e) or _inconnu(e))


def _remplir(regle, e):
    valeurs = _valeurs(e)
    champs = {x: getattr(regle, x).format(*valeurs) for x in ("composant", "titre", "description", "cause")}
    cle = regle.cle.format(*valeurs).lower() or f"{e.source}:{e.id}"
    bouton, lien = regle.bouton
    return Constat(cle, regle.genre, champs["composant"], champs["titre"], champs["description"], champs["cause"], regle.gravite, regle.solution, bouton, lien, e.quand, technique(e), repete=regle.repete)


# ---------------------------------------------------------------- programmes plantés ou figés


def _appli(e, nom, exe, code="", module="", windows=False, fige=False, marque="", rapports="", ajout=False, quand=None):
    if fige:
        cause = "Il ne répondait plus : il attendait quelque chose qui n'est jamais venu, ou il était débordé."
        conseil, bouton = ("Si ça revient, fais réparer Windows.", REPARER) if windows else ("Si ça revient, mets-le à jour ou réinstalle-le.", RIEN)
        return Constat(f"figé:{exe}", BLOCAGE, nom, f"{nom} s'est figé", "Il ne répondait plus et a dû être fermé.", cause, MINEURE, conseil, *bouton, quand or e.quand, technique(e), rapports, marque, MOYENNE, ajout)
    cause, conseil, bouton = plantages.expliquer_appli(exe, code, module, windows)
    detail = "".join((f" L'erreur vient de {module}." if module and module != exe else "", f" Code {code}." if code else ""))
    return Constat(f"plantage:{exe}", PLANTAGE, nom, f"{nom} a planté", "Il s'est fermé tout seul, sur une erreur.", cause + detail, MOYENNE, conseil, *bouton, quand or e.quand, technique(e), rapports, marque, ELEVEE, ajout, False, False)


def _joints(textes):
    """Les fichiers de rapport que Windows a gardés."""
    trouves = re.findall(r"(?:\\\\\?\\)?([A-Z]:\\[^\n|]+)", "\n".join(textes))
    return "\n".join(dict.fromkeys(x.strip() for x in trouves))


def _rapport(e):
    """Un rapport d'erreur de Windows (WER) : il complète souvent un plantage déjà noté."""
    p = e.donnees + [""] * 24
    sorte, marque, joints = p[2], p[19], _joints(p[15:17])
    exe = re.sub(r"(\.exe)\.old[.\d]*$", r"\1", p[5], flags=re.I)  # mis de côté pendant sa mise à jour
    if sorte in ("APPCRASH", "BEX", "BEX64", "InPageError"):
        return _appli(e, plantages._nom(exe, ""), exe.lower(), p[12 if sorte.startswith("BEX") else 11].lower(), p[8].lower(), marque=marque, rapports=joints, ajout=True)
    if sorte == "MoAppCrash":
        nom = p[6].rpartition(".")[2] or p[5]
        return _appli(e, nom, p[6].lower() or p[5].lower(), p[12].lower(), p[9].lower(), marque=marque, rapports=joints, ajout=True)
    if sorte.startswith(("AppHang", "MoAppHang")):
        return _appli(e, plantages._nom(exe, ""), exe.lower(), fige=True, marque=marque, rapports=joints, ajout=True)
    if sorte == "LiveKernelEvent":
        fichier, jour = plantages._date_du_fichier("\t".join(p))
        regle = CARTE_GRAPHIQUE if p[5].lower() in ("117", "141", "1a8", "1b8") else Regle(MATERIEL, "Pièce ou pilote", f"Un appareil a dû être relancé (code {p[5]})", "Windows a noté une erreur sérieuse, sans avoir besoin de s'arrêter.", "Un pilote ou une pièce ne répondait plus : souvent l'USB, le réseau ou la carte graphique.", MOYENNE, "Si ça se répète, mets tes pilotes à jour et débranche le dernier appareil ajouté.", PILOTES, f"noyau:{p[5]}", ELEVEE)
        return _remplir(regle, e)._replace(quand=jour or e.quand, marque=fichier or marque, rapports=joints)
    if sorte.startswith("RADAR_PRE_LEAK"):
        nom = plantages._nom(exe, "")
        regle = Regle(LENTEUR, nom, f"{nom} a pris beaucoup de mémoire", "Windows soupçonne une fuite : sa mémoire montait sans redescendre.", "Beaucoup d'onglets ou de fichiers ouverts, ou un défaut du programme.", MINEURE, "Ferme-le et relance-le de temps en temps. S'il reste gros, mets-le à jour.", MEMOIRE, f"memoire:{exe.lower()}")
    elif sorte.startswith("StoreAgent"):
        regle = Regle(MAJ, "Microsoft Store", "Le Store n'a pas pu mettre à jour une application", f"Code {p[6]}.", _MAJ_CODES.get(f"0x{p[6].lower()}", ("Le Store ne dit pas pourquoi. Il réessaie tout seul.",))[0], MINEURE, "Si une application ne se met plus à jour, ouvre le Store et relance la recherche.", ("Ouvrir le Store", "ms-windows-store://downloadsandupdates"), "maj:store")
    elif sorte.startswith("WaasMedic"):
        regle = _bruit("Windows Update", "L'entretien des mises à jour n'a pas abouti", "Windows a voulu réparer son système de mises à jour, sans y arriver cette fois.", MAJ)
    else:
        nom = plantages._nom(exe, "") if exe.lower().endswith(".exe") else _source(sorte)
        regle = Regle(ERREUR_APPLI if exe.lower().endswith(".exe") else WINDOWS, nom, f"{nom} : rapport d'erreur", f"Windows a gardé un rapport de type « {_coupe(sorte, 40)} ».", "Le rapport ne donne pas de cause claire.", MINEURE, "Rien à faire si le programme marche. Sinon, mets-le à jour.", cle=f"rapport:{sorte}:{exe}")
    return _remplir(_tel_quel(regle), e)._replace(marque=marque, rapports=joints)


def _vidages(exe, quand):
    """Le fichier que Windows garde parfois d'un programme planté, avec sa mémoire."""
    try:
        dossier = Path(os.environ["LOCALAPPDATA"]) / "CrashDumps"
        return "\n".join(str(x) for x in dossier.glob(f"{exe}.*.dmp") if abs(x.stat().st_mtime - quand.timestamp()) < 600)
    except (OSError, KeyError, ValueError):
        return ""


def _evenement(e):
    p = e.donnees + [""] * 24
    if e.source == "Application Error" and e.id == 1000:
        rapports = "\n".join(x for x in (_vidages(p[0], e.quand),) if x)
        return _appli(e, plantages._nom(p[0], p[10]), p[0].lower(), p[6].lower().removeprefix("0x"), p[3].lower(), plantages._de_windows(p[10]), marque=p[12], rapports=rapports)
    if e.source == "Application Hang" and e.id == 1002:
        return _appli(e, plantages._nom(p[0], p[5]), p[0].lower(), windows=plantages._de_windows(p[5]), fige=True, marque=p[6])
    if e.source == ".NET Runtime" and e.id in (1023, 1026):
        m = re.search(r"([^\s\\/:]+\.exe)", e.texte or p[0], re.I)
        if m:
            return _appli(e, plantages._nom(m[1], ""), m[1].lower(), ajout=True)
    if e.source == "Windows Error Reporting" and e.id == 1001:
        return _rapport(e)
    return _remplir(_regle(e), e)


def _prudent(e):
    """Une forme inattendue ne fait pas perdre l'erreur : elle est notée telle quelle."""
    try:
        return _evenement(e)
    except (ValueError, IndexError, TypeError, OSError):
        return _remplir(_tel_quel(_inconnu(e)), e)


def _relier(constats):
    """Un programme qui plante pendant que la carte graphique, la mémoire ou un disque est en erreur : c'est sans doute lié."""
    causes = [c for c in constats if c.cle in ("carte-graphique", "memoire:pleine", "disque:lent") or c.genre == MATERIEL and c.gravite <= ELEVEE]
    for i, c in enumerate(constats):
        if c.genre in (PLANTAGE, BLOCAGE) and not c.ajout:
            proche = next((x for x in causes if abs(x.quand - c.quand) <= timedelta(minutes=2)), None)
            if proche:
                constats[i] = c._replace(cause=f"{c.cause} Au même moment : {proche.titre[0].lower()}{proche.titre[1:]}. C'est sans doute lié.")
    return constats


# ---------------------------------------------------------------- le PC s'est arrêté tout seul


def d_un_arret(e):
    """Cet évènement raconte-t-il un arrêt brutal du PC ?"""
    p = e.donnees + [""] * 3
    return (e.source, e.id) in (("Microsoft-Windows-Kernel-Power", 41), ("EventLog", 6008), ("Microsoft-Windows-WER-SystemErrorReporting", 1001)) or (
        e.source == "Windows Error Reporting" and p[2] == "BlueScreen"
    )


# Ce qui, noté juste avant l'arrêt, en est sans doute la cause : du plus parlant au moins parlant.
_PISTES = (
    (("Erreur d'une pièce", "Erreur d'une barrette"), "Juste avant, une pièce du PC était en erreur : c'est la piste la plus sérieuse.", RIEN),
    (("carte graphique",), "Juste avant, le pilote de la carte graphique était en erreur : c'est la piste la plus sérieuse.", PILOTES),
    (("disque", "Disque"), "Juste avant, un disque répondait mal : c'est la piste la plus sérieuse.", DISQUES),
    (("plus de mémoire libre",), "Juste avant, le PC n'avait plus de mémoire libre : c'est la piste la plus sérieuse.", MEMOIRE),
)
CHAUD = 95  # °C du processeur ou de la carte graphique


def _groupes(evenements):
    """Les lignes d'un même arrêt, réunies : une panne en écrit jusqu'à cinq au redémarrage."""
    groupes = []
    for e in sorted(evenements, key=lambda e: e.quand):
        deja = groupes and e.source != "Windows Error Reporting" and any((x.source, x.id) == (e.source, e.id) for x in groupes[-1])
        if groupes and not deja and e.quand - groupes[-1][-1].quand <= AVANT:
            groupes[-1].append(e)
        else:
            groupes.append([e])
    return groupes


def reconstituer(groupe, autres=(), releves=(), pilotes=None):
    """L'arrêt du PC, d'après tout ce qui en reste.

    `autres` : [(quand, titre)] de ce qui a été noté autour ; `releves` : ce que Vigie mesurait encore juste avant
    [(quand, phrase, température, part de la mémoire)] ; `pilotes` : {fichier d'écran bleu: pilote}, avec l'accès complet."""
    note = min((e.quand for e in groupe), default=None)
    vie = next((x for x in (plantages._heure_d_arret(e.binaire[:32]) for e in groupe if e.source == "EventLog") if x and x <= note), None)
    code, bouton, veille, fichier, jour = "", False, False, "", None
    for e in groupe:
        p = e.donnees + [""] * 24
        if e.source == "Microsoft-Windows-Kernel-Power":
            code = code or (f"{int(p[0]):x}" if p[0].isdigit() and p[0] != "0" else "")
            bouton = p[15].lower() == "true" or p[6] not in ("", "0")
            veille = p[5] not in ("", "0", "false")
        elif e.source != "EventLog":
            brut = p[0].split(" ")[0] if e.source.startswith("Microsoft") else p[5]
            code = brut.lower().removeprefix("0x").lstrip("0") or code
            fichier, jour = plantages._date_du_fichier("\t".join(p))
    seul_rapport = all(e.source == "Windows Error Reporting" for e in groupe)
    # Windows signale parfois un écran bleu des mois après : la date du fichier fait foi.
    quand = jour if seul_rapport and jour and jour.date() != note.date() else vie or note
    pilote = (pilotes or {}).get(fichier.lower(), "")

    piste, suite = "", None
    avant = [(q, titre) for q, titre in autres if quand - AVANT <= q <= quand + timedelta(minutes=1)]
    for mots, phrase, lien in _PISTES:
        if any(mot in titre for _, titre in avant for mot in mots):
            piste, suite = phrase, lien
            break
    releves = [x for x in releves if quand - AVANT <= x[0] <= quand + timedelta(minutes=1)]
    if not piste and releves and (releves[-1][2] or 0) >= CHAUD:
        piste = f"Juste avant, le PC était à {releves[-1][2]:.0f} °C : la surchauffe est la piste la plus sérieuse. Vérifie les ventilateurs et la poussière."

    if code:
        texte = next((x[1:] for x in plantages._BLEUS if code in x[0].split()), plantages._BLEU_INCONNU)
        cause, solution, lien = f"{texte[0]} Code {code.upper()}.", texte[1], texte[2]
        if pilote:
            cause = f"{EN_CAUSE}{pilote}. {cause}"
        cle, genre, composant, titre = f"bleu:{code}", BLEU, pilote or "Windows", f"Écran bleu ({code.upper()})"
        description, gravite, repete = "Windows s'est arrêté d'un coup et le PC a redémarré. Ce qui n'était pas enregistré est perdu.", CRITIQUE, CRITIQUE
    elif bouton:
        cle, genre, composant, titre = "arret:bouton", BLOCAGE, "PC", "PC figé, éteint avec le bouton"
        description, gravite, repete = "Il a fallu garder le bouton enfoncé : Windows n'a pas pu s'arrêter normalement.", ELEVEE, CRITIQUE
        cause, solution, lien = "Le PC était sans doute figé. Un pilote, la carte graphique ou un disque en est le plus souvent la cause.", "S'il se fige souvent, commence par mettre tes pilotes à jour.", PILOTES
    else:
        cle, genre, composant, titre = "arret:coupure", ARRET, "PC", "PC coupé d'un coup"
        description, gravite, repete = "Le PC s'est éteint sans prévenir, et Windows n'a eu le temps de noter aucune erreur.", ELEVEE, CRITIQUE
        cause = "Courant coupé, alimentation trop faible, surchauffe, ou PC figé puis éteint."
        solution, lien = "Coupure de courant ou prise débranchée : rien à faire. Si ça se répète, regarde si le PC chauffe, puis fais vérifier son alimentation.", RIEN
    if veille and not code:
        cause = f"C'est arrivé pendant que le PC s'endormait ou se réveillait. {cause}"
    if piste:
        cause, lien = f"{piste} {cause}", suite if suite is not None else lien

    lignes = [(quand, "Dernier signe de vie de Windows." if vie else "Arrêt du PC, d'après son rapport." if quand == jour else "Heure du redémarrage : celle de la panne n'est pas connue.")]
    lignes += [(q, f"Vigie mesurait : {phrase}") for q, phrase, *_ in releves[-3:]] + avant[-15:]
    if vie:
        lignes.append((note, "Windows redémarre et remarque l'arrêt brutal."))
    recit = "RECONSTITUTION\n" + "\n".join(f"{q:%d/%m/%Y %H:%M:%S}  {x}" for q, x in sorted(lignes, key=lambda x: x[0]))
    if not releves:
        recit += "\nVigie n'a gardé aucune mesure des dernières minutes : elle ne tournait pas, ou le PC s'est figé avant."
    joints = _joints([x for e in groupe for x in e.donnees if ":\\" in x])
    if code and not joints:
        joints = f"Aucun rapport nommé par Windows. S'il existe, il est dans {RAPPORTS_WINDOWS}."
    texte = recit + "\n\nCE QUE WINDOWS A NOTÉ\n" + "\n\n".join(technique(e) for e in groupe)
    return Constat(cle, genre, composant, titre, description, cause, gravite, solution, *lien, quand, texte, joints, fichier.lower(), repete, seul_rapport)


def piste_memoire(fiches):
    """Des programmes sans rapport qui plantent pareil, en 30 jours : la cause est peut-être commune. Un Constat, ou None."""
    touchees = [f for f in fiches if f.genre == PLANTAGE and f.recents and re.search(rf"Code ({'|'.join(plantages._MEMOIRE_ABIMEE)})\b", f.cause)]
    noms = list(dict.fromkeys(f.composant for f in touchees))
    if len(noms) < 3:
        return None
    quand = max(f.derniere for f in touchees)
    dits = ", ".join(noms[:5]) + (f" et {len(noms) - 5} autre{'s' * (len(noms) > 6)}" if len(noms) > 5 else "")
    # La date en marque : relue sans rien de neuf, cette piste ne compte pas une fois de plus.
    return Constat("memoire:piste", MATERIEL, "Mémoire", "Piste : la mémoire du PC", f"En 30 jours, {len(noms)} programmes sans rapport ont planté sur une erreur de mémoire : {dits}.", "Peut-être une cause commune : une barrette défectueuse, ou un réglage trop poussé. C'est une piste, pas une certitude.", ELEVEE, plantages._MEMOIRE[1], *plantages._MEMOIRE[2], quand, f"Programmes concernés : {', '.join(noms)}.", "", quand.isoformat())


# ---------------------------------------------------------------- tout ensemble


def examiner(evenements, autour=None, releves=(), pilotes=None):
    """Un Constat par évènement, et un seul par arrêt du PC. `autour(debut, fin)` : ce qui était déjà dans le registre."""
    arrets, autres = [], []
    for e in evenements:
        (arrets if d_un_arret(e) else autres).append(e)
    constats = _relier(sorted((_prudent(e) for e in autres), key=lambda c: c.quand))
    for groupe in _groupes(arrets):
        debut, fin = groupe[0].quand - timedelta(days=3), groupe[-1].quand
        proches = [(c.quand, c.titre) for c in constats if debut <= c.quand <= fin]
        if autour:
            vie = next((x for x in (plantages._heure_d_arret(e.binaire[:32]) for e in groupe if e.source == "EventLog") if x), groupe[0].quand)
            proches += [(quand, titre) for quand, _, titre in autour(vie - AVANT, vie + timedelta(minutes=1))]
        constats.append(reconstituer(groupe, list(dict.fromkeys(proches)), releves, pilotes))
    return constats
