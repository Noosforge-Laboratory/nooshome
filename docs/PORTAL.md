# Noosforge Portal

[Tiếng Việt](PORTAL.vi.md)

The portal at https://portal.noosforge.workers.dev is where Noosforge members open the team's systems and put their own projects online. The apps run on the owner's machine, in locked containers.

## Put a project online

1. The repository must be in the Noosforge organisation on GitHub.
2. Add `nooshome.toml` to the root of its main branch:

   ```toml
   [app]
   kind = "node"               # node, python or static
   install = ["npm ci"]        # with network, package registries only
   build = ["npm run build"]   # without network
   start = "node server.js"    # listens on 127.0.0.1, port 8080
   ```

   A site without a server needs only `kind = "static"` and `folder = "dist"`.
3. Sign in to the portal with GitHub, choose **Deploy a project**, and enter the repository and a name for the app.
4. The owner of the machine approves the app once, in NoosHome. After that, every new commit on the main branch goes online by itself. If a new version does not start, the old one keeps running.

The app opens at `https://apps.noosforge.workers.dev/NAME/`. Only members can open it until the owner makes it public.

## What an app gets

| | |
|---|---|
| Runtime | Node.js 24 or Python 3.12 |
| Memory | 512 MB. Two apps can run at once |
| Address | It lives under `/NAME/`, so use relative links or the `BASE_PATH` variable |
| Who is visiting | The `X-Noos-User` header holds the GitHub name of a signed-in member |
| Sizes | Uploads up to 4 MB, answers up to 20 MB, 25 seconds per request |

An app has no Internet access and no WebSocket, and it keeps no files after a restart. Do not put passwords or keys in the repository.

All apps share one address, so a script in one app can open the other apps as the person who is visiting. Do not store private data in an app.

## How it works

```mermaid
flowchart LR
  m["Member's browser"] --> p["Portal<br/>Cloudflare Worker"]
  m --> a["Apps address<br/>Cloudflare Worker"]
  a --> h["Hub<br/>Durable Object"]
  p --> h
  r["App runner on the machine"] -- "calls out, WebSocket" --> h
  o["Owner in NoosHome"] -- "approves" --> r
  r --> c["App container<br/>no network"]
```

- The machine opens no port to the Internet. It calls the portal, and requests come back on that line.
- NoosHome itself, its terminal and the other services cannot be reached through the portal.
- The list of approved repositories is kept on the machine. The portal cannot add to it.
- `npm` and `pip` run in a container that can reach only the package registries. The app itself runs with no network, a read-only disk and no privileges.

## Set it up

You need the Cloudflare account that `portal/wrangler.*.jsonc` names, and a GitHub OAuth App with the callback `https://portal.noosforge.workers.dev/api/callback`.

```sh
cd portal
npx wrangler deploy -c wrangler.portal.jsonc
npx wrangler deploy -c wrangler.apps.jsonc
npx wrangler secret put GITHUB_CLIENT_ID -c wrangler.portal.jsonc
npx wrangler secret put GITHUB_CLIENT_SECRET -c wrangler.portal.jsonc
cd ..
./nooshome.sh portal enable --url https://portal.noosforge.workers.dev
./nooshome.sh portal key | (cd portal && npx wrangler secret put LINK_KEY -c wrangler.portal.jsonc)
systemctl --user restart nooshome
```

`portal/test.sh` checks both Workers on your own machine. `./nooshome.sh portal disable` cuts the line and stops the runner.
