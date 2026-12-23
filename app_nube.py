import streamlit as st
import requests
import pandas as pd
import numpy as np
import plotly.express as px
from datetime import datetime
import os
import time

st.set_page_config(page_title="Radar Binance Pro", page_icon="📈", layout="wide")

PARES_DEFAULT = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"]
ARCHIVO_RECORD = "record_trading.csv"

@st.cache_data(ttl=15)
def obtener_velas_binance(symbol, interval="5m", limit=250):
    dominio = "data-api.binance.vision"
    url = f"https://{dominio}/api/v3/klines"
    params = {"symbol": symbol, "interval": interval, "limit": limit}
    try:
        r = requests.get(url, params=params, timeout=5)
        r.raise_for_status()
        data = r.json()
        df = pd.DataFrame(data, columns=[
            "open_time", "open", "high", "low", "close", "volume",
            "close_time", "qav", "num_trades", "taker_base_vol", "taker_quote_vol", "ignore"
        ])
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = df[col].astype(float)
        return df
    except Exception:
        return None
def calcular_indicadores(df):
    df["ema20"] = df["close"].ewm(span=20, adjust=False).mean()
    df["ema50"] = df["close"].ewm(span=50, adjust=False).mean()
    df["ema200"] = df["close"].ewm(span=200, adjust=False).mean()

    delta = df["close"].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
    rs = gain / loss
    df["rsi"] = 100 - (100 / (1 + rs))

    exp1 = df["close"].ewm(span=12, adjust=False).mean()
    exp2 = df["close"].ewm(span=26, adjust=False).mean()
    df["macd"] = exp1 - exp2
    df["macd_signal"] = df["macd"].ewm(span=9, adjust=False).mean()

    high_low = df["high"] - df["low"]
    high_close = np.abs(df["high"] - df["close"].shift())
    low_close = np.abs(df["low"] - df["close"].shift())
    ranges = pd.concat([high_low, high_close, low_close], axis=1)
    true_range = np.max(ranges, axis=1)
    df["atr"] = true_range.rolling(14).mean()

    df["vol_ma20"] = df["volume"].rolling(20).mean()
    return df


def analizar_par(symbol, tf_operacion="5m"):
    df_op = obtener_velas_binance(symbol, tf_operacion, 250)
    df_1h = obtener_velas_binance(symbol, "1h", 220)
    if df_op is None or df_1h is None:
        return None
    df_op = calcular_indicadores(df_op)
    df_1h = calcular_indicadores(df_1h)
    ultima = df_op.iloc[-1]
    macro = df_1h.iloc[-1]
    precio = ultima["close"]
    atr = ultima["atr"]

    score_c, score_v = 0, 0
    mot_c, mot_v = [], []

    if macro["close"] > macro["ema200"]:
        score_c += 30
        mot_c.append("Tendencia 1H Alcista")
    else:
        score_v += 30
        mot_v.append("Tendencia 1H Bajista")

    if precio > ultima["ema50"] and ultima["ema20"] > ultima["ema50"]:
        score_c += 25
        mot_c.append("Alineación EMA20/50")
    elif precio < ultima["ema50"] and ultima["ema20"] < ultima["ema50"]:
        score_v += 25
        mot_v.append("Alineación EMA20/50")

    if 35 <= ultima["rsi"] <= 62 and ultima["macd"] > ultima["macd_signal"]:
        score_c += 25
        mot_c.append("Impulso RSI + MACD")
    elif 38 <= ultima["rsi"] <= 65 and ultima["macd"] < ultima["macd_signal"]:
        score_v += 25
        mot_v.append("Debilidad RSI + MACD")

    if ultima["volume"] > ultima["vol_ma20"]:
        score_c += 20
        score_v += 20
        mot_c.append("Volumen Alto")
        mot_v.append("Volumen Alto")

    dec = 2 if precio > 100 else (4 if precio > 1 else 6)
    if score_c >= score_v:
        return {"Par": symbol, "Dirección": "COMPRA (LONG)", "Score": score_c,
                "Entrada": round(precio, dec), "StopLoss": round(precio - 1.5 * atr, dec),
                "TakeProfit": round(precio + 3.0 * atr, dec), "RSI": round(ultima["rsi"], 1),
                "Estrategia": " + ".join(mot_c)}
    else:
        return {"Par": symbol, "Dirección": "VENTA (SHORT)", "Score": score_v,
                "Entrada": round(precio, dec), "StopLoss": round(precio + 1.5 * atr, dec),
                "TakeProfit": round(precio - 3.0 * atr, dec), "RSI": round(ultima["rsi"], 1),
                "Estrategia": " + ".join(mot_v)}

