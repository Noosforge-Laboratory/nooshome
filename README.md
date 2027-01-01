<a id="top"></a>

<div align="center">

<img src="web/icon.svg" alt="NoosHome" width="96">

<h1>NoosHome</h1>

<p><b>Self-hosted home network and server console, in Vietnamese and English</b></p>

<p>One page shows what is running, what is broken and why.<br>It runs on your own machine and asks before it changes anything.</p>

<p>
<img src="https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+">
<img src="https://img.shields.io/badge/JavaScript-no_build-F7DF1E?style=flat-square&logo=javascript&logoColor=black" alt="JavaScript">
<img src="https://img.shields.io/badge/SQLite-history-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite">
<img src="https://img.shields.io/badge/systemd-user_services-30302f?style=flat-square&logo=systemd&logoColor=white" alt="systemd">
<img src="https://img.shields.io/badge/Docker-optional-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-2EAD33?style=flat-square" alt="Apache-2.0"></a>
</p>

<p>
<a href="#usage"><b>Try the demo</b></a> · <a href="#install"><b>Install</b></a> · <a href="#architecture"><b>Architecture</b></a> · <a href="docs/API.md"><b>API</b></a> · <a href="#documentation"><b>Documentation</b></a> · <a href="README.vi.md"><b>Tiếng Việt</b></a>
</p>

</div>

---

> **Status:** v0.3, early. Built and used on one Ubuntu laptop. Watching a second machine and the Windows agent have not been tried on real machines yet. [PROGRESS.md](PROGRESS.md) (in Vietnamese) lists what was tested for real and what was only simulated.

