"""Les robots Swing H4 : ils prennent chaque signal du scanner à la place de Dav.

POURQUOI. Dav s'entraîne en démo mais ne sera pas toujours disponible quand un
signal tombe. Ces deux comptes virtuels MarketLab (1 000 $ chacun) prennent
TOUS les signaux, automatiquement, depuis la veille du VPS :
  « claudeswing »   entre dès le signal H4 (règle d'origine) ;
  « claudeswingH1 » attend la confirmation H1 (clôture du bon côté de
                     l'EMA 20 H1 avec RSI H1 du bon côté de 50, dans les
                     4 heures) — la variante qui a fait mieux dans le rejeu
                     du 13/12 (+0,10 R par trade contre +0,01), sans preuve.
Une variable de différence entre les deux : l'écart mesurera ce que vaut la
confirmation, sur des trades réels de la simulation.

CE NE SONT PAS DES ORDRES. Tout se passe dans les comptes virtuels de
MarketLab : aucun courtier, aucun argent.

RÈGLES ÉCRITES :
- taille par le RISQUE : 1 % de l'équité perdu si le stop est touché ;
  moitié si le trade reprend le MÊME pari qu'une position ouverte (même
  devise exposée dans le même sens — le 10/12, vendre EURUSD et GBPUSD,
  c'était acheter le dollar deux fois) ;
- 4 positions au plus, une seule par instrument ;
- stop à 2 ATR H4, objectif à 2 R ; sortie au bout de 10 jours sinon ;
- stops et objectifs vérifiés à CHAQUE passage de la veille sur les plus
  hauts et plus bas des bougies H1 écoulées (stop réputé premier si les
  deux sont touchés dans la même heure) ;
- prix d'exécution = dernière clôture H1 connue, spread mesuré compris.

LA COURSE AVEC LA PUBLICATION NOCTURNE. Le passage de 22 h UTC réécrit tous
les comptes. Si la veille écrivait au même moment, une des deux écritures
serait perdue. Pendant que la publication tient son verrou, les robots
passent leur tour : le signal sera encore « courant » au passage suivant.
"""

from __future__ import annotations

import io
import json

import numpy as np
import pandas as pd

from marketlab import config

CAPITAL = 1000.0
RISQUE_PCT = 1.0
MAX_POSITIONS = 4
DUREE_MAX = pd.Timedelta(days=10)
ATTENTE_H1 = pd.Timedelta(hours=4)
MISE_MIN = 10.0
# Les mêmes leviers que les robots à verdicts (doublés le 31/10/2026).
LEVIERS = {"Forex": 10, "Matières": 6, "Indices": 4}

COMPTES = {
    "claudeswing": {
        "confirmation_h1": False,
        "libelle": "Swing H4 — prend chaque signal à la clôture H4, risque "
                   "1 %, stop 2 ATR, objectif 2 R"},
    "claudeswingH1": {
        "confirmation_h1": True,
        "libelle": "Swing H4 confirmé H1 — mêmes signaux, entre seulement "
                   "après confirmation H1 dans les 4 h"},
}

VERROU_PUBLICATION = config.ROOT / ".verrou_publication"


def _maintenant(quand: pd.Timestamp) -> str:
    return quand.strftime("%Y-%m-%d %H:%M")


def classe(symbole: str) -> str:
    if symbole.endswith("=X"):
        return "Forex"
    if symbole.endswith("=F"):
        return "Matières"
    return "Indices"


def expositions(symbole: str, sens: str) -> dict[str, int]:
    """Devises exposées par un trade forex : acheter EURUSD = +EUR, −USD."""
    if not symbole.endswith("=X"):
        return {}
    s = 1 if sens == "ACHAT" else -1
    return {symbole[:3]: s, symbole[3:6]: -s}


def meme_pari(compte: dict, symbole: str, sens: str) -> str | None:
    """Le symbole d'une position ouverte qui expose une devise dans le même
    sens que le trade envisagé, ou None."""
    neuf = expositions(symbole, sens)
    for p in compte.get("positions", []):
        ancien = expositions(p["symbole"],
                             "ACHAT" if p["sens"] == "long" else "VENTE")
        if any(neuf.get(d) == s for d, s in ancien.items()):
            return p["symbole"]
    return None


