"""Tie patys įėjimai, trys išėjimai. Crypto.com vieši duomenys, 1H žvakės, 2 metai.
Paleidimas: pip install requests && python isejimu_testas.py
"""
import time
import requests

POROS = ["BTC_USDT", "ETH_USDT", "SOL_USDT"]
DIENOS = 730
KASTAI = 0.00075  # mokestis ir slippage vienai pusei
URL = "https://api.crypto.com/exchange/v1/public/get-candlestick"
# (tikslas rizikos vienetais R, pozicijos dalis)
ISEJIMAI = {
    "40/35/25 + BE": [(1.2, .40), (2.7, .35), (4.2, .25)],
    "viskas ties TP1": [(1.2, 1.0)],
    "viskas ties TP2": [(2.7, 1.0)],
}


def atsisiusti(pora):
    nuo = int((time.time() - DIENOS * 86400) * 1000)
    iki, zvakes = int(time.time() * 1000), {}
    while iki > nuo:
        r = requests.get(URL, params={"instrument_name": pora, "timeframe": "1h",
                                      "count": 300, "end_ts": iki}, timeout=20)
        r.raise_for_status()
        dalis = r.json()["result"]["data"]
        if not dalis:
            break
        for z in dalis:
            zvakes[int(z["t"])] = (int(z["t"]), float(z["o"]), float(z["h"]),
                                   float(z["l"]), float(z["c"]))
        seniausia = min(int(z["t"]) for z in dalis)
        if seniausia >= iki:
            break
        iki = seniausia
        time.sleep(0.15)
    # paskutinė žvakė dar neužsidariusi
    return [zvakes[t] for t in sorted(zvakes) if t >= nuo][:-1]


def iejimai(z):
    """Dienos trendas + 48 val. viršūnės pramušimas + retestas. -> (indeksas, SL)"""
    ema, dienos_c, diena, trendas = None, None, None, False
    lygis, galioja = None, 0
    for i, (t, o, h, l, c) in enumerate(z):
        d = t // 86_400_000
        if d != diena:  # skaičiuojama tik iš užsidariusių dienų
            if dienos_c is not None:
                ema = dienos_c if ema is None else ema + (dienos_c - ema) * 2 / 51
                trendas = dienos_c > ema
            diena = d
        dienos_c = c
        if i < 1200:  # 50 dienų apšilimas
            continue
        virsune = max(x[2] for x in z[i - 48:i])
        if c > virsune:
            lygis, galioja = virsune, i + 24
        elif lygis and i <= galioja and l <= lygis * 1.002 and c > lygis and c > o:
            sl = min(x[3] for x in z[i - 11:i + 1])
            if trendas and 0.005 <= (c - sl) / c <= 0.06:
                yield i, sl
            lygis = None


def sandoris(z, i, sl, planas):
    iejimas = z[i][4]
    rizika = iejimas - sl
    likutis, r, stop, k = 1.0, 0.0, sl, 0
    kastai = iejimas * KASTAI / rizika
    for j in range(i + 1, len(z)):
        _, o, h, l, c = z[j]
        if l <= stop:  # jei toje pačioje žvakėje ir SL, ir TP, laikome SL
            kaina = min(o, stop)
            r += likutis * (kaina - iejimas) / rizika
            return j, r - kastai - likutis * kaina * KASTAI / rizika
        while k < len(planas) and h >= iejimas + planas[k][0] * rizika:
            tp = iejimas + planas[k][0] * rizika
            dalis = planas[k][1]
            r += dalis * planas[k][0]
            kastai += dalis * tp * KASTAI / rizika
            likutis -= dalis
            stop = iejimas  # po TP1 SL perkeliamas į įėjimą
            k += 1
        if likutis < 1e-9:
            return j, r - kastai
    return None  # neužsidaręs sandoris neskaičiuojamas


def santrauka(rez):
    if not rez:
        return "0 sandorių"
    return (f"{len(rez):4d} sand. | vidurkis {sum(rez) / len(rez):+.3f} R | "
            f"pelningų {100 * sum(x > 0 for x in rez) / len(rez):.0f}%")


def main():
    duomenys = {p: atsisiusti(p) for p in POROS}
    vidurys = (time.time() - DIENOS / 2 * 86400) * 1000
    for vardas, planas in ISEJIMAI.items():
        pusės = ([], [])
        for z in duomenys.values():
            laisva = 0  # viena pozicija porai
            for i, sl in iejimai(z):
                if i <= laisva:
                    continue
                s = sandoris(z, i, sl, planas)
                if s is None:
                    break
                laisva = s[0]
                pusės[z[i][0] >= vidurys].append(s[1])
        islaiko = all(p and sum(p) > 0 for p in pusės)
        print(f"\n{vardas}: {'IŠLAIKĖ' if islaiko else 'NEIŠLAIKĖ'}")
        print("  1 pusė:", santrauka(pusės[0]))
        print("  2 pusė:", santrauka(pusės[1]))


if __name__ == "__main__":
    main()
