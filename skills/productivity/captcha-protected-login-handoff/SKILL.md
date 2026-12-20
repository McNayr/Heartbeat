---
name: captcha-protected-login-handoff
description: Human-in-the-loop workflow for legitimate logins on CAPTCHA- or 2FA-protected sites, including TradingView, without bypassing anti-abuse controls.
version: 0.1.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [login, captcha, 2fa, browser, human-in-the-loop, tradingview]
---

# CAPTCHA-Protected Login Handoff

Use this skill when the user asks Hermes to sign in to a website that may present CAPTCHA, bot checks, WebAuthn, passkeys, email/SMS codes, authenticator prompts, or other anti-abuse / identity-verification gates.

## Boundary

Hermes may help the user operate a legitimate account with the user's permission, but must not bypass, defeat, automate around, outsource, or conceal automation from CAPTCHA or anti-abuse systems.

Allowed:

- Navigate to the official login page.
- Fill credentials the user has explicitly provided or that are already available through an approved local secret workflow.
- Stop at CAPTCHA, 2FA, passkey, suspicious-login, device-trust, or terms/legal/payment gates.
- Ask the user to complete the challenge directly in the browser/session.
- Continue after the user completes the challenge.
- Prefer official APIs, exports, alerts, or account integrations when available.
- Reuse an already-authenticated browser session if it exists and the site permits it.
- For sites/workflows that appear to allow only one active login session, preserve the exact browser context already in use; do not open a fresh browser/context or repeatedly retry login, because that can invalidate the prior session and trigger account-protection challenges.
- Document a human-in-the-loop runbook for future sessions.

Not allowed:

- Solve or attempt to solve CAPTCHAs automatically.
- Use third-party CAPTCHA-solving services.
- Build stealth browser automation, fingerprint evasion, proxy rotation, bot-detection evasion, or challenge-bypass tooling.
- Forge identity, submit legal/financial commitments, place real trades, deposits, paid-plan purchases, or irreversible account changes without explicit per-action approval.
- Store passwords, session cookies, recovery codes, or tokens in the skill file or project docs.

## Workflow

1. Confirm the target domain and purpose. Use the official site, e.g. `https://www.tradingview.com/` for TradingView.
2. Open the site with the browser tool or an operator-visible browser session.
3. Navigate normally to sign in.
4. Fill only fields the user has authorized for this site/account.
5. If CAPTCHA / 2FA / passkey / device trust appears:
   - Stop automation.
   - Tell the user exactly what is on screen.
   - Ask the user to complete that step manually.
   - Do not click challenge tiles, call solver APIs, or search for bypasses.
   - If the current browser tool is headless or not visible to the operator, do not pretend the user can take it over. Either give precise manual steps for the user’s own browser, or, when the host has a visible desktop, spawn/reuse a non-headless browser window with a persistent profile and remote-debugging port so the operator can complete the gate in the same session Hermes will later inspect.
6. After the user completes the gate, refresh the browser snapshot or DevTools probe and verify account state with visible, non-sensitive indicators.
   - If the browser page goes blank, refs become stale (`Unknown ref`), or the accessibility tree is empty, do not treat it as a login failure. Re-open the official login URL, reselect the normal sign-in method, and continue within the same authorized scope.
   - For TradingView specifically, a safe non-sensitive verification probe is `window.is_authenticated` plus `window.user.username`/`window.user.id` from the page context; report only the boolean/username, never secrets.
7. Continue only with the approved task scope.
8. If long-term automation is needed, look for compliant alternatives first:
   - official TradingView alerts/webhooks
   - export/download flows initiated by the user
   - read-only pages after authenticated handoff
   - broker/exchange official APIs for data or paper/demo trading

## Single-Session Login Pitfall

Some services/workflows may effectively keep only one browser instance logged in at a time. If the user says this is true for the target account, treat browser-context preservation as part of the login handoff:

1. Do not open a fresh browser or new profile unless the existing session is unrecoverable.
2. If the accessibility tree is empty or refs are stale, first try to refresh/reopen the official URL in the same browser session rather than starting a new one.
3. Put the login form in a ready state with "remember me" or equivalent checked, then stop for the user to complete CAPTCHA/2FA/device-trust in that exact session.
4. After the user says it is done, verify non-sensitive account state only.

See `references/tradingview-single-session-handoff.md` for the session-specific TradingView lesson that motivated this pitfall.

## Visible Browser Handoff Pattern

Use this when the user cannot see or control the browser-tool session because it is headless/remote, but the Hermes host has a visible desktop (`DISPLAY` / Wayland available):

1. Reuse an existing visible browser/profile if it is already the active authenticated instance for the target account. Do not open competing fresh sessions for single-session services.
2. Launch a visible browser with a dedicated persistent profile and DevTools port, for example:
   ```bash
   mkdir -p ~/.local/share/hermes-<site>-chrome
   chromium --user-data-dir="$HOME/.local/share/hermes-<site>-chrome" \
     --remote-debugging-port=9223 --no-first-run \
     --new-window 'https://example.com/login'
   ```
3. Tell the user exactly where the window is (workspace/window title when known) and ask them to complete CAPTCHA/2FA/login manually in that visible window.
4. After the user says done, verify the same browser session through `http://127.0.0.1:<port>/json/list` and Chrome DevTools Protocol. Report only non-sensitive facts such as authenticated boolean, username, current URL/title, and account/workspace visibility.
5. Keep the process/window alive for reuse. Document the profile path and debug port in the relevant project docs if future sessions should reuse it.

Pitfall: if the service allows only one active login/session, opening a fresh headless browser can invalidate the visible login and trigger more security checks. Prefer preserving the single visible persistent profile.

## TradingView-Specific Notes

- TradingView may trigger CAPTCHA, email verification, passkey prompts, or broker-specific authorization. Treat all as human-completed gates.
- Read-only watchlists, charts, alerts review, Pine Script editing, and paper-trading setup are generally safe after login when requested.
- Broker connection, deposits, live orders, paid subscriptions, tax/legal identity steps, and account recovery require explicit approval at the exact action.
- Prefer TradingView alert webhooks for automation rather than browser scraping where possible.

## Verification

Before saying login succeeded, verify one of:

- profile/avatar/account menu is visible,
- the expected watchlist/chart/account page loads,
- TradingView shows the user's signed-in workspace,
- or the user confirms the authenticated state.

For the visible-browser/DevTools pattern, see `references/tradingview-visible-browser-handoff.md` for the concrete TradingView session-preserving workflow and a minimal non-sensitive verification probe.

Report only non-sensitive verification evidence. Do not print passwords, cookies, session tokens, or recovery codes.

## Closeout

If the session discovers a legitimate API/export/webhook path that avoids repeated browser login friction, document that path in the relevant project docs or a new focused skill. If CAPTCHA appears repeatedly, treat it as a signal to reduce browser automation and use official integrations instead.