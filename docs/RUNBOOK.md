# Runbook — Rights360 Africa

Operational incident-response runbook for the Rights360 Africa platform. Covers
severity classification, escalation, the common incident patterns, and the
post-incident review template. For deployment + rollback, see
[`docs/DEPLOYMENT.md`](DEPLOYMENT.md). For day-to-day operations (logs, health,
backups), see [`docs/OPERATIONS.md`](OPERATIONS.md).

## Severity classification

| Severity | Definition | Examples | Response |
|---|---|---|---|
| **SEV1** | Production down or data integrity at risk | PROD `/readyz` 503 for >5 min; tenant data leak suspected; MFA key compromised | page on-call immediately; war room within 15 min |
| **SEV2** | Major functionality degraded, no data risk | login flow broken for a tenant; payouts blocked; one module 500-ing | page on-call; response within 1 h |
| **SEV3** | Minor degradation, workaround exists | a single non-critical route 500-ing; rate-limit false positive | on-call handles during business hours |
| **SEV4** | cosmetic / non-urgent | doc typo; a flaky integration check | next business day |

## Escalation

1. **On-call engineer** (DSIG ops rotation) — first responder, pages within 5 min.
2. **Tech lead** — engaged for SEV1 within 15 min, SEV2 within 1 h.
3. **DSIG management** — informed of SEV1 within 30 min (regulator notification
   may be required for a confirmed personal-data breach under Loi guinéenne
   n°042/2024 — see [`docs/SEC.md`](SEC.md) + [`docs/TENANT_SECURITY.md`](TENANT_SECURITY.md)).

Communication: internal channel first, then a customer-facing notice for SEV1
after the scope is confirmed (template below).

## Common incidents

### INC-1: PROD `/readyz` returns 503 (database unavailable)

**Symptoms**: `/readyz` returns 503 with `Database unavailable`; `/healthz`
still 200 (liveness OK, DB down).

**Triage**:
1. Confirm the scope: `curl https://rights360.africa/readyz` + `/healthz`.
2. Check the OVH Managed Databases console for the Postgres instance status
   (failover in progress? storage full? connections exhausted?).
3. Check the API container logs for `psycopg.OperationalError` or
   `KeyError: RUNTIME_DB_PASSWORD`.

**Recovery**:
- **Connections exhausted**: the connection pool is bounded; restart the API
  service (`docker compose restart api` on the OVH Compute node) to release
  stuck connections.
- **Failover in progress**: OVH Managed Databases HA fails over automatically;
  wait 1-2 min + re-check `/readyz`.
- **Storage full**: scale the Postgres volume in the OVH console (online), then
  re-check.
- **Missing `RUNTIME_DB_PASSWORD`**: re-provision the secret in the OVH
  platform + restart the API service.

**Post**: if a connection leak caused exhaustion, file a bug against the module
that opened the unclosed connection.

### INC-2: Login rate-limit storm (429 for legitimate users)

**Symptoms**: users report `429 Too many login attempts` on first login attempt;
`/healthz` + `/readyz` 200.

**Triage**:
1. Check the `login_buckets` table for a bucket with an inflated `attempts`
   count (`SELECT bucket, attempts, window_start FROM login_buckets ORDER BY
   attempts DESC LIMIT 10`).
2. Identify whether it's a peer bucket (`peer:` prefix) or account bucket
   (`account:` prefix).
3. Check the audit log for a credential-stuffing pattern (many failed logins
   from one peer in one minute).

**Recovery**:
- **Legitimate false positive** (shared NAT/office IP hitting the peer limit of
  100/min): clear the bucket
  `DELETE FROM login_buckets WHERE bucket = 'peer:<hash>'`.
