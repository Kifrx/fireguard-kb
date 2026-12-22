from collections import Counter
from pathlib import Path
import pandas as pd

from kbs_engine.inference_engine import infer_hotspot
from kbs_engine.kbs_service import explain_single_hotspot, run_batch_inference

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_CSV = ROOT_DIR / "data" / "viirs-jpss1_2025_kalimantan_timur_final_project.csv"

ALL_RULES = {
    "V01", "V02", "V03", "V04",
    "H01", "H02", "H03", "H04", "H05", "H06", "H07",
    "E01", "E02", "E03",
    "P01", "P02", "P02b", "P03", "P04", "P05",
}

BASE_VALID = {
    "latitude": 1.87036,
    "longitude": 117.80340,
    "acq_date": "2025-07-27",
    "acq_time": 456,
    "frp": 12.5,
    "temp_c": 32.1,
    "kabupaten_kota": "Berau",
    "provinsi": "Kalimantan Timur",
    "pulau": "Kalimantan",
}

TEST_CASES = [
    {
        "id": "TC01",
        "desc": "type=0, confidence=h, rain_mm=0.5",
        "input": {**BASE_VALID, "type": 0, "confidence": "h", "rain_mm": 0.5},
        "expected_code": "P01",
        "expected_rules": ["H03", "H04", "E01", "P01"],
    },
    {
        "id": "TC02",
        "desc": "type=0, confidence=n, rain_mm=5.0",
        "input": {**BASE_VALID, "type": 0, "confidence": "n", "rain_mm": 5.0},
        "expected_code": "P02",
        "expected_rules": ["H02", "H04", "E02", "P02"],
    },
    {
        "id": "TC03",
        "desc": "type=0, confidence=l, rain_mm=0.5",
        "input": {**BASE_VALID, "type": 0, "confidence": "l", "rain_mm": 0.5},
        "expected_code": "P03",
        "expected_rules": ["H01", "H04", "E01", "P03"],
    },
    {
        "id": "TC04",
        "desc": "type=1, confidence=h, rain_mm=0.5",
        "input": {**BASE_VALID, "type": 1, "confidence": "h", "rain_mm": 0.5},
        "expected_code": "P04",
        "expected_rules": ["H03", "H05", "E01", "P04"],
    },
    {
        "id": "TC05",
        "desc": "type=2, confidence=n, rain_mm=5.0",
        "input": {**BASE_VALID, "type": 2, "confidence": "n", "rain_mm": 5.0},
        "expected_code": "P04",
        "expected_rules": ["H02", "H06", "E02", "P04"],
    },
    {
        "id": "TC06",
        "desc": "type=3, confidence=h, rain_mm=0.0",
        "input": {**BASE_VALID, "type": 3, "confidence": "h", "rain_mm": 0.0},
        "expected_code": "P04",
        "expected_rules": ["H03", "H07", "E01", "P04"],
    },
    {
        "id": "TC07",
        "desc": "confidence tidak tersedia (None)",
        "input": {**BASE_VALID, "type": 0, "confidence": None, "rain_mm": 2.0},
        "expected_code": "P05",
        "expected_rules": ["V03", "P05"],
    },
    {
        "id": "TC08",
        "desc": "type tidak tersedia (None)",
        "input": {**BASE_VALID, "type": None, "confidence": "n", "rain_mm": 2.0},
        "expected_code": "P05",
        "expected_rules": ["V04", "P05"],
    },
    {
        "id": "TC09",
        "desc": "Koordinat di luar rentang valid (lat=120.5)",
        "input": {**BASE_VALID, "latitude": 120.5, "type": 0, "confidence": "n", "rain_mm": 2.0},
        "expected_code": "P05",
        "expected_rules": ["V01", "P05"],
    },
    {
        "id": "TC10",
        "desc": "rain_mm tidak tersedia (None), atribut wajib valid",
        "input": {**BASE_VALID, "type": 0, "confidence": "n", "rain_mm": None},
        "expected_code": "P02b",
        "expected_rules": ["H02", "H04", "E03", "P02b"],
    },
    {
        "id": "TC11",
        "desc": "[Tambahan] Tanggal & waktu tidak valid (uji V02)",
        "input": {**BASE_VALID, "acq_date": "2025-13-40", "acq_time": 2599, "type": 0, "confidence": "n", "rain_mm": 2.0},
        "expected_code": "P05",
        "expected_rules": ["V02", "P05"],
    },
]


