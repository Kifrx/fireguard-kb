from datetime import datetime
import math
from typing import Any


def _is_missing(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, float) and math.isnan(val):
        return True
    if isinstance(val, str) and val.strip() == "":
        return True
    return False


def _valid_date(val: Any) -> bool:
    if _is_missing(val):
        return False
    try:
        datetime.strptime(str(val).strip()[:10], "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _valid_time(val: Any) -> bool:
    if _is_missing(val):
        return False
    try:
        t = int(float(val))
        return 0 <= t <= 2359 and (t % 100) < 60
    except (ValueError, TypeError):
        return False


def infer_hotspot(record: dict[str, Any]) -> dict[str, Any]:
    """
    Forward-Chaining Inference Engine sesuai FireGuard-KB Bab III:
    Layer 0: Validasi (V01-V04 -> P05)
    Layer 1: Interpretasi Atribut (H01-H07, E01-E03)
    Layer 2: Penentuan Tindak Lanjut (P01, P02, P02b, P03, P04)
    """
    trace: list[str] = []
    facts: dict[str, Any] = {}

    lat = record.get("latitude")
    lon = record.get("longitude")
    acq_date = record.get("acq_date")
    acq_time = record.get("acq_time")
    conf_raw = record.get("confidence")
    type_raw = record.get("type")
    rain_raw = record.get("rain_mm")

    # ---------------- LAYER 0: VALIDASI (V01-V04) ----------------
    validation_errors: list[str] = []

    try:
        lat_f, lon_f = float(lat), float(lon)
        if _is_missing(lat) or _is_missing(lon) or not (-90.0 <= lat_f <= 90.0) or not (-180.0 <= lon_f <= 180.0):
            trace.append("V01")
            validation_errors.append("Koordinat latitude/longitude di luar rentang valid")
    except (ValueError, TypeError):
        trace.append("V01")
        validation_errors.append("Koordinat latitude/longitude tidak valid")

    if not _valid_date(acq_date) or not _valid_time(acq_time):
        trace.append("V02")
        validation_errors.append("Tanggal atau waktu pengamatan tidak valid")

    conf = None if _is_missing(conf_raw) else str(conf_raw).strip().lower()
    if conf not in ("l", "n", "h"):
        trace.append("V03")
        validation_errors.append("Nilai confidence kosong atau tidak dikenali")

    htype = None
    if not _is_missing(type_raw):
        try:
            htype = int(float(type_raw))
        except (ValueError, TypeError):
            htype = None
    if htype not in (0, 1, 2, 3):
        trace.append("V04")
        validation_errors.append("Nilai type kosong atau tidak dikenali")

    if validation_errors:
        trace.append("P05")
        return {
            "valid": False,
            "validation_errors": validation_errors,
            "facts": facts,
            "recommendation_code": "P05",
            "recommendation": "Periksa data sebelum tindak lanjut",
            "fired_rules": trace,
        }

    facts["data_status"] = "Valid"

    # ---------------- LAYER 1: INTERPRETASI ATRIBUT ----------------
    # H01-H03: Confidence
    conf_map = {
        "l": ("H01", "rendah", "Tingkat keyakinan deteksi rendah"),
        "n": ("H02", "nominal", "Tingkat keyakinan deteksi nominal"),
        "h": ("H03", "tinggi", "Tingkat keyakinan deteksi tinggi"),
    }
    h_conf_id, conf_cat, conf_desc = conf_map[conf]
    trace.append(h_conf_id)
    facts["confidence_category"] = conf_cat
    facts["confidence_label"] = conf_desc

    # H04-H07: Type
    type_map = {
        0: ("H04", "vegetasi", "Terindikasi sebagai kebakaran vegetasi"),
        1: ("H05", "vulkanik", "Terindikasi sebagai sumber panas vulkanik aktif"),
        2: ("H06", "statis", "Terindikasi sebagai sumber panas statis lainnya"),
        3: ("H07", "perairan", "Terindikasi sebagai deteksi di wilayah perairan"),
    }
    h_type_id, type_cat, type_desc = type_map[htype]
    trace.append(h_type_id)
    facts["type_category"] = type_cat
    facts["type_label"] = type_desc

    # E01-E03: Curah hujan (Peraturan BMKG No. 9/2019 Pasal 5)
    if _is_missing(rain_raw):
        trace.append("E03")
        facts["rain_category"] = "tidak_tersedia"
        facts["rain_label"] = "Informasi curah hujan tidak tersedia"
    else:
        rain_val = float(rain_raw)
        if rain_val < 1.0:
            trace.append("E01")
            facts["rain_category"] = "hari_tanpa_hujan"
            facts["rain_label"] = "Teridentifikasi sebagai hari tanpa hujan (< 1 mm/hari)"
        else:
            trace.append("E02")
            facts["rain_category"] = "terdapat_hujan"
            facts["rain_label"] = "Terdapat curah hujan pada hari pengamatan (>= 1 mm/hari)"

    # ---------------- LAYER 2: PENENTUAN TINDAK LANJUT ----------------
    if htype in (1, 2, 3):
        rec_code = "P04"
        rec_text = "Tidak diprioritaskan sebagai dugaan kebakaran vegetasi"
    elif conf == "l":
        rec_code = "P03"
        rec_text = "Lakukan konfirmasi deteksi terlebih dahulu"
    elif facts["rain_category"] == "hari_tanpa_hujan":
        rec_code = "P01"
        rec_text = "Prioritaskan verifikasi lapangan dengan perhatian tambahan terhadap kondisi tanpa hujan"
    elif facts["rain_category"] == "terdapat_hujan":
        rec_code = "P02"
        rec_text = "Prioritaskan verifikasi lapangan"
    else:
        # Menutup celah P02 vs E03 (TC10 + 864 baris CSV)
        rec_code = "P02b"
        rec_text = "Prioritaskan verifikasi lapangan (informasi curah hujan tidak tersedia)"

    trace.append(rec_code)

    return {
        "valid": True,
        "validation_errors": [],
        "facts": facts,
        "recommendation_code": rec_code,
        "recommendation": rec_text,
        "fired_rules": trace,
    }