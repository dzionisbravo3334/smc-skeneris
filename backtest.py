"""Scalp taisyklių testas su istoriniais duomenimis. Paleidimas: python backtest.py"""
import json, time, random, sys, urllib.request

PAIRS = "ETH BTC SOL XRP DOGE ADA LINK AVAX SUI LTC DOT BNB".split()
DAYS, FEE, M5 = 90, 0.0011, 300_000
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

def resample(c, ms):
    r = []
    for t, o, h, l, cl, v in c:
        k = t // ms
        if r and r[-1][0] == k:
            b = r[-1]; b[2] = max(b[2], h); b[3] = min(b[3], l); b[4] = cl; b[5] += v
        else: r.append([k, o, h, l, cl, v])
    return r

def bias(c):
    H, L = [], []
    for i in range(2, len(c) - 2):
        w = c[i-2:i+3]
        if c[i][2] == max(z[2] for z in w): H.append(i)
        if c[i][3] == min(z[3] for z in w): L.append(i)
    if len(H) < 2 or len(L) < 2: return 0
    a, b, x, y = c[H[-2]][2], c[H[-1]][2], c[L[-2]][3], c[L[-1]][3]
    return 1 if b > a and y > x else -1 if b < a and y < x else 0

def cisd(q, s):
    for i in range(len(q) - 3, len(q)):
        k = i - 1
        while k >= 0 and s * (q[k][4] - q[k][1]) >= 0: k -= 1
        if k < 0: continue
        m = k
        while m > 0 and s * (q[m-1][4] - q[m-1][1]) < 0: m -= 1
        lv = q[m][1]
        if s * (q[i][4] - lv) > 0 and all(s * (z[4] - lv) <= 0 for z in q[k+1:i]): return True
    return False

