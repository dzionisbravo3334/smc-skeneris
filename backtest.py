"""Impulso pramušimo patobulinimų testas su istoriniais duomenimis. Paleidimas: python backtest.py"""
import json, time, random, sys, urllib.request

PAIRS = "ETH BTC SOL XRP DOGE ADA LINK AVAX SUI LTC DOT".split()
DAYS, FEE, M5 = 360, 0.0011, 300_000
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

MAKER, TAKER = 0.0002, 0.00055  # pasitikrink savo Bybit mokesčius

def resample(c, ms):
    r = []
    for t, o, h, l, cl, v in c:
        k = t // ms
        if r and r[-1][0] == k:
            b = r[-1]; b[2] = max(b[2], h); b[3] = min(b[3], l); b[4] = cl; b[5] += v
        else: r.append([k, o, h, l, cl, v])
    return r

def btc_trend(btc):
    e, out = None, {}
    for k, o, h, l, cl, v in resample(btc, 14_400_000):
        e = cl if e is None else e + (cl - e) * 2 / 51
        out[k + 1] = 1 if cl > e else -1  # galioja tik žvakei užsidarius
    return out

def run(c, trend, be, filt, limit):
    free, n = 0, 48
    while n < len(c) - 56:
        n += 1
        if n < free: continue
        w = c[n-48:n]; top = max(z[2] for z in w); bot = min(z[3] for z in w)
        cl, v = c[n][4], c[n][5]
        if (top - bot) / cl > 0.02 or v <= 2 * sum(z[5] for z in w) / 48: continue
        s = 1 if cl > top else -1 if cl < bot else 0
        if not s or (filt and trend.get((c[n][0] + M5) // 14_400_000) != s): continue
        start, e, fee_in = n + 1, c[n+1][1], TAKER
        if limit:  # laukiam grįžimo prie pramušto lygio iki 30 min
            e, fee_in = (top if s > 0 else bot), MAKER
            start = next((i for i in range(n+1, n+7) if s * (c[i][3 if s > 0 else 2] - e) < 0), None)
            if start is None: continue
        d = min(max(s * (e - (top + bot) / 2) / e, 0.005), 0.02)
        stop, res = -d, None
        for i in range(start, start + 48):
            z = c[i]
            lo, hi = (z[3], z[2]) if s > 0 else (z[2], z[3])
            if s * (lo - e) / e <= stop: res = stop - TAKER; end = i; break
            if limit and i == start: continue  # įvykdymo žvakėje TP neskaičiuojam
            if s * (hi - e) / e >= 2 * d: res = 2 * d - MAKER; end = i; break
            if be and s * (hi - e) / e >= d: stop = 0
        if res is None:
            end = start + 47; res = s * (c[end][4] / e - 1) - TAKER
        free = end + 1
        yield c[n][0], res - fee_in

def stat(a):
    if not a: return "0 sandorių"
    return f"{len(a)} sand., pelningų {100*sum(r>0 for r in a)/len(a):.0f}%, vid. {100*sum(a)/len(a):+.3f}%"

VARIANTS = (("Bazinis", 0, 0, 0), ("Breakeven", 1, 0, 0), ("BTC filtras", 0, 1, 0),
            ("Limit retest", 0, 0, 1), ("Breakeven + BTC", 1, 1, 0), ("Viskas kartu", 1, 1, 1))

def main(load):
    data = {}
    for p in PAIRS:
        try:
            data[p] = load(p); print(p, len(data[p]), "žvakių", flush=True)
        except Exception as e:
            print(p, "praleista:", e, flush=True)
    trend = btc_trend(data["BTC"])
    mid = (data["BTC"][0][0] + data["BTC"][-1][0]) // 2
    for name, be, filt, limit in VARIANTS:
        rows = [x for c in data.values() for x in run(c, trend, be, filt, limit)]
        print("\n=====", name, "=====")
        print("SENI (nematyti):", stat([r for t, r in rows if t < mid]))
        print("NAUJI (jau matyti):", stat([r for t, r in rows if t >= mid]))

def fake(p):
    random.seed(p); x, out = 100.0, []
    for i in range(20000):
        o = x; x *= 1 + random.gauss(0, 0.0015)
        out.append((i * M5, o, max(o, x) * 1.0005, min(o, x) * 0.9995, x, random.random() ** 3))
    return out

if __name__ == "__main__":
    main(fake if "--demo" in sys.argv else fetch)
