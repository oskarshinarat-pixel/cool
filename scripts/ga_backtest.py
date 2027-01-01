"""Steg 2 för förregistrering 7: dokumentets regler på enskilda S&P 500-aktier.
Hämtar dagliga kurser från Yahoo (sparas INTE i repot) och sparar bara månadsavkastning och sammanfattningar."""
import csv, json, math, os, sys, time
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta, date
import numpy as np
import pandas as pd

DATA, RES = "data", "results"
os.makedirs(RES, exist_ok=True)
P_START, P_END = "2011-06-01", "2026-01-10"
ENTRY_FROM, ENTRY_TO = "2012-01-01", "2025-12-31"
COST = 0.001
THRESHOLDS = [0.0, 0.5, 1.0]
STOPS = [0.10, 0.15, 0.20, None]
MAIN = (0.0, 0.15)
diag = {}


# ---------------------------------------------------------------- medlemskap
def load_members():
    rows = list(csv.DictReader(open(f"{DATA}/sp500_medlemskap.csv")))
    dates = [r["date"] for r in rows]; sets = [set(r["tickers"].split(",")) for r in rows]
    def members(d):
        i = bisect_right(dates, d) - 1
        return sets[i] if i >= 0 else set()
    first = {}
    for d, s in zip(dates, sets):
        if d < "2011-06-01": continue
        for t in s: first.setdefault(t, d)
    # en aktie som redan var med 2011-06 räknas från 2011-06-01
    base = members("2011-06-01")
    for t in base: first[t] = "2011-06-01"
    return members, first


# ---------------------------------------------------------------- intäkter -> kvartal -> överraskning
LATE_DAYS = 60   # tillägg 7a: en signal används inte om någon av dess siffror lämnades in mer än 60 dagar efter rapporten


def quarters_for(df):
    """df: rader för ett bolag. Returnerar sorterad lista [(slutdatum, intäkt, inlämningsdatum)] med tremånadersvärden.
    Tillägg 7a: för varje period används det först inlämnade värdet (point-in-time); taggordningen avgör bara
    mellan taggar som lämnades in samma dag. Inlämningsdatum för ett härlett fjärde kvartal = det senaste av delarna."""
    pri = {t: i for i, t in enumerate(["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                                       "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet",
                                       "SalesRevenueServicesNet", "RevenuesNetOfInterestExpense"])}
    df = df.assign(p=df["tag"].map(pri), s=pd.to_datetime(df["start"]), e=pd.to_datetime(df["end"]), f=pd.to_datetime(df["filed"]))
    df["dur"] = (df["e"] - df["s"]).dt.days
    df = df.sort_values(["s", "e", "f", "p"]).drop_duplicates(["s", "e"], keep="first")   # först inlämnade värdet
    q = {r.e: (float(r.val), r.f) for r in df[(df.dur >= 80) & (df.dur <= 100)].itertuples()}
    ytd9 = df[(df.dur >= 260) & (df.dur <= 285)]; ann = df[(df.dur >= 350) & (df.dur <= 380)]
    for a in ann.itertuples():
        if any(abs((a.e - e).days) <= 10 for e in q): continue
        m = ytd9[(abs((ytd9.s - a.s).dt.days) <= 5) & ((a.e - ytd9.e).dt.days.between(80, 100))]
        if len(m):
            q[a.e] = (float(a.val) - float(m.iloc[0].val), max(a.f, m.iloc[0].f)); continue
        inside = sorted([e for e in q if a.s < e <= a.e - timedelta(days=80)])
        if len(inside) == 3: q[a.e] = (float(a.val) - sum(q[e][0] for e in inside), max([a.f] + [q[e][1] for e in inside]))
    out = []
    for e in sorted(q):
        if out and (e - out[-1][0]).days < 45: continue
        out.append((e, q[e][0], q[e][1]))
    return out


