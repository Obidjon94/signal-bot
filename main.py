# Forex / Oltin signal bot (GitHub Actions uchun).
# Har ishga tushganda bir marta tekshiradi, signal bo'lsa Telegram'ga yuboradi va to'xtaydi.
# Qayta ishga tushirishni GitHub Actions o'zi qiladi (bot.yml).
# Yuborilgan signallar journal.py orqali jurnalga yoziladi (haftalik xulosa).

import io
import json
import os
import sys
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")  # ekransiz (server) rejim
import matplotlib.pyplot as plt
import pandas as pd
import requests
import yfinance as yf

import config
import journal
from strategies import REGISTRY, calc_atr, ema, fmt

TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("CHAT_ID", "")
STATE_FILE = "state.json"

# interval/period: Yahoo'dan so'raladigan, minutes: bitta sham daqiqasi,
# max_age: oxirgi sham shundan eski bo'lsa bozor yopiq deb hisoblanadi (daqiqa)
TF = {
    "5m":  {"interval": "5m",  "period": "5d",   "minutes": 5,    "max_age": 45,   "resample": None},
    "15m": {"interval": "15m", "period": "20d",  "minutes": 15,   "max_age": 90,   "resample": None},
    "30m": {"interval": "30m", "period": "30d",  "minutes": 30,   "max_age": 150,  "resample": None},
    "1h":  {"interval": "60m", "period": "90d",  "minutes": 60,   "max_age": 240,  "resample": None},
    "4h":  {"interval": "60m", "period": "180d", "minutes": 240,  "max_age": 720,  "resample": "4h"},
    "1d":  {"interval": "1d",  "period": "2y",   "minutes": 1440, "max_age": 5760, "resample": None},
}

_cache = {}


def send_telegram(text):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    try:
        r = requests.post(url, data={"chat_id": CHAT_ID, "text": text}, timeout=20)
        if not r.ok:
            print("Telegram xatosi:", r.text)
        return r.ok
    except Exception as e:
        print("Telegramga yuborib bo'lmadi:", e)
        return False


def send_photo(image, caption):
    url = f"https://api.telegram.org/bot{TOKEN}/sendPhoto"
    try:
        r = requests.post(
            url,
            data={"chat_id": CHAT_ID, "caption": caption[:1024]},
            files={"photo": ("signal.png", image, "image/png")},
            timeout=30,
        )
        if not r.ok:
            print("Telegram rasm xatosi:", r.text)
        return r.ok
    except Exception as e:
        print("Rasmni yuborib bo'lmadi:", e)
        return False


def make_chart(df, sig, price, title):
    """Sham grafigi: kirish, SL, TP va (bo'lsa) topilgan sath chiziqlari bilan."""
    d = df.tail(80)
    n = len(d)
    side = sig["side"]
    sl, tp = sig["sl"], sig["tp"]
    level = sig.get("level")
    entry = sig.get("entry", price)

    bg = "#131722"
    fig, ax = plt.subplots(figsize=(10, 6), dpi=110)
    fig.patch.set_facecolor(bg)
    ax.set_facecolor(bg)

    opens, highs = d["open"].tolist(), d["high"].tolist()
    lows, closes = d["low"].tolist(), d["close"].tolist()
    for i in range(n):
        o, h, l, c = opens[i], highs[i], lows[i], closes[i]
        col = "#26a69a" if c >= o else "#ef5350"
        ax.vlines(i, l, h, color=col, linewidth=1)
        ax.bar(i, c - o, bottom=o, width=0.6, color=col)

    # zonalar signal shamidan o'ngga qarab chiziladi
    x0 = n - 1
    x1 = n + 16
    for lo, hi, col in ((min(entry, sl), max(entry, sl), "#ef5350"), (min(entry, tp), max(entry, tp), "#26a69a")):
        ax.add_patch(plt.Rectangle((x0, lo), x1 - x0, hi - lo, color=col, alpha=0.15, linewidth=0))

    x_label = n + 0.8
    if level is not None:
        ax.hlines(level, -1, x1, color="#ffa726", linewidth=1.0, linestyle="--")
        ax.text(0, level, f"SATH {fmt(level)}", color="#ffa726", va="bottom", fontsize=8)
    for val, name, col in ((entry, "KIRISH", "#ffffff"), (sl, "SL", "#ef5350"), (tp, "TP", "#26a69a")):
        ax.hlines(val, x0, x1, color=col, linewidth=1.4)
        ax.text(x_label, val, f"{name} {fmt(val)}", color=col, va="top", fontsize=9, fontweight="bold")

    if sig.get("order") == "LIMIT":
        ax.hlines(price, -1, n + 0.5, color="#b2b5be", linewidth=0.8, linestyle=":")
        ax.text(0, price, f"HOZIR {fmt(price)}", color="#b2b5be",
                va="top" if price < entry else "bottom", fontsize=8)

    ymin = min(min(lows), sl, tp, price, entry)
    ymax = max(max(highs), sl, tp, price, entry)
    pad = (ymax - ymin) * 0.06
    ax.set_ylim(ymin - pad, ymax + pad)
    ax.set_xlim(-1, x1)

    arrow = "BUY" if side == "BUY" else "SELL"
    ax.set_title(f"{arrow} | {title}", color="white", fontsize=12, loc="left")
    ax.tick_params(colors="#b2b5be")
    ax.set_xticks([])
    ax.yaxis.tick_right()
    for spine in ax.spines.values():
        spine.set_color("#2a2e39")
    ax.grid(axis="y", color="#2a2e39", linewidth=0.5)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=bg, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf


