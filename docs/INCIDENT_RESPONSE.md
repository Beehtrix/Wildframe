# Incident Response

How Wildframe detects, escalates, communicates and learns from production incidents.
Runbooks for specific alerts live in [OPERATIONS.md](OPERATIONS.md); alert and SLO
definitions live in [MONITORING.md](MONITORING.md).

> Status: initial process. Names, contact channels, paging tools and the status-page
> provider are not decided yet; every `<PLACEHOLDER>` below needs an owner decision.

## 1. Severity levels

Pick the highest level that fits. Re-rate as facts change; downgrading needs the
incident commander's (IC) agreement.

| Level | Definition | Platform examples | Response | Update cadence |
|---|---|---|---|---|
| **SEV1** | Platform unusable or data/security at risk for most users | API gateway or auth-service down (nobody can log in); database cluster lost or corrupted; leaked signing key or credential; billing double-charging or payouts wrong at scale | Page on-call immediately, IC assigned within 15 min, all hands as needed | every 30 min |
| **SEV2** | Major feature broken or heavy degradation for many users, workaround absent or poor | Playback/streaming-service failing for a region; uploads-service or media-pipeline not processing; Kafka consumers stopped so events (moderation, provisioning) are not applied; availability SLO fast-burn alert firing | Page on-call, IC assigned within 30 min | every 60 min |
| **SEV3** | Partial or minor degradation, workaround exists, limited users | search-service or recommendation-service slow or stale; notification delays; a single non-critical endpoint erroring; slow-burn SLO alert | Handle in business hours unless it grows, owner assigned | daily |
| **SEV4** | Cosmetic or low-impact issue, no user-visible outage | Dashboard gap, noisy alert, a failed non-user-facing job, docs error | Track as a normal issue | none |

Rules of thumb: any confirmed data loss, security exposure or wrong money movement
is at least SEV2, and SEV1 if broad. When unsure between two levels, pick the higher.

## 2. Roles

- **Incident commander (IC).** Owns the incident until it is closed. Decides severity,
  assigns roles, keeps the timeline, sets the update cadence, decides on rollback or
  mitigation, and calls the incident resolved. The IC coordinates; they do not debug.
  If the first responder is the only person available they act as IC until relieved,
  and hand over explicitly ("you are IC now") with a summary.
- **Operations lead.** Hands-on diagnosis and mitigation (rollback, scale, failover,
  restore). Reports findings to the IC in short factual statements.
- **Communications lead.** Writes internal and external updates on the IC's cadence
  and keeps the status page current. Does not speculate on cause.
- **Scribe.** Records timestamps, decisions and commands in the incident channel
  (this becomes the postmortem timeline). The IC fills this role if nobody else can.
- **Subject-matter experts.** Pulled in by the IC for a specific service or system.

One person can hold several roles in a small incident; the IC role is never shared.

## 3. Lifecycle

1. **Detect.** Alertmanager alert, SLO burn-rate alert, user report, or a teammate.
2. **Declare.** Anyone may declare. Open an incident channel `#inc-YYYYMMDD-<slug>`
   (`<PLACEHOLDER: chat tool>`), post severity, symptoms, start time and who is IC.
3. **Stabilize.** Prefer the fastest safe mitigation (rollback, disable a feature
   flag, scale, fail over) over finding the root cause. Follow the alert's runbook
   in OPERATIONS.md.
4. **Communicate** on the cadence above (section 5).
5. **Resolve.** Impact has ended and metrics are back inside SLO. The IC announces it.
6. **Review.** SEV1 and SEV2 need a postmortem (section 6) within 5 business days.

## 4. Escalation

| Step | When | Who |
|---|---|---|
| 1 | Alert fires or issue reported | Primary on-call `<PLACEHOLDER: rotation/tool>` |
| 2 | Not acknowledged in 15 min (SEV1) or 30 min (SEV2) | Secondary on-call |
| 3 | SEV1, or any SEV2 not mitigated within 1 hour | Engineering lead `<PLACEHOLDER>` |
| 4 | Data loss, security exposure, wrong charges, or customer-contract impact | Platform owner `<PLACEHOLDER>`; security and compliance contact for exposures |
| 5 | Third-party dependency failure (cloud provider, payment processor, CDN) | Open the vendor's support case; IC tracks it as a dependency |

Anyone may escalate at any time; it is never a criticism. Security incidents
(credential leak, unauthorized access) go straight to step 4.

## 5. Communication

- **Internal:** one incident channel; the IC posts a summary at declaration and then
  every update interval in a fixed shape: *status, impact, current action, next update
  time*. Keep side discussion in threads.
- **Stakeholders:** the communications lead notifies `<PLACEHOLDER: stakeholder list>`
  for SEV1 and SEV2.
- **Customers / status page:** `<PLACEHOLDER: status page provider and URL>`. Guidance
  once chosen: post within 15 min of confirming a SEV1 and 30 min for a SEV2; use
  plain language (what is affected, what users should do, next update time); never
  state a root cause until confirmed; post a final "resolved" update; link the
  postmortem summary for SEV1.
- **Regulated notification:** possible personal-data exposure has legal notice
  deadlines. The IC brings in the compliance contact immediately
  (see [COMPLIANCE_MASTER_PLAN.md](COMPLIANCE_MASTER_PLAN.md)).

## 6. Postmortems

Blameless and written within 5 business days for every SEV1 and SEV2 (optional for
SEV3). Copy [templates/postmortem.md](templates/postmortem.md) to
`docs/postmortems/YYYY-MM-DD-<slug>.md`. Each action item gets an owner, a due date
and a tracked issue. The review focuses on how the system and process allowed the
failure, not on who made a mistake.

## 7. Related

- [OPERATIONS.md](OPERATIONS.md): alert runbooks, rollback, backups.
- [MONITORING.md](MONITORING.md): dashboards, SLOs, alert rules.
- [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md): deploy and rollback procedure.
