"""Donchian 4H + 3 ATR trailing su BTC 1D EMA100 filtru. 4 metai, su kaštais."""
import json
import time
import urllib.parse
import urllib.request

POROS = ["BTC_USDT", "ETH_USDT", "SOL_USDT", "XRP_USDT",
         "DOGE_USDT", "ADA_USDT", "LINK_USDT", "AVAX_USDT"]
DIENOS = 1460 + 150  # 4 metai + apšilimas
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


def btc_rezimas(z4):
    """{diena: +1 / -1} pagal ankstesnės (užsidariusios) dienos BTC kainą ir EMA100."""
    dienos = {}
    for t, o, h, l, c in z4:
        dienos[t // 86_400_000] = c
    rez, ema = {}, None
    for n, (d, c) in enumerate(sorted(dienos.items())):
        ema = c if ema is None else ema + (c - ema) * 2 / 101
        if n >= 100:
            rez[d + 1] = 1 if c > ema else -1
    return rez


def sandoris_3atr(z, atr, i, d):
    iejimas, R = z[i][4], 3 * atr[i]
    stop = iejimas - d * R
    for j in range(i + 1, len(z)):
        _, o, h, l, c = z[j]
        if (l <= stop) if d == 1 else (h >= stop):
            kaina = min(o, stop) if d == 1 else max(o, stop)
            break
        naujas = c - d * 3 * atr[j]
        stop = max(stop, naujas) if d == 1 else min(stop, naujas)
    else:
        j, kaina = len(z) - 1, z[-1][4]
    return j, (d * (kaina - iejimas) - KASTAI * (iejimas + kaina)) / R


def santrauka(x):
    n = len(x)
    if n < 2:
        return f"{n} sand."
    v = sum(x) / n
    paklaida = 2 * (sum((a - v) ** 2 for a in x) / (n - 1) / n) ** 0.5
    return (f"{n} sand. | vid. {v:+.3f} R (±{paklaida:.3f}) | iš viso {sum(x):+.1f} R | "
            f"pelningų {100 * sum(a > 0 for a in x) / n:.0f}%")


VARIANTAI = {  # leidžiamos kryptys pagal režimą (None = be filtro)
    "Tik LONG be filtro": None,
    "Tik LONG virš BTC EMA100": {1: (1,), -1: ()},
    "LONG virš, SHORT žemiau BTC EMA100": {1: (1,), -1: (-1,)},
}


def main():
    dabar = time.time() * 1000
    metai = 365 * 86_400_000
    ribos = [dabar - 4 * metai, dabar - 2 * metai, dabar - metai]
    btc = btc_rezimas(i_4h(atsisiusti("BTC_USDT")))
    rez = {v: ([], [], []) for v in VARIANTAI}
    for pora in POROS:
        z = i_4h(atsisiusti(pora))
        print(pora, len(z), "4H žvakių", flush=True)
        if len(z) < 500:
            continue
        atr = rodikliai(z)[4]
        for vardas, filtras in VARIANTAI.items():
            laisva = 0
            for i in range(200, len(z) - 1):
                if i < laisva or z[i][0] < ribos[0]:
                    continue
                lang, c = z[i - 120:i], z[i][4]
                d = 1 if c > max(a[2] for a in lang) else -1 if c < min(a[3] for a in lang) else 0
                leidzia = (1,) if filtras is None else filtras.get(btc.get(z[i][0] // 86_400_000), ())
                if d not in leidzia:
                    continue
                laisva, r = sandoris_3atr(z, atr, i, d)
                rez[vardas][sum(z[i][0] >= x for x in ribos) - 1].append(r)
    for vardas, p in rez.items():
        ok = all(x and sum(x) > 0 for x in p)
        print(f"\n{vardas}: {'VISI PERIODAI PLIUSE' if ok else 'NEIŠLAIKĖ'}")
        for pav, x in zip(("SENI 2 metai", "1 pusė      ", "2 pusė      "), p):
            print(f"  {pav}: {santrauka(x)}")


if __name__ == "__main__":
    main()