def enviar_telegram(token, chat_id, s):
    if not token or not chat_id:
        return False
    icono = "🟢" if "COMPRA" in s["Dirección"] else "🔴"
    msg = (f"{icono} SENAL ({s['Score']}%)\nPar: {s['Par']}\nAccion: {s['Dirección']}\n"
           f"Estrategia: {s['Estrategia']}\nEntrada: {s['Entrada']}\n"
           f"Stop-Loss: {s['StopLoss']}\nTake-Profit: {s['TakeProfit']}")
    host_tg = "api.telegram.org"
    url = f"https://{host_tg}/bot{token}/sendMessage"
    try:
        r = requests.post(url, json={"chat_id": str(chat_id).strip(), "text": msg}, timeout=5)
        return r.status_code == 200
    except Exception:
        return False


def cargar_record():
    if os.path.exists(ARCHIVO_RECORD):
        return pd.read_csv(ARCHIVO_RECORD)
    return pd.DataFrame(columns=["Fecha", "Par", "Dirección", "Resultado", "PnL_USDT", "Balance"])

def guardar_operacion(par, direccion, resultado, monto_usdt):
    df = cargar_record()
    bal_ant = df["Balance"].iloc[-1] if not df.empty else 0.0
    nueva = pd.DataFrame([{"Fecha": datetime.now().strftime("%Y-%m-%d %H:%M"), "Par": par,
                           "Dirección": direccion, "Resultado": resultado,
                           "PnL_USDT": monto_usdt, "Balance": bal_ant + monto_usdt}])
    pd.concat([df, nueva], ignore_index=True).to_csv(ARCHIVO_RECORD, index=False)


st.title("📡 Radar Binance Pro | Filtro de Alta Probabilidad")

TOKEN_FIJO = os.getenv("TELEGRAM_TOKEN", "")

CHATS_FIJOS = ["9042084383", "5368386043"]

if "enviadas" not in st.session_state:
    st.session_state.enviadas = {}

with st.sidebar:
    st.header("⚙️ Configuración")
    tf = st.selectbox("Temporalidad", ["5m", "15m", "1h"], index=0)
    score_min = st.slider("Filtro Mínimo (%)", 60, 100, 80, step=5)
    pares = st.multiselect("Monedas a Vigilar", PARES_DEFAULT, default=PARES_DEFAULT)
    st.divider()
    st.subheader("📲 Telegram Automático")
    tg_token = st.text_input("Bot Token", value=TOKEN_FIJO, type="password")
    tg_chats = st.text_input("Chat IDs (separados por coma)", value=",".join(CHATS_FIJOS))
    auto_envio = st.checkbox("Enviar alertas en automático", value=True)
    auto_ref = st.checkbox("Auto-actualizar cada 30 seg", value=True)

tab1, tab2 = st.tabs(["🎯 Radar y Copy-Paste", "📊 Récord y Gráficos"])

with tab1:
    if st.button("🔄 Escanear Mercado Ahora", type="primary"):
        st.cache_data.clear()

    res_lista = [analizar_par(p, tf) for p in pares]
    res_lista = [r for r in res_lista if r is not None]

    if res_lista:
        df_res = pd.DataFrame(res_lista).sort_values(by="Score", ascending=False)
        validas = df_res[df_res["Score"] >= score_min]

        if not validas.empty:
            st.success(f"🔥 {len(validas)} señal(es) con Score ≥ {score_min}%")
            for _, s in validas.iterrows():
                clave = f"{s['Par']}_{s['Dirección']}_{tf}"
                ahora = time.time()
                if auto_envio and tg_token and tg_chats:
                    if ahora - st.session_state.enviadas.get(clave, 0) > 900:
                        for cid in tg_chats.split(","):
                            enviar_telegram(tg_token, cid.strip(), s)
                        st.session_state.enviadas[clave] = ahora

                with st.container(border=True):
                    c1, c2, c3, c4 = st.columns(4)
                    c1.markdown(f"### {s['Par']} — {s['Dirección']}")
                    c1.caption(f"Confianza: {s['Score']}% | RSI: {s['RSI']}")
                    c1.write(f"📌 {s['Estrategia']}")
                    c2.write("**🎯 Entrada:**")
                    c2.code(str(s["Entrada"]), language=None)
                    c3.write("**🛑 Stop-Loss:**")
                    c3.code(str(s["StopLoss"]), language=None)
                    c4.write("**💰 Take-Profit (1:2):**")
                    c4.code(str(s["TakeProfit"]), language=None)

                    if tg_token and tg_chats:
                        if st.button(f"📲 Reenviar {s['Par']}", key=f"btn_{s['Par']}"):
                            for cid in tg_chats.split(","):
                                enviar_telegram(tg_token, cid.strip(), s)
                            st.toast(f"Enviado {s['Par']} a ambos chats ✅")
        else:
            st.warning(f"⏳ Ninguna moneda supera el {score_min}% ahora. Espera confirmación.")

        st.subheader("📋 Panorama General")
        st.dataframe(df_res, use_container_width=True, hide_index=True)