> **Author:** Nguyễn Huỳnh Đăng Nhựt ([@nhdnhut](https://github.com/nhdnhut))

> **Why we built it**
>
> A home server has containers, services, a router, DNS and ad blocking, each with its own page and its own logs. When something stops, you have to look through all of them. NoosHome puts them on one page, says which part is broken, and shows the evidence.

![Overview: what is running and what needs a look](docs/images/home.png)

| Machines | Working now |
|---|---|
| ![Several machines on one page](docs/images/machines.png) | ![Open Claude Code sessions and programs in terminals](docs/images/work.png) |

![Portal: a member's app waits for the owner to approve it](docs/images/portal.png)

Real screenshots of the demo mode, which uses made-up data.

## Features

| Part | What it does |
|---|---|
| **Host** | CPU, memory, disks and their health (SMART, needs one small root job), temperature, programs and systemd services, with history |
| **Machines** | Several machines on one page, with history and alerts. A small agent sends measurements and takes no commands |
| **Traffic** | Data used per hour, day, month, program and container |
| **Working now** | Open Claude Code sessions, programs in terminals, SSH connections |
| **Bots & AI** | Your background bots, Claude tokens per day, bot, model and folder, and which services are working right now. Set up in the [Guide](docs/GUIDE.md) |
| **Services** | Docker containers and Compose stacks. You see a preview before anything changes, and a failed stack update is rolled back when the old images are available |
| **Network** | Devices, open ports, every web page this machine serves, router and DNS checks. Wakes a sleeping machine (Wake-on-LAN) |
| **Uptime** | Checks web pages (also for a text they must contain), ports and DNS, with uptime over 24 hours, 7 and 30 days. An optional read-only status page. Off by default |
| **AdGuard Home** | Statistics, rules, pause, and a 7-step check for "why do I still see ads?" |
| **Alerts** | Telegram, ntfy, Discord or webhook, with one message when things recover. Weekly maintenance times keep it quiet |
| **Telegram bot** | Look at everything and press the same buttons from your phone. Digest twice a day, charts, reminders, notes and a chatbot. An optional agent (Claude Code) searches and does work on this machine, and asks before it changes anything. Off by default |
| **Terminal** | A shell in the browser, or SSH to a saved machine. Owner only, off by default |
| **Portal** | Members of your GitHub organisation ask to put a project online. You approve it once, and it runs here in a locked container. Off by default |

## Architecture

```mermaid
flowchart LR
  you["Your browser"] -- "127.0.0.1:8787<br/>Wi-Fi :8788" --> web["Web console"]
  web --> db[("SQLite")]
  web -- "local socket" --> helper["Helper"]
  helper --> sys["Docker · systemd"]
  web -- "local socket" --> term["Terminal"]
  agent["Agent on another machine"] -- "HMAC · TLS :8789<br/>measurements only" --> web
  tg["Telegram"] -- "bot calls out,<br/>no open port" --- bot["Bot"] -- "local socket" --> web
  web --> alert["Telegram · webhook"]
```

| Layer | Implementation |
|---|---|
| Interface | Plain JavaScript, no build step |
| Web console | Python standard library, live updates over server-sent events |
| Helper | The only part that talks to Docker and systemd. It accepts a short list of operations |
| Terminal | A separate service, so open shells survive a restart of the console |
| Telegram bot | A separate service. It reaches the console through a local socket with a fixed list of requests |
| Storage | SQLite in your home folder |
| Agent | One Python file. It sends signed measurements and takes no commands |

The Wi-Fi, terminal and agent parts are off by default.

## Install

You need Linux with systemd, Python 3.12 or newer, `git`, `curl` and `openssl`. Docker is optional.

1. Download it to a folder you will keep. The services run from there.

   ```sh
   git clone https://github.com/Noosforge-Laboratory/nooshome.git
   cd nooshome
   ```

2. Install it as services of your own user. This needs no `sudo`.

   ```sh
   deploy/install.sh
   ```

3. Get the one-time code for the first account.

   ```sh
   ./nooshome.sh setup-code
   ```

4. Open http://127.0.0.1:8787, enter the code, then choose a name and password.

To remove it and keep your data, run `deploy/uninstall.sh`.

## Usage

To look around without installing, start the demo and open http://127.0.0.1:8786. It touches nothing real.

```sh
./nooshome.sh demo
```

| To do this | Run |
|---|---|
| Look at this machine, read only | `./nooshome.sh check` |
| Allow restarting a container from the page | `./nooshome.sh allow container NAME` |
| Turn the browser terminal on | `./nooshome.sh terminal enable` |
| Receive measurements from other machines | `./nooshome.sh agents enable --address IP` |
| Back up history, settings and accounts | `./nooshome.sh backup` |

After turning on the terminal or the agent port, run `systemctl --user restart nooshome`.

## Limits

- Linux only. The agent for other machines also has Windows code, which has not been run on a real Windows machine.
- It measures the traffic of its own machine. Totals for the whole home need a router that runs OpenWrt.
- It does not scan the network, so a device that never spoke to this machine is missing.
- While the machine sleeps, nothing is measured and no alert is sent.

## Documentation

| Document | Content |
|---|---|
| [Guide](docs/GUIDE.md) | Common commands and the steps that need `sudo` (in Vietnamese, with a short English summary) |
| [API](docs/API.md) | Endpoints and the agent protocol |
| [Portal](docs/PORTAL.md) | Putting a project online, limits, how it works and how to set it up |
| [Changelog](CHANGELOG.md) | What changed in each version |
| [Progress](PROGRESS.md) | What was tested for real and what was simulated (in Vietnamese) |

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) for this project, and the [Noosforge guide](https://github.com/Noosforge-Laboratory/.github/blob/main/CONTRIBUTING.md).

## Security

**Do not expose NoosHome to the Internet.** To reach it from elsewhere, use a VPN such as Tailscale. To report a problem, follow [SECURITY.md](SECURITY.md) and do not open a public issue.

## License

[Apache-2.0](LICENSE). Bundled parts: [fonts](web/FONT-LICENSES.txt) under the SIL Open Font License, [xterm.js](web/XTERM-LICENSE.txt) under MIT.

---

<p align="center"><sub>Built by <b><a href="https://github.com/Noosforge-Laboratory">Noosforge</a></b> · <a href="#top">Back to top ↑</a></sub></p>
