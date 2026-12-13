"""Scanner Swing H4 : la bonne bougie, une seule fois, avec la bonne taille.

Aucun réseau : les bougies sont fabriquées, l'envoi et la lecture sont
injectés, l'état vit dans tmp_path. Les dates sont passées en paramètre :
un test qui lit l'horloge finit par pourrir (leçon d'août 2026).
"""

import numpy as np
import pandas as pd
import pytest

from marketlab import signaux_swing as sw


@pytest.fixture(autouse=True)
def _etat_temporaire(tmp_path, monkeypatch):
    monkeypatch.setattr(sw, "ETAT_PATH", tmp_path / "etat.json")


def _cadre(n=220, sens="ACHAT", croisement=215, confirmation=217):
    """Bougies H4 avec indicateurs posés à la main : tendance établie, RSI
    qui croise le seuil à `croisement`, clôture du bon côté de l'EMA 50 à
    partir de `confirmation` seulement."""
    idx = pd.date_range("2026-11-01", periods=n, freq="4h")
    haut = sens == "ACHAT"
    o = pd.DataFrame(index=idx)
    o["ema50"] = 1.10 if haut else 1.00
    o["ema200"] = 1.00 if haut else 1.10
    o["atr"] = 0.003
    # avant la confirmation, la clôture est du MAUVAIS côté de l'EMA 50
    o["close"] = 1.09 if haut else 1.01
    o.iloc[confirmation:, o.columns.get_loc("close")] = 1.11 if haut else 0.99
    # le RSI reste loin du seuil, puis le croise une fois
    o["rsi"] = 35.0 if haut else 65.0
    o.iloc[croisement:, o.columns.get_loc("rsi")] = 45.0 if haut else 55.0
    o["open"] = o["high"] = o["low"] = o["close"]
    return o


# ------------------------------------------------------------------ la règle

def test_achat_sur_la_derniere_bougie():
    sig = sw.signal_du_jour("EURUSD=X", _cadre(confirmation=219))
    assert sig is not None and sig["sens"] == "ACHAT"
    assert sig["stop"] == pytest.approx(1.11 - 0.006)
    assert sig["objectif"] == pytest.approx(1.11 + 0.012)


def test_vente_en_miroir():
    sig = sw.signal_du_jour("EURUSD=X", _cadre(sens="VENTE", confirmation=219))
    assert sig is not None and sig["sens"] == "VENTE"
    assert sig["stop"] == pytest.approx(0.99 + 0.006)


def test_seule_la_premiere_cloture_donne_l_entree():
    # la confirmation a eu lieu AVANT la dernière bougie : le signal est
    # passé, le scanner ne doit pas le rejouer à chaque bougie suivante
    assert sw.signal_du_jour("EURUSD=X", _cadre(confirmation=217)) is None


def test_pas_de_signal_sans_tendance():
    o = _cadre(confirmation=219)
    o["ema200"] = 1.20                 # EMA 50 SOUS l'EMA 200 : pas d'achat
    assert sw.signal_du_jour("EURUSD=X", o) is None


def test_la_bougie_en_formation_est_ecartee():
    idx = pd.date_range("2026-12-14 00:00", periods=10, freq="1h")
    h1 = pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0,
                       "close": np.linspace(1.0, 1.1, 10)}, index=idx)
    # à 10 h, la bougie 08 h-12 h n'est pas close : seules 00 h et 04 h restent
    o = sw.bougies_h4(h1, pd.Timestamp("2026-12-14 10:00"))
    assert list(o.index.hour) == [0, 4]


# ------------------------------------------------------------------ la taille

def test_lots_paire_cotee_en_dollars():
    # 62 pips sur EURUSD : 1 lot perd 620 $, 10 $ de risque = 0,016 → 0,02
    assert sw.taille_lots("EURUSD=X", 1.08, 0.0062) == 0.02


def test_lots_dollar_en_base_converti():
    # 70 pips sur USDJPY à 160 : 1 lot perd 437,50 $ → 0,023 → 0,02
    assert sw.taille_lots("USDJPY=X", 160.0, 0.70) == 0.02


def test_lots_minimum_et_hors_forex():
    assert sw.taille_lots("EURUSD=X", 1.08, 0.05) == 0.01   # plancher XM
    assert sw.taille_lots("GC=F", 2400.0, 30.0) is None     # contrat non deviné


# ------------------------------------------------------------- le passage

def _sig(sym, bougie="2026-12-14 04:00:00", sens="VENTE"):
    return {"symbole": sym, "sens": sens, "bougie": bougie, "entree": 1.08,
            "stop": 1.086, "objectif": 1.068, "distance": 0.006, "rsi": 55.0,
            "lots": 0.02}


def test_un_signal_n_est_envoye_qu_une_fois(monkeypatch):
    monkeypatch.setattr(sw, "UNIVERS", ["EURUSD=X"])
    monkeypatch.setattr(sw, "bougies_h4", lambda df, quand: df)
    monkeypatch.setattr(sw, "signal_du_jour", lambda s, o: _sig(s))
    envois = []
    for _ in range(3):                  # trois passages de veille, même bougie
        sw.scanner(pd.Timestamp("2026-12-14 09:00"),
                   envoyer=lambda m, urgent=False: envois.append(m) or True,
                   lire=lambda s: pd.DataFrame())
    assert len(envois) == 1


def test_un_envoi_rate_sera_retente(monkeypatch):
    monkeypatch.setattr(sw, "UNIVERS", ["EURUSD=X"])
    monkeypatch.setattr(sw, "bougies_h4", lambda df, quand: df)
    monkeypatch.setattr(sw, "signal_du_jour", lambda s, o: _sig(s))
    sw.scanner(pd.Timestamp("2026-12-14 09:00"),
               envoyer=lambda m, urgent=False: False,
               lire=lambda s: pd.DataFrame())
    envois = []
    sw.scanner(pd.Timestamp("2026-12-14 09:15"),
               envoyer=lambda m, urgent=False: envois.append(m) or True,
               lire=lambda s: pd.DataFrame())
    assert len(envois) == 1


def test_un_instrument_en_panne_n_arrete_pas_le_scan(monkeypatch):
    monkeypatch.setattr(sw, "UNIVERS", ["MORT", "EURUSD=X"])
    monkeypatch.setattr(sw, "bougies_h4", lambda df, quand: df)
    monkeypatch.setattr(sw, "signal_du_jour", lambda s, o: _sig(s))

    def lire(s):
        if s == "MORT":
            raise RuntimeError("Yahoo muet")
        return pd.DataFrame()
    nouveaux = sw.scanner(pd.Timestamp("2026-12-14 09:00"),
                          envoyer=lambda m, urgent=False: True, lire=lire)
    assert [s["symbole"] for s in nouveaux] == ["EURUSD=X"]


def test_le_meme_pari_dollar_est_signale():
    vente_eur = _sig("EURUSD=X")
    vente_gbp = _sig("GBPUSD=X")
    texte = sw.message(vente_eur, [vente_gbp])
    assert "Même pari probable" in texte and "GBPUSD" in texte
    assert "0.02 lot" in texte or "0,02 lot" in texte
