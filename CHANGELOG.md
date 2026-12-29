# Changelog

All notable changes to NoosHome are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org).

## [Unreleased]

### Added
- Portal: members of the GitHub organisation sign in, open the team's systems and ask to run a project. The Owner approves each app once on the new Portal page. See [docs/PORTAL.md](docs/PORTAL.md).
- App runner: a separate service that builds and runs approved apps in containers without network. It calls out to the portal, so no port is opened.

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
