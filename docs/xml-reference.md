# 📖 NetBotz XML reference

Every call the web interface of a NetBotz understands. New to this? Start with
[How to query a NetBotz](appliance-api.md), which explains the ideas with examples.

Sources: the appliance publishes its own format at `/nbData.dtd`, and we tried
each call on a Rack Monitor 450 with firmware 4.6.4.

| Mark | Meaning |
| --- | --- |
| ✅ | We tried it, and it works as described |
| 📄 | In the published format, but we have not tried it |

- [Addresses](#-addresses)
- [Reading](#-reading)
- [Value types](#-value-types)
- [Answers to a query](#-answers-to-a-query)
- [Writing](#️-writing)
- [Answers to a write](#-answers-to-a-write)
- [Recipes](#-recipes)
- [What a 450 holds](appliance-classes-nbrk0450.md)

---

## 🌐 Addresses

All need HTTP Basic login unless noted. HTTP and HTTPS both work.

| Address | Method | What it does | |
| --- | --- | --- | --- |
| `/xmlQuery.priv?QUERY=XML` | GET | Runs a query. Used by the appliance's own web page | ✅ |
| `/xmlQuery` | GET or POST | The same. Advanced View posts long queries in a form field `QUERY` | ✅ |
| `/xmlWrite` | POST | Changes things. The form field is `WRITE` | ✅ |
| `/testalertact?ACT_ID=ID` | GET | Runs an alert action now. ⚠️ Can send e-mail or SMS | ✅ |
| `/images/CAMERA/WIDTHxHEIGHT/campic.jpg` | GET | A camera picture | ✅ |
| `/graph.gif?varid=ID&tstart=S&tend=S` | GET | A drawn graph. The times are in seconds before now | ✅ |
| `/cgi-bin/nbGetInfoCGI` | POST | `request=all` gives model and host name, without a login. With a login, `request=user` adds the user | ✅ |
| `/cgi-bin/nbGetInfoCGI` | POST | `request=camera&id=ID&command=C` moves a camera that can. `C` is `up`, `down`, `left`, `right`, `zoomin`, `zoomout`, `focusin`, or `focusout` | 📄 Seen in the page's code |
| `/nbData.dtd` | GET | The format itself, without a login | ✅ |

---

## 🔍 Reading

```xml
<variable-query>
  <result-filter ...> <incmeta .../> </result-filter>
  <id-query .../>
  <type-class-query ...> ... </type-class-query>
</variable-query>
```

Use as many of each as you like, in any order. A filter counts for everything
after it until the next filter.

### variable-query

| Attribute | Values | Effect | |
| --- | --- | --- | --- |
| `incnewlist` | `yes`, `no` | The appliance's page sends `yes` with history queries. We got the same answer without it | ✅ |

### result-filter

| Attribute | Default | Effect | |
| --- | --- | --- | --- |
| `incvalue` | `yes` | Include values. `no` keeps private data out | ✅ |
| `incclass` | `no` | Include the last part of the class as `class` | ✅ |
| `incclasspath` | `yes` | Include the whole class as `classpath` | ✅ |
| `inctypeflags` | `no` | Include flags such as `persistent` and `nodelete` | ✅ |
| `incguid` | `no` | Include an id that is unique among appliances | ✅ |
| `resolvenls` | `yes` | Include translated texts, not only their templates | ✅ |
| `follow-varid-val` | `no` | Also return the variables that a value points to | ✅ |
| `inchist` | | History of the last so many milliseconds. Entries have `msec-ago` | ✅ |
| `inchistrange` | | History from `START:END` in milliseconds since 1970, and the entry before it. Entries have `utc-msec`. Wins over `inchist` | ✅ |

### incmeta, inside result-filter

| Attribute | Default | Effect | |
| --- | --- | --- | --- |
| `slotid` | `*` | Which detail to include. Leave it out for all | ✅ |
| `type` | `any` | Only details of this type | ✅ |
| `incclassdef` | `yes` | `no` leaves out details that come from the class, not the variable | ✅ |
| `follow-slot` | `no` | Also return the variable that the detail points to | ✅ |

### id-query

| Attribute | Effect | |
| --- | --- | --- |
| `varid` | One id, or several with spaces or commas between them | ✅ |
| `realtime` | `yes` or `no`. We saw no difference for a temperature sensor | ✅ |

### type-class-query

| Attribute | Effect | |
| --- | --- | --- |
| `class` | A class and everything below it. Empty for everything | ✅ |
| `persistent` | `yes`, `no`, or `any`: whether it survives a restart | ✅ |
| `readonly`, `constant`, `val-transient`, `remote`, `globalid`, `nodelete` | The same for the other flags | 📄 |
| `realtime` | As for `id-query` | 📄 |

To narrow it down, put conditions inside. All must match:

| Condition | Example | |
| --- | --- | --- |
| A detail has a value | `<metadata slotid="nbEncID"><varid-val>nbOwlEnc_0</varid-val></metadata>` | ✅ |
| A field has a value | `<struct-match fieldid="mtu" op="gt" value="1000"/>` | ✅ |

`struct-match` has `op` with `eq`, `ne`, `gt`, `ge`, `lt`, or `le`, and we tried `eq`
and `gt`. Dots reach into a field's own fields, and `comb="or"` means that this or
the condition before it is enough 📄.

---

## 🔢 Value types

| Kind | Tags |
| --- | --- |
| Nothing | `null-val` |
| Whole numbers | `i32-val`, `u32-val`, `i64-val`, `u64-val` |
| Other numbers | `float-val`, `double-val` |
| Yes or no | `bool-val`. The value is in an attribute: `<bool-val val="true"/>` |
| Time | `utc-val` in seconds, `utc-msec-val` in milliseconds, since 1970 |
| Text | `string-val`. `nls-string-val` is translated, with its template in `raw` |
| Hidden text | `password-val`. Always blank when read |
| Bytes | `octet-val`, as hexadecimal digits |
| A pointer to a variable | `varid-val` |
| XML in text | `xml-val` |
| Named fields | `struct-val`, holding `<struct-element fieldid="NAME">` |
| Lists | `string-list-val`, `nls-string-list-val`, `varid-list-val`, `struct-list-val`, and one for each kind of number, yes or no, and time |

Any of them can have `isnull="yes"`, which means that there is no value.

---

## 📬 Answers to a query

A `variable-set` with `now`, the appliance's clock in milliseconds, `time`, the same
as text, and `privset`, what the login may see. Inside are:

- `variable`, with `varid`, `classpath`, and what the filter asked for. The value
  comes first, then a `metadata` for each detail. `isclassdef="yes"` marks a detail
  that comes from the class.
- `query-error`, with `error-code`, for each part that failed. The others still
  work, and the HTTP status stays 200. We saw `nbVarQueryCGI_badvar` for an id that
  does not exist.

---

## ✍️ Writing

⚠️ These change the device, and some can break it. Read
[Changing settings](appliance-api.md#️-changing-settings) first.

```xml
<variable-write rollback-on-error="yes">
  <variable-update mergestruct="yes"> <variable ...> ... </variable> </variable-update>
</variable-write>
```

One request can hold several changes.

| `variable-write` | Default | Effect | |
| --- | --- | --- | --- |
| `result` | `all` | Report `all` results, `only-errors`, or `none` | 📄 |
| `rollback-on-error` | `no` | Undo everything if one part fails | 📄 |

| Change | Effect | |
| --- | --- | --- |
| `variable-update mergestruct="yes"` | Changes only the fields you send, also inside nested structures. **The safest way to change a setting** | ✅ |
| `variable-update` | Replaces the whole value of a variable that exists | 📄 |
| `variable-add updateifexists="yes"` | Creates a variable, or replaces its whole value | ✅ |
| `variable-add` | Creates a variable, and fails if it exists | ✅ Creating |
| `variable-delete varid="ID"` | ⚠️ Deletes a variable and its details | ✅ |
| `meta-add varid="ID" updateifexists="yes"` | Creates or replaces a detail | ✅ |
| `meta-update varid="ID"` | Replaces a detail, or with `mergestruct="yes"` only the fields you send | 📄 |
| `meta-delete varid="ID" slotid="NAME" type="TYPE"` | ⚠️ Deletes a detail | 📄 |
| `classdef`, `metadatadef` | ⚠️ Define new classes and details. There is no reason to do this | 📄 |

Give a `variable` its `varid`, `class`, and `classpath`, and `persistent="yes"` so that
it survives a restart, as Advanced View does.

---

## 📨 Answers to a write

A `variable-write-results` with a `variable-write-result` for each change, and a last one
with `op="transaction"`. The HTTP status is 200 even if a change failed.

| `result` | Meaning |
| --- | --- |
| Missing, or `success` | Done |
| `general-error` | Failed. We got this for an id that does not exist |
| `does-not-exist`, `already-exists` | There is no such thing, or there is one already |
| `not-permitted`, `read-only` | This login, or anyone, may not change it |
| `type-mismatch`, `parse-error` | The value or the XML is wrong |
| `rollback` | Undone, because another part failed |

---

## 🍳 Recipes

These use `nbq` from [How to query a NetBotz](appliance-api.md#️-before-you-start).

```bash
# The sensors of the camera pod only
nbq '<variable-query><type-class-query class="nbSensor"><metadata
slotid="nbEncID"><varid-val>nbOwlEnc_0</varid-val></metadata></type-class-query></variable-query>'
```

```bash
# Two sensors, and their last ten minutes
nbq '<variable-query><result-filter inchist="600000"/><id-query
varid="nbAlinkEnc_0_6_TEMP nbAlinkEnc_0_6_HUMI"/></variable-query>'
```

```bash
# Model, serial number, and firmware
nbq '<variable-query><result-filter incvalue="no"><incmeta
slotid="nbProductData"/></result-filter><id-query varid="nbBaseEnclosure"/></variable-query>'
```

```bash
# What is licensed or turned off
nbq '<variable-query><result-filter><incmeta/></result-filter><type-class-query
class="nbFeature"/></variable-query>'
```

To list everything your own model holds, without any values, run
`./scripts/survey_appliance.py`. The result is safe to share, and helps us to
support more models.
