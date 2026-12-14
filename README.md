# ha-parentsquare

[![CI](https://github.com/fisherbln/ha-parentsquare/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/fisherbln/ha-parentsquare/actions/workflows/ci.yml)
[![Prek](https://github.com/fisherbln/ha-parentsquare/actions/workflows/prek.yml/badge.svg?branch=master)](https://github.com/fisherbln/ha-parentsquare/actions/workflows/prek.yml)
[![HACS validation](https://github.com/fisherbln/ha-parentsquare/actions/workflows/hacs.yml/badge.svg?branch=master)](https://github.com/fisherbln/ha-parentsquare/actions/workflows/hacs.yml)
[![CodeQL](https://github.com/fisherbln/ha-parentsquare/actions/workflows/codeql.yml/badge.svg?branch=master)](https://github.com/fisherbln/ha-parentsquare/actions/workflows/codeql.yml)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Home Assistant integration for the unofficial, read-only ParentSquare client.

This fork of [`joebeeson/ha-parentsquare`](https://github.com/joebeeson/ha-parentsquare) reads ParentSquare's authenticated parent web experience via the pinned [`parentsquare-client`](https://github.com/joebeeson/parentsquare-client) library (`v0.2.4`) plus local feed and notice parsers. ParentSquare does not publish a parent-facing API, so this may stop working when the service changes. It is not affiliated with or endorsed by ParentSquare, Inc. Review ParentSquare's current terms and your district's policies before installing it.

## What it provides

- **Calendars:** one combined ParentSquare calendar with available school events, plus an individually selectable calendar for each discovered school;
- **School and group feeds:** polls school feeds and selected group feeds (group discovery is cached for 6 hours, and per-school group or notice errors are isolated so one unavailable endpoint does not fail the whole refresh);
- **Enclosing-card feed parser & 255-char safety:** parses post titles and authors across enclosing `div.ps-box` cards, strips trailing `"Read More"` markers, falls back to summary snippets for untitled posts, and caps sensor states at Home Assistant's 255-character limit;
- **School alerts & notices (`/schools/{id}/notices`):** exposes a `Latest alert` sensor (with a bounded 10-alert `alerts` attribute and short excerpts) plus a `New alert` event entity (`alert` event type), baselined on first run so historical alerts do not fire on setup or upgrade;
- **Post event & sensors:** a `New post` event entity (`post` event type) with a small, automation-safe payload, `Latest post`, `Recent post count`, a bounded `Recent posts` sensor (up to 20 records with source links and short excerpts), and per-school / per-group latest and count sensors;
- **Device grouping:** all entities are grouped under a shared **ParentSquare** service device;
- **Students & groups:** parent-visible students are tracked by stable ID, and discovered groups keep the IDs of linked students when ParentSquare supplies that relationship;
- **Config-flow sign-in & persistent sessions:** supports six-digit MFA challenges (including same-origin MFA `redirect_url` completion), stores session cookies in Home Assistant's private `Store` so sessions survive restarts and options discovery without repeated sign-ins, and supports automatic reauthentication if a session expires;
- **Redacted diagnostics:** includes a Home Assistant diagnostics download reporting entity/poll counts, school IDs, and session/cache health while omitting credentials, cookies, student names, and post content.

Post bodies, attachments, conversations, forms, sign-ups, replies, acknowledgements, and action extraction are intentionally not exposed. The integration stores the ParentSquare password in the Home Assistant config entry so sessions can be renewed without manual intervention. Home Assistant protects config-entry data and `.storage`; use the integration only on an instance you trust.

## Installation

For development, copy `custom_components/parentsquare` into the Home Assistant `config/custom_components` directory, or add `fisherbln/ha-parentsquare` as a custom Integration repository in HACS / Home Assistant Marketplace (tracking `master`). Restart Home Assistant, then add **ParentSquare** from **Settings → Devices & services**.

After setup, open the ParentSquare integration's **Configure** action to choose which schools are included, whether to keep the combined calendar, whether to include groups without linked students, and which group feeds should be polled. Groups linked to students are enabled by default; the unassigned-groups toggle keeps the complete group catalog available when needed. Group choices include the linked student names when ParentSquare provides that association. School calendars are filtered by ParentSquare's stable school identifiers. Group feeds currently contribute posts; ParentSquare does not expose a verified group-specific calendar endpoint in this release, so they are not presented as calendars.

## Dashboard and automation examples

The `Recent posts` sensor (`sensor.recent_posts`) is intended as the central dashboard feed. Its `posts` attribute is bounded to the most recent 20 records and includes title, timestamp, source URL, school/group IDs and names, and a short excerpt. A Markdown card can make those source URLs clickable:

```yaml
type: markdown
title: ParentSquare
content: |
  {% set posts = state_attr('sensor.recent_posts', 'posts') or [] %}
  {% if not posts %}
  No recent posts.
  {% else %}
  {% for post in posts %}
  - [{{ post.title }}]({{ post.source_url }}) · {{ post.school_name }}{% if post.group_name %} · {{ post.group_name }}{% endif %}
  {% endfor %}
  {% endif %}
```

Templates can filter the same records by stable source ID, for example with `selectattr('school_id', 'equalto', 12345)` or `selectattr('group_id', 'equalto', 67890)`. The IDs are the source's IDs and are not inferred from a child's name or from post prose.

To react to urgent school alerts (such as weather closings), trigger on `event.parentsquare_new_alert`:

```yaml
alias: "ParentSquare: Flag unexpected school closing"
trigger:
  - trigger: state
    entity_id: event.parentsquare_new_alert
condition:
  - condition: template
    value_template: >
      {% set title = (trigger.to_state.attributes.title | default('')) | lower %}
      {{ 'snow day' in title or 'school closed' in title or 'schools closed' in title or 'will be closed' in title }}
action:
  - action: input_boolean.turn_on
    target:
      entity_id: input_boolean.school_closed
```

## Privacy and removal

The integration makes cloud requests on a roughly 15-minute schedule (with group catalog discovery cached for 6 hours). In Home Assistant's private `.storage`, it keeps bounded post and notice ID histories for duplicate suppression along with the session cookies needed to avoid repeated logins, and sends no writes to ParentSquare. Removing the config entry stops polling and automatically deletes both the history and session storage files; remove the custom component directory afterward if uninstalling completely. Do not include real posts, cookies, credentials, student names, or private calendar URLs in bug reports; use synthetic fixtures instead.

## Development

Run the test and quality commands from the repository root (`uv run pytest`, `uv run ruff check custom_components tests`, `uv run ruff format --check custom_components tests`, `uv run pyrefly check`). The CI job uses Home Assistant's current Python runtime (`3.14.2`) and exercises the integration against the pinned Home Assistant release. Tagged releases package the HACS component and publish it as a GitHub release artifact.

See [docs/releasing.md](docs/releasing.md) for the tag and HACS artifact flow.

## Credits

- This repository is a fork of
  [joebeeson/ha-parentsquare](https://github.com/joebeeson/ha-parentsquare) by
  Joe Beeson (MIT), which is built on his
  [parentsquare-client](https://github.com/joebeeson/parentsquare-client)
  library.
- The school notices parser and the ParentSquare page paths are adapted from
  [thehesiod/psquare-mcp](https://github.com/thehesiod/psquare-mcp) by
  Alexander Mohr (MIT). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
