"""Passe le PC en revue : tout ce qui peut lui faire perdre des images par seconde et que Windows laisse lire.

Chaque point vérifié finit soit dans « à corriger », avec son gain, soit dans « déjà au maximum ».
Ce que Vigie sait corriger elle-même est dans corrections.py, navigateurs.py et optimiser_jeux.py.
"""

import ctypes
import os
import re
from collections import namedtuple
from datetime import datetime
from urllib.parse import quote

import corrections
import espace
import lancements
import materiel
import navigateurs
import optimiser_jeux
import oublis
import reglages_jeux
import sante
from jeu import A_VOIR, NEUTRE, Ligne, ecrans, en_go, programmes_lourds, programmes_ouverts, reglages, reglages_du_pc
from moteur import en_meme_temps, etat_memoire
from photo import carte, nvidia, registre
from pilotes import DEBUT, SITES, executer, page_du_pc
from services import jeux_connus

GROS, MOYEN, PETIT = range(3)
THEMES = ("Matériel", "Carte graphique", "Windows et programmes", "Disques")
Point = namedtuple("Point", "gain ligne cles tout", defaults=[(), False])  # `cles` : ses corrections ; `tout` : « Tout corriger » s'en charge-t-il ?
Bilan = namedtuple("Bilan", "points bons laisser programmes note", defaults=[(), ""])
AMPERE, ADA = 7, 8  # premières générations de cartes NVIDIA avec Resizable BAR, puis avec « Mouvement fluide »
AUTRES_GRANDES = re.compile(r"Radeon RX [679]\d{3}|Arc\(TM\) [AB]\d{3}", re.I)  # cartes d'autres marques qui ont Resizable BAR
INTEL_FRAGILES, INTEL_CORRIGE = (6, 183), 0x12B  # Core de 13e et 14e génération, et le microcode qui les protège
X3D_CORRIGES = datetime(2023, 5, 1)  # BIOS d'avant : tension trop haute pour les Ryzen 7000X3D
DEUX_SORTES = re.compile(r"1[2-4]th Gen Intel|i[3579]-1[2-4]\d{3}|Core\(TM\) Ultra", re.I)  # processeurs aux cœurs rapides et lents
PILOTE_FLUIDE = 58108  # et son premier pilote
SOUDEES = ("27", "28", "29", "30", "35")  # types de mémoire des portables sans barrettes
DEDIEE = re.compile(r"NVIDIA|Radeon RX|Radeon Pro|Arc\(TM\)", re.I)
PILOTE_VIEUX_J, ALLUME_J, RESIDENTS_MO, SANS_CORRECTIF_J = 180, 7, 200, 100
RESIDENTS = {"copilotapp.exe": "Copilot", "copilotapphost.exe": "Copilot", "phoneexperiencehost.exe": "Mobile connecté", "widgetboard.exe": "Widgets", "widgets.exe": "Widgets", "widgetservice.exe": "Widgets"}

_SCRIPT = DEBUT + """
Get-CimInstance Win32_PhysicalMemory | ForEach-Object { Dire 'barrette' $_.ConfiguredClockSpeed $_.PartNumber "$($_.BankLabel) $($_.DeviceLocator)" $_.SMBIOSMemoryType }
$s=Get-CimInstance Win32_ComputerSystem; $c=Get-CimInstance Win32_BaseBoard
Dire 'pc' $s.Manufacturer $s.Model $c.Manufacturer $c.Product
try { $d=Get-CimInstance -Namespace root\\Microsoft\\Windows\\DeviceGuard Win32_DeviceGuard; Dire 'protection' $d.VirtualizationBasedSecurityStatus ($d.SecurityServicesRunning -join ',') } catch {}
try { Dire 'partage' (Get-DOConfig -ErrorAction Stop).DownloadMode } catch {}
try { Dire 'reception' (Get-NetTCPSetting -SettingName Internet).AutoTuningLevelLocal } catch {}
try { Get-CimInstance -Namespace root\\SecurityCenter2 AntiVirusProduct | ForEach-Object { Dire 'antivirus' $_.displayName $_.productState } } catch {}
Dire 'fin'
"""


# ---------------------------------------------------------------- lecture


def sorties():
    """(carte de l'écran principal, toutes les cartes)."""
    from jeu import _Affichage, _u

    principale, toutes, i = "", set(), 0
    a = _Affichage(taille=ctypes.sizeof(_Affichage))
    while _u.EnumDisplayDevicesW(None, i, ctypes.byref(a), 0):
        toutes.add(a.texte)
        if a.etat & 4:
            principale = a.texte
        i += 1
    return principale, toutes


def alimentation():
    """Réglages du mode de gestion en cours, sur secteur : {"plafond" en %, "turbo", "wifi" : économie de 0 à 3} ; None si illisible."""
    c = corrections
    demandes = {"plafond": (c.PROCESSEUR, c.PLAFOND), "turbo": (c.PROCESSEUR, c.TURBO), "wifi": (c.WIFI, c.SOMMEIL_WIFI)}
    return {nom: c.lire_energie(*x) for nom, x in demandes.items()} if c.mode_en_cours() else {}


INCONNUE = {"cartes": [], "fiches": {}, "processeur": materiel.Processeur("", 0, 0, None), "mere": materiel.CarteMere("", "", None), "pilote_x3d": True, "correctifs": True, "rivatuner": 0, "prechargement": "", "cache": ""}


