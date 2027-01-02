# Worklog

## 2027-01-01 12:11
**Task:** First version of the NetBotz dashboard.
**Decision:** Standard-library Python as a systemd user service, no container. Display settings live in a hand-editable dashboard.conf that the web page rewrites line by line; secrets stay in .env. Samples are stored at real time (device time minus measured clock offset).
**Why:** Others with old hardware should be able to install it with no dependencies or root. The appliance shifts its stored history when its clock is corrected, so device timestamps cannot be used as keys. Advanced View's licence forbids decompiling it, so everything comes from the appliance's own web page.
**Progress:** Running against a Rack Monitor 450. Only that model is tested.

## 2027-01-01 12:33
**Task:** Owner feedback on the first version.
**Decision:** Motion events without a picture appear only on the timeline and in the closer-look list, not as cards. Trend lines never zoom in past 2 units.
**Why:** Empty cards crowded out the pictures. Without a minimum scale, sensor noise would look like a dramatic change.
**Progress:** done

## 2027-01-01 12:57
**Task:** Network data, speaker test, and size tools.
**Decision:** Wrote a small SNMP GET client instead of depending on net-snmp. The speaker test may run only alert actions whose class plays audio. Pages reload themselves when the server's files change.
**Why:** No dependencies is a goal. The same test request can also send e-mail and SMS. A page left open ran old code against new settings and showed the wrong title.
**Progress:** done

## 2027-01-01 13:21
**Task:** Warning levels, gauges, Slack alerts.
**Decision:** One message per level change, with a one-minute hold and a return margin; no reminders. Slack errors shown to users are fixed texts, never the original error.
**Why:** A reading wobbling at a limit must not flood the channel. Network errors can contain the webhook address, which is a secret.
**Progress:** done

## 2027-01-01 13:42
**Task:** Turn Slack messages on or off per alert.
**Decision:** A [messages] section separate from [levels]. Alerts that are off are still evaluated, shown, and logged.
**Why:** Silencing a sensor should not mean deleting its limits and setting them again later.
**Progress:** done

## 2027-01-01 14:48
**Task:** Document how to query the appliance.
**Decision:** A standalone guide with runnable examples, each one run against a real unit. Changing settings is listed as not documented rather than guessed.
**Why:** The interface is undocumented elsewhere, and the guide should help people who do not use this dashboard.
**Progress:** done

## 2027-01-01 14:55
**Task:** Find out whether settings can be written.
**Decision:** They can, through /xmlWrite. Documented, but not in the dashboard yet.
**Why:** A settings page needs its own password, old and new values side by side, and a read-back. Password fields read as blank, so a naive read-modify-write of SNMP or mail settings could erase them.
**Progress:** NTP and location notes written and restored on a real unit.

## 2027-01-01 15:35
**Task:** Several units, disconnected pods, and clearer documentation.
**Decision:** One database and settings file per unit instead of a device column in shared tables. One page per unit plus an overview, as the owner chose.
**Why:** The existing history needs no conversion, and units cannot affect each other. The README now answers what people ask, such as how to change the password and whether reinstalling deletes data.
**Progress:** Tested with one real and one simulated unit.

## 2027-01-01 17:06
**Task:** Change settings of the appliance, and support Red Hat systems.
**Decision:** A second password; time servers, DNS, and location only; network shown but not editable. The installer names missing packages and runs apt or dnf only after a yes.
**Why:** SNMP and mail passwords read back blank, so writing those settings could erase them. A wrong network address cannot be undone from here.
**Progress:** Each of the three was changed and restored on a real unit. Installed on AlmaLinux 9 with SELinux enforcing in a VM, without denials.

## 2027-01-01 19:04
**Task:** SNMP settings, themes, camera size, phones and tablets.
**Decision:** No second password: the owner wants the dashboard login to be enough, and communities shown in plain text. ALLOW_CONFIG=false serves view-only installs. Phones have their own order, not their own layout.
**Why:** The owner is the only user, and the merge form of a write keeps hidden passwords, which removed the reason to leave SNMP out.
**Progress:** All four settings were changed on a real unit and survived a restart.

