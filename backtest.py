"""Retos taisyklės: Donchian ir UT Bot su ATR filtru. Crypto.com, 2 metai, su kaštais."""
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


def i_4h(z):
    g = {}
    for t, o, h, l, c in z:
        k = t - t % 14_400_000
        if k not in g:
            g[k] = [k, o, h, l, c, 1]
        else:
            a = g[k]
            a[2], a[3], a[4], a[5] = max(a[2], h), min(a[3], l), c, a[5] + 1
    return [tuple(a[:5]) for a in g.values() if a[5] == 4]


def donchian(z, atr, i, kanalas):
    """LONG. kanalas=True: išėjimas ties 60 žvakių minimumu, kitaip 3 ATR trailing."""
    iejimas, R = z[i][4], 3 * atr[i]
    stop = iejimas - R
    for j in range(i + 1, len(z)):
        _, o, h, l, c = z[j]
        if kanalas:
            stop = min(a[3] for a in z[j - 60:j])
        if l <= stop:
            kaina = min(o, stop)
            break
        stop = max(stop, c - 3 * atr[j])
    else:
        j, kaina = len(z) - 1, z[-1][4]  # neužsidaręs: vertinama paskutine kaina
    return j, (kaina - iejimas - KASTAI * (iejimas + kaina)) / R


def ut_signalai(z, para):
    """UT Bot + ADX>25 + ATR >= 1.5 x 14 dienų vidurkio. para = žvakių per parą."""
    h, l, c, tr, atr, adx = rodikliai(z)
    ut, lang, sig = ut_stop(c, atr), 14 * para, [0] * len(z)
    for i in range(lang, len(z)):
        if adx[i] <= 25 or atr[i] < 1.5 * sum(atr[i - lang:i]) / lang:
            continue
        if c[i] > ut[i] and c[i - 1] <= ut[i - 1]:
            sig[i] = 1
        elif c[i] < ut[i] and c[i - 1] >= ut[i - 1]:
            sig[i] = -1
    return sig, atr


def santrauka(x):
    n = len(x)
    if n < 2:
        return f"{n} sand."
    v = sum(x) / n
    paklaida = 2 * (sum((a - v) ** 2 for a in x) / (n - 1) / n) ** 0.5
    return (f"{n} sand. ({n / 52:.1f} per sav.) | vid. {v:+.3f} R (±{paklaida:.3f}) | "
            f"pelningų {100 * sum(a > 0 for a in x) / n:.0f}%")


def main():
    vidurys = (time.time() - DIENOS / 2 * 86400) * 1000
    rez = {}

    def vykdyti(vardas, z, nuo, signalas, sandorio_f):
        pusės = rez.setdefault(vardas, ([], []))
        laisva = 0
        for i in range(nuo, len(z) - 1):
            if i < laisva or not signalas(i):
                continue
            t = sandorio_f(i)
            if t is None:
                break
            laisva = t[0]
            pusės[z[i][0] >= vidurys].append(t[1])

    for pora in POROS:
        z1 = atsisiusti(pora)
        print(pora, len(z1), "žvakių", flush=True)
        z4 = i_4h(z1)
        if len(z4) < 500:
            continue
        atr4 = rodikliai(z4)[4]
        virs = lambda i: z4[i][4] > max(a[2] for a in z4[i - 120:i])
        for vardas, kanalas in (("Donchian 4H / 10 d. minimumas", True),
                                ("Donchian 4H / 3 ATR trailing", False)):
            vykdyti(vardas, z4, 200, virs, lambda i: donchian(z4, atr4, i, kanalas))
        for vardas, z, para in (("Retas UT Bot 4H / kopėčios", z4, 6),
                                ("Retas UT Bot 1H / kopėčios", z1, 24)):
            sig, atr = ut_signalai(z, para)
            vykdyti(vardas, z, 14 * para, lambda i: sig[i],
                    lambda i: sandoris(z, atr, i, sig[i], True))
    print("\nSandorių skaičius: visos poros kartu, per vieną iš dviejų metų.")
    for vardas, p in rez.items():
        ok = all(x and sum(x) > 0 for x in p)
        print(f"\n{vardas}: {'ABI PUSĖS PLIUSE' if ok else 'NEIŠLAIKĖ'}")
        print("  1 pusė:", santrauka(p[0]))
        print("  2 pusė:", santrauka(p[1]))


if __name__ == "__main__":
    main()
