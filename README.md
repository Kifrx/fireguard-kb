# FireGuard-KB

**FireGuard-KB** is a Hybrid Knowledge-Based Decision Support System (KBS) for monitoring satellite thermal anomalies (_hotspots_) and prioritizing field verification (_groundcheck_) for forest and land fires (_Karhutla_) in East Kalimantan, Indonesia.

Instead of relying on black-box machine learning models, FireGuard-KB combines a **3-layer Forward-Chaining Rule Engine** with an **RDF/OWL Semantic Ontology** (`rdflib` + SPARQL). Every recommendation is transparent, deterministic, and traceable back to sensor observations, meteorological context, local BPBD command authorities, and Indonesian regulatory clauses.

---

## Table of Contents

- [Key Features](#key-features)
- [System Architecture](#system-architecture)
- [Dataset & Knowledge Sources](#dataset--knowledge-sources)
- [Knowledge Base Summary](#knowledge-base-summary)
- [Quick Start](#quick-start)
- [Streamlit Dashboard Guide (`app.py`)](#streamlit-dashboard-guide-apppy)
  - [1. How to Open the Web Dashboard](#1-how-to-open-the-web-dashboard)
  - [2. What You Can Input & What the Web App Decides](#2-what-you-can-input--what-the-web-app-decides)
  - [3. Step-by-Step Guide for Each Page](#3-step-by-step-guide-for-each-page)
- [Evaluation Results](#evaluation-results)
- [Limitations & Disclaimer](#limitations--disclaimer)

### Daftar Isi (Bahasa Indonesia)

- [Fitur Utama](#key-features)
- [Arsitektur Sistem](#system-architecture)
- [Dataset & Sumber Pengetahuan](#dataset--knowledge-sources)
- [Ringkasan Basis Pengetahuan](#knowledge-base-summary)
- [Panduan Cepat (Quick Start)](#quick-start)
- [Panduan Dashboard Web Streamlit (`app.py`)](#streamlit-dashboard-guide-apppy)
  - [1. Cara Membuka Dashboard Web](#1-cara-membuka-dashboard-web)
  - [2. Apa Saja yang Bisa Diinput & Ditentukan Web](#2-apa-saja-yang-bisa-diinput--ditentukan-web)
  - [3. Panduan Lengkap Setiap Halaman](#3-panduan-lengkap-setiap-halaman)
- [Hasil Evaluasi](#evaluation-results)
- [Batasan & Disclaimer](#limitations--disclaimer)

---

## Key Features

- **Hybrid Knowledge Representation:** Separates procedural inference (**20 IF–THEN production rules**) from semantic domain knowledge (**RDF/OWL ontology** in Turtle format).
- **Explainable Multi-Hop Reasoning:** Materializes each analyzed hotspot into an RDF graph and runs multi-hop SPARQL queries to link recommendations to responsible local authorities (BPBD) and regulatory references.
- **Graceful Handling of Incomplete Data:** Explicitly tracks missing meteorological observations (`rain_mm = NaN`) via rules `E03` and `P02b` without crashing or falsely assuming `0 mm` rainfall.
- **Built-In Verification & Batch Audit Suite:** Includes automated black-box tests (`TC01–TC12`), RDF/SPARQL synchronization checks, rule-coverage verification, and full batch evaluation on 5,231 real observations.
- **UI-Decoupled Architecture:** Exposes a clean Python service facade (`kbs_service.py`) ready to be integrated into Streamlit or any web frontend.

---

## System Architecture

```text
CSV Dataset (NASA FIRMS + GeoJSON + Open-Meteo)
        │
        ▼
┌──────────────────────────────────────────┐
│  inference_engine.py (Forward Chaining)  │
│  Layer 0: Validation (V01–V04 → P05)     │
│  Layer 1: Interpretation (H01–H07, E01–03)│
│  Layer 2: Follow-Up (P01, P02, P02b, P03–05)
└────────────────────┬─────────────────────┘
                     │ inferred facts & rule trace
                     ▼
┌──────────────────────────────────────────┐
│  knowledge_graph.py (rdflib + SPARQL)    │
│  Loads fireguard_ontology.ttl (TBox/ABox)│
│  Materializes incident triples on-demand │
│  Queries BPBD authority & regulations    │
└────────────────────┬─────────────────────┘
                     │ structured explanation + ego-graph
                     ▼
┌──────────────────────────────────────────┐
│  kbs_service.py  ──►  app.py (Streamlit) │
└──────────────────────────────────────────┘
```

### Repository Structure

```text
fireguard-kb/
├── data/
│   └── viirs-jpss1_2025_kalimantan_timur_final_project.csv
├── kbs_engine/
│   ├── __init__.py
│   ├── fireguard_ontology.ttl   # RDF/OWL schema (Classes, Properties, Static Individuals)
│   ├── inference_engine.py      # 3-layer Forward-Chaining rule engine
│   ├── knowledge_graph.py       # rdflib loader, triple materialization, SPARQL & ego-graph export
│   ├── kbs_service.py           # High-level API facade for UI/external consumers
│   └── evaluate.py              # Automated test suite (TC01–TC12) & batch evaluator
├── app.py                       # Streamlit dashboard (UI integration layer)
├── requirements.txt
└── README.md
```

---

## Dataset & Knowledge Sources

### Operational Dataset

- **Scope:** 5,231 satellite hotspot records across 307 unique dates (`2025-01-01` to `2025-12-30`) covering all 10 regencies/cities in East Kalimantan (_Kalimantan Timur_).
- **Data Sources:**
  - **NASA FIRMS VIIRS-JPSS1 (N20):** 375 m spatial resolution active fire detections.
  - **Indonesia Administrative Boundaries GeoJSON:** Point-in-polygon spatial join (`kabupaten_kota`, `provinsi`, `pulau`).
  - **Open-Meteo Historical Weather API:** Daily meteorological variables aggregated on a `0.1°` coordinate grid (`temp_c`, `rain_mm`, `wind_kmh`).
- **Attribute Selection:** 12 of 21 attributes are actively used (`latitude`, `longitude`, `acq_date`, `acq_time`, `confidence`, `type`, `rain_mm` for validation/inference; `frp`, `temp_c` as supporting context; `kabupaten_kota`, `provinsi`, `pulau` for regional mapping).
- **Incomplete Weather Coverage:** 3,801 rows (72.66%) contain weather data, while 1,430 rows (27.34%) have `NaN` values intentionally preserved to validate incomplete-data handling.

### Regulatory & Technical Knowledge Base

- **Permen LHK No. 32/2016** & **Permen LHK No. P.8/2018:** Early hotspot detection and field verification (_groundcheck_) procedures.
- **Permen LHK No. P.9/2018 (Articles 6–7):** Dry-day (_hari tanpa hujan_) parameter context.
- **BMKG Regulation No. 9/2019 (Article 5):** Definition of a dry day (`rain_mm < 1 mm/day`).
- **PP No. 4/2001**, **Inpres No. 3/2020**, & **UU No. 24/2007:** Environmental fire control and disaster coordination framework.
- **NASA FIRMS VIIRS Documentation:** Formal semantics of `confidence` (`l`, `n`, `h`), `type` (`0`–`3`), and `FRP`.

---

## Knowledge Base Summary

### Production Rules (20 Rules)

| Layer                        | Rule IDs                                  | Purpose                                                                                                                                                  |
| :--------------------------- | :---------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Layer 0 — Validation**     | `V01–V04`                                 | Validates coordinate bounds, date/time format, `confidence` (`l`/`n`/`h`), and `type` (`0`/`1`/`2`/`3`). Any failure halts inference and triggers `P05`. |
| **Layer 1 — Interpretation** | `H01–H07`, `E01–E03`                      | Maps sensor `confidence` (`H01–H03`), thermal source `type` (`H04–H07`), and BMKG rainfall status (`E01`: `< 1 mm`, `E02`: `>= 1 mm`, `E03`: missing).   |
| **Layer 2 — Recommendation** | `P01`, `P02`, `P02b`, `P03`, `P04`, `P05` | Assigns actionable follow-up categories based on validated and interpreted facts.                                                                        |

| Code       | Condition Summary                                                    | Recommendation                                                                |
| :--------- | :------------------------------------------------------------------- | :---------------------------------------------------------------------------- |
| **`P01`**  | Valid, `type=0`, `confidence` in `{n, h}`, `rain_mm < 1`             | Prioritize field verification with additional attention to dry-day conditions |
| **`P02`**  | Valid, `type=0`, `confidence` in `{n, h}`, `rain_mm >= 1`            | Prioritize field verification                                                 |
| **`P02b`** | Valid, `type=0`, `confidence` in `{n, h}`, `rain_mm` missing (`E03`) | Prioritize field verification (rainfall data unavailable)                     |
| **`P03`**  | Valid, `type=0`, `confidence = l`                                    | Confirm detection prior to field dispatch                                     |
| **`P04`**  | Valid, `type` in `{1, 2, 3}`                                         | Not prioritized as a presumed vegetation fire                                 |
| **`P05`**  | Any validation rule `V01–V04` triggered                              | Inspect/fix data before follow-up                                             |

### RDF/OWL Ontology (`fireguard_ontology.ttl`)

- **Classes:** `ThermalAnomaly` (`VegetationHotspot`, `VolcanicSource`, `StaticLandSource`, `OffshoreSource`), `AdministrativeRegion` (`Province`, `RegencyOrCity`), `WeatherObservation`, `ConfidenceLevel`, `Recommendation`, `CommandAuthority`, `RegulatorySource`, `InferenceRule`.
- **Object Properties:** `locatedIn`, `partOf`, `managedBy`, `hasWeather`, `hasConfidenceLevel`, `hasRecommendation`, `triggeredRule`, `basedOnSource`.
- **Data Properties:** `hasLatitude`, `hasLongitude`, `acqDate`, `acqTime`, `hasFRP`, `hasTempC`, `hasRainMm`, `rainStatus`, `validationNote`, `ruleId`.

---

## Quick Start

### 1. Clone & Install Dependencies

```bash
git clone https://github.com/Kifrx/fireguard-kb
cd fireguard-kb
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Run the Automated Evaluation & Batch Audit

```bash
python -m kbs_engine.evaluate
```

This executes all 12 functional & end-to-end consistency test cases (`TC01–TC12`), verifies synchronization between the rule engine and SPARQL queries, and runs batch inference across all 5,231 observations.

### 3. Try the Python API Directly

```python
import pandas as pd
from kbs_engine.kbs_service import run_batch_inference, explain_single_hotspot

# 1. Batch inference on the full East Kalimantan dataset
df = pd.read_csv("data/viirs-jpss1_2025_kalimantan_timur_final_project.csv")
df_results = run_batch_inference(df)
print(df_results[["acq_date", "kabupaten_kota", "recommendation_code", "fired_rules"]].head())

# 2. Single-hotspot explanation with RDF/SPARQL & ego-graph (works for real rows or custom What-If inputs)
sample_hotspot = {
    "latitude": 2.15,
    "longitude": 117.15,
    "acq_date": "2025-07-29",
    "acq_time": 515,
    "type": 0,
    "confidence": "n",
    "rain_mm": 0.0,
    "frp": 15.4,
    "temp_c": 32.8,
    "kabupaten_kota": "Berau",
}

detail = explain_single_hotspot(sample_hotspot, hotspot_id="demo_berau")
print("Recommendation :", detail["sparql_explanation"]["recommendation"])
print("Authority      :", detail["sparql_explanation"]["authority"])
print("Fired Rules    :", detail["inference"]["fired_rules"])
print("Regulations    :", detail["sparql_explanation"]["regulatory_sources"])
print("Ego-Graph Nodes:", len(detail["ego_graph"]["nodes"]))
```

### 4. Run the Streamlit Dashboard _(once `app.py` is populated)_

```bash
streamlit run app.py
```

---

## Streamlit Dashboard Guide (`app.py`)

### 1. How to Open the Web Dashboard

1. Open your terminal inside the `fireguard-kb` folder and activate your virtual environment (`.venv`).
2. Run:
   ```bash
   streamlit run app.py
   ```
3. Your browser will open `http://localhost:8501` automatically (if not, open that URL manually). The light theme is already set in `.streamlit/config.toml`.

### 2. What You Can Input & What the Web App Decides

In **FireGuard-KB**, you can either **explore 5,231 real 2025 East Kalimantan hotspots** or **enter your own custom hotspot data** (on page `03 Prioritas & Penalaran`) to see what action should be taken.

**Inputs you can enter in the `Atribut observasi` (What-If) form:**
- **`Kabupaten / kota`:** Pick one of the 10 regencies/cities in East Kalimantan (used to find the responsible BPBD office).
- **`Latitude` & `Longitude`:** Hotspot coordinates (entering out-of-range values like `120.5` triggers validation rule `V01 → P05`).
- **`Tanggal (YYYY-MM-DD)` & `Waktu (HHMM UTC)`:** Detection date and time (invalid date/time triggers `V02 → P05`).
- **`Confidence`:** Satellite detection confidence — `h` (High), `n` (Nominal), `l` (Low), or `(kosong)` to test missing data (`V03 → P05`).
- **`Jenis sumber (type)`:** Heat source type — `0` (Vegetation fire), `1` (Volcanic), `2` (Static land heat such as industry/mining), `3` (Offshore/water), or `(kosong)` (`V04 → P05`).
- **`Data curah hujan tidak tersedia` (checkbox) & `Curah hujan harian (mm)`:** Daily rainfall amount (`< 1 mm` = dry day `E01`, `>= 1 mm` = rainy day `E02`). Turn the checkbox **ON** to test missing rainfall data (`NaN` → triggers `E03` and `P02b` without crashing).
- **`FRP (MW)` & `Suhu (°C)`:** Supporting fire power and daily temperature context.

**What the web app determines for you when you click `Jalankan inferensi`:**
1. **Priority Recommendation (`P01`, `P02`, `P02b`, `P03`, `P04`, or `P05`):** Tells you whether the hotspot needs urgent field verification on a dry day (`P01`), regular field verification (`P02` / `P02b`), confirmation first (`P03`), can be skipped as non-vegetation (`P04`), or has a data error (`P05`).
2. **Responsible BPBD Authority:** Automatically links the chosen regency/city to the right local BPBD command office (e.g., *BPBD Kabupaten Berau*).
3. **3-Step Reasoning Trace (`L0 → L1 → L2`):** Shows every rule that fired at Validation (`V01–V04`), Interpretation (`H01–H07`, `E01–E03`), and Final Decision (`P01–P05`).
4. **Legal & Technical References:** Lists the exact regulations (Permen LHK, BMKG, NASA VIIRS) behind that recommendation.
5. **Interactive RDF Graph & SPARQL Query:** Draws how the hotspot connects to its rules, weather, region, and recommendation (drag to move, click **`+`**, **`−`**, or **`⟲`** in the top-right corner to zoom or reset).

### 3. Step-by-Step Guide for Each Page

Use the left sidebar (`01`–`04`) or the **Previous / Next** buttons at the bottom of each page to move around. Click `<<` / `>>` at the top-left to collapse or open the sidebar, and watch the live **Observasi Aktif** counter update as you filter.

- **`01 Ringkasan` (Summary & Trends):**
  - Use **Saring observasi** at the top to filter by date range, regency/city, recommendation code, confidence, or heat source type (click **Reset filter** to clear).
  - Read the dot atlas map, recommendation bar (`P01`–`P04`), monthly trend chart, daily calendar, 10-regency BPBD ranking, and rainfall data coverage.
- **`02 Peta Pemantauan` (Interactive Map & Table):**
  - Choose a basemap (**OpenStreetMap**, **Topografi**, **Satelit**), toggle **Kelompokkan titik** (marker clustering), and slide **Titik maksimum di peta** (`P01` points always load first).
  - Click any colored dot on the map—or search and click a row in the table—to view its full details on the right panel. Click **Lihat penalarannya →** to open its full reasoning on page `03`, or click **Unduh hasil inferensi tersaring (.csv)** to save the filtered table.
- **`03 Prioritas & Penalaran` (Priority Check & What-If Simulator):**
  - Click any quick preset button (**Berau · P01**, **TC02 · Hujan**, **TC10 · Kosong**, **TC05 · Statis**, **TC09 · Invalid**) or edit the form and click **Jalankan inferensi** to inspect the verdict, 3-layer trace, regulations, RDF graph, and raw triples/SPARQL.
- **`04 Basis Pengetahuan` (Rules, References & Tests):**
  - Switch between the 4 tabs to inspect all **20 IF–THEN rules** (filterable by layer), **9 legal/technical references** + **21 dataset attributes**, live **TC01–TC12** test results (`12/12` passed, `20/20` rules covered + rule activation chart), and the **RDF/OWL ontology** (`fireguard_ontology.ttl`).

---

### 1. Cara Membuka Dashboard Web

1. Buka terminal di dalam folder `fireguard-kb` dan aktifkan virtual environment (`.venv`).
2. Jalankan perintah:
   ```bash
   streamlit run app.py
   ```
3. Browser akan otomatis membuka `http://localhost:8501` (jika belum, buka alamat tersebut secara manual). Tema terang sudah diatur otomatis di `.streamlit/config.toml`.

### 2. Apa Saja yang Bisa Diinput & Ditentukan Web

Di **FireGuard-KB**, kamu bisa **menjelajahi 5.231 titik panas asli Kalimantan Timur 2025** atau **memasukkan data titik panas sendiri** (di halaman `03 Prioritas & Penalaran`) untuk mengetahui tindakan apa yang harus diambil.

**Input yang bisa dimasukkan pada formulir `Atribut observasi` (What-If):**
- **`Kabupaten / kota`:** Pilih salah satu dari 10 kabupaten/kota di Kalimantan Timur (untuk menentukan otoritas BPBD yang berwenang).
- **`Latitude` & `Longitude`:** Koordinat titik panas (jika diisi angka tidak valid seperti `120.5`, sistem memicu aturan validasi `V01 → P05`).
- **`Tanggal (YYYY-MM-DD)` & `Waktu (HHMM UTC)`:** Tanggal dan jam pengamatan satelit (format salah memicu `V02 → P05`).
- **`Confidence`:** Tingkat keyakinan satelit — `h` (Tinggi), `n` (Nominal), `l` (Rendah), atau `(kosong)` untuk menguji data kosong (`V03 → P05`).
- **`Jenis sumber (type)`:** Jenis sumber panas — `0` (Kebakaran vegetasi), `1` (Vulkanik), `2` (Sumber panas statis seperti industri/tambang), `3` (Perairan), atau `(kosong)` (`V04 → P05`).
- **`Data curah hujan tidak tersedia` (centang) & `Curah hujan harian (mm)`:** Curah hujan harian (`< 1 mm` = hari tanpa hujan `E01`, `>= 1 mm` = ada hujan `E02`). Centang kotaknya untuk menguji kondisi data hujan kosong (`NaN` → memicu `E03` dan `P02b` dengan aman).
- **`FRP (MW)` & `Suhu (°C)`:** Informasi pendukung daya radiasi api dan suhu udara harian.

**Hasil yang ditentukan web setelah klik `Jalankan inferensi`:**
1. **Rekomendasi Tindak Lanjut (`P01`, `P02`, `P02b`, `P03`, `P04`, atau `P05`):** Menentukan apakah titik perlu diprioritaskan verifikasi lapangan dengan perhatian hari tanpa hujan (`P01`), verifikasi lapangan (`P02` / `P02b`), konfirmasi deteksi dulu (`P03`), disaring sebagai non-vegetasi (`P04`), atau diperiksa datanya (`P05`).
2. **Otoritas BPBD Berwenang:** Otomatis memetakan kabupaten/kota ke kantor BPBD setempat (misalnya *BPBD Kabupaten Berau*).
3. **Alur Penalaran 3 Lapis (`L0 → L1 → L2`):** Menampilkan aturan yang aktif pada tahap Validasi (`V01–V04`), Interpretasi (`H01–H07`, `E01–E03`), dan Keputusan Akhir (`P01–P05`).
4. **Rujukan Regulasi & Teknis:** Menampilkan dasar hukum dan standar teknis (Permen LHK, BMKG, NASA VIIRS) yang mendukung rekomendasi tersebut.
5. **Graf RDF Interaktif & Query SPARQL:** Memvisualisasikan hubungan antara titik panas, aturan, cuaca, wilayah, dan rekomendasi (seret untuk menggeser, klik **`+`**, **`−`**, atau **`⟲`** di kanan atas untuk zoom/reset).

### 3. Panduan Lengkap Setiap Halaman

Gunakan menu sidebar kiri (`01`–`04`) atau tombol **Sebelumnya / Selanjutnya** di bawah tiap halaman untuk berpindah. Klik `<<` / `>>` di pojok kiri atas untuk menutup/membuka sidebar, dan pantau kartu **Observasi Aktif** yang selalu mengikuti filter aktif.

- **`01 Ringkasan`:**
  - Gunakan **Saring observasi** di atas halaman untuk memfilter berdasarkan tanggal, kabupaten/kota, kode rekomendasi, *confidence*, atau jenis sumber panas (klik **Reset filter** untuk mereset).
  - Lihat atlas titik spasial, pita proporsi (`P01`–`P04`), grafik tren bulanan, kalender harian, peringkat 10 wilayah BPBD, dan cakupan data hujan.
- **`02 Peta Pemantauan`:**
  - Pilih peta dasar (**OpenStreetMap**, **Topografi**, **Satelit**), atur **Kelompokkan titik** (*cluster*), dan geser **Titik maksimum di peta** (titik `P01` selalu didahulukan).
  - Klik titik di peta—atau cari dan klik baris di tabel—untuk melihat detail lengkapnya di panel kanan. Klik **Lihat penalarannya →** untuk langsung membuka analisisnya di halaman `03`, atau klik **Unduh hasil inferensi tersaring (.csv)** untuk mengunduh data CSV.
- **`03 Prioritas & Penalaran`:**
  - Klik salah satu tombol skenario cepat (**Berau · P01**, **TC02 · Hujan**, **TC10 · Kosong**, **TC05 · Statis**, **TC09 · Invalid**) atau isi formulir lalu klik **Jalankan inferensi** untuk melihat putusan, jejak 3 lapis, regulasi, graf RDF, dan daftar triple/SPARQL.
- **`04 Basis Pengetahuan`:**
  - Jelajahi 4 tab berisi **20 aturan IF–THEN** (bisa difilter per lapisan), **9 sumber regulasi/teknis** + **21 atribut dataset**, hasil evaluasi otomatis **TC01–TC12** (`12/12` lulus, `20/20` aturan tercakup + grafik frekuensi aktivasi), serta **skema ontologi RDF/OWL** (`fireguard_ontology.ttl`).

---

## Evaluation Results

Verified via `python -m kbs_engine.evaluate`:

| Metric                                                     |        Result         |
| :--------------------------------------------------------- | :-------------------: |
| Functional Black-Box Tests (`TC01–TC12`)                   | **12 / 12 (100.00%)** |
| Rule Engine ↔ RDF/SPARQL Synchronization                   | **12 / 12 (100.00%)** |
| Rule Coverage (`V01–V04`, `H01–H07`, `E01–E03`, `P01–P05`) | **20 / 20 (100.00%)** |

### Batch Distribution on East Kalimantan 2025 Dataset (5,231 Rows)

| Code       | Category                                                    | Count |  Share |
| :--------- | :---------------------------------------------------------- | ----: | -----: |
| **`P02`**  | Prioritize field verification (`rain_mm >= 1`)              | 2,165 | 41.39% |
| **`P04`**  | Non-vegetation anomaly filtered out (`type = 2, 3`)         | 1,239 | 23.69% |
| **`P01`**  | Prioritize field verification — dry day (`rain_mm < 1`)     |   876 | 16.75% |
| **`P02b`** | Prioritize field verification — weather unavailable (`E03`) |   864 | 16.52% |
| **`P03`**  | Confirm detection first (`confidence = l`)                  |    87 |  1.66% |
| **`P05`**  | Data validation error (`V01–V04`)                           |     0 |  0.00% |

---

## Limitations & Disclaimer

- **Decision-Support Only:** FireGuard-KB assists with hotspot triage and verification prioritization. It does **not** replace physical field verification (_groundcheck_) and does **not** issue official emergency or alert statuses (_Siaga/Darurat_) under Permen LHK No. P.9/2018.
- **No Predictive Modeling:** The system does not forecast fire ignition, fire spread, or burned area, and does not include peatland groundwater depth (TMAT), land-cover, or real-time air quality (ISPU) telemetry.
- **Alert Volume Consideration:** Because VIIRS detections are heavily dominated by `nominal` confidence (`5,076` rows), `74.65%` of all records fall into field-verification categories (`P01`, `P02`, `P02b`). Future iterations should calibrate FRP and spatial-clustering thresholds with domain experts (BPBD / Manggala Agni).
