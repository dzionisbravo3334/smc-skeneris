"""Swing testas: 4H žvakės, 3 metai. Išlaiko tik jei abiejuose laikotarpiuose vid. >= +0.05R ir >= 100 sandorių."""
import json, time, random, sys, urllib.request

PAIRS = "BTC ETH SOL XRP DOGE ADA LINK AVAX SUI LTC DOT".split()
DAYS, H4 = 1095, 14_400_000
FEE, FUNDING = 0.0011, 0.00005  # komisiniai už abi puses; funding už 4H (apytikslis)
URL = "https://api.crypto.com/exchange/v1/public/get-candlestick"

def fetch(sym):
    out, end = {}, int(time.time() * 1000)
    start = end - DAYS * 86_400_000
    while end > start:
        q = f"{URL}?instrument_name={sym}_USDT&timeframe=H4&count=300&end_ts={end}"
        try:
            d = json.load(urllib.request.urlopen(q, timeout=30))["result"]["data"]
        except Exception as e:
            if not out: raise
            print(sym, "senesnių duomenų nėra:", e); break
        new = [z for z in d if int(z["t"]) not in out]
        if not new: break
        for z in new:
            out[int(z["t"])] = (int(z["t"]), *(float(z[k]) for k in "ohlc"))
        end = min(out) - 1
        time.sleep(0.15)
    return [out[t] for t in sorted(out)][:-1]  # be nebaigtos žvakės

def prep(c):
    """ATR, 4H EMA20 ir dienos trendas (tik iš užsidariusių dienų)."""
    atr, ema, trend = [], [], []
    a, e, e20, e50, dc, T, days = None, None, None, None, None, 0, 0
    for i, (t, o, h, l, cl) in enumerate(c):
        pc = c[i-1][4] if i else o
        tr = max(h - l, abs(h - pc), abs(l - pc))
        a = tr if a is None else a + (tr - a) / 14
        e = cl if e is None else e + (cl - e) * 2 / 21
        atr.append(a); ema.append(e); trend.append(T)
        if i + 1 < len(c) and c[i+1][0] // 86_400_000 != t // 86_400_000:
            e20 = cl if e20 is None else e20 + (cl - e20) * 2 / 21
            e50 = cl if e50 is None else e50 + (cl - e50) * 2 / 51
            days += 1
            T = 0 if days < 50 else 1 if cl > e50 and e20 > e50 else -1 if cl < e50 and e20 < e50 else 0
    return atr, ema, trend

def signal(kind, c, i, atr, ema, trend):
    t, o, h, l, cl = c[i]
    if kind == "breakout":
        w = c[i-20:i]
        return 1 if cl > max(z[2] for z in w) else -1 if cl < min(z[3] for z in w) else 0
    s = trend[i]
    if not s: return 0
    ext = l if s > 0 else h
    return s if s * (ext - ema[i]) <= 0 < s * (cl - ema[i]) and s * (cl - o) > 0 else 0

def run(kind, c):
    atr, ema, trend = prep(c)
    i = 300
    while i < len(c) - 1:
        s = signal(kind, c, i, atr, ema, trend)
        if not s: i += 1; continue
        e, R = c[i+1][1], 2 * atr[i]
        stop, best, px, j = e - s * R, e, None, i + 1
        while j < len(c):
            t, o, h, l, cl = c[j]
            if s * ((l if s > 0 else h) - stop) <= 0:
                px = o if s * (o - stop) < 0 else stop; break  # tarpas per SL
            if kind == "pullback":
                if s * ((h if s > 0 else l) - (e + s * 2 * R)) >= 0: px = e + s * 2 * R; break
                if j - i >= 30: px = cl; break
            else:  # slenkantis SL, galioja nuo kitos žvakės
                best = max(best, cl) if s > 0 else min(best, cl)
                t_stop = best - s * 3 * atr[j]
                stop = max(stop, t_stop) if s > 0 else min(stop, t_stop)
            j += 1
        if px is None: break  # dar atviras
        ret = s * (px / e - 1) - FEE - FUNDING * (j - i)
        yield c[i][0], c[j][0], ret / (R / e)
        i = j + 1

def stat(rows):
    if not rows: return "0 sandorių"
    total = peak = dd = 0
    for _, _, r in sorted(rows, key=lambda x: x[1]):
        total += r; peak = max(peak, total); dd = max(dd, peak - total)
    return (f"{len(rows)} sand., pelningų {100*sum(x[2]>0 for x in rows)/len(rows):.0f}%, "
            f"vid. {total/len(rows):+.3f}R, suma {total:+.1f}R, didžiausias kritimas {dd:.1f}R")

def main(load):
    data = {}
    for p in PAIRS:
        try:
            data[p] = load(p); print(p, len(data[p]), "žvakių", flush=True)
        except Exception as e:
            print(p, "praleista:", e, flush=True)
    b = data["BTC"]
    split = b[0][0] + (b[-1][0] - b[0][0]) * 2 // 3
    k = next(i for i, z in enumerate(b) if z[0] >= split)
    for title, kind in (("4H pramušimas", "breakout"), ("Atsitraukimas pagal trendą", "pullback")):
        rows = [x for c in data.values() for x in run(kind, c)]
        old = [x for x in rows if x[0] < split]; new = [x for x in rows if x[0] >= split]
        ok = all(len(v) >= 100 and sum(x[2] for x in v) / len(v) >= 0.05 for v in (old, new))
        print("\n=====", title, "=====")
        print("PIRMI 2 metai:", stat(old))
        print("PATIKRA (paskutiniai metai):", stat(new))
        print("IŠVADA:", "IŠLAIKĖ" if ok else "NEIŠLAIKĖ")
    print(f"\nBTC pirkti ir laikyti: visas laikas {100*(b[-1][4]/b[300][4]-1):+.0f}%, patikros metu {100*(b[-1][4]/b[k][4]-1):+.0f}%")

def fake(p):
    random.seed(p); x, out = 100.0, []
    for i in range(6500):
        o = x; x *= 1 + random.gauss(0, 0.012)
        out.append((i * H4, o, max(o, x) * 1.005, min(o, x) * 0.995, x))
    return out

if __name__ == "__main__":
    main(fake if "--demo" in sys.argv else fetch)
