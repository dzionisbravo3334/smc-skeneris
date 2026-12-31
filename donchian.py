"""Gyvas signalų skeneris: Donchian 15 d., 30m, BTC EMA100 filtras, piramidė, 3 ATR trailing.
Sandorių nevykdo. Aplinkos kintamieji: TG_TOKEN, TG_CHAT_ID
"""
import json
import os
import time
import urllib.parse
import urllib.request

POROS = [p + "_USDT" for p in "BTC ETH SOL XRP DOGE ADA LINK AVAX".split()]
URL = "https://api.crypto.com/exchange/v1/public/get-candlestick"
BAR = 1_800_000
N, TRUMPAS = 15 * 48, 2 * 48
BUSENA = "donchian_busena.json"
VELIAUSIA = 3 * 3_600_000  # senesnių įėjimų nesiunčiame


def atsisiusti(pora, tf, ms, kiek):
    iki, zv = int(time.time() * 1000), {}
    while len(zv) < kiek:
        q = urllib.parse.urlencode({"instrument_name": pora, "timeframe": tf,
                                    "count": 300, "end_ts": iki})
        req = urllib.request.Request(f"{URL}?{q}", headers={"User-Agent": "donchian"})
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
        time.sleep(0.05)
    visos = [zv[t] for t in sorted(zv)]
    dabar = time.time() * 1000
    uzdarytos = [z for z in visos if z[0] + ms <= dabar]
    return uzdarytos, visos[-1][4]  # ir paskutinė kaina


def atr10(z):
    out, v = [], z[0][2] - z[0][3]
    for i, (_, _, h, l, _) in enumerate(z):
        pc = z[i - 1][4] if i else z[i][4]
        v += (max(h - l, abs(h - pc), abs(l - pc)) - v) / 10
        out.append(v)
    return out


