#!/usr/bin/env python3
"""SMC A+/B setup scanner -> Telegram alert.

Ta pati logika kaip puslapyje "Setupu skeneris". Naudoja tik Python standartine
biblioteka. Duomenys: viesas Crypto.com Exchange API (spot, be rakto).

Aplinkos kintamieji:
  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID  - butini siuntimui (be ju tik isspausdina)
  BALANCE, RISK_PCT, LEVERAGE       - pozicijos dydziui (numatyta 1000, 1, 20)
"""
import datetime
import json
import os
import sys
import time
import urllib.parse
import urllib.request

API = os.environ.get("API_BASE", "https://api.crypto.com/exchange/v1")
TG = os.environ.get("TELEGRAM_API", "https://api.telegram.org")
PAIRS = ["ETH_USDT", "BTC_USDT", "SOL_USDT", "XRP_USDT",
         "DOGE_USDT", "ADA_USDT", "LINK_USDT", "AVAX_USDT",
         "SUI_USDT", "LTC_USDT", "DOT_USDT", "NEAR_USDT"]   # jei poros birzoje nera - tiesiog praleidžia
STATE_FILE = os.environ.get("STATE_FILE", "state.json")
RAW = {}
TP_MULTS = (0.5, 0.75, 1.0, 1.5)   # sekami vienu metu; zinutese rodomi 0,5R ir 1R
MIN_SL = 0.008               # PLATUS SL ne siauresnis nei 0,8 % kainos (buvo 0,7)
MAX_SL = 0.015               # platesnis nei 1,5 % SL - ne scalp, signalo nera (buvo 1,2)
MIN_SL2 = 0.005              # SIAURAS SL (pagal M5) ne siauresnis nei 0,5 % (buvo 0,3; komisiniai 0,3 % SL = ~0,37R)
FEE = 0.0011                 # taker abiem pusem, dalis pozicijos vertes
MAX_AGE = 4 * 3600 * 1000    # signalas uzdaromas po 4 val.
SEND_B = True                # True = siusti ir B signalus; False = tik A+ (B tik sekamas)
SUMMARY_HOUR = 6             # kasdiene ataskaita ~06:00 UTC (08:00 Lietuvos laiku)
NEUTRAL_4H = True            # B/C leidzia ir kai 4H neutralus, jei 1H sutampa (A+ visada reikalauja 4H)
MSS_BARS = 18                # M5 pivotas ieskomas per pastarasias N zvakiu (buvo 14)
MSS_RECENT = 4               # displacement zvake ieskoma per pastarasias N zvakiu (buvo 3)
MSS_BODY = 0.8               # displacement kūnas >= tiek vidutinio kūno (buvo 1.0)
COOLDOWN = 90 * 60 * 1000    # ta pati pora+kryptis nesiunciama pakartotinai per 90 min
NAMES = ["4H", "1H", "nuėmimas", "FVG", "OB", "Prem/Disc", "M5"]
KIND_RANK = {"WATCH": 0, "SOFT": 1, "TRADE": 2}


def num(name, default):
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return float(default)


BAL, RISK, LEV = num("BALANCE", 1000), num("RISK_PCT", 1), num("LEVERAGE", 20)