def surprises(qs):
    """Jegadeesh-Livnat: förväntan = intäkt fyra kvartal tidigare + snitt av de 8 föregående årsförändringarna.
    Returnerar {slutdatum: (överraskning, senaste inlämningsdatum bland alla siffror som använts)}."""
    ends = [q[0] for q in qs]; vals = [q[1] for q in qs]
    filed = [q[2] if len(q) > 2 else pd.Timestamp("1900-01-01") for q in qs]; ch = {}
    for i, e in enumerate(ends):
        for j in range(i - 1, -1, -1):
            dd = (e - ends[j]).days
            if 350 <= dd <= 380: ch[i] = (vals[i] - vals[j], j); break
            if dd > 380: break
    out = {}
    for i in range(len(ends)):
        if i not in ch: continue
        prev = [k for k in range(i - 8, i) if k >= 0]
        if len(prev) < 8 or any(k not in ch for k in prev): continue
        if (ends[i] - ends[i - 8]).days > 8 * 92 + 40: continue          # kräver åtta kvartal i följd
        c = np.array([ch[k][0] for k in prev]); sd = c.std(ddof=1)
        if not np.isfinite(sd) or sd <= 0: continue
        expected = vals[ch[i][1]] + c.mean()
        used = {i, ch[i][1]} | set(prev) | {ch[k][1] for k in prev}
        out[ends[i]] = ((vals[i] - expected) / sd, max(filed[u] for u in used))
    return out


# ---------------------------------------------------------------- kurser
def _naive(sub):
    idx = pd.DatetimeIndex(sub.index)
    if idx.tz is not None: idx = idx.tz_convert("America/New_York").tz_localize(None)
    sub = sub.copy(); sub.index = idx.normalize()
    return sub[~sub.index.duplicated()]


