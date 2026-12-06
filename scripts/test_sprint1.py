"""Sprint 1 acceptance tests. Official data only; no invented observation values."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import yaml
import build as B

PASS = []
FAIL = []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append((name, detail))
    mark = "PASS" if ok else "FAIL"
    extra = f" — {detail}" if detail else ""
    print(f"{mark}: {name}{extra}")


def load_yaml(name: str):
    return yaml.safe_load((ROOT / "config" / name).read_text())


def test_unique_canonical_ids():
    vars_doc = load_yaml("variables.yaml")["variables"]
    ids = [v["id"] for v in vars_doc]
    check(
        "120 unique canonical variable IDs",
        len(ids) == 120 and len(set(ids)) == 120,
        f"count={len(ids)} unique={len(set(ids))}",
    )
    required = {
        "id", "name", "family", "definition", "economic_meaning", "unit",
        "measurement_frequency", "geographic_applicability", "product_or_grade",
        "data_availability", "data_reliability", "update_frequency",
        "transformation_method", "historical_coverage", "is_proxy", "aliases",
    }
    missing = [v["id"] for v in vars_doc if not required.issubset(v.keys())]
    check("every variable has the required register fields", not missing, f"missing_fields_on={missing[:8]}")
    allowed = {"available_verified", "available_unverified", "proxy_only", "unknown"}
    bad = [v["id"] for v in vars_doc if v["data_availability"] not in allowed]
    check("every variable has a valid availability status", not bad, f"bad={bad[:8]}")
    counts = Counter(v["data_availability"] for v in vars_doc)
    check(
        "availability counts match the architecture brief (28 / 47 / 14 / 31)",
        counts["available_verified"] == 28
        and counts["available_unverified"] == 47
        and counts["proxy_only"] == 14
        and counts["unknown"] == 31,
        str(dict(counts)),
    )
    must = ["CAP-001", "CAP-002", "CAP-003", "CAP-004", "FIN-001", "FIN-003", "FIN-007", "DEM-010", "GOV-008"]
    check("taxonomy overlap IDs are all present and distinct", all(i in ids for i in must) and len(set(must)) == 9)


def test_many_series_per_variable():
    series = load_yaml("series_map.yaml")["series"]
    ids = [s["id"] for s in series]
    check("series IDs are unique", len(ids) == len(set(ids)), f"n={len(ids)}")
    by_var = Counter(s["variable_id"] for s in series)
    multi = [vid for vid, n in by_var.items() if n > 1]
    check("one variable may have many series (at least one such mapping exists)", len(multi) >= 1, f"multi={multi}")


def test_relationship_edges():
    edges = load_yaml("relationships.yaml")["edges"]
    networks = {e["network"] for e in edges}
    expected = {"energy_commodity", "monetary_credit", "currency_trade", "demand_capacity", "liquidity_wc"}
    check("five starting networks are present", expected.issubset(networks), f"networks={sorted(networks)}")
    required = {
        "edge_id", "source_variable_id", "dest_variable_id", "direction", "mechanism",
        "lag_label", "conditions", "evidence_class", "confidence", "validation_status",
        "source_reference",
    }
    missing = [e["edge_id"] for e in edges if not required.issubset(e.keys())]
    check("every edge has direction, mechanism, lag, conditions, evidence, confidence, validation, source", not missing)
    check(
        "every edge has validation_status=pending",
        all(e["validation_status"] == "pending" for e in edges),
    )
    check(
        "no invented coefficients (all sensitivity_coefficient are null)",
        all(e.get("sensitivity_coefficient") is None for e in edges),
    )


def test_sixteen_tables():
    schema = (ROOT / "schema" / "schema.sql").read_text()
    expected = [
        "variable_master", "data_sources", "source_series_mapping", "observations",
        "relationship_edges", "industry_master", "business_model_master",
        "industry_sensitivity", "business_model_sensitivity", "economic_events",
        "event_variable_links", "scenario_runs", "scenario_results",
        "prediction_ledger", "validation_outcomes", "evidence_registry",
    ]
    found = [t for t in expected if f"CREATE TABLE IF NOT EXISTS {t}" in schema]
    check("schema defines all 16 PRD tables", found == expected, f"found={len(found)}")


def _scratch_cx():
    tmp = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
    tmp.close()
    cx = sqlite3.connect(tmp.name)
    cx.row_factory = sqlite3.Row
    cx.execute("PRAGMA foreign_keys = ON")
    cx.executescript((ROOT / "schema" / "schema.sql").read_text())
    cx.execute(
        """INSERT INTO variable_master(
             variable_id,name,family,definition,economic_meaning,unit,measurement_frequency,
             geographic_applicability,product_or_grade,data_availability,data_reliability,
             update_frequency,transformation_method,historical_coverage,is_proxy,aliases,version,effective_from,last_updated_at)
           VALUES ('TST-001','Test series','ENE','Acceptance test variable','n/a','index','monthly',
             'IN','','available_verified','high','monthly','level','',0,'[]',1,'2020-01-01','2020-01-01')"""
    )
    cx.execute(
        """INSERT INTO data_sources(source_id,institution,dataset_name,homepage_url,access_method,licence_or_terms,machine_readable,notes,last_updated_at)
           VALUES ('TST-SRC','Test','Test','https://example.invalid','file','test',1,'acceptance fixture','2020-01-01')"""
    )
    cx.execute(
        """INSERT INTO source_series_mapping(
             source_series_id,variable_id,source_id,series_identifier,series_name,unit_native,
             frequency,geography,product_or_grade,is_primary,is_proxy,transformation_to_canonical,
             ingest_adapter,ingest_key,status,last_updated_at)
           VALUES ('TST-SER','TST-001','TST-SRC','TEST','Test series','index','monthly','IN','',1,0,'level','none','','active','2020-01-01')"""
    )
    cx.commit()
    series = dict(cx.execute("SELECT * FROM source_series_mapping WHERE source_series_id='TST-SER'").fetchone())
    return cx, series, Path(tmp.name)


def test_revision_preserves_old_vintage():
    cx, series, path = _scratch_cx()
    try:
        r1 = B.append_point(
            cx, series=series, variable_id="TST-001",
            obs_date="2024-01-31", pub_date="2024-02-14", pulled_at="2024-02-14 10:00",
            value=100.0, unit="index", unit_native="index",
            raw_pointer="test/raw1", source_reference="acceptance fixture first release",
        )
        r2 = B.append_point(
            cx, series=series, variable_id="TST-001",
            obs_date="2024-01-31", pub_date="2024-03-14", pulled_at="2024-03-14 10:00",
            value=101.5, unit="index", unit_native="index",
            raw_pointer="test/raw2", source_reference="acceptance fixture revision",
        )
        r3 = B.append_point(
            cx, series=series, variable_id="TST-001",
            obs_date="2024-01-31", pub_date="2024-03-15", pulled_at="2024-03-15 10:00",
            value=101.5, unit="index", unit_native="index",
            raw_pointer="test/raw3", source_reference="same value should skip",
        )
        rows = list(cx.execute(
            "SELECT * FROM observations WHERE source_series_id='TST-SER' AND observation_date='2024-01-31' ORDER BY revision_no"
        ))
        check("revision test: first insert and later revise are recorded", r1 == "insert" and r2 == "revise" and r3 == "skip",
              f"r1={r1} r2={r2} r3={r3}")
        check("revision test: both vintages are stored (rows are appended, not overwritten)",
              len(rows) == 2
              and float(rows[0]["value"]) == 100.0
              and rows[0]["publication_date"] == "2024-02-14"
              and int(rows[0]["revision_no"]) == 1
              and float(rows[1]["value"]) == 101.5
              and rows[1]["publication_date"] == "2024-03-14"
              and int(rows[1]["revision_no"]) == 2
              and rows[1]["supersedes_id"] == rows[0]["observation_id"],
              f"n={len(rows)} values={[r['value'] for r in rows]}")
        as_of = B.series_frame(cx, "TST-SER", as_of_publication="2024-02-28")
        latest = B.series_frame(cx, "TST-SER")
        check(
            "revision test: as-of a date before the revision, the old vintage is returned",
            len(as_of) == 1 and float(as_of.iloc[0]["value"]) == 100.0
            and as_of.iloc[0]["publication_date"] == "2024-02-14",
            f"as_of={None if as_of.empty else as_of.iloc[0]['value']}",
        )
        check(
            "revision test: the current latest vintage is the revised value",
            len(latest) == 1 and float(latest.iloc[0]["value"]) == 101.5,
        )
        # values of existing rows must not have been UPDATEd
        first = cx.execute("SELECT value FROM observations WHERE revision_no=1").fetchone()
        check("revision test: the first-release row still holds 100.0", float(first["value"]) == 100.0)
    finally:
        cx.close()
        path.unlink(missing_ok=True)


def test_missing_never_zero_filled():
    cx, series, path = _scratch_cx()
    try:
        B.append_point(
            cx, series=series, variable_id="TST-001",
            obs_date="2024-02-29", pub_date="2024-03-14", pulled_at="2024-03-14 10:00",
            value=None, unit="index", unit_native="index",
            raw_pointer="test/missing", source_reference="acceptance fixture missing",
        )
        row = cx.execute("SELECT * FROM observations WHERE observation_date='2024-02-29'").fetchone()
        check(
            "missing observations are flagged and stored as Unknown, never as zero",
            row is not None
            and row["value"] is None
            and int(row["is_missing"]) == 1
            and row["value_text"] == "Unknown"
            and "missing" in (row["quality_flag"] or ""),
            f"value={None if row is None else row['value']} flags={None if row is None else row['quality_flag']}",
        )
    finally:
        cx.close()
        path.unlink(missing_ok=True)


def test_observations_preserve_source_and_dates():
    cx, series, path = _scratch_cx()
    try:
        B.append_point(
            cx, series=series, variable_id="TST-001",
            obs_date="2024-04-30", pub_date="2024-05-12", pulled_at="2024-05-12 11:00",
            value=42.0, unit="index", unit_native="index",
            raw_pointer="data/raw/fixture.csv", source_reference="acceptance fixture source ref",
        )
        row = cx.execute("SELECT * FROM observations WHERE observation_date='2024-04-30'").fetchone()
        check(
            "observations preserve source reference, observation_date and publication_date separately",
            row["observation_date"] == "2024-04-30"
            and row["publication_date"] == "2024-05-12"
            and row["source_reference"] == "acceptance fixture source ref"
            and row["source_series_id"] == "TST-SER"
            and row["raw_pointer"] == "data/raw/fixture.csv",
        )
    finally:
        cx.close()
        path.unlink(missing_ok=True)


def test_yaml_admin_without_code_changes():
    contributing = (ROOT / "CONTRIBUTING.md").read_text()
    readme = (ROOT / "README.md").read_text()
    check(
        "CONTRIBUTING explains how to add a variable, series or edge without code changes",
        "config/variables.yaml" in contributing
        and "config/series_map.yaml" in contributing
        and "config/relationships.yaml" in contributing
        and "without" in contributing.lower()
        and "code" in contributing.lower(),
    )
    check("README points to YAML admin and CONTRIBUTING", "CONTRIBUTING" in readme and "config/" in readme)


def test_api_shapes_and_unknown():
    api = ROOT / "api" / "v1"
    required_files = ["meta.json", "catalog.json", "variables.json", "sources.json", "relationships.json"]
    present = [f for f in required_files if (api / f).exists()]
    check("API exports the Sprint 1 static JSON files under /api/v1", present == required_files, f"present={present}")
    if not (api / "catalog.json").exists():
        return
    catalog = json.loads((api / "catalog.json").read_text())
    meta = json.loads((api / "meta.json").read_text())
    rel = json.loads((api / "relationships.json").read_text())
    check("catalog reports 120 variables", catalog.get("counts", {}).get("variables") == 120, str(catalog.get("counts")))
    check("meta records the vintage rule", "revision" in (meta.get("vintage_rule") or "").lower())
    vars_ = catalog.get("variables") or []
    check("catalog variables include family, availability, has_live_data, latest",
          vars_ and all(k in vars_[0] for k in ("id", "family", "data_availability", "has_live_data", "latest")))
    # Unknown must never appear as numeric zero solely because the value is missing
    bad_zero = []
    no_live_unknown_ok = True
    for v in vars_:
        latest = v.get("latest")
        if not v.get("has_live_data"):
            if latest and latest.get("value") is not None and not latest.get("is_missing"):
                no_live_unknown_ok = False
                bad_zero.append(v["id"])
            # a missing row must not store 0 as a stand-in
            if latest and latest.get("is_missing") and latest.get("value") == 0:
                bad_zero.append(v["id"])
                no_live_unknown_ok = False
        detail_path = api / "variables" / f"{v['id']}.json"
        if not detail_path.exists():
            no_live_unknown_ok = False
            bad_zero.append(v["id"] + "(missing detail)")
            continue
        detail = json.loads(detail_path.read_text())
        if detail.get("example") is True:
            check(f"API detail {v['id']} is not an unlabelled example", False)
        if not v.get("has_live_data"):
            latest_d = detail.get("latest")
            if latest_d and latest_d.get("value") == 0 and latest_d.get("is_missing"):
                bad_zero.append(v["id"])
    check(
        "variables without live official data do not present a fabricated zero",
        no_live_unknown_ok and not bad_zero,
        f"bad={bad_zero[:8]} live={catalog.get('counts', {}).get('with_live_data')}",
    )
    check("relationship export has no coefficients", all(e.get("sensitivity_coefficient") is None for e in rel.get("edges") or []))
    # at least one mapped official series should have produced live data after a successful build
    live = catalog.get("counts", {}).get("with_live_data") or 0
    check("at least one variable has live official data after ingest", live >= 1, f"with_live_data={live}")
    # source and publication dates present on a live variable
    live_vars = [v for v in vars_ if v.get("has_live_data") and v.get("latest")]
    if live_vars:
        lt = live_vars[0]["latest"]
        check(
            "live observations expose observation_date and publication_date",
            bool(lt.get("observation_date")) and bool(lt.get("publication_date")),
            f"{live_vars[0]['id']} obs={lt.get('observation_date')} pub={lt.get('publication_date')}",
        )
    raw = ROOT / "data" / "raw"
    check("raw source snapshots are stored separately from transformed data", raw.exists() and any(raw.rglob("*")), f"raw={raw}")
    db = ROOT / "data" / "econ.sqlite"
    if db.exists():
        cx = sqlite3.connect(db)
        tables = {r[0] for r in cx.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        expected = {
            "variable_master", "data_sources", "source_series_mapping", "observations",
            "relationship_edges", "industry_master", "business_model_master",
            "industry_sensitivity", "business_model_sensitivity", "economic_events",
            "event_variable_links", "scenario_runs", "scenario_results",
            "prediction_ledger", "validation_outcomes", "evidence_registry",
        }
        check("built SQLite database contains all 16 tables", expected.issubset(tables), f"missing={sorted(expected-tables)}")
        n_var = cx.execute("SELECT COUNT(*) FROM variable_master").fetchone()[0]
        n_obs = cx.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
        n_null_as_zero = cx.execute(
            "SELECT COUNT(*) FROM observations WHERE is_missing=1 AND value=0"
        ).fetchone()[0]
        check("built store has 120 variables", n_var == 120, f"n={n_var}")
        check("built store has official observations", n_obs >= 1, f"n={n_obs}")
        check("no missing row in the built store is filled with zero", n_null_as_zero == 0, f"n={n_null_as_zero}")
        cx.close()


def test_workflow_schedule():
    wf = (ROOT / ".github" / "workflows" / "refresh.yml").read_text()
    check(
        "GitHub Actions refresh is scheduled at 07:17 IST (cron 47 1 * * *)",
        "47 1 * * *" in wf and "07:17" in wf,
    )


def main() -> int:
    test_unique_canonical_ids()
    test_many_series_per_variable()
    test_relationship_edges()
    test_sixteen_tables()
    test_revision_preserves_old_vintage()
    test_missing_never_zero_filled()
    test_observations_preserve_source_and_dates()
    test_yaml_admin_without_code_changes()
    test_workflow_schedule()
    test_api_shapes_and_unknown()
    print()
    print(f"{len(PASS)} passed, {len(FAIL)} failed")
    for name, detail in FAIL:
        print(f"  FAIL: {name} — {detail}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
