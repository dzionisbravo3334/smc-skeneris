"""Donchian 15m-2H (2 metai) ir 4H SuperTrend + 1H Bollinger (4 metai). Su kaštais."""
import json
import time
import urllib.parse
import urllib.request
from collections import deque

POROS = [p + "_USDT" for p in "BTC ETH SOL XRP DOGE ADA LINK AVAX".split()]
KASTAI = 0.00075  # vienai pusei
URL = "https://api.crypto.com/exchange/v1/public/get-candlestick"
DABAR = time.time() * 1000
METAI = 365 * 86_400_000


def atsisiusti(pora, tf, dienos):
    nuo, iki, zv = int(DABAR - dienos * 86_400_000), int(DABAR), {}
    while iki > nuo:
        q = urllib.parse.urlencode({"instrument_name": pora, "timeframe": tf,
                                    "count": 300, "end_ts": iki})
        req = urllib.request.Request(f"{URL}?{q}", headers={"User-Agent": "backtest"})
        for bandymas in range(5):
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    dalis = json.load(r)["result"]["data"]
                break
            except Exception:
                if bandymas == 4:
                    raise
                time.sleep(2 ** bandymas)
        if not dalis:
            break
        for z in dalis:
            zv[int(z["t"])] = (int(z["t"]), float(z["o"]), float(z["h"]),
                               float(z["l"]), float(z["c"]))
        seniausia = min(int(z["t"]) for z in dalis)
        if seniausia >= iki:
            break
        iki = seniausia
        time.sleep(0.05)
    return [zv[t] for t in sorted(zv) if t >= nuo][:-1]


