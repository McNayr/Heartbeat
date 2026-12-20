# Customer Rollout Checklist

Last updated: YYYY-MM-DD

## Scope

- customer or tester name:
- target system:
- rollout owner:

## Before Rollout

- admin/operator access is verified
- current live entrypoints are documented
- rollback target is documented
- entitlement model is documented
- cross-layer identity path is documented
- fresh-session Heartbeat resume test is passed if Heartbeat is the active
  operating model for the project

## Identity Verification

- user exists in identity provider as expected
- user has the intended groups or entitlements
- gateway or access layer reflects the intended access
- target application reflects the intended access

## First User Experience

- login entrypoint is correct
- logout path is visible
- customer-facing page is the intended one
- fallback or support path is documented

## Rollback Checkpoint

- exact rollback target:
- exact rollback trigger:
- operator responsible:

## Outcome

- rollout passed:
- follow-up needed:
- notes:
