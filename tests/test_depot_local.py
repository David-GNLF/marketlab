"""Publier sur place doit se comporter comme publier par FTPS."""

import ftplib
import io
import json
import os
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from marketlab import ftps


@pytest.fixture
def site(tmp_path, monkeypatch):
    """Un site en ligne, avec un compte réel, et un réglage « local »."""
    en_ligne = tmp_path / "serveur" / "public_html" / "marketlab"
    (en_ligne / "trading" / "comptes").mkdir(parents=True)
    (en_ligne / "trading" / "comptes" / "dav.json").write_text('{"solde": 1234}')
    reglage = tmp_path / "cpanel.json"
    reglage.write_text(json.dumps({
        "hote": "ftp.exemple.test", "utilisateur": "u", "mot_de_passe": "p",
        "dossier_distant": "/public_html/marketlab",
        "racine_locale": str(tmp_path / "serveur")}))
    monkeypatch.setattr(ftps, "CONFIG_PATH", reglage)

    def interdit(*a, **k):
        raise AssertionError("aucune connexion réseau en mode local")
    monkeypatch.setattr(ftps.ftplib, "FTP_TLS", interdit)
    return en_ligne


def test_publier_pose_les_fichiers_sans_toucher_aux_comptes(site, tmp_path):
    local = tmp_path / "site"
    (local / "donnees" / "titres").mkdir(parents=True)
    (local / "trading" / "comptes").mkdir(parents=True)
    (local / "donnees" / "meta.json").write_text('{"genere_le": "x"}')
    (local / "donnees" / "titres" / "ZW=F.json").write_text("{}")
    (local / "trading" / "comptes" / "dav.json").write_text('{"solde": 0}')
    bilan = ftps.publier(local, verbeux=False)
    assert bilan["echecs"] == {} and bilan["envoyes"] == 2
    assert bilan["destination"] == "local:/public_html/marketlab"
    assert (site / "donnees" / "titres" / "ZW=F.json").exists()
    assert json.loads((site / "trading/comptes/dav.json").read_text())["solde"] == 1234


def test_la_purge_garde_ce_que_le_site_utilise(site, tmp_path):
    local = tmp_path / "site"
    (local / "assets").mkdir(parents=True)
    (local / "assets" / "index-NEUF.js").write_text("neuf")
    (local / "index.html").write_text('<script src="assets/index-NEUF.js">')
    (site / "assets").mkdir()
    for nom, age in (("index-VIEUX.js", 90_000), ("index-PRECEDENT.js", 10_000)):
        f = site / "assets" / nom
        f.write_text(nom)
        os.utime(f, (f.stat().st_mtime - age,) * 2)
    bilan = ftps.publier(local, verbeux=False)
    assert bilan["purge"]["supprimes"] == ["index-VIEUX.js"]
    assert {p.name for p in (site / "assets").iterdir()} == {
        "index-NEUF.js", "index-PRECEDENT.js"}


def test_lire_puis_ecrire_un_compte(site):
    session = ftps._connecter(ftps.charger_config())
    t = io.BytesIO()
    session.retrbinary("RETR /public_html/marketlab/trading/comptes/dav.json", t.write)
    assert json.loads(t.getvalue()) == {"solde": 1234}
    session.storbinary("STOR /public_html/marketlab/trading/comptes/dav.json",
                       io.BytesIO(b'{"solde": 5}'))
    dossier = site / "trading" / "comptes"
    assert [p.name for p in dossier.iterdir()] == ["dav.json"]
    assert json.loads((dossier / "dav.json").read_text()) == {"solde": 5}


def test_un_fichier_absent_leve_la_meme_erreur_que_le_ftp(site):
    session = ftps._connecter(ftps.charger_config())
    with pytest.raises(ftplib.error_perm):
        session.retrbinary("RETR /public_html/marketlab/rien.json", print)
    with pytest.raises(ftplib.error_perm):
        list(session.mlsd("/public_html/marketlab/rien"))


def test_une_ecriture_interrompue_garde_l_ancien_fichier(site):
    class FluxCasse:
        def read(self, n):
            raise OSError("disque plein")
    session = ftps._connecter(ftps.charger_config())
    with pytest.raises(ftplib.error_perm):
        session.storbinary("STOR /public_html/marketlab/trading/comptes/dav.json",
                           FluxCasse())
    dossier = site / "trading" / "comptes"
    assert [p.name for p in dossier.iterdir()] == ["dav.json"]
    assert json.loads((dossier / "dav.json").read_text())["solde"] == 1234


def test_rien_hors_de_la_racine(site):
    session = ftps._connecter(ftps.charger_config())
    with pytest.raises(ftplib.error_perm, match="hors du dossier"):
        session.storbinary("STOR /../../etc/intrus", io.BytesIO(b"x"))


def test_un_site_absent_arrete_tout(site, tmp_path):
    """Sinon les robots repartiraient avec des comptes neufs."""
    site.rename(tmp_path / "ailleurs")
    with pytest.raises(FileNotFoundError):
        ftps._connecter(ftps.charger_config())
    assert not site.exists()


def test_sans_racine_locale_le_ftps_est_garde(site):
    cfg = json.loads(ftps.CONFIG_PATH.read_text())
    del cfg["racine_locale"]
    ftps.CONFIG_PATH.write_text(json.dumps(cfg))
    with pytest.raises(AssertionError, match="aucune connexion réseau"):
        ftps._connecter(ftps.charger_config())
