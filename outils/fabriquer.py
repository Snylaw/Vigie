"""Fabrique l'installateur : python outils/fabriquer.py

    python outils/fabriquer.py --publier "Une nouveauté" "Une autre" : le signe et le met en ligne ; les Vigie installées le téléchargent dans la journée.

Ne jamais supprimer une ancienne version de GitHub : ses fichiers peuvent encore servir aux suivantes.

Demande PyInstaller et NSIS (celui de Tauri convient). Résultat dans dist/.
"""

import hashlib
import json
import lzma
import os
import py_compile
import shutil
import subprocess
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
sys.path.insert(0, str(RACINE / "vigie"))

import maj  # noqa: E402
import signer  # noqa: E402
import tester  # noqa: E402
from maj import VERSION  # noqa: E402

NOM = "Vigie"
# Sans numéro de version : le programme reste ainsi identique d'une version à l'autre, et n'est pas retéléchargé.
FICHE = f"""VSVersionInfo(
  ffi=FixedFileInfo(),
  kids=[StringFileInfo([StringTable('040c04b0', [StringStruct('FileDescription', '{NOM}'), StringStruct('ProductName', '{NOM}')])]),
        VarFileInfo([VarStruct('Translation', [1036, 1200])])])
"""
# Le code de Vigie est posé à côté du programme, un fichier par module : une mise à jour ne reprend que ceux qui ont changé.
RECETTE = """
a = Analysis([SOURCE + '/lanceur.py'], pathex=[SOURCE], hiddenimports=MODULES, datas=[(x, '.') for x in FICHIERS])
a.pure[:] = [x for x in a.pure if x[0] not in MODULES]
a.datas += [(m + '.pyc', SOURCE + '/' + m + '.pyc', 'DATA') for m in MODULES]
exe = EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name=NOM, console=False, upx=False, icon=FICHIERS[0], version=FICHE)
COLLECT(exe, a.binaries, a.datas, name=NOM, upx=False)
"""


# La copie protégée (acces.py) n'a pas de fenêtre : inutile d'en charger le code.
LANCEUR = """import sys

if sys.argv[1:2] == ["--acces"]:
    import os

    for x in ("APPDATA", "LOCALAPPDATA"):  # lancée par Windows lui-même : elle n'a pas toujours les dossiers d'un utilisateur
        os.environ.setdefault(x, os.environ["SystemRoot"])
    import acces

    sys.exit(acces.main(sys.argv[1:]))
if sys.argv[1:2] == ["--renvoi"]:  # lancé par partage.Partage
    import renvoi

    sys.exit(renvoi.servir(*sys.argv[2:]))
import surveille

surveille.main()
"""


def nsis():
    for chemin in (shutil.which("makensis"), Path(os.environ["LOCALAPPDATA"]) / "tauri/NSIS/makensis.exe", Path("C:/Program Files (x86)/NSIS/makensis.exe")):
        if chemin and Path(chemin).exists():
            return str(chemin)
    sys.exit("NSIS introuvable : https://nsis.sourceforge.io")


def preparer_source(dossier):
    """Copie et compile les modules de Vigie ; renvoie leurs noms."""
    shutil.rmtree(dossier, ignore_errors=True)
    dossier.mkdir(parents=True)
    fichiers = sorted((RACINE / "vigie").glob("*.py"))
    for x in fichiers:
        copie = dossier / x.name
        shutil.copyfile(x, copie)
        # Ni date ni chemin du PC dedans : même code, même fichier.
        py_compile.compile(copie, dossier / f"{x.stem}.pyc", dfile=copie.name, doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    (dossier / "lanceur.py").write_text(LANCEUR, "utf-8")
    return [x.stem for x in fichiers]


def main():
    os.chdir(RACINE)
    tests = tester.lancer()  # pendant la fabrication, pour gagner du temps
    travail = RACINE / "build"
    travail.mkdir(exist_ok=True)
    fiche = travail / "version.txt"
    fiche.write_text(FICHE, "utf-8")
    modules = preparer_source(travail / "source")
    valeurs = {"SOURCE": str(travail / "source"), "MODULES": modules, "FICHIERS": [str(RACINE / "ressources" / x) for x in ("icone.ico", "icone-panne.ico", "pieces.xz", "casques.xz", "casques.txt", "fini.wav", "cran.wav", "mot.wav", "clin.wav", "glisse.wav", "fusee.wav")], "NOM": NOM, "FICHE": str(fiche)}
    recette = travail / f"{NOM}.spec"
    recette.write_text("".join(f"{k} = {v!r}\n" for k, v in valeurs.items()) + RECETTE, "utf-8")
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", recette, "--noconfirm", "--clean", "--log-level", "WARN", "--workpath", travail, "--distpath", travail / "sortie"],
        check=True,
        env={**os.environ, "PYTHONHASHSEED": "0", "SOURCE_DATE_EPOCH": "1577836800"},  # deux fabrications identiques
    )
    if any([t.wait() for t in tests]):
        sys.exit("Des tests échouent : installateur non fabriqué.")
    sortie = RACINE / "dist" / f"{NOM}-{VERSION}-installation.exe"
    sortie.parent.mkdir(exist_ok=True)
    source = travail / "sortie" / NOM
    subprocess.run([nsis(), "/V2", "/INPUTCHARSET", "UTF8", f"/DVERSION={VERSION}", f"/DSOURCE={source}", f"/DSORTIE={sortie}", ICI / "installeur.nsi"], check=True)
    print(f"{sortie}  ({sortie.stat().st_size / 1e6:.1f} Mo)")
    return sortie


