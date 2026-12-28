"""L'accès complet, donné une seule fois et gardé quand le PC redémarre.

Windows demande son accord une fois. Vigie range alors une copie d'elle-même dans « Program Files », que les autres
programmes ne peuvent pas modifier, et une tâche planifiée lance cette copie, avec les droits du système, quand la fenêtre
en a besoin. Rien ne tourne le reste du temps, et la fenêtre reste sans droits.

N'importe quel programme de ce compte peut parler à la copie : elle ne fait donc que ce qui est dans ORDRES, et jamais ce qui
affaiblirait Windows (corrections.a_demander). Après une mise à jour, elle se remplace elle-même, une fois vérifiée la
signature de la nouvelle version.
"""

import ctypes
import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
import winreg
from pathlib import Path

import demarrage
import droits
from droits import _D, _H, _k

FAIT = 77  # code de fin : un programme qui n'a rien compris finit plutôt par 0 ou 1
ESSAI = "essai"
SYSTEME = "S-1-5-18"
# Qui peut lancer la tâche : le système, les administrateurs, et ce compte.
PERMIS = "D:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FRFX;;;{})"
# Qui peut modifier la copie : le système et les administrateurs. Les autres la lisent, même celui qui posséderait un de ses fichiers (OW).
PROTEGE = "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FRFX;;;BU)(A;OICI;FRFX;;;OW)"
# Ce qui ne sert qu'à la fenêtre, à internet ou aux mises à jour reste hors de la copie.
NOM_DE_COPIE = re.compile("[0-9a-f]{16}")
LAISSES = re.compile(r"_internal/(?:(?:_tcl_data|_tk_data|tcl8|maj)/.*|(?:tcl|tk|zlib|libcrypto|libssl)[^/]*\.dll|(?:_tkinter|_ssl|_hashlib)\.pyd|[^/]*\.(?:ico|xz|txt|wav))")
# Les modules que la copie exécute : tant qu'aucun ne change, une mise à jour la laisse telle quelle.
MODULES = "acces", "corrections", "demarrage", "droits", "materiel", "oublis", "programmes"
# Dans l'abri : la copie est prête, et c'est cet accord qui a mis le compte dans le groupe de ceux qui comptent les images.
PRETE, GROUPE = "prete", "groupe"
DEMANDE = "demandé"  # dans les réglages : la question a été posée
FICHE = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
<RegistrationInfo><Author>Vigie</Author><Description>Donne à Vigie ce que Windows réserve à l'administrateur. Ne démarre que si Vigie en a besoin. Pour l'enlever : dans Vigie, ouvre Paramètres, puis « Accès administrateur », tout en bas.</Description></RegistrationInfo>
<Principals><Principal id="A"><UserId>{compte}</UserId>{seance}</Principal></Principals>
<Settings><MultipleInstancesPolicy>Parallel</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><ExecutionTimeLimit>PT0S</ExecutionTimeLimit><Priority>5</Priority></Settings>
<Actions Context="A"><Exec><Command>"{programme}"</Command><Arguments>{options}</Arguments></Exec></Actions>
</Task>"""

for _fonction, *_arguments in ((_k.CreateDirectoryW, ctypes.c_wchar_p, ctypes.c_void_p), (_k.LocalFree, ctypes.c_void_p), (_k.MoveFileExW, ctypes.c_wchar_p, ctypes.c_wchar_p, _D), (_k.GetExitCodeProcess, _H, ctypes.c_void_p)):
    _fonction.argtypes = _arguments


# ---------------------------------------------------------------- comptes et dossiers


def en_texte(compte):
    """« S-1-5-21-… » d'un identifiant de compte."""
    return f"S-1-{int.from_bytes(compte[2:8], 'big')}-" + "-".join(map(str, struct.unpack(f"<{compte[1]}I", compte[8:])))


def en_octets(texte):
    autorite, *suite = map(int, texte.split("-")[2:])
    return struct.pack(f"<BB6s{len(suite)}I", 1, len(suite), autorite.to_bytes(6, "big"), *suite)


def _programmes():
    """« Program Files », d'après Windows : une variable d'environnement, ça se change."""
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion") as cle:
        return Path(winreg.QueryValueEx(cle, "ProgramFilesDir")[0])


def abri(identite, compte):
    """Le dossier protégé de ce compte. Chaque copie y a le sien : l'ancienne sert parfois encore quand la nouvelle arrive."""
    return _programmes() / identite / compte


def _tache(identite, compte):
    return f"{identite} {compte}"


