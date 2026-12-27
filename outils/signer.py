"""Signe une version de Vigie. La clé privée reste sur le PC de l'auteur : ni dans ce dossier, ni sur GitHub.

Sans elle, plus aucune mise à jour ne sera acceptée par les Vigie déjà installées : en garder une copie ailleurs.

    python outils/signer.py : crée la clé si elle n'existe pas, et affiche sa partie publique (CLE dans maj.py)
"""

import ctypes
import hashlib
import json
from pathlib import Path

COFFRE = Path.home() / ".vigie" / "signature.key"
_b = ctypes.WinDLL("bcrypt")


def _verifier(code):
    if code != 0:
        raise OSError(f"bcrypt : {code & 0xFFFFFFFF:08x}")


def _algorithme():
    a = ctypes.c_void_p()
    _verifier(_b.BCryptOpenAlgorithmProvider(ctypes.byref(a), ctypes.c_wchar_p("ECDSA_P256"), None, 0))
    return a


def _exporter(cle, genre):
    tampon, taille = ctypes.create_string_buffer(200), ctypes.c_ulong()
    _verifier(_b.BCryptExportKey(cle, None, ctypes.c_wchar_p(genre), tampon, len(tampon), ctypes.byref(taille), 0))
    return tampon.raw[: taille.value]


def creer():
    """(clé privée, clé publique)"""
    cle = ctypes.c_void_p()
    _verifier(_b.BCryptGenerateKeyPair(_algorithme(), ctypes.byref(cle), 256, 0))
    _verifier(_b.BCryptFinalizeKeyPair(cle, 0))
    return _exporter(cle, "ECCPRIVATEBLOB"), _exporter(cle, "ECCPUBLICBLOB")


def publique(privee):
    return b"ECS1" + privee[4:72]


def signer(contenu, privee):
    cle, signature, taille = ctypes.c_void_p(), ctypes.create_string_buffer(64), ctypes.c_ulong()
    _verifier(_b.BCryptImportKeyPair(_algorithme(), None, ctypes.c_wchar_p("ECCPRIVATEBLOB"), ctypes.byref(cle), privee, len(privee), 0))
    empreinte = hashlib.sha256(contenu).digest()
    _verifier(_b.BCryptSignHash(cle, None, empreinte, len(empreinte), signature, 64, ctypes.byref(taille), 0))
    return signature.raw


def annoncer(installateur, version, notes, privee, liste=None):
    """Le contenu de vigie.txt pour cet installateur ; `liste` : le contenu de fichiers.xz."""
    octets = Path(installateur).read_bytes()
    fiche = {"programme": "Vigie", "version": version, "taille": len(octets), "sha256": hashlib.sha256(octets).hexdigest(), "notes": notes}
    if liste:
        fiche["liste"] = hashlib.sha256(liste).hexdigest()
    contenu = json.dumps(fiche, ensure_ascii=False).encode()
    return signer(contenu, privee).hex().encode() + b"\n" + contenu


if __name__ == "__main__":
    if not COFFRE.exists():
        COFFRE.parent.mkdir(exist_ok=True)
        with open(COFFRE, "xb") as f:
            f.write(creer()[0])
        print(f"Clé créée : {COFFRE}. Gardes-en une copie ailleurs.")
    print(publique(COFFRE.read_bytes()).hex())
