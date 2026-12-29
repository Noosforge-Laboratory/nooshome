<img src="web/icon.svg" width="96" alt="">

# NoosHome

Self-hosted home network and server console, in Vietnamese and English.

**English** · [Tiếng Việt](README.vi.md)

> **Status:** v0.3, early. Built and used on one Ubuntu laptop. Watching a second machine and the Windows agent have not been tried on real machines yet. [PROGRESS.md](PROGRESS.md) (in Vietnamese) lists what was tested for real and what was only simulated.

![Overview: what is running and what needs a look](docs/images/home.png)

| Machines | Working now |
|---|---|
| ![Several machines on one page](docs/images/machines.png) | ![Open Claude Code sessions and programs in terminals](docs/images/work.png) |

Screenshots use made-up demo data.

## Features

- **Host:** CPU, memory, disks, temperature, programs and systemd services, with history
- **Machines:** several machines on one page, with history and alerts. A small agent sends measurements and takes no commands
- **Traffic:** data used per hour, day, month, program and container
- **Working now:** open Claude Code sessions, programs in terminals, SSH connections
- **Services:** Docker containers and Compose stacks. You see a preview before anything changes, and a failed stack update is rolled back when the old images are available
- **Network:** devices, open ports, every web page this machine serves, router and DNS checks
- **AdGuard Home:** statistics, rules, pause, and a 7-step check for "why do I still see ads?"
- **Alerts:** Telegram or webhook, with one message when things recover
- **Terminal:** a shell in the browser, or SSH to a saved machine. Owner only, off by default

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

- [Guide](docs/GUIDE.md): common commands and the steps that need `sudo` (in Vietnamese, with a short English summary)
- [API](docs/API.md)
- [Changelog](CHANGELOG.md)
- [Progress and test status](PROGRESS.md) (in Vietnamese)

It is written with the Python standard library and plain JavaScript, with no build step.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) for this project, and the [Noosforge guide](https://github.com/Noosforge-Laboratory/.github/blob/main/CONTRIBUTING.md).

## Security

**Do not expose NoosHome to the Internet.** To reach it from elsewhere, use a VPN such as Tailscale. To report a problem, follow [SECURITY.md](SECURITY.md) and do not open a public issue.

## License

[Apache-2.0](LICENSE). Bundled parts: [fonts](web/FONT-LICENSES.txt) under the SIL Open Font License, [xterm.js](web/XTERM-LICENSE.txt) under MIT.
