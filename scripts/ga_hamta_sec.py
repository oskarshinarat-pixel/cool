"""Steg 1 för förregistrering 7: hämtar S&P 500-medlemskap (GitHub) och rapporttider + intäkter (SEC).
Allt här är offentlig data och sparas i mappen data/."""
import csv, io, json, os, sys, time
from datetime import date
import requests

UA = os.environ.get("SEC_USER_AGENT") or "GA-studie gymnasiearbete github.com/oskarshinarat-pixel/cool"
SEC_H = {"User-Agent": UA, "Accept-Encoding": "gzip, deflate"}
MEMBERS_URL = "https://raw.githubusercontent.com/fja05680/sp500/master/S%26P%20500%20Historical%20Components.csv"
REV_TAGS = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet",
            "SalesRevenueServicesNet", "RevenuesNetOfInterestExpense"]
START, END = "2009-01-01", "2026-01-31"
OUT = "data"
os.makedirs(OUT, exist_ok=True)
diag = {"user_agent_fran_hemlighet": bool(os.environ.get("SEC_USER_AGENT")), "fel": []}
_last = [0.0]


def sec_get(url, tries=5):
    for a in range(tries):
        wait = 0.16 - (time.time() - _last[0])
        if wait > 0: time.sleep(wait)
        _last[0] = time.time()
        try:
            r = requests.get(url, headers=SEC_H, timeout=60)
            if r.status_code == 200: return r.json()
            if r.status_code == 404: return None
            diag["fel"].append(f"{r.status_code} {url}")
            time.sleep(2 * (a + 1))
        except Exception as e:
            diag["fel"].append(f"{type(e).__name__} {url}")
            time.sleep(2 * (a + 1))
    return None


def norm(t): return t.strip().upper().replace(".", "-")


def main():
    have = all(os.path.exists(f"{OUT}/{f}") and os.path.getsize(f"{OUT}/{f}") > 10_000
               for f in ("sec_8k_202.csv", "sec_intakter.csv", "sec_koppling.csv", "sp500_medlemskap.csv"))
    if have:
        print("SEC-datan finns redan i data/ (hämtad via webbläsaren eftersom SEC nekade GitHub), hoppar över hämtningen.", flush=True)
        return
    # 1) S&P 500-medlemskap över tid
    txt = requests.get(MEMBERS_URL, timeout=60).text
    rows = [r for r in csv.DictReader(io.StringIO(txt))]
    keep = [(r["date"], ",".join(sorted(norm(t) for t in r["tickers"].split(",") if t.strip())))
            for r in rows if START <= r["date"] <= END]
    with open(f"{OUT}/sp500_medlemskap.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["date", "tickers"]); w.writerows(keep)
    tickers = sorted({t for _, ts in keep if _ >= "2011-06-01" for t in ts.split(",")})
    diag["antal_kortnamn"] = len(tickers); diag["medlemskap_rader"] = len(keep)
    print("kortnamn i S&P 500 sedan 2011-06:", len(tickers), flush=True)

    # 2) kortnamn -> CIK (SEC:s nuvarande koppling)
    m = sec_get("https://www.sec.gov/files/company_tickers.json") or {}
    t2c = {norm(v["ticker"]): (int(v["cik_str"]), v["title"]) for v in m.values()}
    mapped = [(t, *t2c[t]) for t in tickers if t in t2c]
    diag["kopplade_till_cik"] = len(mapped); diag["saknar_cik"] = [t for t in tickers if t not in t2c]
    with open(f"{OUT}/sec_koppling.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["ticker", "cik", "namn"]); w.writerows(mapped)
    print("kopplade till CIK:", len(mapped), flush=True)
    if not mapped:
        raise SystemExit("SEC svarade inte (kontrollera User-Agent, se data/sec_diagnostik.json)")

    ev_rows, rev_rows, seen = [], [], set()
    for k, (t, cik, name) in enumerate(mapped):
        if cik in seen: continue
        seen.add(cik); c10 = f"{cik:010d}"
        # 3) rapporttider: 8-K med punkt 2.02
        sub = sec_get(f"https://data.sec.gov/submissions/CIK{c10}.json")
        blocks = []
        if sub:
            blocks.append(sub.get("filings", {}).get("recent", {}))
            for fdesc in sub.get("filings", {}).get("files", []):
                if fdesc.get("filingTo", "9999") >= START:
                    extra = sec_get(f"https://data.sec.gov/submissions/{fdesc['name']}")
                    if extra: blocks.append(extra)
        for b in blocks:
            for form, items, acc, fd in zip(b.get("form", []), b.get("items", []), b.get("acceptanceDateTime", []), b.get("filingDate", [])):
                if form == "8-K" and "2.02" in (items or "") and START <= fd <= END:
                    ev_rows.append([cik, acc, fd])
        # 4) intäkter från XBRL
        cf = sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c10}.json")
        gaap = (cf or {}).get("facts", {}).get("us-gaap", {})
        for tag in REV_TAGS:
            for u in gaap.get(tag, {}).get("units", {}).get("USD", []):
                if u.get("form") in ("10-Q", "10-K") and u.get("start") and (u.get("end") or "") >= START:
                    rev_rows.append([cik, tag, u["start"], u["end"], u["val"], u.get("fp"), u.get("form"), u.get("filed")])
        if k % 50 == 0: print(f"  {k}/{len(mapped)} {t}: händelser {len(ev_rows)}, intäktsrader {len(rev_rows)}", flush=True)

    with open(f"{OUT}/sec_8k_202.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["cik", "acceptance", "filing_date"]); w.writerows(ev_rows)
    with open(f"{OUT}/sec_intakter.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["cik", "tag", "start", "end", "val", "fp", "form", "filed"]); w.writerows(rev_rows)
    hours = [int(r[1][11:13]) for r in ev_rows if len(r[1]) >= 13]
    diag["timfordelning"] = {h: hours.count(h) for h in range(24)}
    diag["antal_8k_202"] = len(ev_rows); diag["antal_intaktsrader"] = len(rev_rows); diag["antal_fel"] = len(diag["fel"])
    diag["fel"] = diag["fel"][:200]
    json.dump(diag, open(f"{OUT}/sec_diagnostik.json", "w"), indent=1)
    print("klart:", {k: v for k, v in diag.items() if k not in ("fel", "saknar_cik", "timfordelning")}, flush=True)


if __name__ == "__main__":
    try:
        main()
    except BaseException as e:
        import traceback
        diag["avbrott"] = f"{type(e).__name__}: {e}"; diag["traceback"] = traceback.format_exc()[-3000:]
        diag["fel"] = diag.get("fel", [])[:200]
        json.dump(diag, open(f"{OUT}/sec_diagnostik.json", "w"), indent=1)
        raise
