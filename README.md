# 📡 NetBotz Dashboard

![License](https://img.shields.io/badge/license-Apache--2.0-blue)
![Tested on](https://img.shields.io/badge/tested%20on-Ubuntu%2026.04-orange)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)

A modern, read-only web dashboard that gives APC NetBotz appliances a second
life, without the old Java client.

- [Overview](#-overview)
- [Requirements](#-requirements)
- [Architecture](#-architecture)
- [Installation](#-installation)
- [Usage](#-usage)
- [Configuration](#-configuration)
- [Sensors](#-sensors)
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
| Nine themes, including high contrast | ✅ |
| Changing appliance settings | ❌ By design |

| Appliance | Status |
| --- | --- |
| Rack Monitor 450, firmware 4.6.4 | ✅ Tested |
| Other models with the same web page (355, 455, 550, 570) | ⚠️ Untested |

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
└──────────┘   every 5 seconds  └─────────┬─────────┘                 └─────────┘
                                          │
                         history.sqlite3, snapshots/, dashboard.conf
```

More detail is in [docs/requirements.md](docs/requirements.md).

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

## 🌡️ Sensors

Every sensor the appliance reports appears by itself. Under **Edit**, **Add
widget** also has sample modules with made-up data for sensors you do not have.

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
