"""3 įėjimai (su ADX>25) x 2 išėjimai. Crypto.com, 1H, 2 metai, su kaštais.
Supaprastintos TradingView indikatorių logikos. Papildomų bibliotekų nereikia.
"""
import json
import time
import urllib.parse
import urllib.request

POROS = ["BTC_USDT", "ETH_USDT", "SOL_USDT", "XRP_USDT",
         "DOGE_USDT", "ADA_USDT", "LINK_USDT", "AVAX_USDT"]
DIENOS = 730
KASTAI = 0.00075  # vienai pusei
URL = "https://api.crypto.com/exchange/v1/public/get-candlestick"


def atsisiusti(pora):
    nuo = int((time.time() - DIENOS * 86400) * 1000)
    iki, zv = int(time.time() * 1000), {}
    while iki > nuo:
        q = urllib.parse.urlencode({"instrument_name": pora, "timeframe": "1h",
                                    "count": 300, "end_ts": iki})
        req = urllib.request.Request(f"{URL}?{q}", headers={"User-Agent": "backtest"})
        with urllib.request.urlopen(req, timeout=20) as r:
            dalis = json.load(r)["result"]["data"]
        if not dalis:
            break
        for z in dalis:
            zv[int(z["t"])] = (int(z["t"]), float(z["o"]), float(z["h"]),
                               float(z["l"]), float(z["c"]))
        seniausia = min(int(z["t"]) for z in dalis)
        if seniausia >= iki:
            break
        iki = seniausia
        time.sleep(0.15)
    return [zv[t] for t in sorted(zv) if t >= nuo][:-1]


def rma(x, n):
    out, v = [], x[0]
    for a in x:
        v += (a - v) / n
        out.append(v)
    return out


def wma(x, n):
    s = n * (n + 1) / 2
    return [sum(x[i - n + 1 + k] * (k + 1) for k in range(n)) / s
            if i >= n - 1 else x[i] for i in range(len(x))]


def rodikliai(z):
    h = [a[2] for a in z]; l = [a[3] for a in z]; c = [a[4] for a in z]
    tr, pdm, mdm = [h[0] - l[0]], [0.0], [0.0]
    for i in range(1, len(z)):
        tr.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm.append(up if up > dn and up > 0 else 0.0)
        mdm.append(dn if dn > up and dn > 0 else 0.0)
    atr, p, m = rma(tr, 10), rma(pdm, 14), rma(mdm, 14)
    atr14 = rma(tr, 14)
    dx = []
    for i in range(len(z)):
        a, b = p[i] / (atr14[i] or 1), m[i] / (atr14[i] or 1)
        dx.append(100 * abs(a - b) / ((a + b) or 1))
    return h, l, c, tr, atr, rma(dx, 14)


def supertrend(h, l, c, atr):
    d, up, dn, out = 1, 0, float("inf"), []
    for i in range(len(c)):
        vid = (h[i] + l[i]) / 2
        a, b = vid - 3 * atr[i], vid + 3 * atr[i]
        a = max(a, up) if i and c[i - 1] > up else a
        b = min(b, dn) if i and c[i - 1] < dn else b
        if c[i] > dn:
            d = 1
        elif c[i] < up:
            d = -1
        up, dn = a, b
        out.append(d)
    return out


def ut_stop(c, atr):
    s, out = c[0], []
    for i, x in enumerate(c):
        pr, k = c[i - 1] if i else x, 2 * atr[i]
        if x > s and pr > s:
            s = max(s, x - k)
        elif x < s and pr < s:
            s = min(s, x + k)
        else:
            s = x - k if x > s else x + k
        out.append(s)
    return out


