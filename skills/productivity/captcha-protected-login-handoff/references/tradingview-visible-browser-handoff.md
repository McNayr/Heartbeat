# TradingView visible-browser login handoff

Session learning captured 2026-06-13.

## Problem

TradingView login/CAPTCHA/device-trust gates could not be completed by the user inside the default browser tool because that session was headless/remote. Repeated fresh browser logins also risked account-protection triggers, and the operator observed that the TradingView workflow effectively behaves like a single active logged-in browser instance.

## Successful pattern

1. Spawn or reuse a visible Chromium window on the host desktop with a dedicated persistent profile and a remote debugging port:

```bash
mkdir -p ~/.local/share/hermes-tradingview-chrome
chromium \
  --user-data-dir=~/.local/share/hermes-tradingview-chrome \
  --remote-debugging-port=9223 \
  --no-first-run \
  --new-window 'https://www.tradingview.com/accounts/signin/'
```

2. Tell the operator to use that exact visible window to log in, complete CAPTCHA/2FA/device prompts, and leave Remember me checked.
3. After the operator says done, inspect the same session via Chrome DevTools Protocol at `http://127.0.0.1:9223/json/list` rather than opening a new browser context.
4. Verify only non-sensitive indicators, e.g. TradingView page URL/title, `window.is_authenticated`, and `window.user.username`.
5. Keep the window/profile alive for future TradingView work.

## Minimal DevTools verification idea

Fetch `http://127.0.0.1:9223/json/list`, connect to the page `webSocketDebuggerUrl`, and evaluate:

```js
(() => ({
  auth: !!window.is_authenticated,
  user: window.user && (window.user.username || window.user.pro_username || window.user.id),
  href: location.href,
  title: document.title
}))()
```

Do not print or store cookies, passwords, tokens, recovery codes, or screenshots containing secrets.

## TradingView-specific pitfall

If TradingView is already logged in in one browser/profile, opening another fresh browser may force a new login or invalidate the previous session. Reuse the persistent visible profile wherever possible.