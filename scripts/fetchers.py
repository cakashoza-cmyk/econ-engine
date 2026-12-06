"""Official-source fetchers for the Economic Intelligence Engine.
Adapted from the Macro Core public fetchers (read-only copy of approach, not a modification of that repo).
No API keys, no unofficial quote feeds, no invented values."""
from __future__ import annotations

import csv, io, json, re, time, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))
UA = {"User-Agent": "Economic Intelligence Engine data refresh; github.com/cakashoza-cmyk/econ-engine"}
WB_PAGE = "https://www.worldbank.org/en/research/commodity-markets"
WB_FALLBACK = "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/CMO-Historical-Data-Monthly.xlsx"
MON = {m: i for i, m in enumerate(
    ["January","February","March","April","May","June","July","August","September","October","November","December"], 1)}
# MoSPI API also uses short month names in some payloads
MON.update({m[:3]: i for m, i in list(MON.items())})
MON.update({str(i): i for i in range(1, 13)})
MON.update({f"{i:02d}": i for i in range(1, 13)})


def log(msg: str) -> None:
    print(msg, flush=True)


def get(url: str, headers=None, timeout=60, tries=3) -> bytes:
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:
            last = e
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))
    raise last


def period_end(ts) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    if getattr(t, "tzinfo", None) is not None:
        t = t.tz_localize(None) if t.tzinfo is None else t.tz_convert(None)
    return t.normalize()


def to_month_end(ts) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    return pd.Period(t, "M").to_timestamp(how="end").normalize()


def fred(sid: str) -> pd.Series:
    raw = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}").decode()
    rows = list(csv.reader(io.StringIO(raw)))
    s = pd.Series({pd.Timestamp(r[0]): float(r[1]) for r in rows[1:] if len(r) > 1 and r[1] not in (".", "")}).sort_index()
    if s.empty:
        raise ValueError("empty FRED series " + sid)
    return s


def bis_india_policy() -> pd.Series:
    u = "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/D.IN?startPeriod=2012-01-01&format=csv"
    rows = list(csv.DictReader(io.StringIO(get(u).decode())))
    s = pd.Series({pd.Timestamp(r["TIME_PERIOD"]): float(r["OBS_VALUE"]) for r in rows if r.get("OBS_VALUE")}).sort_index()
    if s.empty:
        raise ValueError("empty BIS India policy series")
    return s


def oecd_india_cpi() -> pd.Series:
    u = "https://sdmx.oecd.org/public/rest/data/OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0/IND.M.N.CPI.PA._T.N.GY?startPeriod=2013-01&format=csv"
    rows = list(csv.DictReader(io.StringIO(get(u).decode())))
    s = pd.Series({
        pd.Period(r["TIME_PERIOD"], "M").to_timestamp(how="end").normalize(): float(r["OBS_VALUE"])
        for r in rows if r.get("OBS_VALUE")
    }).sort_index()
    if s.empty:
        raise ValueError("empty OECD India CPI series")
    return s


def pink_sheet() -> tuple[dict[str, pd.Series], str, bytes]:
    """Return {column_name: monthly series}, resolved url, and raw xlsx bytes."""
    url = WB_FALLBACK
    try:
        page = get(WB_PAGE, timeout=45, tries=2).decode("utf-8", "ignore")
        found = re.findall(r"https://thedocs\.worldbank\.org[^\"']+CMO-Historical-Data-Monthly\.xlsx", page)
        if found:
            url = sorted(set(found))[-1]
    except Exception as e:
        log(f"WARN pink_sheet page: {type(e).__name__}: {e}"[:200])
    blob = get(url, timeout=120, tries=3)
    df = pd.read_excel(io.BytesIO(blob), "Monthly Prices", header=None)
    hdr = [str(h).strip() if isinstance(h, str) else h for h in df.iloc[4].tolist()]
    out: dict[str, pd.Series] = {}
    for i, h in enumerate(hdr):
        if not isinstance(h, str):
            continue
        name = re.sub(r"\s+", " ", h.replace("*", "")).strip()
        vals = {}
        for j in range(6, len(df)):
            p, v = df.iat[j, 0], df.iat[j, i]
            if isinstance(p, str) and re.match(r"^\d{4}M\d{2}$", p) and isinstance(v, (int, float)) and np.isfinite(v):
                vals[pd.Period(p.replace("M", "-"), "M").to_timestamp(how="end").normalize()] = float(v)
        if vals:
            out[name] = pd.Series(vals).sort_index()
    if not out:
        raise ValueError("Pink Sheet parsed no series")
    return out, url, blob


