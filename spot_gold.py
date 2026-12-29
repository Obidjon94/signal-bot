# Oltin va valyuta juftliklari uchun SPOT narx (MT5 bilan bir xil). Twelve Data'dan oladi.
# Bot har 5 daqiqada ishlaydi, lekin yangi sham yopilgandagina so'rov yuboradi (kunlik limit uchun).
import os
import pickle
import time
import pandas as pd
import requests

KEY = os.environ.get("TWELVEDATA_KEY", "").strip()
URL = "https://api.twelvedata.com/time_series"
SPOT_TICKERS = {"GC=F": "XAU/USD", "EURUSD=X": "EUR/USD", "GBPUSD=X": "GBP/USD", "USDJPY=X": "USD/JPY"}
YAHOO_OK = {"EURUSD=X", "GBPUSD=X", "USDJPY=X"}  # xato bo'lsa faqat shularda Yahoo'ga qaytiladi
# bot taymfreymi -> (Twelve Data intervali, nechta sham olinadi)
IV = {
    "5m": ("5min", 1500),
    "15m": ("15min", 2500),
    "30m": ("30min", 2000),
    "1h": ("1h", 2200),
    "4h": ("1h", 4500),   # 1h dan 4h ga yig'iladi
    "1d": ("1day", 500),
}
IV_MIN = {"5min": 5, "15min": 15, "30min": 30, "1h": 60, "1day": 1440}
CACHE_DIR = os.environ.get("SPOT_CACHE_DIR", "/tmp/spot_cache")
GAP = 8.5  # bepul rejada daqiqasiga 8 ta so'rov: har biri orasida kutamiz
_raw = {}
_failed = set()
_last = [0.0]


def _path(symbol, interval):
    return os.path.join(CACHE_DIR, symbol.replace("/", "") + "_" + interval + ".pkl")


def _load(symbol, interval):
    try:
        with open(_path(symbol, interval), "rb") as f:
            return pickle.load(f)
    except Exception:
        return None, 0.0


def _save(symbol, interval, df, ts):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(_path(symbol, interval), "wb") as f:
            pickle.dump((df, ts), f)
    except Exception as e:
        print("Kesh yozilmadi:", e)


def _download(symbol, interval, size):
    k = (symbol, interval)
    if k in _raw:
        return _raw[k]
    if k in _failed:
        raise RuntimeError("bu ishda allaqachon xato bergan")
    df, ts = _load(symbol, interval)
    step = IV_MIN[interval] * 60
    now = time.time()
    # kesh yangi sham davridan keyin (45 soniya o'tib) olingan bo'lsa, qayta so'ramaymiz
    if df is not None and ts >= (now // step) * step + 45:
        _raw[k] = df
        return df
    wait = GAP - (time.time() - _last[0])
    if wait > 0:
        time.sleep(wait)
    _last[0] = time.time()
    try:
        r = requests.get(URL, params={
            "symbol": symbol, "interval": interval, "outputsize": size,
            "order": "ASC", "timezone": "UTC", "apikey": KEY,
        }, timeout=30)
        j = r.json()
        if j.get("status") == "error" or "values" not in j:
            raise RuntimeError(str(j.get("message", j))[:200])
        new = pd.DataFrame(j["values"])
        new["datetime"] = pd.to_datetime(new["datetime"], utc=True)
        new = new.set_index("datetime").sort_index()
        for c in ("open", "high", "low", "close"):
            new[c] = new[c].astype(float)
        new["volume"] = 0.0
        new = new[["open", "high", "low", "close", "volume"]].dropna()
        if new.empty:
            raise RuntimeError("bo'sh javob")
    except Exception:
        _failed.add(k)
        if df is not None:
            print("Twelve Data xatosi, eski kesh ishlatiladi:", symbol, interval)
            _raw[k] = df
            return df
        raise
    _save(symbol, interval, new, time.time())
    _raw[k] = new
    return new


def install(main_module):
    orig = main_module.fetch
    TF = main_module.TF

    def fetch(ticker, tf):
        if ticker not in SPOT_TICKERS or tf not in IV:
            return orig(ticker, tf)
        if not KEY:
            print("OGOHLANTIRISH: TWELVEDATA_KEY yo'q, Yahoo narxida.")
            return orig(ticker, tf)
        key = (ticker, tf)
        if key in main_module._cache:
            return main_module._cache[key]
        try:
            iv, size = IV[tf]
            df = _download(SPOT_TICKERS[ticker], iv, size)
            rs = TF[tf]["resample"]
            if rs:
                df = df.resample(rs).agg({"open": "first", "high": "max", "low": "min",
                                          "close": "last", "volume": "sum"}).dropna()
            main_module._cache[key] = df
            return df
        except Exception as e:
            print("Twelve Data xatosi:", ticker, tf, e)
            if ticker in YAHOO_OK:
                return orig(ticker, tf)
            return None  # oltinda noto'g'ri (fyuchers) narx bilan signal bermaymiz

    main_module.fetch = fetch
