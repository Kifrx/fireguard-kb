from pathlib import Path
import pandas as pd
from kbs_engine.inference_engine import infer_hotspot
from kbs_engine.knowledge_graph import FireGuardKG

TTL_PATH = Path(__file__).resolve().parent / "fireguard_ontology.ttl"
_kg = FireGuardKG(TTL_PATH)


def run_batch_inference(df: pd.DataFrame) -> pd.DataFrame:
    """Dipanggil sekali di Streamlit (@st.cache_data) untuk mengisi peta & tabel."""
    results = df.apply(lambda r: infer_hotspot(r.to_dict()), axis=1)
    out = df.copy()
    out["valid"] = [x["valid"] for x in results]
    out["recommendation_code"] = [x["recommendation_code"] for x in results]
    out["recommendation"] = [x["recommendation"] for x in results]
    out["fired_rules"] = [", ".join(x["fired_rules"]) for x in results]
    out["rain_status"] = [x["facts"].get("rain_label", "-") for x in results]
    return out


def explain_single_hotspot(record: dict, hotspot_id: str = "manual") -> dict:
    """Dipanggil saat user klik 1 titik di peta atau submit form What-If."""
    inf = infer_hotspot(record)
    g = _kg.build_incident_graph(hotspot_id, record, inf)
    sparql_exp = _kg.query_explanation(g, hotspot_id)
    ego_graph = _kg.export_ego_graph(g, hotspot_id)
    return {
        "inference": inf,
        "sparql_explanation": sparql_exp,
        "ego_graph": ego_graph,
    }