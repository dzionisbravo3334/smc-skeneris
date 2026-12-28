"""Trijų idėjų testas su istoriniais duomenimis. Paleidimas: python backtest.py"""
import json, time, random, sys, urllib.request

PAIRS = "ETH BTC SOL XRP DOGE ADA LINK AVAX SUI LTC DOT".split()
DAYS, FEE, M5 = 180, 0.0011, 300_000
URL = "https://api.crypto.com/exchange/v1/public/get-candlestick"

def fetch(sym):
    out, end = {}, int(time.time() * 1000)
    start = end - DAYS * 86_400_000
    while end > start:
        q = f"{URL}?instrument_name={sym}_USDT&timeframe=M5&count=300&end_ts={end}"
        d = json.load(urllib.request.urlopen(q, timeout=30))["result"]["data"]
        new = [z for z in d if int(z["t"]) not in out]
        if not new: break
        for z in new:
            out[int(z["t"])] = (int(z["t"]), *(float(z[k]) for k in "ohlcv"))
        end = min(out) - 1
        time.sleep(0.15)
    return [out[t] for t in sorted(out)]  # (t,o,h,l,c,v)

def breakout(data):
    for p, c in data.items():
        for n in range(48, len(c) - 49):
            w = c[n-48:n]; top = max(z[2] for z in w); bot = min(z[3] for z in w)
            cl, v = c[n][4], c[n][5]
            if (top - bot) / cl > 0.02 or v <= 2 * sum(z[5] for z in w) / 48: continue
            s = 1 if cl > top else -1 if cl < bot else 0
            if s: yield p, n, s, min(max(s * (cl - (top + bot) / 2) / cl, 0.005), 0.02)

def flush(data):
    for p, c in data.items():
        for n in range(51, len(c) - 49):
            w, q, cl = c[n-5:n+1], c[n-2:n+1], c[n][4]
            hi = max(z[2] for z in w); low = min(z[3] for z in w)
            if (hi - low) / hi < 0.03: continue
            o, qh, ql = q[0][1], max(z[2] for z in q), min(z[3] for z in q)
            av = sum(z[5] for z in c[n-50:n-2]) / 48
            if qh > ql and (min(o, cl) - ql) / (qh - ql) >= 0.4 and sum(z[5] for z in q) > 2 * 3 * av:
                yield p, n, 1, max((cl - low) / cl + 0.002, 0.005)

def leadlag(data):
    btc = data["BTC"]
    alts = {p: {z[0]: i for i, z in enumerate(c)} for p, c in data.items() if p != "BTC"}
    for n in range(3, len(btc) - 1):
        move = btc[n][4] / btc[n-3][4] - 1
        if abs(move) <= 0.01: continue
        s, t, found = (1 if move > 0 else -1), btc[n][0], []
        for p, ix in alts.items():
            i = ix.get(t)
            if i and 3 <= i < len(data[p]) - 49:
                found.append((s * (data[p][i][4] / data[p][i-3][4] - 1), p, i))
        if found:
            m, p, i = min(found)
            if m < 0.005: yield p, i, s, 0.01

def trade(c, n, s, d, tp, hold):
    e = c[n+1][1]
    for z in c[n+1:n+1+hold]:
        lo, hi = (z[3], z[2]) if s > 0 else (z[2], z[3])
        if s * (lo - e * (1 - s * d)) <= 0: return -d - FEE
        if s * (hi - e * (1 + s * tp)) >= 0: return tp - FEE
    return s * (c[n+hold][4] / e - 1) - FEE

def stat(a):
    if not a: return "0 sandorių"
    few = " (PER MAŽAI išvadai)" if len(a) < 50 else ""
    return f"{len(a)} sand., pelningų {100*sum(r>0 for r in a)/len(a):.0f}%, vid. {100*sum(a)/len(a):+.3f}% nuo pozicijos{few}"

# (pavadinimas, signalai, variantai: (TP arba None = 2x SL, žvakių riba))
TESTS = (("Impulso pramušimas", breakout, ((None, 12), (None, 48))),
         ("Išmušimo atšokimas", flush, ((0.015, 12), (0.02, 48))),
         ("BTC lyderystė", leadlag, ((0.005, 6), (0.01, 12))))

def main(load):
    data = {}
    for p in PAIRS:
        try:
            data[p] = load(p); print(p, len(data[p]), "žvakių", flush=True)
        except Exception as e:
            print(p, "praleista:", e, flush=True)
    split = data["BTC"][int(len(data["BTC"]) * 0.7)][0]
    for title, fn, variants in TESTS:
        print("\n=====", title, "=====")
        sig, res = list(fn(data)), []
        for tp, hold in variants:
            rows, free = [], {}
            for p, n, s, d in sig:
                if n < free.get(p, 0): continue
                rows.append((data[p][n][0] < split, trade(data[p], n, s, d, tp or 2 * d, hold)))
                free[p] = n + hold + 1
            tr = [r for t, r in rows if t]
            name = f"TP {'2x SL' if tp is None else f'{tp*100:.1f}%'}, {hold*5} min"
            print(name, "| mokymas:", stat(tr))
            res.append((sum(tr) / len(tr) if tr else -9, name, [r for t, r in rows if not t]))
        _, name, test = max(res, key=lambda x: x[0])
        print("PATIKRA", name + ":", stat(test))

def fake(p):
    random.seed(p); x, out = 100.0, []
    for i in range(6000):
        o = x; x *= 1 + random.gauss(0, 0.006)
        out.append((i * M5, o, max(o, x) * 1.002, min(o, x) * 0.998, x, random.random() ** 3))
    return out

if __name__ == "__main__":
    main(fake if "--demo" in sys.argv else fetch)
