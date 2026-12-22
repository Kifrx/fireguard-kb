from pathlib import Path
from typing import Any
from rdflib import Graph, Literal, Namespace, RDF, XSD

FG = Namespace("http://fireguard-kb.org/ontology#")

TYPE_CLASS_MAP = {
    0: FG.VegetationHotspot,
    1: FG.VolcanicSource,
    2: FG.StaticLandSource,
    3: FG.OffshoreSource,
}

CONF_IND_MAP = {
    "l": FG.Conf_Low,
    "n": FG.Conf_Nominal,
    "h": FG.Conf_High,
}


class FireGuardKG:
    def __init__(self, ttl_path: str | Path = "kbs_engine/fireguard_ontology.ttl"):
        self.base_graph = Graph()
        self.base_graph.parse(str(ttl_path), format="turtle")

    def build_incident_graph(
        self, hotspot_id: str, record: dict[str, Any], inference: dict[str, Any]
    ) -> Graph:
        """Membuat salinan graf ontologi + materialisasi 1 insiden (cepat & anti-lag)."""
        g = Graph()
        g += self.base_graph

        hs_uri = FG[f"Hotspot_{hotspot_id}"]
        rec_code = inference["recommendation_code"]
        g.add((hs_uri, FG.hasRecommendation, FG[f"Rec_{rec_code}"]))

        for r_id in inference["fired_rules"]:
            g.add((hs_uri, FG.triggeredRule, FG[f"Rule_{r_id}"]))

        if not inference["valid"]:
            g.add((hs_uri, RDF.type, FG.ThermalAnomaly))
            g.add((hs_uri, FG.validationNote, Literal("; ".join(inference["validation_errors"]))))
            return g

        htype = int(float(record["type"]))
        conf = str(record["confidence"]).strip().lower()
        g.add((hs_uri, RDF.type, TYPE_CLASS_MAP[htype]))
        g.add((hs_uri, FG.hasConfidenceLevel, CONF_IND_MAP[conf]))
        g.add((hs_uri, FG.hasLatitude, Literal(float(record["latitude"]), datatype=XSD.float)))
        g.add((hs_uri, FG.hasLongitude, Literal(float(record["longitude"]), datatype=XSD.float)))
        g.add((hs_uri, FG.acqDate, Literal(str(record["acq_date"])[:10], datatype=XSD.date)))
        g.add((hs_uri, FG.acqTime, Literal(int(float(record["acq_time"])), datatype=XSD.integer)))

        if record.get("frp") is not None and str(record.get("frp")) != "nan":
            g.add((hs_uri, FG.hasFRP, Literal(float(record["frp"]), datatype=XSD.float)))

        # Relasi ke wilayah administratif
        kab = str(record.get("kabupaten_kota", "")).strip()
        if kab:
            reg_uri = FG[f"Reg_{kab.replace(' ', '_')}"]
            g.add((hs_uri, FG.locatedIn, reg_uri))

        # Relasi ke observasi cuaca
        w_uri = FG[f"Weather_{hotspot_id}"]
        g.add((w_uri, RDF.type, FG.WeatherObservation))
        g.add((hs_uri, FG.hasWeather, w_uri))
        g.add((w_uri, FG.rainStatus, Literal(inference["facts"]["rain_label"])))
        if record.get("rain_mm") is not None and str(record.get("rain_mm")) != "nan":
            g.add((w_uri, FG.hasRainMm, Literal(float(record["rain_mm"]), datatype=XSD.float)))
        if record.get("temp_c") is not None and str(record.get("temp_c")) != "nan":
            g.add((w_uri, FG.hasTempC, Literal(float(record["temp_c"]), datatype=XSD.float)))

        return g

    def query_explanation(self, g: Graph, hotspot_id: str) -> dict[str, Any]:
        """Menarik penjelasan multi-hop via SPARQL: Hotspot -> Rekomendasi -> Regulasi & Otoritas."""
        hs_uri = f"fg:Hotspot_{hotspot_id}"

        q_main = f"""
        PREFIX fg:   <http://fireguard-kb.org/ontology#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?recLabel ?regLabel ?authLabel
        WHERE {{
            {hs_uri} fg:hasRecommendation ?rec .
            ?rec rdfs:label ?recLabel .
            OPTIONAL {{
                {hs_uri} fg:locatedIn ?reg .
                ?reg rdfs:label ?regLabel ;
                     fg:managedBy ?auth .
                ?auth rdfs:label ?authLabel .
            }}
        }}
        """
        q_sources = f"""
        PREFIX fg:   <http://fireguard-kb.org/ontology#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT DISTINCT ?srcLabel
        WHERE {{
            {hs_uri} fg:hasRecommendation ?rec .
            ?rec fg:basedOnSource ?src .
            ?src rdfs:label ?srcLabel .
        }}
        """
        q_rules = f"""
        PREFIX fg:   <http://fireguard-kb.org/ontology#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        SELECT ?ruleId ?ruleLabel
        WHERE {{
            {hs_uri} fg:triggeredRule ?r .
            ?r fg:ruleId ?ruleId ;
               rdfs:label ?ruleLabel .
        }}
        ORDER BY ?ruleId
        """

        main_rows = list(g.query(q_main))
        rec_label = str(main_rows[0][0]) if main_rows else "-"
        reg_label = str(main_rows[0][1]) if (main_rows and main_rows[0][1]) else "-"
        auth_label = str(main_rows[0][2]) if (main_rows and main_rows[0][2]) else "-"

        sources = [str(r[0]) for r in g.query(q_sources)]
        rules = [{"id": str(r[0]), "label": str(r[1])} for r in g.query(q_rules)]

        return {
            "recommendation": rec_label,
            "regency": reg_label,
            "authority": auth_label,
            "regulatory_sources": sources,
            "triggered_rules": rules,
        }

    def export_ego_graph(self, g: Graph, hotspot_id: str) -> dict[str, list[dict[str, str]]]:
        """Mengembalikan nodes & edges (siap dirender di Streamlit dengan pyvis/graphviz)."""
        hs_uri = FG[f"Hotspot_{hotspot_id}"]
        nodes: dict[str, dict[str, str]] = {}
        edges: list[dict[str, str]] = []

        def _short(term) -> str:
            s = str(term)
            return s.split("#")[-1] if "#" in s else s

        for s, p, o in g.triples((hs_uri, None, None)):
            s_id, p_lbl, o_id = _short(s), _short(p), _short(o)
            nodes.setdefault(s_id, {"id": s_id, "label": s_id})
            nodes.setdefault(o_id, {"id": o_id, "label": o_id})
            edges.append({"source": s_id, "target": o_id, "label": p_lbl})

        return {"nodes": list(nodes.values()), "edges": edges}