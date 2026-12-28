"""Assemble pieces.xz, le petit catalogue de l'écran Composants : python outils/catalogue/assembler.py <dossier de BuildCores OpenDB> <pieces.xz>

Les fiches des pièces viennent de BuildCores OpenDB, une base libre refaite chaque jour ; les puissances et les prix, des
trois tables de ce dossier, tenues à la main. Cet outil n'est pas livré avec Vigie.

Ce qu'il annonce à la fin est à lire : les nouveautés qui n'ont encore ni puissance ni prix ne sont pas proposées à l'achat.

Data from BuildCores OpenDB (https://github.com/buildcores/buildcores-open-db), licensed under CC BY-NC-SA 4.0
(https://creativecommons.org/licenses/by-nc-sa/4.0/). Changes: keeps a few fields of processors, graphics cards and cases,
merges duplicates, shortens names, adds gaming performance estimates and French prices.
"""

import json
import lzma
import re
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parents[1] / "vigie"))

import pieces  # noqa: E402

CREDIT = "Data from BuildCores OpenDB (https://github.com/buildcores/buildcores-open-db), licensed under CC BY-NC-SA 4.0. Source release: {}. Changes: a few fields of processors, graphics cards and cases, duplicates merged, names shortened, performance estimates and French prices added."
SERVEURS = ("sTR5", "sTR4", "TR4", "sTRX4", "sWRX8", "G34", "LGA 1356", "SP3", "SP5", "SP6")
# Fins de noms de boîtiers qui ne disent que la forme ou la couleur.
FORME = re.compile(r"[\s,(\-/]+(?:e-?atx|xl[- ]atx|micro[- ]?atx|matx|m-atx|mini[- ]?itx|mini[- ]?dtx|atx|mid[- ]?tower|full[- ]?tower|mini[- ]?tower|super tower|desktop|with|w/|usb|tempered|acrylic|glass|computer case|pc case|gaming case|case|high airflow|for)\b.*$", re.I)
COULEURS = re.compile(r"[\s,(\-/&]+(?:black|white|gr[ae]y|silver|red|blue|green|pink|purple|orange|yellow|gold|matte|snow|noir|blanc|dark|light|jet|blackout|argb|rgb|tg|mesh|window(?:ed)?|edition)\)?$", re.I)


def lire_fiches(source, genre):
    def lire(f):
        try:
            return json.loads(f.read_bytes())
        except ValueError:
            return {}

    dossier = Path(source) / "open-db" / genre
    with ThreadPoolExecutor(8) as p:
        fiches = [x for x in p.map(lire, sorted(dossier.glob("*.json")), chunksize=50) if x.get("metadata", {}).get("name")]
    if len(fiches) < 300:
        sys.exit(f"{genre} : seulement {len(fiches)} fiches dans {dossier}")
    return fiches


def lire_table(nom):
    """[(rubrique, [colonnes])] d'une table de ce dossier."""
    lignes, rubrique = [], ""
    for x in (ICI / nom).read_text("utf-8").splitlines():
        if x.startswith("["):
            rubrique = x.strip("[] ")
        elif x.strip() and not x.startswith("#"):
            lignes.append((rubrique, [y.strip() for y in x.split(";")]))
    return lignes


def date_des_prix():
    dates = {m[1] for f in ("processeurs.txt", "cartes.txt", "divers.txt") if (m := re.search(r"Relevé le (\d{4}-\d\d-\d\d)", (ICI / f).read_text("utf-8")))}
    return min(dates)  # la plus ancienne : ne pas annoncer des prix plus frais qu'ils ne le sont


# ---------------------------------------------------------------- processeurs


def _premier(*valeurs):
    return next((x for x in valeurs if x), None)