def signalai(z):
    """-> {pavadinimas: [+1 / -1 / 0]}, atr"""
    h, l, c, tr, atr, adx = rodikliai(z)
    n = len(c)
    hull = wma([2 * a - b for a, b in zip(wma(c, 27), wma(c, 55))], 7)
    st = supertrend(h, l, c, atr)
    ut = ut_stop(c, atr)
    bukle = [0] * n
    for i in range(1, n):
        if st[i] == 1 and hull[i] > hull[i - 1]:
            bukle[i] = 1
        elif st[i] == -1 and hull[i] < hull[i - 1]:
            bukle[i] = -1
    susp, vid = [False] * n, [0.0] * n
    for i in range(19, n):
        w = c[i - 19:i + 1]
        vid[i] = sum(w) / 20
        std = (sum((x - vid[i]) ** 2 for x in w) / 20) ** 0.5
        susp[i] = 2 * std < 1.5 * sum(tr[i - 19:i + 1]) / 20
    s = {"Hull + SuperTrend": [0] * n, "Squeeze": [0] * n, "UT Bot": [0] * n}
    for i in range(20, n):
        if adx[i] <= 25:
            continue
        if bukle[i] != bukle[i - 1]:
            s["Hull + SuperTrend"][i] = bukle[i]
        if susp[i - 1] and not susp[i]:
            s["Squeeze"][i] = 1 if c[i] > vid[i] else -1
        if c[i] > ut[i] and c[i - 1] <= ut[i - 1]:
            s["UT Bot"][i] = 1
        elif c[i] < ut[i] and c[i - 1] >= ut[i - 1]:
            s["UT Bot"][i] = -1
    return s, atr


def sandoris(z, atr, i, d, kopecios):
    iejimas, R = z[i][4], 2 * atr[i]
    if R <= 0:
        return None
    # kainos R vienetais; short atveju apverčiama
    def r(x):
        return d * (x - iejimas) / R
    stop, likutis, suma, k, geriausia = -1.0, 1.0, 0.0, 0, 0.0
    kaina_r = KASTAI * iejimas / R
    kastai = kaina_r
    for j in range(i + 1, len(z)):
        _, o, h, l, c = z[j]
        blog, ger = (r(l), r(h)) if d == 1 else (r(h), r(l))
        if blog <= stop:  # SL tikrinamas pirmas (atsargiai)
            return j, suma + likutis * min(r(o), stop) - kastai - likutis * kaina_r
        if not kopecios:
            if ger >= 2:
                return j, 2 - kastai - kaina_r
            continue
        while k < 2 and ger >= k + 1:
            suma += (k + 1) / 3
            likutis -= 1 / 3
            kastai += kaina_r / 3
            stop = max(stop, 0.0)
            k += 1
        geriausia = max(geriausia, ger)
        if k == 2:  # trailing galioja nuo kitos žvakės
            stop = max(stop, geriausia - 2 * atr[j] / R)
    return None


def santrauka(x):
    if not x:
        return "0 sandorių"
    return (f"{len(x)} sand. | vid. {sum(x) / len(x):+.3f} R | "
            f"pelningų {100 * sum(a > 0 for a in x) / len(x):.0f}%")


def main():
    vidurys = (time.time() - DIENOS / 2 * 86400) * 1000
    rez = {}
    for pora in POROS:
        z = atsisiusti(pora)
        print(pora, len(z), "žvakių", flush=True)
        if len(z) < 500:
            continue
        s, atr = signalai(z)
        for vardas, sig in s.items():
            for kop in (True, False):
                pusės = rez.setdefault((vardas, kop), ([], []))
                laisva = 0
                for i in range(200, len(z)):
                    if not sig[i] or i < laisva:
                        continue
                    t = sandoris(z, atr, i, sig[i], kop)
                    if t is None:
                        break
                    laisva = t[0]
                    pusės[z[i][0] >= vidurys].append(t[1])
    for (vardas, kop), p in rez.items():
        ok = all(x and sum(x) > 0 for x in p)
        print(f"\n{vardas} / {'kopėčios' if kop else 'vienas TP 2R'}: "
              f"{'IŠLAIKĖ' if ok else 'NEIŠLAIKĖ'}")
        print("  1 pusė:", santrauka(p[0]))
        print("  2 pusė:", santrauka(p[1]))


if __name__ == "__main__":
    main()
