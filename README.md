# Lingling (Linux port)

This is the Linux port of [huranth/lingling](https://github.com/huranth/lingling),
published as a credited public fork with the upstream author's permission
([issue #19](https://github.com/huranth/lingling/issues/19)). It keeps the
Windows code paths and replaces the tunnel lifecycle on POSIX with a small root
guard (`lingling/_linux_guard.py`) that runs `wg-quick` and adds the lane
addresses. The Linux port lives at
[ajtabjs/lingling](https://github.com/ajtabjs/lingling).

OpenCode gives away good models for free. the catch is a daily limit -- it can
follow an IP, a request size, or one session record. a new session sometimes
keeps working when an old one is stuck.

Lingling spreads requests across the `/64`s of your own Route64 tunnel. it
moves a lane at half the day's allowance, before the wall, so one bucket never
stops the session. OpenCode keeps the same local window the whole time.

## Needs

- Linux (this port) or Windows (upstream)
- a free [Route64](https://manager.route64.org) account
- [WireGuard](https://www.wireguard.com/install/) -- on Linux install
  `wireguard-tools`, `iproute2`, and `sudo`; on Windows setup installs it if
  missing
- `opencode` on your PATH
- Python 3.11 or newer

## Install

From this repository:

```bash
git clone https://github.com/ajtabjs/lingling.git
cd lingling
pip install --user .
lingling
```

Use `pip install --user -e .` while developing the port. The published
`pip install lingling` package is the Windows build and does not include the
Linux guard.

the profile is saved once and reused on every launch: on Windows it lives in
`%TEMP%\lingling-data`, on Linux in `$XDG_DATA_HOME/lingling`
(`~/.local/share/lingling`), which survives reboots. a profile left in the old
temp folder is carried over on the first run. `lingling update` reinstalls from
this repository, since the registry build is Windows-only.

first launch runs setup.

## Setup

1. sign in at [manager.route64.org](https://manager.route64.org).
2. open **IPv6 Tunnelbroker** and create a **WireGuard** tunnel.
3. download or copy the WireGuard config.
4. open **List IP subnets** and copy the routed `/56`.

run `lingling` and paste the config path when asked. drag and drop works.

the address inside the config is the tunnel `/64`:

```text
Address = 2001:db8:1:2::2/64
```

its not the block Lingling rotates through. use the routed `/56` that Route64
shows separately, for example:

```text
2001:db8:1:300::/56
```

on Windows, setup installs a WireGuard service called `lingling`, asks for admin
once, and starts the service only while Lingling is open. on Linux it asks for
`sudo` once per launch, brings up a transient `lingling` interface with
`wg-quick`, adds the routed `/64`s as `/128` addresses, and removes the
interface when Lingling exits. to replace the profile:

```bash
lingling setup --reset
```

## Use

```bash
lingling
```

Lingling starts the tunnel, picks the first unused `/64`, and opens OpenCode
with its own local proxy. it spreads each lane to half the daily allowance
before moving. a free-limit wall spends the walled lane and moves to a fresh
one. OpenCode can mark one session as used while a new session still works, so
Lingling opens a fresh root session with the current chat context first. if
that fresh session is rejected too, it falls back to a summary handoff. the old
chat stays as a backup; the new session opens in the same folder with the model
and effort you picked. spent lanes reset at `00:00 UTC`.

The handoff is automatic: when the free model stops a session, Lingling stops
it, copies the conversation into a new `Lingling handoff` session, and opens
that session. Set `LINGLING_RESCUE_AUTO=0` to get the old confirmation dialog
back.

a wall comes back before the chat is read, so a rejected copy is cheap -- but
only if it is not repeated. Lingling waits out the provider's own
`retryAfterMs` (at most `LINGLING_RESCUE_GAP` seconds, 30 by default) before it
sends the chat again, and it leaves a turn alone while the provider is already
retrying that turn. retrying sooner spends fresh lanes and re-sends the whole
chat, which brings the next wall closer.

if a wall slips past the watcher, run `lingling handoff` in another terminal:
it asks the running window to hand off the latest chat, or the session id you
pass.

a lane that stops passing traffic is dropped too: when a model request fails
with a transport error (`ECONNRESET`, a timeout, a refused or unreachable
host), lingling spends that lane and moves the window to the next one before
the next request.

to open the same chat in a browser or the OpenCode app, run `lingling pair` in
another terminal: the running window prints a one-time link. the link works in a
browser or the app, expires in five minutes, and opens the chat the window has
open. on a terminal the link comes with a QR code the OpenCode app can scan;
`lingling pair --no-qr` prints only the link, and `--qr` adds the code even
when the output is piped.

the private server listens on this machine only, so the printed address reaches
this machine and nothing else. `lingling pair --tailscale` puts Tailscale Serve
in front of the window's port and prints the
`https://<machine>.<tailnet>.ts.net` link, which works from any device on your
tailnet, on any network:

```text
lingling pair --tailscale
```

it replaces the previous mapping on every run because the port is new each
launch, and the next session re-points that mapping to its own port by
itself, so the address keeps working after a restart. the link itself is
one-time and must be printed again. when Serve needs root it primes `sudo -v`
and retries with
`sudo tailscale serve`; running `sudo tailscale set --operator=$USER` once
avoids the prompt. the first link can fail for a few seconds while Tailscale
issues the certificate, so try it again. for Cloudflare, a reverse proxy, or SSH
forwarding, run the tunnel yourself and pass its address:

```text
lingling pair --url https://<tunnel-host>
```

there is no built-in public address: lingling runs OpenCode standalone, and
`opencode pair --remote` pairs the background service, not this window.

the proof log sits in the data folder -- `%TEMP%\lingling-data\route.log` on
Windows, `~/.local/share/lingling/route.log` on Linux.

every path, name, timing, and color can be overridden with a `LINGLING_*`
environment variable; defaults live in `lingling/settings.py`.

## Commands

```text
lingling                 start a session
lingling setup           set up or replace your Route64 profile
lingling setup --reset   remove the old profile and run setup again
lingling handoff         hand off the latest chat to a fresh session
lingling pair            print a one-time link for another device
lingling pair --tailscale  link on your tailnet, from any network
lingling pair --url URL  print the link through a tunnel or proxy address
lingling pair --qr       print a QR code for the link
lingling pair --no-qr    print only the link
lingling update          install the newest lingling
lingling uninstall       remove the profile and tunnel
```

## License

see [LICENSE](LICENSE).

## apology

yeah i know. this update took way longer than it should have. no excuses -- i
just kept finding shit to fix and the whole thing dragged. sorry to all the ppl
who kept checking back or thought the project was dead. it wasnt. 2.2.0 is out
now and i'll try to be faster next time. if u waited, thanks for sticking
around.
