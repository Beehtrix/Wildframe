# Postmortem: <short title>

| Field | Value |
|---|---|
| Date of incident | YYYY-MM-DD |
| Severity | SEV1 / SEV2 / SEV3 |
| Incident commander | <name> |
| Authors | <names> |
| Status | Draft / In review / Final |
| Incident channel / issue | <link> |

This review is blameless: it asks how the system and process allowed the failure.

## Summary

Two or three sentences: what broke, who was affected, how long, how it was fixed.

## Impact

- Users / requests / revenue affected:
- Duration (start, detection, mitigation, resolution, UTC):
- SLO and error budget consumed:
- Data loss or security exposure (yes/no, details):

## Timeline (UTC)

| Time | Event |
|---|---|
| HH:MM | First symptom / change deployed |
| HH:MM | Detected (by alert or report) |
| HH:MM | Incident declared, IC assigned |
| HH:MM | Mitigation applied |
| HH:MM | Resolved |

## Root cause and contributing factors

What was the trigger, and which conditions let it cause an outage? Use "5 whys"
until you reach something you can change.

## Detection

How did we find out? Did an alert fire, and how long after impact began? What would
have caught it sooner?

## Response

What went well, what went badly, where did we get lucky? Were runbooks accurate?
Was escalation timely? Were updates sent on cadence?

## Action items

| Action | Type (prevent / detect / mitigate) | Owner | Due | Issue |
|---|---|---|---|---|
| | | | | |

## Lessons learned

Anything the wider team should know, and doc or runbook updates made.