# ---------------------------------------------------------------- duomenys
def fetch(sym, tf):
    q = urllib.parse.urlencode({"instrument_name": sym, "timeframe": tf, "count": 60})
    req = urllib.request.Request(f"{API}/public/get-candlestick?{q}",
                                 headers={"User-Agent": "smc-alert/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        j = json.load(r)
    if j.get("code", 0) != 0:
        raise RuntimeError(f"{sym} {tf}: API kodas {j.get('code')} {j.get('message', '')}")
    RAW[(sym, tf)] = len(j["result"]["data"])
    out = []
    for d in j["result"]["data"]:
        g = lambda a, b: d[a] if a in d else d[b]
        out.append({"o": float(g("o", "open")), "h": float(g("h", "high")),
                    "l": float(g("l", "low")), "c": float(g("c", "close")),
                    "t": g("t", "timestamp")})
    out.sort(key=lambda z: z["t"])
    out = out[-50:]
    if len(out) < 30:
        raise RuntimeError(f"{sym} {tf}: per mažai žvakių ({len(out)})")
    return out


# ------------------------------------------------------------------- logika
def piv(c, n):
    H, L = [], []
    for i in range(n, len(c) - n):
        h = l = True
        for j in range(1, n + 1):
            if c[i]["h"] <= c[i - j]["h"] or c[i]["h"] <= c[i + j]["h"]:
                h = False
            if c[i]["l"] >= c[i - j]["l"] or c[i]["l"] >= c[i + j]["l"]:
                l = False
        if h:
            H.append(i)
        if l:
            L.append(i)
    return H, L


def bias(c):
    H, L = piv(c, 2)
    h, l = H[-2:], L[-2:]
    if len(h) < 2 or len(l) < 2:
        return 0
    up = c[h[1]]["h"] > c[h[0]]["h"] and c[l[1]]["l"] > c[l[0]]["l"]
    dn = c[h[1]]["h"] < c[h[0]]["h"] and c[l[1]]["l"] < c[l[0]]["l"]
    return 1 if up else -1 if dn else 0


def smc(x):
    b4, b1 = bias(x["k4"]), bias(x["k1"])
    c, q = x["c15"], x["c5"]
    n, a, last = len(c), x["a"], x["last"]
    H, L = piv(c, 2)
    bd = [abs(z["c"] - z["o"]) for z in q[-20:]]
    ab = sum(bd) / len(bd)
    ql = q[-1]["c"]
    best = None
    for s in (1, -1):
        P = L if s > 0 else H
        pools = [(c[i]["l"] if s > 0 else c[i]["h"]) for i in P if n - 48 <= i < n - 20]
        lvl = (min(pools) if s > 0 else max(pools)) if pools else None
        rw = c[-20:]
        sx = min(z["l"] for z in rw) if s > 0 else max(z["h"] for z in rw)
        sweep = lvl is not None and ((sx < lvl and last > lvl) if s > 0 else (sx > lvl and last < lvl))
        fvg = False
        for i in range(max(2, n - 20), n):
            cond = c[i - 2]["h"] < c[i]["l"] if s > 0 else c[i - 2]["l"] > c[i]["h"]
            if cond:
                gl = c[i - 2]["h"] if s > 0 else c[i]["h"]
                gh = c[i]["l"] if s > 0 else c[i - 2]["l"]
                later = c[i + 1:]
                filled = any(z["l"] <= gl for z in later) if s > 0 else any(z["h"] >= gh for z in later)
                if not filled and gl - .6 * a <= last <= gh + .6 * a:
                    fvg = True
        ob, j, bm = False, -1, 0
        for i in range(max(1, n - 25), n):
            v = s * (c[i]["c"] - c[i]["o"])
            if v > bm:
                bm, j = v, i
        if j > 0:
            for k in range(j - 1, max(0, j - 6) - 1, -1):
                if s * (c[k]["c"] - c[k]["o"]) < 0:
                    ob = c[k]["l"] - .5 * a <= last <= c[k]["h"] + .5 * a
                    break
        retr = -1
        if s > 0 and H:
            ih = H[-1]
            il = next((i for i in reversed(L) if i < ih), None)
            if il is not None and c[ih]["h"] != c[il]["l"]:
                retr = (c[ih]["h"] - last) / (c[ih]["h"] - c[il]["l"])
        if s < 0 and L:
            il = L[-1]
            ih = next((i for i in reversed(H) if i < il), None)
            if ih is not None and c[ih]["h"] != c[il]["l"]:
                retr = (last - c[il]["l"]) / (c[ih]["h"] - c[il]["l"])
        disc = .5 <= retr <= 1.5
        pH, pL = piv(q, 1)
        cand = [i for i in (pH if s > 0 else pL) if i >= len(q) - MSS_BARS]
        pi = cand[-1] if cand else None
        mss = (pi is not None
               and ((ql > q[pi]["h"]) if s > 0 else (ql < q[pi]["l"]))
               and any(s * (z["c"] - z["o"]) > MSS_BODY * ab for z in q[-MSS_RECENT:]))
        items = [(s * b4 > 0, 2), (s * b1 > 0, 1), (sweep, 2), (fvg, 1),
                 (ob, 1), (disc, 1), (mss, 1)]
        score = sum(w for ok, w in items if ok)
        ref = sx if sweep else (min(z["l"] for z in c[-12:]) if s > 0 else max(z["h"] for z in c[-12:]))
        d = max(abs(last - ref) + .15 * a, .5 * a, MIN_SL * last)
        ok_sl = d <= MAX_SL * last
        a5 = sum(z["h"] - z["l"] for z in q[-14:]) / 14                      # siauras SL: pagal paskutines M5
        ref5 = min(z["l"] for z in q[-6:]) if s > 0 else max(z["h"] for z in q[-6:])
        d2 = min(d, max(abs(last - ref5) + .25 * a5, MIN_SL2 * last))
        # kryptis leidziama: 4H sutampa, arba 4H neutralus ir 1H sutampa
        trend = s * b4 > 0 or (NEUTRAL_4H and b4 == 0 and s * b1 > 0)
        verdict = ("TRADE" if s * b4 > 0 and ok_sl and mss and s * b1 > 0 and score >= 7
                   else "SOFT" if trend and ok_sl and mss and score >= 6 else "NO")
        watch = verdict == "NO" and trend and ok_sl and score >= 6   # be M5: tik sekam
        rank = 3 if verdict == "TRADE" else 2 if verdict == "SOFT" else 1 if watch else 0
        m = {"s": s, "score": score, "ok": [ok for ok, _ in items], "d": d,
             "sl": last - s * d, "tp1": last + s * d, "verdict": verdict, "watch": watch,
             "d2": d2, "sl2": last - s * d2, "rank": rank, "al": s * b4 > 0}
        # renkames kryptį, kuri galėtų duoti signalą (ne tiesiog didesnį balą)
        if best is None or (m["rank"], m["score"], m["al"]) > (best["rank"], best["score"], best["al"]):
            best = m
    return best


def analyse(sym):
    k15, k5 = fetch(sym, "15m"), fetch(sym, "5m")
    k1, k4 = fetch(sym, "1h"), fetch(sym, "4h")
    a = sum(z["h"] - z["l"] for z in k15[-14:]) / 14
    x = {"c15": k15, "c5": k5, "k1": k1, "k4": k4, "a": a, "last": k15[-1]["c"],
         "sym": sym.replace("_", "/")}
    x["smc"] = smc(x)
    x["tm"] = [k15[-1]["t"], k5[-1]["t"], k1[-1]["t"], k4[-1]["t"]]
    return x


# ----------------------------------------------------------------- pranesimai
def message(x):
    m, s = x["smc"], x["smc"]["s"]
    kind = "A+" if m["verdict"] == "TRADE" else "B (švelnesnis)"
    last, d = x["last"], m["d2"]            # rodomas siauras (scalp) planas
    dec = 2 if last >= 100 else 3 if last >= 1 else 5
    f = lambda v: f"{v:.{dec}f}"
    risk = BAL * RISK / 100
    qty = risk / d
    base = x["sym"].split("/")[0]
    checks = " ".join(("✓" if ok else "✗") + nm for ok, nm in zip(m["ok"], NAMES))
    side = "BUY (LONG)" if s > 0 else "SELL (SHORT)"
    return "\n".join([
        f"🔔 {x['sym']} {side} · {kind} {m['score']}/9",
        f"Įėjimas: {f(last)}",
        f"SL: {f(last - s * d)} ({d / last * 100:.2f} %)",
        f"TP1 (0,5R): {f(last + s * .5 * d)}  → paimk pusę, SL į įėjimą",
        f"TP2 (1R): {f(last + s * d)}",
        f"Dydis: {qty:.3f} {base} · marža ~{qty * last / LEV:.2f} · rizika {risk:.2f} USDT",
        checks,
        "Ne finansinis patarimas. Patikrink grafike prieš atidarydamas. Kaina iš Crypto.com spot.",
    ])


def send(text):
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("[be Telegram raktų] " + text.replace("\n", " | "))
        return
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    with urllib.request.urlopen(urllib.request.Request(f"{TG}/bot{token}/sendMessage", data=data), timeout=20) as r:
        if r.status != 200:
            raise RuntimeError(f"Telegram klaida {r.status}")


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def now_ms():
    return int(float(os.environ.get("NOW_MS") or time.time() * 1000))


def tms(t):
    try:
        return float(t)
    except (TypeError, ValueError):
        return datetime.datetime.fromisoformat(str(t).replace("Z", "+00:00")).timestamp() * 1000


def cooling(sym, s, kind, now, pool):
    """True, jei ta pati pora+kryptis jau gavo tokio ar aukštesnio lygio signalą per COOLDOWN.
    C (WATCH) niekada neblokuoja; B -> A+ pakėlimas leidžiamas."""
    need = max(KIND_RANK.get(kind, 0), 1)
    for o in pool:
        if (o["sym"] == sym and o["s"] == s and now - o["ms"] < COOLDOWN
                and KIND_RANK.get(o["kind"], 0) >= need):
            return True
    return False


def managed(sig, d, cand):
    """Valdymas: ties 0,5R paimam puse, SL i iveduma; likusi puse iki 1R. Grazina (R, etapas)."""
    e, s = sig["e"], sig["s"]
    sl = e - s * d
    stage = 0
    for z in cand:
        be = z["l"] <= e if s > 0 else z["h"] >= e
        if stage == 0:
            hit_sl = z["l"] <= sl if s > 0 else z["h"] >= sl
            half = z["h"] >= e + s * .5 * d if s > 0 else z["l"] <= e + s * .5 * d
            if hit_sl:
                return -1.0, 0
            if half:
                if be:                      # ta pacia zvake abu -> konservatyviai
                    return .25, 1
                stage = 1
        else:
            tp = z["h"] >= e + s * d if s > 0 else z["l"] <= e + s * d
            if be:
                return .25, 1
            if tp:
                return .75, 1
    return None, stage


def evaluate(sig, x, now):
    """Tikrina atvira signala pagal 5M zvakes po ivedimo (dviem SL variantais). True, kai viskas nustatyta."""
    cand = [z for z in x["c5"] if tms(z["t"]) > sig["ms"]]
    s, e = sig["s"], sig["e"]
    for rk, dk, sk in (("res", "d", "sl"), ("res2", "d2", "sl2")):
        res = sig.setdefault(rk, {})
        d, sl = sig[dk], sig[sk]
        for k in TP_MULTS:
            key = str(k)
            if key in res:
                continue
            tp = e + s * d * k
            for z in cand:
                hit_sl = z["l"] <= sl if s > 0 else z["h"] >= sl
                hit_tp = z["h"] >= tp if s > 0 else z["l"] <= tp
                if hit_sl:                     # ta pacia zvake abu -> skaiciuojam SL
                    res[key] = -1.0
                    break
                if hit_tp:
                    res[key] = k
                    break
        r, stage = managed(sig, d, cand)
        if r is not None:
            res["M"] = r
        if now - sig["ms"] > MAX_AGE:
            for k in TP_MULTS:
                key = str(k)
                if key not in res:
                    res[key] = max(-1.0, min(k, (x["last"] - e) * s / d))
            if "M" not in res:
                u = (x["last"] - e) * s / d
                res["M"] = .25 + .5 * max(0.0, min(1.0, u)) if stage else max(-1.0, min(.5, u))
    return all(len(sig[rk]) == len(TP_MULTS) + 1 for rk in ("res", "res2"))


def net(sig, r, dk="d"):
    return r - FEE * sig["e"] / sig[dk]


def mark(r, k):
    return "✅" if r > 0 and r >= k else "❌" if r <= -1 else "➖"


def result_message(sig, done):
    kind = "A+" if sig["kind"] == "TRADE" else "B"
    a = sig["res2"]
    one = lambda r, k: f"{mark(r, k)} {net(sig, r, 'd2'):+.2f}R"
    lines = [f"📊 {sig['sym']} {'BUY' if sig['s'] > 0 else 'SELL'} ({kind}) – rezultatas (po komisinių)",
             f"TP1 (0,5R): {one(a['0.5'], 0.5)}",
             f"TP2 (1R): {one(a['1.0'], 1.0)}",
             f"Valdymas (pusė ties TP1, SL į įėjimą): {net(sig, a['M'], 'd2'):+.2f}R",
             ""]
    lines += summary(done)
    return "\n".join(lines)


def summary(done):
    lines = ["Suvestinė (laimėta/viso · vid. R po komisinių):"]
    for tier, label in (("TRADE", "A+"), ("SOFT", "B"), ("WATCH", "C be M5")):
        ds = [d for d in done if d["kind"] == tier]
        if not ds:
            continue
        for rk, dk, nm in (("res2", "d2", "siauras SL"), ("res", "d", "platus SL")):
            def st(key):
                rs = [d[rk][key] for d in ds]
                return sum(1 for r in rs if r > 0), sum(net(d, d[rk][key], dk) for d in ds) / len(ds)
            w1, a1 = st("0.5")
            w2, a2 = st("1.0")
            wm, am = st("M")
            n = len(ds)
            lines.append(f"{label} {nm} (n={n}): TP1 {w1}/{n} {a1:+.2f} | TP2 {w2}/{n} {a2:+.2f} | valdymas {wm}/{n} {am:+.2f}")
    lines.append("Kol n<100, rezultatas nepatikimas. Be slippage.")
    return lines


def main():
    state = load_state()
    results, errors = [], 0
    for sym in PAIRS:
        try:
            results.append(analyse(sym))
        except Exception as e:  # viena pora negali sustabdyti kitų
            errors += 1
            print(f"Klaida {sym}: {e}", file=sys.stderr)
    if not results:
        print("Nepavyko gauti nė vienos poros duomenų", file=sys.stderr)
        return 1
    now = now_ms()
    prev = set(state.get("active", [])) if state else set()
    ver_ok = bool(state) and state.get("ver") == 5
    open_sigs = list(state.get("open", [])) if ver_ok else []
    done = list(state.get("done", [])) if ver_ok else []
    by_sym = {x["sym"]: x for x in results}

    # dienos statistika (kad matytume, ar botas veikia ir kas stabdo signalus)
    today = datetime.datetime.fromtimestamp(now / 1000, datetime.timezone.utc)
    day = today.strftime("%Y-%m-%d")
    rec = state.get("rec") if state else None
    yday = state.get("yday") if state else None
    if rec is None or rec.get("day") != day:
        if rec is not None:
            yday = rec
        rec = {"day": day, "runs": 0, "n": 0, "hits": [0] * len(NAMES), "sent": 0, "best": [0, ""]}
    rec["runs"] += 1
    for x in results:
        m = x["smc"]
        rec["n"] += 1
        for i, ok in enumerate(m["ok"]):
            rec["hits"][i] += 1 if ok else 0
        if m["score"] > rec["best"][0]:
            rec["best"] = [m["score"], f"{x['sym']} {'BUY' if m['s'] > 0 else 'SELL'}"]

    # 1) rezultatai atviriems signalams
    still_open = []
    for sig in open_sigs:
        x = by_sym.get(sig["sym"])
        if x is not None and evaluate(sig, x, now):
            done.append(sig)
            if sig["kind"] == "TRADE" or (sig["kind"] == "SOFT" and SEND_B):
                send(result_message(sig, done))
            print("Rezultatas:", sig["sym"], sig["res"])
        else:
            still_open.append(sig)

    # 2) nauji signalai
    active_now = {}
    for x in results:
        m = x["smc"]
        v = m["verdict"] if m["verdict"] != "NO" else ("WATCH" if m["watch"] else "NO")
        if v != "NO":
            active_now[f"{x['sym']}|{m['s']}|{v}"] = x
    if state is None:
        send(f"✅ SMC skeneris paleistas. Tikrinu {len(PAIRS)} poras ir parašysiu, kai atsiras setupas. Siunčiu A+ ir B setupus (abu su M5 patvirtinimu), o kasdien ~08:00 atsiųsiu ataskaitą, o po kiekvieno signalo atsiųsiu rezultatą (TP1, TP2 ir valdymas po komisinių).")
    pool = still_open + done
    for key, x in active_now.items():
        if key not in prev:
            m = x["smc"]
            kind = key.split("|")[2]
            if cooling(x["sym"], m["s"], kind, now, pool):
                print("Praleista (cooldown):", key)
                continue
            if kind == "TRADE" or (kind == "SOFT" and SEND_B):
                send(message(x))
                rec["sent"] += 1
                print("Išsiųsta:", key)
            # sekame kiekvieną lygį atskirai, kad C -> B pakilimas nepraktų B rezultato
            if not any(o["sym"] == x["sym"] and o["s"] == m["s"] and o["kind"] == kind for o in still_open):
                still_open.append({"sym": x["sym"], "kind": kind, "s": m["s"], "ms": now,
                                   "e": x["last"], "sl": m["sl"], "d": m["d"], "sl2": m["sl2"], "d2": m["d2"],
                                   "res": {}, "res2": {}})
    # 3) kasdiene ataskaita (siunciama kiekviena diena, net jei signalu nebuvo)
    sum_day = state.get("sum_day") if state else None
    if yday and today.hour >= SUMMARY_HOUR and sum_day != day:
        n = max(yday["n"], 1)
        pct = " · ".join(f"{nm} {round(h / n * 100)} %" for nm, h in zip(NAMES, yday["hits"]))
        txt = (f"📈 Dienos ataskaita ({yday['day']} UTC)\n"
               f"Paleidimų: {yday['runs']} · išsiųsta signalų: {yday['sent']}\n"
               f"Geriausia pora: {yday['best'][1] or '–'} {yday['best'][0]}/9\n"
               f"Kaip dažnai sutapo sąlygos (geriausia puse): {pct}")
        if done:
            txt += "\n\n" + "\n".join(summary(done))
        txt += f"\nAtvirų sekamų signalų: {len(still_open)}"
        send(txt)
        sum_day = day
    with open(STATE_FILE, "w", encoding="utf-8") as fh:
        json.dump({"ver": 5, "sum_day": sum_day, "rec": rec, "yday": yday, "active": sorted(active_now),
                   "open": still_open, "done": done[-300:]}, fh)

    # --- diagnostika ---
    def iso(t):
        try:
            return datetime.datetime.fromtimestamp(float(t) / 1000, datetime.timezone.utc).strftime("%m-%d %H:%M")
        except (TypeError, ValueError):
            return str(t)
    print("UTC dabar:", datetime.datetime.fromtimestamp(now / 1000, datetime.timezone.utc).strftime("%m-%d %H:%M"))
    for x in results:
        m = x["smc"]
        checks = " ".join(("+" if ok else "-") + nm for ok, nm in zip(m["ok"], NAMES))
        print(f"{x['sym']:10} {'BUY ' if m['s'] > 0 else 'SELL'} {m['score']}/9 {m['verdict']:5} last={x['last']} {checks}")
    e = results[0]
    print("Paskutinių žvakių laikas (15m,5m,1h,4h):", [iso(t) for t in e["tm"]])
    print("Žvakių kiekis iš API:", {tf: RAW.get((e['sym'].replace('/', '_'), tf)) for tf in ("15m", "5m", "1h", "4h")})
    best = max(results, key=lambda z: z["smc"]["score"])
    print(f"Skenuota {len(results)}/{len(PAIRS)}; geriausia {best['sym']} {best['smc']['score']}/9 "
          f"({best['smc']['verdict']}); aktyvių {len(active_now)}; atvirų sekamų {len(still_open)}; uždarytų {len(done)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
