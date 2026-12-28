"""Funding testas: einam prieš perpildytą minią. Trys taisyklės, nustatytos iš anksto."""
import json, time, random, sys, urllib.request

PAIRS = "BTC ETH SOL XRP DOGE ADA LINK AVAX SUI LTC DOT".split()
DAYS, H, FEE, SL, HOLD = 730, 3_600_000, 0.0011, 0.05, 72
URL = "https://api.crypto.com/exchange/v1/public/"

def pages(path, start):
    """Lapuoja atgal, kol yra duomenų. Grąžina {laikas: eilutė}."""
    out, end = {}, int(time.time() * 1000)
    while end > start:
        try:
            q = f"{URL}{path}&count=300&start_ts={max(start, end - 300 * H)}&end_ts={end}"
            d = json.load(urllib.request.urlopen(q, timeout=30))["result"]["data"]
        except Exception as e:
            if not out: raise
            print("  senesnių duomenų nėra:", e); break
        new = [z for z in d if int(z["t"]) // H not in out]
        if not new: break
        for z in new: out[int(z["t"]) // H] = z
        end = min(int(z["t"]) for z in d) - 1
        time.sleep(0.15)
    return out

def fetch(sym):
    start = int(time.time() * 1000) - DAYS * 24 * H
    f = pages(f"get-valuations?instrument_name={sym}USD-PERP&valuation_type=funding_hist", start)
    c = pages(f"get-candlestick?instrument_name={sym}USD-PERP&timeframe=H1", start)
    # (valanda, open, high, low, close, funding)
    return [(t, *(float(c[t][k]) for k in "ohlc"), float(f[t]["v"]), float(c[t]["v"])) for t in sorted(c) if t in f]

def trades(rows):
    day = [sum(z[5] for z in rows[max(0, i-23):i+1]) for i in range(len(rows))]
    i = 744
    while i < len(rows) - HOLD - 1:
        past = sorted(day[i-720:i])
        s = -1 if day[i] > past[684] and day[i] > 0 else 1 if day[i] < past[36] and day[i] < 0 else 0
        if not s: i += 1; continue
        e, fund, res = rows[i+1][1], 0.0, None
        for j in range(i + 1, i + 1 + HOLD):
            t, o, h, l, cl, f = rows[j][:6]
            fund -= s * f  # long moka teigiamą funding, short gauna
            if s * ((l if s > 0 else h) / e - 1) <= -SL:
                res = min(-SL, s * (o / e - 1)); break
        if res is None: res = s * (cl / e - 1)
        yield rows[i][0], res + fund - FEE
        i = j + 1

def exit_at(rows, i, s, stop, target, hold):
    """Įėjimas kitos valandos open. SL tikrinamas pirmas."""
    e, fund = rows[i+1][1], 0.0
    for j in range(i + 1, i + 1 + hold):
        t, o, h, l, cl, f = rows[j][:6]
        fund -= s * f
        if s * ((l if s > 0 else h) - stop) <= 0:
            px = o if s * (o - stop) < 0 else stop; break
        if s * ((h if s > 0 else l) - target) >= 0: px = target; break
    else: px = cl
    return s * (px / e - 1) + fund - FEE, j

def value_area(day):
    lo = min(z[3] for z in day); step = (max(z[2] for z in day) - lo) / 40 or 1e-9
    bins = [0.0] * 40
    for z in day: bins[min(39, int(((z[2] + z[3] + z[4]) / 3 - lo) / step))] += z[6]
    a = b = bins.index(max(bins)); got = bins[a]
    while got < 0.7 * sum(bins):
        down = bins[a-1] if a else -1; up = bins[b+1] if b < 39 else -1
        if up >= down: b += 1; got += up
        else: a -= 1; got += down
    return lo + a * step, lo + (b + 1) * step

def profile(rows):
    days = {}
    for z in rows: days.setdefault(z[0] // 24, []).append(z)
    va = {d + 1: value_area(v) for d, v in days.items() if len(v) >= 20}
    atr, free = None, 0
    for i, z in enumerate(rows[:-26]):
        pc = rows[i-1][4] if i else z[1]
        tr = max(z[2] - z[3], abs(z[2] - pc), abs(z[3] - pc))
        atr = tr if atr is None else atr + (tr - atr) / 14
        d = z[0] // 24
        if i < 50 or i < free or d not in va or rows[i-2][0] // 24 != d: continue
        val, vah = va[d]
        for s, edge, far in ((1, val, vah), (-1, vah, val)):
            if s * (rows[i-2][4] - edge) < 0 < min(s * (rows[i-1][4] - edge), s * (z[4] - edge)):
                stop, e = edge - s * 0.5 * atr, rows[i+1][1]
                if s * (far - e) <= 0 or s * (e - stop) <= 0: continue
                r, free = exit_at(rows, i, s, stop, far, 24)
                yield z[0], r
                break

def extreme(rows):
    free = 0
    for i in range(8, len(rows) - 74):
        if i < free: continue
        f8 = sum(z[5] for z in rows[i-7:i+1]); cl = rows[i][4]; w = rows[i-3:i]
        s = (1 if f8 < -0.00025 and cl > max(z[2] for z in w) else
             -1 if f8 > 0.0004 and cl < min(z[3] for z in w) else 0)
        if not s: continue
        e = rows[i+1][1]
        r, free = exit_at(rows, i, s, e * (1 - s * 0.015), e * (1 + s * 0.035), 72)
        yield rows[i][0], r

def stat(a):
    if not a: return "0 sandorių"
    return (f"{len(a)} sand., pelningų {100*sum(r>0 for _, r in a)/len(a):.0f}%, "
            f"vid. {100*sum(r for _, r in a)/len(a):+.3f}% nuo pozicijos")

def main(load):
    data = {}
    for p in PAIRS:
        try:
            data[p] = load(p); print(p, len(data[p]), "valandų", flush=True)
        except Exception as e:
            print(p, "praleista:", e, flush=True)
    first = min(r[0][0] for r in data.values() if r); last = max(r[-1][0] for r in data.values() if r)
    print("Istorija:", (last - first) // 24, "d.")
    if last - first < 300 * 24:
        print("IŠVADA: PER MAŽAI DUOMENŲ, nevertinam"); return
    split = first + (last - first) * 2 // 3
    for title, fn in (("Prieš perpildytą minią", trades), ("Value Area (80 %)", profile),
                      ("Funding ekstremumas", extreme)):
        rows = [x for r in data.values() for x in fn(r)]
        old = [x for x in rows if x[0] < split]; new = [x for x in rows if x[0] >= split]
        ok = all(len(v) >= 50 and sum(r for _, r in v) / len(v) >= 0.001 for v in (old, new))
        print("\n=====", title, "=====")
        print("PIRMA DALIS:", stat(old))
        print("PATIKRA:", stat(new))
        print("IŠVADA:", "IŠLAIKĖ" if ok else "NEIŠLAIKĖ")

def fake(p):
    random.seed(p); x, out = 100.0, []
    for i in range(12000):
        o = x; x *= 1 + random.gauss(0, 0.007)
        out.append((i, o, max(o, x) * 1.002, min(o, x) * 0.998, x, random.gauss(0.00001, 0.00006), random.random()))
    return out

if __name__ == "__main__":
    main(fake if "--demo" in sys.argv else fetch)