## 2027-01-01 21:00
**Task:** Mark alerts as seen, sound for alerts, trend line switch.
**Decision:** No motion pictures in Slack: a webhook cannot carry them, and the owner chose to skip that. Quiet hours were added to the sound although nobody asked.
**Why:** A sound that repeats at night would get the whole feature turned off.
**Progress:** Tested with a simulated unit. No speaker is connected to the real one yet.

## 2027-01-01 22:20
**Task:** Edit the appliance's own thresholds, alert actions, alert profiles, and mail server.
**Decision:** Forms are built from the descriptions the appliance publishes, not written by hand. Actions that cut power stay in Advanced View. The stored codes, such as the bits of a schedule, were learned by watching Advanced View through a filter that blocked everything it tried to save.
**Why:** The goal is to do without the Java app. The help of Advanced View says that a start time is in minutes, but it is stored and shown in seconds, so guessing would have gone wrong.
**Progress:** Next: sensor and camera settings, then reports, then administration. No mail server exists here, so delivery of a message is not proven.

## 2027-01-02 00:57
**Task:** Edit pods, sensors, cameras, the motion mask, and ports.
**Decision:** The shared part of all changes moved to appliance_change.py. Ports offer only sensor types that fit, and replacing a sensor needs a confirmation that names what is deleted. Turning a camera off, ports, and the beeper were not tried on the real unit.
**Why:** A new sensor without a cable could set off the siren of the pod, and it was night. The mask is stored column by column and the delay in milliseconds, which Advanced View showed through the blocking filter.
**Progress:** Next: periodic reports and history export, then administration.

## 2027-01-02 02:10
**Task:** The appliance's own alerts with pictures, periodic reports, and export of several sensors.
**Decision:** Alerts open in a window of their own from the Alerts list instead of being a new kind of widget, and are not copied into our database. An export ends with a proper TLS goodbye.
**Why:** A new widget would need changes to every saved layout. Chrome and curl treat a download of unknown length as cut off without that goodbye. Resolving an alert silences it until the reading was fine again, which we saw on the real unit, so the page says it.
**Progress:** Ports and the beeper now work on the real unit too. Next: administration (users, clock, region, log, proxy, ports of the web server, backup).

## 2027-01-02 12:20
**Task:** Live view of the camera, for focusing.
**Decision:** Use the camera's own stream instead of asking for single pictures, and send pictures to the browser with their length in front. Added zoom and a sharpness meter, which the owner did not ask for by name.
**Why:** The stream is twice as fast and leaves the connection for readings free. Not every browser on phones shows the format of the appliance. Focusing by eye on a phone is hard.
**Progress:** The administration settings come next, in the split that the owner approved.

## 2027-01-02 12:52
**Task:** Clear single alerts from the lists.
**Decision:** Clearing hides an alert in the dashboard for everyone and writes nothing to the appliance. An alert of the appliance can be cleared only once it is over.
**Why:** The appliance offers no way to delete an alert; it forgets them after about a day. Hiding one that is still going on would hide a real problem, and for that there are "mark as seen" and "resolve".
**Progress:** Test fixtures now stop their servers before closing them. Closing alone left threads spinning and slowed the whole test run.

## 2027-01-02 13:14
**Task:** The owner asked what "clock off by 10 s" is based on.
**Decision:** Compare the appliance's time with the moment its answer arrives, not with the middle of the request. The page now says what it compares with, and whether the clock is behind or ahead.
**Why:** The appliance notes its time when it answers, so each slow answer made the clock look about 2 s better or worse than it was. The drift itself is real: it loses about 13 s a day and asks its time server once a day.
**Progress:** done. The sync interval of the appliance was not changed.
