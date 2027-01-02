# 📡 NetBotz Dashboard

[![CI](https://github.com/christopherpaquin/NetBotz-Dashboard/actions/workflows/ci.yaml/badge.svg)](https://github.com/christopherpaquin/NetBotz-Dashboard/actions/workflows/ci.yaml)
[![Trivy](https://github.com/christopherpaquin/NetBotz-Dashboard/actions/workflows/trivy-scan.yaml/badge.svg)](https://github.com/christopherpaquin/NetBotz-Dashboard/actions/workflows/trivy-scan.yaml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
![Ubuntu](https://img.shields.io/badge/tested%20on-Ubuntu%2026.04-E95420?logo=ubuntu&logoColor=white)
![AlmaLinux](https://img.shields.io/badge/tested%20on-AlmaLinux%209-082336?logo=almalinux&logoColor=white)
![SELinux](https://img.shields.io/badge/SELinux-enforcing-2E7D32)

![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-no%20framework-F7DF1E?logo=javascript&logoColor=black)
![SQLite](https://img.shields.io/badge/SQLite-history-003B57?logo=sqlite&logoColor=white)
![systemd](https://img.shields.io/badge/systemd-user%20service-30D475?logo=linux&logoColor=white)
![SNMP](https://img.shields.io/badge/SNMP-v1%20%7C%20v2c-555555)
![Slack](https://img.shields.io/badge/Slack-alerts-4A154B)
![Web server](https://img.shields.io/badge/web%20server-built%20in-brightgreen)
![Dependencies](https://img.shields.io/badge/Python%20packages%20needed-none-brightgreen)

A modern web dashboard that gives APC NetBotz monitors a second life, without
the old Java program.

![The dashboard, showing readings, graphs, gauges, speaker, and network widgets](docs/dashboard.png)

- [What it does](#-what-it-does)
- [What you need](#-what-you-need)
- [Install](#-install)
- [Use the page](#-use-the-page)
- [Change settings](#-change-settings)
- [Change the web password](#-change-the-web-password)
- [Configure the NetBotz itself](#-configure-the-netbotz-itself)
- [Phones and tablets](#-phones-and-tablets)
- [Alerts](#-alerts)
- [More than one NetBotz](#-more-than-one-netbotz)
- [Update, restart, and back up](#-update-restart-and-back-up)
- [When something is wrong](#-when-something-is-wrong)
- [Will it work with my model?](#-will-it-work-with-my-model)
- [Security](#-security)
- [Uninstall](#-uninstall)
- [How it works](#-how-it-works)

---

## 🎯 What it does

| Feature | Status |
| --- | --- |
| Live camera, which you can rotate or mirror | ✅ |
| Readings, gauges, and graphs you can zoom and download | ✅ |
| A year of history, although a NetBotz itself keeps only hours | ✅ |
| Motion timeline with pictures | ✅ |
| Warning levels and Slack messages | ✅ |
| Several NetBotz units, with a page for each and an overview | ✅ |
| Layout you arrange by dragging | ✅ |
| 19 color themes, some in the style of Grafana, Ubuntu, Nord, and Dracula | ✅ |
| Made for phones and tablets too | ✅ |
| Network speed and traffic, using SNMP | ✅ Optional |
| Play a test sound, or a sound for alerts, on the NetBotz's speaker | ✅ |
| Change time servers, DNS, SNMP, and location in the NetBotz itself | ✅ |

This project is not affiliated with APC or Schneider Electric.

---

## 📋 What you need

- A NetBotz on your network, and a login for it.
- A Linux computer that is always on.

| Program | Notes |
| --- | --- |
| Python 3.9 or newer | The installer offers to install it if it is missing |
| OpenSSL | The same |
| systemd | Every system below has it |
| nginx or Apache | ❌ **Not needed.** The dashboard is its own web server, with HTTPS |
| Python packages, database server, root | ❌ Not needed |

| System | Status |
| --- | --- |
| Ubuntu 26.04 | ✅ Used every day |
| AlmaLinux 9 with SELinux enforcing | ✅ Tested: install, restart, reboot, firewall, and uninstall |
| RHEL 9 and Rocky Linux 9 | ⚠️ Should work like AlmaLinux 9 |
| Fedora 43 | ⚠️ The program is tested, installing is not |
| RHEL 8 and its relatives | ⚠️ Untested. The installer uses Python 3.11 there |
| Debian and older Ubuntu | ⚠️ Untested |

---

## 🚀 Install

- [ ] Get the files and run the installer. It asks for the address and login of
      your NetBotz.

  ```bash
  git clone https://github.com/christopherpaquin/NetBotz-Dashboard.git
  cd NetBotz-Dashboard
  ./install.sh
  ```

- [ ] If a firewall is on, the installer prints the command that opens the port. It
      never changes the firewall by itself.
- [ ] Open the address it prints. Your browser warns you once, because the
      dashboard makes its own certificate.
- [ ] Log in as `admin`. The password is `DASHBOARD_PASSWORD` in the file `.env`.
- [ ] Keep it running after you log out of the computer:

  ```bash
  sudo loginctl enable-linger $USER
  ```

Log in to the computer as the user that will run it, directly or with `ssh`. It
does not work from `su` or `sudo`.

**SELinux** can stay enforcing. Everything runs as your own user from your home
folder, so it needs no special policy.

---

## 🖥️ Use the page

| To do this | Do that |
| --- | --- |
| Look closer at a sensor or motion | Click its name, then drag over the graph to zoom |
| Move or resize things | Press **Edit** and drag. Everything snaps to a grid |
| Make two widgets the same size | In **Edit**, use the size menu on the widget |
| Add a gauge, graph, or list | **Edit**, then **Add widget** |
| Change °F or °C, clock, theme, or camera angle | **Edit**, then **Settings** |
| Show a reading without its small graph | **Edit**, then untick **Trend line** on it |
| Keep your changes | **Save for everyone** |

The layout is shared: everyone who logs in sees the same page and can change it.
Without a mouse, use the arrow keys to move the selected widget, Shift and the
arrows to resize it, and Delete to remove it.

Every sensor your NetBotz reports appears by itself. **Add widget** also offers
samples with made-up data, to plan for sensors you do not have yet.

---

## ⚙️ Change settings

There are two kinds of settings, in two files:

| What | File | How to apply it |
| --- | --- | --- |
| How the page looks, warning levels, and which messages to send | `~/.config/netbotz-dashboard/dashboard.conf` | Nothing to do: it is read within seconds |
| Addresses, logins, Slack, SNMP, and how long to keep data | `.env` in this folder | Run `./install.sh` |

Both files explain every setting. You rarely need to open the first one, because
the web page changes it for you. Each time, it keeps a dated copy of the old
file, up to ten.

⚠️ After a change in `.env`, restarting the service is **not** enough. The service
uses a copy, which `./install.sh` makes before it restarts the service.

---

## 🔑 Change the web password

```bash
./install.sh --set-password
```

It asks for the new password, saves it in `.env`, and restarts the service. Your
browser then asks you to log in again. To change the user name too, edit
`DASHBOARD_USER` in `.env` first.

This is the password of the dashboard. If you change the password **in the
NetBotz**, put the new one in `.env` as `NETBOTZ_PASSWORD` and run
`./install.sh`.

---

## ⚙️ Configure the NetBotz itself

Press the **?** beside any setting to read what it does. With a mouse, pointing at
it is enough.

The **Configure** button with the gear, at the top right, changes settings inside
the NetBotz, which used to need the old Java program.

| Setting | Here |
| --- | --- |
| Time servers, DNS, location, and contact | ✅ Can be changed |
| SNMP: on or off, communities, and port | ✅ Can be changed. ⚠️ The NetBotz then restarts itself |
| Network address | 👁️ Shown only. A mistake could cut the NetBotz off |
| Its own thresholds, alert actions, alert profiles, and mail server | ✅ Can be changed, under **Alerting** |
| Pods, sensors, cameras, motion areas, ports, and the built-in beeper | ✅ Can be changed, under **Devices** |
| Periodic reports by e-mail, FTP, or web | ✅ Can be changed, under **Reports** |
| Users and everything else | ❌ Use Advanced View |

Before saving, you see the old and new values. Afterwards the dashboard checks
that the NetBotz really has them, and it keeps a list of all changes made here.
We restarted a real unit to check that these changes last.

- After an SNMP change the NetBotz is away for about five minutes. That is how the
  device works, and it does the same with Advanced View.
- The NetBotz never shows its SNMP communities. An empty box keeps the one it has.
- If you change the read community or port here, the dashboard uses the new one at
  once. Put it in `.env` too, so that it is right if you ever reinstall.

### Alerts of the NetBotz itself

The NetBotz can send alerts by itself, without this dashboard. Press **Configure**,
then **Alerting**:

| Part | What it does |
| --- | --- |
| **Thresholds** | When a sensor counts as a problem |
| **Alert actions** | What can be done: e-mail, short e-mail for phones, SNMP, web requests, FTP, a sound, a beacon, or an output |
| **Alert profiles** | Which actions a threshold starts, after how long, and how often again. Can be paused for up to a week, for example during maintenance |
| **Mail server** | Needed for anything by e-mail |

- These are separate from the dashboard's [own alerts](#-alerts). A problem can
  cause both.
- ⚠️ A threshold alone sends nothing. Its profile needs a step with an action, and
  that action needs an address. E-mail also needs a working mail server.
- **Test** really sends a message. The NetBotz does not report whether it arrived.
- An action or profile that is still used cannot be deleted. The page says what uses
  it.
- A new password cannot be read back, so the page says that it was not checked.
- Only in Advanced View: actions that turn off servers or rack power, rack access
  thresholds, and the option to add new actions to a profile automatically.

### Pods, sensors, cameras, and ports

Under **Configure**, then **Devices**:

| Part | What you can change |
| --- | --- |
| **Cameras** | Motion sensitivity, areas to ignore, brightness, lighting, which pictures are taken on an alert, and limits for live viewers |
| **Ports** | Which sensor or output is plugged in |
| **Sensors** | Name, and how long the NetBotz keeps its history |
| **Pods** | Name, what happens when one is unplugged, and the sounds of the built-in beeper |

- To ignore motion in a part of the picture, draw over it. Start on a red square to
  clear it again.
- **To add a sensor to a port**, plug it in, and then choose its type under **Ports**.
  It shows up by itself after that.
- ⚠️ Changing what is in a port deletes the old sensor and its thresholds. The page
  lists them, and asks first.
- ⚠️ Turning a camera off is tested with a simulated unit only.
- Only in Advanced View: sensor types of your own, and everything that needs an extra
  licence, such as recording sound.

### Periodic reports

Under **Configure**, then **Reports**, the NetBotz can send all its readings by itself,
for example once a day. You need an e-mail address, an FTP server, or a web address
that understands the format. **Test** sends one at once. ⚠️ We saved such settings on a
real unit, but have not received a report.

### Who can change this

- Everyone who can log in to the dashboard can change these. To turn that off, set
  `ALLOW_CONFIG=false` in `.env` and run `./install.sh`.

---

## 📱 Phones and tablets

Open the same address. Tablets show your layout, and you can drag widgets by their
title. Phones show one column: **Edit** there has buttons to change the order or
hide widgets on phones, and never changes the layout on larger screens.

To open it like an app, use **Add to Home Screen** in the browser's menu. Your
computer and phone must be on the same network, and the first time the browser
warns about the certificate.

---

## 🎥 Live view

**Live view** in the camera widget shows the picture as fast as the camera sends it,
about 5 to 8 pictures a second. It pauses after 10 minutes to spare the old hardware.

To focus the camera:

1. Point it at something with fine detail, such as print, in good light.
2. Choose the largest size and a zoom of 2× or more.
3. Turn the lens slowly. **Sharpness** says *Getting sharper* while you turn the right
   way, and drops once you have gone past the best point. Turn back until the bar is full
   again.

---

## 📤 Export

**Export** at the top of the page saves the readings of any sensors and any time as a
table for a spreadsheet, one row for each change. Temperatures are in the unit of the
page.

---

## 🔔 Alerts

1. Press **Edit**, then **Warning levels**, and say when a sensor is a problem.
2. Add the **Alerts** list with **Add widget**, and save.
3. For Slack, create an
   [incoming webhook](https://api.slack.com/messaging/webhooks), put it in `.env`
   as `SLACK_WEBHOOK_URL`, and run `./install.sh`.
4. In the Alerts list, press **Send test**. **Choose alerts** turns messages on or
   off.

| You get a message when | After |
| --- | --- |
| A number passes a limit, gets worse, or recovers | 1 minute past the limit |
| A door, leak, or similar sensor enters or leaves its bad state | The next reading |
| A camera or sensor pod is disconnected, and when it is back | 1 minute |
| A NetBotz stops answering, and when it is back | 5 minutes |

**Alerts of the NetBotz**: this button in the Alerts list shows what the NetBotz itself
noticed during the last day, with its graphs and pictures. Play the pictures like a
film, or save single ones. **Mark as resolved** ends an alert by hand, with a comment.
If the problem is still there, the NetBotz reports it again only after the reading was
fine in between.

**Clear**: removes one entry from the Alerts list, and **Clear all** removes every
entry. In **Alerts of the NetBotz**, an alert that is over has the same button, and
**Put back** undoes it. Clearing only tidies the lists, for everyone who uses the
dashboard. It changes nothing in the NetBotz, and a problem that is still there keeps
showing on its sensor.

**Mark as seen**: each alert in the Alerts list has this button. It shows everyone
that somebody is on it, and stops the sound. The alert stays in the list until the
problem is over. If it gets worse, it counts as new.

**Sound**: under **Edit**, **Warning levels**, the NetBotz can play a sound on its own
speaker for alerts, once or again every few minutes until someone marks them as
seen. Set quiet hours for the night; what is still wrong afterwards sounds then.
You need a speaker on the camera pod and a *Play Audio Alert* action, which
you can add under **Configure**, **Alerting**. This works without Slack.

⚠️ This is a convenience, not a safety system:

- It cannot warn you when its own computer, your network, or Slack is down.
- A sensor that loses its reading keeps its last level.
- A state that comes and goes between two readings can be missed.
- Alarms that were set up in the NetBotz itself are shown, but cannot be marked as
  seen here, and do not play this sound.
- Unsent messages are tried again for a day. Rarely, one arrives twice, with the
  same alert number.

---

## 🏢 More than one NetBotz

```bash
./install.sh --add-device server-room
```

Choose any short name, in lower-case letters, digits, and dashes. The installer
asks for the address and login.

You then get a page for each NetBotz, and an **Overview** of all of them as the
first page. Each has its own history, layout, warning levels, and message
choices. Units, clock, and theme are shared.

| To do this | Do that |
| --- | --- |
| Change its address, login, or name | Edit `devices/server-room.env`, then run `./install.sh` |
| Name your first NetBotz | Set `DEVICE_NAME` in `.env`, then run `./install.sh` |
| Stop watching one | `./install.sh --remove-device server-room` |

Removing a NetBotz keeps its history and layout. They come back if you add the
same short name again.

---

## 🔄 Update, restart, and back up

| To do this | Run this |
| --- | --- |
| Update to the newest version | `git pull && ./install.sh` |
| Restart | `systemctl --user restart netbotz-dashboard` |
| Stop, or start | `systemctl --user stop netbotz-dashboard`, or `start` |
| See the log | `journalctl --user -u netbotz-dashboard -n 50` |
| See the log on Red Hat systems | `sudo journalctl _SYSTEMD_USER_UNIT=netbotz-dashboard.service -n 50` |
| Check that data arrives | `./healthcheck.sh` |

✅ **Running `./install.sh` again never deletes your history, pictures, or
layout.** The dashboard even fetches what it missed while it restarted.

To back up, stop the service and copy these:

| What | Where |
| --- | --- |
| History and motion pictures | `~/.local/share/netbotz-dashboard` |
| Layout and warning levels | `~/.config/netbotz-dashboard` |
| Logins | `.env` and `devices/` in this folder. Keep the copy private |

---

## 🔧 When something is wrong

Run `./healthcheck.sh` first. Then look at the message on the page or in the log:

| Message | What to do |
| --- | --- |
| The camera pod is disconnected | Check its USB cable at both ends |
| Connection reset by peer | The NetBotz's own web server may be stuck. Turn its power off and on |
| Appliance rejected the login | Correct the login in `.env`, then run `./install.sh` |
| Appliance certificate changed | If you changed it, run `./install.sh --trust-new-certificate` |
| Your user has no systemd session | Log in directly or with `ssh`, not with `su` or `sudo` |
| The page does not open from another computer | Open the port in the firewall: run `./install.sh` again to see the command |
| No SNMP answer | Check `SNMP_COMMUNITY` and `SNMP_VERSION` in `.env` |
| Slack answered HTTP 404 | The webhook was deleted. Create a new one |

---

## 🧪 Will it work with my model?

| Model | Status |
| --- | --- |
| Rack Monitor 450 (NBRK0450), firmware 4.6.4 | ✅ Works |
| All others | ❓ Nobody has tried yet |

It may work if this address asks for a login and then shows XML:

```text
https://YOUR-NETBOTZ/xmlQuery.priv?QUERY=<variable-query/>
```

**Please open an issue and tell us**, with the model and firmware. The output of
`./scripts/survey_appliance.py` helps a lot. It lists names only and is safe to
post. Do not post passwords, pictures, or whole XML answers.

---

## 🔒 Security

- 🏠 Keep it on your home or office network. It shows a camera.
- 👥 There is one login. Everyone who has it can change the page, and settings in
  the NetBotz unless you set `ALLOW_CONFIG=false`.
- 🔑 Change the NetBotz's factory password.
- 🤐 Passwords and the Slack webhook are only in `.env` and `devices/`, which git
  ignores. Slack messages hold names and values, never pictures or addresses.
- ⚙️ Every change to the NetBotz is recorded, including SNMP communities, and
  everyone who can log in can see that list.
- 🔊 Everyone can play the test sound. `SPEAKER_TEST=false` turns off that and the
  sound for alerts.
- 📡 SNMP v1 and v2c are not encrypted. Use a read-only community that is not
  also a password.

---

## 🧹 Uninstall

| To do this | Run this |
| --- | --- |
| Remove the program, but keep your data and settings | `./uninstall.sh` |
| ⚠️ Delete everything, including all history | `./uninstall.sh --purge-data` |

---

## 🧭 How it works

```text
┌───────────┐  HTTPS  ┌───────────────────┐  HTTPS + login  ┌─────────┐
│ NetBotz 1 │ ◄────── │                   │ ◄────────────── │ Browser │
├───────────┤  SNMP   │ netbotz-dashboard │                 └─────────┘
│ NetBotz 2 │ ◄────── │  (your computer)  │  alerts         ┌─────────┐
└───────────┘         └─────────┬─────────┘ ──────────────► │  Slack  │
                                │                           └─────────┘
                       history and pictures
```

Every 5 seconds it asks each NetBotz what changed, and stores it.

- 🔎 [How to query a NetBotz](docs/appliance-api.md): the undocumented web
  interface, with examples for your own scripts.
- 📖 [XML reference](docs/xml-reference.md): every call, with what we tried, and
  [everything a 450 holds](docs/appliance-classes-nbrk0450.md).
- 🏗️ [Design](docs/requirements.md): the choices behind this program.
- 📓 [Worklog](WORKLOG.md): why things changed.

## 📄 License

[Apache-2.0](LICENSE)
