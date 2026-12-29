# NoosHome
A home network and server console: one page that tells you what is running, what is wrong and why. Vietnamese and English.

[Tiếng Việt](README.vi.md) · [Guide](docs/GUIDE.md) · [API](docs/API.md) · [Status](PROGRESS.md) · [Security](SECURITY.md)

![Overview, with demo data](docs/images/home.png)

## What it does
- **Host:** CPU, memory, disks, temperature, programs and systemd services, with history
- **Machines:** several machines on one page, with history and alerts. A small agent sends measurements and takes no commands. Save SSH addresses to open a terminal on them
- **Traffic:** data used per hour, day, month, program and container
- **Working now:** open Claude Code sessions, programs in terminals, SSH connections
- **Services:** Docker containers and Compose stacks. You see a preview before anything changes, and a failed stack update is rolled back when the old images are available
- **Network:** devices, open ports, every web page this machine serves, router and DNS checks
- **AdGuard Home:** statistics, rules, pause, and a 7-step check for "why do I still see ads?"
- **Alerts:** Telegram or webhook, with one message when things recover
- **Terminal:** a shell in the browser for the Owner. Off by default

![Working now, with demo data](docs/images/work.png)

## Try it
Needs Linux with Python 3.12 or newer. There is nothing else to install for the demo.
```bash
git clone https://github.com/Noosforge-Laboratory/nooshome.git && cd nooshome
./nooshome.sh demo                 # made-up data, http://127.0.0.1:8786
```

## Install
Uses systemd user services, no sudo, and listens on `127.0.0.1:8787` only.
```bash
deploy/install.sh
./nooshome.sh setup-code           # one-time code for the first account
```
Run it from the folder you keep: the services point at it. To reach it from elsewhere, use a VPN such as Tailscale. **Do not expose it to the Internet.** See [SECURITY.md](SECURITY.md).

## How it is built
Python standard library and plain JavaScript, no build step. The web server never talks to Docker; a small helper does, from a fixed list of operations. The only bundled library is [xterm.js](https://xtermjs.org) (MIT). Fonts are under the SIL Open Font License.

## Status
Early (v0.x), built and used on one Ubuntu laptop. [PROGRESS.md](PROGRESS.md) says what was tested for real and what was only simulated.

## License
[Apache-2.0](LICENSE). Bundled parts: [fonts](web/FONT-LICENSES.txt), [xterm.js](web/XTERM-LICENSE.txt).