def machine():
    """Le matériel de toutes marques que Windows décrit, et ceux de ses réglages que les « boosters » abîment."""
    m = materiel
    return {
        "cartes": m.cartes_graphiques(), "fiches": m.fiches_des_ecrans(), "processeur": m.processeur(), "mere": m.carte_mere(), "pilote_x3d": m.service("amd3dvcacheSvc") is not None,
        "correctifs": m.service("wuauserv") != 4, "rivatuner": m.limite_de_rivatuner(), **{x: corrections.CORRECTIONS[x].lire() for x in ("prechargement", "cache")},
    }  # fmt: skip


def systeme():
    noyau = ctypes.WinDLL("kernel32")
    noyau.GetTickCount64.restype = ctypes.c_ulonglong
    batterie, demarrage = ctypes.create_string_buffer(12), ctypes.c_uint()
    noyau.GetSystemPowerStatus(batterie)
    noyau.GetFirmwareType(ctypes.byref(demarrage))
    lecteurs = {x for x in espace.lettres() if sante.a_plateaux(rf"\\.\{x}:")}
    return {
        "portable": batterie.raw[1] not in (128, 255),
        "uefi": demarrage.value == 2,
        "allume_j": noyau.GetTickCount64() / 86400e3,
        "memoire": etat_memoire(),
        "echange": registre(r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management", "PagingFiles"),
        "sans_trim": registre(r"SYSTEM\CurrentControlSet\Control\FileSystem", "DisableDeleteNotification") == 1,
        "disques": espace.disques(),
        "windows_lent": os.environ["SystemDrive"][0] in lecteurs,
        "jeux_lents": sorted({os.path.basename(j).removesuffix(".exe") for j in jeux_connus() if j[:1].upper() in lecteurs and os.path.exists(j)}),
        "windows_11": int(registre(r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuildNumber") or 0) >= 22000,
    }


SANS_CARTE = {"nom": "", "planification": (False, False), "pilote": None}


def _essayer(secours, lire, *a):
    """Une lecture qui échoue ne doit pas cacher toutes les autres."""
    try:
        return lire(*a)
    except Exception:
        if lire is systeme:
            raise
        return secours


def images_ajoutees(parties, nv, graphique, principal, installes):
    """{jeu que « Mouvement fluide » aiderait: le choix déjà fait, ou None}, si cette carte et ce pilote savent le faire."""
    pilote = int((graphique["version"] or "0").replace(".", "")[-5:])  # 32.0.16.1664 : pilote 616.64
    if (nv.get("generation") or 0) < ADA or pilote < PILOTE_FLUIDE:
        return {}
    return {nom: oublis.mouvement_fluide(reglages_jeux.programme_de(nom, installes)) for nom in reglages_jeux.freines(parties, principal.hz)}


def collecter(parties=()):
    """`parties` : ce que rend diagnostic.lire_parties."""
    # Ensemble : chacune des trois premières dure deux à trois secondes.
    demandes = [(None, executer, _SCRIPT), ([], programmes_ouverts), (None, lancements.verifier), ({}, nvidia), (SANS_CARTE, carte), (None, systeme), (oublis.RIEN, oublis.lire), (([], []), reglages_jeux.lire), (INCONNUE, machine)]
    dit, ouverts, au_demarrage, nv, graphique, sys, oublies, (regles, installes), decrit = en_meme_temps(_essayer, demandes)
    lourds = [x for x in (au_demarrage.lignes if au_demarrage else []) if x.etat == A_VOIR]
    jeux, vus = jeux_connus(), ecrans()
    fluide = _essayer({}, images_ajoutees, parties, nv, graphique, vus[0], installes) if vus else {}
    return {
        **sys, "alimentation": alimentation(), "petite_carte": corrections.jeux_sur_la_petite_carte(jeux), "materiel": dit, "machine": decrit, "ouverts": ouverts, "au_demarrage": lourds, "nvidia": nv, "carte": graphique,
        "ecrans": vus, "reglages": reglages(), "sorties": sorties(), "jeux": jeux, "oublis": oublies, "regles": regles, "installes": installes, "fluide": fluide, "tetus": (),
    }  # fmt: skip


# ---------------------------------------------------------------- conclusions


def _canal(emplacement):
    """« P0 CHANNEL B DIMM 1 », « DIMM_B2 », « Controller1-ChannelA-DIMM0 » ; "" si l'on ne peut pas savoir."""
    e = emplacement.upper()
    m = re.search(r"CHANNEL[ _-]?([A-H])(?![A-Z])", e) or re.search(r"(?<![A-Z])DIMM[ _-]?([A-H])\d", e)
    controleur = re.search(r"CONTROLLER ?(\d)", e)
    return f"{controleur[1] if controleur else ''}{m[1]}" if m else ""


def _liste(noms):
    """« A », « A et B », « A, B et C »."""
    *debut, dernier = noms[:3]
    return f"{', '.join(debut)} et {dernier}" if debut else dernier


def _rechercher(quoi):
    return "Comment faire", f"https://www.google.com/search?q={quote(quoi.strip())}"


def conclure(f):
    """Un Bilan : [Point] à corriger, {thème: [phrases] déjà bonnes}, [Ligne] à laisser, programmes ouverts qui pèsent, début de note."""
    points, bons, laisser = [], {x: [] for x in THEMES}, []
    ici = bons[THEMES[0]]

    def juger(mauvais, bien, gain, *ligne, cles=(), tout=False, note=""):
        """`cles` : les corrections que Vigie propose elle-même ; sinon, la ligne dit quoi faire. `note` : ce que le clic entraîne."""
        if mauvais:
            if cles:
                ligne = *ligne, "Corriger", f"faire:corriger\t{' '.join(cles)}"
                note = " ".join(filter(None, (note, corrections.ensuite(cles))))
            points.append(Point(gain, Ligne(*ligne, note=note), cles, tout))
        elif bien:
            ici.append(bien)

    dit, m = f["materiel"] or [], f["machine"]
    pc, _ = page_du_pc(next((x[1:] for x in dit if x[0] == "pc"), []))

    def chercher(quoi):
        return _rechercher(f"{quoi} BIOS {pc}")

    def au_bios(quoi, recherche):
        """Vigie connaît le chemin chez les quatre grandes marques de cartes mères ; ailleurs, une recherche."""
        return ("Voir les étapes", f"faire:bios\t{quoi}") if f["uefi"] and materiel.etapes(quoi, m["mere"].marque) else chercher(recherche)

    # Écrans, vitesse de la mémoire, batterie, économie d'énergie
    corriger, biens = reglages_du_pc(f["ecrans"], f["reglages"], f["materiel"], f["portable"], au_bios("memoire", "activer XMP"))
    points += [Point(GROS if x.etat == A_VOIR and x.titre.startswith(("Écran", "PC")) else MOYEN if x.etat == A_VOIR else PETIT, x) for x in corriger]
    ici += biens
    juger(f["reglages"]["economie"], "pas d'économie d'énergie", GROS, A_VOIR, "Économie d'énergie activée", "Windows ralentit ton processeur pour consommer moins. Vigie remet le mode normal.", cles=("economie",), tout=True)
    _branchement(f, juger)

    a = f["alimentation"]
    if a.get("plafond") is not None:
        sans_turbo = a["turbo"] == 0
        titre = "Turbo du processeur coupé" if sans_turbo else f"Processeur bridé à {a['plafond']} %"
        detail = "Un réglage de Windows, souvent mis pour moins chauffer. Sans lui, le processeur retrouve toute sa vitesse"
        detail += ", mais ton portable chauffera davantage." if f["portable"] else "."
        juger(a["plafond"] < 100 or sans_turbo, "processeur sans bride", GROS, A_VOIR, titre, detail, cles=("processeur",), tout=not f["portable"])
    if a.get("wifi") is not None:
        juger(a["wifi"] > 0, "Wi-Fi sans économie d'énergie", MOYEN, NEUTRE, "Wi-Fi en économie d'énergie", "Ta carte Wi-Fi s'endort entre deux envois : ça ajoute du délai et des à-coups.", cles=("wifi_eco",), tout=True)

    barrettes = [x for x in dit if x[0] == "barrette" and len(x) >= 5 and x[4] not in SOUDEES]
    canaux = {c for x in barrettes if (c := _canal(x[3]))}
    seule = len(barrettes) == 1
    juger(
        *(seule or len(canaux) == 1 and len(barrettes) > 1, len(canaux) > 1 and "barrettes de mémoire bien placées", GROS if seule else MOYEN, A_VOIR),
        "Une seule barrette de mémoire" if seule else "Barrettes de mémoire mal placées",
        "Par deux, elles vont deux fois plus vite, et beaucoup de jeux gagnent 10 % ou plus. " + ("Ajoute la même barrette à côté." if seule else "Le manuel de la carte mère dit lesquels utiliser, souvent le 2e et le 4e."),
    )
    go = f["memoire"][1]
    juger(go < 15, f"{round(go)} Go de mémoire", MOYEN, NEUTRE, f"{round(go)} Go de mémoire seulement", "Les jeux récents en demandent 16. En dessous, ils saccadent dès qu'un navigateur est ouvert à côté.")
    o = f["oublis"]
    if o.horloge_lente is not None:
        juger(o.horloge_lente, "horloge rapide", MOYEN, A_VOIR, "Horloge lente imposée à Windows", "Souvent la trace d'un « booster » ou d'un tutoriel. Les jeux demandent l'heure des milliers de fois par seconde, et celle-ci répond bien plus lentement.", cles=("horloge",), tout=True)
    if o.puce:
        version, corrigee = o.puce
        detail = f"Sur certains PC, tout se fige une ou deux secondes de temps en temps, à cause de la puce de sécurité du processeur. La tienne ({version}) semble dater d'avant la correction d'AMD. Si ça t'arrive, une mise à jour du BIOS le règle. Sinon, n'y touche pas : une coupure de courant pendant cette mise à jour peut abîmer la carte mère."
        juger(not corrigee, "puce de sécurité du Ryzen corrigée", PETIT, NEUTRE, "Ryzen : petits blocages possibles", detail, *chercher("mise à jour"))
    _processeur(f, juger, chercher)

    nv, g, ici = f["nvidia"], f["carte"], bons[THEMES[1]]
    fenetre, voies = _branchee(f)
    if fenetre and not (f["portable"] and fenetre <= 256):  # sur un portable, seul le fabricant peut l'activer
        suite = "Dans le BIOS, active « Above 4G Decoding », puis « Re-Size BAR » (et coupe « CSM » s'il te le demande). Si le PC ne démarre plus bien, remets comme avant."
        if not f["uefi"]:
            suite = "Mais ton Windows démarre à l'ancienne (mode Legacy) : ne change rien dans le BIOS sans l'aide de quelqu'un, il ne démarrerait plus."
        arc = not nv and any("Arc" in x.nom and AUTRES_GRANDES.search(x.nom) for x in m["cartes"])
        gain = "Les cartes Intel Arc en ont vraiment besoin : sans lui, elles perdent beaucoup dans presque tous les jeux." if arc else "Gain : quelques % en général, jusqu'à 10 % dans certains jeux, rien dans d'autres."
        detail = f"Le processeur ne voit la mémoire de ta carte graphique que par petits morceaux. {gain} {suite}"
        juger(fenetre <= 256, "Resizable BAR activé", GROS, A_VOIR if f["uefi"] else NEUTRE, "Resizable BAR désactivé", detail, *(au_bios("bar", "activer Resizable BAR") if f["uefi"] else ()))
    if voies and not f["portable"]:
        juger(voies <= 4, f"carte graphique bien branchée (x{voies})", GROS, A_VOIR, f"Carte graphique mal branchée (x{voies})", "Elle devrait être en x8 ou x16. Éteins le PC, débranche-le, et mets-la dans le grand emplacement le plus proche du processeur, bien enfoncée.")
    if nv.get("watts") and nv.get("watts_origine"):
        w, origine = nv["watts"] // 1000, nv["watts_origine"] // 1000
        juger(w < origine * 0.97, "carte graphique à pleine puissance", MOYEN, NEUTRE, f"Carte graphique bridée à {w} W", f"Elle peut en prendre {origine}. Un logiciel comme MSI Afterburner l'a réglée ainsi. Si ce n'est pas voulu, remets la limite à 100 %.")
    if nv:
        juger(nv["film"] > 0, "rien ne filme ton écran", MOYEN, NEUTRE, "Quelque chose filme ton écran", "Un partage Discord, OBS ou l'enregistrement de NVIDIA. Ça prend quelques images par seconde : coupe-le si tu ne t'en sers pas.")
    principale, toutes = f["sorties"]
    if len(toutes) > 1 and any(DEDIEE.search(x) for x in toutes):
        par_la_petite = not DEDIEE.search(principale)
        if f["portable"]:
            detail = "C'est courant sur un portable : la batterie tient mieux, mais tu perds souvent quelques images par seconde. Si le logiciel de la marque propose « MUX », « GPU dédié » ou « Ultimate », essaie-le quand tu joues sur secteur. Un écran branché en HDMI peut aussi l'éviter."
            juger(par_la_petite, "écran relié à la bonne carte", MOYEN, NEUTRE, "L'image passe par la petite carte graphique", detail, *_rechercher(f"activer GPU dédié MUX {pc}"))
        else:
            juger(par_la_petite, "écran branché sur la bonne carte", GROS, A_VOIR, "Écran branché au mauvais endroit", f"Il est sur « {principale} », la puce graphique de base. Branche son câble sur la carte graphique, plus bas à l'arrière du PC.")
        petits = [os.path.basename(x).removesuffix(".exe") for x in f["petite_carte"]]
        juger(petits, "jeux sur la bonne carte graphique", GROS, A_VOIR, "Jeux sur la petite carte graphique", f"{_liste(petits) if petits else ''} : Windows a pour consigne de {'le' if len(petits) == 1 else 'les'} lancer sur la carte la plus économe. Vigie donne la plus puissante, dès le prochain lancement.", cles=("petite_carte",), tout=True)
    possible, active = g["planification"]
    if possible:
        # Les cartes d'avant s'en passent bien, et certaines y perdent : à chacun d'essayer.
        juger(not active, "carte graphique qui gère ses tâches elle-même", PETIT, NEUTRE, "La carte graphique ne gère pas ses tâches", "Dans Windows, ça s'appelle « Planification de processeur graphique à accélération matérielle ». Un peu de fluidité en plus, et la génération d'images des RTX 40 et 50 en a besoin.", cles=("planification",), tout=(nv.get("generation") or 0) >= ADA)
    if g["pilote"] is not None:
        juger(g["pilote"] > PILOTE_VIEUX_J, "pilote graphique récent", MOYEN, A_VOIR, f"Pilote graphique vieux de {g['pilote'] // 30} mois", "Les nouveaux jeux comptent sur un pilote récent.", "Voir", "ecran:pilotes")
    _image(f, juger, ici)

    ici = bons[THEMES[2]]
    for x in f["au_demarrage"][:4]:
        accord = corrections.ACCORD if x.lien.startswith(f"faire:arreter\t{lancements.PC}") else ""
        juger(True, "", MOYEN, A_VOIR, f"{x.titre} au démarrage", f"Il se lance avec Windows. {x.detail.removesuffix(accord).strip()}", x.bouton, x.lien, tout=True, note=accord)
    if not f["au_demarrage"]:
        ici.append("rien de lourd au démarrage")
    ouverts, mo, en_jeu = programmes_lourds(f["ouverts"], f["jeux"])
    if not any(x.etat == A_VOIR for x in ouverts):
        ici.append("processeur libre" if ouverts else "aucun programme lourd ouvert")
    juger(f["memoire"][0] >= 80, "de la mémoire libre", GROS, A_VOIR, f"Mémoire déjà pleine à {f['memoire'][0]} %", "Le jeu va saccader. Avant de jouer, ferme les programmes qui pèsent.", *(("Voir lesquels", "voir:programmes") if ouverts else ()))
    residents = {nom: 0 for nom in RESIDENTS.values()}
    for x in f["ouverts"]:
        nom = RESIDENTS.get(os.path.basename(x.chemin).lower())
        if nom:
            residents[nom] += x.mo
    presents, mo_residents = [nom for nom, n in residents.items() if n], sum(residents.values())
    # Avec beaucoup de mémoire, les couper ne changerait rien : ne pas en parler.
    juger(go < 24 and mo_residents >= RESIDENTS_MO, "", PETIT, NEUTRE, f"{' et '.join(presents)} en arrière-plan", f"Des applis de Windows qui restent ouvertes, et prennent {en_go(mo_residents)} de mémoire. Si tu ne t'en sers pas, coupe-les dans la page qui s'ouvre ; les widgets se coupent dans les réglages de la barre des tâches.", "Ouvrir", "ms-settings:startupapps")
    partage = next((x[1] for x in dit if x[0] == "partage" and len(x) > 1), None)
    juger(partage == "Internet", partage and "tes mises à jour ne partent pas chez des inconnus", MOYEN, A_VOIR, "Tes mises à jour partent chez des inconnus", "Windows les envoie à d'autres PC sur internet. Ça prend ta connexion en envoi, donc tes jeux répondent moins vite. Vigie garde le partage entre les PC de chez toi seulement.", cles=("partage",), tout=True)
    if o.navigateurs is not None:
        coupes = "Les vidéos et les pages passent alors par le processeur, celui dont tes jeux ont besoin."
        expres = "Si tu l'avais coupée exprès (écran noir, films partagés sur Discord), laisse comme ça."
        siens = [x for x in o.navigateurs if x in navigateurs.PROGRAMMES]
        for nom in siens:
            juger(True, "", MOYEN, A_VOIR, f"{nom} sans carte graphique", f"{coupes} {expres}", "Corriger", f"faire:navigateur\t{nom}", tout=True, note=f"{nom} se ferme, puis se rouvre avec tes onglets.")
        autres = [x for x in o.navigateurs if x not in siens]
        if autres or not siens:
            seul = len(autres) == 1
            titre = f"{_liste(autres)} sans carte graphique" if autres else ""
            juger(autres, "navigateurs aidés par la carte graphique", MOYEN, A_VOIR, titre, f"{coupes} Dans {'ses' if seul else 'leurs'} paramètres, cherche « accélération », active-la, puis relance-le{'' if seul else 's'}. {expres}")
    _windows_abime(f, juger)
    _nouveau_windows(f, juger)
    juger(f["allume_j"] >= ALLUME_J, "PC redémarré récemment", PETIT, NEUTRE, f"PC pas redémarré depuis {int(f['allume_j'])} jours", "Éteindre ne suffit pas toujours : choisis « Redémarrer » pour repartir de zéro.")
    juger(f["echange"] is not None and not any(f["echange"]), "mémoire de secours présente", MOYEN, A_VOIR, "Mémoire de secours désactivée", "Sans elle, un jeu peut planter d'un coup quand la mémoire se remplit. Vigie laisse Windows la gérer.", cles=("echange",), tout=True)

    ici = bons[THEMES[3]]
    pleins = [d for d in f["disques"] if d.libre < 0.1 * d.taille]
    juger(pleins, "assez de place sur les disques", MOYEN, A_VOIR, f"Disque {', '.join(f'{d.lettre}:' for d in pleins)} presque plein", "Un disque plein ralentit Windows et les chargements.", "Faire de la place", "ecran:disques")
    juger(f["windows_lent"], "Windows sur un disque rapide", GROS, A_VOIR, "Windows est sur un disque lent", "Un disque à plateaux : c'est la première cause d'un PC qui rame, car tout l'attend. Un SSD, même petit, change plus de choses que tous les réglages réunis.")
    juger(f["jeux_lents"], "jeux sur un disque rapide", MOYEN, NEUTRE, "Jeux sur un disque lent", f"{', '.join(f['jeux_lents'][:4])}. Déplace-les sur un SSD : chargements bien plus courts et moins de saccades. Steam le fait dans les propriétés du jeu.")
    juger(f["sans_trim"], "entretien des SSD actif", PETIT, NEUTRE, "Entretien des SSD désactivé", "Ils ralentissent avec le temps.", cles=("trim",), tout=True)

    protection = next((x for x in dit if x[0] == "protection"), None)
    if protection and protection[1] == "2":
        integrite = len(protection) > 2 and "2" in protection[2].split(",")
        nom = "Intégrité de la mémoire" if integrite else "Virtualisation de Windows"
        laisser.append(Ligne(NEUTRE, f"{nom} : activée", f"Elle {'peut coûter quelques %' if integrite else 'coûte très peu'} en jeu, mais elle protège ton PC ou sert à d'autres logiciels, et certains anti-triche l'exigent. Vigie n'y touche pas."))
    laisser.append(Ligne(NEUTRE, "Ce que Vigie ne te proposera pas", "Les nettoyeurs de mémoire ou de registre, les « boosters », les services Windows coupés, les réglages réseau ou d'horloge cachés dans le registre : aucun vrai gain, et des pannes difficiles à retrouver. Elle ne te dira pas non plus de retirer tes jeux de la surveillance de l'antivirus : il est là pour ça."))
    note = f"{_liste(en_jeu)} : ouvert{'s' * (len(en_jeu) > 1)} en ce moment. " if en_jeu else ""
    if f["materiel"] is None:
        note += "Vigie n'a pas pu lire la mémoire du PC. "
    if ouverts:
        combien = f"{len(ouverts)} programmes ouverts pèsent" if len(ouverts) > 1 else "1 programme ouvert pèse"
        occupent = [x.titre for x in ouverts if x.etat == A_VOIR]
        ouverts.insert(0, Ligne(None, f"{combien} {en_go(mo)}{f', et {occupent[0]} occupe le processeur' if occupent else ''}"))
    return Bilan(sorted(points, key=lambda p: (p.ligne.etat, p.gain)), bons, laisser, ouverts, note)


def _branchement(f, juger):
    """Un écran qui sait faire mieux que ce que son câble laisse passer."""
    for i, e in enumerate(f["ecrans"], 1):
        taille, annonce = f["machine"]["fiches"].get(e.nom, ((0, 0), 0))
        if taille == (e.largeur, e.hauteur) and annonce - e.maximum > 1:
            nom = "Écran" if len(f["ecrans"]) == 1 else "Écran principal" if e.principal else f"Écran {i}"
            detail = f"Il peut afficher {annonce} images par seconde, et ne t'en propose que {e.maximum} : presque toujours à cause du câble, d'un adaptateur ou de la prise. Essaie un câble DisplayPort, ou un HDMI « ultra haute vitesse », branché directement sur la carte graphique."
            juger(True, "", GROS if e.principal else PETIT, A_VOIR if e.principal else NEUTRE, f"{nom} bridé par son câble : {e.maximum} Hz", detail)


def _branchee(f):
    """(Mo de sa mémoire que le processeur voit d'un coup, voies vers la carte mère) de la carte graphique de jeu ; None : elle ne sait pas faire mieux, ou illisible."""
    nv = f["nvidia"]
    if nv:
        return (nv["fenetre_mo"] or None) if (nv.get("generation") or 0) >= AMPERE else None, nv.get("voies")
    sienne = next((x for x in f["machine"]["cartes"] if DEDIEE.search(x.nom)), None)
    if not sienne:
        return None, None
    # Une petite carte prévue pour 4 voies n'est pas mal branchée.
    return sienne.fenetre_mo if AUTRES_GRANDES.search(sienne.nom) else None, sienne.voies if (sienne.voies_max or 0) > 4 else None


def _processeur(f, juger, chercher):
    """Ce qu'une mise à jour, du BIOS ou d'un pilote, change pour certains processeurs."""
    m, p = f["machine"], f["machine"]["processeur"]
    attention = "Suis la notice de ta carte mère, et ne coupe surtout pas le courant pendant ce temps."
    if (p.famille, p.modele) == INTEL_FRAGILES and p.microcode and not f["portable"]:
        detail = f"Les Core i5, i7 et i9 de 13e et 14e génération peuvent s'abîmer peu à peu : jeux qui plantent, écrans bleus. Le remède d'Intel est dans les BIOS récents, et le tien ne l'a pas. {attention}"
        juger(p.microcode < INTEL_CORRIGE, "processeur Intel protégé de l'usure", GROS, A_VOIR, "Intel : BIOS à mettre à jour", detail, *chercher("mise à jour"))
    if re.search(r"Ryzen \d 7\d{3}X3D", p.nom) and m["mere"].bios:
        detail = f"Les premiers BIOS envoyaient trop de tension aux Ryzen 7000X3D, au point d'en abîmer. Le tien date de {m['mere'].bios:%m/%Y}, avant la correction. {attention}"
        juger(m["mere"].bios < X3D_CORRIGES, "BIOS sûr pour ton Ryzen X3D", GROS, A_VOIR, "Ryzen X3D : BIOS à mettre à jour", detail, *chercher("mise à jour"))
    if re.search(r"Ryzen 9 \d{4}H?X3D", p.nom):
        detail = "Ton processeur a deux moitiés, et une seule est faite pour les jeux. Le pilote d'AMD les met du bon côté, et il n'est pas installé. Prends « Chipset Drivers » sur la page d'AMD, puis redémarre."
        juger(not m["pilote_x3d"], "jeux sur la bonne moitié du Ryzen X3D", GROS, A_VOIR, "Ryzen X3D : pilote d'AMD manquant", detail, "Voir chez AMD", SITES["AMD"])


def _windows_abime(f, juger):
    """Ce que les « boosters » et certains tutoriels cassent."""
    m, dit = f["machine"], f["materiel"] or []
    reception = next((x[1] for x in dit if x[0] == "reception" and len(x) > 1), "")
    brides = {
        "reception": ("téléchargements limités", reception in ("Disabled", "HighlyRestricted", "Restricted")),
        "prechargement": ("préchargement des programmes coupé", m["prechargement"].startswith("4") or m["prechargement"].endswith("+0")),
        "cache": ("mémoire réservée aux fichiers, comme sur un serveur", m["cache"] == "1"),
    }
    cles = tuple(cle for cle, (_, abime) in brides.items() if abime)
    dits = _liste([brides[cle][0] for cle in cles]) if cles else ""
    juger(cles, "aucun réglage de Windows abîmé", MOYEN, A_VOIR, "Windows a été bridé", f"{dits[:1].upper()}{dits[1:]} : souvent la trace d'un « booster » ou d'un tutoriel. Ça ralentit plus que ça n'aide.", cles=cles, tout=True)
    actifs = [x[1] for x in dit if x[0] == "antivirus" and len(x) > 2 and x[2].isdigit() and int(x[2]) & 0x1000]
    juger(len(actifs) > 1, "un seul antivirus" if actifs else "", MOYEN, A_VOIR, "Plusieurs antivirus à la fois", f"{_liste(actifs) if actifs else ''}. Chacun vérifie chaque fichier ouvert, et ils se gênent. Garde celui que tu préfères, et désinstalle l'autre.", "Voir", "ms-settings:appsfeatures")
    juger(not m["correctifs"], "", MOYEN, A_VOIR, "Mises à jour de Windows coupées", "Quelqu'un ou un programme les a interdites. Sans elles, les failles restent ouvertes, et certains jeux finissent par refuser de se lancer. Si c'est voulu, laisse comme ça.", cles=("correctifs",))


def _partager(quoi, jeux, f):
    """[([Jeu], Vigie sait-elle l'accorder à l'écran ?)]. `f["tetus"]` : ceux qui ont remis leurs réglages après elle."""
    sait = lambda j: j.genre in optimiser_jeux.ECRAN[quoi] and (quoi, j.nom) not in f["tetus"]
    return [(siens, voulu) for voulu in (True, False) if (siens := [j for j in jeux if sait(j) == voulu])]


def _accorder(texte, quoi, jeux):
    return texte, f"faire:{quoi}\t{'\t'.join(j.nom for j in jeux)}"


def _image(f, juger, bons):
    """L'écran et les jeux vont-ils ensemble ? G-Sync, taille de l'image, synchronisation verticale, limite d'images, images ajoutées."""
    o, regles = f["oublis"], f["regles"]
    ouvrir = ("Ouvrir", o.appli_nvidia) if o.appli_nvidia else ()
    interdit, limite = o.communs[0] == 0, o.communs[1] or 0
    hz = f["ecrans"][0].hz if f["ecrans"] else 0
    if 0 < limite < 0.9 * hz:
        juger(True, "", MOYEN, NEUTRE if f["portable"] else A_VOIR, f"NVIDIA limite tes jeux à {limite} images/s", f"Ton écran peut en montrer {hz}. Si tu l'as fait exprès pour moins chauffer, laisse comme ça.", cles=("limite",), tout=not f["portable"])
    rivatuner = f["machine"]["rivatuner"]
    if 0 < rivatuner < 0.9 * hz and any(x.chemin.lower().endswith("\\rtss.exe") for x in f["ouverts"]):
        juger(True, "", MOYEN, NEUTRE if f["portable"] else A_VOIR, f"RivaTuner limite tes jeux à {rivatuner} images/s", f"Ton écran peut en montrer {hz}. Il est livré avec MSI Afterburner : ouvre-le depuis son icône près de l'heure, et mets « Framerate limit » à 0. Si c'est voulu, laisse comme ça.")
    synchronises = [j for j in regles if j.vsync]
    attendent = [j.nom for j in synchronises]
    if o.rythme in (oublis.ACTIF, oublis.COUPE):
        seul = len(attendent) == 1
        gagnants = f"{_liste(attendent)}, en synchronisation verticale, y gagner{'a' if seul else 'ont'} le plus. " if attendent else ""
        detail = f"Ton écran sait attendre chaque image du jeu au lieu de suivre son propre rythme : bien moins de saccades quand les images par seconde varient. {gagnants}Si l'image clignote ensuite en jeu, coupe sa tuile."
        juger(o.rythme == oublis.COUPE or interdit, "G-Sync activé", GROS, A_VOIR, "G-Sync désactivé", detail, cles=("gsync", "gsync_commun") if interdit else ("gsync",), tout=True, note="L'image se coupe une seconde.")
    elif not o.rythme:
        for siens, sait in _partager("vsync", synchronises, f):
            detail = f"Elle évite que l'image se coupe en deux, mais tes gestes s'affichent un peu plus tard, et l'image saccade quand le jeu ne suit plus l'écran. Essaie sans{'' if sait else ', dans les réglages graphiques du jeu'}. Si l'image se coupe trop, remets-la."
            juger(True, "", MOYEN, NEUTRE, f"Synchro verticale : {', '.join(j.nom for j in siens[:4])}", detail, *(_accorder("Essayer sans", "vsync", siens) if sait else ()))
    if f["ecrans"] and regles:
        e = f["ecrans"][0]
        grands = sorted((j for j in regles if j.largeur * j.hauteur > 1.1 * e.largeur * e.hauteur), key=lambda j: -j.largeur * j.hauteur)
        bloques = [j for j in regles if 0 < j.limite <= 0.65 * e.hz]
        for siens, sait in _partager("taille", grands, f):
            pire = siens[0]
            fois = f"{pire.largeur * pire.hauteur / (e.largeur * e.hauteur):.1f}".replace(".", ",").removesuffix(",0")
            detail = f"{pire.nom} est réglé en {pire.largeur} × {pire.hauteur}, et ton écran en {e.largeur} × {e.hauteur} : ta carte graphique calcule {fois} fois plus de points que tu n'en vois. "
            detail += "Vigie met l'image à la taille de ton écran. Si c'était voulu, laisse comme ça." if sait else f"Dans les réglages vidéo du jeu, choisis {e.largeur} × {e.hauteur}, sauf si c'était voulu."
            titre = f"{pire.nom} : image trop grande" if len(siens) == 1 else f"Image trop grande : {', '.join(j.nom for j in siens[:3])}"
            juger(True, "", GROS, A_VOIR, titre, detail, *(_accorder("Corriger", "taille", siens) if sait else ()), tout=sait)
        for siens, sait in _partager("limite", bloques[:3], f):
            for j in siens:
                ou = "dans les réglages de Roblox, « Fréquence d'images maximale »" if j.nom == "Roblox" else "dans les réglages graphiques du jeu"
                detail = f"Ton écran peut en montrer {e.hz}. {'Sans cette limite' if sait else f'Monte la limite {ou}'} : ce sera plus fluide. En échange, le PC chauffe davantage."
                juger(True, "", MOYEN, NEUTRE if f["portable"] else A_VOIR, f"{j.nom} limité à {j.limite} images/s", detail, *(_accorder("Corriger", "limite", [j]) if sait else ()), tout=sait and not f["portable"])
        if not grands and not bloques:
            bons.append("jeux réglés comme ton écran")
    a_essayer = [nom for nom, choix in f["fluide"].items() if choix is None] if ouvrir else []
    if a_essayer:
        ce = _liste(a_essayer)
        detail = f"À essayer. Ta carte graphique a de la marge dans {ce} : elle peut glisser une image de plus entre deux. C'est plus fluide si tu as déjà 50 images par seconde, mais tes gestes s'affichent un peu plus tard. Dans NVIDIA App : Graphismes, Paramètres du programme, le jeu, puis « Mouvement fluide ». Si le jeu a sa propre génération d'images, prends plutôt la sienne."
        juger(True, "", MOYEN, NEUTRE, f"{a_essayer[0]} : Mouvement fluide" if len(a_essayer) == 1 else "Mouvement fluide à essayer", detail, *ouvrir)
    bons += [f"images ajoutées dans {nom}" for nom, choix in f["fluide"].items() if choix]


def _nouveau_windows(f, juger):
    o = f["oublis"]
    mois = (o.sans_correctif_j or 0) // 30
    vieux = (o.sans_correctif_j or 0) >= SANS_CORRECTIF_J
    if not f["windows_11"] and DEUX_SORTES.search(f["machine"]["processeur"].nom):
        juger(True, "", PETIT, NEUTRE, "Windows 10 range mal tes jeux", "Ton processeur a des cœurs rapides et des cœurs lents, et Windows 10 met parfois un jeu sur les lents. Windows 11 s'en sort bien mieux, et il est gratuit.", "Ouvrir", "ms-settings:windowsupdate")
    if not o.blocages:
        if not f["machine"]["correctifs"]:
            return  # déjà dit : les mises à jour sont coupées
        accepter = "accepte la nouvelle version de Windows si elle est proposée." if f["windows_11"] else "accepte Windows 11 s'il est proposé : Windows 10 n'est plus suivi."
        detail = f"Les correctifs bouchent des failles et réparent des lenteurs. Dans la page qui s'ouvre, lance la recherche, et {accepter}"
        juger(vieux, "Windows reçoit ses correctifs" if o.sans_correctif_j is not None else "", PETIT, A_VOIR, f"Windows sans correctif depuis {mois} mois", detail, "Ouvrir", "ms-settings:windowsupdate")
        return
    pieces, programmes = ([nom for nom, est_materiel in o.blocages if est_materiel == voulu] for voulu in (True, False))
    detail = f"Windows refuse de passer à sa nouvelle version à cause de {_liste([f'« {nom} »' for nom, _ in o.blocages])}"
    detail += f", et ton PC n'a plus reçu de correctif depuis {mois} mois. " if vieux else ". "
    if pieces:
        outil = "« Western Digital Dashboard » ou « SanDisk Dashboard »" if "Western Digital" in pieces[0] else "l'outil du fabricant"
        quoi, avant = ("Le disque", " : sauvegarde d'abord tes fichiers") if re.search(r"disk|nvme|ssd", pieces[0], re.I) else ("Le matériel", "")
        detail += f"{quoi} attend une mise à jour de son logiciel interne, avec {outil}{avant}. "
    if programmes:
        detail += f"Mets {_liste(programmes)} à jour, ou désinstalle-le{'s' * (len(programmes) > 1)}. "
    detail += f"Rien à gagner en images par seconde, mais ton PC {'sera de nouveau' if vieux else 'restera'} protégé."
    bouton = _rechercher(f"Windows 11 mise à jour bloquée {pieces[0]} firmware") if pieces else ("Voir", "ms-settings:appsfeatures")
    juger(True, "", MOYEN, A_VOIR, "Mise à jour de Windows bloquée", detail, *bouton)
