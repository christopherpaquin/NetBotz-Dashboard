# Requirements and design

## Requirements

- Live camera, sensor readings, alerts, history, and a motion timeline for
  NetBotz appliances, without changing their settings.
- Long-term history kept locally, because the appliance holds only hours.
- A shared layout that anyone with the login can rearrange and save.
- One commented settings file that can also be edited by hand.
- Repeatable install and uninstall, without root.
- Works with any sensor the appliance reports. Sample modules preview sensors
  that are not connected.
- Derived from observed traffic of the appliance's own web page. Advanced View
  must not be decompiled: its licence forbids it.

## Appliance interface, as observed on a Rack Monitor 450, firmware 4.6.4

- `GET /xmlQuery.priv?QUERY=<variable-query>` with HTTP Basic login.
- `inchistrange="START:END"` returns one timestamped entry per *change*, newest
  first. Both ends are inclusive, an end in the future is accepted, and the
  last entry before the range is included.
- The document's `now` is the appliance's clock. When that clock is corrected,
  the appliance shifts its stored history with it, so an entry's age stays
  right but its timestamp changes.
- `GET /images/CAMERA/WIDTHxHEIGHT/campic.jpg` returns a still.
- `GET /testalertact?ACT_ID=ID` runs an alert action as a test. Actions can also
  send e-mail or SMS, so the dashboard runs only those whose class plays audio,
  and checks that again right before each test.
- SNMP interface counters refresh about every 15 seconds. Rates are measured
  from one refresh to another.
- Listening to the microphone needs a licence on the appliance
  (`nbAudioListeningwCamera_Feature`).
- A missing sensor is reported with `isnull="yes"`.
- After a 32-minute clock correction, the web server of the test unit began
  resetting every connection until it was power-cycled. The cause is not
  confirmed.

## Design

- Python standard library only; one process, run as a systemd user service.
- Stored time is the entry's time minus the measured clock offset. That does
  not change when the clock is corrected, so rereads are not duplicated.
- Each poll rereads the last minute, or the whole gap after an outage (at most
  24 hours). Samples and the poll time are saved in one transaction.
- Motion pictures are best effort: they show the moment motion was noticed.
- One request to the appliance at a time. Viewers share camera frames. After a
  rejected login, nothing is sent for 5 minutes, to avoid an account lockout.
- The appliance's self-signed certificate is pinned by SHA-256 fingerprint,
  checked before the login is sent.
- The dashboard always uses HTTPS and a login. The only file it can
  change is `dashboard.conf`; connection settings and passwords are in another file that
  it never returns.
- Warning levels are evaluated in one place, on the server, after every poll
  attempt. A level change and its message are saved in one transaction; delivery
  is at least once.
- Saving is refused if the file changed since the page loaded it.
