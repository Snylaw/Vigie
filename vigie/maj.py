"""Mise à jour de Vigie depuis GitHub : elle se télécharge et s'installe toute seule, au moment choisi par la fenêtre.

Chaque version publiée donne la liste de ses fichiers. Seuls ceux qui diffèrent de ceux du PC sont téléchargés,
compressés un par un ; un fichier qui n'a pas changé depuis des versions n'est jamais repris. Si ce n'est pas
possible (un fichier de Vigie abîmé ou modifié), c'est l'installateur entier qui est téléchargé.

Une version n'est acceptée que si elle est signée avec la clé de l'auteur (signer.py), plus récente que
celle-ci, et si chaque fichier reçu est exactement celui annoncé.

Tout se passe dans un programme à part, qui dure quelques secondes : la fenêtre ne charge rien de plus.
"""

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import demarrage

VERSION = "3.29.0"
PAGE = "https://github.com/Snylaw/Vigie"
ANNONCE, LISTE = "vigie.txt", "fichiers.xz"  # une ligne de signature puis la fiche de la version ; ses fichiers
PIECES = "https://raw.githubusercontent.com/Snylaw/Vigie/pieces"  # la branche où la liste des pièces de l'écran Composants est tenue à jour
CLE = bytes.fromhex("454353312000000066624bb21c809d1f0dc2137424de429958967bf24b66eab1722be9bab85ad76b6b8d2f8b2a73f2fe959af0f30e21c16cca736806d5b2bf7f5b47ab173fb52850")
MO = 1_000_000
RACINE = demarrage.PROGRAMME.parent
INTERNE = RACINE / "_internal"
# Dans le dossier du programme : remplacer un fichier y est immédiat, et l'installateur comme le désinstallateur l'emportent.
MORCEAUX = INTERNE / "maj"
DOSSIER = demarrage.JOURNAUX.parent / "maj"
FICHE = DOSSIER / "installee.json"  # ce qu'on vient d'installer, à annoncer à la réouverture
DESINSTALLATION = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\Vigie{demarrage.PROFIL}"
RATE = "Le téléchargement a échoué. Vérifie ta connexion et réessaie."
SUITE = "VIGIE_SUITE"  # comment rouvrir la fenêtre ; passe de programme en programme, installateur compris
REFUSEE = "Le fichier reçu n'est pas une version sûre de Vigie : il a été refusé."
OCCUPEE = "Vigie n'a pas pu remplacer ses fichiers. La version d'avant marche toujours."


class Refus(Exception):
    """Ce qui a été reçu n'est pas une version de Vigie sûre."""


def _numeros(version):
    return tuple(map(int, version.split(".")))


# ---------------------------------------------------------------- dans la fenêtre