def fetch_prices(tickers):
    px = {}
    try:
        import yfinance as yf
        for k in range(0, len(tickers), 40):
            batch = tickers[k:k + 40]
            for attempt in range(3):
                try:
                    d = yf.download(batch, start=P_START, end=P_END, auto_adjust=False, actions=False,
                                    group_by="ticker", threads=True, progress=False)
                    break
                except Exception as e:
                    d = None; time.sleep(5 * (attempt + 1))
            if d is None or d.empty: continue
            for t in batch:
                try:
                    sub = d[t] if isinstance(d.columns, pd.MultiIndex) else d
                    sub = sub[["Open", "Low", "Close", "Adj Close"]].dropna()
                    sub = _naive(sub)
                    if len(sub) > 20: px[t] = sub
                except Exception:
                    pass
            print(f"  kurser: {min(k + 40, len(tickers))}/{len(tickers)} hämtade, {len(px)} med data", flush=True)
            time.sleep(1)
    except ImportError:
        pass
    missing = [t for t in tickers if t not in px]
    if missing:
        import requests
        p1 = int(datetime(2011, 6, 1).timestamp()); p2 = int(datetime(2026, 1, 10).timestamp())
        for t in missing:
            try:
                r = requests.get(f"https://query2.finance.yahoo.com/v8/finance/chart/{t}?period1={p1}&period2={p2}"
                                 f"&interval=1d&events=div%2Csplit&includeAdjustedClose=true",
                                 headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
                if r.status_code != 200: continue
                res = r.json()["chart"]["result"][0]; q = res["indicators"]["quote"][0]
                idx = pd.to_datetime(res["timestamp"], unit="s", utc=True).tz_convert("America/New_York").normalize().tz_localize(None)
                sub = pd.DataFrame({"Open": q["open"], "Low": q["low"], "Close": q["close"],
                                    "Adj Close": res["indicators"]["adjclose"][0]["adjclose"]}, index=idx).dropna()
                if len(sub) > 20: px[t] = _naive(sub)
                time.sleep(0.3)
            except Exception:
                pass
    diag["kurser_saknas_helt"] = [t for t in tickers if t not in px]
    return px


# ---------------------------------------------------------------- simulering
def concentration(trades, cal_n, thr, stop, years):
    """Hur mycket av portföljens avkastning kommer från några få affärer? (redovisning, påverkar inget test)
    Bidrag per affär = summan av dess dagliga avkastning delad med antalet öppna positioner samma dag."""
    port, st, parts = simulate(trades, cal_n, thr, stop, keep=True)
    cnt = st.pop("_cnt"); contrib = np.array([float(np.sum(r / cnt[e:e + len(r)])) for e, r, _ in parts])
    tret = np.array([float(np.prod(1 + r) - 1) for _, r, _ in parts])
    order = np.argsort(-contrib); tot = float(contrib.sum()); n = len(contrib)
    share = lambda k: float(contrib[order[:k]].sum() / tot) if tot and k else None
    out = dict(affarer=n, summa_bidrag=tot, andel_fran_10_basta=share(10), andel_fran_basta_1pct=share(max(1, n // 100)),
               andel_fran_basta_5pct=share(max(1, n // 20)), andel_fran_basta_10pct=share(max(1, n // 10)),
               andel_forlustaffarer_bidrag=float(contrib[contrib < 0].sum() / tot) if tot else None,
               affarsavkastning_percentiler={p: float(np.percentile(tret, p)) for p in (1, 5, 25, 50, 75, 95, 99)},
               affarer_per_ar={}, vinstandel_per_ar={})
    ent = [years[e] for e, _, _ in parts]
    for y in sorted(set(ent)):
        m = np.array([x == y for x in ent]); out["affarer_per_ar"][y] = int(m.sum()); out["vinstandel_per_ar"][y] = float(np.mean(tret[m] > 0))
    drop1 = set(order[:max(1, n // 100)].tolist()); drop10 = set(order[:10].tolist())
    sel = [t for t in trades if t["s"] > thr]
    p_utan1, _ = simulate([t for i, t in enumerate(sel) if i not in drop1], cal_n, thr, stop)
    p_utan10, _ = simulate([t for i, t in enumerate(sel) if i not in drop10], cal_n, thr, stop)
    return out, p_utan1, p_utan10


def simulate(trades, cal_n, thr, stop, keep=False):
    ssum = np.zeros(cal_n); cnt = np.zeros(cal_n); n = stopped = 0; hold = []; tret = []; parts = []
    for tr in trades:
        if tr["s"] <= thr: continue
        e, x, O, L, C, AC = tr["e"], tr["x"], tr["O"], tr["L"], tr["C"], tr["AC"]
        P0 = O[0]; days = x - e + 1; r = np.empty(days)
        r[0] = C[0] / O[0] - 1
        if days > 1: r[1:] = AC[1:] / AC[:-1] - 1
        end = days - 1
        if stop is not None:
            sp = (1 - stop) * P0; hit = np.nonzero(L <= sp)[0]
            if len(hit):
                k = int(hit[0]); end = k
                r[k] = (sp / P0 - 1) if k == 0 else (min(O[k], sp) / C[k - 1] - 1)
                stopped += 1
        r = r[:end + 1].copy(); r[0] -= COST; r[-1] -= COST
        ssum[e:e + end + 1] += r; cnt[e:e + end + 1] += 1
        n += 1; hold.append(end + 1); tret.append(float(np.prod(1 + r) - 1))
        if keep: parts.append((e, r, tr["t"]))
    port = np.where(cnt > 0, ssum / np.maximum(cnt, 1), 0.0)
    stats = dict(affarer=n, andel_stoppade=stopped / n if n else None, snitt_innehav_dagar=float(np.mean(hold)) if hold else None,
                 snitt_affar=float(np.mean(tret)) if tret else None, median_affar=float(np.median(tret)) if tret else None,
                 andel_vinstaffarer=float(np.mean(np.array(tret) > 0)) if tret else None, snitt_antal_innehav=float(cnt[cnt > 0].mean()) if (cnt > 0).any() else None,
                 andel_innehav_under_10_dagar=float(np.mean(np.array(hold) < 10)) if hold else None)
    if keep:
        stats["_cnt"] = cnt
        return port, stats, parts
    return port, stats


def main():
    members, first = load_members()
    mp = list(csv.DictReader(open(f"{DATA}/sec_koppling.csv")))
    # en aktie per bolag (CIK): den som varit med längst
    by_cik = {}
    for r in mp:
        t, c = r["ticker"], int(r["cik"])
        if c not in by_cik or first.get(t, "9999") < first.get(by_cik[c], "9999"): by_cik[c] = t
    tick = {c: t for c, t in by_cik.items()}
    diag["bolag"] = len(tick)

    # rapporttider (tidszon: kontrolleras mot fördelningen av klockslag)
    ev = pd.read_csv(f"{DATA}/sec_8k_202.csv", dtype={"acceptance": str})
    ev["dt"] = pd.to_datetime(ev["acceptance"].str[:19], errors="coerce")
    ev = ev.dropna(subset=["dt"])
    h = ev["dt"].dt.hour
    utc_like = ((h >= 20) & (h <= 21)).mean() > ((h >= 16) & (h <= 17)).mean()
    if utc_like:
        ev["dt"] = ev["dt"].dt.tz_localize("UTC").dt.tz_convert("America/New_York").dt.tz_localize(None)
    diag["tidszon_tolkad_som"] = "UTC omräknad till New York" if utc_like else "New York-tid"
    evs = {c: sorted(g["dt"].tolist()) for c, g in ev.groupby("cik")}

    rev = pd.read_csv(f"{DATA}/sec_intakter.csv")
    surp = {}
    for c, g in rev.groupby("cik"):
        if c in tick:
            try: surp[c] = surprises(quarters_for(g))
            except Exception as e: diag.setdefault("intaktsfel", []).append(f"{c}: {type(e).__name__}")
    diag["bolag_med_overraskningar"] = sum(1 for v in surp.values() if v)

    # koppla kvartal -> första 8-K 2.02 efter kvartalsslut (inom 80 dagar)
    reports = {}; late = 0
    for c, s in surp.items():
        E = evs.get(c, []); used = set(); lst = []
        for qend, (val, fmax) in sorted(s.items()):
            k = bisect_right(E, qend + timedelta(days=1))
            while k < len(E) and E[k] in used: k += 1
            if k < len(E) and (E[k] - qend).days <= 80:
                used.add(E[k])
                if (fmax - E[k]).days > LATE_DAYS: late += 1; continue      # siffran fanns inte vid rapporten
                lst.append((E[k], val))
        # nästa rapport = nästa 8-K 2.02 över huvud taget (även om kvartalet saknar överraskning)
        reports[c] = (lst, E)
    diag["kopplade_rapporter"] = sum(len(v[0]) for v in reports.values())
    diag["rapporter_borttagna_sen_siffra"] = late

    tickers = sorted(set(tick[c] for c in reports))
    px = fetch_prices(tickers)
    # kortnamn som troligen bytt bolag: kurshistoriken börjar långt efter att aktien kom in i S&P 500
    reused = [t for t, d in px.items() if (d.index[0] - pd.Timestamp(first.get(t, "2011-06-01"))).days > 30]
    for t in reused: px.pop(t)
    diag["kortnamn_borttagna_som_troligen_bytt_bolag"] = reused

    cal = sorted(set().union(*[set(d.index) for d in px.values()]))
    cal = [d for d in cal if pd.Timestamp(P_START) <= d <= pd.Timestamp(P_END)]
    ci = {d: i for i, d in enumerate(cal)}; cal_n = len(cal); cal_str = [d.strftime("%Y-%m-%d") for d in cal]
    arrs = {}
    for t, d in px.items():
        d = d[~d.index.duplicated()].reindex(cal)
        arrs[t] = {k: d[k].to_numpy(float) for k in ("Open", "Low", "Close", "Adj Close")}

    trades = []; skipped = {"ej_med_i_sp500": 0, "kurs_saknas": 0, "utanfor_period": 0, "nasta_rapport_fore_kop": 0}
    for c, (lst, E) in reports.items():
        t = tick[c]
        if t not in arrs: continue
        A = arrs[t]
        for when, s in lst:
            day = pd.Timestamp(when.date())
            j = bisect_left(cal, day) if when.time() < datetime.strptime("09:30", "%H:%M").time() else bisect_right(cal, day)
            if j >= cal_n: continue
            if not (ENTRY_FROM <= cal_str[j] <= ENTRY_TO): skipped["utanfor_period"] += 1; continue
            if t not in members(cal_str[j]): skipped["ej_med_i_sp500"] += 1; continue
            k = bisect_right(E, when)
            if k < len(E):
                nxt = E[k]; nd = pd.Timestamp(nxt.date())
                if nxt.time() >= datetime.strptime("16:00", "%H:%M").time():
                    x = bisect_right(cal, nd) - 1
                else:
                    x = bisect_left(cal, nd) - 1
            else:
                x = cal_n - 1
            x = min(x, j + 99, cal_n - 1)
            if x < j: skipped["nasta_rapport_fore_kop"] += 1; continue
            O, L, C, AC = (A[k2][j:x + 1] for k2 in ("Open", "Low", "Close", "Adj Close"))
            if not (np.isfinite(O).all() and np.isfinite(L).all() and np.isfinite(C).all() and np.isfinite(AC).all()) or O[0] <= 0:
                skipped["kurs_saknas"] += 1; continue
            trades.append(dict(t=t, s=s, e=j, x=x, O=O, L=L, C=C, AC=AC))
    diag["mojliga_affarer"] = len(trades); diag["bortfall"] = skipped

    # likaviktat snitt av alla S&P 500-aktier med kursdata (samma överlevnadsbias)
    ew = np.zeros(cal_n); cov = []
    for i in range(1, cal_n):
        mem = members(cal_str[i]); rs = []
        for t in mem:
            A = arrs.get(t)
            if A is None: continue
            a0, a1 = A["Adj Close"][i - 1], A["Adj Close"][i]
            if np.isfinite(a0) and np.isfinite(a1) and a0 > 0: rs.append(a1 / a0 - 1)
        ew[i] = np.mean(rs) if rs else 0.0
        if cal_str[i] >= ENTRY_FROM and i % 5 == 0: cov.append(len(rs) / max(len(mem), 1))
    diag["andel_sp500_aktier_med_kursdata_snitt"] = float(np.mean(cov)) if cov else None

    cols = {"ew_universum": ew}; stats = {}
    for thr in THRESHOLDS:
        for stop in STOPS:
            name = f"s_{thr}_{'ingen' if stop is None else int(stop * 100)}"
            cols[name], stats[name] = simulate(trades, cal_n, thr, stop)
    # redovisning (påverkar inget test): hur mycket kommer från några få affärer? Huvudregeln och samma regel utan stop-loss
    years = [d[:4] for d in cal_str]; konc = {}
    for thr, stop in (MAIN, (MAIN[0], None)):
        name = f"s_{thr}_{'ingen' if stop is None else int(stop * 100)}"
        konc[name], cols[name + "_utan_basta_1pct"], cols[name + "_utan_10_basta"] = concentration(trades, cal_n, thr, stop, years)
    json.dump(konc, open(f"{RES}/koncentration.json", "w"), indent=1)
    D = pd.DataFrame(cols, index=pd.DatetimeIndex(cal))
    D = D[D.index >= pd.Timestamp(ENTRY_FROM)]
    M = (1 + D).groupby(D.index.to_period("M")).prod() - 1
    M.index = M.index.strftime("%Y%m")
    M.to_csv(f"{RES}/manadsavkastning.csv")
    json.dump(stats, open(f"{RES}/affarsstatistik.json", "w"), indent=1)
    json.dump(diag, open(f"{RES}/diagnostik.json", "w"), indent=1, default=str)
    print("klart:", {k: v for k, v in diag.items() if not isinstance(v, list)}, flush=True)
    print("huvudtest:", stats[f"s_{MAIN[0]}_{int(MAIN[1] * 100)}"], flush=True)


if __name__ == "__main__":
    try:
        main()
    except BaseException as e:
        import traceback
        diag["avbrott"] = f"{type(e).__name__}: {e}"; diag["traceback"] = traceback.format_exc()[-3000:]
        json.dump(diag, open(f"{RES}/diagnostik.json", "w"), indent=1, default=str)
        raise
