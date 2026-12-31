#!/usr/bin/env python3
"""Allocation de référence (simulation, aucun argent réel).
BTC est l'actif principal. La part d'altcoins dépend de l'indice Alt Season (part des altcoins qui battent
BTC sur 90 jours) : < 25 % -> 10 % | 25-50 % -> 20 % | 50-75 % -> 40 % | >= 75 % -> 60 %.
Les altcoins retenus : liquides, en tendance positive (au-dessus des moyennes 50 et 100 j, en hausse sur 30 j,
et qui font mieux que BTC), les 5 mieux classés par le modèle. S'il y en a moins de 3 : tout reste en BTC.
Stop de référence : -12 % sur la poche d'altcoins.   Usage : python scripts/allocation.py data"""
import json, os, sys
import numpy as np, pandas as pd

D = sys.argv[1] if len(sys.argv) > 1 else "data"
H, COSTA, START, STOP = 20, 0.004, "2026-10-06", -12
BANDES = [(25, 10), (50, 20), (75, 40), (101, 60)]          # (borne haute de l'indice, % d'altcoins)
rj = lambda p, d=None: (json.load(open(p, encoding="utf-8")) if os.path.exists(p) else d)

def lire(f):
    df = pd.read_csv(f"{D}/history/{f}.csv", parse_dates=["date"]).set_index("date")
    return df["close"].astype(float), df["quote_volume"].astype(float)

uni = [u for u in rj(f"{D}/universe.json", {}).get("coins", []) if u.get("statut") == "ok"]
noms = {u["symbole"]: u["nom"] for u in uni}; C, V = {}, {}
for u in uni:
    try: C[u["symbole"]], V[u["symbole"]] = lire(u["fichier"].replace(".csv", ""))
    except Exception: pass
close, qv = pd.DataFrame(C).sort_index(), pd.DataFrame(V).sort_index()
btc, _ = lire("BTC"); btc = btc.reindex(close.index).ffill()
alts = [c for c in close.columns if c not in ("BTC", "ETH")]
sc = pd.read_csv(f"{D}/model/scores_history.csv", parse_dates=["date"]).pivot(index="date", columns="symbole", values="score")
S = rj(f"{D}/model/latest_scores.json"); dec = pd.Timestamp(S["date_donnees"]); last = btc.dropna().index.max()
prix_now = {c["symbole"]: c["prix"] for c in S["classement"]}

liq = qv[alts].rolling(30).mean() >= 2e6
r30, r90 = close.pct_change(30), close.pct_change(90); b30, b90 = btc.pct_change(30), btc.pct_change(90)
trend = (close > close.rolling(50).mean()) & (close > close.rolling(100).mean()) & (r30 > 0) & r30.sub(b30, axis=0).gt(0)
alt_idx = (r90[alts].sub(b90, axis=0) > 0).sum(axis=1) / r90[alts].notna().sum(axis=1) * 100

def poche(t):
    a = alt_idx.get(t, np.nan); cible = next(p for b, p in BANDES if a < b) if not np.isnan(a) else 0
    cand = [c for c in alts if liq.at[t, c] and trend.at[t, c] and t in sc.index and c in sc.columns and not np.isnan(sc.at[t, c])]
    picks = list(sc.loc[t, cand].nlargest(5).index) if len(cand) >= 3 else []
    return a, cible, picks, len(cand)

def ret(c, t0, t1):
    a, b = close.at[t0, c], close.at[t1, c]; return b / a - 1 if a > 0 and not np.isnan(a) and not np.isnan(b) else None

def perf(wa, picks, t0, t1):
    if not picks or wa == 0: return btc.at[t1] / btc.at[t0] - 1
    r = [x for x in (ret(c, t0, t1) for c in picks) if x is not None]
    return (1 - wa) * (btc.at[t1] / btc.at[t0] - 1) + wa * (np.mean(r) if r else 0) - COSTA * wa

dates = [t for t in pd.date_range(START, dec) if t in close.index]
Wt = {t: poche(t) for t in dates}
def poids(t):
    a, cible, picks, n = Wt[t]; return (cible / 100 if picks else 0.0), picks
E = [100.0, 100.0]; serie = [[START, 100.0, 100.0]]; t0 = dates[0]
while t0 in Wt:
    wa, picks = poids(t0); t_end = min(t0 + pd.Timedelta(days=H), last); b0 = list(E)
    for d in pd.date_range(t0 + pd.Timedelta(days=1), t_end):
        if d not in close.index: continue
        E = [b0[0] * (btc.at[d] / btc.at[t0]), b0[1] * (1 + perf(wa, picks, t0, d))]
        serie.append([d.date().isoformat(), round(E[0], 2), round(E[1], 2)])
    nt = t0 + pd.Timedelta(days=H)
    if nt > dec or nt not in Wt: break
    t0 = nt