def btc_rezimas():
    z, _ = atsisiusti("BTC_USDT", "1D", 86_400_000, 450)
    rez, ema = {}, None
    for n, (t, o, h, l, c) in enumerate(z):
        ema = c if ema is None else ema + (c - ema) * 2 / 101
        if n >= 100:
            rez[t // 86_400_000 + 1] = 1 if c > ema else -1
    return rez


def eiga(z, atr, i, d, stop):
    """Nuo įėjimo žvakės i: (išėjimo indeksas arba None, dabartinis / išėjimo stop)."""
    for j in range(i + 1, len(z)):
        _, o, h, l, c = z[j]
        if (l <= stop) if d == 1 else (h >= stop):
            return j, stop
        naujas = c - d * 3 * atr[j]
        stop = max(stop, naujas) if d == 1 else min(stop, naujas)
    return None, stop


def nauji_iejimai(z, atr, btc):
    """Atkuria taisykles per turimą istoriją -> [(tipas, indeksas, kryptis)]."""
    rez, bazinis, pasiekta, prideta = [], None, False, False
    for i in range(N, len(z)):
        t, o, h, l, c = z[i]
        if bazinis and bazinis[1] is not None and i >= bazinis[1]:
            bazinis = None
        if bazinis and i > bazinis[0]:
            bi, _, bd = bazinis
            pasiekta = pasiekta or bd * ((h if bd == 1 else l) - z[bi][4]) >= 4.5 * atr[bi]
        d = btc.get(t // 86_400_000, 0)
        lang = z[i - N:i]
        if not bazinis:
            if (d == 1 and c > max(a[2] for a in lang)) or (d == -1 and c < min(a[3] for a in lang)):
                j, _ = eiga(z, atr, i, d, c - d * 3 * atr[i])
                bazinis, pasiekta, prideta = (i, j, d), False, False
                rez.append(("Pramušimas", i, d))
        elif pasiekta and not prideta:
            bd, trump = bazinis[2], z[i - TRUMPAS:i]
            if (c > max(a[2] for a in trump)) if bd == 1 else (c < min(a[3] for a in trump)):
                rez.append(("Piramidė", i, bd))
                prideta = True
    return rez


def siusti(tekstas):
    token, chat = os.environ["TG_TOKEN"], os.environ["TG_CHAT_ID"]
    data = urllib.parse.urlencode({"chat_id": chat, "text": tekstas}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage",
                               data=data, timeout=15).close()
    except Exception as e:  # klaidos tekste gali būti žetonas
        raise RuntimeError(f"Telegram klaida: {type(e).__name__}") from None
    print(tekstas)


def issaugoti(b):
    with open(BUSENA, "w", encoding="utf-8") as f:
        json.dump(b, f, indent=1)


def f(x):
    return f"{x:.6g}"


def pastaba(pora, z, btc):
    """Kiek trūksta, kad kita 30 min. žvakė pramuštų 15 d. lygį."""
    t, c = z[-1][0] + BAR, z[-1][4]
    d = btc.get(z[-1][0] // 86_400_000, 0)
    lygis = max(a[2] for a in z[-N:]) if d == 1 else min(a[3] for a in z[-N:])
    return {"pora": pora, "laikas": t, "kryptis": d, "kaina": c, "lygis": lygis,
            "truksta": round(max(0.0, d * (lygis - c) / c * 100), 2)}


def main():
    pirmas = not os.path.exists(BUSENA)
    busena = {}
    if not pirmas:
        with open(BUSENA, encoding="utf-8") as fh:
            busena = json.load(fh)
    else:
        siusti("✅ Donchian 30m skeneris įjungtas. Signalai ateis nuo šiol.")
        issaugoti(busena)
    btc = btc_rezimas()
    bukle = []
    for pora in POROS:
        z, kaina = atsisiusti(pora, "30m", BAR, 4500)
        atr = atr10(z)
        laikai = {a[0]: i for i, a in enumerate(z)}
        bukle.append(pastaba(pora, z, btc))
        b = bukle[-1]
        kr = {1: "LONG", -1: "SHORT", 0: "-"}[b["kryptis"]]
        print(f"{pora:10} {kr:5} kaina {f(b['kaina'])} | lygis {f(b['lygis'])} | "
              f"trūksta {b['truksta']:.2f} %", flush=True)
        # 1) atviri sandoriai: išėjimas ir stop atnaujinimas
        for raktas, s in list(busena.items()):
            if s["pora"] != pora or s["t"] not in laikai:
                continue
            i, d = laikai[s["t"]], s["d"]
            j, stop = eiga(z, atr, i, d, s["pradinis"])
            vardas = f"{pora} {'LONG' if d == 1 else 'SHORT'} ({s['tipas']})"
            if j is not None:
                siusti(f"❌ {vardas}: pasiektas SL {f(stop)}. Uždaryti, jei dar atidaryta.")
                del busena[raktas]
                issaugoti(busena)
            elif d * (stop - s["stop"]) >= 0.5 * atr[-1]:
                siusti(f"🔧 {vardas}: perkelkite SL į {f(stop)}")
                s["stop"] = stop
                issaugoti(busena)
        # 2) nauji įėjimai
        for tipas, i, d in nauji_iejimai(z, atr, btc):
            t = z[i][0]
            if time.time() * 1000 - (t + BAR) > VELIAUSIA:
                continue
            if any(s["pora"] == pora and s["tipas"] == tipas for s in busena.values()):
                continue
            j, _ = eiga(z, atr, i, d, z[i][4] - d * 3 * atr[i])
            if j is not None:
                continue
            c, sl = z[i][4], z[i][4] - d * 3 * atr[i]
            nutolo = d * (kaina - c) / abs(c - sl)
            ispejimas = "\n⚠️ Kaina jau nubėgo, verčiau praleisti." if nutolo > 0.25 else ""
            siusti(f"{'🟢 LONG' if d == 1 else '🔴 SHORT'} {pora} ({tipas}, 30m)\n"
                   f"Signalo kaina: {f(c)} | dabar: {f(kaina)}\nSL: {f(sl)} "
                   f"({abs(c - sl) / c:.1%})\nTP nėra, SL bus perkeliamas.{ispejimas}")
            busena[f"{pora}|{tipas}|{t}"] = {"pora": pora, "tipas": tipas, "d": d, "t": t,
                                             "pradinis": sl, "stop": sl}
            issaugoti(busena)
    # keičiasi tik užsidarius naujai 30 min. žvakei arba pasikeitus sandoriams
    with open("bukle.json", "w", encoding="utf-8") as fh:
        json.dump({"laikas": max(x["laikas"] for x in bukle), "poros": bukle,
                   "sandoriai": list(busena.values())}, fh, indent=1)


if __name__ == "__main__":
    main()
