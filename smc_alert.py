#!/usr/bin/env python3
"""SMC A+/B setup scanner -> Telegram alert.

Ta pati logika kaip puslapyje "Setupu skeneris". Naudoja tik Python standartine
biblioteka. Duomenys: viesas Crypto.com Exchange API (spot, be rakto).

Aplinkos kintamieji:
  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID  - butini siuntimui (be ju tik isspausdina)
  BALANCE, RISK_PCT, LEVERAGE       - pozicijos dydziui (numatyta 1000, 1, 20)
"""
import json
import os
import sys
import urllib.parse
import urllib.request

API = os.environ.get("API_BASE", "https://api.crypto.com/exchange/v1")
TG = os.environ.get("TELEGRAM_API", "https://api.telegram.org")
PAIRS = ["ETH_USDT", "BTC_USDT", "SOL_USDT", "XRP_USDT",
         "DOGE_USDT", "ADA_USDT", "LINK_USDT", "AVAX_USDT"]
STATE_FILE = os.environ.get("STATE_FILE", "state.json")
NAMES = ["4H", "1H", "nuėmimas", "FVG", "OB", "Prem/Disc", "M5"]


def num(name, default):
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return float(default)


BAL, RISK, LEV = num("BALANCE", 1000), num("RISK_PCT", 1), num("LEVERAGE", 20)


