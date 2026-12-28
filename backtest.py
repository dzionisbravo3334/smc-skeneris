"""Porų prekyba, grįžimas prie vidurkio ir 3 pakopų įėjimas. 1H, 2 metai."""
import json, math, time, random, sys, urllib.request

PAIRS = "BTC ETH SOL XRP DOGE ADA LINK AVAX SUI LTC DOT".split()
DAYS, H1 = 730, 3_600_000
FEE, FUNDING = 0.0011, 0.0000125  # komisiniai už abi puses; funding už 1H (apytikslis)
URL = "https://api.crypto.com/exchange/v1/public/get-candlestick"

def fetch(sym):
    out, end = {}, int(time.time() * 1000)
    start = end - DAYS * 86_400_000
    while end > start:
        q = f"{URL}?instrument_name={sym}_USDT&timeframe=H1&count=300&end_ts={end}"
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

def pairs(data):
    names = list(data)
    for x, a in enumerate(names):
        for b in names[x+1:]:
            pb = {z[0]: z[4] for z in data[b]}
            rows = [(z[0], z[4], pb[z[0]]) for z in data[a] if z[0] in pb]
            r = [math.log(p / q) for _, p, q in rows]
            ra = [0] + [rows[i][1] / rows[i-1][1] - 1 for i in range(1, len(rows))]
            rb = [0] + [rows[i][2] / rows[i-1][2] - 1 for i in range(1, len(rows))]
            pos, i = None, 168
            while i < len(rows):
                w = r[i-168:i]; m = sum(w) / 168
                sd = math.sqrt(sum((v - m) ** 2 for v in w) / 168) or 1e-9
                z = (r[i] - m) / sd
                if pos:
                    s, ea, eb, j = pos
                    if s * z >= 0 or abs(z) > 4 or i - j >= 72:
                        gain = s * ((rows[i][1] / ea - 1) - (rows[i][2] / eb - 1)) / 2
                        yield rows[j][0], gain - FEE
                        pos = None
                elif 2 < abs(z) < 4 and corr(ra[i-168:i], rb[i-168:i]) > 0.7:
                    pos = (-1 if z > 0 else 1, rows[i][1], rows[i][2], i)
                i += 1

def corr(x, y):
    mx, my = sum(x) / len(x), sum(y) / len(y)
    top = sum((p - mx) * (q - my) for p, q in zip(x, y))
    return top / (math.sqrt(sum((p - mx) ** 2 for p in x) * sum((q - my) ** 2 for q in y)) or 1e-9)

def adx(c):
    tr = up = dn = dx = None
    out = [100.0]
    for p, z in zip(c, c[1:]):
        u, d = z[2] - p[2], p[3] - z[3]
        t = max(z[2] - z[3], abs(z[2] - p[4]), abs(z[3] - p[4]))
        u, d = (u if u > d and u > 0 else 0), (d if d > u and d > 0 else 0)
        tr = t if tr is None else tr + (t - tr) / 14
        up = u if up is None else up + (u - up) / 14
        dn = d if dn is None else dn + (d - dn) / 14
        x = 100 * abs(up - dn) / (up + dn) if up + dn else 0
        dx = x if dx is None else dx + (x - dx) / 14
        out.append(dx)
    return out

