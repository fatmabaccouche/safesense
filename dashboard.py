"""
SafeSense — Dashboard temps réel
------------------------------------------------------------------------
Lit les données série de l'ESP32. Si aucun ESP32 n'est détecté sur le port
configuré, bascule automatiquement en MODE SIMULATION (données générées
aléatoirement) pour pouvoir tester le modèle et l'interface sans matériel.

Ce fichier remplace à lui seul live_predict.py : il lit le port série,
exécute la prédiction, renvoie le code à l'ESP32, ET affiche l'interface.
Dossier à distribuer : dashboard.py + risk_model.joblib (rien d'autre).

Dépendances : pip install --upgrade streamlit pandas joblib scikit-learn plotly pyserial
(st.fragment nécessite Streamlit >= 1.33 ; si erreur "has no attribute fragment",
fais : python -m pip install --upgrade streamlit)

Lancer avec : python -m streamlit run dashboard.py
"""

import random
import time
from collections import deque
from datetime import datetime

import joblib
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

try:
    import serial
except ImportError:
    serial = None

# ---------- Configuration (à adapter) ----------
SERIAL_PORT = "COM10"
BAUD_RATE = 115200
MODEL_PATH = "risk_model.joblib"
HISTORY_LEN = 50
LOG_LEN = 20

FEATURES = ["distance", "vibration", "presence"]
LABEL_TO_CODE = {"Normal": "N", "Alerte": "A", "Danger": "D"}
COLORS = {"Normal": "#22c55e", "Alerte": "#f59e0b", "Danger": "#ef4444"}

PAGES = ["Overview", "Capteurs", "Alertes"]

# ================================================================
# MISE EN PAGE / STYLE
# ================================================================
st.set_page_config(page_title="SafeSense", layout="wide")

st.markdown("""
<style>
    .stApp {background-color: #f1f3f9;}
    .block-container {padding-top: 1.6rem; padding-bottom: 2rem; max-width: 1200px;}
    #MainMenu, footer, header {visibility: hidden;}

    section[data-testid="stSidebar"] {background-color: #151a2b;}
    section[data-testid="stSidebar"] * {color: #cbd2e1 !important;}
    .ss-logo {font-size: 1.3rem; font-weight: 800; color: #ffffff !important; padding: 0.4rem 0 1rem 0; letter-spacing: 1px;}

    section[data-testid="stSidebar"] div[role="radiogroup"] label {
        padding: 0.5rem 0.8rem; border-radius: 8px; margin-bottom: 2px; width: 100%;
    }
    section[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) {
        background: #2563eb33; border-left: 3px solid #3b82f6;
    }

    .ss-header-row {display:flex; justify-content:space-between; align-items:baseline; margin-bottom:1.2rem;}
    .ss-h1 {font-size: 1.5rem; font-weight: 800; color: #1e293b; margin:0;}
    .ss-datetime {color:#94a3b8; font-size:0.85rem;}

    .ss-card {
        background: #ffffff; border-radius: 16px; padding: 1.1rem 1.2rem;
        box-shadow: 0 1px 4px rgba(15,23,42,0.06); height: 100%;
    }
    .ss-kpi-top {border-top: 4px solid #ccc; border-radius: 16px 16px 0 0; margin-top:-4px;}
    .ss-kpi-label {color:#64748b; font-size:0.78rem; font-weight:600; text-transform:uppercase; letter-spacing:0.5px;}
    .ss-kpi-value {font-size:1.7rem; font-weight:800; color:#1e293b; margin-top:2px;}

    .ss-card-title {color:#334155; font-size:0.95rem; font-weight:700; margin-bottom:0.6rem;}

    .ss-alarm-count {font-size:2.4rem; font-weight:800; color:#ef4444;}
    .ss-alarm-label {color:#64748b; font-size:0.85rem;}

    .ss-log-row {
        display:flex; justify-content:space-between; padding:7px 4px; font-size:0.84rem;
        border-bottom: 1px solid #f1f5f9; color:#334155;
    }
    .ss-log-dot {display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:8px;}

    @keyframes edge-pulse {
        0%   { box-shadow: inset 0 0 60px 5px rgba(239,68,68,0.18); }
        50%  { box-shadow: inset 0 0 140px 20px rgba(239,68,68,0.4); }
        100% { box-shadow: inset 0 0 60px 5px rgba(239,68,68,0.18); }
    }
</style>
""", unsafe_allow_html=True)

