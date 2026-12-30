"""Chiffrement authentifié des documents : format age v1, mot de passe (scrypt).

Deux familles de preuves :
- les vecteurs de test OFFICIELS d'age (C2SP/CCTV, age/testdata), copiés dans
  tests/age_testdata et vérifiés ici à l'octet par leur sha git : c'est la
  preuve d'interopérabilité avec les autres implémentations (age, rage...) ;
- les tests d'API : aller-retour, altération de CHAQUE
  octet refusée, mauvais mot de passe, document chiffré lu sans clé, bornes
  des segments de 64 Kio, cache de scrypt.
"""

import hashlib
import io
import os
import re

import pytest
from pathlib import Path

import serializejson
from serializejson import _encryption
from serializejson import rapidjson

DOSSIER_VECTEURS = os.path.join(os.path.dirname(__file__), "age_testdata")

# sha git (blob) des vecteurs tels que publiés dans C2SP/CCTV : un vecteur qui
# ne correspond plus n'est plus le vecteur officiel, il ne prouve rien
SHA_OFFICIELS = {
    "scrypt": "57dd08f0e7b2312db772e8f24d786de3bb3da187",
    "armor_scrypt": "51e4092289f51de9efe2561be2b26885e50540ed",
    "scrypt_bad_tag": "b47512f0d17028b2b684b53248d07d3f5ce27d14",
    "scrypt_extra_argument": "3fa92ee932400a1646428ead4d88330775c1b4e2",
    "scrypt_long_file_key": "669c22257c94386469dff68ab80cb1152adf8856",
    "scrypt_no_match": "3d090e184d3eb69325430b9eebd2a5cc51ab1bd9",
    "scrypt_not_canonical_body": "65298afdcce6cf93b65003d1594c35a8e1076e79",
    "scrypt_salt_short": "a95f4608584930ff0805b2ba268f2b61c258e0e2",
    "scrypt_work_factor_23": "4d286beb1633f84968cc49dca4cfcaf714f75e93",
    "scrypt_work_factor_hex": "a1feca9aa4e54755b879c89c1e2041e7f1f24e74",
    "scrypt_work_factor_leading_zero_decimal":
        "303e2f97cfee62a79df29e2975a023729f6601b3",
}


def _lit_vecteur(nom):
    brut = open(os.path.join(DOSSIER_VECTEURS, nom), "rb").read()
    entete, corps = brut.split(b"\n\n", 1)
    champs = {}
    for ligne in entete.decode().split("\n"):
        cle, valeur = ligne.split(": ", 1)
        champs.setdefault(cle, valeur)
    return brut, champs, corps


@pytest.fixture(autouse=True)
def _scrypt_rapide(monkeypatch):
    # logN 18 (défaut d'écriture, celui de l'outil age) coûte ~1 s par
    # dérivation : les tests écrivent en logN 10 et repartent d'un cache vide
    monkeypatch.setattr(_encryption, "LOGN_ECRITURE", 10)
    monkeypatch.setattr(_encryption, "_logn_par_cle", {})
    # un dump chiffré vers un CHEMIN est asynchrone : son fil range l'en-tête
    # dans le cache d'écriture. Sans cette attente, l'insertion d'un dump d'un
    # test précédent tombe APRÈS le vidage et le cache n'est pas vide à
    # l'entrée (test_reecriture_sans_nouveau_scrypt comptait alors 0 scrypt au
    # lieu de 1, rouge intermittent sous charge).
    serializejson._attend_ecritures()
    _encryption._vide_caches()
    yield
    serializejson._attend_ecritures()
    _encryption._vide_caches()


# --- vecteurs officiels --------------------------------------------------------


def test_vecteurs_officiels_intacts():
    assert sorted(os.listdir(DOSSIER_VECTEURS)) == sorted(SHA_OFFICIELS)
    for nom, attendu in SHA_OFFICIELS.items():
        brut = open(os.path.join(DOSSIER_VECTEURS, nom), "rb").read()
        sha = hashlib.sha1(b"blob %d\0" % len(brut) + brut).hexdigest()
        assert sha == attendu, nom