# ---------------------------------------------------------------- duomenys
def fetch(sym, tf):
    q = urllib.parse.urlencode({"instrument_name": sym, "timeframe": tf, "count": 60})
    req = urllib.request.Request(f"{API}/public/get-candlestick?{q}",
                                 headers={"User-Agent": "smc-alert/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        j = json.load(r)
    if j.get("code", 0) != 0:
        raise RuntimeError(f"{sym} {tf}: API kodas {j.get('code')} {j.get('message', '')}")
    out = []
    for d in j["result"]["data"]:
        g = lambda a, b: d[a] if a in d else d[b]
        out.append({"o": float(g("o", "open")), "h": float(g("h", "high")),
                    "l": float(g("l", "low")), "c": float(g("c", "close")),
                    "t": g("t", "timestamp")})
    out.sort(key=lambda z: z["t"])
    out = out[-50:]
    if len(out) < 30:
        raise RuntimeError(f"{sym} {tf}: per mažai žvakių ({len(out)})")
    return out


# ------------------------------------------------------------------- logika
def piv(c, n):
    H, L = [], []
    for i in range(n, len(c) - n):
        h = l = True
        for j in range(1, n + 1):
            if c[i]["h"] <= c[i - j]["h"] or c[i]["h"] <= c[i + j]["h"]:
                h = False
            if c[i]["l"] >= c[i - j]["l"] or c[i]["l"] >= c[i + j]["l"]:
                l = False
        if h:
            H.append(i)
        if l:
            L.append(i)
    return H, L


def bias(c):
    H, L = piv(c, 2)
    h, l = H[-2:], L[-2:]
    if len(h) < 2 or len(l) < 2:
        return 0
    up = c[h[1]]["h"] > c[h[0]]["h"] and c[l[1]]["l"] > c[l[0]]["l"]
    dn = c[h[1]]["h"] < c[h[0]]["h"] and c[l[1]]["l"] < c[l[0]]["l"]
    return 1 if up else -1 if dn else 0


def smc(x):
    b4, b1 = bias(x["k4"]), bias(x["k1"])
    c, q = x["c15"], x["c5"]
    n, a, last = len(c), x["a"], x["last"]
    H, L = piv(c, 2)
    bd = [abs(z["c"] - z["o"]) for z in q[-20:]]
    ab = sum(bd) / len(bd)
    ql = q[-1]["c"]
    best = None
    for s in (1, -1):
        P = L if s > 0 else H
        pools = [(c[i]["l"] if s > 0 else c[i]["h"]) for i in P if n - 48 <= i < n - 20]
        lvl = (min(pools) if s > 0 else max(pools)) if pools else None
        rw = c[-20:]
        sx = min(z["l"] for z in rw) if s > 0 else max(z["h"] for z in rw)
        sweep = lvl is not None and ((sx < lvl and last > lvl) if s > 0 else (sx > lvl and last < lvl))
        fvg = False
        for i in range(max(2, n - 20), n):
            cond = c[i - 2]["h"] < c[i]["l"] if s > 0 else c[i - 2]["l"] > c[i]["h"]
            if cond:
                gl = c[i - 2]["h"] if s > 0 else c[i]["h"]
                gh = c[i]["l"] if s > 0 else c[i - 2]["l"]
                later = c[i + 1:]
                filled = any(z["l"] <= gl for z in later) if s > 0 else any(z["h"] >= gh for z in later)
                if not filled and gl - .6 * a <= last <= gh + .6 * a:
                    fvg = True
        ob, j, bm = False, -1, 0
        for i in range(max(1, n - 25), n):
            v = s * (c[i]["c"] - c[i]["o"])
            if v > bm:
                bm, j = v, i
        if j > 0:
            for k in range(j - 1, max(0, j - 6) - 1, -1):
                if s * (c[k]["c"] - c[k]["o"]) < 0:
                    ob = c[k]["l"] - .5 * a <= last <= c[k]["h"] + .5 * a
                    break
        retr = -1
        if s > 0 and H:
            ih = H[-1]
            il = next((i for i in reversed(L) if i < ih), None)
            if il is not None and c[ih]["h"] != c[il]["l"]:
                retr = (c[ih]["h"] - last) / (c[ih]["h"] - c[il]["l"])
        if s < 0 and L:
            il = L[-1]
            ih = next((i for i in reversed(H) if i < il), None)
            if ih is not None and c[ih]["h"] != c[il]["l"]:
                retr = (last - c[il]["l"]) / (c[ih]["h"] - c[il]["l"])
        disc = .5 <= retr <= 1.5
        pH, pL = piv(q, 1)
        cand = [i for i in (pH if s > 0 else pL) if i >= len(q) - 14]
        pi = cand[-1] if cand else None
        mss = (pi is not None
               and ((ql > q[pi]["h"]) if s > 0 else (ql < q[pi]["l"]))
               and any(s * (z["c"] - z["o"]) > ab for z in q[-3:]))
        items = [(s * b4 > 0, 2), (s * b1 > 0, 1), (sweep, 2), (fvg, 1),
                 (ob, 1), (disc, 1), (mss, 1)]
        score = sum(w for ok, w in items if ok)
        ref = sx if sweep else (min(z["l"] for z in c[-12:]) if s > 0 else max(z["h"] for z in c[-12:]))
        d = max(abs(last - ref) + .15 * a, .5 * a)
        verdict = ("TRADE" if s * b4 > 0 and score >= 7
                   else "SOFT" if s * b4 > 0 and score >= 6 else "NO")
        m = {"s": s, "score": score, "ok": [ok for ok, _ in items], "d": d,
             "sl": last - s * d, "tp1": last + s * 2 * d, "verdict": verdict}
        if best is None or m["score"] > best["score"] or (m["score"] == best["score"] and s * b4 > 0):
            best = m
    return best


def analyse(sym):
    k15, k5 = fetch(sym, "15m"), fetch(sym, "5m")
    k1, k4 = fetch(sym, "1h"), fetch(sym, "4h")
    a = sum(z["h"] - z["l"] for z in k15[-14:]) / 14
    x = {"c15": k15, "c5": k5, "k1": k1, "k4": k4, "a": a, "last": k15[-1]["c"],
         "sym": sym.replace("_", "/")}
    x["smc"] = smc(x)
    return x


# ----------------------------------------------------------------- pranesimai
def message(x):
    m, s = x["smc"], x["smc"]["s"]
    kind = "A+" if m["verdict"] == "TRADE" else "B (švelnesnis)"
    dec = 2 if x["last"] >= 100 else 3 if x["last"] >= 1 else 5
    f = lambda v: f"{v:.{dec}f}"
    risk = BAL * RISK / 100
    qty = risk / m["d"]
    margin = qty * x["last"] / LEV
    base = x["sym"].split("/")[0]
    checks = " ".join(("✓" if ok else "✗") + nm for ok, nm in zip(m["ok"], NAMES))
    return "\n".join([
        f"🔔 {x['sym']} {'BUY' if s > 0 else 'SELL'} · {kind} {m['score']}/9",
        f"Įėjimas: {f(x['last'])}",
        f"SL: {f(m['sl'])}",
        f"TP (2R): {f(m['tp1'])}",
        f"Dydis: {qty:.3f} {base} · marža ~{margin:.2f} · rizika {risk:.2f} USDT",
        checks,
        "Ne finansinis patarimas. Patikrink grafike prieš atidarydamas. Kaina iš Crypto.com spot.",
    ])


def send(text):
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("[be Telegram raktų] " + text.replace("\n", " | "))
        return
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    with urllib.request.urlopen(urllib.request.Request(f"{TG}/bot{token}/sendMessage", data=data), timeout=20) as r:
        if r.status != 200:
            raise RuntimeError(f"Telegram klaida {r.status}")


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def main():
    state = load_state()
    results, errors = [], 0
    for sym in PAIRS:
        try:
            results.append(analyse(sym))
        except Exception as e:  # viena pora negali sustabdyti kitų
            errors += 1
            print(f"Klaida {sym}: {e}", file=sys.stderr)
    if not results:
        print("Nepavyko gauti nė vienos poros duomenų", file=sys.stderr)
        return 1
    active_now = {}
    for x in results:
        m = x["smc"]
        if m["verdict"] != "NO":
            active_now[f"{x['sym']}|{m['s']}|{m['verdict']}"] = x
    prev = set(state["active"]) if state else set()
    if state is None:
        send(f"✅ SMC skeneris paleistas. Tikrinu {len(PAIRS)} poras kas kelias minutes ir parašysiu, kai atsiras setupas.")
    for key, x in active_now.items():
        if key not in prev:
            send(message(x))
            print("Išsiųsta:", key)
    with open(STATE_FILE, "w", encoding="utf-8") as fh:
        json.dump({"active": sorted(active_now)}, fh)
    best = max(results, key=lambda z: z["smc"]["score"])
    print(f"Skenuota {len(results)}/{len(PAIRS)}; geriausia {best['sym']} {best['smc']['score']}/9 "
          f"({best['smc']['verdict']}); aktyvių signalų {len(active_now)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
