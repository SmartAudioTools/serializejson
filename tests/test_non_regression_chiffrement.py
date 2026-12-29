"""Non-régression du chiffrement age (W10, 29/12/2026)."""

import conftest  # noqa: F401  (module compilé chargé par chemin)
import pytest

from serializejson import _encryption


@pytest.fixture
def reglages_vides(monkeypatch):
    monkeypatch.setattr(_encryption, "_logn_par_cle", {})


def test_work_factor_au_defaut_retire_le_reglage(reglages_vides):
    # SEC-10 : revenir au coût par défaut ne laisse ni réglage ni mot de passe
    _encryption.work_factor("secret", 12)
    assert _encryption._logn_par_cle == {"secret": 12}
    _encryption.work_factor("secret", _encryption.LOGN_ECRITURE)
    assert _encryption._logn_par_cle == {}
    # au défaut d'emblée : rien n'est retenu
    _encryption.work_factor("autre", _encryption.LOGN_ECRITURE)
    assert _encryption._logn_par_cle == {}


def test_plafond_de_lecture_reste_celui_de_age():
    # SEC-10, piste retenue : 22 comme l'outil age (4 Gio de scrypt au pire,
    # refus vérifié avant tout calcul par le vecteur scrypt_work_factor_23)
    assert _encryption.LOGN_MAX == 22
    with pytest.raises(ValueError):
        _encryption.work_factor("secret", _encryption.LOGN_MAX + 1)
