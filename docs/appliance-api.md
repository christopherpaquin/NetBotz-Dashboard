# 🔎 How to query a NetBotz

NetBotz appliances have a web interface that their own page uses, but the
manuals do not describe it. This is what we learned by watching that page's
traffic on a **Rack Monitor 450 with firmware 4.6.4**. Other models and
versions may differ. Nothing here comes from decompiling Schneider software.

This page explains the ideas. The [XML reference](xml-reference.md) lists every call
and option.

- [Before you start](#-before-you-start)
- [Your first query](#-your-first-query)
- [Ways to ask](#-ways-to-ask)
- [Reading the answer](#-reading-the-answer)
- [History](#-history)
- [Pictures](#-pictures)
- [Useful classes](#-useful-classes)
- [Test alerts](#-test-alerts)
- [SNMP](#-snmp)
- [Changing settings](#-changing-settings)
- [Quirks](#-quirks)

---

## 🛡️ Before you start

- ⚠️ Answers can hold **private details**. The appliance blanks some passwords
  (type `password-val`), but alert actions showed us an SNMP community, e-mail
  addresses, and phone numbers in plain text. `nbLocationData` can hold your
  street address. Do not post full answers.
- Ask for one thing at a time. The appliance is slow, and its own page asks only
  every 5 seconds.
- After a rejected login, stop and check the password instead of retrying.

The examples use these shell variables. `curl` asks for the password, and `-k`
accepts the appliance's self-signed certificate.

```bash
NB=https://your-netbotz
NBUSER=your-user
nbq() { curl -sk -G -u "$NBUSER" --data-urlencode "QUERY=$1" "$NB/xmlQuery.priv"; }
```

---

## 🚀 Your first query

```bash
nbq '<variable-query/>'
```

```xml
<variable-set privset="nbPrivSet_admin" timestamp="1800000000000"
  time="2027-01-15 03:00:00" now="1800000000010">
</variable-set>
```

An empty set means the login works. `now` is the appliance's clock in
milliseconds since 1970, and `privset` is what your login may see. Status 401
means the login is wrong.

---

## 🧭 Ways to ask

Everything in the appliance is a *variable* with an ID and a class. Classes form
a tree: `/nbSensor/nbNumSensor/nbTempSensor` is a kind of `nbSensor`.

| To get | Put in the query |
| --- | --- |
| One variable | `<id-query varid="nbLinkStatus_eth0"/>` |
| A class and everything below it | `<type-class-query class="nbSensor"/>` |
| Everything | `<type-class-query class=""/>` |

A `<result-filter>` before them chooses the details:

| Filter | Effect |
| --- | --- |
| `<result-filter><incmeta slotid="nbLabel"/></result-filter>` | Adds the name |
| `<result-filter><incmeta/></result-filter>` | Adds all details |
| `<result-filter incvalue="no"/>` | Leaves out the values, such as alert recipients |
| `<result-filter inchistrange="START:END"/>` | Adds history, see below |

One query can hold several filters and requests. Each filter applies to the
requests after it.

All sensors with names and units:

```bash
nbq '<variable-query><result-filter><incmeta slotid="nbLabel"/><incmeta
slotid="nbUnitsID"/></result-filter><type-class-query class="nbSensor"/></variable-query>'
```

A list of every variable, without values:

```bash
nbq '<variable-query><result-filter incvalue="no"/><type-class-query
class=""/></variable-query>' | grep -o 'varid="[^"]*"' | sort
```

---

## 📖 Reading the answer

```xml
<variable varid="nbAlinkEnc_0_6_TEMP"
    classpath="/nbSensor/nbNumSensor/nbTempSensor/nbAlinkTempSensor">
  <double-val>21.300000</double-val>
  <metadata slotid="nbLabel"><nls-string-val raw="...">Temperature  (6)</nls-string-val></metadata>
  <metadata slotid="nbUnitsID"><varid-val>nbUnits_DegC</varid-val></metadata>
</variable>
```

- The first child is the value, and its tag is the type: `double-val`,
  `u32-val`, `bool-val`, `string-val`, `struct-val`, and so on. The appliance
  serves the full list at `/nbData.dtd`.
- `isnull="yes"` means there is no reading, usually because nothing is plugged in.
- `struct-val` holds named fields: `<struct-element fieldid="ntp1">`.
- Doors, leaks, and other state sensors give a number. `nbEnum` lists the names,
  starting from 0.
- Temperatures are always in Celsius.
- Mistakes come back as a `<query-error>` inside a normal 200 answer.

---

## 📈 History

```bash
NOW=$(nbq '<variable-query/>' | grep -o 'now="[0-9]*"' | tr -dc 0-9)
nbq "<variable-query incnewlist=\"yes\"><result-filter
inchistrange=\"$((NOW - 3600000)):$NOW\"/><id-query
varid=\"nbAlinkEnc_0_6_TEMP\"/></variable-query>"
```

```xml
<double-list-val>
  <double-val utc-msec="1800000000000">21.400000</double-val>
  <double-val utc-msec="1799999813750">21.300000</double-val>
</double-list-val>
```

- There is one entry per **change**, newest first. A value holds until the next
  entry, so average by time, not by counting entries.
- Both ends are included, and the end may be in the future.
- The last entry **before** the range comes too, so you always know the value at
  the start.
- Use the appliance's `now`, not your own clock: it may be wrong. When its clock
  is corrected, stored entries move with it.
- It is short: 12 hours of motion and less of other sensors on our unit. A
  restart can clear it.

---

## 📷 Pictures

```bash
curl -sk -u "$NBUSER" -o picture.jpg "$NB/images/nbOwlEnc_0_CAMERA/640x480/campic.jpg"
```

Query the `nbCamera` class for camera IDs. Their `nbCameraModeRes` lists the
sizes. If the camera pod is unplugged you still get a JPEG: a test pattern.
Check the pod itself, where 2 is normal, 1 is an error, and 0 is disconnected:

```bash
nbq '<variable-query><type-class-query class="nbEnclosure"/></variable-query>'
```

---

## 🗂️ Useful classes

| Class | Holds |
| --- | --- |
| `nbSensor` | All sensors. Motion is `nbCamMotSnr` |
| `nbSensorSet`, ID `nbSensorSet_Alerting` | Sensors in the appliance's own alarm |
| `nbEnclosure` | The unit and its pods. `nbProductData` has model and firmware |
| `nbCamera`, `nbAudioIn`, `nbAudioOut` | Camera, microphone, and speaker |
| `nbFeature` | What is enabled and licensed |
| `nbDINSensorType` | Third-party sensors the unit knows how to read |
| `nbAlertAction`, `nbAlertProfile` | Alerts. ⚠️ Values hold recipients and some secrets |
| `nbNTPSettings`, `nbDNSSettings`, `nbIPInterface` | Time and network settings |
| `nbSNMPSettings`, `nbSMTPSettings`, `nbUser` | SNMP, mail, and user settings. ⚠️ Private |

---

## 🔔 Test alerts

`GET /testalertact?ACT_ID=ID` runs one of the configured alert actions right
away. ⚠️ That can send e-mail or SMS. Only actions whose `nbAlertActionCls` is
`nbAlertActCls_nbPlayAudioAlert` or `nbAlertActCls_nbPlayCustAudioAlert` just
play a sound.

---

## 📡 SNMP

Our unit answers SNMP v1 but not v2c.

| OID | Holds |
| --- | --- |
| `.1.3.6.1.4.1.5528.100.4.1` | Numeric sensors |
| `.1.3.6.1.4.1.5528.100.4.2` | State sensors. -1 is no reading |
| `.1.3.6.1.2.1.2.2` | Network speed, traffic, and errors |

```bash
snmpwalk -v1 -c YOUR-COMMUNITY your-netbotz .1.3.6.1.4.1.5528.100.4
```

Network counters refresh only about every 15 seconds.

---

## ✏️ Changing settings

These requests are what Advanced View sends. We repeated them with our own code
for the time servers, DNS, SNMP, and location, and the changes were still there
after a restart.

⚠️ **A wrong value can cut the appliance off from your network.** Before you
change anything, save the old answer, and have a way to reach the unit.

Changes are a `POST` to `/xmlWrite` with a form field named `WRITE`:

```bash
curl -sk -u "$NBUSER" --data-urlencode "WRITE=$CHANGE" "$NB/xmlWrite"
```

**A setting**, here a time server. With `mergestruct="yes"`, send only the fields
you want to change; the appliance keeps the others:

```xml
<variable-write><variable-update mergestruct="yes">
  <variable varid="nbNTP" class="nbNTPSettings" classpath="/nbNTPSettings" persistent="yes">
    <struct-val>
      <struct-element fieldid="ntp1"><string-val>192.0.2.10</string-val></struct-element>
    </struct-val>
  </variable>
</variable-update></variable-write>
```

Advanced View uses `<variable-add updateifexists="yes">` for time servers instead.
That replaces the whole setting, so it needs every field.

**A detail of something**, such as the location of the unit, uses `meta-add`:

```xml
<variable-write><meta-add updateifexists="yes" varid="nbBaseEnclosure">
  <metadata slotid="nbLocationData"><struct-val>
    <struct-element fieldid="NOTES"><string-val>Top shelf</string-val></struct-element>
  </struct-val></metadata>
</meta-add></variable-write>
```

The answer has one result for each change. A failure still has status 200, so
look for `result="general-error"`, then query the value again to be sure:

```xml
<variable-write-results>
  <variable-write-result op="variable-add" varid="nbNTP" />
  <variable-write-result op="transaction" />
</variable-write-results>
```

| Setting | Variable | Class |
| --- | --- | --- |
| Time servers | `nbNTP` | `nbNTPSettings` |
| DNS | `nbDNS`, and `nbDNS_status` shows what is in use | `nbDNSSettings` |
| SNMP | `nbSNMPAgent` | `nbSNMPSettings` |

- In `nbLocationData`, leave a field out to clear it.
- Fields of type `password-val`, such as `read_community`, always read as blank. With
  `mergestruct`, leave them out to keep them, or send a new value.
- ⚠️ About a minute after an SNMP setting **changes**, the unit restarts itself and
  is away for about five minutes. Advanced View causes the same.

---

## 🧩 Quirks

- After a 32-minute clock correction, our unit's web server refused every
  connection until it was power-cycled. We do not know for certain why.
- In Advanced View, entering a new time server and pressing *Set time now* in one
  go corrected the clock twice. Save first, then sync.
- A read/write SNMP community also works for reading.
- The speaker sensor said *Connected* with nothing plugged in until the camera
  pod was reconnected.
- Listening, recording, and two-way audio need a licence. See `nbFeature`.
