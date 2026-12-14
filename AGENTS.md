# AGENTS.md — fisherbln/ha-parentsquare

Instructions and background for coding agents (Antigravity, Claude Code and others) working on this repository. Read all of it before changing anything.

## What this is

A Home Assistant custom integration that reads a parent's ParentSquare account (school posts, calendars, groups). It is a fork of [joebeeson/ha-parentsquare](https://github.com/joebeeson/ha-parentsquare) made on Dec 14, 2026. The upstream integration uses the [joebeeson/parentsquare-client](https://github.com/joebeeson/parentsquare-client) library, pinned in `manifest.json` to `v0.2.4` and installed from GitHub.

ParentSquare publishes no API for parents. Both upstream projects, and every other project found (thehesiod/psquare-mcp and a copy of it), work by reading ParentSquare's logged-in web pages. Everything here can break whenever ParentSquare changes its site.

## Personal context

Details about the owner's household and Home Assistant setup are kept out of this public repository. If `.agents/rules/personal.md` exists in your checkout (it is git-ignored), read it: it names the school, the Home Assistant entities this should connect to, and the owner's working preferences. Never commit it or copy its contents into tracked files.

## How it is installed

- Marketplace custom repository: `fisherbln/ha-parentsquare`, category integration, installed from the default branch `master`. The repo has no GitHub releases yet, so the Marketplace installs the latest commit of `master`.
  - Installing a named branch through the Marketplace installed `master` instead. Put changes meant for testing on `master`.
- After installing new code: run the Marketplace's "update information", download it, then restart Home Assistant. Ask the owner before every restart, because a restart briefly takes the whole house's devices offline.
- Debug logging: set the integration's log level to DEBUG (it resets at restart). Setup errors are logged at WARNING by `custom_components.parentsquare.config_flow`.
- There is no config entry yet, because setup has never succeeded.

## Changes made in this fork

1. `54ea0cc` — The setup flow used to catch every exception and show one of two generic messages without logging anything. It now logs the real error, runs sign-in and account discovery as separate steps, and has its own form errors: `no_schools`, `rate_limited`, `access_denied` (see `strings.json` / `translations/en.json`). Version 0.4.5.
2. `494dbf6` — `custom_components/parentsquare/api.py` adds `ParentSquareClient`, a subclass of the library's `AsyncParentSquareClient`, used everywhere the integration creates a client. Upstream checks for an existing session by loading `www.parentsquare.com/`. When you're not signed in, that address is ParentSquare's public marketing site (WordPress), which answers scripted requests with HTTP 403, and upstream treated that as fatal. The subclass treats any non-signed-in answer from the front page as "not signed in yet" and goes on to `/signin`, the same rule psquare-mcp uses. Version 0.4.6.

## Current status: blocked at sign-in (Dec 14, 2026)

With both fixes installed, setup still fails with `access_denied`: ParentSquare answers the real sign-in requests (`GET /signin` / `POST /sessions`) with HTTP 403. This happens from the owner's home connection, so it is not a datacenter-IP block. psquare-mcp's code notes that ParentSquare refuses clients that don't present as a browser.

The previous agent (Claude) stopped here on purpose. Getting further would mean making the client imitate a real browser closely enough to get past ParentSquare's bot protection. Claude declined, and an automated safety check blocked even a single diagnostic request with spoofed browser headers. A bypass like that would also break whenever ParentSquare tightens its checks, quietly taking down the automations that depend on it.

Before working on sign-in again, ask the owner how to proceed, and take into account ParentSquare's terms of service and the district's policies (the upstream README asks users to review them).

## Supported alternatives (no scraping)

- **ParentSquare calendar subscription link**: each parent can get a personal iCal URL from the ParentSquare calendar ("subscribe"). It includes events for all of the parent's groups, classes and grades. Add it to Home Assistant with the built-in Remote Calendar integration. The URL is a secret: anyone who has it can read the calendar.
- **ParentSquare email notifications**: posts and urgent alerts arrive by email. Home Assistant's built-in IMAP integration can watch for them, and an automation can react to a closing alert.

## Useful knowledge from other projects

- psquare-mcp (MIT): `src/parentsquare_mcp/config.py` lists the site's paths. Among them: `/schools/{id}/feeds`, `/schools/{id}/calendars.ics` (a school's calendar as ICS, needs a session), `/schools/{id}/notices` (alerts and secure documents, the likely place for closing alerts), `/schools/{id}/groups/{gid}/feeds`, and JSON at `/api/v2/schools/{id}`. Its parsers are in `src/parentsquare_mcp/parsers/`.
- A signed-in session is detected by a numeric `gon.user_id` in a page. A signed-out page has `gon.user_id=null`, and a signed-in root page can still be titled "Sign In | …", so don't detect sessions by the page title.
- Sign-in flow: `GET /signin` (CSRF token from `<meta name="csrf-token">`), then `POST /sessions` with `utf8`, `authenticity_token`, `session[email]`, `session[password]`, `commit=Sign In`. Multi-factor sign-in redirects to `/signin?mfa_required=true&contact_method=…&contact_value=…`, then `POST /mfa/submit` with JSON and the `X-CSRF-Token` from that page.

## Rules

- Never commit or log credentials, session cookies, real posts, student names, or private calendar URLs. Use made-up test data (the upstream README asks the same).
- Keep the integration read-only: no writes to ParentSquare of any kind.
- Do not add measures to get past ParentSquare's bot protection, browser checks, rate limits or multi-factor sign-in. If ParentSquare refuses a request, report it with the logged error and stop.
- Prefer local, built-in Home Assistant features (Remote Calendar, IMAP) over scraping when they can do the job.
- The owner reviews changes; see `.agents/rules/personal.md` for how they like work handed over.
- Upstream is joebeeson's. Credit it, keep the MIT license, and keep the fork's changes small and readable so they could be offered upstream.
