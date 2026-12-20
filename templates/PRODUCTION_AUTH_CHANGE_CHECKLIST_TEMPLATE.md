# Production Auth Change Checklist

Last updated: YYYY-MM-DD

## Scope

- system:
- auth layers affected:
- operator:

## Preconditions

- current live entrypoints are documented
- rollback target is documented
- current admin access is verified
- entitlement model is documented
- planned post-change user path is documented

## Identity Changes In Progress Warning

- enabled:
- scope:
- expected end state:

## Cross-Layer Verification

- identity provider state checked
- access gateway state checked
- target application state checked
- effective user path checked end to end

## Safety Checks

- logout path remains available
- fallback admin path remains available
- customer-facing login path is intentional
- manual emergency recovery path is known
- public login or dashboard entry does not expose the break-glass path

## Rollback Checkpoint

- exact rollback target:
- exact rollback method:
- trigger for rollback:
