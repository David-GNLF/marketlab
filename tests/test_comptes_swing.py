"""Robots Swing H4 : la bonne taille, le bon stop, une seule fois par signal.

Tout est pur et hermétique : comptes en mémoire, bougies H1 fabriquées,
spread neutralisé (le relevé commité changerait les valeurs exactes). La
date est toujours passée en paramètre.
"""

import numpy as np
import pandas as pd
import pytest

from marketlab import comptes_swing as cs

T0 = pd.Timestamp("2026-12-15 08:00")


@pytest.fixture(autouse=True)
def _sans_spread(monkeypatch):
    monkeypatch.setattr(cs, "_spread_pct", lambda s: 0.0)


def _compte(solde=1000.0, positions=None):
    return {"nom": "t", "capital_initial": 1000.0, "solde": solde,
            "positions": positions or [], "historique": []}


def _h1(debut, closes, hauts=None, bas=None):
    idx = pd.date_range(debut, periods=len(closes), freq="1h")
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame({"open": c, "close": c,
                         "high": np.asarray(hauts, float) if hauts is not None else c,
                         "low": np.asarray(bas, float) if bas is not None else c},
                        index=idx)


# ------------------------------------------------------------------ ouverture

def test_taille_par_le_risque():
    c = _compte()
    e = cs.ouvrir(c, "EURUSD=X", "VENTE", 1.08, 0.0054, T0, "test")
    p = c["positions"][0]
    # 1 % de 1 000 $ = 10 $ ; stop à 0,5 % du prix -> 2 000 $ d'exposition,
    # levier 10 -> 200 $ de marge
    assert p["notionnel"] == pytest.approx(2000, rel=1e-3)
    assert p["marge"] == pytest.approx(200, rel=1e-3)
    assert p["sens"] == "short"
    assert p["stop"] == pytest.approx(1.0854) and p["objectif"] == pytest.approx(1.0692)
    assert "risque 10.00 $" in e
    assert c["solde"] == pytest.approx(800, rel=1e-3)


def test_meme_pari_dollar_a_moitie_risque():
    c = _compte()
    cs.ouvrir(c, "EURUSD=X", "VENTE", 1.08, 0.0054, T0, "a")       # achète le dollar
    e = cs.ouvrir(c, "USDJPY=X", "ACHAT", 160.0, 0.8, T0, "b")      # achète le dollar aussi
    assert "moitié" in e and "EURUSD" in e
    assert "risque 5." in e


def test_paris_opposes_pas_reduits():
    c = _compte()
    cs.ouvrir(c, "EURUSD=X", "ACHAT", 1.08, 0.0054, T0, "a")        # vend le dollar
    e = cs.ouvrir(c, "USDJPY=X", "ACHAT", 160.0, 0.8, T0, "b")      # achète le dollar
    assert "moitié" not in e


def test_une_position_par_instrument_et_plafond():
    c = _compte()
    cs.ouvrir(c, "EURUSD=X", "VENTE", 1.08, 0.0054, T0, "a")
    assert cs.ouvrir(c, "EURUSD=X", "VENTE", 1.07, 0.0054, T0, "b") is None
    for sym in ("^GSPC", "^NDX", "GC=F"):
        cs.ouvrir(c, sym, "ACHAT", 100.0, 1.0, T0, "x")
    assert "positions déjà ouvertes" in cs.ouvrir(c, "^FCHI", "ACHAT", 100.0, 1.0, T0, "y")


# ------------------------------------------------------------------ gestion

def test_stop_touche_et_prioritaire():
    c = _compte()
    cs.ouvrir(c, "EURUSD=X", "ACHAT", 1.08, 0.0054, T0, "a")
    # une heure touche le stop ET l'objectif : le stop est réputé premier
    h1 = {"EURUSD=X": _h1(T0, [1.08, 1.08], hauts=[1.08, 1.095], bas=[1.08, 1.074])}
    evts = cs.gerer(c, h1, T0 + pd.Timedelta(hours=3))
    assert "stop touché" in evts[0] and not c["positions"]
    assert c["historique"][0]["pnl"] == pytest.approx(-10, abs=0.1)


def test_objectif_rapporte_deux_r():
    c = _compte()
    cs.ouvrir(c, "EURUSD=X", "ACHAT", 1.08, 0.0054, T0, "a")
    h1 = {"EURUSD=X": _h1(T0, [1.08, 1.09], hauts=[1.08, 1.0915], bas=[1.08, 1.085])}
    evts = cs.gerer(c, h1, T0 + pd.Timedelta(hours=3))
    assert "objectif atteint" in evts[0]
    assert c["historique"][0]["pnl"] == pytest.approx(20, abs=0.1)


def test_les_bougies_d_avant_l_entree_sont_ignorees():
    c = _compte()
    cs.ouvrir(c, "EURUSD=X", "ACHAT", 1.08, 0.0054, T0, "a")
    # la veille de l'entrée, le cours était sous le futur stop : ça ne compte pas
    h1 = {"EURUSD=X": _h1(T0 - pd.Timedelta(hours=5), [1.07] * 5 + [1.08, 1.081])}
    assert cs.gerer(c, h1, T0 + pd.Timedelta(hours=2)) == []
    assert c["positions"]


def test_sortie_apres_dix_jours():
    c = _compte()
    cs.ouvrir(c, "EURUSD=X", "ACHAT", 1.08, 0.0054, T0, "a")
    h1 = {"EURUSD=X": _h1(T0, [1.081] * 3)}
    evts = cs.gerer(c, h1, T0 + pd.Timedelta(days=10, hours=1))
    assert "durée maximale" in evts[0]


# ------------------------------------------------------------------ passage

def _sig(sym="EURUSD=X", sens="VENTE", bougie="2026-12-15 04:00:00"):
    return {"symbole": sym, "sens": sens, "bougie": bougie, "entree": 1.08,
            "distance": 0.0054}


def test_direct_prend_le_signal_une_seule_fois():
    c = _compte()
    profil = cs.COMPTES["claudeswing"]
    h1 = {"EURUSD=X": _h1(T0 - pd.Timedelta(hours=2), [1.08, 1.08])}
    cs.traiter_compte(c, profil, [_sig()], h1, T0)
    cs.traiter_compte(c, profil, [_sig()], h1, T0 + pd.Timedelta(minutes=15))
    assert len(c["positions"]) == 1


def test_h1_attend_puis_entre_sur_confirmation():
    c = _compte()
    profil = cs.COMPTES["claudeswingH1"]
    # signal de vente : bougie H4 de 04 h, close à 08 h
    evts = cs.traiter_compte(c, profil, [_sig()], {}, T0)
    assert "EN ATTENTE" in evts[0] and not c["positions"]
    # 30 heures de baisse : clôture H1 sous l'EMA 20 et RSI < 50 dès 08 h
    h1 = {"EURUSD=X": _h1(T0 - pd.Timedelta(hours=30),
                          np.linspace(1.10, 1.08, 32))}
    evts = cs.traiter_compte(c, profil, [_sig()], h1, T0 + pd.Timedelta(hours=2))
    assert any("Confirmation H1 obtenue" in e for e in evts)
    assert c["positions"][0]["sens"] == "short" and not c["en_attente"]


def test_h1_abandonne_sans_confirmation():
    c = _compte()
    profil = cs.COMPTES["claudeswingH1"]
    cs.traiter_compte(c, profil, [_sig()], {}, T0)
    # 30 heures de HAUSSE : jamais de confirmation de vente
    h1 = {"EURUSD=X": _h1(T0 - pd.Timedelta(hours=30),
                          np.linspace(1.06, 1.08, 36))}
    evts = cs.traiter_compte(c, profil, [_sig()], h1, T0 + pd.Timedelta(hours=5))
    assert any("ABANDONNÉ" in e for e in evts) and not c["positions"]


def test_verrou_inexistant_hors_linux():
    # sous Windows (fcntl absent) ou sans fichier de verrou : jamais bloquant
    assert cs.publication_en_cours() in (False,)
