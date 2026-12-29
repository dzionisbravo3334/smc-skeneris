"""Mažesnių laikotarpių testas (8 poros): Donchian 4H + BTC 1D EMA filtras. 4 metai, su kaštais."""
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


# vardas: (žvakės valandos, pramušimo dienos, ATR daugiklis)
VARIANTAI = {
    "4H, 15 d. (palyginimui)": (4, 15, 3.0),
    "2H, 15 d.": (2, 15, 3.0),
    "2H, 7 d.": (2, 7, 3.0),
    "1H, 15 d.": (1, 15, 3.0),
    "1H, 5 d.": (1, 5, 3.0),
    "1H, 15 d., platus 6 ATR": (1, 15, 6.0),
}


def sujungti(z, val):
    ms, g = val * 3_600_000, {}
    for t, o, h, l, c in z:
        k = t - t % ms
        if k not in g:
            g[k] = [k, o, h, l, c, 1]
        else:
            a = g[k]
            a[2], a[3], a[4], a[5] = max(a[2], h), min(a[3], l), c, a[5] + 1
    return [tuple(a[:5]) for a in g.values() if a[5] == val]


def btc_rezimas(z4, n_ema):
    dienos = {}
    for t, o, h, l, c in z4:
        dienos[t // 86_400_000] = c
    rez, ema = {}, None
    for n, (d, c) in enumerate(sorted(dienos.items())):
        ema = c if ema is None else ema + (c - ema) * 2 / (n_ema + 1)
        if n >= 100:
            rez[d + 1] = 1 if c > ema else -1
    return rez


def sandoris_atr(z, atr, i, d, k):
    iejimas, R = z[i][4], k * atr[i]
    stop = iejimas - d * R
    for j in range(i + 1, len(z)):
        _, o, h, l, c = z[j]
        if (l <= stop) if d == 1 else (h >= stop):
            kaina = min(o, stop) if d == 1 else max(o, stop)
            break
        naujas = c - d * k * atr[j]
        stop = max(stop, naujas) if d == 1 else min(stop, naujas)
    else:
        j, kaina = len(z) - 1, z[-1][4]
    return j, (d * (kaina - iejimas) - KASTAI * (iejimas + kaina)) / R


def main():
    dabar = time.time() * 1000
    metai = 365 * 86_400_000
    ribos = [dabar - 4 * metai, dabar - 2 * metai, dabar - metai]
    valandines = {}
    for pora in POROS:
        valandines[pora] = atsisiusti(pora)
        print(pora, len(valandines[pora]), flush=True)
    btc = btc_rezimas(valandines["BTC_USDT"], 100)
    for vardas, (val, dienos, k) in VARIANTAI.items():
        visi = []  # (uždarymo laikas, įėjimo laikas, R)
        N = dienos * 24 // val
        for pora, z1 in valandines.items():
            z = sujungti(z1, val)
            atr = rodikliai(z)[4]
            laisva = 0
            for i in range(max(200, N), len(z) - 1):
                if i < laisva or z[i][0] < ribos[0]:
                    continue
                d = btc.get(z[i][0] // 86_400_000, 0)
                c, lang = z[i][4], z[i - N:i]
                if not ((d == 1 and c > max(a[2] for a in lang)) or
                        (d == -1 and c < min(a[3] for a in lang))):
                    continue
                laisva, r = sandoris_atr(z, atr, i, d, k)
                visi.append((z[laisva][0], z[i][0], r))
        visi.sort()
        suma = virsune = kritimas = 0.0
        serija = ilgiausia = 0
        per = ([], [], [])
        for _, t, r in visi:
            suma += r
            virsune = max(virsune, suma)
            kritimas = max(kritimas, virsune - suma)
            serija = serija + 1 if r <= 0 else 0
            ilgiausia = max(ilgiausia, serija)
            per[sum(t >= x for x in ribos) - 1].append(r)
        ok = all(x and sum(x) > 0 for x in per)
        vid = [sum(x) / len(x) if x else 0 for x in per]
        print(f"\n{vardas}: {'PLIUSE' if ok else 'NEIŠLAIKĖ'}")
        print(f"  R: seni {vid[0]:+.3f} | 1p {vid[1]:+.3f} | 2p {vid[2]:+.3f}")
        print(f"  {len(visi)} sand. ({len(visi) / 208:.1f}/sav.) | iš viso {suma:+.0f} R")
        print(f"  nuosmukis {kritimas:.0f} R | nuostolių iš eilės {ilgiausia}")


if __name__ == "__main__":
    main()