def _creer(dossier):
    """Un dossier où seul l'administrateur écrit."""
    a, regle = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.c_void_p()
    if not a.ConvertStringSecurityDescriptorToSecurityDescriptorW(ctypes.c_wchar_p(PROTEGE), 1, ctypes.byref(regle), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not _k.CreateDirectoryW(str(dossier), struct.pack("<I4xQi4x", 24, regle.value, 0)) and ctypes.get_last_error() != 183:  # il y est déjà
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        _k.LocalFree(regle)


def _effacer(dossier, au_demarrage=False):
    """`au_demarrage` : ce qui sert encore partira au prochain démarrage du PC. Sinon, il attend la fois d'après."""
    for x in (*sorted(dossier.rglob("*"), reverse=True), dossier):
        try:
            x.rmdir() if x.is_dir() else x.unlink()
        except OSError:
            if au_demarrage:
                _k.MoveFileExW(str(x), None, 4)


# ---------------------------------------------------------------- tâches planifiées


class _Variante(ctypes.Structure):
    _fields_ = [("genre", ctypes.c_ushort), ("reserve", ctypes.c_ushort * 3), ("texte", ctypes.c_void_p), ("fin", ctypes.c_void_p)]


class Taches:
    """Celles de Windows, par leur interface COM : schtasks.exe ne sait pas leur passer un ordre."""

    def __enter__(self):
        self.aut, self.textes, self.objets = ctypes.WinDLL("oleaut32"), [], []
        self.aut.SysAllocString.restype = ctypes.c_void_p
        ole, com = ctypes.OleDLL("ole32"), ctypes.WinDLL("ole32")
        self.fermer = com.CoUninitialize if com.CoInitializeEx(None, 0) >= 0 else lambda: None  # sinon, ce fil s'en sert déjà autrement
        guids = []
        for x in ("{0F87369F-A4E5-4CFC-BD3E-73E6154572DD}", "{2FABA4C7-4DA9-4013-9697-20CC3FD40F85}"):  # TaskScheduler, ITaskService
            guids.append((ctypes.c_ubyte * 16)())
            ole.CLSIDFromString(ctypes.c_wchar_p(x), guids[-1])
        try:
            service = self._objet(lambda x: ole.CoCreateInstance(guids[0], None, 1, guids[1], x))
            self._appeler(service, 10, *(_Variante() for _ in range(4)))  # Connect : ce PC, ce compte
            self.dossier = self._objet(lambda x: self._appeler(service, 7, self._texte("\\"), x))  # GetFolder
        except OSError:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        for x in reversed(self.objets):
            self._appeler(x, 2, retour=ctypes.c_ulong)  # Release
        for x in self.textes:
            self.aut.SysFreeString(x)
        self.fermer()

    def _objet(self, donner):
        x = ctypes.pointer(ctypes.c_void_p())
        donner(x)
        self.objets.append(x.contents)
        return x.contents

    def _texte(self, x):
        self.textes.append(ctypes.c_void_p(self.aut.SysAllocString(ctypes.c_wchar_p(x))))
        return self.textes[-1]

    def _variante(self, x):
        return _Variante(genre=8, texte=self._texte(x).value)

    @staticmethod
    def _appeler(objet, rang, *arguments, retour=ctypes.HRESULT):
        table = ctypes.cast(ctypes.cast(objet, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        return ctypes.WINFUNCTYPE(retour, ctypes.c_void_p, *map(type, arguments))(table[rang])(objet, *arguments)

    def enregistrer(self, nom, fiche, permis, seance=5):
        """Crée la tâche, ou la remplace. `seance` : 5 pour le système, 3 pour le compte ouvert."""
        self._objet(lambda x: self._appeler(self.dossier, 16, self._texte(nom), self._texte(fiche), ctypes.c_long(6), _Variante(), _Variante(), ctypes.c_int(seance), self._variante(permis), x))

    def lancer(self, nom, ordre):
        tache = self._objet(lambda x: self._appeler(self.dossier, 13, self._texte(nom), x))
        self._objet(lambda x: self._appeler(tache, 12, self._variante(ordre), x))

    def supprimer(self, nom):
        self._appeler(self.dossier, 15, self._texte(nom), ctypes.c_long(0))


def ficher(programme, options="--acces $(Arg0)", compte=SYSTEME, seance="<RunLevel>HighestAvailable</RunLevel>"):
    """La tâche, telle que Windows la garde. Sans déclencheur : elle ne démarre que si on le lui demande."""
    programme, options = (str(x).replace("&", "&amp;").replace("<", "&lt;") for x in (programme, options))
    return FICHE.format(programme=programme, options=options, compte=compte, seance=seance)


# ---------------------------------------------------------------- ranger une copie


def utiles(dossier):
    """[chemin] de ce que la copie protégée prend dans une Vigie installée."""
    return sorted(x for y in Path(dossier).rglob("*") if y.is_file() and utile(x := y.relative_to(dossier).as_posix()))


def utile(chemin):
    return chemin == "Vigie.exe" or chemin.startswith("_internal/") and not LAISSES.fullmatch(chemin)


def empreinte(dossier):
    """Ce que cette Vigie ferait avec des droits : la même, c'est la même copie."""
    import hashlib

    h = hashlib.sha256()
    for x in utiles(dossier):
        fichier, module = Path(dossier, x), x.removeprefix("_internal/").removesuffix(".pyc")
        if not x.endswith(".pyc"):
            h.update(f"{x} {fichier.stat().st_size}\n".encode())
        elif module in MODULES:
            h.update(f"{x}\n".encode() + fichier.read_bytes())
    return h.hexdigest()


def installer(identite, compte, fichiers):
    """Avec les droits d'administrateur. Range une copie neuve, s'assure qu'elle démarre, puis crée la tâche qui la lance. `fichiers` : (chemin, contenu)."""
    chez = abri(identite, compte)
    copie = chez / f"{time.time_ns():016x}"
    for dossier in (chez.parent, chez, copie):
        _creer(dossier)
    try:
        for chemin, contenu in fichiers:
            cible = copie / chemin
            cible.parent.mkdir(parents=True, exist_ok=True)
            cible.write_bytes(contenu)
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        if subprocess.run([copie / "Vigie.exe", "--acces", ESSAI], env=env, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW).returncode != FAIT:
            raise OSError("la copie ne démarre pas")
        with Taches() as t:
            t.enregistrer(_tache(identite, compte), ficher(copie / "Vigie.exe"), PERMIS.format(compte))
    except BaseException:
        _effacer(copie)
        raise
    (chez / PRETE).touch()
    ranger(copie)


def ranger(copie):
    """Efface les copies d'avant celle-ci. Jamais une plus récente : elle est peut-être en train d'arriver."""
    for x in copie.parent.iterdir():
        if NOM_DE_COPIE.fullmatch(x.name) and x.name < copie.name:
            _effacer(x)


def autoriser_ici(identite):
    """Le programme que Windows lance avec l'accord de l'utilisateur, une seule fois."""
    if not re.fullmatch(r"Vigie\w{0,20}", identite):
        return 1
    compte, source = droits._identifiant_de_la_seance(), ici()
    installer(identite, en_texte(compte), ((x, (source / x).read_bytes()) for x in utiles(source)))
    if compte not in droits._membres():  # compter les images depuis la fenêtre : dès la prochaine ouverture de session
        try:
            droits.accorder("oui")
            (abri(identite, en_texte(compte)) / GROUPE).touch()
        except OSError:
            pass  # la copie les comptera
    return FAIT


# ---------------------------------------------------------------- la copie protégée


def _moi():
    """(copie, identité, compte) d'après l'endroit où elle est rangée : rien de ce qu'on lui envoie n'y change quelque chose."""
    copie = Path(sys.executable).parent
    identite, compte = copie.parent.parent.name, copie.parent.name
    if copie.parent != abri(identite, compte) or not NOM_DE_COPIE.fullmatch(copie.name):  # une Vigie ordinaire : elle effacerait autour d'elle
        raise OSError("ce n'est pas la copie protégée")
    return copie, identite, compte


def _mesures(lire, ecrire):
    import maj

    copie, identite, _ = _moi()
    droits.diffuser(ecrire, identite, lambda: {"version": maj.VERSION, "copie": empreinte(copie)})


def _pannes(lire, ecrire):
    droits.envoyer(ecrire, {"pannes": droits.pannes()})


def _corriger(lire, ecrire, *demandes):
    import corrections

    droits.seance = en_octets(_moi()[2])
    droits.envoyer(ecrire, {"code": corrections.servir(demandes, protegee=True)})


def _renouveler(lire, ecrire):
    """La fenêtre lui tend la nouvelle version, fichier par fichier. Elle n'en ouvre aucun elle-même, et n'écrit que ce qui est signé."""
    import maj

    def demander(chemin, limite):
        droits.envoyer(ecrire, {"envoie": chemin})
        taille = struct.unpack("<I", lire.read(4))[0]
        if taille > limite:
            raise maj.Refus
        return lire.read(taille)

    annonce = maj.lire_annonce(demander(maj.ANNONCE, maj.MO))
    if maj._numeros(annonce["version"]) <= maj._numeros(maj.VERSION):  # jamais de retour en arrière
        raise maj.Refus
    fichiers = maj.lire_liste(demander(maj.LISTE, maj.MO), annonce)

    def recus():
        for chemin, f in fichiers.items():
            if utile(chemin):
                contenu = demander(chemin, f["taille"])
                if maj._empreinte(contenu) != f["sha256"]:
                    raise maj.Refus
                yield chemin, contenu

    _, identite, compte = _moi()
    installer(identite, compte, recus())
    droits.envoyer(ecrire, {"fait": True})


def _retirer(lire, ecrire):
    copie, identite, compte = _moi()
    if (copie.parent / GROUPE).exists():
        droits.seance = en_octets(compte)
        droits.accorder("non")
    with Taches() as t:
        t.supprimer(_tache(identite, compte))
    (copie.parent / PRETE).unlink(missing_ok=True)
    droits.envoyer(ecrire, {"fait": True})
    _effacer(copie.parent, au_demarrage=True)
    try:
        copie.parent.parent.rmdir()
    except OSError:
        _k.MoveFileExW(str(copie.parent.parent), None, 4)  # sans effet s'il sert encore à un autre compte


ORDRES = {"mesures": _mesures, "pannes": _pannes, "corriger": _corriger, "renouveler": _renouveler, "retirer": _retirer}


def servir(mot):
    if mot == ESSAI:  # tout ce dont elle aura besoin est-il là ?
        import corrections  # noqa: F401
        import maj  # noqa: F401
        import programmes  # noqa: F401

        return FAIT
    import msvcrt

    nom, ordre, *reste = json.loads(bytes.fromhex(mot))
    if not all(isinstance(x, str) for x in (nom, ordre, *reste)) or not (tube := droits.rejoindre(nom)):
        return 1
    with os.fdopen(msvcrt.open_osfhandle(tube, 0), "rb") as lire, os.fdopen(os.dup(lire.fileno()), "wb", buffering=0) as ecrire:
        ranger(_moi()[0])
        ORDRES[ordre](lire, ecrire, *reste)  # inconnu : le tube se ferme, et la fenêtre n'attend pas
    return FAIT


def main(mots):
    """« --acces » et son ordre : la copie protégée. « --autoriser » et l'identité de Vigie : le programme qui la range."""
    try:
        return {"--acces": servir, "--autoriser": autoriser_ici}[mots[0]](mots[1])
    except Exception:
        return 1  # sans fenêtre, une erreur affichée resterait en mémoire sans que personne ne la voie


# ---------------------------------------------------------------- côté fenêtre

_garde = None
_a_jour = threading.Lock()  # pris dès le premier essai : un seul par ouverture de Vigie


def _compte():
    return en_texte(droits._mon_identifiant())


def ici():
    """Le dossier de Vigie à recopier, ou None : depuis ses sources, il faut l'avoir fabriquée."""
    import maj

    dossier = maj.RACINE if demarrage.INSTALLE else maj.RACINE / "build/sortie/Vigie"
    return dossier if (dossier / "_internal/acces.pyc").exists() else None


def garde():
    """L'accès complet est-il donné une fois pour toutes ?"""
    global _garde
    if _garde is None:
        _garde = (abri(demarrage.IDENTITE, _compte()) / PRETE).exists()
    return _garde


def annonce(phrase):
    """`phrase` prévient que Windows va demander son accord : inutile quand l'accès complet est gardé."""
    return "" if garde() else phrase


def autoriser(fenetre=None):
    """Demande à Windows son accord, une fois pour toutes. Renvoie "" ou la raison : droits.REFUSE, droits.ECHEC."""
    global _garde
    processus, raison = droits.lancer_en_administrateur(*droits._programme(f"--autoriser {demarrage.IDENTITE}", __file__), fenetre)
    if raison:
        return raison
    code = _D()
    fini = _k.WaitForSingleObject(processus, 120_000) == 0 and _k.GetExitCodeProcess(processus, ctypes.byref(code))
    _k.CloseHandle(processus)
    _garde = bool(fini and code.value == FAIT)
    return "" if _garde else droits.ECHEC


AVANT = """Windows va te demander ton accord, une seule fois. Réponds « Oui ».

Vigie pourra ainsi régler ton PC et voir ce qui ralentit tes jeux. Elle garde ton accord : elle ne te le redemandera plus, même quand ton PC redémarre.

Si tu réponds « Non », Vigie marche quand même, avec quelques mesures en moins."""


def a_demander(journal):
    """Vigie ne le demande d'elle-même qu'une fois : à la fin de l'installation, ou à l'ouverture pour ceux qui l'avaient déjà. Vrai cette fois-là, puis plus jamais."""
    if not ici() or garde() or journal.reglages().get("acces") == DEMANDE:
        return False
    journal.regler("acces", DEMANDE)
    return True


def a_l_installation(fenetre, journal):
    """`fenetre` : celle de l'installateur, pour rester devant."""
    if a_demander(journal):
        ctypes.windll.user32.MessageBoxW(_H(fenetre), AVANT, "Vigie", 0x40)
        autoriser(fenetre)


def retirer():
    """Rend à Windows ce qu'il avait accordé. Faux si la copie n'a pas répondu."""
    global _garde
    fait = bool(demander("retirer"))
    _garde = None  # à relire
    return fait


def lancer(nom, *ordre):
    with Taches() as t:
        t.lancer(_tache(demarrage.IDENTITE, _compte()), json.dumps([nom, *ordre]).encode().hex())


def demander(*ordre, limite_s=30, donner=None):
    """La réponse de la copie protégée, ou None si elle n'a pas pu. `donner(chemin)` : les fichiers qu'elle réclame avant de répondre."""
    global _garde
    import msvcrt

    nom, tube = droits.creer_tube()
    if not tube:
        return None
    partie = time.monotonic()
    try:
        lancer(nom, *ordre)
        if not droits.attendre_au_bout(tube, lambda: time.sleep(0.02) or time.monotonic() - partie < droits.LANCER_S):
            raise OSError("la copie ne vient pas")
    except OSError:
        _garde = False  # la tâche a disparu, ou un antivirus l'arrête : il reste l'accord de Windows à chaque fois
        _k.CloseHandle(tube)
        return None
    try:
        with os.fdopen(msvcrt.open_osfhandle(tube, 0), "rb") as lire, os.fdopen(os.dup(lire.fileno()), "wb") as ecrire:
            while _patienter(tube, partie + limite_s):
                r = json.loads(lire.readline())
                if "envoie" not in r:
                    return r
                contenu = donner(r["envoie"])
                ecrire.write(struct.pack("<I", len(contenu)) + contenu)
                ecrire.flush()
    except (OSError, ValueError):
        pass
    return None


def _patienter(tube, fin):
    """Vrai quand il y a quelque chose à lire ; faux si l'autre bout s'est fermé, ou s'il est trop tard."""
    pret = _D()
    while _k.PeekNamedPipe(tube, None, 0, None, ctypes.byref(pret), None):
        if pret.value:
            return True
        if time.monotonic() > fin:
            return False
        time.sleep(0.05)
    return False


# ---------------------------------------------------------------- après une mise à jour


def tenir_a_jour(x):
    """`x` : ce que la copie dit d'elle, {"version", "copie"}. Dépassée, elle se remplace avec les fichiers de cette version."""
    import maj

    source = ici()
    if source and maj._numeros(x["version"]) < maj._numeros(maj.VERSION) and x["copie"] != empreinte(source) and _a_jour.acquire(blocking=False):
        threading.Thread(target=maj._a_part, args=("acces", 120), daemon=True).start()


def renouveler():
    """Dans un programme à part (maj.py) : tend à la copie protégée les fichiers de cette version."""
    import maj

    source, signes = ici(), dict(zip((maj.ANNONCE, maj.LISTE), _signes()))
    r = demander("renouveler", limite_s=100, donner=lambda x: signes[x] if x in signes else (source / x).read_bytes())
    return bool(r and r.get("fait"))


def _signes():
    """(annonce, liste) signées de cette version : gardées de sa mise à jour, sinon reprises sur GitHub."""
    import maj

    dossier = maj.DOSSIER if demarrage.INSTALLE else maj.RACINE / "build/en-ligne"
    try:
        annonce, liste = ((dossier / x).read_bytes() for x in (maj.ANNONCE, maj.LISTE))
        lue = maj.lire_annonce(annonce)
        if lue["version"] == maj.VERSION and maj.lire_liste(liste, lue):
            return annonce, liste
    except (OSError, maj.Refus):
        pass  # celles d'une autre version, ou installée sans passer par une mise à jour
    return tuple(maj._telecharger(f"{maj._source()}/releases/download/v{maj.VERSION}/{x}", maj.MO) for x in (maj.ANNONCE, maj.LISTE))


if __name__ == "__main__":
    sys.exit(main(sys.argv[-2:]))