def sujungti(z, minutes, bazine):
    ms, g = minutes * 60_000, {}
    for t, o, h, l, c in z:
        k = t - t % ms
        if k not in g:
            g[k] = [k, o, h, l, c, 1]
        else:
            a = g[k]
            a[2], a[3], a[4], a[5] = max(a[2], h), min(a[3], l), c, a[5] + 1
    return [tuple(a[:5]) for a in g.values() if a[5] == minutes // bazine]


def rma(x, n):
    out, v = [], x[0]
    for a in x:
        v += (a - v) / n
        out.append(v)
    return out


def rodikliai(z):
    """-> ATR10, ATR14, ADX14"""
    tr, p, m = [z[0][2] - z[0][3]], [0.0], [0.0]
    for i in range(1, len(z)):
        _, _, h, l, _ = z[i]
        _, _, ph, pl, pc = z[i - 1]
        tr.append(max(h - l, abs(h - pc), abs(l - pc)))
        up, dn = h - ph, pl - l
        p.append(up if up > dn and up > 0 else 0.0)
        m.append(dn if dn > up and dn > 0 else 0.0)
    a14, p, m = rma(tr, 14), rma(p, 14), rma(m, 14)
    dx = [100 * abs(x - y) / ((x + y) or 1) for x, y in zip(p, m)]
    return rma(tr, 10), a14, rma(dx, 14)


def supertrend(z, atr):
    d, up, dn, out = 1, 0, float("inf"), []
    for i, (_, _, h, l, c) in enumerate(z):
        a, b = (h + l) / 2 - 3 * atr[i], (h + l) / 2 + 3 * atr[i]
        a = max(a, up) if i and z[i - 1][4] > up else a
        b = min(b, dn) if i and z[i - 1][4] < dn else b
        d = 1 if c > dn else -1 if c < up else d
        up, dn = a, b
        out.append(d)
    return out


def rezimas(z1):
    """BTC ankstesnės dienos kaina prieš EMA100."""
    dienos = {t // 86_400_000: c for t, o, h, l, c in z1}
    rez, ema = {}, None
    for n, (d, c) in enumerate(sorted(dienos.items())):
        ema = c if ema is None else ema + (c - ema) * 2 / 101
        if n >= 100:
            rez[d + 1] = 1 if c > ema else -1
    return rez


def kanalas(z, n):
    """i-ajai žvakei: ankstesnių n žvakių max ir min."""
    virs, apac = deque(), deque()
    for i, (_, _, h, l, _) in enumerate(z):
        yield (z[virs[0]][2], z[apac[0]][3]) if i >= n else (None, None)
        while virs and z[virs[-1]][2] <= h:
            virs.pop()
        while apac and z[apac[-1]][3] >= l:
            apac.pop()
        virs.append(i)
        apac.append(i)
        if virs[0] <= i - n:
            virs.popleft()
        if apac[0] <= i - n:
            apac.popleft()


def sandoris(z, atr, i, d, sl_k, trail=None, tp=None):
    """tp: sąrašas su priešinga juosta kiekvienai žvakei."""
    iejimas, R = z[i][4], sl_k * atr[i]
    stop = iejimas - d * R
    for j in range(i + 1, len(z)):
        _, o, h, l, c = z[j]
        if (l <= stop) if d == 1 else (h >= stop):  # SL tikrinamas pirmas
            kaina = min(o, stop) if d == 1 else max(o, stop)
            break
        if tp:
            t = tp[j - 1]
            if (h >= t) if d == 1 else (l <= t):
                kaina = max(o, t) if d == 1 else min(o, t)
                break
        if trail:
            naujas = c - d * trail * atr[j]
            stop = max(stop, naujas) if d == 1 else min(stop, naujas)
    else:
        j, kaina = len(z) - 1, z[-1][4]
    return j, (d * (kaina - iejimas) - KASTAI * (iejimas + kaina)) / R


def ataskaita(vardas, visi, ribos, pavadinimai):
    visi.sort()
    per = [[] for _ in ribos]
    suma = virsune = kritimas = 0.0
    for _, t, r in visi:
        per[sum(t >= x for x in ribos) - 1].append(r)
        suma += r
        virsune = max(virsune, suma)
        kritimas = max(kritimas, virsune - suma)
    ok = all(x and sum(x) > 0 for x in per)
    sav = len(visi) / ((DABAR - ribos[0]) / 604_800_000)
    print(f"\n{vardas}: {'PLIUSE' if ok else 'NEIŠLAIKĖ'}")
    print("  R: " + " | ".join(f"{p} {sum(x) / len(x) if x else 0:+.3f}"
                             for p, x in zip(pavadinimai, per)))
    print(f"  {len(visi)} sand. ({sav:.1f}/sav.) | iš viso {suma:+.0f} R | nuosmukis {kritimas:.0f} R")


def donchian_testas(btc):
    variantai = {"15m, 5 d.": (15, 5), "15m, 15 d.": (15, 15), "30m, 5 d.": (30, 5),
                 "30m, 15 d.": (30, 15), "1H, 15 d.": (60, 15), "2H, 15 d.": (120, 15)}
    rez = {v: [] for v in variantai}
    nuo = DABAR - 2 * METAI
    for pora in POROS:
        z15 = atsisiusti(pora, "15m", 730 + 40)
        print(pora, "15m:", len(z15), flush=True)
        for vardas, (minutes, dienos) in variantai.items():
            z = sujungti(z15, minutes, 15)
            atr = rodikliai(z)[0]
            laisva = 0
            for i, (v, a) in enumerate(kanalas(z, dienos * 1440 // minutes)):
                if v is None or i < laisva or i >= len(z) - 1 or z[i][0] < nuo:
                    continue
                d = btc.get(z[i][0] // 86_400_000, 0)
                if (d == 1 and z[i][4] > v) or (d == -1 and z[i][4] < a):
                    laisva, r = sandoris(z, atr, i, d, 3, trail=3)
                    rez[vardas].append((z[laisva][0], z[i][0], r))
    print("\n===== Donchian, 2 metai =====")
    for vardas, visi in rez.items():
        ataskaita(vardas, visi, [nuo, DABAR - METAI], ["1p", "2p"])


def bollinger_testas(valandines):
    ribos = [DABAR - 4 * METAI, DABAR - 2 * METAI, DABAR - METAI]
    rez = {"TP = priešinga juosta": [], "3 ATR trailing": []}
    for pora, z in valandines.items():
        z4 = sujungti(z, 240, 60)
        atr4, _, adx4 = rodikliai(z4)
        st = supertrend(z4, atr4)
        # raktas = momentas, kai 4H žvakė užsidaro
        trendas = {a[0] + 14_400_000: st[k] for k, a in enumerate(z4) if adx4[k] > 25 and k > 50}
        uzdarymai = {a[0] + 14_400_000 for a in z4}
        atr = rodikliai(z)[1]
        virs, apac = [0.0] * len(z), [0.0] * len(z)
        for i in range(19, len(z)):
            w = [a[4] for a in z[i - 19:i + 1]]
            vid = sum(w) / 20
            std = (sum((x - vid) ** 2 for x in w) / 20) ** 0.5
            virs[i], apac[i] = vid + 2 * std, vid - 2 * std
        d4, signalai = 0, []
        for i in range(len(z)):
            pabaiga = z[i][0] + 3_600_000
            if pabaiga in uzdarymai:
                d4 = trendas.get(pabaiga, 0)
            o, h, l, c = z[i][1:]
            if i < 200 or z[i][0] < ribos[0]:
                continue
            p = z[i - 1]
            if d4 == 1 and p[3] <= apac[i - 1] and c > o:
                signalai.append((i, 1))
            elif d4 == -1 and p[2] >= virs[i - 1] and c < o:
                signalai.append((i, -1))
        for vardas in rez:
            laisva = 0
            for i, d in signalai:
                if i < laisva or i >= len(z) - 1:
                    continue
                if vardas.startswith("TP"):
                    j, r = sandoris(z, atr, i, d, 2.5, tp=virs if d == 1 else apac)
                else:
                    j, r = sandoris(z, atr, i, d, 2.5, trail=3)
                laisva = j
                rez[vardas].append((z[j][0], z[i][0], r))
    print("\n===== 4H SuperTrend + 1H Bollinger, 4 metai =====")
    for vardas, visi in rez.items():
        ataskaita(vardas, visi, ribos, ["seni", "1p", "2p"])


def main():
    valandines = {}
    for pora in POROS:
        valandines[pora] = atsisiusti(pora, "1h", 1460 + 150)
        print(pora, "1H:", len(valandines[pora]), flush=True)
    bollinger_testas(valandines)
    donchian_testas(rezimas(valandines["BTC_USDT"]))


if __name__ == "__main__":
    main()