with st.sidebar:
    st.markdown('<div class="ss-logo">SAFESENSE</div>', unsafe_allow_html=True)
    st.radio("Navigation", PAGES, key="nav_page", label_visibility="collapsed")


# ---------- Ressources chargées une seule fois ----------
@st.cache_resource
def load_model():
    return joblib.load(MODEL_PATH)


@st.cache_resource
def open_serial():
    if serial is None:
        raise RuntimeError("pyserial n'est pas installé")
    return serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1)


try:
    model = load_model()
except Exception as e:
    st.error(f"Impossible de charger le modèle : {e}")
    st.info("Vérifie que risk_model.joblib est bien dans le même dossier que dashboard.py.")
    st.stop()

try:
    ser = open_serial()
    simulation = False
except Exception:
    ser = None
    simulation = True
    st.warning(
        "ESP32 non détecté — mode simulation actif (données générées aléatoirement). "
        "Branche l'ESP32 et relance l'app pour les vraies données."
    )


def simulate_reading():
    scenario = random.choices(["Normal", "Alerte", "Danger"], weights=[0.55, 0.27, 0.18])[0]
    ranges = {
        "Normal": {"distance": (60, 200), "vibration": (0.0, 1.5), "presence_prob": 0.05},
        "Alerte": {"distance": (15, 60), "vibration": (1.5, 4.0), "presence_prob": 0.25},
        "Danger": {"distance": (0, 15), "vibration": (4.0, 9.0), "presence_prob": 0.6},
    }[scenario]
    distance = round(random.uniform(*ranges["distance"]), 1)
    vibration = round(random.uniform(*ranges["vibration"]), 2)
    presence = 1 if random.random() < ranges["presence_prob"] else 0
    return f"{distance},{vibration},{presence}"


def render_kpi(label, value, color):
    return (
        f'<div class="ss-card ss-kpi-top" style="border-top-color:{color};">'
        f'<div class="ss-kpi-label">{label}</div>'
        f'<div class="ss-kpi-value" style="color:{color};">{value}</div></div>'
    )


def make_gauge(value, title, max_value, zones):
    fig = go.Figure(go.Indicator(
        mode="gauge+number", value=value,
        title={"text": title, "font": {"size": 14, "color": "#64748b"}},
        number={"font": {"size": 28, "color": "#1e293b"}},
        gauge={"axis": {"range": [0, max_value], "tickcolor": "#94a3b8"},
               "bar": {"color": "#1e293b", "thickness": 0.22},
               "bgcolor": "rgba(0,0,0,0)", "borderwidth": 0, "steps": zones},
    ))
    fig.update_layout(paper_bgcolor="rgba(0,0,0,0)", height=220,
                       margin=dict(l=20, r=20, t=45, b=10), font={"color": "#1e293b"})
    return fig


def make_history_chart(df_hist, height=300):
    fig = go.Figure()
    fig.add_trace(go.Scatter(y=df_hist["distance"], mode="lines", name="Distance (cm)",
                              line=dict(color="#3b82f6", width=2.5), fill="tozeroy", fillcolor="rgba(59,130,246,0.08)"))
    fig.add_trace(go.Scatter(y=df_hist["vibration"], mode="lines", name="Vibration", yaxis="y2",
                              line=dict(color="#ec4899", width=2.5)))
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#475569"), height=height, margin=dict(l=10, r=10, t=10, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        xaxis=dict(showgrid=False, showticklabels=False),
        yaxis=dict(title="Distance (cm)", showgrid=True, gridcolor="#eef2f7"),
        yaxis2=dict(title="Vibration", overlaying="y", side="right", showgrid=False),
    )
    return fig


