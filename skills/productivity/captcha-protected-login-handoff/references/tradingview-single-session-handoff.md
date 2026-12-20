# TradingView Single-Session Login Handoff Note

Session lesson captured 2026-06-13.

Context: While setting up TradingView paper-trading practice, the user explained that the TradingView account/workflow can effectively have only one browser instance logged in at a time. Opening a fresh browser or new session can force a new login, invalidate the prior session, and increase account-protection/CAPTCHA friction.

Reusable procedure:

1. Prefer the existing Hermes-controlled browser session/context over a fresh browser.
2. If the page is blank or the accessibility snapshot is empty, reopen the official TradingView URL in the same browser context before assuming login failed.
3. Navigate to the official email login form only as needed.
4. Ensure "Remember me" is checked if visible.
5. Stop before CAPTCHA/2FA/device trust and ask the user to complete the gate in the exact Hermes browser session.
6. Do not repeatedly submit login attempts or jump between local-user browser and Hermes browser; the login that matters for Hermes persistence must happen in the Hermes-controlled session.
7. After the user says done, verify only non-sensitive state: `window.is_authenticated`, displayed username (e.g. `Upyido`), and ability to open the chart/paper workspace.

Guardrails still apply: no CAPTCHA solving/bypass, no password/session-token storage, no broker connection, no paid plan, no real trades, and no legal/financial commitments without explicit per-action approval.