a, cible, picks, ncand = Wt[dates[-1]]; wa, picks = poids(dates[-1])
motif = "ok" if picks else ("aucun_alt_en_tendance" if ncand < 3 else "ok")
tranche = "<25" if a < 25 else "25-50" if a < 50 else "50-75" if a < 75 else ">=75"
sel = [{"symbole": c, "nom": noms.get(c, c), "poids": round(cible / len(picks), 1), "score": int(sc.at[dates[-1], c]),
        "prix": prix_now.get(c), "stop": (round(prix_now[c] * (1 + STOP / 100), 6) if prix_now.get(c) else None)} for c in picks]
out = {"maj": last.date().isoformat(), "date_decision": dates[-1].date().isoformat(), "alt_index": round(float(a)), "tranche": tranche,
       "alts_cible_pct": cible, "alts_pct": cible if picks else 0, "btc_pct": 100 - (cible if picks else 0), "candidats": ncand,
       "motif": motif, "picks": sel, "stop_pct": STOP, "serie": serie, "depart": START, "bandes": BANDES}
t_now = dates[-1]
ma200 = btc.rolling(200).mean()
bok = bool(not np.isnan(ma200.at[t_now]) and btc.at[t_now] > ma200.at[t_now])
vol = float(np.log(btc).diff().rolling(30).std().at[t_now] * np.sqrt(365) * 100)
if (not bok) or vol >= 60: niveau, reserve, rpp = "prudent", 40, 1.0
elif vol < 35 and a >= 50: niveau, reserve, rpp = "offensif", 20, 2.0
else: niveau, reserve, rpp = "modere", 30, 1.5
raisons = ((["btc_sous_moy200"] if not bok else []) + (["vol_elevee"] if vol >= 60 else [])) if niveau == "prudent" else (["btc_sur_moy200", "vol_faible", "alt_forte"] if niveau == "offensif" else ["mixte"])
# --- BTC : stop montant de 25 % ; après une sortie, retour quand BTC repasse au-dessus de ses moyennes 50 et 200 j
STOP_BTC = 25
m50, m200b = btc.rolling(50).mean(), btc.rolling(200).mean()
inpos, peak, ex_i = True, float(btc.iloc[200]), None
for k in range(200, len(btc)):
    v = float(btc.iloc[k])
    if np.isnan(v): continue
    if inpos:
        peak = max(peak, v)
        if v <= peak * (1 - STOP_BTC / 100): inpos, ex_i = False, k
    elif v > m50.iloc[k] and v > m200b.iloc[k] and k - ex_i >= 5: inpos, peak = True, v
btc_info = {"etat": "investi" if inpos else "attente", "stop_pct": STOP_BTC, "prix": round(float(btc.iloc[-1])),
            "moy50": round(float(m50.iloc[-1])), "moy200": round(float(m200b.iloc[-1])),
            "pic": round(peak) if inpos else None, "stop": round(peak * (1 - STOP_BTC / 100)) if inpos else None,
            "derniere_sortie": (btc.index[ex_i].date().isoformat() if (ex_i is not None and not inpos) else None)}
investi = 100 - reserve; alts_g = round(investi * (cible if picks else 0) / 100); btc_g = (investi - alts_g) if inpos else 0
out.update({"niveau": niveau, "reserve_pct": reserve, "risque_par_position_pct": rpp, "raisons": raisons, "vol_btc_30j": round(vol),
            "btc_sup_moy200": bok, "btc": btc_info, "repartition": {"usdt": 100 - btc_g - alts_g, "btc": btc_g, "alts": alts_g}})
os.makedirs(f"{D}/allocation", exist_ok=True)
with open(f"{D}/allocation/allocation.json", "w", encoding="utf-8") as f: json.dump(out, f, ensure_ascii=False, indent=1)
print(f"indice alt season {a:.0f} % ({tranche}) -> cible {cible} % d'alts | candidats en tendance : {ncand} | motif : {motif}")
print(f"allocation : BTC {out['btc_pct']} % + alts {out['alts_pct']} % {[x['symbole'] for x in sel]}")
print(f"simulation depuis {START} : BTC {serie[-1][1]-100:+.1f} % | allocation {serie[-1][2]-100:+.1f} %")
