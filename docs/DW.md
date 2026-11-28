# Phase 9 — Data warehouse et BI

## Objectif

Porter le score « DW / BI » de **20 à ~60/100** (cible roadmap) en ajoutant une
couche analytique dimensionnelle légère sur le schéma transactionnel :
modélisation dimensionnelle (artistes/œuvres/opérateurs/périodes), tables de
faits (diffusions/factures/distributions), ETL idempotent, catalogue données,
KPI snapshots pour dashboards dirigeants, comparaisons périodes, exports CSV.
**« Éviter une infra disproportionnée pour les premiers clients »** — pas de
base séparée, pas de dbt : le DW vit en tables `dw_*` dans le même Postgres,
RLS-isolé par tenant, ETL manuel (pas d'auto-refresh tant que le flag
`dw_auto_refresh_enabled` n'est pas levé).

Non destructeur : 10 nouvelles tables, aucun ALTER des tables transactionnelles.

## Schéma (migration 0035, down_revision 0034)

Dimensions (org-scopées, RLS, SCD-style `valid_from`/`valid_to`) :
- `dw_dim_artist`, `dw_dim_work`, `dw_dim_operator` — snapshot SCD2 (expire +
  insert à chaque refresh ; historisation conservée).
- `dw_dim_period` — temps (year/quarter/month/week), unique(org, date_value).

Faits (org-scopés, dédup par source id) :
- `dw_fact_broadcast` (observation_id, operator_id, aired_at, duration_seconds).
- `dw_fact_invoice` (invoice_id, license_id, usage_date, amount_minor, currency).
- `dw_fact_distribution` (distribution_id, gross/commission/net_minor, currency).

Pipeline + catalog + KPIs :
- `dw_pipeline_runs` — ledger ETL idempotent (pipeline_name, status, checksum,
  rows_processed). Le checksum (md5 de count+max(created_at) des sources) déduplique.
- `dw_data_catalog` — catalogue (table_name, kind, owner_role, sensitivity).
- `dw_kpi_snapshots` — snapshots KPI (kpi_name, value_numeric, period, run_id).

Platform settings seed : `dw_auto_refresh_enabled` = `false`.

## Routeur `dw.py` (`/api/v1/dw`)

- `POST /pipelines/{name}/run` (dw:run) — ETL idempotent (`refresh_dimensions` /
  `refresh_facts` / `refresh_kpis`). Si le checksum source == dernier run
  successful → `skipped` (0 row dupliqué).
- `GET /pipelines/runs` (dw:read) — historique des runs.
- `GET /dimensions/{name}` (dw:read) — artist/work/operator/period (current versions).
- `GET /facts/{name}` (dw:read) — broadcast/invoice/distribution.
- `GET /kpis` (dw:read) — dernier snapshot par KPI.
- `GET /dashboard` (dw:read) — KPIs agrégés + 5 derniers runs.
- `GET/POST /catalog` (dw:read / dw:run) — catalogue données.
- `GET /export?fact=` (dw:read) — export CSV des faits (stub PDF/Excel Phase 11).

## ETL idempotent (detail)

Chaque pipeline calcule un checksum de ses tables source
(`count || max(created_at)` par table, md5). Si le dernier run successful a le
même checksum → `skipped`. Sinon → expire les versions current des dims
(`valid_to=now()`) + insert un nouveau snapshot ; les faits utilisent
`ON CONFLICT (org, source_id) DO NOTHING` (dedup). Les KPIs sont calculés depuis
les faits + insertés dans `dw_kpi_snapshots`.

## RBAC

Nouvelles perms `dw:read` (admin + manager + auditor), `dw:run` (admin + manager).
L'auditor peut lire le DW (lecture seule) mais pas déclencher l'ETL.

## ⚠️ Limites + validation externe

- **Pas de dbt / Postgres analytique séparé** : le DW est en tables `dw_*` dans
  l'OLTP (choix roadmap : éviter une infra disproportionnée). La migration vers
  un DW dédié (replica read-only + dbt) est post-croissance.
- **Pas de refresh automatique** : l'ETL est manuel (`dw_auto_refresh_enabled`
  default false). Un scheduler (cron / worker) est un travail séparé.
- **Pas de vrai OLAP / cubes** : les KPIs sont des agrégats SQL simples
  (count/sum). Les analyses multidimensionnelles (drill-down, slice/dice) sont
  côté client (Phase 11 BI UX).
- **Pas d'exports PDF/Excel natifs** : export CSV seulement (PDF/Excel Phase 11).
- **Period dimension non peuplée par l'ETL** : `dw_dim_period` est définie mais
  le pipeline `refresh_dimensions` ne la remplit pas (les faits référencent
  period_key=NULL). Le remplissage périodique est un travail séparé.

## Tests

- `test_dw.py` (unitaire, job `api`) : validation catalogue, 401 routes.
- `dw_integration.py` (intégration, job `docker`) : ETL dimensions/facts/kpis,
  idempotence (skipped), dims/facts/kpis/dashboard reads, catalog, CSV export,
  isolation tenant.
