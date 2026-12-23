from collections import Counter
import html
import json
import math
from pathlib import Path
import re
import threading

import altair as alt
import folium
from folium.plugins import MarkerCluster
import pandas as pd
from pyvis.network import Network
import streamlit as st
from streamlit_folium import st_folium

from kbs_engine.evaluate import ALL_RULES, TEST_CASES
from kbs_engine.kbs_service import explain_single_hotspot, run_batch_inference

# ==============================================================================
# KONFIGURASI & KONSTANTA DOMAIN
# ==============================================================================
ROOT_DIR = Path(__file__).resolve().parent
DATA_PATH = ROOT_DIR / "data" / "viirs-jpss1_2025_kalimantan_timur_final_project.csv"
TTL_PATH = ROOT_DIR / "kbs_engine" / "fireguard_ontology.ttl"

st.set_page_config(
    page_title="FireGuard-KB · Hotspot Kalimantan Timur 2025",
    page_icon="🔥",
    layout="wide",
    initial_sidebar_state="expanded",
)

REC_META = {
    "P01": {"color": "#C2410C", "bg": "#FDEFE7", "short": "Cek lapangan segera · hari tanpa hujan", "badge": "P01 · Cek Lapangan (Hari Kering)"},
    "P02": {"color": "#D97706", "bg": "#FDF5E6", "short": "Cek lapangan · ada hujan hari itu", "badge": "P02 · Cek Lapangan (Ada Hujan)"},
    "P02b": {"color": "#0F766E", "bg": "#E8F6F3", "short": "Cek lapangan · data hujan kosong", "badge": "P02b · Cek Lapangan (Data Hujan Kosong)"},
    "P03": {"color": "#2563EB", "bg": "#ECF2FE", "short": "Pastikan dulu sebelum ke lapangan", "badge": "P03 · Perlu Konfirmasi Dulu"},
    "P04": {"color": "#8A94A3", "bg": "#F1F3F5", "short": "Bukan kebakaran hutan/lahan (tersaring)", "badge": "P04 · Non-Vegetasi (Tersaring)"},
    "P05": {"color": "#991B1B", "bg": "#FDECEC", "short": "Data tidak lengkap / salah format", "badge": "P05 · Periksa Data Dulu"},
}
REC_ORDER = ["P01", "P02", "P02b", "P03", "P04", "P05"]
PRIO_RANK = {c: i for i, c in enumerate(REC_ORDER)}
VERIFY_CODES = ("P01", "P02", "P02b")

CONF_LABELS = {"l": "Rendah (l)", "n": "Nominal (n)", "h": "Tinggi (h)"}
TYPE_LABELS = {0: "Vegetasi (0)", 1: "Vulkanik (1)", 2: "Statis darat (2)", 3: "Perairan (3)"}

BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
BULAN_S = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
HARI = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]

BPBD_LIST = [
    "Berau", "Kutai Timur", "Kutai Kartanegara", "Kutai Barat", "Paser",
    "Mahakam Ulu", "Penajam Paser Utara", "Kota Balikpapan", "Kota Bontang", "Kota Samarinda",
]

RULES_CATALOG = [
    ("V01", "Layer 0 — Validasi", "Koordinat latitude/longitude di luar rentang valid (-90..90, -180..180)", "Data tidak valid (picu P05)", "Validasi Integritas Data"),
    ("V02", "Layer 0 — Validasi", "Format acq_date (YYYY-MM-DD) atau acq_time (0..2359, menit < 60) tidak valid", "Data tidak valid (picu P05)", "Validasi Integritas Data"),
    ("V03", "Layer 0 — Validasi", "Nilai confidence kosong atau bukan l, n, h", "Data perlu diperiksa (picu P05)", "NASA FIRMS VIIRS / Validasi"),
    ("V04", "Layer 0 — Validasi", "Nilai type kosong atau bukan 0, 1, 2, 3", "Data perlu diperiksa (picu P05)", "NASA FIRMS VIIRS / Validasi"),
    ("H01", "Layer 1 — Interpretasi", "confidence = l", "Tingkat keyakinan deteksi rendah", "Dokumentasi NASA FIRMS VIIRS"),
    ("H02", "Layer 1 — Interpretasi", "confidence = n", "Tingkat keyakinan deteksi nominal", "Dokumentasi NASA FIRMS VIIRS"),
    ("H03", "Layer 1 — Interpretasi", "confidence = h", "Tingkat keyakinan deteksi tinggi", "Dokumentasi NASA FIRMS VIIRS"),
    ("H04", "Layer 1 — Interpretasi", "type = 0", "Terindikasi sebagai kebakaran vegetasi", "Dokumentasi NASA FIRMS VIIRS"),
    ("H05", "Layer 1 — Interpretasi", "type = 1", "Terindikasi sebagai sumber panas vulkanik aktif", "Dokumentasi NASA FIRMS VIIRS"),
    ("H06", "Layer 1 — Interpretasi", "type = 2", "Terindikasi sebagai sumber panas statis lainnya", "Dokumentasi NASA FIRMS VIIRS"),
    ("H07", "Layer 1 — Interpretasi", "type = 3", "Terindikasi sebagai deteksi di wilayah perairan", "Dokumentasi NASA FIRMS VIIRS"),
    ("E01", "Layer 1 — Interpretasi", "rain_mm < 1 mm/hari", "Teridentifikasi sebagai hari tanpa hujan", "Peraturan BMKG No. 9/2019 Pasal 5"),
    ("E02", "Layer 1 — Interpretasi", "rain_mm >= 1 mm/hari", "Terdapat curah hujan pada hari pengamatan", "Peraturan BMKG No. 9/2019 Pasal 5"),
    ("E03", "Layer 1 — Interpretasi", "rain_mm kosong (NaN)", "Informasi curah hujan tidak tersedia", "Penanganan Data Tidak Lengkap"),
    ("P01", "Layer 2 — Tindak Lanjut", "Valid, type=0, confidence ∈ {n, h}, rain_mm < 1", "Prioritaskan verifikasi lapangan (perhatian hari tanpa hujan)", "Permen LHK 32/2016, P.8/2018, P.9/2018, BMKG 9/2019"),
    ("P02", "Layer 2 — Tindak Lanjut", "Valid, type=0, confidence ∈ {n, h}, rain_mm >= 1", "Prioritaskan verifikasi lapangan", "Permen LHK 32/2016, P.8/2018, NASA VIIRS"),
    ("P02b", "Layer 2 — Tindak Lanjut", "Valid, type=0, confidence ∈ {n, h}, rain_mm kosong (E03)", "Prioritaskan verifikasi lapangan (data cuaca tidak tersedia)", "Permen LHK 32/2016, P.8/2018, NASA VIIRS"),
    ("P03", "Layer 2 — Tindak Lanjut", "Valid, type=0, confidence = l", "Lakukan konfirmasi deteksi terlebih dahulu", "Dokumentasi NASA FIRMS VIIRS"),
    ("P04", "Layer 2 — Tindak Lanjut", "Valid, type ∈ {1, 2, 3}", "Tidak diprioritaskan sebagai dugaan kebakaran vegetasi", "Dokumentasi NASA FIRMS VIIRS"),
    ("P05", "Layer 2 — Tindak Lanjut", "Salah satu aturan validasi V01–V04 terpenuhi", "Periksa data sebelum tindak lanjut", "Validasi Integritas Data FireGuard-KB"),
]

REGULATIONS = [
    ("Permen LHK No. 32/2016", "Deteksi dini hotspot, pengecekan lapangan (groundcheck), dan pengendalian kebakaran hutan dan lahan."),
    ("Permen LHK No. P.8/2018", "Prosedur teknis pengecekan lapangan informasi titik panas dan verifikasi karhutla."),
    ("Permen LHK No. P.9/2018", "Pasal 6–7: parameter hari tanpa hujan sebagai konteks pendukung (bukan penetapan status Siaga/Darurat)."),
    ("Peraturan BMKG No. 9/2019", "Pasal 5: definisi hari tanpa hujan dengan akumulasi curah hujan kurang dari 1 mm/hari."),
    ("PP No. 4/2001", "Pengendalian kerusakan dan/atau pencemaran lingkungan hidup akibat kebakaran hutan dan lahan."),
    ("Inpres No. 3/2020", "Koordinasi lintas instansi dalam penanggulangan kebakaran hutan dan lahan."),
    ("UU No. 24/2007", "Dasar hukum penyelenggaraan penanggulangan bencana di Indonesia."),
    ("NASA FIRMS VIIRS (N20)", "Dokumentasi resmi resolusi 375 m serta definisi atribut confidence (l/n/h), type (0–3), dan FRP."),
    ("Open-Meteo Weather API", "Sumber variabel meteorologis harian pada grid koordinat 0,1° (temp_c, rain_mm, wind_kmh)."),
]

ATTR_MATRIX = [
    ("latitude", "Digunakan", "Validasi koordinat (V01) & pemetaan lokasi"),
    ("longitude", "Digunakan", "Validasi koordinat (V01) & pemetaan lokasi"),
    ("acq_date", "Digunakan", "Validasi tanggal (V02) & analisis temporal"),
    ("acq_time", "Digunakan", "Validasi waktu (V02) & identifikasi observasi"),
    ("confidence", "Digunakan", "Inferensi utama (V03, H01–H03, P01–P03)"),
    ("type", "Digunakan", "Inferensi utama (V04, H04–H07, P01–P04)"),
    ("rain_mm", "Digunakan", "Interpretasi hari tanpa hujan (E01–E03, P01/P02/P02b)"),
    ("frp", "Pendukung", "Daya radiasi api sebagai konteks operasional"),
    ("temp_c", "Pendukung", "Suhu udara maksimum harian sebagai konteks"),
    ("kabupaten_kota", "Digunakan", "Relasi wilayah ke otoritas BPBD dalam RDF"),
    ("provinsi", "Digunakan", "Hierarki administratif Kalimantan Timur"),
    ("pulau", "Digunakan", "Pengelompokan wilayah Pulau Kalimantan"),
    ("bright_ti4", "Tidak digunakan", "Tidak dipakai dalam aturan inferensi"),
    ("bright_ti5", "Tidak digunakan", "Tidak dipakai dalam aturan inferensi"),
    ("scan", "Tidak digunakan", "Parameter teknis sapuan satelit"),
    ("track", "Tidak digunakan", "Parameter teknis jalur satelit"),
    ("satellite", "Tidak digunakan", "Konstan N20 pada dataset ini"),
    ("instrument", "Tidak digunakan", "Konstan VIIRS pada dataset ini"),
    ("version", "Tidak digunakan", "Metadata versi produk FIRMS"),
    ("daynight", "Tidak digunakan", "Tidak menjadi dasar ambang aturan"),
    ("wind_kmh", "Tidak digunakan", "Belum ada ambang batas regulasi pada sistem"),
]

REPORT_SAMPLE_BERAU = {
    "latitude": 2.15, "longitude": 117.15, "acq_date": "2025-07-29", "acq_time": 515,
    "type": 0, "confidence": "n", "rain_mm": 0.0, "frp": 15.4, "temp_c": 32.8,
    "kabupaten_kota": "Berau", "provinsi": "Kalimantan Timur", "pulau": "Kalimantan",
}

NAV_PAGES = ["Ringkasan", "Peta Pemantauan", "Prioritas & Penalaran", "Basis Pengetahuan"]
NAV_DESC = {
    "Ringkasan": "Lihat gambaran besar titik panas sepanjang 2025: kapan ramai, di mana lokasinya, dan mana yang paling mendesak.",
    "Peta Pemantauan": "Jelajahi lokasi titik panas langsung di peta dan klik titiknya untuk melihat detail lengkap.",
    "Prioritas & Penalaran": "Masukkan data titik panas sendiri dan lihat alasan, BPBD tujuan, serta dasar hukumnya.",
    "Basis Pengetahuan": "Lihat 20 aturan sistem, dasar hukum karhutla, struktur data, dan bukti pengujian otomatis.",
}

