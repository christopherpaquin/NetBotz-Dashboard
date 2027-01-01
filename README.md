# 📡 NetBotz Dashboard

![License](https://img.shields.io/badge/license-Apache--2.0-blue)
![Tested on](https://img.shields.io/badge/tested%20on-Ubuntu%2026.04-orange)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)

A modern web dashboard that gives APC NetBotz appliances a second life, without
the old Java client.

![The dashboard, showing readings, graphs, gauges, speaker, and network widgets](docs/dashboard.png)

- [Overview](#-overview)
- [Requirements](#-requirements)
- [Architecture](#-architecture)
- [Installation](#-installation)
- [Usage](#-usage)
- [Configuration](#-configuration)
- [Alerts](#-alerts)
- [Sensors](#-sensors)
- [Other models](#-other-models)
- [Troubleshooting](#-troubleshooting)
- [Security](#-security)
- [Uninstall](#-uninstall)
- [License](#-license)

---

## 🎯 Overview

| Feature | Status |
| --- | --- |
| Live camera, rotated or mirrored | ✅ |
| Readings, graphs, zoom, and CSV export | ✅ |
| A year of history by default | ✅ |
| Motion timeline with pictures | ✅ |
| Drag-and-drop layout, shared by everyone | ✅ |
| Celsius/Fahrenheit, clock, date, and time zone | ✅ |
| Ten themes, including high contrast | ✅ |
| Network speed and traffic, using SNMP | ✅ Optional |
| Warning levels, gauges, and Slack alerts | ✅ |
| Play a test sound on the appliance's speaker | ✅ |
| Changing appliance settings | ❌ By design |

| Appliance | Status |
| --- | --- |
| Rack Monitor 450, firmware 4.6.4 | ✅ Tested |
| Anything else | ⚠️ Unknown, see [Other models](#-other-models) |

This project is not affiliated with APC or Schneider Electric.

---

## 📋 Requirements

- Linux with systemd, Python 3.9 or newer, and OpenSSL. No Python packages.
- A login for the appliance.

---

## 🧭 Architecture

```text
┌──────────┐  HTTPS, read-only  ┌───────────────────┐  HTTPS + login  ┌─────────┐
│ NetBotz  │ ◄───────────────── │ netbotz-dashboard │ ◄────────────── │ Browser │
└──────────┘   + optional SNMP  └─────────┬─────────┘                 └─────────┘
                                          │
                         history.sqlite3, snapshots/, dashboard.conf
```

- [How to query a NetBotz](docs/appliance-api.md) explains the appliance's
  undocumented web interface, with examples to use in your own scripts.
- [Requirements and design](docs/requirements.md) explains this program.

---

## 🚀 Installation

- [ ] Run `./install.sh` and answer the questions.
- [ ] Open the address it prints. Your browser warns about the self-signed
      certificate the first time.
- [ ] Log in with `DASHBOARD_USER` and `DASHBOARD_PASSWORD` from `.env`.
- [ ] To keep it running after you log out: `sudo loginctl enable-linger $USER`

Run `./install.sh` again after an update or after editing `.env`. To install
without questions, fill in `.env` first (copy `.env-template`).

---

## 🖥️ Usage

- Click a sensor or **Motion** for a closer look, then drag to zoom.
- Press **Edit** to move, resize, add, or remove widgets and to change units.
  **Save for everyone** writes `dashboard.conf`.
- While editing, everything snaps to a 12-column grid. The size menu on each
  widget can copy the exact size of another one.
- The **Speakers** widget plays an audio alert that is already set up on the
  appliance. Without one, create a *Play Audio Alert* action in Advanced View.
- With a keyboard: arrow keys move the selected widget, Shift and arrows resize
  it, and Delete removes it.

---

## ⚙️ Configuration

| File | Holds | Applied |
| --- | --- | --- |
| `~/.config/netbotz-dashboard/dashboard.conf` | Units, camera, and layout | Within seconds |
| `.env` in this folder | Connection, logins, and retention | By `./install.sh` |

Both files explain their own settings. Each save from the web page first copies
`dashboard.conf` to a dated backup; the last 10 are kept.

---

## 🔔 Alerts

Press **Edit**, then **Warning levels**, to say when a sensor is a problem. Add
gauges and the **Alerts** list with **Add widget**.

For Slack messages, create an
[incoming webhook](https://api.slack.com/messaging/webhooks), put it in `.env` as
`SLACK_WEBHOOK_URL`, run `./install.sh`, then press **Send test** in the Alerts
widget. **Choose alerts** in the same widget turns messages on or off, all at once
or for each sensor.

| You get a message when | After |
| --- | --- |
| A number passes a limit, gets worse, or recovers | 1 minute past the limit |
| A door, leak, or similar sensor enters or leaves its bad state | The next poll |
| The NetBotz stops answering, and when it is back | 5 minutes without data |

- ⚠️ This is a convenience, not a safety system. It cannot warn you when the
  computer it runs on, your network, or Slack is down.
- A sensor that loses its reading keeps its last level.
- A state that comes and goes between two polls can be missed.
- Unsent messages are retried for a day. In rare cases one arrives twice, with
  the same alert number.

---

## 🌡️ Sensors

Every sensor the appliance reports appears by itself. Under **Edit**, **Add
widget** also has sample modules with made-up data for sensors you do not have.

Network widgets need `SNMP_COMMUNITY` in `.env`, and SNMP v1 or v2c turned on in
the appliance. Traffic updates about every 30 seconds, because the appliance
refreshes its own counters slowly.

---

## 🧪 Other models

Only the Rack Monitor 450 (NBRK0450) has been tested. Others may work if their
web page answers this, which asks for a login and then returns XML:

```text
https://YOUR-NETBOTZ/xmlQuery.priv?QUERY=<variable-query/>
```

Please open an issue to say whether yours works, with its model and firmware.
Do not post passwords, pictures, or full XML answers: those can contain your
settings.

---

## 🔧 Troubleshooting

- [ ] `./healthcheck.sh` says whether fresh data is arriving.
- [ ] `journalctl --user -u netbotz-dashboard -n 50` shows the log.

| Message | Meaning |
| --- | --- |
| ⚠️ Connection reset by peer | The appliance's web server may be stuck. Power-cycle it. |
| ⚠️ Appliance rejected the login | Fix `.env`, then run `./install.sh`. |
| ⚠️ Appliance certificate changed | If you changed it, run `./install.sh --trust-new-certificate`. |

---

## 🔒 Security

- Do not expose this to the internet. It shows a camera.
- It never changes the appliance's settings. Its only effect there is the test
  sound; set `SPEAKER_TEST=false` to turn that off.
- The Slack webhook stays in `.env`. Messages hold sensor names and values, never
  pictures or addresses.
- SNMP v1 and v2c send the community name unencrypted. Use a read-only one that
  is not also a password.
- Everyone with the dashboard login can change the shared layout.
- `.env` holds passwords and is ignored by git.
- Change the appliance's factory password.

---

## 🧹 Uninstall

`./uninstall.sh` keeps your settings and history. `./uninstall.sh --purge-data`
deletes them too.

---

## 📄 License

[Apache-2.0](LICENSE)
