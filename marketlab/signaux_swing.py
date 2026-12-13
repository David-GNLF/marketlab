"""Scanner « Swing H4 » : une notification quand un signal COMPLET se déclenche.

POURQUOI CE MODULE. Dav s'entraîne en démo sur XM avec une stratégie de
repli dans la tendance (H4). Les alertes de prix de XM ne savent surveiller
qu'un prix : elles sonnent quand le cours revient sur l'EMA 50, mais ne
voient ni la tendance, ni le RSI, ni la clôture. Ce module vérifie les TROIS
conditions à chaque passage de la veille et ne parle que lorsqu'elles sont
réunies, avec de quoi passer l'ordre : entrée, stop, objectif, taille.

LA RÈGLE, identique au rejeu montré à Dav (exemples du 13/12/2026) :
  ACHAT : EMA 50 > EMA 200 ; le RSI 14 repasse au-dessus de 40 ; puis, dans
          les 12 bougies H4 suivantes, la PREMIÈRE bougie qui clôture
          au-dessus de l'EMA 50 donne l'entrée.
  VENTE : miroir (EMA 50 < EMA 200 ; RSI repasse sous 60 ; clôture sous l'EMA 50).
  Stop = 2 x ATR 14 ; objectif = 2 fois la distance du stop.
Un seul et même code détecte les signaux du passé et celui du jour : le
scanner ne peut pas dire autre chose que ce que le rejeu a mesuré.

L'UNIVERS, choisi le 13/12/2026 sur la foi du rejeu sur 59 instruments :
forex, indices, or et pétrole. Les ACTIONS en sont exclues : c'est le seul
résultat stable des deux demi-périodes (perdantes les deux fois). Aucune
famille n'a montré d'avantage stable : ces signaux servent à s'entraîner en
démo et à être jugés, pas à être crus.

CE QUE CE MODULE NE FAIT PAS : il ne passe aucun ordre. Il informe.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from marketlab import config

SEUIL_ACHAT_RSI = 40.0
SEUIL_VENTE_RSI = 60.0
FENETRE_CONFIRMATION = 12          # bougies H4 après le croisement du RSI
MULT_STOP_ATR = 2.0
RATIO_OBJECTIF = 2.0               # objectif = 2 fois la distance du stop
RISQUE_DOLLARS = 10.0              # 1 % du compte démo de 1 000 $

UNIVERS = (list(config.UNIVERS.get("Forex", []))
           + list(config.UNIVERS.get("Indices", []))
           + ["GC=F", "CL=F"])

# Le nom du symbole chez XM, quand il est connu avec certitude. Pour les
# indices et les matières premières, les noms des CFD XM varient : on donne
# le nom en clair plutôt qu'un symbole deviné.
NOMS_XM = {"EURUSD=X": "EURUSD#", "GBPUSD=X": "GBPUSD#", "USDJPY=X": "USDJPY#",
           "USDCHF=X": "USDCHF#", "AUDUSD=X": "AUDUSD#", "USDCAD=X": "USDCAD#",
           "NZDUSD=X": "NZDUSD#"}

ETAT_PATH = config.DATA_DIR / "signaux_swing_etat.json"


# ------------------------------------------------------------------ calcul

def bougies_h4(df_1h: pd.DataFrame, quand: pd.Timestamp) -> pd.DataFrame:
    """Bougies H4 TERMINÉES à `quand`, avec EMA 50/200, RSI 14 et ATR 14.

    La dernière bougie en formation est retirée : un signal sur une bougie
    pas encore close changerait au passage suivant — exactement le faux
    signal qu'un scanner ne doit jamais envoyer.
    """
    d = df_1h.copy()
    d.index = pd.to_datetime(d.index)
    if d.index.tz is not None:
        d.index = d.index.tz_convert("UTC").tz_localize(None)
    o = d.resample("4h").agg({"open": "first", "high": "max",
                              "low": "min", "close": "last"}).dropna()
    o = o[o.index + pd.Timedelta(hours=4) <= quand]
    o["ema50"] = o["close"].ewm(span=50, adjust=False).mean()
    o["ema200"] = o["close"].ewm(span=200, adjust=False).mean()
    delta = o["close"].diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    perte = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    o["rsi"] = 100 - 100 / (1 + gain / perte.replace(0, np.nan))
    tr = pd.concat([o["high"] - o["low"],
                    (o["high"] - o["close"].shift()).abs(),
                    (o["low"] - o["close"].shift()).abs()], axis=1).max(axis=1)
    o["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    return o


def entrees(o: pd.DataFrame) -> list[tuple[int, str]]:
    """Toutes les entrées de la règle, (index de bougie, sens). Même
    algorithme que le rejeu : après un croisement du RSI, la PREMIÈRE
    clôture du bon côté de l'EMA 50 dans la fenêtre donne l'entrée."""
    res: list[tuple[int, str]] = []
    n = len(o)
    rsi, close = o["rsi"].to_numpy(), o["close"].to_numpy()
    e50, e200 = o["ema50"].to_numpy(), o["ema200"].to_numpy()
    i = 200                             # les EMA ont besoin de 200 bougies
    while i < n:
        sens = None
        if rsi[i - 1] < SEUIL_ACHAT_RSI <= rsi[i] and e50[i] > e200[i]:
            sens = "ACHAT"
        elif rsi[i - 1] > SEUIL_VENTE_RSI >= rsi[i] and e50[i] < e200[i]:
            sens = "VENTE"
        if sens is None:
            i += 1
            continue
        trouve = None
        for j in range(i, min(i + FENETRE_CONFIRMATION + 1, n)):
            if sens == "ACHAT" and close[j] > e50[j] > e200[j]:
                trouve = j
                break
            if sens == "VENTE" and close[j] < e50[j] < e200[j]:
                trouve = j
                break
        if trouve is None:
            i += 1
            continue
        res.append((trouve, sens))
        i = trouve + 1
    return res


def signal_du_jour(symbole: str, o: pd.DataFrame) -> dict | None:
    """Le signal porté par la DERNIÈRE bougie close, ou None."""
    if len(o) < 210:
        return None
    toutes = entrees(o)
    if not toutes or toutes[-1][0] != len(o) - 1:
        return None
    sens = toutes[-1][1]
    derniere = o.iloc[-1]
    prix, atr = float(derniere["close"]), float(derniere["atr"])
    s = 1 if sens == "ACHAT" else -1
    distance = MULT_STOP_ATR * atr
    return {
        "symbole": symbole, "sens": sens, "bougie": str(o.index[-1]),
        "entree": prix, "stop": prix - s * distance,
        "objectif": prix + s * RATIO_OBJECTIF * distance,
        "distance": distance, "rsi": float(derniere["rsi"]),
        "lots": taille_lots(symbole, prix, distance),
    }


def taille_lots(symbole: str, prix: float, distance: float) -> float | None:
    """Lots XM pour perdre RISQUE_DOLLARS au stop — forex seulement.

    1 lot = 100 000 unités de la devise de base. Si la devise de cotation est
    le dollar (EURUSD), la perte au stop vaut 100 000 × distance ; si le
    dollar est la devise de BASE (USDJPY), elle est en yens et se convertit
    en divisant par le cours. Pour les indices et matières premières, la
    taille de contrat XM varie : on ne la devine pas (None), le ticket XM
    affiche la perte au stop.
    """
    if not symbole.endswith("=X") or distance <= 0:
        return None
    paire = symbole[:6]
    if paire.endswith("USD"):
        par_lot = 100_000 * distance
    elif paire.startswith("USD"):
        par_lot = 100_000 * distance / prix
    else:
        return None
    lots = RISQUE_DOLLARS / par_lot
    return max(0.01, round(lots, 2))


def devises(symbole: str) -> set[str]:
    if symbole.endswith("=X"):
        return {symbole[:3], symbole[3:6]}
    return set()


# ------------------------------------------------------------------ message

def _format(x: float, symbole: str) -> str:
    dec = 3 if "JPY" in symbole else (2 if not symbole.endswith("=X") else 5)
    return f"{x:,.{dec}f}".replace(",", " ").replace(".", ",")


def message(sig: dict, autres: list[dict]) -> str:
    sym = sig["symbole"]
    nom = NOMS_XM.get(sym) or config.NOMS_ACTIFS.get(sym, sym)
    pip = 0.01 if "JPY" in sym else 0.0001
    lignes = [
        f"<b>Signal Swing H4 — {sig['sens']} {nom}</b>",
        f"Entrée ≈ {_format(sig['entree'], sym)} (clôture H4 du {sig['bougie'][:16]} UTC)",
        f"Stop {_format(sig['stop'], sym)} · Objectif {_format(sig['objectif'], sym)}",
    ]
    if sym.endswith("=X"):
        lignes.append(f"Stop à {sig['distance'] / pip:.0f} pips · taille "
                      f"≈ <b>{sig['lots']:.2f} lot</b> pour risquer "
                      f"{RISQUE_DOLLARS:.0f} $")
    else:
        lignes.append(f"Risque {RISQUE_DOLLARS:.0f} $ : régler la taille dans "
                      f"le ticket XM pour que la perte au stop fasse "
                      f"{RISQUE_DOLLARS:.0f} $")
    meme = [a for a in autres if devises(a["symbole"]) & devises(sym)]
    if meme:
        noms = ", ".join(f"{a['sens'].lower()} {a['symbole'][:6]}" for a in meme)
        lignes.append(f"⚠️ Même pari probable que : {noms} — partager le "
                      f"risque, ne pas le doubler")
    lignes.append("Compte démo : c'est vous qui passez l'ordre, après avoir "
                  "regardé le graphique.")
    return "\n".join(lignes)


# ------------------------------------------------------------------ passage

def _charger_etat() -> dict:
    try:
        return json.loads(ETAT_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def lire_h1(sym: str) -> pd.DataFrame:
    from marketlab.data import get_ohlcv
    return get_ohlcv(sym, interval="1h", lookback_days=120)


def signaux_courants(quand: pd.Timestamp | None = None,
                     lire=None) -> list[dict]:
    """Les signaux portés par la dernière bougie H4 close, tous instruments.

    Calculés UNE fois par passage et partagés : la notification et les
    robots Swing lisent la même liste, ils ne peuvent pas diverger.
    """
    quand = quand if quand is not None else pd.Timestamp.now("UTC").tz_localize(None)
    lire = lire or lire_h1
    courants: list[dict] = []
    for sym in UNIVERS:
        try:
            sig = signal_du_jour(sym, bougies_h4(lire(sym), quand))
        except Exception:
            continue                    # un instrument muet n'arrête pas le scan
        if sig is not None:
            courants.append(sig)
    return courants


def scanner(quand: pd.Timestamp | None = None, envoyer=None,
            lire=None, courants: list[dict] | None = None) -> list[dict]:
    """Un passage : détecte, notifie les signaux NOUVEAUX, mémorise.

    Une bougie H4 dure 4 heures et la veille repasse toutes les 15 minutes :
    sans mémoire, le même signal partirait 16 fois. L'état garde, par
    symbole, la dernière bougie déjà signalée.

    `quand`, `envoyer` et `lire` sont des paramètres pour les tests :
    jamais d'horloge cachée, jamais de réseau dans un test. `courants` évite
    de recalculer les signaux quand l'appelant les a déjà.
    """
    if envoyer is None:
        from marketlab import notify
        envoyer = notify.envoyer
    if courants is None:
        courants = signaux_courants(quand, lire)

    etat = _charger_etat()
    nouveaux = [s for s in courants if etat.get(s["symbole"]) != s["bougie"]]

    for sig in nouveaux:
        autres = [a for a in nouveaux if a is not sig]
        try:
            if envoyer(message(sig, autres), urgent=False):
                etat[sig["symbole"]] = sig["bougie"]
        except Exception:
            pass                        # non envoyé = non mémorisé : on retentera
    ETAT_PATH.parent.mkdir(parents=True, exist_ok=True)
    ETAT_PATH.write_text(json.dumps(etat, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    return nouveaux