def processeurs(fiches):
    """({nom: Cpu}, ce qui mérite un coup d'œil)."""
    tables = {}
    for prise, (nom, puissance, prix, *vendu) in lire_table("processeurs.txt"):
        if bool(prix) != (len(vendu) == 2):
            sys.exit(f"{nom} : un prix va avec une sortie et « avec » ou « sans » ventirad.")
        tables[pieces.nom_cpu(nom)] = nom, prise, float(puissance), int(prix) if prix else None, *(vendu or (None, None))
    mauvais = [(nom, x[0]) for nom, x in tables.items() if nom != x[0]]
    if mauvais:
        sys.exit(f"Noms à écrire autrement dans processeurs.txt : {mauvais}")
    groupes = defaultdict(list)
    for f in fiches:
        prise = (f.get("socket") or "").replace(" ", "")
        if prise and f.get("socket") not in SERVEURS:
            groupes[pieces.nom_cpu(f["metadata"]["name"])].append((prise, f))
    fiche_de = {}
    for nom, siennes in groupes.items():
        s = [f.get("specifications") or {} for _, f in siennes]
        coeurs = _premier(*((f.get("cores") or {}).get("total") for _, f in siennes))
        fiche_de[nom] = {
            "prise": Counter(p for p, _ in siennes).most_common(1)[0][0],
            "coeurs": coeurs or 4,
            "watts": int(_premier(*(x.get("tdp") for x in s)) or 65),
            "annee": _premier(*(f["metadata"].get("releaseYear") for _, f in siennes)) or 2015,
            "archi": _premier(*(f.get("microarchitecture") for _, f in siennes)) or "",
            "boost": _premier(*(((f.get("clocks") or {}).get("performance") or {}).get("boost") for _, f in siennes), *(((f.get("clocks") or {}).get("performance") or {}).get("base") for _, f in siennes)) or 0,
        }
    faits, remarques = {}, []
    for nom, (_, prise, puissance, prix, sortie, ventirad) in tables.items():
        f = fiche_de.get(nom)
        if not f:
            remarques.append(f"absent du catalogue libre : {nom}")
            f = {"prise": prise, "coeurs": 4, "watts": 65, "annee": 2015, "archi": "", "boost": 0}
            if prix:
                sys.exit(f"{nom} a un prix, mais aucune fiche : impossible de vérifier ce qui va avec.")
        elif f["prise"] != prise:
            sys.exit(f"{nom} : prise {f['prise']} dans le catalogue libre, {prise} dans processeurs.txt")
        faits[nom] = pieces.Cpu(nom, prise, f["coeurs"], f["watts"], ventirad == "avec", sortie, puissance, prix)
    connus = [(nom, fiche_de[nom]) for nom in tables if nom in fiche_de]
    for nom, f in fiche_de.items():
        if nom not in faits:
            faits[nom] = pieces.Cpu(nom, f["prise"], f["coeurs"], f["watts"], False, None, _voisin(nom, f, connus, faits), None)
            if f["annee"] >= datetime.now().year - 1 and f["prise"] in ("AM4", "AM5", "LGA1700", "LGA1851"):
                remarques.append(f"sans puissance ni prix : {nom} ({f['prise']}, {f['annee']})")
            elif f["prise"] not in {x[1] for x in tables.values()} and f["annee"] >= 2022:
                remarques.append(f"prise inconnue des tables : {nom} ({f['prise']}, {f['annee']})")
    return faits, remarques


def _voisin(nom, f, connus, faits):
    """Puissance estimée d'après le modèle connu qui lui ressemble le plus : même génération, avec ou sans grand cache."""
    x3d, puce = "X3D" in nom, re.search(r"\d(?:GE?|GT|H\w*)$", nom) is not None
    memes = [(n, g) for n, g in connus if g["archi"] == f["archi"] and f["archi"] and ("X3D" in n) == x3d and (re.search(r"\d(?:GE?|GT)$", n) is not None) == puce and g["boost"]]
    if not memes or not f["boost"]:
        return None
    n, g = min(memes, key=lambda y: (abs(y[1]["coeurs"] - f["coeurs"]), abs(y[1]["boost"] - f["boost"])))
    return round(faits[n].puissance * (f["boost"] / g["boost"]) ** 0.7 * min(1, f["coeurs"] / g["coeurs"]) ** 0.4, 1)


# ---------------------------------------------------------------- cartes graphiques