def lister(source, precedente, version):
    """(contenu de fichiers.xz, {nom du morceau: contenu}) ; `precedente` : la liste de la version d'avant."""
    connus = {f["sha256"]: f for f in precedente.values()}
    fichiers, morceaux = {}, {}
    for x in sorted(p for p in Path(source).rglob("*") if p.is_file()):
        octets = x.read_bytes()
        sha = hashlib.sha256(octets).hexdigest()
        if sha not in connus:
            # Première version à morceaux : tout le monde l'a par l'installateur, rien à mettre en ligne.
            comprime = lzma.compress(octets, preset=9) if precedente else b""
            connus[sha] = {"sha256": sha, "taille": len(octets), "poids": len(comprime), "version": version if precedente else ""}
            if precedente:
                morceaux[maj.nom_du_morceau(sha)] = comprime
        fichiers[x.relative_to(source).as_posix()] = connus[sha]
    return lzma.compress(json.dumps(fichiers, separators=(",", ":")).encode(), preset=9), morceaux


def liste_en_ligne():
    """Les fichiers de la dernière version publiée ; {} si elle est d'avant les morceaux."""
    annonce = maj.lire_annonce(maj._telecharger(f"{maj.PAGE}/releases/latest/download/{maj.ANNONCE}", maj.MO))
    if maj._numeros(annonce["version"]) >= maj._numeros(VERSION):
        sys.exit(f"La {annonce['version']} est déjà en ligne : monte VERSION, dans maj.py.")
    return maj.lire_liste(maj._telecharger(f"{maj.PAGE}/releases/download/v{annonce['version']}/{maj.LISTE}", maj.MO), annonce) if "liste" in annonce else {}


def deposer(installateur, precedente, notes, dossier):
    """Écrit dans `dossier` tout ce qu'une version met en ligne ; renvoie les fichiers."""
    shutil.rmtree(dossier, ignore_errors=True)
    dossier.mkdir(parents=True)
    liste, morceaux = lister(RACINE / "build/sortie" / NOM, precedente, VERSION)
    annonce = signer.annoncer(installateur, VERSION, notes, signer.COFFRE.read_bytes(), liste)
    if not maj.conforme(installateur, maj.lire_annonce(annonce)):
        sys.exit("Signature refusée : CLE, dans maj.py, ne correspond pas à la clé privée.")
    for nom, contenu in ((maj.LISTE, liste), (maj.ANNONCE, annonce), *morceaux.items()):
        (dossier / nom).write_bytes(contenu)
    shutil.copy(installateur, dossier)
    print(f"Mise à jour : {len(morceaux)} fichiers, {sum(map(len, morceaux.values())) / 1000:.0f} Ko" if precedente else "Première version à morceaux : par l'installateur.")
    return sorted(dossier.iterdir())


def publier(installateur, notes, precedente):
    depot, etiquette = maj.PAGE.removeprefix("https://github.com/"), f"v{VERSION}"
    fichiers = deposer(installateur, precedente, notes, RACINE / "build/en-ligne")
    texte = "\n".join(f"- {x}" for x in notes)
    # En brouillon d'abord : la version ne devient visible qu'une fois tous ses fichiers en ligne.
    subprocess.run(["gh", "release", "create", etiquette, *fichiers, "-R", depot, "--title", f"{NOM} {VERSION}", "--notes", texte, "--draft"], check=True)
    subprocess.run(["gh", "release", "edit", etiquette, "-R", depot, "--draft=false", "--latest"], check=True)


if __name__ == "__main__":
    if "--publier" in sys.argv[1:2] and not sys.argv[2:]:
        sys.exit("Donne au moins une nouveauté à annoncer.")
    avant = liste_en_ligne() if "--publier" in sys.argv[1:2] else None
    fait = main()
    if avant is not None:
        publier(fait, sys.argv[2:], avant)
