import os
import requests
import pandas as pd
import numpy as np

TOKEN = os.getenv("TELEGRAM_TOKEN", "")
CHATS = ["9042084383", "5368386043"]
PARES = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"]
APALANCAMIENTO = 5

def obtener_velas(symbol, interval="15m", limit=250):
    dominio = "data-api.binance.vision"
    url = f"https://{dominio}/api/v3/klines"
    try:
        r = requests.get(url, params={"symbol": symbol, "interval": interval, "limit": limit}, timeout=8)
        df = pd.DataFrame(r.json(), columns=["t","o","h","l","c","v","ct","q","n","tb","tq","i"])
        for col in ["o","h","l","c","v"]:
            df[col] = df[col].astype(float)
        return df
    except Exception:
        return None

def analizar(symbol):
    df = obtener_velas(symbol, "15m", 250)
    df1h = obtener_velas(symbol, "1h", 220)
    if df is None or df1h is None:
        return
    ema20 = df["c"].ewm(span=20, adjust=False).mean().iloc[-1]
    ema50 = df["c"].ewm(span=50, adjust=False).mean().iloc[-1]
    ema200_1h = df1h["c"].ewm(span=200, adjust=False).mean().iloc[-1]
    delta = df["c"].diff()
    rs = delta.where(delta > 0, 0).rolling(14).mean() / (-delta.where(delta < 0, 0)).rolling(14).mean()
    rsi = (100 - (100 / (1 + rs))).iloc[-1]
    macd = df["c"].ewm(span=12, adjust=False).mean() - df["c"].ewm(span=26, adjust=False).mean()
    sig = macd.ewm(span=9, adjust=False).mean()
    tr = np.max(pd.concat([df["h"]-df["l"], np.abs(df["h"]-df["c"].shift()), np.abs(df["l"]-df["c"].shift())], axis=1), axis=1)
    atr = tr.rolling(14).mean().iloc[-1]
    vol_ok = df["v"].iloc[-1] > df["v"].rolling(20).mean().iloc[-1]
    p = df["c"].iloc[-1]
    p1h = df1h["c"].iloc[-1]

    sc, sv = 0, 0
    if p1h > ema200_1h: sc += 30
    else: sv += 30
    if p > ema50 and ema20 > ema50: sc += 25
    elif p < ema50 and ema20 < ema50: sv += 25
    if 35 <= rsi <= 62 and macd.iloc[-1] > sig.iloc[-1]: sc += 25
    elif 38 <= rsi <= 65 and macd.iloc[-1] < sig.iloc[-1]: sv += 25
    if vol_ok: sc += 20; sv += 20

    score = max(sc, sv)
    if score >= 80 and TOKEN:
        dec = 2 if p > 100 else (4 if p > 1 else 6)
        es_compra = sc >= sv
        icono = "🟢" if es_compra else "🔴"
        accion = "COMPRA (LONG)" if es_compra else "VENTA (SHORT)"
        dist_sl = 1.5 * atr
        sl = round(p - dist_sl, dec) if es_compra else round(p + dist_sl, dec)
        tp = round(p + 3.0 * atr, dec) if es_compra else round(p - 3.0 * atr, dec)
        sl_roi = max(1, round((dist_sl / p) * 100 * APALANCAMIENTO))
        tp_roi = sl_roi * 2
        msg = (
            f"{icono} ALERTA 15M ({score}%)\n"
            f"Par: {symbol}\n"
            f"Accion: {accion}\n"
            f"Entrada Ref: {round(p, dec)}\n"
            f"Stop-Loss: {sl} ({sl_roi}% ROI)\n"
            f"Take-Profit: {tp} ({tp_roi}% ROI)"
        )
        host = "api.telegram.org"
        for cid in CHATS:
            requests.post(f"https://{host}/bot{TOKEN}/sendMessage", json={"chat_id": cid, "text": msg}, timeout=8)

for par in PARES:
    analizar(par)
