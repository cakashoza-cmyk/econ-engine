"""Build the Economic Intelligence Engine store and static JSON APIs.
Official sources only. Missing values stay missing. Revisions are appended, never overwritten.
"""
from __future__ import annotations

import hashlib, json, sqlite3, sys, traceback
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

import fetchers as F

ROOT = Path(__file__).resolve().parent.parent
CFG = ROOT / "config"
DATA = ROOT / "data"
RAW = DATA / "raw"
API = ROOT / "api" / "v1"
DB = DATA / "econ.sqlite"
SCHEMA = ROOT / "schema" / "schema.sql"
IST = timezone(timedelta(hours=5, minutes=30))
STALE_DAYS = dict(daily=10, weekly=16, monthly=45, quarterly=150, annual=450, event=None, unknown=None)

FAMILY_NAME = dict(ENE="Energy", COM="Commodities", LAB="Labour", CAP="Capital and credit",
                   DEM="Demand", IND="Industry", LOG="Logistics", TRA="Trade and currency",
                   TEC="Technology", GOV="Government", FIN="Financial conditions", ENV="Environment")


def now_ist() -> datetime:
    return datetime.now(IST)


def iso(ts) -> str:
    return pd.Timestamp(ts).strftime("%Y-%m-%d")


def load_yaml(name: str):
    return yaml.safe_load((CFG / name).read_text())


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    cx = sqlite3.connect(DB)
    cx.row_factory = sqlite3.Row
    cx.execute("PRAGMA foreign_keys = ON")
    cx.executescript(SCHEMA.read_text())
    return cx