def fetch(ticker, tf):
    key = (ticker, tf)
    if key in _cache:
        return _cache[key]
    spec = TF[tf]
    df = yf.Ticker(ticker).history(period=spec["period"], interval=spec["interval"], auto_adjust=False)
    if df is None or df.empty:
        _cache[key] = None
        return None
    df.columns = [c.lower() for c in df.columns]
    df = df[["open", "high", "low", "close", "volume"]].dropna()
    if spec["resample"]:
        df = df.resample(spec["resample"]).agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        ).dropna()
    _cache[key] = df
    return df


def trend_of(df_closed):
    if df_closed is None or len(df_closed) < config.EMA_SLOW + 5:
        return None
    close = df_closed["close"]
    f = ema(close, config.EMA_FAST).iloc[-1]
    s = ema(close, config.EMA_SLOW).iloc[-1]
    c = close.iloc[-1]
    if f > s and c > s:
        return "UP"
    if f < s and c < s:
        return "DOWN"
    return "SIDE"


def is_stale(df, tf):
    last = df.index[-1]
    if last.tzinfo is None:
        last = last.tz_localize("UTC")
    age = (pd.Timestamp.now(tz="UTC") - last).total_seconds() / 60
    return age > TF[tf]["max_age"]


def load_state():
    try:
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state):
    cutoff = datetime.now(timezone.utc).timestamp() - 7 * 86400
    state = {k: v for k, v in state.items() if v > cutoff}
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)


TREND_TEXT = {"UP": "⬆️ o'sish", "DOWN": "⬇️ tushish", "SIDE": "↔️ yon harakat"}


