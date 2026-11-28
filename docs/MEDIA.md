# Phase 8 — Media intelligence et IA

## Objectif

Porter le score « Media / IA » de **30 à ~65/100** (cible roadmap) en ajoutant
la couche d'intelligence que le flux media existant (0024 : `media_observations`
+ `media_reviews` + 0025 `acoustic_references` empreintes WAV + `acoustic.py`
similarity) manquait : sources radio/TV autorisées, scores de confiance +
identification status, file de validation humaine, anomalies/doublons,
prévisions recettes, corpus de test légal + métriques précision/rappel,
assistant institutionnel IA. **« Jamais de facturation automatique sur
reconnaissance non vérifiée. »**

Non destructeur : `media_observations` + `media_reviews` conservent leur
schéma ; seules colonnes nullables ajoutées. Le flag `media_auto_billing_enabled`
est semé à `false` → aucune reconnaissance ne déclenche de facturation tant
qu'une review humaine n'a pas confirmé (le guard `human_review_required`
d'`acoustic.py` reste autoritaire).

## Schéma (migration 0034, down_revision 0033)

Cinq nouvelles tables org-scopées (RLS `tenant_scope`, `ON DELETE CASCADE` sur
les FK org) :

| Table | Rôle | Contraintes notables |
|---|---|---|
| `media_sources` | Sources radio/tv/streaming autorisées | unique(org, name), `kind IN (...)`, `access_type IN (...)` |
| `media_anomalies` | Ledger doublons/anomalies/missing/mismatch | `kind IN (...)`, resolved bool |
| `media_revenue_forecasts` | Prévisions par œuvre/source/période | `confidence 0-1`, `forecast_amount>=0` |
| `media_corpus` | Corpus de test légal (obs → œuvre attendue) | `length(label) 1-120` |
| `media_metrics` | Métriques modèle (precision/recall/FN/latency/cost) | `precision/recall 0-1`, `latency>=0` |

ALTER `media_observations` : `+source_id`, `+confidence_score` (0-1 nullable),
`+identification_status` (default `'pending'`, CC `IN pending/identified/rejected/ambiguous`).
ALTER `media_reviews` : `+confidence_score`. `GRANT UPDATE ON media_observations`.

Platform settings seed : `media_auto_billing_enabled` = `false`.

## Routeur `media_intelligence.py` (`/api/v1/media/intelligence`)

- `GET/POST /sources` (media:sources) — sources autorisées.
- `GET /queue` (media:read) — file de validation (pending/ambiguous, faible confidence d'abord).
- `GET/POST /anomalies` + `POST /anomalies/{id}/resolve` (media:read/write/review).
- `GET/POST /forecasts` (media:forecast) — **refusé si `media_auto_billing_enabled`=true**.
- `GET/POST /corpus` + `GET/POST /metrics` (media:corpus) — corpus légal + métriques.
- `POST /assistant` (media:read) — assistant institutionnel (stub, guidance, aucune action autonome).

## `media.py` patché (hooks comportementaux)

- **`candidates()`** : calcule un `confidence_score` par candidat (0.60 pour
  match métadonnées exact-title, `verified_audio=False`) + update
  `identification_status` (1 candidat → `identified`, >1 → `ambiguous`, 0 →
  `pending`) + `confidence_score` sur l'observation.
- **`review()`** : la review humaine set `media_reviews.confidence_score`
  (matched=1.0, unmatched=0.0) + update `media_observations.identification_status`
  (`identified`/`rejected`) + `confidence_score`. **C'est la review humaine qui
  valide — jamais la reconnaissance seule.**

## RBAC

Nouvelles perms `media:sources`, `media:forecast`, `media:corpus` (admin +
manager). `media:read`/`write`/`review` (existing) inchangés. L'assistant IA
est accessible en `media:read` (guidance only).

## ⚠️ Limites + validation externe

- **Pas de vraie reconnaissance audio** : `candidates()` reste un match
  métadonnées exact-title (confidence 0.60) ; l'empreinte acoustique
  (`acoustic.py`) est expérimentale. L'identification audio réelle (score >0.9)
  est post-validation corpus (Phase 9).
- **Pas de vrai LLM** : l'assistant est un stub (guidance pré-définie par
  mots-clés). L'intégration LLM est un travail séparé.
- **Pas de sweep automatique** : les anomalies expirées ne sont pas auto-purgées.
- **Prévisions non connectées à la facturation** : `media_revenue_forecasts`
  sont informatives ; aucune imputation automatique (flag
  `media_auto_billing_enabled` default false + guard `human_review_required`).

## Tests

- `test_media.py` (unitaire, job `api`) : validation Pydantic (source, anomaly,
  forecast, corpus, metrics, assistant), 401 routes.
- `media_integration.py` (intégration, job `docker`) : source, candidates
  confidence+identification, queue, review (identified/1.0), anomaly resolve,
  forecast (no auto-bill), corpus, metrics, assistant, isolation tenant.