def make_donut(counts):
    labels = [l for l in ["Normal", "Alerte", "Danger"] if counts.get(l, 0) > 0]
    values = [counts[l] for l in labels]
    colors = [COLORS[l] for l in labels]
    fig = go.Figure(go.Pie(labels=labels, values=values, hole=0.68,
                            marker=dict(colors=colors, line=dict(color="#ffffff", width=3)), textinfo="none"))
    fig.update_layout(paper_bgcolor="rgba(0,0,0,0)", height=230, margin=dict(l=10, r=10, t=10, b=10),
                       showlegend=True, legend=dict(orientation="v", font=dict(color="#475569", size=12)))
    return fig


def render_log_rows(events):
    rows_html = ""
    for e in reversed(events):
        c = COLORS.get(e["level"], "#888")
        rows_html += (
            f'<div class="ss-log-row"><span><span class="ss-log-dot" style="background:{c};"></span>'
            f'{e["time"]} — <b style="color:{c};">{e["level"]}</b></span>'
            f'<span>d={e["distance"]:.1f}cm &nbsp; v={e["vibration"]:.2f} &nbsp; gaz={e["presence"]}</span></div>'
        )
    return rows_html


if "history" not in st.session_state:
    st.session_state.history = deque(maxlen=HISTORY_LEN)
if "events" not in st.session_state:
    st.session_state.events = deque(maxlen=LOG_LEN)
if "counts" not in st.session_state:
    st.session_state.counts = {"Normal": 0, "Alerte": 0, "Danger": 0}
if "last" not in st.session_state:
    st.session_state.last = {"distance": 0.0, "vibration": 0.0, "presence": 0, "prediction": "Normal", "raw": "", "code": "N"}

REFRESH = 1.5 if simulation else 0.15


