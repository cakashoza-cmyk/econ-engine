# Contributing (Sprint 1)

v1 administration is **YAML in git**. Adding a variable, a series mapping, or a relationship edge can be done without code changes, as long as the source already has an ingest adapter (or the series is documented and left unmapped).

Open a pull request that edits only the relevant YAML file. The daily workflow (and a workflow run on pushes that touch `config/`) rebuilds the SQLite store and the static `/api/v1` files.

## Add a variable

Edit `config/variables.yaml` and append one object under `variables:` with a unique canonical ID (`FAMILY-NNN`, for example `ENE-013`). Include every register field:

- `id`, `name`, `family`, `definition`, `economic_meaning`, `unit`
- `measurement_frequency`, `geographic_applicability`, `product_or_grade`
- `data_availability` (`available_verified` | `available_unverified` | `proxy_only` | `unknown`)
- `data_reliability`, `update_frequency`, `transformation_method`, `historical_coverage`
- `is_proxy`, `aliases`, `version`, `effective_from`, `retired_on`

Rules:

- Never invent a value, a source, or a series identifier.
- If no official series is known, set `data_availability: unknown` and leave it unmapped. The explorer will show **Unknown**, not zero.
- Keep the six taxonomy overlaps distinct (see the README). Do not merge `CAP-003` with `FIN-007`, `CAP-004` with `FIN-007`, `DEM-010` with `GOV-008`, `CAP-001` with `CAP-002`, or `FIN-001` with `FIN-003`. Commodity IDs must name grade, market and geography.
- Do not add confidential, borrower, or unit-specific data.

## Add a series

Edit `config/series_map.yaml` and append one object under `series:`. A variable may have many series (primary plus alternates or proxies). Set:

- `id` (unique source series id), `variable_id`, `source_id` (must already exist in `config/sources.yaml`)
- `series_identifier`, `series_name`, `unit_native`, `frequency`, `geography`, `product_or_grade`
- `is_primary`, `is_proxy`, `transformation_to_canonical`
- `ingest_adapter` and `ingest_key` if a Sprint 1 adapter can fetch it (`pink_sheet`, `fred`, `bis_policy`, `oecd_cpi`, `wpi_item`, `iip`, `ppac_icb`)
- `status` (`active` or `retired`), optional `start_date` / `end_date`

If the official source is not yet machine-readable, add the series with `ingest_adapter: none` and keep the variable at `available_unverified`. Do not invent an unofficial scraper.

If you need a **new official source**, add it to `config/sources.yaml` first (`id`, institution, dataset, homepage, endpoint, access method, licence, `machine_readable`, notes). A new adapter requires a code change in `scripts/fetchers.py` and `scripts/build.py`.

## Add a relationship edge

Edit `config/relationships.yaml` and append one object under `edges:`. Required fields:

- `edge_id`, `source_variable_id`, `dest_variable_id`
- `direction` (`positive`, `negative`, or `mixed` / context-dependent, as documented)
- `mechanism`, `lag_label`, `time_lag_min_days`, `time_lag_max_days`
- `conditions` (list of strings; use `[]` if none are stated)
- `evidence_class` (`[EVIDENCE]`, `[MODEL]`, `[INFERENCE]`, or `[ASSUMPTION]`, consistent with the brief)
- `confidence`, `validation_status` (new edges start as `pending`)
- `source_reference` (a citable official or documented source; not an invented coefficient)
- `network`, `classification`, `strength`
- `sensitivity_coefficient` must be `null` unless a documented, already-approved elasticity is being recorded. Sprint 1 stores no invented coefficients.
- `geography`, `version`, `effective_from`, `retired_on`

Do not mark an edge `validated` in the same PR that adds it.

## What not to do

- Do not force-push to `main`.
- Do not overwrite rows in `observations`; the build appends revisions.
- Do not fill missing official values with zero, a model, or an LLM estimate.
- Do not copy unofficial market quotes or any borrower- or unit-specific material into this public repository.