@pytest.mark.parametrize("nom", sorted(SHA_OFFICIELS))
def test_vecteur_officiel(nom):
    _, champs, corps = _lit_vecteur(nom)
    if champs.get("armored") == "yes":
        corps = corps.decode("ascii")
    if champs["expect"] == "success":
        clair = _encryption.decrypt(corps, champs["passphrase"])
        assert hashlib.sha256(clair).hexdigest() == champs["payload"]
    else:
        with pytest.raises(_encryption.DecryptionError):
            _encryption.decrypt(corps, champs["passphrase"])


def test_facteur_de_travail_excessif_refuse_sans_calcul(monkeypatch):
    # un fichier piégé à logN 23+ ne doit pas faire calculer scrypt
    appels = []
    monkeypatch.setattr(_encryption, "_scrypt",
                        lambda *a: appels.append(a) or b"\0" * 32)
    _, champs, corps = _lit_vecteur("scrypt_work_factor_23")
    with pytest.raises(_encryption.DecryptionError):
        _encryption.decrypt(corps, champs["passphrase"])
    assert appels == []


# --- format écrit ---------------------------------------------------------------


def test_ecriture_conforme_au_format_age(monkeypatch):
    monkeypatch.setattr(_encryption, "LOGN_ECRITURE", 18)
    _encryption._vide_caches()
    chiffre = serializejson.dumpb({"a": 1}, encryption_key="secret")
    lignes = chiffre.split(b"\n")
    assert lignes[0] == b"age-encryption.org/v1"
    assert re.fullmatch(rb"-> scrypt [A-Za-z0-9+/]{22} 18", lignes[1])
    assert re.fullmatch(rb"[A-Za-z0-9+/]{43}", lignes[2])
    assert re.fullmatch(rb"--- [A-Za-z0-9+/]{43}", lignes[3])


def test_armure_conforme():
    armure = serializejson.dumps({"a": 1}, encryption_key="secret")
    assert isinstance(armure, str)
    lignes = armure.split("\n")
    assert lignes[0] == "-----BEGIN AGE ENCRYPTED FILE-----"
    assert lignes[-2] == "-----END AGE ENCRYPTED FILE-----"
    assert lignes[-1] == ""
    assert all(len(l) == 64 for l in lignes[1:-3])
    assert 0 < len(lignes[-3]) <= 64


