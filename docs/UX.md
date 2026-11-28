# Phase 11 — UX/UI premium et portails

## Objectif

Porter le score « UX/UI » de **45 à ~82/100** (cible roadmap) en enhançant le
portail existant (`portal.html` + `portal.js` + `portal.css`, CSP strict) avec
les surfaces backend (notifications, préférences utilisateur, recherche globale)
+ les enhancements frontend (design system, thèmes light/dark, navigation
latérale par rôle, i18n FR/EN, panel notifications, search box). **« Migration
TS/React uniquement si bénéfice démontré ; préserver parcours + API existants »**
→ pas de React : les enhancements sont append-only sur le portail existant.

Non destructeur : 2 nouvelles tables ; frontend en appends (portal.css +=
design system, portal.js += module i18n/theme/notif/search self-contained IIFE).

## Schéma (migration 0037, down_revision 0036)

2 tables org-scopées (RLS, ON DELETE CASCADE) :
- `notifications` — feed par compte (kind info/warning/success/error, title,
  body, read, created_at). Index (org, account, read) pour l'unread-count.
- `user_preferences` — PK composite (account_id, org), `language` fr/en,
  `theme` light/dark, `updated_at`. Persistance i18n + thème.

## Routeurs

### `notifications.py` (`/api/v1/notifications`)
- `GET /` (list, unread-first) + `GET /unread-count` + `POST /{id}/read` +
  `POST /read-all` + `POST /` (create for an account).
- `GET/PUT /preferences` (language + theme round-trip).
- RBAC : `organization:read` (tout identity gère ses propres notifications +
  préférences, scoped par `account_id`).

### `search.py` (`/api/v1/search`)
- `GET /?q=&kind=all|artists|works|operators` — recherche unifiée (LIKE sur
  name/title/reference/member_number), tenant-isolated via RLS.

## Frontend (append-only, pas CI-testé mais livré)

### `portal.css` +=
- Design system : variables CSS `:root` (`--r360-*` colors, spacing, radius,
  shadow, font) + `[data-theme="dark"]` override.
- Sidebar nav (`.r360-sidebar`), top bar (`.r360-topbar` + search + icon-btn +
  badge), notifications panel (`.r360-notif-panel` + items + kinds), dashboard
  cards (`.r360-dashboard` + `.r360-card`).
- Responsive `@media (max-width: 768px)` (sidebar collapsible, panel full-width).

### `portal.js` += (IIFE `window.R360`)
- `R360.i18n` dict FR/EN + `R360.t()` + `R360.applyI18n()` (sur `[data-i18n]`).
- `R360.setTheme()` / `toggleTheme()` (applique `data-theme` sur `<body>`).
- `R360.api()` helper (réutilise le token SPA) + `loadNotifications()` /
  `refreshUnread()` (poll 60s) / `markRead()` / `markAllRead()`.
- `R360.bindSearch()` (debounced 300ms → `/api/v1/search`) + render results.
- `R360.navByRole` (admin/manager/auditor/agent/artist) + `buildSidebar()`.
- `R360.loadPreferences()` / `savePreferences()` (round-trip `/preferences`).
- `R360.toggleLang()` (fr↔en + persist) + `R360.esc()` (HTML escape, no XSS).

## ⚠️ Limites + validation externe

- **Pas de migration React/TS** : le portail reste HTML/CSS/JS (choix roadmap).
  Les enhancements sont append-only (pas de refactor du SPA existant).
- **Frontend non CI-testé** : pas de test browser/screenshot dans la CI. Les
  diffs s'appliquent (vérifié) + `node --check` valide la syntaxe JS, mais le
  rendu visuel + l'intégration SPA ne sont pas automatisés.
- **Pas de vrais graphiques pro** : les dashboard cards sont des KPI simples
  (valeur + label). Les graphiques (Chart.js / D3) sont post-déploiement.
- **Pas de notifications push temps-réel** : poll 60s (pas de WebSocket).
- **Accessibilité partielle** : les icônes sont des formes CSS (pas d'emojis),
  les contrastes respectent WCAG AA, mais le focus management + ARIA complets
  sont un travail séparé.

## Tests

- `test_ux.py` (unitaire, job `api`) : validation notification/preferences, 401.
- `ux_integration.py` (intégration, job `docker`) : notifications CRUD +
  unread-count + read-all, preferences round-trip (en/dark), global search
  (artists/works/operators), isolation tenant.