def signals(c, btc):
    c15, c1 = resample(c, 900_000), resample(c, 3_600_000)
    i15 = i1 = 0
    for n in range(600, len(c) - 13):
        now = c[n][0] + M5
        while i15 < len(c15) and (c15[i15][0] + 1) * 900_000 <= now: i15 += 1
        while i1 < len(c1) and (c1[i1][0] + 1) * 3_600_000 <= now: i1 += 1
        q, m15, h1 = c[n-48:n+1], c15[max(0, i15-49):i15], c1[max(0, i1-49):i1]
        last = q[-1][4]
        if sum(z[2] - z[3] for z in m15[-14:]) / 14 < 0.0025 * last: continue
        ema = m15[0][4]
        for z in m15: ema += (z[4] - ema) * 2 / 22
        av = sum(z[5] for z in q[-20:]) / 20
        b1 = bias(h1)
        for s in (1, -1):
            if s * btc.get(now // 3_600_000, 0) < 0: continue
            ix = 3 if s > 0 else 2
            pick = min if s > 0 else max
            r5 = pick(z[ix] for z in q[-12:])
            lvl = pick(z[ix] for z in q[-36:-12])
            f = dict(nuemimas=s * (r5 - lvl) < 0 < s * (last - lvl), cisd=cisd(q, s),
                     trendas15m=s * (last - ema) > 0, h1=s * b1 > 0,
                     apimtis=any(s * (z[4] - z[1]) > 0 and z[5] > av for z in q[-3:]))
            score = sum(w for w, k in zip((3, 2, 2, 1, 1), f.values()) if k)
            if score >= 6 and (f["nuemimas"] or f["cisd"]):
                grade = "A+" if f["nuemimas"] and f["cisd"] and score >= 7 else "B"
                yield n, s, grade, f, max(s * (last - r5) * 1.05, 0) / last

def vwap_signals(c, btc):
    day = pv = vol = 0
    for n in range(len(c) - 13):
        t, o, hi, lo, cl, v = c[n]
        if t // 86_400_000 != day: day, pv, vol = t // 86_400_000, 0, 0
        pv += (hi + lo + cl) / 3 * v; vol += v
        if n < 600 or not vol: continue
        vw, q = pv / vol, c[n-20:n]
        av = sum(z[5] for z in q) / 20
        if max(z[2] for z in c[n-11:n+1]) - min(z[3] for z in c[n-11:n+1]) < 0.008 * cl: continue
        if v <= 1.5 * av: continue
        h1 = c[n - (t % 3_600_000) // M5 - 1][4]  # paskutinis užsidaręs 1H
        for s in (1, -1):
            ext = lo if s > 0 else hi
            if s * (h1 - vw) > 0 and s * (ext - vw) < 0 < s * (cl - vw):
                yield n, s, "VWAP", {}, max(s * (cl - ext) * 1.05, 0) / cl

def trade(c, n, s, d, hold):
    e = c[n+1][1]; R = d * e; half = False
    for z in c[n+1:n+1+hold]:
        lo, hi = (z[3], z[2]) if s > 0 else (z[2], z[3])
        if s * (lo - (e if half else e - s * R)) <= 0: return (0.5 if half else -1) - FEE / d
        if s * (hi - (e + s * 1.5 * R)) >= 0: return 1.25 - FEE / d
        if s * (hi - (e + s * R)) >= 0: half = True
    p = s * (c[n+hold][4] - e) / R
    return (0.5 + 0.5 * p if half else p) - FEE / d

def stat(a):
    if not a: return "0 sand."
    return f"{len(a)} sand., pelningų {100*sum(r>0 for r in a)/len(a):.0f}%, suma {sum(a):+.1f}R, vid. {sum(a)/len(a):+.3f}R"

def main(load):
    data = {}
    for p in PAIRS:
        try:
            data[p] = load(p)
            print(p, len(data[p]), "žvakių", flush=True)
        except Exception as e:
            print(p, "praleista:", e, flush=True)
    b = resample(data["BTC"], 3_600_000)
    btc = {b[i][0] + 1: bias(b[max(0, i-48):i+1]) for i in range(len(b))}
    split = data["BTC"][int(len(data["BTC"]) * 0.7)][0]
    for title, fn in (("SMC (dabartinė)", signals), ("VWAP + nuėmimas", vwap_signals)):
        print("\n=====", title, "=====")
        report(data, split, {p: list(fn(c, {} if p == "BTC" else btc)) for p, c in data.items()})

def report(data, split, sig):
    best = []
    for lo, hi in ((0.0035, 0.006), (0.004, 0.009), (0.005, 0.012)):
        for hold in (6, 12):
            rows = []
            for p, c in data.items():
                free = 0
                for n, s, g, f, raw in sig[p]:
                    if n < free or raw > hi: continue
                    rows.append((c[n][0] < split, g, f, trade(c, n, s, max(raw, lo), hold)))
                    free = n + hold
            tr = [r for t, _, _, r in rows if t]
            best.append((sum(tr) / len(tr) if tr else -9, f"SL {lo*100:.2f}-{hi*100:.1f}%, {hold*5} min", rows))
            print(best[-1][1], "| mokymas:", stat(tr))
    _, name, rows = max(best, key=lambda x: x[0])
    test = [x for x in rows if not x[0]]
    print("\nGeriausias:", name, "\nPATIKRA (nenaudoti duomenys):", stat([x[3] for x in test]))
    for g in sorted({x[1] for x in test}): print(" ", g, stat([x[3] for x in test if x[1] == g]))
    for k in (test[0][2] if test else ()):
        print(f"  {k}: yra -> {stat([x[3] for x in test if x[2][k]])} | nėra -> {stat([x[3] for x in test if not x[2][k]])}")

def fake(_):
    random.seed(1); p, out = 100.0, []
    for i in range(3000):
        o = p; p *= 1 + random.gauss(0, 0.003)
        out.append((i * M5, o, max(o, p) * 1.001, min(o, p) * 0.999, p, random.random()))
    return out

if __name__ == "__main__":
    main(fake if "--demo" in sys.argv else fetch)
