"""Refait ressources/casques.xz : ce qu'il faut corriger sur chaque casque mesuré en laboratoire, dix gains en dB.

À relancer de temps en temps, pour les nouveaux casques : python outils/casques.py
Mesures de Rtings.com, corrections calculées par AutoEq (Jaakko Pasanen, licence MIT : voir ressources/casques.txt).
"""

import json
import lzma
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "vigie"))

from egaliseur import BANDES, PLEIN  # noqa: E402

LISTE = "https://api.github.com/repos/jaakkopasanen/AutoEq/"
FICHIERS = "https://raw.githubusercontent.com/jaakkopasanen/AutoEq/master/results/Rtings/"
FIN = " FixedBandEQ.txt"


def prendre(adresse):
    for essai in range(3):
        try:
            with urllib.request.urlopen(adresse, timeout=30) as r:
                return r.read().decode("utf-8")
        except OSError:
            if essai == 2:
                raise


def lire(texte):
    """Les dix gains d'un fichier d'AutoEq, au demi-décibel près."""
    trouves = {int(f): float(g) for f, g in re.findall(r"Filter \d+: ON PK Fc (\d+) Hz Gain (-?[\d.]+) dB Q 1\.41", texte)}
    if tuple(trouves) != BANDES:
        raise ValueError(texte)
    return [max(-PLEIN, min(PLEIN, round(trouves[f] * 2) / 2)) for f in BANDES]


def main():
    chemins = []
    for dossier in json.loads(prendre(f"{LISTE}contents/results/Rtings")):
        if dossier["type"] == "dir":
            arbre = json.loads(prendre(f"{LISTE}git/trees/{dossier['sha']}?recursive=1"))
            if arbre["truncated"]:
                sys.exit(f"Liste incomplète : {dossier['name']}")
            chemins += [f"{dossier['name']}/{x['path']}" for x in arbre["tree"] if x["path"].endswith(FIN)]
    with ThreadPoolExecutor(16) as fils:
        textes = list(fils.map(lambda c: prendre(FICHIERS + quote(c)), chemins))
    noms = ["".join(x for x in c.rsplit("/", 1)[1].removesuffix(FIN) if x.isprintable()).strip() for c in chemins]
    casques = dict(sorted(zip(noms, map(lire, textes))))
    if len(casques) != len(chemins):
        sys.exit("Deux casques ont le même nom.")
    sortie = RACINE / "ressources" / "casques.xz"
    # Un petit dictionnaire : celui d'origine ferait prendre 64 Mo à Vigie, le temps de déplier.
    filtres = [{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME, "dict_size": 1 << 16}]
    sortie.write_bytes(lzma.compress(json.dumps(casques, ensure_ascii=False, separators=(",", ":")).encode(), filters=filtres))
    print(f"{len(casques)} casques, {sortie.stat().st_size / 1000:.0f} Ko")


if __name__ == "__main__":
    main()
