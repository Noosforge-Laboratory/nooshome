# Security policy

NoosHome can control Docker and, when switched on, open a shell. Security reports are welcome.

## Supported versions
Only the latest commit on `main` while the project is at v0.x.

## Reporting
Use GitHub's **Report a vulnerability** on this repository. Please do not open a public issue. Include the version, the impact and the steps to reproduce.

## Design
- Listens on `127.0.0.1` only. Wi-Fi access is a separate HTTPS port, off by default, limited to the networks you allow.
- **Do not put NoosHome on the public Internet.** Use a VPN such as Tailscale. Do not use Tailscale Funnel.
- Only the helper process talks to Docker and systemd. It accepts a short list of operations and checks its own allow list, which is edited on the command line.
- The installed web part and helper run as the same user until you run `deploy/harden.sh`. Until then their separation is not enforced by the system.
- The terminal is off by default. It needs the Owner role and the password again, refuses Internet addresses and Funnel requests, and logs unlock, open and close. Anyone who gets through can do whatever your user account can.
- Agents send measurements and accept no commands.