def _wpi_month(val) -> int:
    if val in MON:
        return MON[val]
    if isinstance(val, (int, float)) and 1 <= int(val) <= 12:
        return int(val)
    s = str(val).strip()
    if s in MON:
        return MON[s]
    raise KeyError(f"unrecognised WPI month {val!r}")


def wpi_year(base: str, group: str, year: int) -> list[dict]:
    def page(p: int):
        u = (f"https://api.mospi.gov.in/api/wpi/getWpiRecords?base_year={base}"
             f"&group_code={group}&year={year}&Format=JSON&limit=200&page={p}")
        for i in range(4):
            r = json.loads(get(u, timeout=90, tries=3))
            if "meta_data" in r or r.get("msg") == "No Data Found":
                return r
            time.sleep(3 * (i + 1))
        raise ValueError(f"WPI API bad reply {group} {year}: {str(r)[:120]}")
    r = page(1)
    rows = r.get("data") or []
    tp = (r.get("meta_data") or {}).get("totalPages", 1)
    for p in range(2, int(tp or 1) + 1):
        rr = page(p)
        rows += rr.get("data") or []
    for x in rows:
        x["_g"] = group
    return rows


def wpi_match(rows: list[dict], base: str) -> dict[str, dict[str, float]]:
    sg_f, ssg_f = ("sub_group", "sub_sub_group") if base == "2022-23" else ("subgroup", "sub_subgroup")
    out: dict[str, dict[str, float]] = {}
    for x in rows:
        v = x.get("index_value")
        it = x.get("item")
        if v in (None, "") or (x.get(sg_f) is None and it is None):
            continue
        if it is None and x.get(ssg_f) is not None:
            continue
        g = x.get("_g")
        k = f"{g}|{(x.get(sg_f) or '').lower()}|{(it or '').lower()}"
        try:
            mo = _wpi_month(x["month"])
            yr = int(x["year"])
        except Exception:
            continue
        out.setdefault(k, {})[f"{yr}-{mo:02d}"] = float(v)
    return out


def wpi_dict_to_series(d: dict[str, float]) -> pd.Series:
    if not d:
        return pd.Series(dtype=float)
    return pd.Series({pd.Period(k, "M").to_timestamp(how="end").normalize(): v for k, v in d.items()}).sort_index()


def iip_year(base: str, year: int, category: str = "General") -> dict[str, dict]:
    """Return {YYYY-MM: {value, field}} for official IIP rows."""
    u = (f"https://api.mospi.gov.in/api/iip/getIIPMonthly?base_year={base}"
         f"&year={year}&Format=JSON&limit=200&type={category}")
    r = json.loads(get(u, timeout=60, tries=3))
    out = {}
    for x in r.get("data") or []:
        cat = (x.get("category") or x.get("type") or "").strip()
        if category != "General" and cat and category.lower() not in cat.lower() and cat.lower() not in category.lower():
            continue
        if category == "General" and cat and cat.lower() not in ("general", "all groups", "all-groups", ""):
            # keep rows explicitly marked General; also keep if category field is missing
            if "general" not in cat.lower():
                continue
        field, val = None, None
        for cand in ("index_value", "index", "iip_index", "growth_rate"):
            if x.get(cand) not in (None, ""):
                try:
                    val = float(x[cand]); field = cand; break
                except (TypeError, ValueError):
                    continue
        if field is None:
            continue
        try:
            mo = _wpi_month(x.get("month"))
        except Exception:
            continue
        out[f"{year}-{mo:02d}"] = dict(value=val, field=field, raw=x)
    return out


def try_ppac_icb() -> tuple[pd.Series, str, str]:
    """Best-effort parse of the official PPAC Indian Basket page. Raises if no values found."""
    url = "https://ppac.gov.in/prices/international-prices-of-crude-oil"
    html = get(url, timeout=45, tries=2).decode("utf-8", "ignore")
    # The page is often dynamically rendered. A static table, if present, is used; otherwise we fail honestly.
    # Look for year-month-value patterns in any HTML table.
    tables = re.findall(r"<table.*?</table>", html, flags=re.S | re.I)
    if not tables:
        raise ValueError("PPAC Indian Basket page has no static HTML table (likely JavaScript-rendered)")
    raise ValueError("PPAC Indian Basket page did not yield a parseable official time series in this adapter")