def _spread_pct(symbole: str) -> float:
    try:
        from marketlab import couts
        return float(couts.spread_effectif(symbole)["spread_pct"])
    except Exception:
        return 0.01


def _base_risque(compte: dict) -> float:
    """Équité approchée sans cotation : solde + marges engagées."""
    return float(compte.get("solde", 0)) + sum(
        float(p.get("marge", 0)) for p in compte.get("positions", []))


# ------------------------------------------------------------------ ouverture

def ouvrir(compte: dict, symbole: str, sens: str, prix: float,
           distance: float, quand: pd.Timestamp, raison: str) -> str | None:
    """Ouvre une position dimensionnée par le risque. Renvoie l'événement,
    ou None si la position est refusée (le motif est journalisé)."""
    if any(p["symbole"] == symbole for p in compte.get("positions", [])):
        return None
    if len(compte.get("positions", [])) >= MAX_POSITIONS:
        return f"IGNORÉ {sens.lower()} {symbole} : {MAX_POSITIONS} positions déjà ouvertes"
    if distance <= 0 or prix <= 0:
        return None
    s = 1 if sens == "ACHAT" else -1
    risque = _base_risque(compte) * RISQUE_PCT / 100
    doublon = meme_pari(compte, symbole, sens)
    if doublon:
        risque /= 2
    notionnel = risque / (distance / prix)
    levier = LEVIERS.get(classe(symbole), 4)
    marge = round(notionnel / levier, 2)
    if marge > compte["solde"]:
        marge = round(compte["solde"] * 0.9, 2)
        notionnel = marge * levier
    if marge < MISE_MIN:
        return f"IGNORÉ {sens.lower()} {symbole} : marge disponible insuffisante"
    entree = prix * (1 + s * _spread_pct(symbole) / 200)   # demi-spread
    compte["solde"] -= marge
    compte.setdefault("positions", []).append({
        "id": f"sw{len(compte.get('historique', [])) + len(compte['positions'])}",
        "symbole": symbole, "sens": "long" if s == 1 else "short",
        "marge": marge, "levier": levier, "notionnel": round(notionnel, 2),
        "quantite": notionnel / entree, "prix_entree": entree,
        "stop": round(entree - s * distance, 6),
        "objectif": round(entree + s * 2 * distance, 6),
        "ouvert_le": _maintenant(quand), "verifie_jusqu_a": str(quand),
        "source": "swing", "raison": raison})
    txt = (f"OUVERT {sens.lower()} {symbole} @ {entree:.5g} — stop "
           f"{entree - s * distance:.5g}, objectif {entree + s * 2 * distance:.5g}, "
           f"risque {risque:.2f} $")
    if doublon:
        txt += f" (moitié : même pari que {doublon})"
    return txt


# ------------------------------------------------------------------ gestion

def _fermer(compte: dict, p: dict, sortie: float, quand: pd.Timestamp,
            motif: str) -> str:
    s = 1 if p["sens"] == "long" else -1
    sortie_nette = sortie * (1 - s * _spread_pct(p["symbole"]) / 200)
    pnl = (sortie_nette - p["prix_entree"]) * p["quantite"] * s
    compte["solde"] += max(0.0, p["marge"] + pnl)
    compte.setdefault("historique", []).append({
        "symbole": p["symbole"], "sens": p["sens"], "marge": p["marge"],
        "levier": p["levier"], "entree": p["prix_entree"],
        "sortie": round(sortie_nette, 6), "pnl": round(pnl, 2),
        "ouvert_le": p["ouvert_le"], "ferme_le": _maintenant(quand),
        "motif": motif})
    compte["positions"].remove(p)
    return f"FERMÉ {p['symbole']} ({motif}) : P&L {pnl:+.2f} $"


def gerer(compte: dict, h1: dict[str, pd.DataFrame],
          quand: pd.Timestamp) -> list[str]:
    """Stops, objectifs et durée maximale, sur les bougies H1 écoulées depuis
    le dernier contrôle de chaque position. Stop réputé premier."""
    evts: list[str] = []
    for p in list(compte.get("positions", [])):
        df = h1.get(p["symbole"])
        if df is None or df.empty:
            continue
        depuis = pd.Timestamp(p.get("verifie_jusqu_a") or p["ouvert_le"])
        fen = df[(df.index >= depuis) & (df.index + pd.Timedelta(hours=1) <= quand)]
        s = 1 if p["sens"] == "long" else -1
        ferme = False
        for t, b in fen.iterrows():
            if (s == 1 and b["low"] <= p["stop"]) or (s == -1 and b["high"] >= p["stop"]):
                evts.append(_fermer(compte, p, float(p["stop"]), quand, "stop touché"))
                ferme = True
                break
            if (s == 1 and b["high"] >= p["objectif"]) or (s == -1 and b["low"] <= p["objectif"]):
                evts.append(_fermer(compte, p, float(p["objectif"]), quand, "objectif atteint"))
                ferme = True
                break
        if ferme:
            continue
        if not fen.empty:
            p["verifie_jusqu_a"] = str(fen.index[-1] + pd.Timedelta(hours=1))
        if quand - pd.Timestamp(p["ouvert_le"]) >= DUREE_MAX and not df.empty:
            evts.append(_fermer(compte, p, float(df["close"].iloc[-1]), quand,
                                "durée maximale de 10 jours"))
    return evts


def confirmation_h1(df: pd.DataFrame, sens: str, depuis: pd.Timestamp,
                    quand: pd.Timestamp) -> tuple[pd.Timestamp, float] | None:
    """Première bougie H1 CLOSE après `depuis` qui confirme : clôture du bon
    côté de l'EMA 20 H1 et RSI 14 H1 du bon côté de 50."""
    d = df.copy()
    d["ema20"] = d["close"].ewm(span=20, adjust=False).mean()
    delta = d["close"].diff()
    g = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    pe = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    d["rsi"] = 100 - 100 / (1 + g / pe.replace(0, np.nan))
    fen = d[(d.index >= depuis) & (d.index + pd.Timedelta(hours=1) <= quand)]
    for t, b in fen.iterrows():
        if sens == "ACHAT" and b["close"] > b["ema20"] and b["rsi"] > 50:
            return t, float(b["close"])
        if sens == "VENTE" and b["close"] < b["ema20"] and b["rsi"] < 50:
            return t, float(b["close"])
    return None


# ------------------------------------------------------------------ un passage

def traiter_compte(compte: dict, profil: dict, courants: list[dict],
                   h1: dict[str, pd.DataFrame], quand: pd.Timestamp) -> list[str]:
    """Gère, puis prend les nouveaux signaux, pour UN compte. Pur : le compte
    est modifié en place, rien n'est lu ni écrit sur le réseau."""
    evts = gerer(compte, h1, quand)
    vus = compte.setdefault("signaux_traites", {})

    for sig in courants:
        sym = sig["symbole"]
        if vus.get(sym) == sig["bougie"]:
            continue
        vus[sym] = sig["bougie"]
        if profil["confirmation_h1"]:
            cloture = pd.Timestamp(sig["bougie"]) + pd.Timedelta(hours=4)
            compte.setdefault("en_attente", []).append({
                "symbole": sym, "sens": sig["sens"], "distance": sig["distance"],
                "depuis": str(cloture), "expire": str(cloture + ATTENTE_H1)})
            evts.append(f"EN ATTENTE {sig['sens'].lower()} {sym} : confirmation "
                        f"H1 attendue avant {(cloture + ATTENTE_H1):%d/%m %H:%M} UTC")
            continue
        df = h1.get(sym)
        prix = float(df["close"].iloc[-1]) if df is not None and not df.empty \
            else float(sig["entree"])
        e = ouvrir(compte, sym, sig["sens"], prix, sig["distance"], quand,
                   f"signal Swing H4 du {sig['bougie'][:16]} UTC")
        if e:
            evts.append(e)

    restants = []
    for att in compte.get("en_attente", []):
        df = h1.get(att["symbole"])
        conf = None
        if df is not None and not df.empty:
            conf = confirmation_h1(df, att["sens"], pd.Timestamp(att["depuis"]), quand)
        if conf is not None:
            t, prix = conf
            e = ouvrir(compte, att["symbole"], att["sens"], prix, att["distance"],
                       quand, f"signal Swing H4 confirmé en H1 ({t:%d/%m %H:%M} UTC)")
            if e:
                evts.append("Confirmation H1 obtenue — " + e)
        elif quand >= pd.Timestamp(att["expire"]):
            evts.append(f"ABANDONNÉ {att['sens'].lower()} {att['symbole']} : "
                        f"pas de confirmation H1 en 4 h")
        else:
            restants.append(att)
    compte["en_attente"] = restants
    # on ne garde la mémoire que des signaux récents
    if len(vus) > 100:
        compte["signaux_traites"] = dict(list(vus.items())[-60:])
    return evts