def cartes(fiches):
    """({(puce, Go): Gpu}, remarques)."""
    tables = {}
    for _, (nom, go, full_hd, qhd, watts, prix) in lire_table("cartes.txt"):
        tables[pieces.nom_gpu(nom), int(go)] = float(full_hd), float(qhd), int(watts), int(prix) if prix else None
    modeles = defaultdict(list)
    for f in fiches:
        if f.get("chipset") and f.get("memory"):
            modeles[pieces.nom_gpu(f["chipset"]), int(f["memory"])].append(f)
    faits, remarques = {}, []
    rang = {cle: i for i, cle in enumerate(tables)}  # l'ordre de cartes.txt : à puissance et prix égaux, Vigie propose la première
    for (nom, go), siennes in sorted(modeles.items(), key=lambda x: rang.get(x[0], len(rang))):
        longueurs = sorted(x for f in siennes if isinstance(x := f.get("length"), (int, float)) and 60 < x < 600)
        court = round(longueurs[len(longueurs) // 10]) if longueurs else None  # pas la plus courte : c'est souvent une fiche qui se trompe
        watts = Counter(int(x) for f in siennes if (x := f.get("tdp")) and 5 <= x <= 1000).most_common(1)
        full_hd, qhd, conseille, prix = tables.pop((nom, go), (None, None, None, None))
        faits[nom, go] = pieces.Gpu(nom, go, watts[0][0] if watts else None, conseille, court, full_hd, qhd, prix)
        annee = max((f["metadata"].get("releaseYear") or 0 for f in siennes), default=0)
        if full_hd is None and annee >= datetime.now().year - 1 and re.match(r"GeForce RTX|Radeon RX|Arc [A-Z]\d", nom):
            remarques.append(f"sans puissance ni prix : {nom} {go} Go ({annee})")
    for (nom, go), (full_hd, qhd, conseille, prix) in tables.items():
        if prix:
            sys.exit(f"{nom} {go} Go a un prix, mais aucune fiche dans le catalogue libre.")
        if go:
            remarques.append(f"absente du catalogue libre : {nom} {go} Go")
        faits[nom, go] = pieces.Gpu(nom, go, None, conseille or None, None, full_hd, qhd, None)
    return faits, remarques


# ---------------------------------------------------------------- boîtiers


def nom_de_boitier(brut, marque):
    x = re.sub(r"(?<=\w) - (?=\w)", " ", " ".join(re.sub(r"[®™\ufffd]", " ", brut).split()), count=1)  # « NZXT - H510 Flow »
    if marque and not x.lower().startswith(marque.lower()):
        x = f"{marque} {x}"
    debut = len(marque or "") + 2  # la marque, et au moins un mot
    m = FORME.search(x, debut)
    court = x[: m.start()] if m else x
    while (plus_court := COULEURS.sub("", court)) != court and len(plus_court) > debut:
        court = plus_court
    return court.strip(" -,/(")[:60].strip()


def boitiers(fiches):
    groupes = defaultdict(list)
    for f in fiches:
        nom = nom_de_boitier(f["metadata"]["name"], f["metadata"].get("manufacturer") or "")
        if len(nom) > 3 and nom.isprintable() and "|" not in nom:
            groupes[nom.lower()].append((nom, f))
    faits = []
    for siens in groupes.values():
        cartes_ = [x for _, f in siens if isinstance(x := f.get("max_video_card_length"), (int, float)) and 100 <= x <= 1000]
        ventirads = [x for _, f in siens if isinstance(x := f.get("max_cpu_cooler_height"), (int, float)) and 30 <= x <= 400]
        if cartes_ or ventirads:  # sinon, il n'apprend rien
            nom = Counter(n for n, _ in siens).most_common(1)[0][0]
            faits.append(pieces.Boitier(nom, round(min(cartes_)) if cartes_ else None, round(min(ventirads)) if ventirads else None))
    return sorted(faits, key=lambda x: x.nom.lower())


# ---------------------------------------------------------------- assemblage


def _ligne(genre, x):
    dire = lambda v: "" if v is None else str(int(v)) if isinstance(v, bool) or (isinstance(v, float) and v == int(v)) else str(v)
    return "|".join([genre, *map(dire, x)])


def assembler(source, commit, edition=None):
    """(octets de pieces.xz, remarques)."""
    noms_cpu, a = processeurs(lire_fiches(source, "CPU"))
    noms_gpu, b = cartes(lire_fiches(source, "GPU"))
    divers = [pieces.Piece(genre, cle, nom, int(prix)) for _, (genre, cle, nom, prix) in lire_table("divers.txt")]
    lignes = ["|".join((pieces.TITRE, pieces.FORMAT, edition or f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M}", date_des_prix(), commit[:12])), f"#|{CREDIT.format(commit)}"]
    lignes += [_ligne("c", x) for x in noms_cpu.values()] + [_ligne("g", x) for x in noms_gpu.values()] + [_ligne("p", x) for x in divers]
    lignes += [_ligne("b", x) for x in boitiers(lire_fiches(source, "PCCase"))]
    # Un dictionnaire de la taille du texte : à la lecture, Vigie n'a besoin que de cette mémoire-là.
    octets = lzma.compress("\n".join(lignes).encode(), filters=[{"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME, "dict_size": 1 << 18}])
    pieces.verifier(octets)  # Vigie saura le lire
    return octets, a + b


def main(source, sortie):
    commit = subprocess.run(["git", "-C", source, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    octets, remarques = assembler(source, commit)
    Path(sortie).write_bytes(octets)
    texte = pieces.deplier(octets)
    genres = Counter(x[:1] for x in texte.split("\n"))
    print(f"{sortie} : {len(octets) / 1000:.0f} Ko ({len(texte) / 1000:.0f} Ko déplié), {genres['c']} processeurs, {genres['g']} cartes graphiques, {genres['b']} boîtiers, {genres['p']} pièces à prix fixe")
    print("\n".join(remarques) or "Rien à signaler.")


if __name__ == "__main__":
    main(*sys.argv[1:3])