def run_functional_tests() -> pd.DataFrame:
    rows = []
    covered_rules = set()
    sparql_ok_count = 0

    for tc in TEST_CASES:
        out = explain_single_hotspot(tc["input"], hotspot_id=tc["id"])
        inf = out["inference"]
        sp = out["sparql_explanation"]

        inf_ok = (
            inf["recommendation_code"] == tc["expected_code"]
            and inf["fired_rules"] == tc["expected_rules"]
        )
        # Cek sinkronisasi antara Rule Engine dan RDF/SPARQL
        sp_rule_ids = {r["id"] for r in sp["triggered_rules"]}
        sparql_ok = (
            sp["recommendation"] == inf["recommendation"]
            and sp_rule_ids == set(inf["fired_rules"])
            and len(sp["regulatory_sources"]) > 0
        )

        if sparql_ok:
            sparql_ok_count += 1
        covered_rules.update(inf["fired_rules"])

        rows.append({
            "Kode": tc["id"],
            "Skenario": tc["desc"],
            "Kode Diharapkan": tc["expected_code"],
            "Kode Aktual": inf["recommendation_code"],
            "Aturan Aktif": ", ".join(inf["fired_rules"]),
            "SPARQL Sinkron": "Ya" if sparql_ok else "Tidak",
            "Status": "Berhasil" if (inf_ok and sparql_ok) else "Gagal",
        })

    # TC12: Uji Konsistensi / Determinisme end-to-end (Rule Engine + RDF/SPARQL)
    run_a = explain_single_hotspot(TEST_CASES[0]["input"], hotspot_id="TC12")
    run_b = explain_single_hotspot(TEST_CASES[0]["input"], hotspot_id="TC12")
    consistent = (
        run_a["inference"] == run_b["inference"]
        and run_a["sparql_explanation"] == run_b["sparql_explanation"]
    )
    if consistent:
        sparql_ok_count += 1
    rows.append({
        "Kode": "TC12",
        "Skenario": "[Tambahan] Uji konsistensi end-to-end (TC01 dijalankan 2x)",
        "Kode Diharapkan": "Identik",
        "Kode Aktual": "Identik" if consistent else "Berbeda",
        "Aturan Aktif": ", ".join(run_a["inference"]["fired_rules"]),
        "SPARQL Sinkron": "Ya" if consistent else "Tidak",
        "Status": "Berhasil" if consistent else "Gagal",
    })

    df_res = pd.DataFrame(rows)
    total = len(df_res)
    passed = (df_res["Status"] == "Berhasil").sum()
    uncovered = sorted(ALL_RULES - covered_rules)

    print("=== 1. HASIL PENGUJIAN FUNGSIONAL (TC01-TC12) ===\n")
    print(df_res.to_markdown(index=False))
    print(f"\nTingkat Keberhasilan Fungsional : {passed}/{total} ({passed / total * 100:.2f}%)")
    print(f"Sinkronisasi RDF/SPARQL         : {sparql_ok_count}/{total} ({sparql_ok_count / total * 100:.2f}%)")
    print(f"Cakupan Aturan (Rule Coverage)  : {len(covered_rules)}/{len(ALL_RULES)} ({len(covered_rules) / len(ALL_RULES) * 100:.2f}%)")
    if uncovered:
        print(f"Aturan belum teruji             : {uncovered}")
    return df_res


def run_batch_evaluation() -> None:
    if not DATA_CSV.exists():
        print(f"\n[SKIP] Dataset tidak ditemukan di: {DATA_CSV}")
        return

    df = pd.read_csv(DATA_CSV)
    res = run_batch_inference(df)

    print(f"\n=== 2. EVALUASI BATCH DATASET AKTUAL ({len(res):,} BARIS) ===\n")
    dist = (
        res.groupby(["recommendation_code", "recommendation"])
        .size()
        .reset_index(name="jumlah_baris")
        .sort_values("jumlah_baris", ascending=False)
    )
    dist["persentase"] = (dist["jumlah_baris"] / len(res) * 100).round(2)
    print(dist.to_markdown(index=False))

    # Frekuensi aktivasi aturan (cek dead rules pada data riil)
    rule_counts = Counter()
    for tr in res["fired_rules"]:
        for r in tr.split(", "):
            rule_counts[r] += 1

    print("\n=== 3. FREKUENSI AKTIVASI ATURAN PADA DATA AKTUAL ===\n")
    rc_df = pd.DataFrame(
        [{"Rule ID": r, "Jumlah Aktivasi": rule_counts.get(r, 0)} for r in sorted(ALL_RULES)]
    )
    print(rc_df.to_markdown(index=False))

    zero_rules = [r for r in sorted(ALL_RULES) if rule_counts.get(r, 0) == 0]
    print(f"\nAturan dengan 0 aktivasi pada data aktual (wajar untuk validasi/vulkanik): {zero_rules}")


if __name__ == "__main__":
    run_functional_tests()
    run_batch_evaluation()