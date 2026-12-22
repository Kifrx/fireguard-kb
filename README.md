# FireGuard-KB

**FireGuard-KB** is a Hybrid Knowledge-Based Decision Support System (KBS) for monitoring satellite thermal anomalies (_hotspots_) and prioritizing field verification (_groundcheck_) for forest and land fires (_Karhutla_) in East Kalimantan, Indonesia.

Instead of relying on black-box machine learning models, FireGuard-KB combines a **3-layer Forward-Chaining Rule Engine** with an **RDF/OWL Semantic Ontology** (`rdflib` + SPARQL). Every recommendation is transparent, deterministic, and traceable back to sensor observations, meteorological context, local BPBD command authorities, and Indonesian regulatory clauses.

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