def _a_part(action, limite_s, suivre=None, **env):
    """Lance ce fichier dans un autre programme ; renvoie sa réponse, ou None. `suivre(version, fait, total)` pendant qu'il télécharge."""
    debut = [sys.executable] if demarrage.INSTALLE else [sys.executable, os.path.abspath(__file__)]
    with tempfile.TemporaryDirectory(prefix="vigie-", ignore_cleanup_errors=True) as dossier:
        reponse, avance, vu = os.path.join(dossier, "reponse"), os.path.join(dossier, "avance"), None
        try:
            p = subprocess.Popen([*debut, "--maj", action, reponse], env={**os.environ, **env}, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
            fin = time.monotonic() + limite_s
            while p.poll() is None:
                if time.monotonic() > fin:
                    p.kill()
                    return None
                time.sleep(0.15)
                if suivre and (nouveau := _lire_avance(avance)) and nouveau != vu:
                    vu = nouveau
                    suivre(*vu)
            with open(reponse, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None


def _lire_avance(fichier):
    try:
        with open(fichier, encoding="utf-8") as f:
            version, fait, total = f.read().split()
        return version, int(fait), int(total)
    except (OSError, ValueError):
        return None  # pas encore là, ou en train d'être écrit


def preparer(suivre=None):
    """Télécharge la version suivante s'il y en a une : {"version", "notes"} quand elle est prête, {} si on est à jour, None si ça a raté."""
    r = _a_part("preparer", 1800, suivre)
    return None if r is None or "erreur" in r else r


def installer(suite=""):
    """Ferme Vigie, remplace ses fichiers et la rouvre, avec `suite` pour la remettre comme elle était. Ne renvoie que si ça n'a pas pu commencer : la raison."""
    r = _a_part("installer", 120, **{SUITE: suite})
    return RATE if r is None else r.get("erreur", "")


def rafraichir_pieces():
    """Reprend sur internet la liste des pièces de l'écran Composants ; True si elle est plus récente que celle d'ici."""
    r = _a_part("pieces", 60)
    return bool(r and r.get("neuve"))


def prendre_le_moteur(suivre=None):
    """Télécharge l'installateur du moteur audio de l'écran Son ; son chemin, ou "" si ça a raté."""
    r = _a_part("moteur", 1800, suivre)
    return r.get("fichier", "") if r else ""


def vient_d_etre_installee():
    """(réussie, version, notes) à la première ouverture après une mise à jour, sinon None."""
    try:
        fiche = json.loads(FICHE.read_text("utf-8"))
        FICHE.unlink()
        return fiche["version"] == VERSION, fiche["version"], fiche["notes"]
    except (OSError, ValueError, KeyError):
        return None


# ---------------------------------------------------------------- télécharger


def _source():
    # Pour les essais seulement : un autre serveur, dans un profil d'essai. La signature reste exigée.
    return (demarrage.PROFIL and os.environ.get("SURVEILLE_MAJ")) or PAGE


def _telecharger(adresse, limite, suivre=None):
    """Les octets de cette adresse. Par Windows lui-même : il connaît le proxy et les certificats du PC."""
    w = ctypes.WinDLL("wininet")
    for nom in ("InternetOpenW", "InternetOpenUrlW"):
        getattr(w, nom).restype = ctypes.c_void_p
    session = page = None
    try:
        session = ctypes.c_void_p(w.InternetOpenW(ctypes.c_wchar_p("Vigie"), 0, None, None, 0))
        # Sans cache, sans cookies, sans fenêtre de Windows.
        page = ctypes.c_void_p(w.InternetOpenUrlW(session, ctypes.c_wchar_p(adresse), None, 0, ctypes.c_uint32(0x84080200), ctypes.c_void_p(0)))
        etat, taille, recus = ctypes.c_uint32(), ctypes.c_uint32(4), ctypes.c_uint32()
        if not page or not w.HttpQueryInfoW(page, 0x20000013, ctypes.byref(etat), ctypes.byref(taille), None) or etat.value != 200:
            raise OSError("téléchargement impossible")
        tampon, morceaux, total = ctypes.create_string_buffer(65536), [], 0
        while True:
            if not w.InternetReadFile(page, tampon, len(tampon), ctypes.byref(recus)):
                raise OSError("téléchargement interrompu")
            if not recus.value:
                return b"".join(morceaux)
            morceaux.append(tampon.raw[: recus.value])
            total += recus.value
            if total > limite:
                raise Refus
            if suivre:
                suivre(total)
    finally:
        for x in (page, session):
            if x:
                w.InternetCloseHandle(x)


def signature_valable(contenu, signature, cle=None):
    """ECDSA P-256 sur SHA-256, vérifiée par Windows."""
    import hashlib

    cle = CLE if cle is None else cle
    b = ctypes.WinDLL("bcrypt")
    algorithme, poignee = ctypes.c_void_p(), ctypes.c_void_p()
    empreinte = hashlib.sha256(contenu).digest()
    if len(cle) != 72 or len(signature) != 64 or b.BCryptOpenAlgorithmProvider(ctypes.byref(algorithme), ctypes.c_wchar_p("ECDSA_P256"), None, 0) != 0:
        return False
    try:
        if b.BCryptImportKeyPair(algorithme, None, ctypes.c_wchar_p("ECCPUBLICBLOB"), ctypes.byref(poignee), cle, len(cle), 0) != 0:
            return False
        bonne = b.BCryptVerifySignature(poignee, None, empreinte, len(empreinte), signature, len(signature), 0) == 0
        b.BCryptDestroyKey(poignee)
        return bonne
    finally:
        b.BCryptCloseAlgorithmProvider(algorithme, 0)


def lire_annonce(octets, cle=None):
    """La fiche signée : {"programme", "version", "taille", "sha256", "notes"}."""
    signature, _, fiche = octets.partition(b"\n")
    try:
        if not signature_valable(fiche, bytes.fromhex(signature.decode("ascii").strip()), cle):
            raise Refus
        r = json.loads(fiche)
    except ValueError:
        raise Refus from None
    if r.get("programme") != "Vigie" or not re.fullmatch(r"\d{1,4}(\.\d{1,4}){2}", str(r.get("version"))):
        raise Refus
    return r


def _empreinte(octets):
    import hashlib

    return hashlib.sha256(octets).hexdigest()


def _empreinte_de(fichier):
    import hashlib

    try:
        with open(fichier, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return ""


def conforme(fichier, annonce):
    return _empreinte_de(fichier) == annonce["sha256"]


def lire_liste(octets, annonce):
    """{chemin: {"sha256", "taille", "poids", "version"}} ; `version` : celle qui l'a mis en ligne, "" s'il ne l'est qu'avec l'installateur."""
    import lzma

    if _empreinte(octets) != annonce.get("liste"):
        raise Refus
    fichiers = json.loads(lzma.decompress(octets))
    if any(chemin != "Vigie.exe" and (not chemin.startswith("_internal/") or ".." in chemin or ":" in chemin) for chemin in fichiers):
        raise Refus
    return fichiers


def a_remplacer(fichiers):
    return {chemin: f for chemin, f in fichiers.items() if _empreinte_de(RACINE / chemin) != f["sha256"]}


def nom_du_morceau(sha256):
    return f"{sha256[:40]}.xz"


def _preparer(avance):
    """Met de côté la version suivante, vérifiée. Renvoie son annonce, ou None si on est à jour."""
    brut = _telecharger(f"{_source()}/releases/latest/download/{ANNONCE}", MO)
    annonce = lire_annonce(brut)
    if _numeros(annonce["version"]) <= _numeros(VERSION):  # jamais de retour en arrière
        _nettoyer(set())
        return None
    version = annonce["version"]
    ici = f"{_source()}/releases/download"
    dire = lambda fait, total: avance(version, fait, total)
    if "liste" in annonce:
        liste = _telecharger(f"{ici}/v{version}/{LISTE}", MO)
        changes = {f["sha256"]: f for f in a_remplacer(lire_liste(liste, annonce)).values()}
        if all(f["version"] for f in changes.values()):
            _nettoyer(set(changes))
            manquent = {s: f for s, f in changes.items() if _empreinte_de(MORCEAUX / s) != s}
            fait, total = 0, sum(f["poids"] for f in manquent.values())
            if total < annonce["taille"]:
                for sha, f in manquent.items():
                    recu = _telecharger(f"{ici}/v{f['version']}/{nom_du_morceau(sha)}", f["poids"], lambda n, fait=fait: dire(fait + n, total))
                    _deplier(recu, sha, f["taille"])
                    fait += f["poids"]
                (DOSSIER / LISTE).write_bytes(liste)
                (DOSSIER / ANNONCE).write_bytes(brut)
                return annonce
    fichier = DOSSIER / _installateur(annonce)
    if not conforme(fichier, annonce):
        fichier.write_bytes(_telecharger(f"{ici}/v{version}/{fichier.name}", annonce["taille"], lambda n: dire(n, annonce["taille"])))
        if not conforme(fichier, annonce):
            fichier.unlink()
            raise Refus
    (DOSSIER / LISTE).unlink(missing_ok=True)
    (DOSSIER / ANNONCE).write_bytes(brut)
    return annonce


def _reprendre_les_pieces():
    """Non signée : elle ne contient que des noms et des nombres, et une seule ligne bizarre la fait refuser en entier."""
    import pieces

    source = _source()
    recu = _telecharger(f"{PIECES if source == PAGE else source}/{pieces.FICHIER}", MO)
    try:
        neuve = pieces.verifier(recu)
    except pieces.Invalide:
        raise Refus from None
    try:
        if neuve <= pieces.edition(demarrage.JOURNAUX):
            return False
    except pieces.Invalide:
        pass  # aucune qui se lise ici : celle-ci vaut mieux
    provisoire = demarrage.JOURNAUX / "pieces.tmp"
    provisoire.write_bytes(recu)
    provisoire.replace(demarrage.JOURNAUX / pieces.FICHIER)
    return True


def _installateur(annonce):
    return f"Vigie-{annonce['version']}-installation.exe"


def _deplier(recu, sha, taille):
    import lzma

    try:
        contenu = lzma.LZMADecompressor().decompress(recu, taille + 1)
    except lzma.LZMAError:
        raise Refus from None
    if _empreinte(contenu) != sha:
        raise Refus
    MORCEAUX.mkdir(exist_ok=True)
    provisoire = MORCEAUX / "en-cours"
    provisoire.write_bytes(contenu)
    provisoire.replace(MORCEAUX / sha)


def _nettoyer(garder):
    """Les restes de la fois d'avant : fichiers remplacés, morceaux d'une version dépassée, installateur."""
    for x in [*MORCEAUX.glob("*"), *DOSSIER.glob("Vigie-*.exe")]:
        if x.name not in garder:
            if x.is_dir():
                shutil.rmtree(x, ignore_errors=True)
            else:
                try:
                    x.unlink()
                except OSError:
                    pass


# ---------------------------------------------------------------- installer


def _insister(f, *a):
    """Un antivirus tient parfois un fichier ouvert un instant."""
    for _ in range(20):
        try:
            return f(*a)
        except PermissionError:
            time.sleep(0.2)
    return f(*a)


def remplacer(fichiers):
    """Met les morceaux à leur place ; en cas d'échec, remet tout comme avant. Un fichier en service peut être déplacé, pas effacé."""
    changes = a_remplacer(fichiers)
    if any(_empreinte_de(MORCEAUX / f["sha256"]) != f["sha256"] for f in changes.values()):
        raise OSError("morceau absent")
    connus = {(RACINE / x).resolve() for x in fichiers}
    de_trop = [x for x in INTERNE.rglob("*") if x.is_file() and MORCEAUX not in x.parents and x.resolve() not in connus]
    anciens = MORCEAUX / f"anciens-{time.time_ns()}"
    anciens.mkdir(parents=True)
    faits = []  # (fichier, ce qu'il y avait à sa place)
    try:
        for cible in [*(RACINE / x for x in changes), *de_trop]:
            avant = anciens / str(len(faits)) if cible.exists() else None
            if avant:
                _insister(os.replace, cible, avant)
            faits.append((cible, avant))
            if cible not in de_trop:
                cible.parent.mkdir(parents=True, exist_ok=True)
                _insister(shutil.copyfile, MORCEAUX / fichiers[cible.relative_to(RACINE).as_posix()]["sha256"], cible)
    except OSError:
        for cible, avant in reversed(faits):
            cible.unlink(missing_ok=True)
            if avant:
                _insister(os.replace, avant, cible)
        raise


def _installer(repondre):
    """Tout est déjà sur le PC. `repondre(erreur)` avant de fermer la fenêtre, qui attend la réponse."""
    import winreg

    import plateau

    try:
        annonce = lire_annonce((DOSSIER / ANNONCE).read_bytes())
    except OSError:
        return repondre(RATE)
    if _numeros(annonce["version"]) <= _numeros(VERSION):
        raise Refus
    fiche = json.dumps({"version": annonce["version"], "notes": annonce["notes"]})
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    if not (DOSSIER / LISTE).exists():
        fichier = DOSSIER / _installateur(annonce)
        if not conforme(fichier, annonce):
            return repondre(RATE)
        FICHE.write_text(fiche, "utf-8")
        # « /D= » doit être le dernier et sans guillemets : c'est ainsi que le lit l'installateur.
        subprocess.Popen(f'"{fichier}" /S /MAJ=1 /D={RACINE}', env=env, cwd=DOSSIER)
        return repondre("")
    fichiers = lire_liste((DOSSIER / LISTE).read_bytes(), annonce)
    if not plateau.arreter_autre():
        return repondre(OCCUPEE)
    FICHE.write_text(fiche, "utf-8")
    try:
        remplacer(fichiers)
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DESINSTALLATION, 0, winreg.KEY_SET_VALUE) as cle:
                winreg.SetValueEx(cle, "DisplayVersion", 0, winreg.REG_SZ, annonce["version"])
        except OSError:
            pass  # la liste des applis de Windows gardera l'ancien numéro
    except OSError:
        pass  # FICHE annonce une version que l'ancienne n'a pas : elle le dira en se rouvrant
    subprocess.Popen([RACINE / "Vigie.exe"], env=env, cwd=RACINE)


def servir(action, reponse):
    """Le programme à part. Lancé par _a_part()."""
    DOSSIER.mkdir(parents=True, exist_ok=True)
    dernier = 0

    def repondre(**r):
        with open(reponse, "w", encoding="utf-8") as f:
            json.dump(r, f)

    def avance(version, fait, total):
        nonlocal dernier
        if fait >= total or time.monotonic() - dernier > 0.1:
            dernier = time.monotonic()
            with open(os.path.join(os.path.dirname(reponse), "avance"), "w", encoding="utf-8") as f:
                f.write(f"{version} {fait} {total}")

    try:
        if action == "installer":
            _installer(lambda erreur: repondre(**({"erreur": erreur} if erreur else {})))
        elif action == "pieces":
            demarrage.finir_avec_la_fenetre()
            repondre(neuve=_reprendre_les_pieces())
        elif action == "moteur":
            import apo

            demarrage.finir_avec_la_fenetre()
            repondre(fichier=apo.telecharger(avance))
        elif action == "acces":
            import acces

            demarrage.finir_avec_la_fenetre()
            repondre(fait=acces.renouveler())
        else:
            demarrage.finir_avec_la_fenetre()
            annonce = _preparer(avance)
            repondre(**({k: annonce[k] for k in ("version", "notes")} if annonce else {}))
    except Refus:
        repondre(erreur=REFUSEE)
    except OSError:
        repondre(erreur=RATE)


if __name__ == "__main__":
    servir(*sys.argv[-2:])