@pytest.mark.parametrize("taille", [0, 1, 65535, 65536, 65537, 131072, 200000])
def test_segments_aux_bornes(taille):
    clair = os.urandom(taille)
    chiffre = _encryption.encrypt(clair, "secret")
    # 64 Kio pile = UN segment plein, le dernier ; 0 = un segment vide
    fin_entete = chiffre.index(b"\n--- ") + 49
    charge = len(chiffre) - fin_entete - 16
    segments = max(1, -(-taille // 65536))
    assert charge == taille + 16 * segments
    assert _encryption.decrypt(chiffre, "secret") == clair
    armure = _encryption.encrypt(clair, "secret", armor=True)
    assert _encryption.decrypt(armure, "secret") == clair


def test_segments_ne_peuvent_pas_etre_permutes_ni_retires():
    clair = os.urandom(3 * 65536 + 10)
    chiffre = bytearray(_encryption.encrypt(clair, "secret"))
    debut = chiffre.index(b"\n--- ") + 49 + 16
    s = 65536 + 16
    seg = [bytes(chiffre[debut + k * s:debut + (k + 1) * s]) for k in range(4)]
    tete = bytes(chiffre[:debut])
    for charge in (seg[1] + seg[0] + seg[2] + seg[3],  # permutés
                   seg[0] + seg[1] + seg[3],           # un retiré
                   seg[0] + seg[1] + seg[2],           # queue coupée
                   b"".join(seg) + seg[3]):            # queue rejouée
        with pytest.raises(_encryption.DecryptionError):
            _encryption.decrypt(tete + charge, "secret")


def test_dernier_segment_vide_refuse_apres_un_segment_plein():
    # la spec : le dernier segment n'est vide que s'il est le seul. Fabriqué
    # avec la VRAIE clé de flux (un écrivain fautif, pas un attaquant)
    clair = os.urandom(65536)
    chiffre = _encryption.encrypt(clair, "secret")
    debut = chiffre.index(b"\n--- ") + 49
    entete, nonce = chiffre[:debut], bytes(chiffre[debut:debut + 16])
    _, file_key = _encryption._entete_ecriture("secret")
    cle = _encryption._hkdf(file_key, nonce, b"payload")
    fautif = (entete + nonce
              + rapidjson._chacha20poly1305(cle, bytes(11) + b"\x00", clair, True)
              + rapidjson._chacha20poly1305(
                  cle, (1).to_bytes(11, "big") + b"\x01", b"", True))
    with pytest.raises(_encryption.DecryptionError):
        _encryption.decrypt(fautif, "secret")


# --- API ---------------------------------------------------------------------------

DOC = {"noms": ["alpha", "beta"], "valeurs": [1, 2.5, None],
       "octets": b"\x00\x01" * 100, "ensemble": {1, 2}}


def test_aller_retour_dumps_dumpb():
    armure = serializejson.dumps(DOC, encryption_key="secret")
    assert "valeurs" not in armure and "alpha" not in armure
    assert serializejson.loads(armure, encryption_key="secret") == DOC
    binaire = serializejson.dumpb(DOC, encryption_key="secret")
    assert binaire.startswith(b"age-encryption.org/v1\n")
    assert serializejson.loads(binaire, encryption_key="secret") == DOC


def test_aller_retour_fichier_sans_index(tmp_path):
    chemin = str(tmp_path / "doc.json")
    sidecar = str(tmp_path / ".doc.json")
    # un index laissé par un document EN CLAIR précédent décrirait sa
    # structure : il ne doit pas survivre à un dump chiffré
    serializejson.dump({"cle": list(range(5000))}, chemin, index="sidecar",
                       index_threshold=16)
    serializejson.wait_writes()
    assert os.path.exists(sidecar)
    serializejson.dump(DOC, chemin, encryption_key="secret")
    # dump vers un chemin : asynchrone ; l'index part APRÈS le renommage, un
    # échec laisse l'original avec le sien (DAT-17)
    serializejson.wait_writes()
    assert not os.path.exists(sidecar)
    brut = open(chemin, "rb").read()
    assert brut.startswith(b"age-encryption.org/v1\n")
    assert b"alpha" not in brut
    assert serializejson.load(chemin, encryption_key="secret") == DOC
    assert os.listdir(tmp_path) == ["doc.json"]


def test_aller_retour_flux():
    flux = io.BytesIO()
    serializejson.dump(DOC, flux, encryption_key="secret")
    flux.seek(0)
    assert serializejson.load(flux, encryption_key="secret") == DOC
    texte = io.StringIO()
    serializejson.dump(DOC, texte, encryption_key="secret")
    assert texte.getvalue().startswith("-----BEGIN AGE ENCRYPTED FILE-----")
    texte.seek(0)
    assert serializejson.load(texte, encryption_key="secret") == DOC


def test_encryption_in_base64(tmp_path):
    debut = b"-----BEGIN AGE ENCRYPTED FILE-----"
    # True : l'armure partout, octets et chemins compris
    armure = serializejson.dumpb(DOC, encryption_key="secret",
                                 encryption_in_base64=True)
    assert armure.startswith(debut)
    assert serializejson.loads(armure, encryption_key="secret") == DOC
    chemin = str(tmp_path / "doc.json")
    for mode in ("blocking", "fast_release"):
        serializejson.dump(DOC, chemin, encryption_key="secret",
                           encryption_in_base64=True, disk_write_mode=mode)
        serializejson.wait_writes()
        assert open(chemin, "rb").read().startswith(debut)
        assert serializejson.load(chemin, encryption_key="secret") == DOC
    flux = io.BytesIO()
    serializejson.Encoder(encryption_key="secret", encryption_in_base64=True
                          ).dump(DOC, flux, close=False)
    assert flux.getvalue().startswith(debut)
    # False : le binaire partout, et une erreur là où la sortie est du texte
    binaire = serializejson.dumpb(DOC, encryption_key="secret",
                                  encryption_in_base64=False)
    assert binaire.startswith(b"age-encryption.org/v1\n")
    with pytest.raises(ValueError, match="encryption_in_base64"):
        serializejson.dumps(DOC, encryption_key="secret",
                            encryption_in_base64=False)
    with pytest.raises(ValueError, match="encryption_in_base64"):
        serializejson.dump(DOC, io.StringIO(), encryption_key="secret",
                           encryption_in_base64=False)
    # sans clé, l'option ne change rien : du clair
    assert serializejson.dumps(DOC, encryption_in_base64=True) == \
        serializejson.dumps(DOC)


def test_armure_relue_depuis_un_fichier(tmp_path):
    chemin = tmp_path / "doc.age"
    chemin.write_text(serializejson.dumps(DOC, encryption_key="secret"))
    assert serializejson.load(str(chemin), encryption_key="secret") == DOC


def test_api_par_classes(tmp_path):
    encoder = serializejson.Encoder(encryption_key="secret")
    decoder = serializejson.Decoder(encryption_key="secret")
    assert decoder.loads(encoder.dumps(DOC)) == DOC
    assert decoder.loads(encoder.dumpb(DOC)) == DOC
    chemin = str(tmp_path / "doc.json")
    encoder.dump(DOC, chemin)
    assert decoder.load(chemin) == DOC
    # l'appel direct de l'encodeur ne doit JAMAIS rendre du clair en silence
    assert decoder.loads(encoder(DOC)) == DOC
    assert encoder(DOC).startswith(b"age-encryption.org/v1\n")


def test_sous_classe_d_encodeur_chiffre_aussi():
    class MonEncodeur(serializejson.Encoder):
        pass

    encoder = MonEncodeur(encryption_key="secret")
    assert isinstance(encoder, MonEncodeur)
    assert encoder(DOC).startswith(b"age-encryption.org/v1\n")
    assert MonEncodeur()(DOC).startswith(b"{")


def test_alteration_de_chaque_octet_refusee():
    binaire = serializejson.dumpb({"note": 12}, encryption_key="secret")
    for i in range(len(binaire)):
        for masque in (0x01, 0x80):
            altere = bytearray(binaire)
            altere[i] ^= masque
            with pytest.raises(_encryption.DecryptionError):
                serializejson.loads(bytes(altere), encryption_key="secret")


def test_troncature_refusee():
    binaire = serializejson.dumpb(DOC, encryption_key="secret")
    for n in range(len(binaire)):
        with pytest.raises(_encryption.DecryptionError):
            serializejson.loads(binaire[:n], encryption_key="secret")
    with pytest.raises(_encryption.DecryptionError):
        serializejson.loads(binaire + b"\0", encryption_key="secret")


def test_alteration_de_l_armure_refusee():
    armure = serializejson.dumps({"note": 12}, encryption_key="secret")
    debut = armure.index("\n") + 1
    fin = armure.index("\n-----END")
    for i in range(debut, fin):
        if armure[i] == "\n":
            continue
        remplacant = "A" if armure[i] != "A" else "B"
        with pytest.raises(_encryption.DecryptionError):
            serializejson.loads(armure[:i] + remplacant + armure[i + 1:],
                                encryption_key="secret")


def test_mauvais_mot_de_passe():
    binaire = serializejson.dumpb(DOC, encryption_key="secret")
    with pytest.raises(_encryption.DecryptionError, match="password"):
        serializejson.loads(binaire, encryption_key="Secret")


def test_document_chiffre_lu_sans_cle(tmp_path):
    armure = serializejson.dumps(DOC, encryption_key="secret")
    with pytest.raises(ValueError, match="encryption_key"):
        serializejson.loads(armure)
    with pytest.raises(ValueError, match="encryption_key"):
        serializejson.loads(armure.encode())
    chemin = str(tmp_path / "doc.json")
    serializejson.dump(DOC, chemin, encryption_key="secret")
    with pytest.raises(ValueError, match="encryption_key"):
        serializejson.load(chemin)
    with pytest.raises(ValueError, match="encryption_key"):
        for _ in serializejson.load(chemin, iterator=True):
            pass


class _Bombe:
    def __init__(self):
        self.x = 1

    def __setstate__(self, etat):
        raise RuntimeError("boum")


def test_erreur_de_lecture_avec_la_cle_non_masquee():
    # l'erreur d'un document déchiffré ne se fait pas passer pour une clé
    # manquante (SmartTeacher, 19/10/2026 : un plantage de __setstate__ lu
    # « this document is encrypted: pass its password »)
    armure = serializejson.dumps(_Bombe(), encryption_key="secret")
    with pytest.raises(RuntimeError, match="boum"):
        serializejson.loads(armure, encryption_key="secret",
                            authorized_classes=[_Bombe])


def test_cle_sur_document_en_clair():
    with pytest.raises(_encryption.DecryptionError, match="not encrypted"):
        serializejson.loads(serializejson.dumps(DOC), encryption_key="secret")


def test_voies_non_prises_en_charge(tmp_path):
    chemin = str(tmp_path / "liste.json")
    with pytest.raises(ValueError, match="encryption_key"):
        serializejson.append(1, chemin, encryption_key="secret")
    serializejson.dump([1, 2], chemin, encryption_key="secret")
    with pytest.raises(ValueError, match="encryption_key"):
        serializejson.load(chemin, iterator=True, encryption_key="secret")
    with pytest.raises(ValueError, match="encryption_key"):
        serializejson.load(chemin, path="root[0]", encryption_key="secret")
    with pytest.raises(ValueError, match="index"):
        serializejson.dump(DOC, chemin, index="sidecar",
                           encryption_key="secret")


def test_types_de_cle():
    with pytest.raises(TypeError):
        serializejson.dumpb(DOC, encryption_key=b"secret")
    with pytest.raises(ValueError):
        serializejson.dumpb(DOC, encryption_key="")


def test_reecriture_sans_nouveau_scrypt(monkeypatch):
    appels = []
    vrai = _encryption._scrypt

    def compte(*args):
        appels.append(args)
        return vrai(*args)

    monkeypatch.setattr(_encryption, "_scrypt", compte)
    a = serializejson.dumpb(DOC, encryption_key="secret")
    b = serializejson.dumpb(DOC, encryption_key="secret")
    assert serializejson.loads(a, encryption_key="secret") == DOC
    assert serializejson.loads(b, encryption_key="secret") == DOC
    assert len(appels) == 1
    # même en-tête, charges différentes (nonce de charge aléatoire)
    assert a != b
    serializejson.dumpb(DOC, encryption_key="autre")
    assert len(appels) == 2


def test_sel_impose_puis_relu():
    # un mot de passe dérivé du sel : le détenteur du secret maître relit le
    # sel en clair et en redérive le mot de passe
    sel = bytes(range(16))
    _encryption.prime("derive", sel)
    binaire = serializejson.dumpb(DOC, encryption_key="derive")
    armure = _encryption.encrypt(b"x", "derive", armor=True)
    assert _encryption.salt(binaire) == sel
    assert _encryption.salt(armure) == sel
    assert _encryption.salt(armure.encode()) == sel
    assert serializejson.loads(binaire, encryption_key="derive") == DOC
    # relu puis réécrit par un autre processus : le sel reste
    _encryption._vide_caches()
    assert serializejson.loads(binaire, encryption_key="derive") == DOC
    assert _encryption.salt(serializejson.dumpb(DOC, encryption_key="derive")) == sel
    # un autre mot de passe garde un sel aléatoire
    assert _encryption.salt(serializejson.dumpb(DOC, encryption_key="autre")) != sel
    with pytest.raises(ValueError):
        _encryption.prime("derive", b"court")
    with pytest.raises(_encryption.DecryptionError):
        _encryption.salt(b"en clair")


def test_sel_garde_quand_relu_a_un_autre_cout(monkeypatch):
    # écrit au coût 12 sous un sel imposé (un ancien fichier), relu puis réécrit
    # par un processus neuf qui écrit au coût 10 : le sel reste, sans quoi un
    # mot de passe dérivé du sel ne rouvrirait plus le fichier réécrit
    sel = bytes(range(16, 32))
    _encryption.work_factor("ancien", 12)
    _encryption.prime("ancien", sel)
    binaire = serializejson.dumpb(DOC, encryption_key="ancien")
    _encryption._vide_caches()
    _encryption._logn_par_cle.pop("ancien")
    monkeypatch.setattr(_encryption, "LOGN_ECRITURE", 10)
    assert serializejson.loads(binaire, encryption_key="ancien") == DOC
    reecrit = serializejson.dumpb(DOC, encryption_key="ancien")
    assert _encryption.salt(reecrit) == sel
    assert _encryption._stanza(reecrit[:_encryption._fin_entete(reecrit)[0] + 4])[1] == 10
    assert serializejson.loads(reecrit, encryption_key="ancien") == DOC


def test_entete_deja_authentifie_non_rouvert(monkeypatch):
    binaire = serializejson.dumpb(DOC, encryption_key="secret")
    appels = []
    vrai = _encryption._mac
    monkeypatch.setattr(_encryption, "_mac",
                        lambda *a: appels.append(a) or vrai(*a))
    assert serializejson.loads(binaire, encryption_key="secret") == DOC
    assert appels == []
    # le cache ne vaut que pour cet en-tête exact et ce mot de passe
    fin = binaire.index(b"\n", binaire.index(b"\n--- ") + 1)
    altere = bytearray(binaire)
    altere[fin - 1] ^= 0x01
    for donnees, cle in ((bytes(altere), "secret"), (binaire, "Secret")):
        with pytest.raises(_encryption.DecryptionError):
            serializejson.loads(donnees, encryption_key=cle)


def test_sans_cle_rien_ne_change():
    assert serializejson.dumpb(DOC) == serializejson.dumpb(
        DOC, encryption_key=None)
    assert serializejson.loads(serializejson.dumps(DOC),
                               encryption_key=None) == DOC


def test_dump_chiffre_asynchrone_puis_load(tmp_path):
    # comme en clair, dump vers un chemin rend la main avant le disque :
    # load, wait_writes et la lecture brute après wait voient le document
    chemin = str(tmp_path / "doc.json")
    docs = [{"n": i, "charge": "x" * (70000 + i)} for i in range(4)]
    for doc in docs:
        serializejson.dump(doc, chemin, encryption_key="secret")
    assert serializejson.load(chemin, encryption_key="secret") == docs[-1]
    serializejson.dump(docs[0], chemin, encryption_key="secret")
    serializejson.wait_writes()
    brut = open(chemin, "rb").read()
    assert serializejson.loads(brut, encryption_key="secret") == docs[0]


@pytest.mark.parametrize("ordre", ["chiffre_puis_clair", "clair_puis_chiffre",
                                   "chiffre_puis_chiffre"])
def test_dumps_successifs_meme_chemin_le_dernier_gagne(tmp_path, ordre):
    chemin = str(tmp_path / "doc.json")
    gros = {"liste": list(range(200000))}
    petit = {"dernier": True}
    premier, second = {
        "chiffre_puis_clair": ("secret", None),
        "clair_puis_chiffre": (None, "secret"),
        "chiffre_puis_chiffre": ("secret", "secret"),
    }[ordre]
    serializejson.dump(gros, chemin, encryption_key=premier)
    serializejson.dump(petit, chemin, encryption_key=second)
    serializejson.wait_writes()
    assert serializejson.load(chemin, encryption_key=second) == petit


def test_dump_chiffre_bloquant_est_synchrone(tmp_path):
    chemin = str(tmp_path / "doc.json")
    encodeur = serializejson.Encoder(encryption_key="secret",
                                     disk_write_mode="blocking")
    encodeur.dump(DOC, chemin)
    # aucune attente : le fichier est complet au retour de dump
    brut = open(chemin, "rb").read()
    assert serializejson.loads(brut, encryption_key="secret") == DOC


def test_dump_chiffre_erreur_d_ouverture_levee_par_dump(tmp_path):
    with pytest.raises(OSError):
        serializejson.dump(DOC, str(tmp_path / "absent" / "doc.json"),
                           encryption_key="secret")
    serializejson.wait_writes()  # rien de différé en échec


def test_scrypt_vecteur_rfc7914():
    # RFC 7914, § 12 : libsodium liée, primitive nue
    assert rapidjson._scrypt(b"password", b"NaCl", 1024, 8, 16, 64).hex() == (
        "fdbabe1c9d3472007856e7190d01e9fe7c6ad7cbc8237830e77376634b373162"
        "2eaf30d92e22a3886ff109279d9830dac727afb94a83ee6d8360cbdfa2cc0640")


def test_memes_octets_qu_une_implementation_independante(monkeypatch):
    # le fichier entier refait par une AUTRE implémentation (le paquet
    # cryptography, sur OpenSSL) à partir des mêmes aléas : identique à
    # l'octet, multi-segments et bornes de segment comprises
    aead = pytest.importorskip(
        "cryptography.hazmat.primitives.ciphers.aead").ChaCha20Poly1305
    Scrypt = pytest.importorskip(
        "cryptography.hazmat.primitives.kdf.scrypt").Scrypt
    monkeypatch.setattr(_encryption.os, "urandom", lambda n: bytes(range(n)))
    for n in (0, 1, 65536, 65537, 20 * 65536 + 3):
        _encryption._vide_caches()
        clair = bytes(i % 251 for i in range(n))
        chiffre = _encryption.encrypt(clair, "secret")
        sel = file_key = nonce = bytes(range(16))
        emballage = Scrypt(salt=b"age-encryption.org/v1/scrypt" + sel,
                           length=32, n=1 << 10, r=8, p=1).derive(b"secret")
        entete = (b"age-encryption.org/v1\n-> scrypt " + _encryption._b64(sel)
                  + b" 10\n" + _encryption._b64(
                      aead(emballage).encrypt(bytes(12), file_key, None))
                  + b"\n---")
        entete += b" " + _encryption._b64(
            _encryption._mac(file_key, entete)) + b"\n"
        flux = aead(_encryption._hkdf(file_key, nonce, b"payload"))
        nseg = max(1, -(-n // 65536))
        attendu = entete + nonce + b"".join(
            flux.encrypt(k.to_bytes(11, "big") + bytes([k == nseg - 1]),
                         clair[k * 65536:(k + 1) * 65536], None)
            for k in range(nseg))
        assert chiffre == attendu, n
        assert _encryption.decrypt(attendu, "secret") == clair



def test_work_factor_par_cle():
    """Une clé réglée par work_factor écrit son coût ; les autres gardent le défaut ; la relecture suit l'en-tête."""
    _encryption.work_factor("cle-legere", 4)
    leger = _encryption.encrypt(b"abc", "cle-legere")
    normal = _encryption.encrypt(b"abc", "autre-cle")
    assert _encryption._stanza(leger[:_encryption._fin_entete(leger)[0] + 4])[1] == 4
    assert _encryption._stanza(normal[:_encryption._fin_entete(normal)[0] + 4])[1] == 10
    _encryption._vide_caches()
    assert _encryption.decrypt(leger, "cle-legere") == b"abc"
    with pytest.raises(ValueError):
        _encryption.work_factor("cle-legere", _encryption.LOGN_MAX + 1)


def test_work_factor_relit_les_fichiers_ecrits_au_defaut(monkeypatch):
    """Un fichier écrit au coût par défaut (18, comme les pièces élève déjà déposées) s'ouvre encore une fois la clé
    réglée plus bas : le coût se lit dans l'en-tête, il n'est pas supposé."""
    monkeypatch.setattr(_encryption, "LOGN_ECRITURE", 18)
    ancien = _encryption.encrypt(b"copie", "cle-de-classe")
    _encryption._vide_caches()
    _encryption.work_factor("cle-de-classe", 14)
    assert _encryption.decrypt(ancien, "cle-de-classe") == b"copie"
    nouveau = _encryption.encrypt(b"copie", "cle-de-classe")
    assert _encryption._stanza(nouveau[:_encryption._fin_entete(nouveau)[0] + 4])[1] == 14
    assert _encryption.decrypt(nouveau, "cle-de-classe") == b"copie"


def test_work_factor_14_tient_en_16_mio():
    """La mémoire que prend une écriture à 14 : 16 Mio de scrypt (128 * 8 * 2**14), loin des 256 Mio du défaut,
    mesurée dans un processus neuf : pic de mémoire résidente (VmHWM) remis à zéro après l'import, qui a le sien."""
    import subprocess, sys, textwrap
    if not Path("/proc/self/clear_refs").exists():
        pytest.skip("VmHWM : Linux seulement")
    script = textwrap.dedent("""
        import sys
        sys.path.insert(0, %r)
        import conftest  # le module compilé que testent les autres tests
        from serializejson import _encryption
        def pic():
            return next(int(l.split()[1]) for l in open("/proc/self/status") if l.startswith("VmHWM"))
        open("/proc/self/clear_refs", "w").write("5")
        avant = pic()
        _encryption.work_factor("cle", %d)
        _encryption.encrypt(b"x", "cle")
        print(pic() - avant)
    """)
    ici = str(Path(__file__).resolve().parent)
    pics = {n: int(subprocess.run([sys.executable, "-c", script % (ici, n)], capture_output=True, text=True,
                                  check=True).stdout) / 1024 for n in (14, 18)}  # Mio
    assert 12 <= pics[14] <= 24, pics
    assert pics[18] >= 200, pics
