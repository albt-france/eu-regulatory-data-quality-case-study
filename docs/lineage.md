# Lineage

Every staged row carries `source`, `extracted_at` (or load time) and `load_batch_id`. Public downloads are logged in
`data/raw/_fetch_log.csv` (source, URL, HTTP status, bytes, extraction time).

```mermaid
flowchart LR
  subgraph Sources
    A1[Eurostat JSON-stat API]:::pub
    A2[Eurostat SDMX TSV bulk file]:::pub
    A3[data.europa.eu DCAT-AP search]:::pub
    B1[Submissions CSV]:::sim
    B2[Vehicle records Parquet]:::sim
    B3[Code lists JSON]:::sim
  end
  subgraph Raw
    R1[data/raw/ + fetch log]
    R2[data/simulated/]
  end
  subgraph Staged
    S1[stg_eurostat]
    S2[stg_eurostat_tsv]
    S3[stg_eurostat_energy]
    S4[stg_submissions]
    S5[stg_vehicles]
    S6[stg_code_list + stg_crosswalk]
  end
  subgraph Model
    M1[validation_results / batch_status]
    M2[vehicles_validated]
    M3[reconciliation]
    M4[fact_registration + 5 dimensions]
  end
  subgraph Reports
    P1[Dashboard]
    P2[PDF report]
    P3[Power BI TMDL]
    P4[Decision brief]
  end
  A1 --> R1 --> S1 --> S3
  A2 --> R1 --> S2
  A3 --> R1
  B1 --> R2 --> S4
  B2 --> R2 --> S5
  B3 --> R2 --> S6 --> S5
  S4 --> M1
  S5 --> M1 --> M2
  M2 --> M3
  S3 --> M3
  M2 --> M4
  M1 --> P1
  M3 --> P1
  M4 --> P1
  M4 --> P2
  M4 --> P3
  M3 --> P4
  classDef pub fill:#E3EEFB,stroke:#1C5CAB
  classDef sim fill:#FBE9E0,stroke:#9A3B12
```

## Column-level lineage of the five key indicators

| Indicator (catalog/metrics.yaml) | Report column | Model | Staged | Raw |
|---|---|---|---|---|
| Registrations | `fact_registration.registrations` | `COUNT(*) x 4` over `vehicles_validated` (on-time, deduplicated) | `stg_vehicles.vehicle_id`, `stg_submissions.filed_at` | `vehicles/*.parquet: vehicle_id`, `submissions.csv: filed_at, deadline` |
| BEV Share | `registrations` filtered on `dim_energy.energy_group = 'BEV'` | `vehicles_validated.energy_group` | `stg_vehicles.energy_group` = code resolved in `stg_code_list` (version valid at registration), else `stg_crosswalk` | `vehicles: energy_code`, `code_lists.json` |
| Avg CO2 (weighted) | `fact_registration.co2_sum / co2_n` | `vehicles_validated.co2_wltp_gkm` (NULL when R07 or R08 fails) | `stg_vehicles.co2_wltp_gkm` | `vehicles: co2_wltp_gkm` |
| Validation Pass Rate | `dim_batch.failed` | `batch_status.failed` = any `validation_results.blocks_lot` | rules on `stg_vehicles`, `stg_submissions`; thresholds in `stg_validation_rules` | `validation_rules.csv` |
| Reconciliation Gap % | `reconciliation.gap / eurostat_registrations` (layer validated) | `recon_layers.records x 4` vs `stg_eurostat_energy` | `stg_eurostat` (value, flag) via `map_eurostat_energy` | Eurostat JSON `value`, `status` (flags) |

## Why it matters here

The plug-in hybrid share of one Member State seemed to fall to 0 % in 2025. Following the column back
(`energy_group` <- `stg_code_list` version v2 <- raw `energy_code = 'PHEV'`) shows a retired code, not a market change.
Without lineage the artefact would have been published as a trend.
