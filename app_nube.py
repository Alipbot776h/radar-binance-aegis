import os
import time
import requests
import pandas as pd
import numpy as np
import streamlit as st
import plotly.express as px
from datetime import datetime

st.set_page_config(page_title="AEGIS Radar Binance", page_icon="🛡️", layout="wide")

TOKEN_FIJO = os.getenv("TELEGRAM_TOKEN", "")
CHATS_FIJOS = ["9042084383", "5368386043"]
PARES = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"]
APALANCAMIENTO = 5

if "enviados" not in st.session_state:
    st.session_state.enviados = set()
if "historial" not in st.session_state:
    st.session_state.historial = []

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

def analizar_par(symbol, tf):
    df = obtener_velas(symbol, tf, 250)
    df1h = obtener_velas(symbol, "1h", 220)
    if df is None or df1h is None:
        return None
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
    es_compra = sc >= sv
    dec = 2 if p > 100 else (4 if p > 1 else 6)
    dist_sl = 1.5 * atr
    sl = round(p - dist_sl, dec) if es_compra else round(p + dist_sl, dec)
    tp = round(p + 3.0 * atr, dec) if es_compra else round(p - 3.0 * atr, dec)
    sl_roi = max(1, round((dist_sl / p) * 100 * APALANCAMIENTO))
    tp_roi = sl_roi * 2

    return {
        "Par": symbol,
        "Score": score,
        "Accion": "COMPRA (LONG)" if es_compra else "VENTA (SHORT)",
        "EsCompra": es_compra,
        "Precio": round(p, dec),
        "SL": sl,
        "TP": tp,
        "SL_ROI": sl_roi,
        "TP_ROI": tp_roi,
        "Tendencia1H": "Alcista" if p1h > ema200_1h else "Bajista",
        "RSI": round(rsi, 1)
    }

def enviar_telegram(token, chats, texto):
    host = "api.telegram.org"
    for cid in chats:
        cid = cid.strip()
        if cid:
            try:
                requests.post(f"https://{host}/bot{token}/sendMessage", json={"chat_id": cid, "text": texto}, timeout=6)
            except Exception:
                pass

with st.sidebar:
    st.title("🛡️ AEGIS Radar")
    tf = st.selectbox("Temporalidad", ["5m", "15m", "1h"], index=1)
    min_score = st.slider("Filtro Mínimo (%)", 50, 100, 80, step=5)
    st.divider()
    token_input = st.text_input("Bot Token", value=TOKEN_FIJO, type="password")
    chats_input = st.text_input("Chat IDs", value=",".join(CHATS_FIJOS))
    auto_tg = st.checkbox("Enviar alertas en automático", value=True)
    auto_ref = st.checkbox("Auto-actualizar cada 30 seg", value=True)

st.title("🛡️ Radar Binance AEGIS — Señales con ROI (5x)")
tab1, tab2 = st.tabs(["📡 Radar en Vivo", "📊 Récord y Gráficos"])

with tab1:
    resultados = [r for r in (analizar_par(p, tf) for p in PARES) if r is not None]
    resultados.sort(key=lambda x: x["Score"], reverse=True)
    oportunidades = [r for r in resultados if r["Score"] >= min_score]

    if oportunidades:
        for op in oportunidades:
            color = "green" if op["EsCompra"] else "red"
            icono = "🟢" if op["EsCompra"] else "🔴"
            with st.container(border=True):
                c1, c2, c3, c4 = st.columns([2, 2, 2, 2])
                c1.markdown(f"### {icono} {op['Par']}\n**{op['Accion']}** | Score: **{op['Score']}%**")
                c2.metric("Entrada Ref.", f"{op['Precio']}")
                c3.metric("Take-Profit (5x)", f"{op['TP_ROI']}% ROI", delta=f"Precio: {op['TP']}")
                c4.metric("Stop-Loss (5x)", f"{op['SL_ROI']}% ROI", delta=f"Precio: {op['SL']}", delta_color="inverse")

            clave = f"{op['Par']}_{op['Accion']}_{tf}_{datetime.now().strftime('%Y%m%d_%H')}"
            if auto_tg and token_input and clave not in st.session_state.enviados:
                msg = (
                    f"{icono} ALERTA {tf.upper()} ({op['Score']}%)\n"
                    f"Par: {op['Par']}\n"
                    f"Accion: {op['Accion']}\n"
                    f"Entrada Ref: {op['Precio']}\n"
                    f"Stop-Loss: {op['SL']} ({op['SL_ROI']}% ROI)\n"
                    f"Take-Profit: {op['TP']} ({op['TP_ROI']}% ROI)"
                )
                enviar_telegram(token_input, chats_input.split(","), msg)
                st.session_state.enviados.add(clave)
    else:
        st.info(f"⏳ Ninguna moneda supera el {min_score}% en {tf} ahora. Espera confirmación.")

    st.subheader("Vista General del Mercado")
    if resultados:
        df_tabla = pd.DataFrame(resultados)[["Par", "Score", "Accion", "Precio", "TP_ROI", "SL_ROI", "Tendencia1H", "RSI"]]
        df_tabla.columns = ["Par", "Score (%)", "Dirección", "Precio", "TP ROI 5x (%)", "SL ROI 5x (%)", "Tendencia 1H", "RSI"]
        st.dataframe(df_tabla, use_container_width=True, hide_index=True)

with tab2:
    st.subheader("Registrar Operación")
    with st.form("form_op", clear_on_submit=True):
        col1, col2, col3 = st.columns(3)
        f_par = col1.selectbox("Par", PARES)
        f_dir = col2.selectbox("Dirección", ["COMPRA (LONG)", "VENTA (SHORT)"])
        f_pnl = col3.number_input("Ganancia / Pérdida (USDT)", step=0.5, format="%.2f")
        if st.form_submit_button("Guardar en Récord"):
            st.session_state.historial.append({
                "Fecha": datetime.now().strftime("%d/%m %H:%M"),
                "Par": f_par,
                "Dirección": f_dir,
                "PnL (USDT)": f_pnl,
                "Resultado": "Ganada" if f_pnl > 0 else "Perdida"
            })
            st.success("Operación registrada.")

    if st.session_state.historial:
        df_h = pd.DataFrame(st.session_state.historial)
        df_h["Acumulado"] = df_h["PnL (USDT)"].cumsum()
        st.dataframe(df_h, use_container_width=True, hide_index=True)
        fig = px.line(df_h, x="Fecha", y="Acumulado", markers=True, title="Curva de Capital (USDT)")
        st.plotly_chart(fig, use_container_width=True)

if auto_ref:
    time.sleep(30)
    st.rerun()