def revert(data):
    for c in data.values():
        a, i = adx(c), 100
        while i < len(c) - 50:
            def band(k):
                w = [z[4] for z in c[k-19:k+1]]; m = sum(w) / 20
                sd = math.sqrt(sum((v - m) ** 2 for v in w) / 20)
                return m - 2.5 * sd, m + 2.5 * sd
            prev, cur = c[i-1], c[i]
            lo, hi = band(i-1); lo2, hi2 = band(i)
            s = 1 if prev[4] < lo and cur[4] > lo2 else -1 if prev[4] > hi and cur[4] < hi2 else 0
            if not s or a[i] >= 25 or prev[5] <= 1.5 * sum(z[5] for z in c[i-21:i-1]) / 20:
                i += 1; continue
            e = c[i+1][1]
            stop = min(prev[3], cur[3]) if s > 0 else max(prev[2], cur[2])
            ema = c[i-60][4]
            for z in c[i-59:i+1]: ema += (z[4] - ema) * 2 / 21
            if s * (e - stop) <= 0 or s * (ema - e) <= 0: i += 1; continue
            px = None
            for j in range(i + 1, i + 49):
                _, o, h, l, cl, _ = c[j]
                if s * ((l if s > 0 else h) - stop) <= 0: px = o if s * (o - stop) < 0 else stop; break
                if s * ((h if s > 0 else l) - ema) >= 0: px = ema; break
                ema += (cl - ema) * 2 / 21
            if px is None: px = c[j][4]
            yield cur[0], s * (px / e - 1) - FEE - FUNDING * (j - i)
            i = j + 1

def grid(data):
    for c in data.values():
        for s in (1, -1):
            i = 120
            while i < len(c) - 100:
                w = c[i-120:i]
                level = min(z[3] for z in w) if s > 0 else max(z[2] for z in w)
                orders = [(level * (1 + s * k), size) for k, size in ((0.01, 0.2), (0.005, 0.3), (0.0, 0.5))]
                if s * (c[i-1][4] - orders[0][0] * (1 + s * 0.005)) < 0: i += 1; continue
                stop = level * (1 - s * 0.01)
                size = cost = 0; first = None; px = None
                for j in range(i, i + 72):
                    t, o, h, l, cl, _ = c[j]
                    target = cost / size * (1 + s * 0.01) if size else None
                    filled = False
                    while orders and s * ((l if s > 0 else h) - orders[0][0]) < 0:
                        price, q = orders.pop(0); size += q; cost += price * q; filled = True
                        if first is None: first = j
                    if size and s * ((l if s > 0 else h) - stop) <= 0: px = stop; break
                    if size and not filled and target and s * ((h if s > 0 else l) - target) >= 0: px = target; break
                    if first is None and j - i >= 23: break
                    if first is not None and j - first >= 48: px = cl; break
                if size:
                    px = px or c[j][4]
                    yield c[first][0], size * (s * (px / (cost / size) - 1) - 0.00075 - FUNDING * (j - first))
                i = j + 1

def stat(rows):
    if not rows: return "0"
    total = sum(r for _, r in rows)
    return f"{len(rows)} sand., pelningų {100*sum(r>0 for _, r in rows)/len(rows):.0f}%, vid. {100*total/len(rows):+.3f}%, suma {100*total:+.1f}%"

def main(load):
    data = {}
    for p in PAIRS:
        try:
            data[p] = load(p); print(p, len(data[p]), "žvakių", flush=True)
        except Exception as e:
            print(p, "praleista:", e, flush=True)
    b = data["BTC"]
    split = b[0][0] + (b[-1][0] - b[0][0]) * 2 // 3
    for title, fn in (("Porų prekyba", pairs), ("Grįžimas prie vidurkio", revert), ("3 pakopų įėjimas", grid)):
        rows = list(fn(data))
        old = [x for x in rows if x[0] < split]; new = [x for x in rows if x[0] >= split]
        ok = all(len(v) >= 100 and sum(r for _, r in v) / len(v) >= 0.0005 for v in (old, new))
        print("\n=====", title, "=====")
        print("PIRMA DALIS:", stat(old))
        print("PATIKRA:", stat(new))
        print("IŠVADA:", "IŠLAIKĖ" if ok else "NEIŠLAIKĖ", flush=True)

def fake(p):
    random.seed(p); x, out = 100.0, []
    for i in range(3000):
        o = x; x *= 1 + random.gauss(0, 0.006)
        out.append((i * H1, o, max(o, x) * 1.002, min(o, x) * 0.998, x, random.random() ** 3))
    return out

if __name__ == "__main__":
    main(fake if "--demo" in sys.argv else fetch)