# ==============================================================================
# GAYA VISUAL — EDITORIAL, HANGAT, BERGERAK
# ==============================================================================
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,500;0,9..144,600;1,9..144,500&family=JetBrains+Mono:wght@500;600&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap');
:root{--bg:#F5F2EA;--paper:#FBFAF6;--ink:#1A221C;--ink-2:#4A564D;--ink-3:#7D877F;--line:#E3DDCF;--forest:#1F3B30;--ember:#C2410C;--amber:#D97706;--teal:#0F766E;}
html, body, .stApp, button, input, textarea, select {font-family:'Plus Jakarta Sans',-apple-system,BlinkMacSystemFont,sans-serif;}
.stApp{background:radial-gradient(1100px 480px at 92% -8%, rgba(194,65,12,.07), transparent 62%), radial-gradient(900px 520px at -12% 6%, rgba(31,59,48,.06), transparent 60%), var(--bg);}
header[data-testid="stHeader"]{background:transparent;}
.block-container{padding-top:2.2rem;padding-bottom:4rem;max-width:1280px;}
#MainMenu, footer{visibility:hidden;}
code{color:var(--forest);background:rgba(31,59,48,.07);padding:.05rem .3rem;border-radius:4px;font-size:.84em;}

@keyframes fgUp{from{opacity:0;transform:translateY(16px);}to{opacity:1;transform:none;}}
@keyframes fgFade{from{opacity:0;}to{opacity:1;}}
@keyframes fgGrow{from{transform:scaleX(0);}to{transform:scaleX(1);}}
@keyframes fgPop{0%{opacity:0;transform:scale(0);}70%{opacity:1;transform:scale(1.3);}100%{opacity:.9;transform:scale(1);}}
@keyframes fgRing{0%{opacity:.75;transform:scale(1);}100%{opacity:0;transform:scale(3.4);}}
.fg-up{animation:fgUp .35s cubic-bezier(.2,.7,.2,1) both;}
[data-testid="stVegaLiteChart"], iframe{animation:fgFade .35s ease both;}
@media (prefers-reduced-motion: reduce){*{animation:none !important;transition:none !important;}}

/* ---------- Sidebar ---------- */
section[data-testid="stSidebar"]{background:radial-gradient(280px 220px at 0% 0%, rgba(31,59,48,.08), transparent 70%), radial-gradient(260px 260px at 100% 100%, rgba(194,65,12,.07), transparent 70%), linear-gradient(180deg, #F2EEE4 0%, #EAE5D9 100%);border-right:1px solid var(--line);transition:transform .24s cubic-bezier(.2,.7,.2,1), width .24s cubic-bezier(.2,.7,.2,1);}
section[data-testid="stSidebar"][aria-expanded="true"]{box-shadow:inset 3px 0 0 var(--forest);}
section[data-testid="stSidebar"][aria-expanded="false"]{min-width:0 !important;max-width:none !important;border-right:none !important;box-shadow:none !important;background:transparent !important;}
section[data-testid="stSidebar"] .block-container{padding-top:1.35rem;padding-left:1.15rem;padding-right:1.15rem;}
.fg-brand{display:flex;align-items:center;gap:.8rem;margin:.15rem 0 1.6rem;padding-bottom:1.1rem;border-bottom:1px solid var(--line);}
.fg-brand-mark{width:38px;height:38px;border-radius:12px;background:linear-gradient(135deg, #1F3B30 0%, #2D5545 100%);position:relative;flex:none;display:flex;align-items:center;justify-content:center;color:#FBFAF6;font-family:'Fraunces',Georgia,serif;font-weight:600;font-size:1rem;letter-spacing:-.02em;box-shadow:0 6px 14px -6px rgba(31,59,48,.45);}
.fg-brand-mark::after{content:"";position:absolute;width:10px;height:10px;border-radius:50%;background:var(--ember);right:-3px;top:-3px;box-shadow:0 0 0 3px #F0ECE2;}
.fg-brand-mark::before{content:"";position:absolute;width:10px;height:10px;border-radius:50%;background:var(--ember);right:-3px;top:-3px;animation:fgRing 2.6s ease-out infinite;}
.fg-brand-name{font-family:'Fraunces',Georgia,serif;font-size:1.25rem;font-weight:600;line-height:1.05;color:var(--ink);letter-spacing:-.015em;}
.fg-brand-sub{font-family:'JetBrains Mono',monospace;font-size:.66rem;letter-spacing:.08em;text-transform:uppercase;color:var(--ink-3);margin-top:.28rem;}
.fg-side-k{font-size:.67rem;letter-spacing:.16em;text-transform:uppercase;color:var(--ink-3);font-weight:700;margin:0 0 .55rem .25rem;display:flex;align-items:center;gap:.45rem;}
.fg-side-dot{width:6px;height:6px;border-radius:50%;background:var(--ember);display:inline-block;position:relative;}
.fg-side-dot::after{content:"";position:absolute;inset:0;border-radius:50%;background:var(--ember);animation:fgRing 2.4s ease-out infinite;}
section[data-testid="stSidebar"] div.stButton > button{display:flex !important;justify-content:flex-start !important;align-items:center !important;text-align:left !important;padding:.68rem .95rem !important;border-radius:12px !important;font-size:.9rem !important;font-weight:500 !important;background:transparent !important;border:1px solid transparent !important;color:var(--ink-2) !important;box-shadow:none !important;transition:background .18s ease, transform .18s ease, border-color .18s ease, color .18s ease !important;}
section[data-testid="stSidebar"] div.stButton > button > div,
section[data-testid="stSidebar"] div.stButton > button [data-testid="stMarkdownContainer"],
section[data-testid="stSidebar"] div.stButton > button p{width:100% !important;text-align:left !important;justify-content:flex-start !important;margin:0 !important;color:inherit !important;font-weight:inherit !important;}
section[data-testid="stSidebar"] div.stButton > button:hover{background:rgba(251,250,246,.78) !important;border-color:rgba(227,221,207,.95) !important;color:var(--ink) !important;transform:translateX(3px) !important;}
section[data-testid="stSidebar"] div.stButton > button[kind="primary"]{background:var(--paper) !important;border-color:var(--line) !important;color:var(--forest) !important;font-weight:700 !important;box-shadow:0 8px 20px -14px rgba(31,59,48,.42), inset 3.5px 0 0 var(--ember) !important;}
section[data-testid="stSidebar"] div.stButton > button[kind="primary"] p{color:var(--forest) !important;font-weight:700 !important;}
.fg-side-count{margin-top:1.75rem;padding:1.05rem 1.1rem;border-radius:16px;background:var(--paper);border:1px solid var(--line);box-shadow:0 12px 26px -20px rgba(31,59,48,.35);}
.fg-side-n{font-family:'Fraunces',Georgia,serif;font-size:2.35rem;font-weight:600;line-height:1;color:var(--ink);letter-spacing:-.02em;font-variant-numeric:tabular-nums;margin-top:.2rem;}
.fg-side-n span{font-family:'Plus Jakarta Sans',sans-serif;font-size:.82rem;color:var(--ink-3);font-weight:500;letter-spacing:0;margin-left:.28rem;}
.fg-side-bar{display:flex;gap:2px;height:7px;margin:.85rem 0 .65rem;border-radius:99px;overflow:hidden;background:#E5DFD2;}
.fg-side-bar span{transform-origin:left;animation:fgGrow .45s cubic-bezier(.2,.7,.2,1) both;}
.fg-side-s{font-size:.75rem;color:var(--ink-2);line-height:1.45;}
.fg-side-pills{display:flex;gap:.4rem;margin-top:.75rem;flex-wrap:wrap;}
.fg-side-pill{font-family:'JetBrains Mono',monospace;font-size:.68rem;font-weight:600;padding:.2rem .48rem;border-radius:999px;background:#F5F2EA;color:var(--ink-2);border:1px solid var(--line);}
.fg-side-pill b{color:var(--ember);}

/* ---------- Header editorial ---------- */
.fg-head{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:3rem;align-items:center;padding-bottom:1.8rem;margin-bottom:1.6rem;border-bottom:1px solid var(--line);}
@media (max-width:980px){.fg-head{grid-template-columns:1fr;gap:1.5rem;}}
.fg-kicker{display:flex;align-items:center;gap:.7rem;font-size:.72rem;letter-spacing:.16em;text-transform:uppercase;color:var(--ember);font-weight:700;animation:fgUp .6s both;}
.fg-kicker::before{content:"";width:28px;height:1.5px;background:currentColor;}
.fg-title{font-family:'Fraunces',Georgia,serif;font-weight:600;font-size:clamp(2.1rem,3.6vw,3.2rem);line-height:1.04;letter-spacing:-.025em;color:var(--ink);margin:.7rem 0 1rem;animation:fgUp .75s .08s both;}
.fg-title em{font-style:italic;font-weight:500;color:var(--ember);}
.fg-lead{font-size:1.02rem;line-height:1.7;color:var(--ink-2);max-width:62ch;animation:fgUp .8s .16s both;}
.fg-lead b{color:var(--ink);font-weight:700;background:linear-gradient(transparent 60%, rgba(217,119,6,.22) 60%);padding:0 .1rem;}

/* ---------- Atlas titik (SVG dari data) ---------- */
.fg-atlas{animation:fgFade 1s .2s both;}
.fg-atlas svg{width:100%;height:auto;display:block;overflow:visible;}
.fg-atlas line{stroke:#DDD6C6;stroke-width:.6;stroke-dasharray:2 3;}
.fg-atlas text{font-family:'JetBrains Mono',monospace;font-size:8.5px;fill:#A29C8D;}
.fg-atlas circle.d{transform-box:fill-box;transform-origin:center;animation:fgPop .7s cubic-bezier(.2,.8,.3,1.2) both;}
.fg-atlas circle.ring{transform-box:fill-box;transform-origin:center;fill:none;stroke-width:1.2;animation:fgRing 2.8s ease-out infinite;}
.fg-atlas-cap{display:flex;justify-content:space-between;gap:1rem;font-size:.72rem;color:var(--ink-3);margin-top:.4rem;}

/* ---------- Pita proporsi rekomendasi ---------- */
.fg-ribbon{margin:.4rem 0 .6rem;}
.fg-ribbon-bar{display:flex;gap:3px;height:12px;}
.fg-ribbon-bar span{border-radius:3px;transform-origin:left;animation:fgGrow 1.1s cubic-bezier(.2,.7,.2,1) both;}
.fg-figs{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));margin-top:1.2rem;}
@media (max-width:980px){.fg-figs{grid-template-columns:repeat(2,minmax(0,1fr));row-gap:1.2rem;}}
.fg-fig{padding:0 1.2rem;border-left:1px solid var(--line);animation:fgUp .7s both;}
.fg-fig:first-child{padding-left:0;border-left:none;}
.fg-fig-n{font-family:'Fraunces',Georgia,serif;font-size:2.05rem;font-weight:600;line-height:1;letter-spacing:-.02em;font-variant-numeric:tabular-nums;}
.fg-fig-n small{font-family:'Plus Jakarta Sans',sans-serif;font-size:.76rem;font-weight:600;color:var(--ink-3);letter-spacing:0;margin-left:.22rem;}
.fg-fig-l{font-size:.8rem;color:var(--ink-2);margin-top:.45rem;line-height:1.4;}
.fg-fig-l b{font-family:'JetBrains Mono',monospace;font-size:.72rem;margin-right:.25rem;}
.fg-fig-p{font-size:.74rem;color:var(--ink-3);margin-top:.15rem;}

/* ---------- Bab / section ---------- */
.fg-chapter{display:grid;grid-template-columns:70px minmax(0,1fr);gap:1rem;margin:3rem 0 1.1rem;animation:fgUp .7s both;}
.fg-chapter-no{font-family:'Fraunces',Georgia,serif;font-size:2.9rem;line-height:.85;font-weight:500;color:transparent;-webkit-text-stroke:1px #A59E8E;}
.fg-chapter-k{font-size:.7rem;letter-spacing:.16em;text-transform:uppercase;color:var(--ink-3);font-weight:700;}
.fg-chapter-t{font-family:'Fraunces',Georgia,serif;font-size:1.6rem;font-weight:600;line-height:1.15;letter-spacing:-.015em;color:var(--ink);margin:.25rem 0 .45rem;}
.fg-chapter-l{font-size:.93rem;line-height:1.65;color:var(--ink-2);max-width:72ch;}
.fg-chapter-l b{color:var(--ink);}
.fg-note{font-size:.78rem;color:var(--ink-3);margin-top:-.2rem;}

/* ---------- Ranking wilayah ---------- */
.fg-rank{display:flex;flex-direction:column;gap:.75rem;padding-top:.3rem;}
.fg-rank-row{display:grid;grid-template-columns:190px minmax(0,1fr) 92px;gap:1rem;align-items:center;animation:fgUp .6s both;}
@media (max-width:760px){.fg-rank-row{grid-template-columns:130px minmax(0,1fr) 78px;}}
.fg-rank-name{font-weight:600;font-size:.88rem;color:var(--ink);line-height:1.2;}
.fg-rank-name span{display:block;font-size:.7rem;color:var(--ink-3);font-weight:500;margin-top:.15rem;}
.fg-rank-track{height:10px;background:#E9E3D6;border-radius:99px;overflow:hidden;}
.fg-rank-fill{display:flex;height:100%;gap:1px;transform-origin:left;animation:fgGrow 1.2s cubic-bezier(.2,.7,.2,1) both;}
.fg-rank-num{text-align:right;font-weight:700;font-variant-numeric:tabular-nums;font-size:.92rem;}
.fg-keys{display:flex;flex-wrap:wrap;gap:.4rem 1.1rem;font-size:.75rem;color:var(--ink-2);margin:.2rem 0 .9rem;}
.fg-keys i{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:.35rem;vertical-align:-1px;}

/* ---------- Cuaca ---------- */
.fg-weather-n{font-family:'Fraunces',Georgia,serif;font-size:3rem;font-weight:600;line-height:1;letter-spacing:-.02em;color:var(--teal);}
.fg-weather-split{display:flex;height:10px;gap:2px;margin:1rem 0 .7rem;}
.fg-weather-split span{border-radius:3px;transform-origin:left;animation:fgGrow 1s cubic-bezier(.2,.7,.2,1) both;}
.fg-weather-row{display:flex;justify-content:space-between;font-size:.82rem;color:var(--ink-2);padding:.45rem 0;border-bottom:1px dashed var(--line);}
.fg-weather-row b{color:var(--ink);font-variant-numeric:tabular-nums;}
.fg-aside-note{font-size:.8rem;line-height:1.6;color:var(--ink-2);padding:.9rem 1rem;border-left:2px solid var(--ember);background:rgba(194,65,12,.05);border-radius:0 10px 10px 0;margin-top:1rem;}

/* ---------- Bilah filter (main) ---------- */
.st-key-filterbar{background:rgba(251,250,246,.85);border:1px solid var(--line);border-radius:18px;padding:1rem 1.2rem .8rem;box-shadow:0 18px 36px -30px rgba(31,59,48,.55);margin-bottom:1.5rem;}
.st-key-filterbar [data-testid="stForm"]{border:none;padding:0;background:transparent;}
.fg-filter-head{display:flex;justify-content:space-between;align-items:baseline;gap:1rem;flex-wrap:wrap;}
.fg-filter-t{font-family:'Fraunces',Georgia,serif;font-size:1.05rem;font-weight:600;color:var(--ink);}
.fg-filter-s{font-size:.78rem;color:var(--ink-3);}
.fg-filter-s b{color:var(--forest);}

/* ---------- Aside angka ---------- */
.fg-aside-figs{display:flex;flex-direction:column;}
.fg-aside-row{display:grid;grid-template-columns:155px 1fr;gap:1rem;align-items:baseline;padding:.85rem 0;border-bottom:1px solid var(--line);animation:fgUp .7s both;}
.fg-aside-row:last-child{border-bottom:none;}
.fg-aside-row .n{font-family:'Fraunces',Georgia,serif;font-size:1.75rem;font-weight:600;line-height:1.05;letter-spacing:-.02em;color:var(--ink);font-variant-numeric:tabular-nums;white-space:nowrap;}
.fg-aside-row .n small{font-family:'Plus Jakarta Sans',sans-serif;font-size:.76rem;font-weight:600;color:var(--ink-3);letter-spacing:0;margin-left:.22rem;}
.fg-aside-row .l{font-size:.84rem;color:var(--ink-2);line-height:1.45;}

/* ---------- Alur (aside penalaran) ---------- */
.fg-flow{list-style:none;margin:0;padding:0 0 0 1.4rem;position:relative;}
.fg-flow::before{content:"";position:absolute;left:5px;top:8px;bottom:8px;width:1.5px;background:linear-gradient(var(--forest), var(--ember));}
.fg-flow li{position:relative;padding:.45rem 0 .55rem;animation:fgUp .6s both;}
.fg-flow li::before{content:"";position:absolute;left:-1.4rem;top:.75rem;width:12px;height:12px;border-radius:50%;background:var(--bg);border:2px solid var(--forest);}
.fg-flow li:last-child::before{border-color:var(--ember);background:var(--ember);}
.fg-flow b{display:block;font-size:.95rem;color:var(--ink);}
.fg-flow span{font-size:.8rem;color:var(--ink-3);}

/* ---------- Kartu & detail ---------- */
.fg-card{background:var(--paper);border:1px solid var(--line);border-radius:16px;padding:1.1rem 1.25rem;margin-bottom:1rem;animation:fgUp .6s both;}
.fg-badge{display:inline-flex;align-items:center;gap:.45rem;padding:.25rem .7rem;border-radius:999px;font-size:.74rem;font-weight:700;}
.fg-badge i{width:7px;height:7px;border-radius:50%;display:inline-block;}
.fg-rule-chip{display:inline-block;font-family:'JetBrains Mono',monospace;font-size:.72rem;font-weight:600;padding:.16rem .5rem;border-radius:6px;margin:.12rem .2rem .12rem 0;background:var(--forest);color:#fff;}
.fg-rule-chip.warn{background:var(--ember);}
.fg-rule-chip.teal{background:var(--teal);}
.fg-rule-chip.muted{background:#E9E3D6;color:var(--ink-2);}
.fg-kv{display:grid;grid-template-columns:1fr 1fr;gap:.7rem 1rem;}
.fg-kv-l{font-size:.68rem;text-transform:uppercase;letter-spacing:.08em;color:var(--ink-3);font-weight:700;}
.fg-kv-v{font-family:'JetBrains Mono',monospace;font-weight:600;color:var(--ink);font-size:.83rem;margin-top:.1rem;}
.fg-sub-k{font-size:.68rem;text-transform:uppercase;letter-spacing:.1em;color:var(--ink-3);font-weight:700;margin:.9rem 0 .3rem;}

/* ---------- Putusan & langkah inferensi ---------- */
.fg-verdict{border-radius:18px;padding:1.3rem 1.4rem;border-left:4px solid var(--rec);background:var(--recbg);margin-bottom:1.3rem;animation:fgUp .6s both;}
.fg-verdict-k{font-size:.72rem;color:var(--ink-3);letter-spacing:.04em;}
.fg-verdict-t{font-family:'Fraunces',Georgia,serif;font-size:1.55rem;font-weight:600;line-height:1.2;letter-spacing:-.015em;color:var(--ink);margin:.4rem 0 .7rem;}
.fg-verdict-m{display:flex;flex-wrap:wrap;gap:.5rem 1.2rem;align-items:center;font-size:.84rem;color:var(--ink-2);}
.fg-verdict-m b{color:var(--ink);}
.fg-steps{position:relative;}
.fg-step{display:grid;grid-template-columns:36px minmax(0,1fr);gap:1rem;position:relative;padding-bottom:1.25rem;animation:fgUp .6s both;}
.fg-step:not(:last-child)::after{content:"";position:absolute;left:17px;top:38px;bottom:2px;width:2px;background:linear-gradient(var(--forest), #D9D2C2);border-radius:2px;}
.fg-step-dot{width:36px;height:36px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-family:'JetBrains Mono',monospace;font-weight:600;font-size:.8rem;background:var(--paper);border:2px solid var(--forest);color:var(--forest);}
.fg-step.fail .fg-step-dot{border-color:var(--ember);color:var(--ember);}
.fg-step.skip .fg-step-dot{border-color:#D9D2C2;color:var(--ink-3);}
.fg-step.final .fg-step-dot{background:var(--rec);border-color:var(--rec);color:#fff;}
.fg-step-k{font-size:.68rem;text-transform:uppercase;letter-spacing:.12em;color:var(--ink-3);font-weight:700;}
.fg-step-t{font-weight:700;color:var(--ink);font-size:1rem;margin:.15rem 0 .35rem;}
.fg-step-d{font-size:.84rem;color:var(--ink-2);line-height:1.55;margin-top:.3rem;}
.fg-step.skip .fg-step-t, .fg-step.skip .fg-step-d{color:var(--ink-3);}
.fg-reglist{counter-reset:reg;list-style:none;padding:0;margin:.3rem 0 0;}
.fg-reglist li{counter-increment:reg;display:grid;grid-template-columns:34px 1fr;gap:.5rem;padding:.6rem 0;border-bottom:1px solid var(--line);font-size:.86rem;color:var(--ink);line-height:1.45;animation:fgUp .5s both;}
.fg-reglist li:last-child{border-bottom:none;}
.fg-reglist li::before{content:counter(reg, decimal-leading-zero);font-family:'Fraunces',Georgia,serif;font-size:1.05rem;color:var(--ember);font-weight:600;}
.fg-graph-keys{display:flex;flex-wrap:wrap;gap:.4rem 1.2rem;font-size:.76rem;color:var(--ink-2);margin-top:.4rem;}
.fg-graph-keys i{display:inline-block;width:10px;height:10px;margin-right:.35rem;vertical-align:-1px;}

/* ---------- Kartu regulasi ---------- */
.fg-reg{padding:1rem 0;border-top:1px solid var(--line);animation:fgUp .6s both;}
.fg-reg-t{font-family:'Fraunces',Georgia,serif;font-weight:600;font-size:1.05rem;color:var(--forest);}
.fg-reg-d{font-size:.84rem;color:var(--ink-2);line-height:1.55;margin-top:.25rem;}
.fg-onto-t{font-family:'Fraunces',Georgia,serif;font-weight:600;font-size:1.1rem;color:var(--ink);margin-bottom:.5rem;}
.fg-onto{font-size:.82rem;line-height:1.95;color:var(--ink-2);}
.fg-onto code{font-size:.76rem;white-space:nowrap;}
.fg-disclaimer{font-size:.82rem;line-height:1.65;color:var(--ink-2);border-top:1px solid var(--line);padding-top:1.1rem;margin-top:2.4rem;}
.fg-disclaimer b{color:var(--ink);}
.fg-guide{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.8rem;background:var(--paper);border:1px solid var(--line);border-radius:14px;padding:.85rem 1.05rem;margin:0 0 1.3rem;}
@media (max-width:860px){.fg-guide{grid-template-columns:1fr;gap:.55rem;}}
.fg-guide-item{font-size:.8rem;line-height:1.48;color:var(--ink-2);}
.fg-guide-item b{display:block;font-size:.73rem;text-transform:uppercase;letter-spacing:.08em;color:var(--forest);margin-bottom:.15rem;}
.fg-out8{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.6rem 1rem;background:var(--paper);border:1px solid var(--line);border-radius:14px;padding:.95rem 1.1rem;margin-bottom:1.15rem;}
@media (max-width:720px){.fg-out8{grid-template-columns:1fr;}}
.fg-out8-i{border-bottom:1px dashed var(--line);padding-bottom:.42rem;}
.fg-out8-i:nth-last-child(-n+2){border-bottom:none;padding-bottom:0;}
.fg-out8-k{font-size:.67rem;text-transform:uppercase;letter-spacing:.08em;color:var(--ink-3);font-weight:700;}
.fg-out8-v{font-size:.83rem;color:var(--ink);font-weight:600;margin-top:.12rem;line-height:1.38;}

/* ---------- Tombol ---------- */
div.stButton > button, div.stFormSubmitButton > button, div.stDownloadButton > button, div[data-testid="stPopover"] button{border-radius:12px;font-weight:600;transition:transform .2s ease, box-shadow .2s ease, background .2s ease;}
div.stButton > button:not([kind="primary"]), div.stDownloadButton > button, div[data-testid="stPopover"] button{background:var(--paper);color:var(--ink) !important;border:1px solid #D8D1C2;}
div.stButton > button:not([kind="primary"]):hover, div.stDownloadButton > button:hover{border-color:var(--forest);color:var(--forest) !important;transform:translateY(-1px);}
div.stButton > button[kind="primary"], div.stFormSubmitButton > button{background:var(--forest) !important;border:1px solid var(--forest) !important;}
div.stButton > button[kind="primary"] p, div.stFormSubmitButton > button p, div.stButton > button[kind="primary"], div.stFormSubmitButton > button{color:#FFFFFF !important;}
div.stButton > button[kind="primary"]:hover, div.stFormSubmitButton > button:hover{background:#2A4D3F !important;transform:translateY(-1px);box-shadow:0 10px 22px -14px rgba(31,59,48,.7);}
.st-key-presets div.stButton > button{border-radius:999px;font-size:.85rem;}
.st-key-whatif{background:var(--paper);border:1px solid var(--line);border-radius:18px;padding:1.1rem 1.2rem;}
.st-key-whatif [data-testid="stForm"]{border:none;padding:0;}
.st-key-chapter_footer{margin-top:3.5rem;padding-top:1.6rem;border-top:1px solid var(--line);}
.st-key-chapter_footer div.stButton > button{min-height:72px;border-radius:18px;justify-content:flex-start;padding:0 1.4rem;}
.st-key-chapter_footer div.stButton > button p{font-family:'Fraunces',Georgia,serif;font-size:1.2rem;font-weight:600;}
.fg-next-k{font-size:.7rem;letter-spacing:.16em;text-transform:uppercase;color:var(--ink-3);font-weight:700;margin-bottom:.15rem;}
.fg-next-d{font-size:.84rem;color:var(--ink-2);margin-bottom:.8rem;}
div[data-testid="stTabs"] button p{font-size:.92rem;}
</style>
"""


# ==============================================================================
# UTILITAS
# ==============================================================================
def _h(raw: str) -> str:
    """Rapatkan HTML jadi satu baris agar tidak terbaca sebagai blok kode Markdown."""
    return " ".join(line.strip() for line in raw.splitlines() if line.strip())


def md(raw: str) -> None:
    st.markdown(_h(raw), unsafe_allow_html=True)


def nf(n) -> str:
    return f"{int(n):,}".replace(",", ".")


def pf(x: float, d: int = 1) -> str:
    return f"{x:.{d}f}".replace(".", ",")


def _safe_id(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", str(raw)).strip("_") or "hotspot"


def _fmt_time(val) -> str:
    try:
        t = int(float(val))
        return f"{t // 100:02d}:{t % 100:02d} UTC"
    except (ValueError, TypeError):
        return "-"


def _fmt_date(ts) -> str:
    ts = pd.Timestamp(ts)
    return f"{ts.day} {BULAN_S[ts.month - 1]} {ts.year}"


def _esc(val) -> str:
    return html.escape(str(val))


def bpbd_label(kab: str) -> str:
    return f"BPBD {kab}" if str(kab).startswith("Kota") else f"BPBD Kab. {kab}"


def rec_badge(code: str) -> str:
    m = REC_META.get(code, REC_META["P05"])
    return f'<span class="fg-badge" style="color:{m["color"]};background:{m["bg"]};"><i style="background:{m["color"]};"></i>{_esc(m["badge"])}</span>'


def rule_chip(rule_id: str) -> str:
    rid = rule_id.strip()
    cls = ""
    if rid in ("V01", "V02", "V03", "V04", "P05", "P01", "E01"):
        cls = "warn"
    elif rid in ("E03", "P02b"):
        cls = "teal"
    return f'<span class="fg-rule-chip {cls}">{_esc(rid)}</span>'


def page_header(kicker: str, title_html: str, lead_html: str, aside_html: str = "") -> None:
    md(f"""
    <div class="fg-head">
      <div>
        <div class="fg-kicker">{_esc(kicker)}</div>
        <div class="fg-title">{title_html}</div>
        <div class="fg-lead">{lead_html}</div>
      </div>
      <div>{aside_html}</div>
    </div>
    """)


def chapter(no: str, kicker: str, title: str, lead_html: str) -> None:
    md(f"""
    <div class="fg-chapter">
      <div class="fg-chapter-no">{_esc(no)}</div>
      <div>
        <div class="fg-chapter-k">{_esc(kicker)}</div>
        <div class="fg-chapter-t">{_esc(title)}</div>
        <div class="fg-chapter-l">{lead_html}</div>
      </div>
    </div>
    """)


def aside_figs(rows: list[tuple[str, str]]) -> str:
    items = "".join(
        f'<div class="fg-aside-row" style="animation-delay:{0.15 + i * 0.1:.2f}s"><div class="n">{n}</div><div class="l">{l}</div></div>'
        for i, (n, l) in enumerate(rows)
    )
    return f'<div class="fg-aside-figs">{items}</div>'


def altair_theme(chart):
    return (
        chart.configure_view(strokeWidth=0)
        .configure(background="transparent")
        .configure_axis(
            labelFont="Plus Jakarta Sans", titleFont="Plus Jakarta Sans",
            labelColor="#6B756D", titleColor="#4A564D", labelFontSize=11, titleFontSize=11,
            titleFontWeight=600, gridColor="#E7E1D4", gridDash=[2, 3], domain=False, ticks=False,
        )
        .configure_legend(
            labelFont="Plus Jakarta Sans", titleFont="Plus Jakarta Sans",
            labelColor="#4A564D", titleColor="#1A221C", orient="top", symbolType="circle",
        )
    )


def page_guide(items: list[tuple[str, str]]) -> None:
    cells = "".join(
        f'<div class="fg-guide-item"><b>{_esc(title)}</b>{desc}</div>'
        for title, desc in items
    )
    md(f'<div class="fg-guide">{cells}</div>')


def _parse_optional_float(raw) -> tuple[float | None, bool]:
    """Konversi aman ke float terbatas; mengembalikan (nilai_atau_None, apakah_diabaikan_karena_bukan_angka)."""
    if raw is None:
        return None, False
    if isinstance(raw, (int, float)):
        v = float(raw)
        return (v, False) if math.isfinite(v) else (None, True)
    s = str(raw).strip().replace(",", ".")
    if s == "" or s.lower() in ("nan", "none", "null", "kosong", "-", "n/a", "na"):
        return None, False
    try:
        v = float(s)
        return (v, False) if math.isfinite(v) else (None, True)
    except ValueError:
        return None, True


def _parse_coord_or_raw(raw):
    """Biarkan koordinat tidak valid tetap masuk ke V01 tanpa crash."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw) if math.isfinite(float(raw)) else str(raw)
    s = str(raw).strip().replace(",", ".")
    if s == "" or s.lower() in ("nan", "none", "null", "kosong", "-"):
        return None
    try:
        v = float(s)
        return v if math.isfinite(v) else s
    except ValueError:
        return s


def sanitize_manual_record(raw: dict) -> tuple[dict, list[str]]:
    """Sanitasi input bebas agar berapa pun / apa pun nilainya tidak pernah menimbulkan exception."""
    notes: list[str] = []
    rain_val, rain_bad = _parse_optional_float(raw.get("rain_mm"))
    if rain_bad:
        notes.append("Nilai curah hujan bukan angka valid → diperlakukan sebagai data kosong (E03).")
    elif rain_val is not None and rain_val < 0:
        notes.append("Curah hujan negatif (< 0 mm) disesuaikan ke 0,0 mm (hari tanpa hujan / E01).")
        rain_val = 0.0

    frp_val, frp_bad = _parse_optional_float(raw.get("frp"))
    if frp_bad:
        notes.append("Nilai FRP bukan angka valid → ditampilkan sebagai kosong (tidak menghambat inferensi).")

    temp_val, temp_bad = _parse_optional_float(raw.get("temp_c"))
    if temp_bad:
        notes.append("Nilai suhu bukan angka valid → ditampilkan sebagai kosong (tidak menghambat inferensi).")

    conf_raw = raw.get("confidence")
    conf_s = "" if conf_raw is None else str(conf_raw).strip()
    conf_val = None if conf_s == "" or conf_s.lower() in ("(kosong)", "none", "null", "nan", "kosong", "-") else conf_s

    type_raw = raw.get("type")
    type_s = "" if type_raw is None else str(type_raw).strip()
    type_val = None if type_s == "" or type_s.lower() in ("(kosong)", "none", "null", "nan", "kosong", "-") else type_s

    date_raw = raw.get("acq_date")
    date_s = "" if date_raw is None else str(date_raw).strip()
    date_val = None if date_s == "" or date_s.lower() in ("none", "null", "nan", "kosong", "-") else date_s

    time_raw = raw.get("acq_time")
    time_s = "" if time_raw is None else str(time_raw).strip()
    time_val = None if time_s == "" or time_s.lower() in ("none", "null", "nan", "kosong", "-") else time_s

    kab_s = str(raw.get("kabupaten_kota") or "").strip()
    # Pastikan aman untuk URI fragment di rdflib
    kab_clean = re.sub(r"[^A-Za-z0-9\s\-]", "", kab_s).strip()

    clean = {
        "latitude": _parse_coord_or_raw(raw.get("latitude")),
        "longitude": _parse_coord_or_raw(raw.get("longitude")),
        "acq_date": date_val,
        "acq_time": time_val,
        "confidence": conf_val,
        "type": type_val,
        "rain_mm": rain_val,
        "frp": frp_val,
        "temp_c": temp_val,
        "kabupaten_kota": kab_clean,
        "provinsi": str(raw.get("provinsi") or "Kalimantan Timur").strip() or "Kalimantan Timur",
        "pulau": str(raw.get("pulau") or "Kalimantan").strip() or "Kalimantan",
    }
    return clean, notes


def render_interactive_tour(page_key: str, steps: list[dict], force_restart: bool = False) -> None:
    """Tutorial interaktif dengan kursor penunjuk & spotlight (client-side, nol rerun)."""
    steps_json = json.dumps(steps, ensure_ascii=False)
    safe_key = re.sub(r"[^A-Za-z0-9_]", "_", page_key)
    force_js = "true" if force_restart else "false"
    tour_html = f"""
    <script>
    (function() {{
      const doc = window.parent && window.parent.document;
      const win = window.parent;
      if (!doc || !win) return;

      const STORAGE_KEY = "fg_tour_done_{safe_key}";
      const FORCE = {force_js};
      if (FORCE) {{
        try {{ win.sessionStorage.removeItem(STORAGE_KEY); }} catch (e) {{}}
      }}
      try {{
        if (!FORCE && win.sessionStorage.getItem(STORAGE_KEY) === "1") return;
      }} catch (e) {{}}

      const STEPS = {steps_json};
      if (!STEPS.length) return;

      // Bersihkan instance lama jika ada
      const oldRoot = doc.getElementById("fg-tour-root");
      if (oldRoot) oldRoot.remove();
      const oldStyle = doc.getElementById("fg-tour-style");
      if (oldStyle) oldStyle.remove();

      const style = doc.createElement("style");
      style.id = "fg-tour-style";
      style.textContent = `
        #fg-tour-root {{ position: fixed; inset: 0; z-index: 2147483640 !important; pointer-events: none; font-family: 'Plus Jakarta Sans', sans-serif; }}
        #fg-tour-backdrop {{ position: fixed; inset: 0; background: rgba(26, 34, 28, 0.34); pointer-events: auto; transition: opacity .22s ease; }}
        #fg-tour-spot {{
          position: fixed; border-radius: 14px;
          border: 2.5px solid #C2410C;
          box-shadow: 0 0 0 9999px rgba(26, 34, 28, 0.36), 0 0 0 6px rgba(194, 65, 12, 0.22);
          background: transparent; pointer-events: none; z-index: 2147483642 !important;
          transition: top .34s cubic-bezier(.2,.7,.2,1), left .34s cubic-bezier(.2,.7,.2,1), width .34s cubic-bezier(.2,.7,.2,1), height .34s cubic-bezier(.2,.7,.2,1);
        }}
        #fg-tour-cursor {{
          position: fixed; width: 34px; height: 34px; pointer-events: none; z-index: 2147483645 !important;
          transition: top .36s cubic-bezier(.2,.7,.2,1), left .36s cubic-bezier(.2,.7,.2,1);
          filter: drop-shadow(0 4px 10px rgba(26,34,28,.35));
          animation: fgCursorBob 1.3s ease-in-out infinite;
        }}
        @keyframes fgCursorBob {{
          0%, 100% {{ transform: translate(0, 0); }}
          50% {{ transform: translate(-4px, -4px); }}
        }}
        #fg-tour-card {{
          position: fixed; width: 340px; max-width: calc(100vw - 28px);
          background: #FBFAF6; color: #1A221C; border: 1.5px solid #D8D1C2;
          border-radius: 16px; padding: 16px 18px 14px; pointer-events: auto; z-index: 2147483647 !important;
          box-shadow: 0 18px 42px -12px rgba(26, 34, 28, 0.32);
          transition: top .32s cubic-bezier(.2,.7,.2,1), left .32s cubic-bezier(.2,.7,.2,1);
        }}
        .fg-tc-top {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }}
        .fg-tc-badge {{
          font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 700;
          color: #C2410C; background: #FDEFE7; padding: 3px 9px; border-radius: 999px;
        }}
        .fg-tc-skip {{
          background: none; border: none; color: #7D877F; font-size: 12px; font-weight: 600;
          cursor: pointer; padding: 2px 6px; border-radius: 6px;
        }}
        .fg-tc-skip:hover {{ color: #1A221C; background: #EFEBE1; }}
        .fg-tc-title {{ font-family: 'Fraunces', Georgia, serif; font-size: 17px; font-weight: 600; color: #1A221C; margin: 0 0 6px; line-height: 1.25; }}
        .fg-tc-body {{ font-size: 13px; color: #4A564D; line-height: 1.55; margin: 0 0 14px; }}
        .fg-tc-foot {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
        .fg-tc-btn {{
          font-family: 'Plus Jakarta Sans', sans-serif; font-size: 12.5px; font-weight: 600;
          border-radius: 10px; padding: 7px 13px; cursor: pointer; transition: all .15s ease;
        }}
        .fg-tc-prev {{ background: #F5F2EA; color: #1A221C; border: 1px solid #D8D1C2; }}
        .fg-tc-prev:hover:not(:disabled) {{ border-color: #1F3B30; color: #1F3B30; }}
        .fg-tc-prev:disabled {{ opacity: 0.4; cursor: default; }}
        .fg-tc-next {{ background: #1F3B30; color: #FFFFFF; border: 1px solid #1F3B30; margin-left: auto; }}
        .fg-tc-next:hover {{ background: #2A4D3F; }}
      `;
      doc.head.appendChild(style);

      const root = doc.createElement("div");
      root.id = "fg-tour-root";
      root.innerHTML = `
        <div id="fg-tour-backdrop"></div>
        <div id="fg-tour-spot"></div>
        <div id="fg-tour-cursor">
          <svg viewBox="0 0 36 36" width="34" height="34" fill="none" xmlns="http://www.w3.org/2000/svg">
            <circle cx="8" cy="8" r="7" fill="rgba(194,65,12,0.22)"/>
            <path d="M7 5L27 14.5L18.2 17.8L14.8 27L7 5Z" fill="#C2410C" stroke="#FBFAF6" stroke-width="2.2" stroke-linejoin="round"/>
          </svg>
        </div>
        <div id="fg-tour-card" role="dialog" aria-label="Panduan Interaktif">
          <div class="fg-tc-top">
            <span class="fg-tc-badge" id="fg-tc-step"></span>
            <button type="button" class="fg-tc-skip" id="fg-tc-skip">Lewati ✕</button>
          </div>
          <div class="fg-tc-title" id="fg-tc-title"></div>
          <div class="fg-tc-body" id="fg-tc-body"></div>
          <div class="fg-tc-foot">
            <button type="button" class="fg-tc-btn fg-tc-prev" id="fg-tc-prev">← Sebelumnya</button>
            <button type="button" class="fg-tc-btn fg-tc-next" id="fg-tc-next">Lanjut →</button>
          </div>
        </div>
      `;
      doc.body.appendChild(root);

      const backdrop = doc.getElementById("fg-tour-backdrop");
      const spot = doc.getElementById("fg-tour-spot");
      const cursor = doc.getElementById("fg-tour-cursor");
      const card = doc.getElementById("fg-tour-card");
      const elStep = doc.getElementById("fg-tc-step");
      const elTitle = doc.getElementById("fg-tc-title");
      const elBody = doc.getElementById("fg-tc-body");
      const btnPrev = doc.getElementById("fg-tc-prev");
      const btnNext = doc.getElementById("fg-tc-next");
      const btnSkip = doc.getElementById("fg-tc-skip");

      let idx = 0;

      function closeTour() {{
        try {{ win.sessionStorage.setItem(STORAGE_KEY, "1"); }} catch (e) {{}}
        root.remove();
        win.removeEventListener("resize", positionCurrent);
      }}

      function findTarget(sel) {{
        if (!sel) return null;
        try {{ return doc.querySelector(sel); }} catch (e) {{ return null; }}
      }}

      function positionCurrent() {{
        const st = STEPS[idx];
        const target = findTarget(st.selector);
        const vw = win.innerWidth;
        const vh = win.innerHeight;
        const sb = doc.querySelector("section[data-testid='stSidebar'][aria-expanded='true']");
        const sbRight = sb ? Math.max(0, sb.getBoundingClientRect().right) : 0;

        if (target && target.getBoundingClientRect().width > 10 && target.getBoundingClientRect().height > 10) {{
          const r = target.getBoundingClientRect();
          const pad = 6;
          const top = Math.max(8, r.top - pad);
          const left = Math.max(8, r.left - pad);
          const width = Math.min(vw - left - 8, Math.max(40, r.width + pad * 2));
          const height = Math.min(vh - top - 8, Math.max(32, r.height + pad * 2));

          backdrop.style.display = "none";
          spot.style.display = "block";
          spot.style.top = top + "px";
          spot.style.left = left + "px";
          spot.style.width = width + "px";
          spot.style.height = height + "px";

          cursor.style.display = "block";
          cursor.style.top = Math.min(vh - 44, top + Math.min(36, height * 0.25)) + "px";
          cursor.style.left = Math.min(vw - 44, left + Math.min(width - 18, Math.max(24, width * 0.2))) + "px";

          const cardW = 340;
          const cardH = card.offsetHeight || 190;
          const isSidebarTarget = st.selector && st.selector.includes("stSidebar");
          let cTop, cLeft;
          if (isSidebarTarget && vw > r.right + cardW + 24) {{
            cLeft = r.right + 18;
            cTop = Math.max(24, Math.min(vh - cardH - 20, top + 80));
          }} else {{
            cTop = top + height + 14;
            cLeft = Math.max(sbRight > 0 && left >= sbRight - 10 ? sbRight + 14 : 14, left);
            if (cTop + cardH > vh - 14) {{
              cTop = Math.max(14, top - cardH - 14);
            }}
            if (cLeft + cardW > vw - 14) {{
              cLeft = Math.max(14, vw - cardW - 14);
            }}
          }}
          card.style.top = cTop + "px";
          card.style.left = cLeft + "px";
        }} else {{
          backdrop.style.display = "block";
          spot.style.display = "none";
          cursor.style.display = "none";
          const mainCenterX = sbRight + (vw - sbRight - 340) / 2;
          card.style.top = Math.max(24, (vh - 210) / 2) + "px";
          card.style.left = Math.max(14, mainCenterX) + "px";
        }}
      }}

      function showStep(i) {{
        idx = Math.max(0, Math.min(STEPS.length - 1, i));
        const st = STEPS[idx];
        elStep.textContent = "Panduan · " + (idx + 1) + " / " + STEPS.length;
        elTitle.textContent = st.title;
        elBody.textContent = st.body;
        btnPrev.disabled = idx === 0;
        btnNext.textContent = idx === STEPS.length - 1 ? "Selesai ✓" : "Lanjut →";

        const target = findTarget(st.selector);
        if (target) {{
          target.scrollIntoView({{ behavior: "smooth", block: "center" }});
          setTimeout(positionCurrent, 220);
        }} else {{
          positionCurrent();
        }}
      }}

      btnSkip.addEventListener("click", closeTour);
      backdrop.addEventListener("click", closeTour);
      btnPrev.addEventListener("click", () => showStep(idx - 1));
      btnNext.addEventListener("click", () => {{
        if (idx === STEPS.length - 1) closeTour();
        else showStep(idx + 1);
      }});
      win.addEventListener("resize", positionCurrent);

      setTimeout(() => showStep(0), 260);
    }})();
    </script>
    """
    render_html_embed(tour_html, height=1)


def _fmt_input_str(val) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and math.isnan(val):
        return ""
    return str(val)


def _set_page(page_name: str, hotspot_record: dict | None = None, hotspot_id: str | None = None):
    st.session_state["nav_page"] = page_name
    if hotspot_record is not None:
        st.session_state["active_record"] = dict(hotspot_record)
        st.session_state["active_hotspot_id"] = _safe_id(hotspot_id or "selected")
        st.session_state["manual_notes"] = []
        st.session_state["form_sync_nonce"] = st.session_state.get("form_sync_nonce", 0) + 1


def navigate_to(page_name: str, hotspot_record: dict | None = None, hotspot_id: str | None = None):
    _set_page(page_name, hotspot_record, hotspot_id)
    st.rerun()


def render_html_embed(html_str: str, height: int = 430) -> None:
    if hasattr(st, "iframe"):
        st.iframe(html_str, height=height)
    else:
        from streamlit.components.v1 import html as st_html
        st_html(html_str, height=height, scrolling=False)


# ==============================================================================
# DATA, LOCK THREAD-SAFE RDFLIB & CACHE
# ==============================================================================
@st.cache_resource
def _get_sparql_lock() -> threading.Lock:
    """Mengamankan pyparsing/rdflib agar tidak race condition saat multi-thread/rerun."""
    return threading.Lock()


def _freeze_record(rec: dict) -> tuple:
    items = []
    for k in sorted(rec.keys()):
        v = rec[k]
        if isinstance(v, float) and math.isnan(v):
            v = None
        items.append((k, v))
    return tuple(items)


@st.cache_data(show_spinner=False, max_entries=256)
def cached_explain_hotspot(frozen_record: tuple, hotspot_id: str) -> dict:
    rec = dict(frozen_record)
    try:
        with _get_sparql_lock():
            return explain_single_hotspot(rec, hotspot_id=hotspot_id)
    except Exception as exc:
        return {
            "inference": {
                "valid": False,
                "validation_errors": [f"Input tidak dapat diproses ({type(exc).__name__})"],
                "facts": {},
                "recommendation_code": "P05",
                "recommendation": "Periksa data sebelum tindak lanjut",
                "fired_rules": ["P05"],
            },
            "sparql_explanation": {
                "recommendation": "Periksa data sebelum tindak lanjut",
                "regency": "-",
                "authority": "-",
                "regulatory_sources": ["Aturan Validasi Integritas Data FireGuard-KB"],
                "triggered_rules": [{"id": "P05", "label": "Tindak lanjut: periksa data sebelum proses inferensi"}],
            },
            "ego_graph": {"nodes": [{"id": f"Hotspot_{hotspot_id}", "label": f"Hotspot_{hotspot_id}"}], "edges": []},
        }


@st.cache_data(show_spinner="Menjalankan inferensi Forward Chaining pada 5.231 observasi VIIRS…")
def load_and_infer_dataset() -> pd.DataFrame:
    df = pd.read_csv(DATA_PATH)
    res = run_batch_inference(df)
    res["row_id"] = res.index.astype(int)
    res["acq_date_dt"] = pd.to_datetime(res["acq_date"], errors="coerce")
    res["month"] = res["acq_date_dt"].dt.month
    res["bulan_dt"] = res["acq_date_dt"].dt.to_period("M").dt.to_timestamp()
    res["conf_label"] = res["confidence"].astype(str).str.lower().map(CONF_LABELS).fillna("Tidak diketahui")
    res["weather_available"] = res["rain_mm"].notna()
    res["prio_rank"] = res["recommendation_code"].map(PRIO_RANK).fillna(9).astype(int)
    return res


@st.cache_data(show_spinner=False)
def cached_rule_activations(fired_rules_series: tuple[str, ...]) -> pd.DataFrame:
    counter = Counter()
    for trace in fired_rules_series:
        for r in str(trace).split(", "):
            if r:
                counter[r] += 1
    order = ["V01", "V02", "V03", "V04", "H01", "H02", "H03", "H04", "H05", "H06", "H07", "E01", "E02", "E03", "P01", "P02", "P02b", "P03", "P04", "P05"]
    return pd.DataFrame([{"Rule": r, "Aktivasi": counter.get(r, 0), "Lapis": r[0]} for r in order])


@st.cache_data(show_spinner=False)
def run_cached_evaluation() -> tuple[pd.DataFrame, dict]:
    rows = []
    covered = set()
    sparql_ok_count = 0
    with _get_sparql_lock():
        for tc in TEST_CASES:
            out = explain_single_hotspot(tc["input"], hotspot_id=tc["id"])
            inf, sp = out["inference"], out["sparql_explanation"]
            inf_ok = inf["recommendation_code"] == tc["expected_code"] and inf["fired_rules"] == tc["expected_rules"]
            sparql_ok = (
                sp["recommendation"] == inf["recommendation"]
                and {r["id"] for r in sp["triggered_rules"]} == set(inf["fired_rules"])
                and len(sp["regulatory_sources"]) > 0
            )
            sparql_ok_count += int(sparql_ok)
            covered.update(inf["fired_rules"])
            rows.append({
                "Kode": tc["id"], "Skenario": tc["desc"], "Target": tc["expected_code"],
                "Aktual": inf["recommendation_code"], "Aturan Aktif": ", ".join(inf["fired_rules"]),
                "SPARQL Sinkron": "Ya" if sparql_ok else "Tidak",
                "Status": "Berhasil" if (inf_ok and sparql_ok) else "Gagal",
            })
        run_a = explain_single_hotspot(TEST_CASES[0]["input"], hotspot_id="TC12")
        run_b = explain_single_hotspot(TEST_CASES[0]["input"], hotspot_id="TC12")
    consistent = run_a["inference"] == run_b["inference"] and run_a["sparql_explanation"] == run_b["sparql_explanation"]
    sparql_ok_count += int(consistent)
    rows.append({
        "Kode": "TC12", "Skenario": "Uji konsistensi end-to-end (TC01 dijalankan 2x)", "Target": "Identik",
        "Aktual": "Identik" if consistent else "Berbeda", "Aturan Aktif": ", ".join(run_a["inference"]["fired_rules"]),
        "SPARQL Sinkron": "Ya" if consistent else "Tidak", "Status": "Berhasil" if consistent else "Gagal",
    })
    df_eval = pd.DataFrame(rows)
    return df_eval, {
        "total": len(df_eval),
        "passed": int((df_eval["Status"] == "Berhasil").sum()),
        "sparql_ok": sparql_ok_count,
        "covered": len(covered),
        "all_rules": len(ALL_RULES),
    }


if not DATA_PATH.exists():
    st.error(f"Dataset tidak ditemukan di `{DATA_PATH}`.")
    st.stop()

st.markdown(_h(CSS), unsafe_allow_html=True)
df_all = load_and_infer_dataset()

MIN_DATE = df_all["acq_date_dt"].min().date()
MAX_DATE = df_all["acq_date_dt"].max().date()
YEAR = MIN_DATE.year
ALL_KABS = sorted(df_all["kabupaten_kota"].dropna().unique().tolist())
AVAILABLE_RECS = [r for r in REC_ORDER if r in set(df_all["recommendation_code"])]
LAT_MIN, LAT_MAX = float(df_all["latitude"].min()) - 0.15, float(df_all["latitude"].max()) + 0.15
LON_MIN, LON_MAX = float(df_all["longitude"].min()) - 0.15, float(df_all["longitude"].max()) + 0.15


# ==============================================================================
# STATE: NAVIGASI & FILTER (FILTER DIPERTAHANKAN SAAT PINDAH HALAMAN)
# ==============================================================================
def filter_defaults() -> dict:
    return {"f_dates": (MIN_DATE, MAX_DATE), "f_kabs": [], "f_recs": [], "f_conf": [], "f_types": []}


for _k, _v in filter_defaults().items():
    if _k not in st.session_state:
        st.session_state[_k] = _v
    else:
        st.session_state[_k] = st.session_state[_k]

st.session_state.setdefault("nav_page", NAV_PAGES[0])
st.session_state.setdefault("active_record", dict(REPORT_SAMPLE_BERAU))
st.session_state.setdefault("active_hotspot_id", "berau_20250729")
st.session_state.setdefault("selected_map_row", None)
st.session_state.setdefault("form_sync_nonce", 0)


def reset_filters():
    for k, v in filter_defaults().items():
        st.session_state[k] = v


def _get_filter_key() -> tuple:
    dr = st.session_state.get("f_dates")
    if isinstance(dr, (tuple, list)) and len(dr) == 2:
        d0, d1 = str(dr[0]), str(dr[1])
    else:
        d0, d1 = str(MIN_DATE), str(MAX_DATE)
    return (
        d0,
        d1,
        tuple(sorted(st.session_state.get("f_kabs", []))),
        tuple(sorted(st.session_state.get("f_recs", []))),
        tuple(sorted(st.session_state.get("f_conf", []))),
        tuple(sorted(st.session_state.get("f_types", []))),
    )


@st.cache_data(show_spinner=False, max_entries=64)
def apply_filters_cached(filter_key: tuple) -> pd.DataFrame:
    d0, d1, kabs, recs, confs, types = filter_key
    mask = df_all["acq_date_dt"].between(pd.Timestamp(d0), pd.Timestamp(d1))
    if kabs:
        mask &= df_all["kabupaten_kota"].isin(kabs)
    if recs:
        mask &= df_all["recommendation_code"].isin(recs)
    if confs:
        mask &= df_all["confidence"].astype(str).str.lower().isin(confs)
    if types:
        mask &= df_all["type"].isin(types)
    return df_all.loc[mask]


def is_filtered() -> bool:
    d = filter_defaults()
    return any(
        (list(st.session_state[k]) if isinstance(st.session_state[k], (list, tuple)) else st.session_state[k])
        != (list(v) if isinstance(v, (list, tuple)) else v)
        for k, v in d.items()
    )


FILTER_KEY = _get_filter_key()
df_filt = apply_filters_cached(FILTER_KEY)


def render_filter_bar():
    n = len(df_filt)
    summary = f"Menampilkan <b>{nf(n)} titik</b> dari {nf(len(df_all))} total"
    if n:
        summary += f" · {_fmt_date(df_filt['acq_date_dt'].min())} – {_fmt_date(df_filt['acq_date_dt'].max())}"
    with st.container(key="filterbar"):
        md(f"""
        <div class="fg-filter-head">
          <div class="fg-filter-t">Saring observasi</div>
          <div class="fg-filter-s">{summary}</div>
        </div>
        <div class="fg-note" style="margin:.15rem 0 .65rem;">Pilih filter yang diinginkan lalu klik <b>Terapkan Filter</b> — seluruh grafik, peta, tabel, dan angka di sidebar langsung diperbarui sekaligus.</div>
        """)
        with st.form("fg_filter_form", border=False):
            r1c1, r1c2, r1c3 = st.columns([1.15, 1.35, 1.35], vertical_alignment="bottom")
            with r1c1:
                in_dates = st.date_input("Rentang tanggal", value=st.session_state["f_dates"], min_value=MIN_DATE, max_value=MAX_DATE, format="DD/MM/YYYY")
            with r1c2:
                in_kabs = st.multiselect("Kabupaten / kota", options=ALL_KABS, default=st.session_state["f_kabs"], placeholder="Semua wilayah (10)")
            with r1c3:
                in_recs = st.multiselect(
                    "Kode Prioritas", options=AVAILABLE_RECS, default=st.session_state["f_recs"], placeholder="Semua kategori",
                    format_func=lambda c: f"{c} · {REC_META[c]['short']}",
                )
            r2c1, r2c2, r2c3, r2c4 = st.columns([1.25, 1.25, 0.72, 0.58], vertical_alignment="bottom")
            with r2c1:
                in_conf = st.multiselect("Keyakinan satelit (Confidence)", options=["h", "n", "l"], default=st.session_state["f_conf"],
                                         format_func=lambda c: CONF_LABELS[c], placeholder="Semua tingkat")
            with r2c2:
                in_types = st.multiselect("Jenis sumber panas (Type)", options=[0, 2, 3, 1], default=st.session_state["f_types"],
                                          format_func=lambda t: TYPE_LABELS[t], placeholder="Semua jenis")
            with r2c3:
                apply_clicked = st.form_submit_button("Terapkan Filter", width="stretch")
            with r2c4:
                reset_clicked = st.form_submit_button("Reset", width="stretch")

        if apply_clicked:
            st.session_state["f_dates"] = in_dates
            st.session_state["f_kabs"] = in_kabs
            st.session_state["f_recs"] = in_recs
            st.session_state["f_conf"] = in_conf
            st.session_state["f_types"] = in_types
            st.rerun()
        elif reset_clicked:
            reset_filters()
            st.rerun()


def chapter_footer(current: str):
    idx = NAV_PAGES.index(current)
    nxt = NAV_PAGES[(idx + 1) % len(NAV_PAGES)]
    prev = NAV_PAGES[idx - 1] if idx > 0 else None
    with st.container(key="chapter_footer"):
        c1, c2 = st.columns([1, 1.7], gap="medium")
        with c1:
            if prev:
                md(f'<div class="fg-next-k">Sebelumnya</div><div class="fg-next-d">{_esc(NAV_DESC[prev])}</div>')
                st.button(f"←  {prev}", key=f"prev_{idx}", width="stretch", on_click=_set_page, args=(prev,))
        with c2:
            label = "Kembali ke awal" if idx == len(NAV_PAGES) - 1 else "Selanjutnya"
            md(f'<div class="fg-next-k">{label}</div><div class="fg-next-d">{_esc(NAV_DESC[nxt])}</div>')
            st.button(f"{nxt}  →", key=f"next_{idx}", type="primary", width="stretch", on_click=_set_page, args=(nxt,))


# ==============================================================================
# SIDEBAR — HANYA NAVIGASI & JUMLAH OBSERVASI AKTIF (ZERO DOUBLE RERUN)
# ==============================================================================
with st.sidebar:
    md("""
    <div class="fg-brand">
      <div class="fg-brand-mark">FG</div>
      <div><div class="fg-brand-name">FireGuard-KB</div><div class="fg-brand-sub">Pantau Karhutla · Kaltim 2025</div></div>
    </div>
    <div class="fg-side-k">Pilih Halaman</div>
    """)
    for i, p_name in enumerate(NAV_PAGES, start=1):
        is_active = st.session_state["nav_page"] == p_name
        st.button(
            f"0{i}   {p_name}",
            key=f"side_nav_{i}",
            type="primary" if is_active else "secondary",
            width="stretch",
            on_click=_set_page,
            args=(p_name,),
        )

    n_act = len(df_filt)
    counts = df_filt["recommendation_code"].value_counts()
    n_p01_side = int(counts.get("P01", 0))
    n_ver_side = int(sum(counts.get(c, 0) for c in VERIFY_CODES))
    segs = "".join(
        f'<span style="flex:{int(counts.get(c, 0))} 1 0;background:{REC_META[c]["color"]};animation-delay:{i * 0.08:.2f}s"></span>'
        for i, c in enumerate(REC_ORDER) if counts.get(c, 0) > 0
    )
    pct = n_act / len(df_all) * 100 if len(df_all) else 0
    md(f"""
    <div class="fg-side-count">
      <div class="fg-side-k" style="margin-left:0;"><span class="fg-side-dot"></span>Data yang Tampil</div>
      <div class="fg-side-n">{nf(n_act)}<span>titik / {nf(len(df_all))}</span></div>
      <div class="fg-side-bar">{segs}</div>
      <div class="fg-side-s">{pf(pct)}% data · {df_filt['kabupaten_kota'].nunique()} wilayah · {df_filt['acq_date'].nunique()} hari</div>
      <div class="fg-side-pills">
        <span class="fg-side-pill"><b>{nf(n_p01_side)} titik</b> P01 kering</span>
        <span class="fg-side-pill">{nf(n_ver_side)} titik cek lapangan</span>
      </div>
    </div>
    """)


    st.markdown("<div style='height:0.55rem'></div>", unsafe_allow_html=True)
    if st.button("▶  Ulangi Panduan Halaman", key="replay_tour_btn", width="stretch"):
        st.session_state["replay_tour_page"] = st.session_state["nav_page"]


# ==============================================================================
# VISUAL: ATLAS TITIK (DIGAMBAR LANGSUNG DARI DATA & DI-CACHE BY FILTER KEY)
# ==============================================================================
@st.cache_data(show_spinner=False, max_entries=64)
def dot_atlas_svg(filter_key: tuple) -> str:
    df = apply_filters_cached(filter_key)
    W = 440.0
    H = W * (LAT_MAX - LAT_MIN) / (LON_MAX - LON_MIN)

    def px(lon):
        return (lon - LON_MIN) / (LON_MAX - LON_MIN) * W

    def py(lat):
        return (LAT_MAX - lat) / (LAT_MAX - LAT_MIN) * H

    parts = [f'<svg viewBox="0 0 {W:.0f} {H:.0f}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Sebaran hotspot Kalimantan Timur">']
    for lon in range(math.ceil(LON_MIN), math.floor(LON_MAX) + 1):
        x = px(lon)
        parts.append(f'<line x1="{x:.1f}" y1="0" x2="{x:.1f}" y2="{H:.1f}"/><text x="{x + 3:.1f}" y="{H - 3:.1f}">{lon}°BT</text>')
    for lat in range(math.ceil(LAT_MIN), math.floor(LAT_MAX) + 1):
        y = py(lat)
        suffix = "LU" if lat > 0 else ("LS" if lat < 0 else "")
        parts.append(f'<line x1="0" y1="{y:.1f}" x2="{W:.1f}" y2="{y:.1f}"/><text x="3" y="{y - 3:.1f}">{abs(lat)}°{suffix}</text>')

    if not df.empty:
        cell = 0.1
        g = (
            df.assign(gx=(df["longitude"] // cell), gy=(df["latitude"] // cell))
            .groupby(["gx", "gy"])
            .agg(n=("row_id", "size"), lon=("longitude", "mean"), lat=("latitude", "mean"),
                 m=("month", "mean"), rk=("prio_rank", "min"))
            .reset_index()
            .sort_values("n")
        )
        for r in g.itertuples(index=False):
            code = REC_ORDER[int(r.rk)] if int(r.rk) < len(REC_ORDER) else "P05"
            rad = min(1.3 + math.sqrt(r.n) * 0.85, 7.5)
            delay = (float(r.m) - 1) * 0.1
            parts.append(
                f'<circle class="d" cx="{px(r.lon):.1f}" cy="{py(r.lat):.1f}" r="{rad:.1f}" '
                f'fill="{REC_META[code]["color"]}" fill-opacity="0.82" style="animation-delay:{delay:.2f}s"/>'
            )
        hot = g[g["rk"] == 0].nlargest(5, "n")
        for i, r in enumerate(hot.itertuples(index=False)):
            rad = min(1.3 + math.sqrt(r.n) * 0.85, 7.5)
            parts.append(
                f'<circle class="ring" cx="{px(r.lon):.1f}" cy="{py(r.lat):.1f}" r="{rad:.1f}" '
                f'stroke="{REC_META["P01"]["color"]}" style="animation-delay:{1.4 + i * 0.5:.2f}s"/>'
            )
    parts.append("</svg>")
    return "".join(parts)


# ==============================================================================
# HALAMAN 1 — RINGKASAN
# ==============================================================================
def render_ringkasan():
    n = len(df_filt)
    counts = df_filt["recommendation_code"].value_counts()
    n_verify = int(sum(counts.get(c, 0) for c in VERIFY_CODES))
    n_p01 = int(counts.get("P01", 0))
    n_kab = df_filt["kabupaten_kota"].nunique()

    if n:
        period = f"{_fmt_date(df_filt['acq_date_dt'].min())} – {_fmt_date(df_filt['acq_date_dt'].max())}"
    else:
        period = "Tidak ada data"
    kicker = f"Kalimantan Timur · {period}" + (" · tersaring" if is_filtered() else "")

    lead = (
        f"Titik panas (<em>hotspot</em>) dari satelit adalah indikasi awal potensi kebakaran, bukan kepastian api. "
        f"Dari <b>{nf(n)} titik panas</b> di {n_kab} kabupaten/kota, FireGuard-KB membantu memilah mana yang perlu "
        f"<b>dicek langsung ke lapangan ({nf(n_verify)} titik)</b>, termasuk <b>{nf(n_p01)} titik paling mendesak</b> karena muncul di hari tanpa hujan."
        if n else "Tidak ada data yang cocok dengan filter saat ini. Klik tombol Reset filter untuk menampilkan semua data kembali."
    )
    atlas = f"""
    <div class="fg-atlas">{dot_atlas_svg(FILTER_KEY)}
      <div class="fg-atlas-cap"><span>Tiap bulatan = klaster wilayah · makin besar makin banyak titik panas</span><span>warna = prioritas tertinggi</span></div>
    </div>
    """
    page_header(kicker, "Pemantauan Titik Panas <em>Kalimantan Timur</em> 2025", lead, atlas)
    page_guide([
        ("Apa isi halaman ini?", "Ringkasan seluruh 5.231 data titik panas tahun 2025: pembagian prioritas (P01–P04), tren per bulan, wilayah terbanyak, dan kondisi hujan."),
        ("Apa yang bisa dilakukan?", "Gunakan kotak <b>Saring observasi</b> di bawah untuk memilih tanggal, kabupaten/kota, kode rekomendasi, tingkat keyakinan satelit, atau jenis sumber panas."),
        ("Apa yang akan terjadi?", "Semua angka, peta ringkas, grafik, dan kotak <b>Data yang Tampil</b> di sidebar kiri akan langsung berubah mengikuti pilihanmu."),
    ])
    render_filter_bar()

    if n == 0:
        st.info("Belum ada data untuk ditampilkan dengan kombinasi filter ini.")
        chapter_footer("Ringkasan")
        return

    # Pita proporsi
    present = [c for c in REC_ORDER if counts.get(c, 0) > 0]
    segs = "".join(
        f'<span title="{c}: {nf(counts[c])}" style="flex:{int(counts[c])} 1 0;background:{REC_META[c]["color"]};animation-delay:{0.3 + i * 0.12:.2f}s"></span>'
        for i, c in enumerate(present)
    )
    figs = "".join(
        f'<div class="fg-fig" style="animation-delay:{0.35 + i * 0.08:.2f}s">'
        f'<div class="fg-fig-n" style="color:{REC_META[c]["color"]}">{nf(counts.get(c, 0))}<small>titik</small></div>'
        f'<div class="fg-fig-l"><b>{c}</b>{_esc(REC_META[c]["short"])}</div>'
        f'<div class="fg-fig-p">{pf(counts.get(c, 0) / n * 100)}% dari total</div></div>'
        for i, c in enumerate(["P01", "P02", "P02b", "P03", "P04"])
    )
    md(f'<div class="fg-ribbon"><div class="fg-ribbon-bar">{segs}</div><div class="fg-figs">{figs}</div></div>')

    # ---------- Bab 01: Waktu ----------
    monthly_tot = df_filt.groupby("month").size()
    peak_m = int(monthly_tot.idxmax())
    peak_n = int(monthly_tot.max())
    ratio = peak_n / monthly_tot.mean() if monthly_tot.mean() else 0
    quiet_m = int(monthly_tot.idxmin())
    chapter(
        "01", "Ritme waktu", "Kapan titik panas paling ramai?",
        f"Puncaknya jatuh pada <b>{BULAN[peak_m - 1]}</b> dengan <b>{nf(peak_n)} titik</b>, sekitar {pf(ratio)}× rata-rata bulanan. "
        f"Bulan paling sepi adalah {BULAN[quiet_m - 1]}. Grafik pertama menunjukkan komposisi rekomendasi tiap bulan, "
        f"kalender di bawahnya memperlihatkan setiap hari pengamatan."
    )

    months = pd.date_range(f"{YEAR}-01-01", periods=12, freq="MS")
    codes = ["P01", "P02", "P02b", "P03", "P04"]
    pv = (
        df_filt.groupby(["bulan_dt", "recommendation_code"]).size().unstack(fill_value=0)
        .reindex(index=months, columns=codes, fill_value=0)
    )
    pv.index.name = "bulan"
    long = pv.reset_index().melt(id_vars="bulan", var_name="kode", value_name="jumlah")
    long["urut"] = long["kode"].map({c: i for i, c in enumerate(codes)})
    month_expr = "[" + ",".join(f"'{b}'" for b in BULAN_S) + "][month(datum.value)]"

    area = (
        alt.Chart(long)
        .mark_area(interpolate="monotone", opacity=0.9, line={"color": "#FBFAF6", "strokeWidth": 0.8})
        .encode(
            x=alt.X("bulan:T", title=None, axis=alt.Axis(labelExpr=month_expr, tickCount="month", grid=False)),
            y=alt.Y("jumlah:Q", title="Titik per bulan", stack="zero"),
            color=alt.Color("kode:N", title=None, scale=alt.Scale(domain=codes, range=[REC_META[c]["color"] for c in codes])),
            order=alt.Order("urut:Q", sort="ascending"),
            tooltip=[alt.Tooltip("bulan:T", title="Bulan", format="%m/%Y"), alt.Tooltip("kode:N", title="Kode"),
                     alt.Tooltip("jumlah:Q", title="Jumlah", format=",")],
        )
        .properties(height=280)
    )
    st.altair_chart(altair_theme(area), width="stretch")

    days = pd.DataFrame({"tanggal": pd.date_range(f"{YEAR}-01-01", f"{YEAR}-12-31", freq="D")})
    daily = df_filt.groupby(df_filt["acq_date_dt"].dt.normalize()).size()
    days["n"] = days["tanggal"].map(daily).fillna(0).astype(int)
    first_wd = pd.Timestamp(f"{YEAR}-01-01").day_of_week
    days["minggu"] = (days["tanggal"].dt.day_of_year - 1 + first_wd) // 7
    days["hari"] = days["tanggal"].dt.day_of_week.map(lambda d: HARI[d])
    days["label"] = days["tanggal"].dt.strftime("%d/%m/%Y")
    week_of_month = {int(days.loc[days["tanggal"].dt.month == m, "minggu"].iloc[0]): BULAN_S[m - 1] for m in range(1, 13)}
    week_expr = " : ".join(f"datum.value == {w} ? '{lbl}'" for w, lbl in week_of_month.items()) + " : ''"
    cal = (
        alt.Chart(days)
        .mark_rect(cornerRadius=2, stroke="#F5F2EA", strokeWidth=1.5)
        .encode(
            x=alt.X("minggu:O", title=None, axis=alt.Axis(labelExpr=week_expr, labelAngle=0, labelOverlap=False)),
            y=alt.Y("hari:O", title=None, sort=HARI),
            color=alt.Color("n:Q", legend=None, scale=alt.Scale(type="sqrt", domain=[0, max(1, int(days["n"].max()))],
                                                               range=["#ECE6D9", "#F5C48E", "#E2792A", "#B2390C", "#6B220A"])),
            tooltip=[alt.Tooltip("label:N", title="Tanggal"), alt.Tooltip("n:Q", title="Titik panas")],
        )
        .properties(height=165)
    )
    st.altair_chart(altair_theme(cal), width="stretch")
    md('<div class="fg-note">Kalender harian: makin gelap kotaknya, makin banyak titik panas pada hari itu. Kotak pucat berarti tidak ada deteksi.</div>')

    # ---------- Bab 02: Wilayah ----------
    kab_tot = df_filt["kabupaten_kota"].value_counts()
    top_kab = kab_tot.index[0]
    top_n = int(kab_tot.iloc[0])
    top_verify = int(df_filt[(df_filt["kabupaten_kota"] == top_kab) & df_filt["recommendation_code"].isin(VERIFY_CODES)].shape[0])
    chapter(
        "02", "Wilayah & otoritas", "Di mana beban verifikasi menumpuk?",
        f"<b>{_esc(top_kab)}</b> mencatat <b>{nf(top_n)} titik</b> ({pf(top_n / n * 100)}% dari total), "
        f"{nf(top_verify)} di antaranya masuk kategori verifikasi lapangan. Setiap wilayah terhubung di ontologi ke BPBD yang berwenang."
    )
    groups = [
        ("P01 (kering)", ["P01"]),
        ("P02/P02b (cek lapangan)", ["P02", "P02b"]),
        ("P03 (konfirmasi)", ["P03"]),
        ("P04 (non-vegetasi)", ["P04"]),
    ]
    gcolors = {
        "P01 (kering)": REC_META["P01"]["color"],
        "P02/P02b (cek lapangan)": REC_META["P02"]["color"],
        "P03 (konfirmasi)": REC_META["P03"]["color"],
        "P04 (non-vegetasi)": "#B7BEC8",
    }
    md('<div class="fg-keys">' + "".join(f'<span><i style="background:{gcolors[g]}"></i>{g}</span>' for g, _ in groups) + "</div>")
    max_tot = int(kab_tot.max())
    rows = []
    for i, (kab, tot) in enumerate(kab_tot.items()):
        sub = df_filt[df_filt["kabupaten_kota"] == kab]["recommendation_code"].value_counts()
        seg = "".join(
            f'<span style="flex:{int(sum(sub.get(c, 0) for c in cs))} 1 0;background:{gcolors[g]}"></span>'
            for g, cs in groups if sum(sub.get(c, 0) for c in cs) > 0
        )
        rows.append(
            f'<div class="fg-rank-row" style="animation-delay:{i * 0.06:.2f}s">'
            f'<div class="fg-rank-name">{_esc(kab)}<span>{_esc(bpbd_label(kab))}</span></div>'
            f'<div class="fg-rank-track"><div class="fg-rank-fill" style="width:{tot / max_tot * 100:.1f}%;animation-delay:{0.2 + i * 0.06:.2f}s">{seg}</div></div>'
            f'<div class="fg-rank-num">{nf(tot)} <span style="font-weight:500;font-size:.74rem;color:#7D877F;">titik</span></div></div>'
        )
    md(f'<div class="fg-rank">{"".join(rows)}</div>')

    # ---------- Bab 03: Cuaca & keyakinan ----------
    nominal_share = (df_filt["confidence"].astype(str).str.lower() == "n").mean() * 100
    avail = int(df_filt["weather_available"].sum())
    avail_share = avail / n * 100
    chapter(
        "03", "Kondisi hujan & keyakinan satelit", "Seberapa yakin satelitnya, dan bagaimana kondisi hujannya?",
        f"Sebanyak <b>{pf(nominal_share)}%</b> deteksi satelit bertingkat <code>nominal</code> (keyakinan standar). "
        f"Data curah hujan tersedia untuk <b>{pf(avail_share)}%</b> data; sisanya yang kosong ditandai aturan <code>E03</code> "
        f"agar tetap aman diproses tanpa keliru dianggap 0 mm (kering)."
    )
    c1, c2 = st.columns([1.45, 1], gap="large")
    with c1:
        rain_map = {
            "Teridentifikasi sebagai hari tanpa hujan (< 1 mm/hari)": "< 1 mm (kering)",
            "Terdapat curah hujan pada hari pengamatan (>= 1 mm/hari)": ">= 1 mm (hujan)",
            "Informasi curah hujan tidak tersedia": "Data kosong (NaN)",
        }
        cg = (
            df_filt.assign(hujan=df_filt["rain_status"].map(rain_map).fillna("Lainnya"))
            .groupby(["conf_label", "hujan"]).size().reset_index(name="jumlah")
        )
        conf_chart = (
            alt.Chart(cg)
            .mark_bar(cornerRadiusEnd=4, height=26)
            .encode(
                y=alt.Y("conf_label:N", title=None, sort=["Tinggi (h)", "Nominal (n)", "Rendah (l)"],
                        axis=alt.Axis(labelOverlap=False, labelLimit=140)),
                x=alt.X("jumlah:Q", title="Jumlah titik panas", stack="zero"),
                color=alt.Color("hujan:N", title="Kondisi hujan", legend=alt.Legend(labelLimit=180),
                                scale=alt.Scale(domain=["< 1 mm (kering)", ">= 1 mm (hujan)", "Data kosong (NaN)"], range=["#C2410C", "#E9A23B", "#0F766E"])),
                tooltip=[alt.Tooltip("conf_label:N", title="Keyakinan"), alt.Tooltip("hujan:N", title="Hujan"),
                         alt.Tooltip("jumlah:Q", title="Jumlah titik", format=",")],
            )
            .properties(height=230)
        )
        st.altair_chart(altair_theme(conf_chart), width="stretch")
    with c2:
        dry = int((df_filt["rain_mm"] < 1).sum())
        wet = int((df_filt["rain_mm"] >= 1).sum())
        miss = n - avail
        md(f"""
        <div class="fg-weather-n">{pf(avail_share)}%</div>
        <div style="font-size:.84rem;color:#4A564D;margin-top:.3rem;">titik panas memiliki data hujan harian ({nf(avail)} dari {nf(n)} titik)</div>
        <div class="fg-weather-split">
          <span style="flex:{dry} 1 0;background:#C2410C;animation-delay:.1s"></span>
          <span style="flex:{wet} 1 0;background:#E9A23B;animation-delay:.25s"></span>
          <span style="flex:{miss} 1 0;background:#0F766E;animation-delay:.4s"></span>
        </div>
        <div class="fg-weather-row"><span>Hari tanpa hujan (&lt; 1 mm · E01)</span><b>{nf(dry)} titik</b></div>
        <div class="fg-weather-row"><span>Ada hujan (&ge; 1 mm · E02)</span><b>{nf(wet)} titik</b></div>
        <div class="fg-weather-row"><span>Data hujan kosong (E03)</span><b>{nf(miss)} titik</b></div>
        <div class="fg-aside-note">Karena mayoritas deteksi satelit berstatus <code>nominal</code>, porsi rekomendasi cek lapangan mencapai
        <b>{pf(n_verify / n * 100)}%</b>. Sesuai laporan, FireGuard-KB hanya membantu menentukan urutan pengecekan — <b>bukan</b> menetapkan status resmi Siaga/Darurat
        (Permen LHK No. P.9/2018) dan tidak menggantikan pengecekan langsung oleh petugas.</div>
        """)

    chapter_footer("Ringkasan")
    render_interactive_tour(
        "Ringkasan",
        [
            {"selector": "section[data-testid='stSidebar']", "title": "Navigasi & Ringkasan Data", "body": "Gunakan 4 menu di sidebar kiri untuk berpindah halaman. Kartu di bawahnya selalu menunjukkan jumlah titik panas yang sedang aktif."},
            {"selector": ".st-key-filterbar", "title": "Filter Data Utama", "body": "Pilih tanggal, kabupaten/kota, kode prioritas, atau kondisi lainnya lalu klik 'Terapkan Filter'. Semua grafik dan peta langsung menyesuaikan sekaligus."},
            {"selector": ".fg-ribbon", "title": "Pembagian Prioritas (P01–P04)", "body": "Pita warna dan 5 angka ini merangkum berapa titik yang mendesak dicek (P01 kering), cek lapangan biasa (P02/P02b), perlu konfirmasi (P03), atau tersaring non-vegetasi (P04)."},
            {"selector": ".fg-rank", "title": "Beban Wilayah & Otoritas BPBD", "body": "Di bawah ini terlihat 10 kabupaten/kota Kalimantan Timur beserta instansi BPBD yang berwenang. Lanjut ke halaman 02 untuk melihat lokasinya di peta."},
        ],
        force_restart=(st.session_state.pop("replay_tour_page", None) == "Ringkasan"),
    )


# ==============================================================================
# HALAMAN 2 — PETA PEMANTAUAN
# ==============================================================================
def render_peta():
    counts = df_filt["recommendation_code"].value_counts()
    aside = aside_figs([
        (f"{nf(counts.get('P01', 0))}<small>titik</small>", "<b>P01</b> — paling mendesak (hari tanpa hujan)"),
        (f"{nf(df_filt['kabupaten_kota'].nunique())}<small>wilayah</small>", "kabupaten/kota dengan BPBD masing-masing"),
        (f"{nf(df_filt['acq_date'].nunique())}<small>hari</small>", "tanggal pengamatan dalam saringan ini"),
    ])
    page_header(
        "Peta lokasi & detail observasi",
        "Lihat lokasi titik panas, <em>klik untuk detailnya</em>.",
        "Titik berwarna merah-oranye (P01) adalah titik paling mendesak karena berada di hari tanpa hujan. "
        "Klik titik mana saja di peta atau pilih baris pada tabel di bawah untuk melihat detailnya di panel kanan.",
        aside,
    )
    page_guide([
        ("Apa isi halaman ini?", "Peta interaktif seluruh titik panas Kalimantan Timur beserta panel detail informasi lengkap untuk 1 titik yang kamu pilih."),
        ("Apa yang bisa dilakukan?", "Ganti jenis peta, klik salah satu titik di peta, atau cari wilayah/tanggal di tabel bawah lalu klik barisnya."),
        ("Apa yang akan terjadi?", "Panel kanan langsung menampilkan detail &amp; aturan titik tersebut. Klik <b>Buka Analisis &amp; Graf RDF Titik Ini →</b> untuk melihat alasan lengkapnya di halaman 03."),
    ])
    render_filter_bar()

    if len(df_filt) == 0:
        st.info("Tidak ada titik untuk saringan ini.")
        chapter_footer("Peta Pemantauan")
        return

    ctrl1, ctrl2, ctrl3 = st.columns([1.1, 1, 1.3], vertical_alignment="bottom")
    with ctrl1:
        basemap = st.selectbox("Peta dasar", ["OpenStreetMap", "Topografi (Esri)", "Satelit (Esri)"], index=0)
    with ctrl2:
        use_cluster = st.toggle("Gabungkan titik berdekatan", value=True)
    with ctrl3:
        if len(df_filt) > 100:
            max_pts = st.slider(
                "Batas titik di peta", min_value=100, max_value=min(1500, len(df_filt)),
                value=min(300, len(df_filt)), step=100,
                help="Agar peta selalu ringan dan cepat, titik P01 (paling mendesak) selalu ditampilkan lebih dulu.",
            )
        else:
            max_pts = len(df_filt)
            md(f'<div class="fg-note">Semua {nf(max_pts)} titik tersaring ditampilkan.</div>')

    df_map = df_filt.sort_values(["prio_rank", "acq_date_dt"], ascending=[True, False]).head(max_pts)

    map_col, detail_col = st.columns([1.6, 1], gap="large")
    with map_col:
        tiles = {
            "OpenStreetMap": ("https://tile.openstreetmap.org/{z}/{x}/{y}.png", "© OpenStreetMap contributors"),
            "Topografi (Esri)": ("https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}", "Tiles © Esri"),
            "Satelit (Esri)": ("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", "Tiles © Esri"),
        }
        url, attr = tiles[basemap]
        m = folium.Map(location=[float(df_map["latitude"].mean()), float(df_map["longitude"].mean())],
                       zoom_start=7, tiles=None, control_scale=True)
        folium.TileLayer(tiles=url, attr=attr, name=basemap).add_to(m)
        layer = MarkerCluster(name="Hotspot").add_to(m) if use_cluster else m
        for row in df_map.itertuples(index=False):
            code = row.recommendation_code
            color = REC_META.get(code, REC_META["P05"])["color"]
            rid_int = int(row.row_id)
            folium.CircleMarker(
                location=[float(row.latitude), float(row.longitude)],
                radius=6.5 if code == "P01" else 4.5, color="#FFFFFF", weight=1, fill=True,
                fill_color=color, fill_opacity=0.9,
                tooltip=f"#{rid_int} | {row.kabupaten_kota} | {code} | {row.acq_date}",
            ).add_to(layer)
        state = st_folium(
            m, height=520, use_container_width=True,
            returned_objects=["last_object_clicked_tooltip"],
            key=f"fg_map_{basemap}_{use_cluster}_{len(df_map)}",
        )
        md('<div class="fg-keys" style="margin-top:.6rem;">' + "".join(
            f'<span><i style="background:{REC_META[c]["color"]}"></i><b>{c}</b>&nbsp;{_esc(REC_META[c]["short"])}</span>'
            for c in ["P01", "P02", "P02b", "P03", "P04"]
        ) + "</div>")
        tip = (state or {}).get("last_object_clicked_tooltip")
        if tip and str(tip).startswith("#"):
            try:
                rid = int(str(tip).split("|")[0].replace("#", "").strip())
                if rid in set(df_all["row_id"]):
                    st.session_state["selected_map_row"] = rid
            except ValueError:
                pass

    with detail_col:
        sel = st.session_state.get("selected_map_row")
        if sel is not None and sel in set(df_filt["row_id"]):
            obs = df_filt.loc[df_filt["row_id"] == sel].iloc[0]
        else:
            obs = df_map.iloc[0]
        sel = int(obs["row_id"])
        code = obs["recommendation_code"]
        rain = f"{obs['rain_mm']:.1f} mm/hari" if pd.notna(obs["rain_mm"]) else "Kosong (NaN)"
        temp = f"{obs['temp_c']:.1f} °C" if pd.notna(obs["temp_c"]) else "Kosong"
        frp = f"{obs['frp']:.2f} MW" if pd.notna(obs["frp"]) else "-"
        chips = "".join(rule_chip(r) for r in str(obs["fired_rules"]).split(","))
        md(f"""
        <div class="fg-card" style="border-top:3px solid {REC_META.get(code, REC_META['P05'])['color']};">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:.5rem;flex-wrap:wrap;">
            <span style="font-family:'JetBrains Mono',monospace;font-size:.76rem;color:#7D877F;">Titik Panas #{sel}</span>{rec_badge(code)}
          </div>
          <div style="font-family:'Fraunces',Georgia,serif;font-size:1.6rem;font-weight:600;color:#1A221C;margin:.6rem 0 .1rem;letter-spacing:-.01em;">{_esc(obs['kabupaten_kota'])}</div>
          <div style="font-size:.82rem;color:#4A564D;margin-bottom:1rem;">{_esc(bpbd_label(obs['kabupaten_kota']))} · {_fmt_date(obs['acq_date_dt'])} · {_fmt_time(obs['acq_time'])}</div>
          <div class="fg-kv">
            <div><div class="fg-kv-l">Koordinat (Lat, Lon)</div><div class="fg-kv-v">{obs['latitude']:.4f}, {obs['longitude']:.4f}</div></div>
            <div><div class="fg-kv-l">Keyakinan (Confidence)</div><div class="fg-kv-v">{CONF_LABELS.get(str(obs['confidence']).lower(), obs['confidence'])}</div></div>
            <div><div class="fg-kv-l">Jenis Sumber Panas</div><div class="fg-kv-v">{TYPE_LABELS.get(int(obs['type']), obs['type'])}</div></div>
            <div><div class="fg-kv-l">Daya Radiasi (FRP)</div><div class="fg-kv-v">{frp}</div></div>
            <div><div class="fg-kv-l">Curah Hujan Harian</div><div class="fg-kv-v">{rain}</div></div>
            <div><div class="fg-kv-l">Suhu Udara</div><div class="fg-kv-v">{temp}</div></div>
          </div>
          <div class="fg-sub-k">Rekomendasi Tindak Lanjut</div>
          <div style="font-size:.92rem;font-weight:600;color:#1A221C;line-height:1.5;">{_esc(obs['recommendation'])}</div>
          <div class="fg-sub-k">Aturan yang Dipakai Sistem</div><div>{chips}</div>
        </div>
        """)
        record = {
            "latitude": float(obs["latitude"]), "longitude": float(obs["longitude"]),
            "acq_date": str(obs["acq_date"])[:10], "acq_time": int(float(obs["acq_time"])),
            "type": int(obs["type"]), "confidence": str(obs["confidence"]).lower(),
            "rain_mm": None if pd.isna(obs["rain_mm"]) else float(obs["rain_mm"]),
            "frp": None if pd.isna(obs["frp"]) else float(obs["frp"]),
            "temp_c": None if pd.isna(obs["temp_c"]) else float(obs["temp_c"]),
            "kabupaten_kota": str(obs["kabupaten_kota"]), "provinsi": str(obs["provinsi"]), "pulau": str(obs["pulau"]),
        }
        st.button(
            "Buka Analisis & Graf RDF Titik Ini  →",
            type="primary",
            width="stretch",
            on_click=_set_page,
            args=("Prioritas & Penalaran", record, f"row_{sel}"),
        )
        md(f'<div class="fg-note" style="margin-top:.55rem;">Menekan tombol di atas langsung membawa observasi #{sel} ke halaman <b>03 Prioritas &amp; Penalaran</b> untuk melihat jejak aturan 3 lapis, otoritas BPBD, dan graf RDF.</div>')
        md(f'<div class="fg-note" style="margin-top:.35rem;">Peta memuat {nf(len(df_map))} dari {nf(len(df_filt))} titik tersaring; P01 didahulukan.</div>')

    chapter("", "Tabel observasi", "Cari, pilih, lalu periksa", "Pilih satu baris untuk menampilkannya di panel detail. Kata kunci bisa berupa wilayah, tanggal, atau kode aturan.")
    t1, t2 = st.columns([2.2, 1], vertical_alignment="bottom")
    with t1:
        q = st.text_input("Cari", placeholder="mis. Berau, 2025-09, P01, E03", label_visibility="collapsed")
    with t2:
        limit = st.selectbox("Baris", [50, 150, 500, 1000], index=0, label_visibility="collapsed",
                             format_func=lambda v: f"Tampilkan {v} baris")
    df_tbl = df_filt
    if q.strip():
        s = q.strip().lower()
        df_tbl = df_tbl[
            df_tbl["kabupaten_kota"].astype(str).str.lower().str.contains(s, regex=False, na=False)
            | df_tbl["acq_date"].astype(str).str.contains(s, regex=False, na=False)
            | df_tbl["recommendation_code"].astype(str).str.lower().str.contains(s, regex=False, na=False)
            | df_tbl["fired_rules"].astype(str).str.lower().str.contains(s, regex=False, na=False)
        ]
    cols = ["row_id", "acq_date", "acq_time", "kabupaten_kota", "latitude", "longitude", "confidence", "type",
            "rain_mm", "frp", "temp_c", "recommendation_code", "fired_rules"]
    view = df_tbl[cols].head(limit)
    evt = st.dataframe(
        view, width="stretch", height=330, hide_index=True, on_select="rerun", selection_mode="single-row",
        column_config={
            "row_id": st.column_config.NumberColumn("No. Titik", width="small"), "acq_date": "Tanggal",
            "acq_time": st.column_config.NumberColumn("Jam (UTC)", format="%04d"), "kabupaten_kota": "Kabupaten/Kota",
            "latitude": st.column_config.NumberColumn("Lintang", format="%.4f"),
            "longitude": st.column_config.NumberColumn("Bujur", format="%.4f"),
            "confidence": "Keyakinan", "type": "Jenis",
            "rain_mm": st.column_config.NumberColumn("Hujan (mm/hari)", format="%.1f"),
            "frp": st.column_config.NumberColumn("FRP (MW)", format="%.2f"),
            "temp_c": st.column_config.NumberColumn("Suhu (°C)", format="%.1f"),
            "recommendation_code": "Kode Prioritas", "fired_rules": "Aturan Aktif",
        },
    )
    picked = (evt.selection or {}).get("rows", []) if evt else []
    if picked and picked[0] < len(view):
        pid = int(view.iloc[picked[0]]["row_id"])
        if pid != st.session_state.get("selected_map_row"):
            st.session_state["selected_map_row"] = pid
            st.rerun()
    st.download_button(
        "Unduh hasil inferensi tersaring (.csv)",
        data=df_tbl.drop(columns=["acq_date_dt", "bulan_dt", "weather_available", "prio_rank", "month", "conf_label"], errors="ignore")
        .to_csv(index=False).encode("utf-8"),
        file_name="fireguard_kb_hasil_tersaring.csv", mime="text/csv",
    )
    chapter_footer("Peta Pemantauan")
    render_interactive_tour(
        "Peta_Pemantauan",
        [
            {"selector": ".st-key-filterbar", "title": "Saring Titik di Peta", "body": "Pilih wilayah atau kode prioritas tertentu lalu klik 'Terapkan Filter' agar peta hanya fokus pada area yang ingin kamu periksa."},
            {"selector": "iframe[title='streamlit_folium.st_folium']", "title": "Peta Lokasi Interaktif", "body": "Klik bulatan angka untuk memperbesar area, lalu klik titik berwarna untuk melihat detailnya. Titik merah-oranye (P01) adalah prioritas tertinggi."},
            {"selector": ".fg-card", "title": "Panel Detail Titik Panas", "body": "Setiap titik yang kamu klik muncul detail lengkapnya di sini. Tekan 'Buka Analisis & Graf RDF Titik Ini →' untuk menelusuri alasan keputusannya di halaman 03."},
            {"selector": "[data-testid='stDataFrame']", "title": "Tabel Pencarian & Unduh CSV", "body": "Kamu juga bisa mencari wilayah/tanggal di tabel ini, klik 1 baris untuk melihat detailnya, atau mengunduh hasil filter dalam format CSV."},
        ],
        force_restart=(st.session_state.pop("replay_tour_page", None) == "Peta Pemantauan"),
    )


# ==============================================================================
# HALAMAN 3 — PRIORITAS & PENALARAN
# ==============================================================================
@st.cache_data(show_spinner=False, max_entries=128)
def build_ego_graph_html(nodes_tuple: tuple, edges_tuple: tuple, rec_code: str) -> str:
    net = Network(height="418px", width="100%", bgcolor="#F5F2EA", font_color="#1A221C", directed=True, cdn_resources="remote")
    net.set_options("""
    {
      "nodes": {"font": {"face": "Plus Jakarta Sans", "size": 12}, "borderWidth": 0,
                "shadow": {"enabled": true, "size": 8, "x": 0, "y": 3, "color": "rgba(31,59,48,0.12)"}},
      "edges": {"font": {"face": "JetBrains Mono", "size": 9, "color": "#7D877F", "strokeWidth": 4, "strokeColor": "#F5F2EA"},
                "color": {"color": "#C9C1AF", "highlight": "#1F3B30", "hover": "#1F3B30"},
                "arrows": {"to": {"enabled": true, "scaleFactor": 0.55}}, "smooth": {"type": "continuous"}, "width": 1.2},
      "physics": {"barnesHut": {"gravitationalConstant": -5200, "centralGravity": 0.32, "springLength": 150,
                                "springConstant": 0.035, "damping": 0.16}, "stabilization": {"iterations": 120}},
      "interaction": {"hover": true, "zoomView": false, "dragView": true, "dragNodes": true}
    }
    """)
    rec_color = REC_META.get(rec_code, REC_META["P05"])["color"]
    for nid, label in nodes_tuple:
        if nid.startswith("Hotspot_"):
            style = dict(color="#1F3B30", shape="dot", size=26, font={"color": "#1A221C", "size": 13})
        elif nid.startswith("Rec_"):
            style = dict(color=rec_color, shape="box", font={"color": "#FFFFFF", "size": 12})
        elif nid.startswith("Rule_"):
            style = dict(color="#E6EEE9", shape="box", font={"color": "#1F3B30", "size": 11, "face": "JetBrains Mono"})
        elif nid.startswith("Reg_"):
            style = dict(color="#E9A23B", shape="diamond", size=18, font={"color": "#1A221C", "size": 11})
        elif nid.startswith("Weather_"):
            style = dict(color="#0F766E", shape="dot", size=16, font={"color": "#1A221C", "size": 11})
        elif nid.startswith("Conf_"):
            style = dict(color="#2563EB", shape="ellipse", font={"color": "#FFFFFF", "size": 11})
        else:
            style = dict(color="#EFEBE1", shape="box", font={"color": "#4A564D", "size": 10})
        display = label if len(label) <= 28 else label[:26] + "…"
        net.add_node(nid, label=display, title=label, **style)
    for src, tgt, lbl in edges_tuple:
        net.add_edge(src, tgt, label=lbl)

    raw_html = net.generate_html()
    zoom_controls = """
    <style>
      html, body { margin: 0; padding: 0; background: #F5F2EA; overflow: hidden; }
      .card { border: 1px solid #E3DDCF !important; border-radius: 14px !important; overflow: hidden; background: #F5F2EA !important; }
      #mynetwork { border: none !important; background: #F5F2EA !important; }
      .fg-zctl {
        position: fixed; top: 14px; right: 14px; z-index: 999;
        display: flex; flex-direction: column; gap: 6px;
      }
      .fg-zctl button {
        width: 34px; height: 34px; border-radius: 10px;
        border: 1px solid #D8D1C2; background: rgba(251,250,246,0.94);
        color: #1F3B30; font-family: 'Plus Jakarta Sans', sans-serif;
        font-size: 17px; font-weight: 700; line-height: 1; cursor: pointer;
        box-shadow: 0 4px 12px -6px rgba(31,59,48,0.35);
        transition: background 0.15s ease, transform 0.15s ease, border-color 0.15s ease;
        display: flex; align-items: center; justify-content: center;
      }
      .fg-zctl button:hover {
        background: #1F3B30; color: #FBFAF6; border-color: #1F3B30; transform: translateY(-1px);
      }
      .fg-zctl button.fg-zfit { font-size: 14px; }
    </style>
    <div class="fg-zctl" aria-label="Kontrol zoom graf">
      <button type="button" title="Perbesar" onclick="if(window.network){network.moveTo({scale: Math.min(network.getScale()*1.25, 3.0), animation:{duration:200, easingFunction:'easeInOutQuad'}});}">+</button>
      <button type="button" title="Perkecil" onclick="if(window.network){network.moveTo({scale: Math.max(network.getScale()*0.8, 0.35), animation:{duration:200, easingFunction:'easeInOutQuad'}});}">−</button>
      <button type="button" class="fg-zfit" title="Reset tampilan" onclick="if(window.network){network.fit({animation:{duration:240, easingFunction:'easeInOutQuad'}});}">⟲</button>
    </div>
    """
    return raw_html.replace("</body>", zoom_controls + "</body>")


def render_penalaran():
    flow = """
    <ol class="fg-flow">
      <li style="animation-delay:.15s"><b>1. Data titik panas</b><span>lokasi, waktu, keyakinan satelit, &amp; hujan</span></li>
      <li style="animation-delay:.25s"><b>2. Cek 20 aturan (3 tahap)</b><span>periksa data → baca fakta → tentukan prioritas</span></li>
      <li style="animation-delay:.35s"><b>3. Peta hubungan data (RDF)</b><span>menghubungkan titik panas, wilayah, &amp; aturan</span></li>
      <li style="animation-delay:.45s"><b>4. Instansi &amp; dasar hukum (SPARQL)</b><span>menentukan BPBD tujuan &amp; regulasi rujukan</span></li>
    </ol>
    """
    page_header(
        "Uji titik panas & alasan keputusan",
        "Uji satu titik panas, <em>lihat alasannya</em>.",
        "Kamu bisa memasukkan data titik panas sendiri, menempel contoh dari file demo, atau menekan tombol skenario cepat. "
        "Sistem langsung menentukan apakah titik itu perlu dicek ke lapangan, BPBD mana yang berwenang, dan dasar aturannya.",
        flow,
    )
    page_guide([
        ("Apa isi halaman ini?", "Simulasi penilaian prioritas (P01–P05) dan penjelasan lengkap bagaimana sistem mengambil keputusan (Forward Chaining + RDF/SPARQL)."),
        ("Apa yang bisa dilakukan?", "Pilih salah satu tombol contoh cepat di bawah, atau ketik/salin data bebas dari <code>data_demo_siap_salin.txt</code> ke <b>Input Manual Bebas</b>."),
        ("Apa yang akan terjadi?", "Setelah tombol diklik, panel kanan menampilkan putusan prioritas, 8 ringkasan data (Bab III), 3 tahap penalaran, daftar regulasi, dan peta hubungan graf RDF."),
    ])

    with st.container(key="presets"):
        md('<div class="fg-chapter-k" style="margin-bottom:.45rem;">Coba cepat (1 klik langsung mengisi form &amp; menampilkan hasil)</div>')
        presets = [
            ("Berau (P01 Kering)", REPORT_SAMPLE_BERAU, "berau_20250729"),
            ("Ada Hujan (P02)", TEST_CASES[1]["input"], "TC02"),
            ("Cuaca Kosong (P02b)", TEST_CASES[9]["input"], "TC10"),
            ("Industri (P04)", TEST_CASES[4]["input"], "TC05"),
            ("Data Salah (P05)", TEST_CASES[8]["input"], "TC09"),
        ]
        p = st.columns(5)
        for col, (label, rec, hid) in zip(p, presets):
            with col:
                st.button(
                    label,
                    key=f"preset_{hid}",
                    width="stretch",
                    on_click=_set_page,
                    args=("Prioritas & Penalaran", rec, hid),
                )

    st.markdown("<div style='height:1.1rem'></div>", unsafe_allow_html=True)
    rec_init = st.session_state["active_record"]
    nonce = st.session_state.get("form_sync_nonce", 0)

    col_form, col_out = st.columns([1.02, 1.43], gap="large")
    with col_form:
        with st.container(key="whatif"):
            md('<div class="fg-onto-t">Input Manual Bebas</div><div class="fg-note" style="margin:-.3rem 0 .65rem;">Semua kolom bisa diisi bebas (termasuk kosong atau angka ekstrem untuk menguji validasi V01–V04). Salin contoh nilai dari <code>data_demo_siap_salin.txt</code> jika sedang demo.</div>')
            with st.form(f"what_if_form_{nonce}", border=False):
                in_kab = st.text_input(
                    "Kabupaten / kota",
                    value=_fmt_input_str(rec_init.get("kabupaten_kota", "Berau")),
                    placeholder="Contoh: Berau, Kutai Timur, Paser",
                    help="Nama 10 kab/kota Kalimantan Timur akan otomatis dipetakan ke BPBD setempat melalui ontologi RDF.",
                )
                a, b = st.columns(2)
                in_lat = a.text_input(
                    "Latitude (-90 s.d. 90)",
                    value=_fmt_input_str(rec_init.get("latitude", "2.15")),
                    placeholder="mis. 2.15 atau 120.5",
                    help="Di luar rentang -90..90 atau bukan angka akan memicu aturan validasi V01 → P05.",
                )
                in_lon = b.text_input(
                    "Longitude (-180 s.d. 180)",
                    value=_fmt_input_str(rec_init.get("longitude", "117.15")),
                    placeholder="mis. 117.15",
                    help="Di luar rentang -180..180 atau bukan angka akan memicu aturan validasi V01 → P05.",
                )
                a, b = st.columns(2)
                in_date = a.text_input(
                    "Tanggal (YYYY-MM-DD)",
                    value=_fmt_input_str(rec_init.get("acq_date", "2025-07-29")),
                    placeholder="mis. 2025-07-29",
                    help="Format selain YYYY-MM-DD (mis. 2025-13-40) memicu validasi V02 → P05.",
                )
                in_time = b.text_input(
                    "Waktu (HHMM UTC)",
                    value=_fmt_input_str(rec_init.get("acq_time", "515")),
                    placeholder="0 s.d. 2359 (menit < 60)",
                    help="Nilai di luar 0–2359 atau menit >= 60 (mis. 2599) memicu validasi V02 → P05.",
                )
                a, b = st.columns(2)
                in_conf = a.text_input(
                    "Confidence (l / n / h)",
                    value=_fmt_input_str(rec_init.get("confidence", "n")),
                    placeholder="h, n, l, atau kosong",
                    help="l = rendah (P03), n = nominal, h = tinggi. Kosong/nilai lain memicu validasi V03 → P05.",
                )
                in_type = b.text_input(
                    "Jenis sumber / type (0–3)",
                    value=_fmt_input_str(rec_init.get("type", "0")),
                    placeholder="0, 1, 2, 3, atau kosong",
                    help="0 = vegetasi, 1 = vulkanik (P04), 2 = statis darat (P04), 3 = perairan (P04). Selain itu → V04 → P05.",
                )
                in_rain = st.text_input(
                    "Curah hujan harian rain_mm (mm) — kosongkan untuk uji E03 / P02b",
                    value=_fmt_input_str(rec_init.get("rain_mm", "0.0")),
                    placeholder="Kosongkan untuk NaN, < 1 untuk kering (E01), >= 1 untuk hujan (E02)",
                    help="Aturan BMKG: < 1 mm = hari tanpa hujan (E01 → P01), >= 1 mm = ada hujan (E02 → P02), kosong = data hujan tidak tersedia (E03 → P02b).",
                )
                a, b = st.columns(2)
                in_frp = a.text_input(
                    "FRP (MW, pendukung)",
                    value=_fmt_input_str(rec_init.get("frp", "15.4")),
                    placeholder="mis. 15.4 atau kosong",
                    help="Daya radiasi api sebagai konteks pendukung (tidak mengubah kategori aturan).",
                )
                in_temp = b.text_input(
                    "Suhu udara °C (pendukung)",
                    value=_fmt_input_str(rec_init.get("temp_c", "32.8")),
                    placeholder="mis. 32.8 atau kosong",
                    help="Suhu udara harian sebagai konteks pendukung (tidak mengubah kategori aturan).",
                )
                submitted = st.form_submit_button("Cek Prioritas & Lihat Alasannya", width="stretch")

            if submitted:
                clean_rec, notes = sanitize_manual_record({
                    "kabupaten_kota": in_kab, "latitude": in_lat, "longitude": in_lon,
                    "acq_date": in_date, "acq_time": in_time, "confidence": in_conf,
                    "type": in_type, "rain_mm": in_rain, "frp": in_frp, "temp_c": in_temp,
                })
                st.session_state["active_record"] = clean_rec
                st.session_state["active_hotspot_id"] = _safe_id(f"manual_{clean_rec['kabupaten_kota'] or 'input'}_{clean_rec['acq_date'] or 'test'}")
                st.session_state["manual_notes"] = notes

    active_rec, active_notes = sanitize_manual_record(st.session_state["active_record"])
    all_notes = list(dict.fromkeys((st.session_state.get("manual_notes") or []) + active_notes))
    active_id = _safe_id(st.session_state["active_hotspot_id"])
    detail = cached_explain_hotspot(_freeze_record(active_rec), active_id)
    inf, sp, ego = detail["inference"], detail["sparql_explanation"], detail["ego_graph"]
    rec_code = inf["recommendation_code"]
    meta = REC_META.get(rec_code, REC_META["P05"])

    with col_out:
        if all_notes:
            for nt in all_notes:
                st.info(nt)
        md(f"""
        <div class="fg-verdict" style="--rec:{meta['color']};--recbg:{meta['bg']};">
          <div class="fg-verdict-k">Hasil Rekomendasi Sistem · ID <code>fg:Hotspot_{_esc(active_id)}</code></div>
          <div class="fg-verdict-t">{_esc(sp['recommendation'])}</div>
          <div class="fg-verdict-m">{rec_badge(rec_code)}<span>Wilayah: <b>{_esc(sp['regency'])}</b></span><span>Instansi berwenang: <b>{_esc(sp['authority'])}</b></span></div>
        </div>
        """)

        # Ringkasan 8 Keluaran Sistem sesuai Bab III Bagian 3.5 Laporan
        facts = inf.get("facts", {})
        loc_txt = f"{active_rec['kabupaten_kota'] or '-'} ({active_rec['latitude'] if active_rec['latitude'] is not None else '-'}, {active_rec['longitude'] if active_rec['longitude'] is not None else '-'})"
        time_txt = f"{active_rec['acq_date'] or '-'} · {_fmt_time(active_rec['acq_time']) if active_rec['acq_time'] is not None else '-'}"
        val_txt = "Valid (lulus V01–V04)" if inf["valid"] else "Tidak valid — " + "; ".join(inf["validation_errors"])
        frp_v = f"{active_rec['frp']:.2f} MW" if active_rec["frp"] is not None else "-"
        tmp_v = f"{active_rec['temp_c']:.1f} °C" if active_rec["temp_c"] is not None else "-"
        rain_v = f"{active_rec['rain_mm']:.1f} mm/hari" if active_rec["rain_mm"] is not None else "Kosong (NaN)"
        md(f"""
        <div class="fg-sub-k" style="margin-top:.1rem;">Ringkasan keluaran observasi (Bab III Laporan)</div>
        <div class="fg-out8">
          <div class="fg-out8-i"><div class="fg-out8-k">1. Lokasi &amp; waktu</div><div class="fg-out8-v">{_esc(loc_txt)}<br><span style="font-weight:500;color:#4A564D;">{_esc(time_txt)}</span></div></div>
          <div class="fg-out8-i"><div class="fg-out8-k">2. Status validasi</div><div class="fg-out8-v">{_esc(val_txt)}</div></div>
          <div class="fg-out8-i"><div class="fg-out8-k">3. Interpretasi confidence</div><div class="fg-out8-v">{_esc(facts.get('confidence_label', 'Tidak diproses (data belum valid)'))}</div></div>
          <div class="fg-out8-i"><div class="fg-out8-k">4. Interpretasi jenis deteksi</div><div class="fg-out8-v">{_esc(facts.get('type_label', 'Tidak diproses (data belum valid)'))}</div></div>
          <div class="fg-out8-i"><div class="fg-out8-k">5. Kondisi curah hujan</div><div class="fg-out8-v">{_esc(rain_v)} — {_esc(facts.get('rain_label', 'Tidak diproses'))}</div></div>
          <div class="fg-out8-i"><div class="fg-out8-k">6. Konteks pendukung</div><div class="fg-out8-v">FRP: {_esc(frp_v)} · Suhu: {_esc(tmp_v)}</div></div>
          <div class="fg-out8-i"><div class="fg-out8-k">7. Kode rekomendasi</div><div class="fg-out8-v">{_esc(rec_code)} — {_esc(inf['recommendation'])}</div></div>
          <div class="fg-out8-i"><div class="fg-out8-k">8. Aturan aktif</div><div class="fg-out8-v">{", ".join(inf['fired_rules'])}</div></div>
        </div>
        """)

        fired = inf["fired_rules"]
        l0 = [r for r in fired if r.startswith("V")]
        l1 = [r for r in fired if r.startswith(("H", "E"))]
        l2 = [r for r in fired if r.startswith("P")]
        if inf["valid"]:
            s0 = ("ok", "Data lolos validasi", '<span class="fg-rule-chip muted">V01–V04 tidak terpicu</span>',
                  "Koordinat, tanggal/waktu, confidence, dan type semuanya dikenali.")
            s1 = ("ok", "Fakta yang disimpulkan", "".join(rule_chip(r) for r in l1),
                  f"{_esc(facts.get('confidence_label', '-'))}.<br>{_esc(facts.get('type_label', '-'))}.<br>{_esc(facts.get('rain_label', '-'))}.")
        else:
            s0 = ("fail", "Validasi gagal", "".join(rule_chip(r) for r in l0), _esc("; ".join(inf["validation_errors"])) + ".")
            s1 = ("skip", "Dilewati", "", "Interpretasi tidak dijalankan karena data belum valid.")
        s2 = ("final", f"Keputusan: {rec_code}", "".join(rule_chip(r) for r in l2), _esc(inf["recommendation"]) + ".")
        steps = "".join(
            f'<div class="fg-step {cls}" style="animation-delay:{0.1 + i * 0.15:.2f}s">'
            f'<div class="fg-step-dot">{"L" + str(i)}</div><div>'
            f'<div class="fg-step-k">Tahap {i + 1} (Layer {i}) · {["Pemeriksaan Data", "Pembacaan Kondisi", "Keputusan Tindak Lanjut"][i]}</div>'
            f'<div class="fg-step-t">{t}</div><div>{chips}</div><div class="fg-step-d">{d}</div></div></div>'
            for i, (cls, t, chips, d) in enumerate([s0, s1, s2])
        )
        md(f'<div class="fg-steps" style="--rec:{meta["color"]};">{steps}</div>')
        regs = "".join(f'<li style="animation-delay:{0.2 + i * 0.07:.2f}s">{_esc(s)}</li>' for i, s in enumerate(sp["regulatory_sources"]))
        md(f"""
        <div class="fg-sub-k" style="margin-top:.4rem;">Dasar Hukum &amp; Standar Teknis Terkait (ditarik otomatis via SPARQL)</div>
        <ol class="fg-reglist">{regs}</ol>
        """)

    chapter(
        "", "Peta hubungan data (Graf RDF)", "Bagaimana titik panas ini terhubung ke aturan & wilayah",
        f"Graf ini menggambarkan {len(ego['nodes'])} elemen dan {len(ego['edges'])} hubungan di sekitar titik panas yang sedang diuji. "
        "Seret (drag) untuk menggeser graf atau node, lalu klik tombol + / − / ⟲ di kanan atas untuk memperbesar, memperkecil, atau mereset tampilan."
    )
    nodes_tuple = tuple((n["id"], n["label"]) for n in ego["nodes"])
    edges_tuple = tuple((e["source"], e["target"], e["label"]) for e in ego["edges"])
    render_html_embed(build_ego_graph_html(nodes_tuple, edges_tuple, rec_code), height=430)
    md(f"""
    <div class="fg-graph-keys">
      <span><i style="background:#1F3B30;border-radius:50%"></i>Titik Panas (Hotspot)</span>
      <span><i style="background:{meta['color']}"></i>Rekomendasi</span>
      <span><i style="background:#E6EEE9;border:1px solid #1F3B30"></i>Aturan Aktif</span>
      <span><i style="background:#E9A23B;transform:rotate(45deg)"></i>Wilayah (Kab/Kota)</span>
      <span><i style="background:#0F766E;border-radius:50%"></i>Data Cuaca</span>
      <span><i style="background:#2563EB;border-radius:50%"></i>Tingkat Keyakinan</span>
    </div>
    """)
    with st.expander("Triple RDF & query SPARQL yang dijalankan"):
        st.dataframe(pd.DataFrame(ego["edges"]).rename(columns={"source": "Subjek", "label": "Predikat", "target": "Objek"}),
                     width="stretch", hide_index=True)
        st.code(
            f"""PREFIX fg:   <http://fireguard-kb.org/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?recLabel ?regLabel ?authLabel
WHERE {{
    fg:Hotspot_{active_id} fg:hasRecommendation ?rec .
    ?rec rdfs:label ?recLabel .
    OPTIONAL {{
        fg:Hotspot_{active_id} fg:locatedIn ?reg .
        ?reg rdfs:label ?regLabel ;
             fg:managedBy ?auth .
        ?auth rdfs:label ?authLabel .
    }}
}}""",
            language="sparql",
        )
    chapter_footer("Prioritas & Penalaran")
    render_interactive_tour(
        "Prioritas_Penalaran",
        [
            {"selector": ".st-key-presets", "title": "Contoh Cepat (1 Klik)", "body": "Klik salah satu tombol ini untuk langsung menguji skenario penting saat demo: Berau (P01), Ada Hujan (P02), Cuaca Kosong (P02b), Industri (P04), atau Data Salah (P05)."},
            {"selector": ".st-key-whatif", "title": "Formulir Input Manual Bebas", "body": "Masukkan angka atau teks apa pun di sini (atau salin nilai dari data_demo_siap_salin.txt), lalu klik 'Cek Prioritas & Lihat Alasannya'. Aman tanpa error!"},
            {"selector": ".fg-verdict", "title": "Hasil Keputusan & BPBD", "body": "Kotak ini menampilkan rekomendasi akhir, wilayah, serta kantor BPBD berwenang yang ditarik otomatis lewat ontologi RDF/SPARQL."},
            {"selector": ".fg-steps", "title": "Alur 3 Tahap & Peta Hubungan RDF", "body": "Ikuti alur Layer 0 → Layer 1 → Layer 2, daftar regulasi terkait, lalu gulir ke bawah untuk menjelajahi Graf RDF interaktif (geser & zoom + / −)."},
        ],
        force_restart=(st.session_state.pop("replay_tour_page", None) == "Prioritas & Penalaran"),
    )


# ==============================================================================
# HALAMAN 4 — BASIS PENGETAHUAN
# ==============================================================================
def render_basis_pengetahuan():
    page_header(
        "Aturan sistem · regulasi · bukti pengujian",
        "Apa yang diketahui sistem, <em>dan bukti pengujiannya</em>.",
        "Semua aturan di balik FireGuard-KB bisa dilihat secara terbuka: 20 aturan IF–THEN, dasar hukum pengendalian karhutla, "
        "daftar kolom data yang dipakai, struktur ontologi (<code>fireguard_ontology.ttl</code>), dan hasil pengujian otomatis.",
        aside_figs([
            ("20<small>aturan</small>", "logika IF–THEN dalam 3 tahap pemeriksaan"),
            (f"{len(REGULATIONS)}<small>rujukan</small>", "peraturan pemerintah & standar teknis"),
            ("10<small>BPBD</small>", "kantor BPBD kabupaten/kota di Kaltim"),
            ("12<small>uji</small>", "skenario pengujian otomatis (TC01–TC12)"),
        ]),
    )
    page_guide([
        ("Apa isi halaman ini?", "Kumpulan aturan, peraturan resmi, struktur data, dan hasil pengujian sistem sesuai Bab II, III, dan V laporan."),
        ("Apa yang bisa dibuka?", "Klik 4 tab di bawah: <b>20 Aturan Sistem</b>, <b>Regulasi &amp; Data</b>, <b>Hasil Uji (TC01–TC12)</b>, atau <b>Struktur Ontologi (RDF)</b>."),
        ("Bukti keandalan sistem", "Tab <b>Hasil Uji (TC01–TC12)</b> membuktikan seluruh 12 skenario uji lulus 100% dan seluruh 20 aturan telah teruji."),
    ])

    t1, t2, t3, t4 = st.tabs(["20 Aturan Sistem", "Regulasi & Data", "Hasil Uji (TC01–TC12)", "Struktur Ontologi (RDF)"])
    with t1:
        layer = st.segmented_control(
            "Lapisan", ["Semua", "Layer 0 — Validasi", "Layer 1 — Interpretasi", "Layer 2 — Tindak Lanjut"],
            default="Semua", label_visibility="collapsed",
        )
        rules_df = pd.DataFrame(RULES_CATALOG, columns=["Rule", "Lapisan", "Kondisi (IF)", "Kesimpulan (THEN)", "Landasan"])
        if layer and layer != "Semua":
            rules_df = rules_df[rules_df["Lapisan"] == layer]
        st.dataframe(rules_df, width="stretch", hide_index=True, height=min(740, 38 + 35 * len(rules_df)),
                     column_config={"Rule": st.column_config.TextColumn(width="small"),
                                    "Kondisi (IF)": st.column_config.TextColumn(width="large"),
                                    "Kesimpulan (THEN)": st.column_config.TextColumn(width="large")})
    with t2:
        cols = st.columns(3, gap="large")
        for i, (title, desc) in enumerate(REGULATIONS):
            with cols[i % 3]:
                md(f'<div class="fg-reg" style="animation-delay:{i * 0.05:.2f}s"><div class="fg-reg-t">{_esc(title)}</div><div class="fg-reg-d">{_esc(desc)}</div></div>')
        chapter("", "Seleksi atribut", "12 dari 21 atribut dipakai", "Tujuh atribut menjadi dasar inferensi, dua sebagai konteks pendukung, tiga untuk pemetaan wilayah; sisanya tidak dipakai dalam aturan.")
        st.dataframe(pd.DataFrame(ATTR_MATRIX, columns=["Atribut", "Status", "Peran dalam sistem"]),
                     width="stretch", hide_index=True, height=420)
    with t3:
        df_eval, s = run_cached_evaluation()
        md(aside_figs([
            (f"{s['passed']}/{s['total']}<small>lulus</small>", f"keberhasilan fungsional {pf(s['passed'] / s['total'] * 100, 2)}% (semua skenario sesuai harapan)"),
            (f"{s['sparql_ok']}/{s['total']}<small>cocok</small>", f"sinkronisasi aturan &amp; SPARQL {pf(s['sparql_ok'] / s['total'] * 100, 2)}%"),
            (f"{s['covered']}/{s['all_rules']}<small>teruji</small>", f"cakupan aturan {pf(s['covered'] / s['all_rules'] * 100, 2)}% (seluruh aturan pernah aktif)"),
        ]))
        st.dataframe(df_eval, width="stretch", hide_index=True)
        order = ["V01", "V02", "V03", "V04", "H01", "H02", "H03", "H04", "H05", "H06", "H07", "E01", "E02", "E03", "P01", "P02", "P02b", "P03", "P04", "P05"]
        rc = cached_rule_activations(tuple(df_all["fired_rules"].tolist())).copy()
        lapis_label = {"V": "V · Validasi", "H": "H · Deteksi", "E": "E · Hujan", "P": "P · Prioritas"}
        rc["Kelompok"] = rc["Lapis"].map(lapis_label)
        chapter("", "Data aktual", f"Seberapa sering tiap aturan dipakai pada {nf(len(df_all))} titik panas",
                "Aturan bernilai 0 kali (V01–V04, H05, P05) tetap terbukti bekerja lewat pengujian TC04, TC07, TC08, TC09, dan TC11. "
                "Kalimantan Timur tidak memiliki gunung api aktif dan data asli sudah bersih dari kesalahan format.")
        chart = (
            alt.Chart(rc)
            .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
            .encode(
                x=alt.X("Rule:N", sort=order, title="Kode Aturan"),
                y=alt.Y("Aktivasi:Q", title="Dipakai (kali)"),
                color=alt.Color("Kelompok:N", title="Tahap Aturan",
                                scale=alt.Scale(domain=["V · Validasi", "H · Deteksi", "E · Hujan", "P · Prioritas"],
                                                range=["#991B1B", "#1F3B30", "#0F766E", "#C2410C"])),
                tooltip=[alt.Tooltip("Rule:N", title="Aturan"), alt.Tooltip("Kelompok:N", title="Tahap"),
                         alt.Tooltip("Aktivasi:Q", title="Dipakai (kali)", format=",")],
            )
            .properties(height=280)
        )
        st.altair_chart(altair_theme(chart), width="stretch")
    with t4:
        o1, o2, o3 = st.columns(3, gap="large")
        with o1:
            md("""<div class="fg-onto-t">Kelas (TBox)</div><div class="fg-onto">
            <code>ThermalAnomaly</code><br>&nbsp;&nbsp;↳ <code>VegetationHotspot</code><br>&nbsp;&nbsp;↳ <code>VolcanicSource</code><br>
            &nbsp;&nbsp;↳ <code>StaticLandSource</code><br>&nbsp;&nbsp;↳ <code>OffshoreSource</code><br>
            <code>AdministrativeRegion</code><br>&nbsp;&nbsp;↳ <code>Province</code>, <code>RegencyOrCity</code><br>
            <code>WeatherObservation</code> · <code>ConfidenceLevel</code><br><code>Recommendation</code> · <code>CommandAuthority</code><br>
            <code>RegulatorySource</code> · <code>InferenceRule</code></div>""")
        with o2:
            md("""<div class="fg-onto-t">Object property</div><div class="fg-onto">
            <code>locatedIn</code> — anomali → kab/kota<br><code>partOf</code> — kab/kota → provinsi<br>
            <code>managedBy</code> — kab/kota → BPBD<br><code>hasWeather</code> — anomali → cuaca<br>
            <code>hasConfidenceLevel</code><br><code>hasRecommendation</code><br><code>triggeredRule</code><br>
            <code>basedOnSource</code> — rekomendasi → regulasi</div>""")
        with o3:
            md("""<div class="fg-onto-t">Data property</div><div class="fg-onto">
            <code>hasLatitude</code>, <code>hasLongitude</code><br><code>acqDate</code>, <code>acqTime</code><br>
            <code>hasFRP</code><br><code>hasTempC</code>, <code>hasRainMm</code><br><code>rainStatus</code><br>
            <code>validationNote</code><br><code>ruleId</code></div>""")
        with st.expander("Isi lengkap fireguard_ontology.ttl"):
            if TTL_PATH.exists():
                st.code(TTL_PATH.read_text(encoding="utf-8"), language="turtle")

    md("""
    <div class="fg-disclaimer"><b>Batasan sistem.</b> FireGuard-KB adalah sistem pendukung keputusan untuk triase hotspot dan
    prioritas verifikasi lapangan (<em>groundcheck</em>). Sistem ini bukan model prediksi kebakaran, tidak menghitung hari tanpa
    hujan berturut-turut, tidak memakai data TMAT gambut, tutupan lahan, maupun ISPU, dan <b>tidak</b> menetapkan status
    kesiagaan atau darurat karhutla resmi.</div>
    """)
    chapter_footer("Basis Pengetahuan")
    render_interactive_tour(
        "Basis_Pengetahuan",
        [
            {"selector": "div[data-testid='stTabs']", "title": "4 Tab Basis Pengetahuan", "body": "Buka tab '20 Aturan Sistem' untuk daftar IF–THEN, 'Regulasi & Data' untuk dasar hukum & 21 atribut, 'Hasil Uji (TC01–TC12)' untuk bukti pengujian 100%, dan 'Struktur Ontologi' untuk file TTL."},
            {"selector": ".fg-disclaimer", "title": "Batasan Sistem (Transparan)", "body": "Di bagian bawah tercantum batasan resmi sesuai laporan: FireGuard-KB adalah pendukung keputusan pengecekan lapangan, bukan model prediksi dan bukan penetapan status Siaga/Darurat resmi."},
        ],
        force_restart=(st.session_state.pop("replay_tour_page", None) == "Basis Pengetahuan"),
    )


# ==============================================================================
# ROUTER
# ==============================================================================
PAGE_RENDERERS = {
    "Ringkasan": render_ringkasan,
    "Peta Pemantauan": render_peta,
    "Prioritas & Penalaran": render_penalaran,
    "Basis Pengetahuan": render_basis_pengetahuan,
}
PAGE_RENDERERS.get(st.session_state["nav_page"], render_ringkasan)()