@st.fragment(run_every=REFRESH)
def live_panel():
    raw_line = simulate_reading() if simulation else ser.readline().decode(errors="ignore").strip()

    if raw_line:
        try:
            distance, vibration, presence = map(float, raw_line.split(","))
        except ValueError:
            distance, vibration, presence = (st.session_state.last["distance"],
                                              st.session_state.last["vibration"],
                                              st.session_state.last["presence"])
        else:
            row = pd.DataFrame([[distance, vibration, presence]], columns=FEATURES)
            prediction = model.predict(row)[0]
            code = LABEL_TO_CODE.get(prediction, "D")
            if not simulation:
                ser.write(code.encode())

            st.session_state.history.append({"distance": distance, "vibration": vibration, "presence": presence})
            st.session_state.events.append({
                "time": datetime.now().strftime("%H:%M:%S"), "level": prediction,
                "distance": distance, "vibration": vibration, "presence": int(presence),
            })
            st.session_state.counts[prediction] = st.session_state.counts.get(prediction, 0) + 1
            st.session_state.last = {"distance": distance, "vibration": vibration, "presence": presence,
                                      "prediction": prediction, "raw": raw_line, "code": code}

    last = st.session_state.last
    distance, vibration, presence = last["distance"], last["vibration"], last["presence"]
    prediction, code = last["prediction"], last["code"]
    level_color = COLORS.get(prediction, "#888")
    page = st.session_state.get("nav_page", PAGES[0])

    st.markdown(
        f'<style>.stApp {{animation: {"edge-pulse 1s infinite" if prediction == "Danger" else "none"};}}</style>',
        unsafe_allow_html=True,
    )
    st.markdown(
        f'<div class="ss-header-row"><p class="ss-h1">Tableau de bord — {page}</p>'
        f'<p class="ss-datetime">{datetime.now().strftime("%d %B %Y · %H:%M:%S")}</p></div>',
        unsafe_allow_html=True,
    )

    # ---------------- OVERVIEW ----------------
    if page == "Overview":
        k1, k2, k3, k4 = st.columns(4)
        k1.markdown(render_kpi("Niveau de risque", prediction, level_color), unsafe_allow_html=True)
        k2.markdown(render_kpi("Distance", f"{distance:.1f} cm", "#3b82f6"), unsafe_allow_html=True)
        k3.markdown(render_kpi("Vibration", f"{vibration:.2f}", "#a855f7"), unsafe_allow_html=True)
        k4.markdown(render_kpi("Gaz", "Détecté" if presence else "Absent", "#ef4444" if presence else "#22c55e"), unsafe_allow_html=True)

        st.write("")
        col1, col2 = st.columns([2, 1])
        with col1:
            st.markdown('<div class="ss-card"><div class="ss-card-title">Historique des capteurs</div>', unsafe_allow_html=True)
            st.plotly_chart(make_history_chart(pd.DataFrame(st.session_state.history)), use_container_width=True, config={"displayModeBar": False})
            st.markdown('</div>', unsafe_allow_html=True)
        with col2:
            st.markdown('<div class="ss-card"><div class="ss-card-title">Répartition des niveaux</div>', unsafe_allow_html=True)
            st.plotly_chart(make_donut(st.session_state.counts), use_container_width=True, config={"displayModeBar": False})
            st.markdown('</div>', unsafe_allow_html=True)

        st.write("")
        col1, col2 = st.columns([1, 2])
        with col1:
            total_alarms = st.session_state.counts["Alerte"] + st.session_state.counts["Danger"]
            st.markdown(f'<div class="ss-card"><div class="ss-card-title">Résumé des alertes</div>'
                        f'<div class="ss-alarm-count">{total_alarms}</div>'
                        f'<div class="ss-alarm-label">Alerte + Danger depuis le lancement</div></div>', unsafe_allow_html=True)
        with col2:
            st.markdown(f'<div class="ss-card"><div class="ss-card-title">Journal des événements</div>'
                        f'{render_log_rows(list(st.session_state.events)[-6:])}</div>', unsafe_allow_html=True)

    # ---------------- CAPTEURS ----------------
    elif page == "Capteurs":
        col1, col2 = st.columns(2)
        with col1:
            st.markdown('<div class="ss-card">', unsafe_allow_html=True)
            st.plotly_chart(make_gauge(distance, "DISTANCE (cm) — HC-SR04", 200,
                             [{"range": [0, 15], "color": "#fecaca"}, {"range": [15, 60], "color": "#fed7aa"}, {"range": [60, 200], "color": "#bbf7d0"}]),
                             use_container_width=True, config={"displayModeBar": False})
            st.markdown('</div>', unsafe_allow_html=True)
        with col2:
            st.markdown('<div class="ss-card">', unsafe_allow_html=True)
            st.plotly_chart(make_gauge(vibration, "VIBRATION — MPU-9250", 9,
                             [{"range": [0, 1.5], "color": "#bbf7d0"}, {"range": [1.5, 4], "color": "#fed7aa"}, {"range": [4, 9], "color": "#fecaca"}]),
                             use_container_width=True, config={"displayModeBar": False})
            st.markdown('</div>', unsafe_allow_html=True)
        st.write("")
        st.markdown(
            f'<div class="ss-card" style="text-align:center;"><div class="ss-card-title">Flying Fish — Détection de gaz</div>'
            f'<div class="ss-kpi-value" style="color:{"#ef4444" if presence else "#22c55e"}; font-size:2rem;">'
            f'{"GAZ DÉTECTÉ" if presence else "AIR SAIN"}</div></div>',
            unsafe_allow_html=True,
        )

    # ---------------- ALERTES ----------------
    elif page == "Alertes":
        c1, c2, c3 = st.columns(3)
        c1.markdown(render_kpi("Normal", st.session_state.counts["Normal"], COLORS["Normal"]), unsafe_allow_html=True)
        c2.markdown(render_kpi("Alerte", st.session_state.counts["Alerte"], COLORS["Alerte"]), unsafe_allow_html=True)
        c3.markdown(render_kpi("Danger", st.session_state.counts["Danger"], COLORS["Danger"]), unsafe_allow_html=True)
        st.write("")
        st.markdown(f'<div class="ss-card"><div class="ss-card-title">Journal complet des événements</div>'
                    f'{render_log_rows(list(st.session_state.events))}</div>', unsafe_allow_html=True)

    st.caption(f"Mode : **{'SIMULATION' if simulation else 'ESP32 réel'}**  ·  Dernière lecture : `{last['raw']}`  →  code : `{code}`")


live_panel()