def upsert_config(cx: sqlite3.Connection, stamp: str) -> None:
    vars_doc = load_yaml("variables.yaml")
    src_doc = load_yaml("sources.yaml")
    ser_doc = load_yaml("series_map.yaml")
    rel_doc = load_yaml("relationships.yaml")
    # Config is replaced by INSERT OR REPLACE so observation foreign keys are never broken.
    for v in vars_doc["variables"]:
        cx.execute(
            """INSERT OR REPLACE INTO variable_master(
                 variable_id,name,family,definition,economic_meaning,unit,measurement_frequency,
                 geographic_applicability,product_or_grade,data_availability,data_reliability,
                 update_frequency,transformation_method,historical_coverage,is_proxy,
                 proxy_of_variable_id,aliases,version,effective_from,retired_on,last_updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (v["id"], v["name"], v["family"], v["definition"], v["economic_meaning"], v["unit"],
             v["measurement_frequency"], v["geographic_applicability"], v.get("product_or_grade") or "",
             v["data_availability"], v["data_reliability"], v["update_frequency"], v["transformation_method"],
             v["historical_coverage"], 1 if v.get("is_proxy") else 0, None,
             json.dumps(v.get("aliases") or []), v.get("version") or 1,
             v.get("effective_from") or stamp[:10], v.get("retired_on"), stamp))
    for s in src_doc["sources"]:
        cx.execute(
            """INSERT OR REPLACE INTO data_sources(source_id,institution,dataset_name,homepage_url,endpoint_url,
                 access_method,licence_or_terms,machine_readable,notes,last_successful_pull,last_updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (s["id"], s["institution"], s["dataset_name"], s.get("homepage_url") or "",
             s.get("endpoint_url") or "", s.get("access_method") or "", s.get("licence_or_terms") or "",
             1 if s.get("machine_readable") else 0, s.get("notes") or "", None, stamp))
    for s in ser_doc["series"]:
        cx.execute(
            """INSERT OR REPLACE INTO source_series_mapping(
                 source_series_id,variable_id,source_id,series_identifier,series_name,unit_native,
                 frequency,geography,product_or_grade,is_primary,is_proxy,transformation_to_canonical,
                 ingest_adapter,ingest_key,start_date,end_date,status,last_updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (s["id"], s["variable_id"], s["source_id"], s.get("series_identifier"), s["series_name"],
             s["unit_native"], s["frequency"], s.get("geography") or "", s.get("product_or_grade") or "",
             1 if s.get("is_primary") else 0, 1 if s.get("is_proxy") else 0,
             s.get("transformation_to_canonical") or "", s.get("ingest_adapter") or "none",
             s.get("ingest_key") or "", s.get("start_date"), s.get("end_date"), s.get("status") or "active", stamp))
    cx.execute("DELETE FROM relationship_edges")
    for e in rel_doc["edges"]:
        cx.execute(
            """INSERT INTO relationship_edges(
                 edge_id,source_variable_id,dest_variable_id,direction,mechanism,strength,
                 sensitivity_coefficient,coefficient_method,time_lag_min_days,time_lag_max_days,
                 lag_label,geography,conditions_json,classification,network,evidence_class,
                 confidence,validation_status,source_reference,version,effective_from,retired_on,last_updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (e["edge_id"], e["source_variable_id"], e["dest_variable_id"], e["direction"], e["mechanism"],
             e["strength"], e.get("sensitivity_coefficient"), e.get("coefficient_method"),
             e.get("time_lag_min_days"), e.get("time_lag_max_days"), e.get("lag_label"),
             e.get("geography") or "", json.dumps(e.get("conditions") or []), e.get("classification"),
             e.get("network"), e["evidence_class"], e["confidence"], e["validation_status"],
             e.get("source_reference") or "", e.get("version") or 1, e.get("effective_from") or stamp[:10],
             e.get("retired_on"), stamp))
    cx.commit()


def write_raw(pull_date: str, source_id: str, filename: str, data, text=False) -> str:
    d = RAW / pull_date / source_id
    d.mkdir(parents=True, exist_ok=True)
    p = d / filename
    if text:
        p.write_text(data if isinstance(data, str) else json.dumps(data, indent=0, default=str), encoding="utf-8")
    else:
        p.write_bytes(data)
    return str(p.relative_to(ROOT))


def obs_id(series_id: str, obs_date: str, pub_date: str, rev: int) -> str:
    raw = f"{series_id}|{obs_date}|{pub_date}|r{rev}"
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def latest_revision(cx, series_id, obs_date, geography, product) -> sqlite3.Row | None:
    return cx.execute(
        """SELECT * FROM observations
           WHERE source_series_id=? AND observation_date=? AND geography=? AND product_or_grade=?
           ORDER BY revision_no DESC LIMIT 1""",
        (series_id, obs_date, geography, product),
    ).fetchone()


def existing_row(cx, series_id, obs_date, pub_date, geography, product, rev) -> sqlite3.Row | None:
    return cx.execute(
        """SELECT * FROM observations
           WHERE source_series_id=? AND observation_date=? AND publication_date=?
             AND geography=? AND product_or_grade=? AND revision_no=?""",
        (series_id, obs_date, pub_date, geography, product, rev),
    ).fetchone()


def append_point(cx, *, series, variable_id, obs_date, pub_date, pulled_at, value, unit, unit_native,
                 raw_pointer, source_reference, quality_extra=None, frequency=None, geography=None, product=None):
    """Append-only insert. If this vintage already exists, do nothing.
    If the latest revision has a different value, insert a new revision.
    Never UPDATE value."""
    geography = geography if geography is not None else (series["geography"] or "")
    product = product if product is not None else (series["product_or_grade"] or "")
    frequency = frequency or series["frequency"]
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        # missing: store a flagged row only if none exists yet for this date
        prev = latest_revision(cx, series["source_series_id"], obs_date, geography, product)
        if prev:
            return "skip"
        oid = obs_id(series["source_series_id"], obs_date, pub_date, 1)
        flags = ",".join(["missing"] + ([quality_extra] if quality_extra else []))
        cx.execute(
            """INSERT INTO observations(
                 observation_id,variable_id,source_series_id,observation_date,publication_date,pulled_at,
                 geography,product_or_grade,value,value_text,unit,unit_native,value_native,frequency,
                 revision_no,revision_status,supersedes_id,is_missing,quality_flag,source_reference,
                 raw_pointer,last_updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (oid, variable_id, series["source_series_id"], obs_date, pub_date, pulled_at, geography, product,
             None, "Unknown", unit, unit_native, None, frequency, 1, "first_release", None, 1, flags,
             source_reference, raw_pointer, pulled_at))
        return "missing"
    prev = latest_revision(cx, series["source_series_id"], obs_date, geography, product)
    if prev is None:
        oid = obs_id(series["source_series_id"], obs_date, pub_date, 1)
        if existing_row(cx, series["source_series_id"], obs_date, pub_date, geography, product, 1):
            return "skip"
        flags = quality_extra or "ok"
        cx.execute(
            """INSERT INTO observations(
                 observation_id,variable_id,source_series_id,observation_date,publication_date,pulled_at,
                 geography,product_or_grade,value,value_text,unit,unit_native,value_native,frequency,
                 revision_no,revision_status,supersedes_id,is_missing,quality_flag,source_reference,
                 raw_pointer,last_updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (oid, variable_id, series["source_series_id"], obs_date, pub_date, pulled_at, geography, product,
             float(value), None, unit, unit_native, float(value), frequency, 1, "first_release", None, 0,
             flags, source_reference, raw_pointer, pulled_at))
        return "insert"
    # same value (tolerance for float) — keep the existing vintage
    if prev["value"] is not None and abs(float(prev["value"]) - float(value)) < 1e-9:
        return "skip"
    # value changed: append a revision, never overwrite
    rev = int(prev["revision_no"]) + 1
    # if this exact key already exists, skip
    if existing_row(cx, series["source_series_id"], obs_date, pub_date, geography, product, rev):
        return "skip"
    oid = obs_id(series["source_series_id"], obs_date, pub_date, rev)
    flags = ",".join([f for f in ("ok", quality_extra) if f])
    cx.execute(
        """INSERT INTO observations(
             observation_id,variable_id,source_series_id,observation_date,publication_date,pulled_at,
             geography,product_or_grade,value,value_text,unit,unit_native,value_native,frequency,
             revision_no,revision_status,supersedes_id,is_missing,quality_flag,source_reference,
             raw_pointer,last_updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (oid, variable_id, series["source_series_id"], obs_date, pub_date, pulled_at, geography, product,
         float(value), None, unit, unit_native, float(value), frequency, rev, "revised", prev["observation_id"], 0,
         flags, source_reference, raw_pointer, pulled_at))
    return "revise"


def store_series(cx, series, s: pd.Series, *, pulled_at, raw_pointer, source_reference, unit, quality_extra="publication_date_unknown"):
    """Store a pandas Series. Official publication dates are usually Unknown for these APIs;
    publication_date is set to the pull date and quality_flag records that fact. Never invent a release calendar."""
    if series["frequency"] in ("monthly", "quarterly", "annual"):
        # represent each period by its end date
        idx = [F.to_month_end(i) if series["frequency"] == "monthly" else F.period_end(i) for i in s.index]
        s = pd.Series(list(s.values), index=idx)
        # if daily accidentally passed for a monthly map, take month-end last
        if series["frequency"] == "monthly":
            s = s.groupby(s.index).last()
    else:
        s = pd.Series({F.period_end(i): v for i, v in s.items()})
        s = s.groupby(s.index).last()
    n_ins = n_rev = n_skip = 0
    pub = pulled_at[:10]
    for ts, val in s.items():
        r = append_point(
            cx, series=series, variable_id=series["variable_id"], obs_date=iso(ts), pub_date=pub,
            pulled_at=pulled_at, value=val, unit=unit, unit_native=series["unit_native"],
            raw_pointer=raw_pointer, source_reference=source_reference, quality_extra=quality_extra,
            frequency=series["frequency"], geography=series["geography"] or "",
            product=series["product_or_grade"] or "")
        if r == "insert":
            n_ins += 1
        elif r == "revise":
            n_rev += 1
        else:
            n_skip += 1
    return dict(inserted=n_ins, revised=n_rev, skipped=n_skip, points=int(s.dropna().shape[0]))


def flag_quality(cx, today: str) -> None:
    """Flag stale (by frequency) and outlier (4-sd of own changes) on the latest revision of each date.
    Flags are added on a clone of the quality_flag text only for the latest revision row of the latest date,
    by inserting nothing — we may UPDATE quality_flag (not value) of already-written rows, or compute at export.
    To keep the vintage rule strict, quality is computed at export time, not by rewriting history.
    This function is a no-op placeholder documented in export."""
    return


def series_frame(cx, source_series_id: str, as_of_publication: str | None = None) -> pd.DataFrame:
    q = """SELECT * FROM observations WHERE source_series_id=? AND is_missing=0 AND value IS NOT NULL"""
    args = [source_series_id]
    if as_of_publication:
        q += " AND publication_date<=?"
        args.append(as_of_publication)
    rows = cx.execute(q, args).fetchall()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])
    df = df.sort_values(["observation_date", "publication_date", "revision_no"])
    latest = df.groupby("observation_date", as_index=False).tail(1)
    return latest


def is_stale(frequency: str, last_obs: str, today: str) -> bool:
    days = STALE_DAYS.get(frequency)
    if not days or not last_obs:
        return False
    return (pd.Timestamp(today) - pd.Timestamp(last_obs)).days > days


def outlier_dates(df: pd.DataFrame) -> set[str]:
    if df is None or df.empty or len(df) < 24:
        return set()
    v = df.sort_values("observation_date")["value"].astype(float)
    ch = v.diff().dropna()
    sd = float(ch.std())
    if sd <= 0 or not np.isfinite(sd):
        return set()
    dates = df.sort_values("observation_date")["observation_date"].tolist()
    out = set()
    for i in range(1, len(v)):
        if abs(float(v.iloc[i]) - float(v.iloc[i - 1])) > 4 * sd:
            out.add(dates[i])
    return out


def ingest(cx, pulled_at: str, errors: dict) -> dict:
    pull_date = pulled_at[:10]
    series_rows = [dict(r) for r in cx.execute("SELECT * FROM source_series_mapping WHERE status='active'").fetchall()]
    by_adapter = defaultdict(list)
    for s in series_rows:
        by_adapter[s["ingest_adapter"] or "none"].append(s)
    stats = {}

    def mark_source(source_id, ok=True):
        if ok:
            cx.execute("UPDATE data_sources SET last_successful_pull=? WHERE source_id=?", (pulled_at, source_id))

    # Pink Sheet once
    if by_adapter.get("pink_sheet"):
        try:
            pink, url, blob = F.pink_sheet()
            ptr = write_raw(pull_date, "WB-PINK", "CMO-Historical-Data-Monthly.xlsx", blob)
            write_raw(pull_date, "WB-PINK", "columns.json", sorted(pink.keys()), text=True)
            mark_source("WB-PINK")
            F.log(f"ok pink_sheet {len(pink)} columns from {url}")
            for s in by_adapter["pink_sheet"]:
                key = s["ingest_key"]
                if key not in pink:
                    errors[s["source_series_id"]] = f"Pink Sheet column not found: {key}"
                    F.log("FAIL " + errors[s["source_series_id"]])
                    continue
                stats[s["source_series_id"]] = store_series(
                    cx, s, pink[key], pulled_at=pulled_at, raw_pointer=ptr,
                    source_reference=f"World Bank Pink Sheet monthly, column '{key}', {url}",
                    unit=s["unit_native"])
        except Exception as e:
            errors["pink_sheet"] = f"{type(e).__name__}: {e}"[:300]
            F.log("FAIL pink_sheet: " + errors["pink_sheet"])

    if by_adapter.get("fred"):
        for s in by_adapter["fred"]:
            try:
                ser = F.fred(s["ingest_key"])
                # store a compact csv of the official file
                csv_txt = "date,value\n" + "\n".join(f"{iso(i)},{v}" for i, v in ser.items())
                ptr = write_raw(pull_date, "FRED", f"{s['ingest_key']}.csv", csv_txt, text=True)
                mark_source("FRED")
                # monthly maps of a daily series: last observation in the month
                use = ser
                if s["frequency"] == "monthly" and _likely_daily(ser):
                    use = ser.resample("ME").last().dropna()
                    use.index = [F.to_month_end(i) for i in use.index]
                stats[s["source_series_id"]] = store_series(
                    cx, s, use, pulled_at=pulled_at, raw_pointer=ptr,
                    source_reference=f"FRED {s['ingest_key']} https://fred.stlouisfed.org/series/{s['ingest_key']}",
                    unit=s["unit_native"])
                F.log(f"ok fred {s['ingest_key']} n={len(use)}")
            except Exception as e:
                errors[s["source_series_id"]] = f"{type(e).__name__}: {e}"[:300]
                F.log("FAIL fred " + s["ingest_key"] + ": " + errors[s["source_series_id"]])

    if by_adapter.get("bis_policy"):
        for s in by_adapter["bis_policy"]:
            try:
                ser = F.bis_india_policy()
                csv_txt = "date,value\n" + "\n".join(f"{iso(i)},{v}" for i, v in ser.items())
                ptr = write_raw(pull_date, "BIS-CBPOL", "D.IN.csv", csv_txt, text=True)
                mark_source("BIS-CBPOL")
                stats[s["source_series_id"]] = store_series(
                    cx, s, ser, pulled_at=pulled_at, raw_pointer=ptr,
                    source_reference="BIS WS_CBPOL D.IN (RBI repo)",
                    unit=s["unit_native"])
                F.log(f"ok bis_policy n={len(ser)}")
            except Exception as e:
                errors[s["source_series_id"]] = f"{type(e).__name__}: {e}"[:300]
                F.log("FAIL bis_policy: " + errors[s["source_series_id"]])

    if by_adapter.get("oecd_cpi"):
        for s in by_adapter["oecd_cpi"]:
            try:
                ser = F.oecd_india_cpi()
                csv_txt = "date,value\n" + "\n".join(f"{iso(i)},{v}" for i, v in ser.items())
                ptr = write_raw(pull_date, "OECD-PRICES", "india_cpi_yoy.csv", csv_txt, text=True)
                mark_source("OECD-PRICES")
                stats[s["source_series_id"]] = store_series(
                    cx, s, ser, pulled_at=pulled_at, raw_pointer=ptr,
                    source_reference="OECD Prices, India CPI all-items % y/y (from MoSPI)",
                    unit=s["unit_native"])
                F.log(f"ok oecd_cpi n={len(ser)}")
            except Exception as e:
                errors[s["source_series_id"]] = f"{type(e).__name__}: {e}"[:300]
                F.log("FAIL oecd_cpi: " + errors[s["source_series_id"]])

    if by_adapter.get("wpi_item"):
        try:
            keys = [s["ingest_key"] for s in by_adapter["wpi_item"]]
            groups = sorted({k.split("|")[0] for k in keys})
            cache: dict[str, dict[str, float]] = {}
            nowy = now_ist().year
            for g in groups:
                for y in range(2023, nowy + 1):
                    try:
                        rows = F.wpi_year("2022-23", g, y)
                        matched = F.wpi_match(rows, "2022-23")
                        for k, d in matched.items():
                            if k in keys:
                                cache.setdefault(k, {}).update(d)
                        F.log(f"ok wpi group={g} year={y} keys={len(matched)}")
                    except Exception as e:
                        errors[f"wpi_{g}_{y}"] = f"{type(e).__name__}: {e}"[:300]
                        F.log("FAIL wpi " + errors[f"wpi_{g}_{y}"])
            ptr = write_raw(pull_date, "MOSPI-WPI", "wpi_2022-23_items.json", cache, text=True)
            mark_source("MOSPI-WPI")
            for s in by_adapter["wpi_item"]:
                d = cache.get(s["ingest_key"]) or {}
                if not d:
                    errors[s["source_series_id"]] = f"WPI item not returned: {s['ingest_key']}"
                    F.log("FAIL " + errors[s["source_series_id"]])
                    continue
                ser = F.wpi_dict_to_series(d)
                stats[s["source_series_id"]] = store_series(
                    cx, s, ser, pulled_at=pulled_at, raw_pointer=ptr,
                    source_reference=f"OEA WPI via MoSPI API, item '{s['ingest_key']}', base 2022-23",
                    unit=s["unit_native"])
        except Exception as e:
            errors["wpi_item"] = f"{type(e).__name__}: {e}"[:300]
            F.log("FAIL wpi_item: " + errors["wpi_item"])

    if by_adapter.get("iip"):
        for s in by_adapter["iip"]:
            try:
                cat = s["ingest_key"] or "General"
                nowy = now_ist().year
                payload = {}
                # current base from 2024; previous base retained for history
                for base, years in (("2011-12", range(2013, 2025)), ("2022-23", range(2024, nowy + 1))):
                    for y in years:
                        try:
                            part = F.iip_year(base, y, cat)
                            for k, rec in part.items():
                                # prefer later base when both exist from Apr 2024
                                rec = dict(rec, base=base)
                                if k in payload and payload[k].get("base") == "2022-23" and base == "2011-12":
                                    continue
                                if k >= "2024-04" and base == "2011-12":
                                    continue
                                payload[k] = rec
                        except Exception as e:
                            errors[f"iip_{base}_{y}"] = f"{type(e).__name__}: {e}"[:200]
                            F.log("FAIL iip " + errors[f"iip_{base}_{y}"])
                ptr = write_raw(pull_date, "MOSPI-IIP", f"iip_{cat}.json", payload, text=True)
                mark_source("MOSPI-IIP")
                # Split into series by official field so index and growth are not mixed silently.
                fields = {payload[k]["field"] for k in payload}
                # Prefer index if present; otherwise store the official growth field, labelled.
                prefer = "index_value" if "index_value" in fields or "index" in fields or "iip_index" in fields else next(iter(fields))
                use = {k: rec for k, rec in payload.items() if rec["field"] == prefer or (
                    prefer == "index_value" and rec["field"] in ("index_value", "index", "iip_index"))}
                ser = F.wpi_dict_to_series({k: rec["value"] for k, rec in use.items()})
                unit = "index" if prefer in ("index_value", "index", "iip_index") else "percent y/y (official growth_rate field)"
                stats[s["source_series_id"]] = store_series(
                    cx, s, ser, pulled_at=pulled_at, raw_pointer=ptr,
                    source_reference=f"MoSPI IIP {cat}, official field '{prefer}'",
                    unit=unit)
                F.log(f"ok iip field={prefer} n={len(ser)}")
            except Exception as e:
                errors[s["source_series_id"]] = f"{type(e).__name__}: {e}"[:300]
                F.log("FAIL iip: " + errors[s["source_series_id"]])

    if by_adapter.get("ppac_icb"):
        for s in by_adapter["ppac_icb"]:
            try:
                ser, url, note = F.try_ppac_icb()
                ptr = write_raw(pull_date, "PPAC", "icb.csv",
                                "date,value\n" + "\n".join(f"{iso(i)},{v}" for i, v in ser.items()), text=True)
                mark_source("PPAC")
                stats[s["source_series_id"]] = store_series(
                    cx, s, ser, pulled_at=pulled_at, raw_pointer=ptr,
                    source_reference=f"PPAC Indian Basket {url}",
                    unit=s["unit_native"])
            except Exception as e:
                errors[s["source_series_id"]] = f"{type(e).__name__}: {e}"[:300]
                F.log("FAIL ppac_icb: " + errors[s["source_series_id"]])

    cx.commit()
    return stats


def _likely_daily(s: pd.Series) -> bool:
    if len(s) < 3:
        return False
    gaps = pd.Series(s.index).diff().dt.days.dropna()
    return float(gaps.median()) <= 4


def primary_series_id(cx, variable_id: str) -> str | None:
    row = cx.execute(
        """SELECT source_series_id FROM source_series_mapping
           WHERE variable_id=? AND status='active'
           ORDER BY is_primary DESC, source_series_id LIMIT 1""",
        (variable_id,),
    ).fetchone()
    return row["source_series_id"] if row else None


def export(cx, pulled_at: str, errors: dict, ingest_stats: dict) -> None:
    today = pulled_at[:10]
    API.mkdir(parents=True, exist_ok=True)
    (API / "variables").mkdir(exist_ok=True)
    (API / "observations").mkdir(exist_ok=True)
    (API / "graph").mkdir(exist_ok=True)

    variables = [dict(r) for r in cx.execute("SELECT * FROM variable_master ORDER BY variable_id").fetchall()]
    series = [dict(r) for r in cx.execute("SELECT * FROM source_series_mapping ORDER BY source_series_id").fetchall()]
    sources = [dict(r) for r in cx.execute("SELECT * FROM data_sources ORDER BY source_id").fetchall()]
    edges = [dict(r) for r in cx.execute("SELECT * FROM relationship_edges ORDER BY edge_id").fetchall()]
    series_by_var = defaultdict(list)
    for s in series:
        series_by_var[s["variable_id"]].append(s)

    # precompute latest + history per series
    series_payload = {}
    for s in series:
        df = series_frame(cx, s["source_series_id"])
        outs = outlier_dates(df)
        hist = []
        latest = None
        if not df.empty:
            df = df.sort_values("observation_date")
            for rec in df.itertuples(index=False):
                flags = [f for f in (rec.quality_flag or "").split(",") if f]
                if rec.observation_date in outs and "outlier" not in flags:
                    flags.append("outlier")
                pt = dict(
                    observation_date=rec.observation_date,
                    publication_date=rec.publication_date,
                    revision_no=int(rec.revision_no),
                    revision_status=rec.revision_status,
                    value=None if rec.value is None else round(float(rec.value), 6),
                    unit=rec.unit,
                    quality_flag=",".join(flags) if flags else "ok",
                    is_missing=int(rec.is_missing),
                )
                hist.append(pt)
            latest = hist[-1]
            last = latest["observation_date"]
            if is_stale(s["frequency"], last, today):
                latest = dict(latest, quality_flag=(latest["quality_flag"] + ",stale").strip(","))
                hist[-1] = latest
        series_payload[s["source_series_id"]] = dict(
            meta=s, history=hist, latest=latest,
            stale=bool(latest and "stale" in (latest.get("quality_flag") or "")),
            n=len(hist),
        )

    def latest_for_var(vid: str):
        # prefer primary series that has data
        cands = sorted(series_by_var[vid], key=lambda s: (0 if s["is_primary"] else 1, s["source_series_id"]))
        chosen = None
        for s in cands:
            payload = series_payload.get(s["source_series_id"])
            if payload and payload["latest"] and payload["latest"]["value"] is not None:
                chosen = s
                break
        if chosen is None and cands:
            chosen = cands[0]
        if chosen is None:
            return None, None
        return chosen, series_payload[chosen["source_series_id"]]

    # graph adjacency
    up = defaultdict(list)
    down = defaultdict(list)
    for e in edges:
        down[e["source_variable_id"]].append(e)
        up[e["dest_variable_id"]].append(e)

    var_summaries = []
    live_ids = []
    for v in variables:
        srow, payload = latest_for_var(v["variable_id"])
        latest = payload["latest"] if payload else None
        has_live = bool(latest and latest.get("value") is not None)
        if has_live:
            live_ids.append(v["variable_id"])
        summary = dict(
            id=v["variable_id"],
            name=v["name"],
            family=v["family"],
            family_name=FAMILY_NAME.get(v["family"], v["family"]),
            unit=v["unit"],
            data_availability=v["data_availability"],
            is_proxy=bool(v["is_proxy"]),
            aliases=json.loads(v["aliases"] or "[]"),
            has_live_data=has_live,
            latest=latest,
            primary_series_id=srow["source_series_id"] if srow else None,
            n_series=len(series_by_var[v["variable_id"]]),
            upstream=[e["source_variable_id"] for e in up[v["variable_id"]]],
            downstream=[e["dest_variable_id"] for e in down[v["variable_id"]]],
        )
        var_summaries.append(summary)

        hist = payload["history"] if payload else []
        detail = dict(
            example=False,
            variable={k: v[k] for k in v.keys()},
            aliases=json.loads(v["aliases"] or "[]"),
            series=[series_payload[s["source_series_id"]]["meta"] | dict(
                n=series_payload[s["source_series_id"]]["n"],
                latest=series_payload[s["source_series_id"]]["latest"],
            ) for s in series_by_var[v["variable_id"]]],
            latest=latest,
            history=hist,
            upstream=[_edge_public(e, variables) for e in up[v["variable_id"]]],
            downstream=[_edge_public(e, variables) for e in down[v["variable_id"]]],
            gaps=_gaps_for(v, has_live),
        )
        (API / "variables" / f"{v['variable_id']}.json").write_text(json.dumps(detail, indent=0, ensure_ascii=False), encoding="utf-8")
        (API / "observations" / f"{v['variable_id']}.json").write_text(json.dumps(dict(
            example=False,
            variable_id=v["variable_id"],
            as_of_publication=None,
            note="All stored vintages, latest revision per observation_date. Missing official publication dates are flagged publication_date_unknown; the pull date is stored as publication_date.",
            points=hist,
        ), indent=0, ensure_ascii=False), encoding="utf-8")
        (API / "graph" / f"{v['variable_id']}.json").write_text(json.dumps(_graph_payload(v["variable_id"], edges, variables), indent=0, ensure_ascii=False), encoding="utf-8")

    counts = dict(
        variables=len(variables),
        available_verified=sum(1 for v in variables if v["data_availability"] == "available_verified"),
        available_unverified=sum(1 for v in variables if v["data_availability"] == "available_unverified"),
        proxy_only=sum(1 for v in variables if v["data_availability"] == "proxy_only"),
        unknown=sum(1 for v in variables if v["data_availability"] == "unknown"),
        with_live_data=len(live_ids),
        series=len(series),
        edges=len(edges),
    )
    meta = dict(
        generated_ist=pulled_at,
        schema_version="1.0",
        method_version=1,
        counts=counts,
        errors=errors,
        ingest_stats=ingest_stats,
        vintage_rule="observation_date and publication_date are stored separately; revisions are appended and never overwrite a prior row",
        note="Educational economic-research tool. Official sources only. Unknown is shown as Unknown, never as zero. No buy or sell calls.",
    )
    (API / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    (API / "variables.json").write_text(json.dumps(dict(meta=meta, variables=var_summaries), indent=0, ensure_ascii=False), encoding="utf-8")
    (API / "sources.json").write_text(json.dumps(dict(generated_ist=pulled_at, sources=sources), indent=2, ensure_ascii=False), encoding="utf-8")
    (API / "relationships.json").write_text(json.dumps(dict(
        generated_ist=pulled_at,
        note="All edges have validation_status=pending in Sprint 1. No coefficients are stored.",
        edges=[_edge_public(e, variables) for e in edges],
    ), indent=0, ensure_ascii=False), encoding="utf-8")
    # compact catalog for the page (no history)
    (API / "catalog.json").write_text(json.dumps(dict(generated_ist=pulled_at, counts=counts, variables=var_summaries), indent=0, ensure_ascii=False), encoding="utf-8")
    F.log(f"exported api/v1 counts={counts}")


def _edge_public(e, variables) -> dict:
    names = {v["variable_id"]: v["name"] for v in variables} if variables and isinstance(variables[0], dict) else {}
    cond = e.get("conditions_json")
    if isinstance(cond, str):
        try:
            cond = json.loads(cond)
        except Exception:
            cond = [cond] if cond else []
    return dict(
        edge_id=e["edge_id"],
        source_variable_id=e["source_variable_id"],
        dest_variable_id=e["dest_variable_id"],
        source_name=names.get(e["source_variable_id"], e["source_variable_id"]),
        dest_name=names.get(e["dest_variable_id"], e["dest_variable_id"]),
        direction=e["direction"],
        mechanism=e["mechanism"],
        strength=e["strength"],
        sensitivity_coefficient=e.get("sensitivity_coefficient"),
        lag_label=e.get("lag_label"),
        time_lag_min_days=e.get("time_lag_min_days"),
        time_lag_max_days=e.get("time_lag_max_days"),
        conditions=cond or [],
        classification=e.get("classification"),
        network=e.get("network"),
        evidence_class=e["evidence_class"],
        confidence=e["confidence"],
        validation_status=e["validation_status"],
        source_reference=e.get("source_reference") or e.get("source_reference"),
    )


def _gaps_for(v, has_live: bool) -> list[str]:
    gaps = []
    if v["data_availability"] == "unknown":
        gaps.append("No reliable public official series has been identified for this variable.")
    if v["data_availability"] == "proxy_only":
        gaps.append("Only a labelled proxy series exists; it is not the underlying construct.")
    if v["data_availability"] == "available_unverified":
        gaps.append("A candidate official series is named, but a Sprint 1 ingest has not been confirmed.")
    if v["data_availability"] == "available_verified" and not has_live:
        gaps.append("The official source is verified, but this build stored no live observation (the fetcher failed or the source is not machine-readable).")
    if not has_live:
        gaps.append("Current value is Unknown — not zero.")
    return gaps


def _graph_payload(origin: str, edges, variables, max_depth: int = 4) -> dict:
    names = {v["variable_id"]: v["name"] for v in variables}
    adj = defaultdict(list)
    for e in edges:
        adj[e["source_variable_id"]].append(e)
    paths = []
    feedback = []

    def walk(node, path_edges, seen, lag_min, lag_max):
        if len(path_edges) >= max_depth:
            return
        for e in adj.get(node, []):
            dest = e["dest_variable_id"]
            if dest in seen:
                feedback.append(dict(
                    cycle=[*seen, dest],
                    closing_edge=e["edge_id"],
                    note="Feedback loop stopped; the edge is not expanded further.",
                ))
                continue
            new_edges = path_edges + [e]
            amin = lag_min + (e.get("time_lag_min_days") or 0)
            amax = lag_max + (e.get("time_lag_max_days") or 0)
            paths.append(dict(
                edges=[x["edge_id"] for x in new_edges],
                nodes=[origin] + [x["dest_variable_id"] for x in new_edges],
                names=[names.get(origin, origin)] + [names.get(x["dest_variable_id"], x["dest_variable_id"]) for x in new_edges],
                directions=[x["direction"] for x in new_edges],
                accumulated_lag_label=f"{amin}-{amax} days" if (amin or amax) else (new_edges[-1].get("lag_label") or ""),
                destination=dest,
                destination_name=names.get(dest, dest),
                direction=new_edges[-1]["direction"],
                qualitative_strength=new_edges[-1]["strength"],
                evidence_class=new_edges[-1]["evidence_class"],
                conditions_applied=(lambda acc: [c for x in new_edges for c in (
                    json.loads(x["conditions_json"]) if isinstance(x.get("conditions_json"), str) and (x["conditions_json"] or "").startswith("[")
                    else ([x.get("conditions_json")] if x.get("conditions_json") else [])
                )])([]),
                overlap_group=new_edges[-1].get("network"),
            ))
            walk(dest, new_edges, seen | {dest}, amin, amax)

    walk(origin, [], {origin}, 0, 0)
    # combined impact: max ordinal within overlap group, never a sum
    order = {"unvalidated": 0, "low": 1, "medium": 2, "high": 3}
    combined = None
    if paths:
        best = max(paths, key=lambda p: order.get(p["qualitative_strength"], 0))
        combined = dict(
            method="max_ordinal_within_overlap_group",
            score=best["qualitative_strength"],
            numeric_coefficient=None,
            note="Qualitative only. Overlapping paths are not added together.",
        )
    return dict(
        example=False,
        from_variable=origin,
        from_name=names.get(origin, origin),
        paths=paths,
        combined_impact=combined,
        feedback_loops=feedback,
        skipped_edges=[],
    )


def main() -> int:
    pulled_at = now_ist().strftime("%Y-%m-%d %H:%M")
    F.log(f"build start {pulled_at} IST")
    errors = {}
    cx = connect()
    upsert_config(cx, pulled_at)
    F.log("config loaded")
    stats = ingest(cx, pulled_at, errors)
    export(cx, pulled_at, errors, stats)
    n_obs = cx.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    n_rev = cx.execute("SELECT COUNT(*) FROM observations WHERE revision_no>1").fetchone()[0]
    F.log(f"observations={n_obs} revisions={n_rev} errors={len(errors)}")
    cx.close()
    (DATA / "last_build.json").write_text(json.dumps(dict(generated_ist=pulled_at, errors=errors, stats=stats, observations=n_obs), indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
