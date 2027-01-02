# Changelog

All notable changes to NoosHome are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org).

## [Unreleased]

### Added
- Bots & AI page: the bots running on this machine, Claude tokens per day, bot, model and folder, and which services and container groups are working right now. Conversations are never stored. It can also show how much of a prepaid token plan is left.
- Portal: members of the GitHub organisation sign in, open the team's systems and ask to run a project. The Owner approves each app once on the new Portal page. See [docs/PORTAL.md](docs/PORTAL.md).
- App runner: a separate service that builds and runs approved apps in containers without network. It calls out to the portal, so no port is opened.
- Services: a check can require a text in the page, and every service shows its uptime over 24 hours, 7 days and 30 days.
- Status page at `/status`: read only, no sign-in, with the names and states of the services the Owner picks. Off by default.
- Weekly maintenance times on the Incidents page: incidents are recorded but no message is sent.
- Alerts can also go to ntfy and Discord, and a button in Settings sends a test message.
- Wake-on-LAN: wake a machine from the Devices page. Operators need the new `wake` right.
- Disk health (SMART): temperature, wear and unreadable parts of every disk, with an alert. Needs one small root job, `sudo bash deploy/measure-disks.sh`.

- Telegram bot, off by default: menus with buttons for the machine, network, Claude sessions, other bots, containers, services, portal, remote access and power. It also has a digest twice a day, notes, reminders, a file inbox, an internet speed test and a chatbot. It answers one Telegram account only, and every change goes through the same preview as on the web. See the [Guide](docs/GUIDE.md).
- The Telegram bot sends charts as pictures, in the same style as the web page: machine, network, tokens and other machines, from one hour to 30 days. Needs `python3-pil`; without it the charts are text.
- Optional agent for the Telegram bot: a message can start Claude Code on this machine. It reads and searches right away, and changes something only after the Owner presses a button. Off by default, `nooshome bot agent-on`. It uses the Claude Code sign-in, or an API key with `bot.agent.key_file`.
- Cloudflare page for the Owner: all connected accounts together, requests and errors per hour or day, every Worker with its deployments, and D1 databases. A Worker can go back to an earlier version through the usual preview, and it is written in the audit log.
- Cloudflare in the Telegram bot: Workers with requests, errors and deployments, D1 databases, a chart, a line in the digest and a message when the daily limit is near or a Worker fails often. A Worker can go back to an earlier version after a preview and a button. `nooshome cloudflare link`.
- Switches for this desk (volume, night light, screen lock) and for your own fixed commands, run by the helper from a closed list.
- Quiet hours for alerts: at night only serious incidents are sent, the rest waits until morning.
- Alerts when a bot is not running, and when a token plan is almost used up or ends soon.
- Telegram alerts can read the bot token from a file, show the measured value, and leave out machines that are often off (`notify.mute`).

### Changed
- A planned restart or shutdown now waits at least one minute after it is confirmed, so there is time to cancel.
- An incident that begins during a silence and is still there afterwards is now reported when the silence ends. Before, nobody was told.
- Host numbers on an open page are measured every second. History and alerts still use the 5-second samples.
- Internet, DNS and the router are checked every 10 seconds instead of 30. An alert now needs 7 failures in a row, so it still takes about a minute. Services keep their own 30-second interval.
- The top bar no longer says how long ago the last measurement was. It still warns when the page loses its connection.

### Fixed
- After a restart, the home network port now opens by itself when the network card gets its address late. Before, it stayed closed until NoosHome was restarted.

## [0.3.0] - 2026-12-29

### Added
- Machines page: this machine and others on one page, with history and a detail page for each.
- The agent also sends disks, temperature, failed services and containers.
- Alerts for each machine: CPU, memory, disks, failed services, unhealthy containers and lost connections.
- Saved SSH machines, opened in the browser terminal with the SSH keys the server already has.

### Changed
- README in English and Vietnamese follows the Noosforge template, with new screenshots.
- Pairing moved from Settings to the Machines page.
- The agent port waits for its network address instead of stopping the console.

## [0.2.0] - 2026-12-29

First version in this repository.

### Added
- Host, traffic, links, ports, services, devices, DNS, incidents, story and log pages.
- Working now page and an optional terminal in the browser, for the Owner only.
- Apache-2.0 license, security policy, contributing guide and automated tests.
