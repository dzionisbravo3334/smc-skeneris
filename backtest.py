"""15m kanalo iššovimas ir savaitinė rotacija, 2 metai. Išlaiko tik su pliusu abiejuose laikotarpiuose."""
import json, time, random, sys, urllib.request

PAIRS = "BTC ETH SOL XRP DOGE ADA LINK AVAX SUI LTC DOT".split()
DAYS, M15 = 730, 900_000
FEE, FUNDING = 0.0011, 0.000003  # komisiniai už abi puses; funding už 15m (apytikslis)
URL = "https://api.crypto.com/exchange/v1/public/get-candlestick"

def fetch(sym):
    out, end = {}, int(time.time() * 1000)
    start = end - DAYS * 86_400_000
    while end > start:
        q = f"{URL}?instrument_name={sym}_USDT&timeframe=M15&count=300&end_ts={end}"
        try:
            d = json.load(urllib.request.urlopen(q, timeout=30))["result"]["data"]
        except Exception as e:
            if not out: raise
            print(sym, "senesnių duomenų nėra:", e); break
        new = [z for z in d if int(z["t"]) not in out]
        if not new: break
        for z in new:
            out[int(z["t"])] = (int(z["t"]), *(float(z[k]) for k in "ohlcv"))
        end = min(out) - 1
        time.sleep(0.15)
    return [out[t] for t in sorted(out)][:-1]  # be nebaigtos žvakės

def hourly_side(c):
    """1H EMA50 pusė, žinoma tik valandai užsidarius."""
    e, out = None, {}
    for t, o, h, l, cl, v in c:
        if t % 3_600_000 == 2_700_000:
            e = cl if e is None else e + (cl - e) * 2 / 51
            out[t // 3_600_000] = 1 if cl > e else -1
    return out

def squeeze(c, side, btc):
    i = 200
    while i < len(c) - 50:
        t, o, h, l, cl, v = c[i]
        w = c[i-16:i]; top = max(z[2] for z in w); bot = min(z[3] for z in w)
        s = 1 if cl > top else -1 if cl < bot else 0
        hr = (t + M15) // 3_600_000 - 1
        if (not s or (top - bot) / cl > 0.02 or h == l or s * (cl - o) / (h - l) <= 0.65
                or v <= 1.8 * sum(z[5] for z in w) / 16
                or side.get(hr) != s or btc.get(hr) != s):
            i += 1; continue
        e = c[i+1][1]; stop, best, res = -0.012, 0.0, None
        for j in range(i + 1, i + 49):
            _, jo, jh, jl, jc, _ = c[j]
            if s * ((jl if s > 0 else jh) / e - 1) <= stop:
                res = min(stop, s * (jo / e - 1)); break
            best = max(best, s * ((jh if s > 0 else jl) / e - 1))
            if best >= 0.015: stop = max(stop, 0.003, best - 0.012)
        if res is None: res = s * (c[j][4] / e - 1)
        yield t, res - FEE - FUNDING * (j - i)
        i = j + 1

def rotation(data):
    days = {p: {z[0] // 86_400_000: z[4] for z in c if z[0] % 86_400_000 == 86_400_000 - M15}
            for p, c in data.items()}
    all_days = sorted(days["BTC"])
    held = {}
    for d in all_days[30::7]:
        ok = [p for p in days if all(k in days[p] for k in (d - 30, d, d + 7))]
        if len(ok) < 8: continue
        rank = sorted(ok, key=lambda p: days[p][d] / days[p][d-30])
        now = {p: -1 for p in rank[:3]} | {p: 1 for p in rank[-3:]}
        gain = sum(s * (days[p][d+7] / days[p][d] - 1) for p, s in now.items())
        cost = FEE * sum(held.get(p) != s for p, s in now.items())
        held = now
        yield d * 86_400_000, (gain - cost) / 6

def stat(rows):
    if not rows: return "0"
    total = peak = dd = 0
    for _, r in sorted(rows):
        total += r; peak = max(peak, total); dd = max(dd, peak - total)
    return (f"{len(rows)} vnt., pelningų {100*sum(r>0 for _, r in rows)/len(rows):.0f}%, "
            f"vid. {100*total/len(rows):+.3f}%, suma {100*total:+.1f}%, didžiausias kritimas {100*dd:.1f}%")

def main(load):
    data = {}
    for p in PAIRS:
        try:
            data[p] = load(p); print(p, len(data[p]), "žvakių", flush=True)
        except Exception as e:
            print(p, "praleista:", e, flush=True)
    b = data["BTC"]
    split = b[0][0] + (b[-1][0] - b[0][0]) * 2 // 3
    btc = hourly_side(b)
    tests = (("15m kanalo iššovimas (sandoriai)", [x for c in data.values() for x in squeeze(c, hourly_side(c), btc)], 100),
             ("Stipriausi prieš silpniausius (savaitės)", list(rotation(data)), 20))
    for title, rows, need in tests:
        old = [x for x in rows if x[0] < split]; new = [x for x in rows if x[0] >= split]
        ok = all(len(v) >= need and sum(r for _, r in v) > 0 for v in (old, new))
        print("\n=====", title, "=====")
        print("PIRMA DALIS:", stat(old))
        print("PATIKRA:", stat(new))
        print("IŠVADA:", "IŠLAIKĖ" if ok else "NEIŠLAIKĖ")

def fake(p):
    random.seed(p); x, out = 100.0, []
    for i in range(30000):
        o = x; x *= 1 + random.gauss(0, 0.003)
        out.append((i * M15, o, max(o, x) * 1.001, min(o, x) * 0.999, x, random.random() ** 3))
    return out

if __name__ == "__main__":
    main(fake if "--demo" in sys.argv else fetch)