- **Credential stuffing**: leave the rate limit in place (it's working); notify
  the affected tenant's admins to enforce MFA + rotate compromised passwords.

**Post**: if the peer limit (100/min) is too low for a legitimate shared-NAT
tenant, raise it in `app.login_limits` (requires a PR + REC validation).

### INC-3: MFA encryption key compromised or rotated

**Symptoms**: confirmed leak of `MFA_ENCRYPTION_KEY`, OR a planned key rotation.

**Triage + recovery**:
1. **Block logins** that depend on the old key (the MFA flow decrypts the stored
   secret with the Fernet key; a wrong key raises at login).
2. **Re-enrol MFA** for every affected account: the stored MFA secret is
   encrypted with the old key + cannot be decrypted with the new key. Each
   admin/user must re-enrol MFA (see [`docs/MFA.md`](MFA.md) +
   [`docs/MFA_RECOVERY.md`](MFA_RECOVERY.md)).
3. **Rotate the key** in the OVH platform secret store.
4. **Re-grant platform admins** via `bootstrap_platform_admin grant` after
   re-enrolment (the grant requires an active MFA-enrolled admin).

**Post**: this is a SEV1 if unplanned. Document the rotation in the ops log +
[`docs/CHANGELOG.md`](CHANGELOG.md).

### INC-4: Trivy scan fails on a new HIGH/CRITICAL CVE

**Symptoms**: the docker CI job fails on the Trivy step; a new CVE is reported
against a base-image or pip package.

**Triage**:
1. Read the CVE detail (Trivy prints the advisory URL). Assess exploitability
   in our context (is the vulnerable code path reachable? is the service
   internet-exposed?).
2. **Fixable upstream**: bump the package (`pip install --upgrade <pkg>` or a
   Dependabot PR) + re-scan. If the fix needs a base-image bump, follow the
   base-image-bump lot pattern (see [`.trivyignore`](../.trivyignore) history).
3. **Not yet fixed upstream**: add a **documented** entry to `.trivyignore`
   with a reason + a removal condition (the file is currently at ZERO
   derogations — every new entry must be justified + tracked to removal).

**Post**: any new `.trivyignore` entry is a tracked debt item; review at the
next release readiness gate ([`docs/RELEASE_READINESS.md`](RELEASE_READINESS.md)).

### INC-5: Suspected tenant data leak (cross-tenant access)

**Symptoms**: a user reports seeing data belonging to another organization;
OR the audit log shows a query with the wrong `organization_id`.

**Triage** (SEV1 — treat as confirmed until proven otherwise):
1. **Freeze the suspect account**: revoke its sessions
   `DELETE FROM auth_sessions WHERE account_id = '<uuid>'` + suspend
   `UPDATE accounts SET active = false WHERE id = '<uuid>'`.
2. **Pull the audit trail** for the suspect account
   (`app.audit` records every privileged action with org + actor).
3. **Verify the RLS boundary**: run a read-only query as the suspect tenant to
   confirm whether the leak is a code bug (a query missing the
   `organization_id` filter) or a RBAC misgrant.

**Recovery**:
- **Code bug**: hotfix the offending route (add the missing
  `tenant_transaction(org)` / `organization_id` filter), deploy via the
  DEPLOYMENT.md rollback-then-fix flow, re-verify with the read-only query.
- **RBAC misgrant**: revoke the excess permission
  (`bootstrap_platform_admin revoke` or the role fix in `app.permissions`).

**Post**: SEV1 post-mortem within 48 h (template below). Regulator
notification if personal data was exposed (Loi guinéenne n°042/2024).

## Post-incident review (SEV1 / SEV2)

Conducted within 48 h of resolution. Blameless — focus on the system, not the
people.

1. **Summary**: one paragraph — what happened, impact (tenants affected,
   duration, data exposure if any).
2. **Timeline**: UTC timestamps from first alert to resolution.
3. **Root cause**: the technical cause (not the symptom).
4. **Contributing factors**: what made it worse or slower to detect.
5. **What went well**: detection + mitigation that worked.
6. **Action items**: tracked issues with owners + due dates (code fixes,
   runbook updates, monitoring gaps, process changes).
7. **Lessons**: generalizable takeaways for the team.

File the review under `docs/incidents/INC-<date>-<slug>.md` + link it from
[`docs/CHANGELOG.md`](CHANGELOG.md).

## Customer-facing communication template (SEV1)

> **Incident notice — [date UTC]**
> We are investigating an issue affecting [component / tenant scope] on
> Rights360 Africa. Users may experience [symptom]. We will update this notice
> within 30 minutes or as the situation changes. For questions, contact
> [DSIG ops contact].
>
> **Update [time UTC]**: [status / mitigation].
> **Resolved [time UTC]**: [resolution summary]. A post-incident review will be
> published within 48 hours.
