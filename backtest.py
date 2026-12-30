"""Daugiau signalų: atšokimai, piramidavimas, daugiau porų. 30m ir 2H, 4 metai."""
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


PAPILDOMOS = [p + "_USDT" for p in "SUI LTC NEAR APT BCH DOT".split()]
RIBOS = [DABAR - 4 * METAI, DABAR - 2 * METAI, DABAR - METAI]


def poros_signalai(z, btc, n, para, atr):
    """-> {tipas: [(uždarymo laikas, įėjimo laikas, R)]}. para = žvakių per parą."""
    rez = {"bazinis": [], "atsokimas": [], "piramide": []}
    laisva = {k: 0 for k in rez}
    ema, lygis, kryptis = z[0][4], None, 0
    trumpas = list(kanalas(z, 2 * para))

    def atidaryti(tipas, i, d):
        j, r = sandoris(z, atr, i, d, 3, trail=3)
        laisva[tipas] = j
        rez[tipas].append((z[j][0], z[i][0], r))
        return j

    bazinis = None  # (įėjimo i, pabaigos j, kryptis, ar pasiekė +1.5R)
    pasiekta = False
    for i, (v, a) in enumerate(kanalas(z, n)):
        t, o, h, l, c = z[i]
        ema += (c - ema) * 2 / 21
        if bazinis and i <= bazinis[1]:
            bi, _, bd = bazinis
            geriausia = bd * ((h if bd == 1 else l) - z[bi][4])
            pasiekta = pasiekta or (i > bi and geriausia >= 1.5 * 3 * atr[bi])
        if v is None or i >= len(z) - 1 or t < RIBOS[0]:
            continue
        d = btc.get(t // 86_400_000, 0)
        pramusimas = 1 if d == 1 and c > v else -1 if d == -1 and c < a else 0
        if pramusimas and pramusimas != kryptis:
            lygis, kryptis = (v if pramusimas == 1 else a), pramusimas
        if kryptis and (d != kryptis or kryptis * (c - lygis) < 0):
            kryptis = 0  # kaina grįžo į kanalą
        if pramusimas and i >= laisva["bazinis"]:
            bazinis, pasiekta = (i, atidaryti("bazinis", i, pramusimas), pramusimas), False
            continue
        # atšokimas nuo EMA20 jau patvirtintame trende
        if (kryptis and not pramusimas and i >= laisva["atsokimas"]
                and (l <= ema if kryptis == 1 else h >= ema)
                and kryptis * (c - ema) > 0 and kryptis * (c - o) > 0):
            atidaryti("atsokimas", i, kryptis)
        # vienas papildymas, kai pirmas sandoris jau +1.5R
        if bazinis and pasiekta and i < bazinis[1] and laisva["piramide"] <= bazinis[0]:
            bd = bazinis[2]
            dv, da = trumpas[i]
            if (c > dv if bd == 1 else c < da):
                atidaryti("piramide", i, bd)
    return rez


def main():
    d30 = {}
    for pora in POROS + PAPILDOMOS:
        try:
            d30[pora] = atsisiusti(pora, "30m", 1460 + 150)
        except Exception as e:
            print(pora, "praleista:", type(e).__name__)
            continue
        print(pora, len(d30[pora]), flush=True)
    for tf, minutes, dienos, n_ema in (("30m, 15 d.", 30, 15, 100), ("2H, 15 d.", 120, 15, 100),
                                       ("2H, 10 d., EMA50", 120, 10, 50)):
        dienu = {t // 86_400_000: c for t, o, h, l, c in d30["BTC_USDT"]}
        btc, e = {}, None
        for k, (diena, c) in enumerate(sorted(dienu.items())):
            e = c if e is None else e + (c - e) * 2 / (n_ema + 1)
            if k >= 100:
                btc[diena + 1] = 1 if c > e else -1
        para = 1440 // minutes
        visos = {}
        for pora, z30 in d30.items():
            z = z30 if minutes == 30 else sujungti(z30, minutes, 30)
            if len(z) > 500:
                visos[pora] = poros_signalai(z, btc, dienos * para, para, rodikliai(z)[0])
        for poru_vardas, sarasas in (("8 poros", POROS), ("14 porų", list(d30))):
            for vardas, tipai in (("tik pramušimai", ["bazinis"]),
                                  ("+ atšokimai", ["bazinis", "atsokimas"]),
                                  ("+ piramidė", ["bazinis", "piramide"]),
                                  ("tik atšokimai", ["atsokimas"]),
                                  ("tik piramidės", ["piramide"])):
                visi = [x for p in sarasas if p in visos for k in tipai for x in visos[p][k]]
                ataskaita(f"{tf} | {poru_vardas} | {vardas}", visi, RIBOS, ["seni", "1p", "2p"])


if __name__ == "__main__":
    main()