def publication_en_cours() -> bool:
    """Le passage nocturne tient-il son verrou ? (Linux seulement.)"""
    try:
        import fcntl
    except ImportError:
        return False
    if not VERROU_PUBLICATION.exists():
        return False
    with open(VERROU_PUBLICATION, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(f, fcntl.LOCK_UN)
    return False


def passage(courants: list[dict], quand: pd.Timestamp | None = None,
            lire=None, envoyer=None) -> list[str]:
    """Le passage de veille des deux robots : lit les comptes en FTPS, gère,
    prend les signaux, réécrit, notifie ce qui a bougé."""
    quand = quand if quand is not None else pd.Timestamp.now("UTC").tz_localize(None)
    if publication_en_cours():
        return ["publication nocturne en cours : les robots Swing passent leur tour"]
    from marketlab import ftps, signaux_swing
    lire = lire or signaux_swing.lire_h1

    cfg = ftps.charger_config()
    session = ftps._connecter(cfg)
    base = cfg["dossier_distant"].rstrip("/") + "/trading/comptes"
    tous: list[str] = []
    try:
        for nom, profil in COMPTES.items():
            t = io.BytesIO()
            try:
                session.retrbinary(f"RETR {base}/{nom}.json", t.write)
                compte = json.loads(t.getvalue().decode("utf-8"))
            except Exception:
                compte = {"nom": nom, "capital_initial": CAPITAL, "solde": CAPITAL,
                          "positions": [], "ordres": [], "historique": [],
                          "equity": [[_maintenant(quand), CAPITAL]],
                          "journal_robot": ["compte créé — " + profil["libelle"]],
                          "cree_le": _maintenant(quand)}
            symboles = ({p["symbole"] for p in compte.get("positions", [])}
                        | {a["symbole"] for a in compte.get("en_attente", [])}
                        | {s["symbole"] for s in courants})
            h1 = {}
            for sym in symboles:
                try:
                    d = lire(sym)
                    d.index = pd.to_datetime(d.index)
                    if d.index.tz is not None:
                        d.index = d.index.tz_convert("UTC").tz_localize(None)
                    h1[sym] = d
                except Exception:
                    continue
            evts = traiter_compte(compte, profil, courants, h1, quand)
            if evts:
                compte.setdefault("journal_robot", []).extend(
                    f"[{_maintenant(quand)}] {e}" for e in evts)
                compte["journal_robot"] = compte["journal_robot"][-60:]
            contenu = json.dumps(compte, ensure_ascii=False, indent=1).encode("utf-8")
            session.storbinary(f"STOR {base}/{nom}.json", io.BytesIO(contenu))
            tous += [f"{nom} — {e}" for e in evts]
    finally:
        try:
            session.quit()
        except Exception:
            session.close()

    a_dire = [e for e in tous if "EN ATTENTE" not in e]
    if a_dire:
        if envoyer is None:
            from marketlab import notify
            envoyer = notify.envoyer
        try:
            envoyer("<b>Robots Swing H4</b>\n" + "\n".join(f"• {e}" for e in a_dire),
                    urgent=False)
        except Exception:
            pass
    return tous