def main():
    if not TOKEN or not CHAT_ID:
        print("TELEGRAM_TOKEN yoki CHAT_ID topilmadi (GitHub Secrets ni tekshiring).")
        sys.exit(1)

    if os.environ.get("SEND_TEST", "").lower() in ("1", "true"):
        send_telegram("✅ Bot ulandi. Signallar shu yerga keladi.")

    for name in config.STRATEGIES:
        if name not in REGISTRY:
            print(f"Strategiya topilmadi: {name}")
            sys.exit(1)

    state = load_state()
    jr = journal.load()
    now_ts = datetime.now(timezone.utc).timestamp()
    sent = 0

    for sym_name, ticker in config.SYMBOLS.items():
        for tf in config.TIMEFRAMES:
            if tf not in TF:
                print(f"Noto'g'ri vaqt oralig'i: {tf}")
                continue
            try:
                df = fetch(ticker, tf)
                if df is None or len(df) < 60:
                    print(f"{sym_name} {tf}: ma'lumot yetarli emas")
                    continue
                if is_stale(df, tf):
                    print(f"{sym_name} {tf}: bozor yopiq yoki ma'lumot eskirgan")
                    continue

                closed = df.iloc[:-1]
                price = float(df["close"].iloc[-1])
                atr = calc_atr(closed)
                if not atr or atr != atr:
                    continue

                # trend
                trend = None
                trend_tf = tf
                if config.TREND_FILTER:
                    trend_tf = config.HIGHER_TF.get(tf, tf) if config.TREND_USE_HIGHER_TF else tf
                    tdf = df if trend_tf == tf else fetch(ticker, trend_tf)
                    trend = trend_of(tdf.iloc[:-1] if tdf is not None else None)
                    if trend is None:
                        print(f"{sym_name} {tf}: trend aniqlanmadi (ma'lumot kam)")
                        continue

                for strat in config.STRATEGIES:
                    sig = REGISTRY[strat](closed, price, atr)
                    if not sig:
                        continue
                    side = sig["side"]

                    if config.TREND_FILTER and not sig.get("counter_trend"):
                        if trend == "SIDE" and not config.ALLOW_SIDEWAYS:
                            continue
                        if (trend == "UP" and side == "SELL") or (trend == "DOWN" and side == "BUY"):
                            continue

                    key = f"{sym_name}|{tf}|{strat}|{side}"
                    cooldown = config.COOLDOWN_BARS * TF[tf]["minutes"] * 60
                    if now_ts - state.get(key, 0) < cooldown:
                        continue

                    lines = [
                        f"{'🟢' if side == 'BUY' else '🔴'} {side} SIGNAL: {sym_name}",
                        f"Vaqt oralig'i: {tf}",
                        f"Strategiya: {strat}",
                    ]
                    if config.TREND_FILTER:
                        lines.append(f"Trend ({trend_tf}): {TREND_TEXT[trend]}")
                    if sig.get("order") == "LIMIT":
                        lines += [
                            f"Buyruq: {side} LIMIT (narx yaqinlashmoqda, hali yetib kelmagan)",
                            f"Hozirgi narx: {fmt(price)}",
                            f"Kirish narxi: {fmt(sig['entry'])}",
                        ]
                    else:
                        lines.append(f"Narx: {fmt(price)}")
                    lines += [
                        f"Stop-loss: {fmt(sig['sl'])}",
                        f"Take-profit: {fmt(sig['tp'])}",
                        sig["info"],
                        "",
                        "Bu faqat signal, foyda kafolati emas.",
                    ]
                    text = "\n".join(lines)
                    print(text)
                    # rasm yuboriladi; rasm chizilmasa yoki yuborilmasa, oddiy matn ketadi
                    ok = False
                    try:
                        img = make_chart(df, sig, price, f"{sym_name} {tf}")
                        ok = send_photo(img, text)
                    except Exception as e:
                        print(f"Grafik chizishda xato: {e}")
                    if not ok:
                        ok = send_telegram(text)
                    # cooldown faqat Telegramga muvaffaqiyatli yuborilsa boshlanadi
                    if ok:
                        state[key] = now_ts
                        sent += 1
                        try:
                            journal.log_signal(jr, sym_name, ticker, tf, strat, sig, price, now_ts)
                        except Exception as e:
                            print(f"Jurnalga yozib bo'lmadi: {e}")
            except Exception as e:
                print(f"{sym_name} {tf} xatosi: {e}")

    # jurnal: ochiq bitimlar natijasini yangilaydi, haftada bir marta xulosa yuboradi
    try:
        force = os.environ.get("SEND_REPORT", "").lower() in ("1", "true")
        journal.update_and_report(jr, fetch, {k: v["minutes"] for k, v in TF.items()}, send_telegram, now_ts, force)
    except Exception as e:
        print(f"Jurnal xatosi: {e}")
    try:
        journal.save(jr)
    except Exception as e:
        print(f"Jurnalni saqlab bo'lmadi: {e}")

    save_state(state)
    print(f"Tayyor. Yuborilgan signallar: {sent}")


if __name__ == "__main__":
    main()
