# Requirements and design

## Requirements

- Live camera, sensor readings, alerts, history, and a motion timeline for
  NetBotz appliances.
- Changing selected settings of the appliance. The owner decided that the
  dashboard login is enough for this, and that SNMP communities are shown.
- A phone layout that is independent of the one for larger screens.
- Long-term history kept locally, because the appliance holds only hours.
- A shared layout that anyone with the login can rearrange and save.
- Several units, each with its own page, and an overview.
- Commented settings files that can also be edited by hand.
- Repeatable install and uninstall, without root.
- Works with any sensor the appliance reports. Sample modules preview sensors
  that are not connected.
- Derived from observed traffic of the appliance's own web page. Advanced View
  must not be decompiled: its licence forbids it.

## Appliance interface

See [How to query a NetBotz](appliance-api.md).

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
- Every unit has its own database, settings file, threads, and message queue, so
  one that fails cannot affect another. The first unit keeps the places it had
  before there could be several.
- On the overview, a sensor or camera id ends in `@` and the unit's id. Actions
  such as the test sound exist only on a unit's own page.
- A pod counts as disconnected only if the appliance says so. Not knowing neither
  starts nor ends an alert.
- Settings are changed by sending only the changed fields, so the appliance keeps
  what it does not show. Location data is replaced as a whole, with every field the
  dashboard does not know sent back as it was.
- SNMP communities cannot be read back, so a new one is tried out with a query.
- A change is logged before it is sent, sent once, and read back. If the connection
  breaks after sending, the outcome is reported as unknown, not as failed.
- There is no nginx or Apache. Python's own HTTPS server is enough for a few
  viewers on a home or office network.
- The sound for alerts has its own thread, so it does not depend on Slack. An alert
  is marked as seen by its number, so a page that is out of date cannot mark a
  newer one.
- Motion pictures are not sent to Slack: its webhooks carry only text, and the owner
  preferred that to setting up a Slack app.
- The appliance's own alerting is edited with forms built from the descriptions that
  the appliance publishes, so the limits are its own. What it describes or stores in an
  unknown way is shown only.
- Actions that cut power, and everything for rack locks, cannot be created or tested
  here. Nothing that is still used anywhere in the appliance can be deleted.
- Passwords and communities of alert actions are never written to the change log, and a
  new password is reported as not checked.
- Every setting on the page has an explanation in `static/help.js`. A test fails if one
  is missing.
- A change of a port is tied to the sensor and thresholds that it deletes. If any of
  them changes after the page showed them, the change is refused.
- Alert pictures that do not fit in the appliance's memory are refused here, as
  Advanced View does.
- Pictures of alerts come straight from the appliance and are not stored here. Only
  numbers of files that it lists itself are asked for, and only pictures are passed on.
- Viewing the appliance's alerts needs the login only. Resolving one counts as a change,
  so `ALLOW_CONFIG=false` prevents it.
- The export has one row for each stored reading. It reads the database in small parts, so
  a slow download never holds up new readings.
- Clearing an alert hides it in the dashboard for everyone and never writes to the
  appliance. An alert of the appliance can be cleared only when it is over, and can be
  put back.
- The live view opens one stream per camera and size, however many people watch. Everyone
  gets the newest picture, so a slow phone skips some. At most 8 viewers, 2 streams, and
  10 minutes at a time.
