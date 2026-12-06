# Economic Intelligence Engine

A public, zero-cost register of common Indian and global economic variables, official observations stored with vintages, and a starting relationship graph.

Live site: [https://cakashoza-cmyk.github.io/econ-engine/](https://cakashoza-cmyk.github.io/econ-engine/)

Static JSON API (GitHub Pages): [`api/v1/`](https://cakashoza-cmyk.github.io/econ-engine/api/v1/catalog.json)

This is an educational research tool. It is not a forecast of prices, and it is not a credit decision. Official sources only. A missing value is shown as **Unknown**, never as zero. No coefficients are invented. All Sprint 1 relationship edges are `validation_status: pending`.

## What Sprint 1 includes

- Config as code in `config/`: 120 canonical variables, official sources, series mappings, and the five starting relationship networks.
- A daily GitHub Actions ingest from official, machine-readable sources (MoSPI WPI and IIP, FRED, World Bank Pink Sheet, BIS, OECD, and a best-effort PPAC path that fails honestly if the table is not static HTML).
- A SQLite store (`data/econ.sqlite`) built from the 16-table schema in `schema/schema.sql`.
- Vintage rule: `observation_date` and `publication_date` are stored separately. A revision is a new row. Prior vintages are never overwritten.
- Static exports under `/api/v1`.
- A variable explorer that works on desktop and mobile: search, family filter, current value, history chart, source and publication dates, freshness and quality badges, and upstream/downstream links.

Admin in v1 is the YAML in this repository. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to add a variable, a series, or an edge without changing code.

## Daily schedule

The refresh workflow runs at **07:17 IST** (`cron: 47 1 * * *` UTC), a quiet slot distinct from Macro Core (06:47 IST). It can also be run manually from the Actions tab.

Raw source snapshots are written under `data/raw/<pull-date>/<source-id>/`, separately from the transformed SQLite store and the JSON API.

## Variable availability

Each variable carries an availability status:

- `available_verified` — official series identified and a live ingest path confirmed at design time.
- `available_unverified` — a candidate official series is named, but Sprint 1 has not confirmed a machine-readable ingest.
- `proxy_only` — only a labelled official proxy exists; it is not the underlying construct.
- `unknown` — no reliable public official series has been identified.

Counts live in `api/v1/meta.json` after each build. They are computed from the register and the store, not estimated.

## Taxonomy (kept distinct)

- `CAP-003` (Priority Sector MSME credit, RBI SIBC) is not `FIN-007` (all-SCB Section 42 non-food credit).
- `CAP-004` (credit to industry, SIBC) is not `FIN-007`.
- `DEM-010` (Union CGA capex) is not `GOV-008` (named infrastructure ministries).
- `CAP-001` (policy repo) and `CAP-002` (WALR) are distinct; outstanding and fresh rupee loan WALR are separate series when mapped.
- `FIN-001` is MoSPI CPI all-items. `FIN-003` (core) is not a MoSPI official series; the canonical candidate is the RBI Bulletin staff series “CPI excluding food and fuel”.
- Commodity variables name grade, market and geography.

## Local build

```bash
python3 -m pip install -r requirements.txt
python3 scripts/build.py
python3 scripts/test_sprint1.py
python3 -m http.server 8000
```

Then open `http://localhost:8000/`.

## Licence and data terms

Code in this repository is offered under the MIT Licence (see below). Official data remain under each source’s own terms (MoSPI, RBI, FRED, World Bank, BIS, OECD, PPAC and others). Do not treat a snapshot in `data/raw/` as a replacement for the official release.

There is no employer branding in this repository, and it contains no confidential or borrower-level data.

```
MIT Licence

Copyright 2026

Permission is hereby granted, free of charge, to any person obtaining a copy of this
software and associated documentation files (the "Software"), to deal in the Software
without restriction, including without limitation the rights to use, copy, modify,
merge, publish, distribute, sublicense, and/or sell copies of the Software, and to
permit persons to whom the Software is furnished to do so, subject to the following
conditions:

The above copyright notice and this permission notice shall be included in all copies
or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.
```
