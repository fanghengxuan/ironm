# Security Policy

IronM handles health data: body measurements, lab results, injuries, meals and training. We would rather hear about a suspected problem that turns out to be nothing than not hear about a real one.

## Reporting a vulnerability

**Do not open a public issue for a security report.**

Use one of:

- **GitHub private advisory** — [Report a vulnerability](https://github.com/thetahealth/ironm/security/advisories/new)
  (preferred: keeps the discussion attached to the repo and lets us credit you on the published advisory)
- **Email** — security@thetahealth.ai

Please include enough to reproduce: the affected version or commit, whether it is the online version or a self-hosted copy, and the steps. If a proof of concept touches health data, use made-up data — a synthetic reproduction is worth more to us than a real one.

### What to expect

| | |
| --- | --- |
| Acknowledgement | within 3 business days |
| Initial assessment | within 10 business days |
| Fix or mitigation plan | communicated with the assessment |
| Public disclosure | coordinated with you, after a fix ships |

We will credit you unless you ask us not to.

## Scope

**In scope** — this repository (`ironm_agent/`, the web app, `scripts/`, `docker/`, `compose.yaml`) and the online test deployment at <https://ironm.mirobody.ai>. Of particular interest:

- Cross-user data access — anything that lets one account read or change another's plans, training logs, memory, photos or chats
- The agent tool surface: prompt injection through an uploaded photo, a report, a video transcript or a creator's plan that reaches a tool call
- A user's model API key, or other secrets, in logs, error paths or responses
- The web app loading from or sending to a third-party site

**Upstream** — the health-data engine in `vendor/mirobody/` is covered by [mirobody's security policy](https://github.com/thetahealth/mirobody/blob/main/SECURITY.md). If you are unsure which side a problem is on, send it to us anyway.

**Out of scope** — findings that require an attacker who already has host or database access, and reports from automated scanners without a demonstrated impact.

## Running your own copy safely

The defaults are tuned for **one person on their own computer**. Before anything reachable by others:

- The app listens on `127.0.0.1` only, both with `scripts/start.sh` and in `compose.yaml`. Put it behind TLS before exposing it.
- Both self-hosted setups load `config/selfhost.yaml`, which removes mirobody's demo accounts and their public sign-in code. Keep it that way.
- Keep `.env` out of version control and readable only by you (`chmod 600 .env`). Do not copy keys between deployments.
- Go through mirobody's [deployment checklist](https://github.com/thetahealth/mirobody/blob/main/SECURITY.md#deploying-mirobody-safely); it applies here too.

Self-hosting means the data stays on your infrastructure, and so does the responsibility for it. IronM is Apache-2.0 licensed and provided without warranty; it is not a medical device and its output is not medical advice.

## What the server calls off your machine

| Destination | When | What is sent |
| --- | --- | --- |
| The model behind the user's own key | every question; reading a photo or report | the question, the data the agent reads for it, the photo |
| Open-Meteo (weather, air quality, place search) | when the home page or a plan uses the weather | coordinates rounded to about 1 km, or the city name typed |
| OpenStreetMap Nominatim | to name the city after the browser shares its location | coordinates rounded to about 10 km |
| Tavily | only when `TAVILY_API_KEY` is set and the agent searches the web | the search words |
| GitHub releases, image sites listed in `ironm_agent/*_images.yaml` | at install | download requests; nothing about you |

Speech and video are transcribed on the server itself. Everything else, including mirobody's own calls (see its policy), stays in your PostgreSQL and data directory. There is no telemetry.

## Supported versions

Fixes land on `main`. There are no versioned releases to backport to — please track the latest.
