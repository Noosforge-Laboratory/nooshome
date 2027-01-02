# API

JSON over HTTP. Sign in with `POST /api/login`; the session is an HttpOnly cookie. Every request that changes something needs a matching `Origin`, `Content-Type: application/json` and the `X-CSRF` header from `/api/me`. Errors are `{"error": "vi\u001fen"}`: Vietnamese and English in one string. Roles: viewer < operator < owner; an operator also needs a grant for each container, unit, `adguard`, `router` or `wake`.

| Method | Path | Role | What it does |
|---|---|---|---|
| GET | `/status` | anyone | the status page, only when it is on; `?lang=vi` or `en` |
| GET | `/api/me` | anyone | who is signed in, CSRF token, language, demo flag |
| GET | `/api/state` | viewer | latest value of every source, each with its time, source and error |
| GET | `/api/history` | viewer | series: names, range=15m|1h|24h|7d|30d or start,end; gaps are null |
| GET | `/api/traffic` | viewer | data used: span=24h, 7d, 30d or 12m; totals, programs, containers, busy hours |
| GET | `/api/speed` | viewer | card speed every 2 seconds, last 10 minutes, memory only |
| GET | `/api/connections` | operator | open TCP connections, live only, never stored |
| GET | `/api/procs` | viewer | top processes near a moment (at) |
| GET | `/api/events` | viewer | timeline |
| GET | `/api/incidents` | viewer | incidents, rules and silences |
| GET | `/api/outages` | viewer | outages over a period |
| GET | `/api/story` | viewer | today's story |
| GET | `/api/calendar` | viewer | 168 hourly cells |
| GET | `/api/logs` | operator | kind=container|unit, id; secrets are masked, 1000 lines at most |
| GET | `/api/audit` | owner | who did what |
| POST | `/api/plan` | operator | preview a change: kind, target, verb, args. Changes nothing |
| POST | `/api/plan/<pid>/run` | operator | confirm it. Runs once, after checking rights and state again |
| GET | `/api/plan/<pid>` | operator | progress and result |
| GET | `/api/desk` | owner | switches allowed for this desk and for fixed commands, with their state |
| POST | `/api/power/cancel` | owner | cancel a planned shutdown |
| POST | `/api/incidents/<iid>/ack` | operator |  |
| POST | `/api/silences` | operator |  |
| POST | `/api/maintenance` | owner | name, rule or `*`, days (0 is Monday), start `HH:MM` in Vietnam time, minutes |
| DELETE | `/api/maintenance/<i>` | owner |  |
| DELETE | `/api/silences/<i>` | operator |  |
| POST | `/api/rules/<r>` | owner |  |
| POST | `/api/services` | owner | name, type, target, and optionally container and keyword (http and https) |
| PATCH | `/api/services/<i>` | owner | keyword, shown (on the status page) |
| DELETE | `/api/services/<i>` | owner |  |
| POST | `/api/devices` | operator |  |
| PATCH | `/api/devices/<i>` | operator |  |
| GET | `/api/adguard/log` | operator | recent queries, read live and not stored |
| GET | `/api/adguard/check` | viewer | is a name blocked |
| GET | `/api/adguard/rules` | operator | your own rules |
| GET | `/api/adguard/upstreams` | operator | upstream DNS servers (changed through /api/plan) |
| POST | `/api/lan` | owner | Wi-Fi access: read or switch |
| GET | `/api/lan` | owner | Wi-Fi access: read or switch |
| POST | `/api/wizard/token` | operator | make a one-time test name |
| POST | `/api/wizard/run` | operator | the 7-step check |
| POST | `/api/setup` | anyone | first Owner, needs the one-time code |
| POST | `/api/login` | anyone |  |
| POST | `/api/logout` | viewer |  |
| POST | `/api/password` | viewer |  |
| GET | `/api/users` | owner |  |
| POST | `/api/users` | owner |  |
| PATCH | `/api/users/<i>` | owner |  |
| GET | `/api/settings` | owner |  |
| POST | `/api/settings` | owner |  |
| POST | `/api/notify/test` | owner | send a test message to every channel that is on; gives the error of each, or null |
| POST | `/api/backup` | owner | back up now |
| POST | `/api/automations` | owner |  |
| DELETE | `/api/automations/<i>` | owner |  |
| POST | `/api/agents/pair` | owner | make a pairing code (name) |
| DELETE | `/api/agents/<i>` | owner | revoke a machine |
| GET | `/api/ssh` | owner | saved SSH machines |
| POST | `/api/ssh` | owner | save one: name, host, user, port. No password or key |
| DELETE | `/api/ssh/<i>` | owner |  |
| GET | `/api/working` | operator | open Claude sessions, programs in terminals, SSH connections; secrets in commands are masked |
| GET | `/api/bots?span=7d\|30d\|90d` | operator | bots named in the settings, Claude tokens per day, bot, model and folder; no conversation text |
| GET | `/api/cloudflare?span=24h\|7d\|30d` | owner | every connected Cloudflare account: requests and errors today, Workers, D1 databases and a chart; kept for a minute. An account that fails has only `error` |
| GET | `/api/cloudflare/<name>/<account>/<worker>` | owner | last 24 hours and the latest deployments. Going back is a plan: kind `cloudflare`, verb `rollback`, args `version` |
| GET | `/api/terms` | owner | terminals and SSH addresses |
| POST | `/api/terms/unlock` | owner | the password again; lasts until 2 hours without a key press |
| POST | `/api/terms/lock` | owner | ask for the password again |
| POST | `/api/terms` | owner | open a shell (cols, rows), or SSH to a saved machine (host: its id) |
| POST | `/api/terms/<id>/input` | owner | keys, base64 |
| POST | `/api/terms/<id>/resize` | owner | cols, rows |
| DELETE | `/api/terms/<id>` | owner | end a shell and everything in it |
| GET | `/api/terms/<id>/stream` | owner | its output as server-sent events; the event id is the position, so a reconnect misses nothing |
| GET | `/api/portal` | owner | members' apps, limits and the connection. `enabled: false` when off, `down: true` when the runner does not answer |
| GET | `/api/portal/<name>/logs` | owner | build and run log of one app, secrets masked |
| POST | `/api/portal/<name>/approve` | owner | let the app run. sha: the commit you looked at; refused if the code changed since |
| POST | `/api/portal/<name>/public` | owner | on: true for anyone, false for members only |
| POST | `/api/portal/<name>/<verb>` | owner | refuse, start, stop, redeploy or remove. All portal changes are in the audit log |
| GET | `/api/stream` | viewer | server-sent events with new measurements; ends when the session does |

Plan kinds: `container` (start, stop, restart), `unit` (restart), `adguard` (pause, resume, add_rule, remove_rule, set_upstreams), `device` (pause, resume, OpenWrt only), `stack` (update), `power` (reboot, poweroff). No plan runs a free command or deletes anything. Only the terminal runs commands. It is off until `nooshome terminal enable`, needs the Owner and the password again, refuses requests from the Internet (Funnel or a public address), and writes unlock, open and close to the audit log. What is typed is not logged.

Agents use a separate port (8789, off by default): `POST /pair` and `POST /push`, signed with HMAC-SHA256 over time, nonce and body. A push holds `metrics`, `info`, `disks`, `failed` (service names) and `containers` (name, state, unhealthy). Machine alerts use the same rules as this machine, with the target `name · what`.
