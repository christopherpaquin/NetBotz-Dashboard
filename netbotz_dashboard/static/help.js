"use strict";
// ---- What each setting does ----
// A "?" beside a setting shows its text: on hover with a mouse, on a tap otherwise.
// A test checks that every setting we know has one. Those of the appliance are
// named after the ids that it uses itself.
const MACROS = " Words such as ${SENSORNAME}, ${SENSORVAL}, ${ALERTSEV}, ${ALERTPOD}, ${DATE}, and ${TIME} are filled in by the NetBotz. Write them exactly like that, in capitals.";
const BACKUP = " Used only if the first one cannot be reached.";
const HELP = {
  // The dashboard's own settings
  "settings.title": "The name at the top of the page and on the browser tab. Write auto to use the model number of the NetBotz.",
  "settings.temperature": "The unit for every temperature on the page. Stored readings and limits stay correct if you change it.",
  "settings.time_format": "How times are written, for example 18:30 or 6:30 PM.",
  "settings.date_format": "The order of year, month, and day.",
  "settings.time_zone": "The time zone for all times on the page. Write browser to let each visitor see their own, or a name such as America/New_York.",
  "settings.theme": "The colors of the page. Click one to try it. Temperature, humidity, and dew point each get a color of their own.",
  "settings.rotate": "Turns the picture, for a camera that is mounted sideways or upside down. This changes only this page, not the camera.",
  "settings.flip": "Mirrors the picture. Useful if you see the camera through a mirror, or it looks the wrong way round.",
  "settings.refresh": "How often the live picture is renewed. A lower number looks smoother but keeps the old NetBotz busier. 2 to 5 is a good choice.",
  "levels.critical-below": "Critical as soon as the reading is lower than this for a minute. Leave it empty for no limit. It must be lower than the warning limit.",
  "levels.warning-below": "A warning when the reading is lower than this for a minute. Leave it empty for no limit.",
  "levels.warning-above": "A warning when the reading is higher than this for a minute. Leave it empty for no limit.",
  "levels.critical-above": "Critical as soon as the reading is higher than this for a minute. Leave it empty for no limit. It must be higher than the warning limit.",
  "levels.level": "How serious it is when this sensor is in its bad state. Critical is the more serious one. Each has its own color and sign on the page.",
  "levels.state": "The state that counts as the problem, for example Open for a door or Leak Detected for a leak sensor.",
  "sound.play": "Which alerts of this dashboard play a sound. You need a speaker plugged into the camera pod.",
  "sound.sound": "Which sound to play. These are the Play Audio actions of the NetBotz. You can add more under Configure, Alerting.",
  "sound.repeat": "Plays the sound again until the problem is over or someone presses Mark as seen.",
  "sound.from": "No sound between these two times, for example 22:00 to 07:00. What is still wrong afterwards sounds then. Leave both empty for no quiet hours. This uses the clock of the computer that runs the dashboard.",
  "device.clock": "The clock of the NetBotz, compared with the computer that runs this dashboard. Differences under 2 seconds count as correct. The NetBotz asks its time server only about once a day, so some seconds are normal in between. This dashboard corrects its own times for it.",
  "edit.hours": "How far back the graphs and the motion list go. This changes only what you see now.",
  "edit.edit": "Change what is on the page: move, resize, add, and remove widgets, and change the settings of this dashboard.",
  "edit.add": "Add a sensor, graph, gauge, camera, or list. Modules marked as sample show made-up data.",
  "edit.levels": "Say when a sensor is a problem. This colors the page, and can send a Slack message or play a sound.",
  "edit.settings": "Title, units, time zone, theme, and how the camera is turned.",
  "edit.reset": "Arranges all widgets again by itself. You can still cancel.",
  "edit.cancel": "Leaves without saving. The page goes back to how it was.",
  "edit.save": "Keeps your changes. Everyone who opens this page sees them.",
  "edit.buttons": "Warning levels: when a sensor is a problem, and its sound. Settings: title, units, theme, and camera. Automatic layout: arranges everything again. Cancel: leaves without saving. Save for everyone: keeps your changes for all who open this page.",
  "edit.trend": "Shows a small graph under the reading. Without it, the number is larger.",
  "edit.size": "Gives this widget a standard size. You can also drag its lower right corner.",
  "edit.phone": "The order and the hidden widgets here are only for phones. The layout on larger screens stays as it is.",
  "edit.picture": "How large the picture is that the camera sends. Larger shows more detail but takes the old NetBotz longer. The choice is kept for everyone.",
  "messages.slack": "A tick means that this alert is also sent to Slack. Without one, it still shows on the dashboard. The first tick is the main switch for all of them.",
  "config.open": "Change settings inside the NetBotz itself, such as its clock, SNMP, and its own alerts.",
  // Settings of the NetBotz
  "config.ntp.enable": "Lets the NetBotz keep its own clock right. Turn it on, because its alerts and history carry these times.",
  "config.ntp.ntp1": "Asked first. Use a time server on your own network if you have one, otherwise for example pool.ntp.org.",
  "config.ntp.ntp2": "Another time server, in case the first does not answer. Can be empty.",
  "config.ntp.ntp3": "One more time server. Can be empty.",
  "config.dns.dns1": "The address of the server that turns names into addresses, often your router. Without one, use only addresses, not names, in all other settings.",
  "config.dns.dns2": "Asked if the first does not answer. Can be empty.",
  "config.dns.dns3": "Asked if the others do not answer. Can be empty.",
  "config.dns.domain": "Added to short names, so that server means server.example.com. Can be empty.",
  "config.snmp.enabled": "Lets monitoring programs read the NetBotz. This dashboard uses it for the network widgets.",
  "config.snmp.read_community": "Like a password for reading over SNMP. Monitoring programs need the same one. Empty keeps the one it has.",
  "config.snmp.read_write_community": "Like a password for reading and changing over SNMP. Make it different from the read community. Empty keeps the one it has.",
  "config.snmp.port": "The port that the NetBotz listens on for SNMP. Everyone expects 161, so change it only if you must.",
  "config.location.LOCATION": "Where the NetBotz is, in your own words. Alert messages can include it as ${LOCATION}.",
  "config.location.CONTACT": "Who looks after it. Alert messages can include it as ${CONTACT}.",
  "config.location.ROOM": "The room it is in. Alert messages can include it as ${ROOM}.",
  "config.location.ROOMROW": "The row of racks, in a large room. Alert messages can include it as ${ROOMROW}.",
  "config.location.ADDRESS1": "Street address. Anyone with a login to the NetBotz can see it.",
  "config.location.CITY": "City of the address.",
  "config.location.STATE": "State, province, or region of the address.",
  "config.location.COUNTRY": "Country of the address.",
  "config.location.LATITUDE": "Position on the map, north or south. For information only.",
  "config.location.LONGITUDE": "Position on the map, east or west. For information only.",
  "config.location.NOTES": "Anything else worth knowing, such as where the key is. Alert messages can include it as ${NOTES}.",
  // Kinds of threshold
  "kind.nbPlcyCls_nbRangeThresh": "A problem when the reading leaves the range between two values. The best choice for most temperatures and humidities.",
  "kind.nbPlcyCls_nbMinThresh": "A problem when the reading falls below one value.",
  "kind.nbPlcyCls_nbMaxThresh": "A problem when the reading rises above one value.",
  "kind.nbPlcyCls_nbMinForTimeThresh": "A problem when the reading stays below a value for some time. Short dips are ignored.",
  "kind.nbPlcyCls_nbMaxForTimeThresh": "A problem when the reading stays above a value for some time. Short peaks are ignored.",
  "kind.nbPlcyCls_nbIncRateThresh": "A problem when the reading rises quickly, even if the value itself is still fine. Good for noticing a failed air conditioner early.",
  "kind.nbPlcyCls_nbDecRateThresh": "A problem when the reading falls quickly, even if the value itself is still fine.",
  "kind.nbPlcyCls_nbTempProximityThresh": "A problem when the dew point comes close to the temperature. Water then starts to form on cold surfaces.",
  "kind.nbPlcyCls_nbStateMatchThresh": "A problem as soon as the sensor is in one state, for example when a leak is detected.",
  "kind.nbPlcyCls_nbStateMismatchThresh": "A problem as soon as the sensor is in any state except the normal one.",
  "kind.nbPlcyCls_nbStateMatchForTimeThresh": "A problem when the sensor stays in one state for some time, for example a door that is left open.",
  "kind.nbPlcyCls_nbStateMismatchForTimeThresh": "A problem when the sensor is not in its normal state for some time.",
  // Kinds of action
  "kind.nbAlertActCls_nbSendEmail": "Sends an e-mail with details, and pictures if you like. Needs the mail server at the bottom of this page.",
  "kind.nbAlertActCls_nbSendSMSEmail": "Sends a short e-mail, for phones and pagers. Needs the mail server at the bottom of this page.",
  "kind.nbAlertActCls_nbSendSNMPV1Trap": "Tells a monitoring program, such as LibreNMS or Zabbix, over SNMP version 1. Nobody checks whether it arrives.",
  "kind.nbAlertActCls_nbSendSNMPV3Inform": "Tells a monitoring program over SNMP version 3, with a login and encryption.",
  "kind.nbAlertActCls_nbSendHTTP": "Posts the full alert, with pictures, to a web server of yours that understands the format of NetBotz.",
  "kind.nbAlertActCls_nbSendHTTPGET": "Opens a web address that you write yourself. Good for home automation and other programs that react to a web request.",
  "kind.nbAlertActCls_nbCallWebServices": "Calls a program written for the web services of NetBotz. You need this only if you have such a program.",
  "kind.nbAlertActCls_nbSendFTPAlert": "Stores the alert and its pictures as files on an FTP server.",
  "kind.nbAlertActCls_nbSendCustomTextFTPAlert": "Stores a text that you write yourself as a file on an FTP server.",
  "kind.nbAlertActCls_nbPlayAudioAlert": "Says in English what is wrong, over a speaker on the camera pod.",
  "kind.nbAlertActCls_nbPlayCustAudioAlert": "Plays a sound file over a speaker on the camera pod. Files are uploaded in Advanced View.",
  "kind.nbAlertActCls_nbSetBeaconSwitch": "Turns a warning light on or off. Needs a beacon connected to the NetBotz.",
  "kind.nbAlertActCls_nbSetOutputSwitch1": "Turns a relay output on or off, for example for a fan. The output must be set up as a switch in Advanced View first.",
  // Fields of a threshold
  "threshold.name": "A name for yourself. It helps if a sensor has several thresholds.",
  "threshold.sensor": "The sensor to watch. It cannot be changed later. Add a new threshold for another sensor instead.",
  "threshold.type": "What counts as a problem. The line below explains the chosen one. It cannot be changed later.",
  "threshold.enabled": "Turn it off to keep the threshold without using it.",
  "threshold.min": "The lowest reading that is still fine. Leave some room, or small changes will cause many alerts.",
  "threshold.max": "The highest reading that is still fine. Leave some room, or small changes will cause many alerts.",
  "threshold.duration": "How long the problem must last before it counts. 0 means at once.",
  "threshold.incsize": "How much the reading may rise within the time below.",
  "threshold.decsize": "How much the reading may fall within the time below.",
  "threshold.timewin": "The time in which the change is measured. From 60 to 7200 seconds.",
  "threshold.within": "A problem when the dew point is this close to the temperature, or closer. Water forms at 0.",
  "threshold.error": "The state of the sensor that this threshold looks at. The type above says whether it is the bad or the normal one.",
  "threshold.notify": "Extra recipients for this threshold only, one on each line. They get a message only from e-mail actions that include such addresses.",
  "threshold.profile": "Decides what happens when this becomes a problem. Without a step in that profile, nothing is sent.",
  "threshold.rtndelay": "How long the reading must be fine again before the problem counts as over. A few minutes prevent a flood of messages when a reading is near the limit.",
  "threshold.sched": "When this threshold is used. For example, turn off working hours for a door that is open then anyway.",
  "threshold.sev": "How serious it is. Each action can be limited to some severities.",
  "threshold.cameras": "These cameras take pictures when it happens. Without one, no message has pictures.",
  "threshold.user_url": "A web address or short text of yours that is added to messages, for example a link to instructions.",
  "threshold.user_resp_desc": "A text of yours that is added to messages, for example what to do first." + MACROS,
  "threshold.manual_rtn": "The problem stays open, even if the reading is fine again, until someone marks it as resolved. That is done in Advanced View.",
  // Fields of an action
  "action.name": "A name for yourself. Profiles show it in their list of actions.",
  "action.type": "What the NetBotz does. The line below explains the chosen one. It cannot be changed later.",
  "action.sevlist": "This action is done only for problems of these severities. Tick all of them to do it for every problem.",
  "action.sched": "When this action may be done. For example, no sound at night.",
  "action.incpix": "The largest number of pictures in one message. They come from the cameras chosen in the threshold.",
  "action.incgraph": "Adds a graph of the sensor.",
  "action.incmap": "Adds the maps that show this sensor. Maps are made in Advanced View.",
  "action.notify": "Who gets the message, one address on each line.",
  "action.incerrornotify": "Also sends it to the addresses written in the threshold itself. If this is off and the list above is empty, nobody gets anything.",
  "action.nortn": "Normally a second message says that the problem is over. Tick this to get only the first.",
  "action.minhdrs": "Leaves out everything in the head of the e-mail that is not needed for delivery. For phones and pagers that show it all.",
  "action.picseqexp": "How pictures are attached: as single JPEG files, or as one film in an AVI file.",
  "action.sms_subj": "The subject line of the message." + MACROS,
  "action.sms_body": "The text of the message." + MACROS,
  "action.max_len": "Longer messages are cut off. From 64 to 32768 bytes.",
  "action.dual_fmt": "Sends the message both as plain text and as HTML, so that every mail program can show it.",
  "action.target": "The name or address of the computer that receives the message, for example your monitoring server.",
  "action.community": "Like a password for SNMP. It must be the same as in the program that receives the message.",
  "action.portnum": "The port on the receiving computer. Everyone expects 162.",
  "action.inform_uid": "The SNMP version 3 user, as set in the receiving program.",
  "action.authpwd": "The password of that user. Empty keeps the one it has.", // pragma: allowlist secret
  "action.authproto": "How the password is protected. Choose the same as in the receiving program. SHA-1 is the better one.",
  "action.encproto": "How the message is encrypted. Choose the same as in the receiving program. AES-128 is the best one here.",
  "action.encpwd": "The password for the encryption. Empty keeps the one it has. If none was ever set, the login password is used.", // pragma: allowlist secret
  "action.url_0": "The address that receives the alert, starting with http:// or https://.",
  "action.url_uid_0": "User name, if that web server needs a login. Otherwise empty.",
  "action.url_passwd_0": "Password for that user. Empty keeps the one it has.", // pragma: allowlist secret
  "action.url_1": "Another address." + BACKUP,
  "action.url_uid_1": "User name for the backup address.",
  "action.url_passwd_1": "Password for the backup address. Empty keeps the one it has.", // pragma: allowlist secret
  "action.cust_url_0": "The complete address to open, for example http://server/hook?sensor=${SENSORNAME}&value=${SENSORVAL}." + MACROS,
  "action.cust_url_1": "Another address." + BACKUP,
  "action.secopt": "How carefully an https server is checked. Verifying is safer, but fails with a certificate that you made yourself.",
  "action.inc_xmlalert": "Adds the whole alert in XML to the address, as a field named xmlalert.",
  "action.dopost": "Sends the request as POST instead of GET. Choose what the receiving program expects.",
  "action.userarg": "A text that is passed on to the receiving program." + MACROS,
  "action.units": "The units in the message: the default of the NetBotz, English such as °F, or metric such as °C.",
  "action.hostname_0": "The name or address of the FTP server.",
  "action.userid_0": "User name on the FTP server.",
  "action.password_0": "Password on the FTP server. Empty keeps the one it has. FTP sends it without encryption.", // pragma: allowlist secret
  "action.path_0": "The folder for the files, starting from the home folder of that user. Missing folders are created." + MACROS,
  "action.fname_0": "The name of the files, without an ending. With ${TIME} in it, a new alert does not replace an old one." + MACROS,
  "action.hostname_1": "Another FTP server." + BACKUP,
  "action.userid_1": "User name on the backup server.",
  "action.password_1": "Password on the backup server. Empty keeps the one it has.", // pragma: allowlist secret
  "action.path_1": "The folder on the backup server.",
  "action.fname_1": "The name of the files on the backup server.",
  "action.custom_txt": "What is written in the file." + MACROS,
  "action.output": "The camera pod whose speaker plays the sound. A speaker must be plugged in.",
  "action.volume": "How loud, from 5 to 100 percent.",
  "action.customclip": "The sound when the problem starts. Sound files are uploaded in Advanced View.",
  "action.customcliprtn": "The sound when the problem is over.",
  "action.switchid": "The light or output to switch. Only devices that are set up in the NetBotz are listed.",
  "action.switchval": "What to do with it when the problem starts.",
  "action.switchvalrtn": "What to do with it when the problem is over. Unchanged leaves it as it is.",
  // Profiles
  "profile.name": "A name for yourself. Thresholds show it in their list of profiles.",
  "step.name": "A name for yourself, for example: Call the boss after an hour.",
  "step.actions": "What this step does. An action must also allow the severity of the threshold, and its own schedule.",
  "step.start": "How long after the problem starts this step begins. Use 0 for the first step, and a larger number in a second step to tell someone else if nobody reacts.",
  "step.forever": "Repeats until the problem is over. Otherwise it stops after the number below.",
  "step.repeats": "How often to do it again after the first time. 0 means only once.",
  "step.interval": "The time between two repeats. A short time can mean a lot of messages.",
  "step.pictures": "Whether messages of this step have pictures. This wins over the setting in the action.",
  "step.graphs": "Whether messages of this step have a graph. This wins over the setting in the action.",
  "step.maps": "Whether messages of this step have maps. This wins over the setting in the action.",
  "step.sched": "When this step is done. For example, one step for the day and another for the night.",
  "profile.pause": "Sends nothing for this profile for a while, for example during maintenance. Problems are still shown. If the NetBotz restarts, the pause may end early.",
  // Pods, sensors, cameras, and ports
  "device.label": "The name that the NetBotz uses in its alerts, and that this dashboard shows. A camera without a name is called after its pod.",
  "device.history": "How far back the NetBotz remembers this sensor. This dashboard keeps its own, longer history, so 8 hours is enough to bridge a time when the dashboard is off.",
  "device.unplugged": "An alert when this sensor is pulled out. Turn it off for sockets that are meant to be empty.",
  "device.severity": "How serious it is when this pod is no longer connected.",
  "device.profile": "What the NetBotz does when this pod is no longer connected. Profiles are under Alerting.",
  "device.alarms": "The sensor pod can beep by itself when one of its own sensors has a problem. Choose no alarm for quiet. The severity of a problem is set in its threshold.",
  "device.type": "What is plugged into this port. The NetBotz cannot find out by itself. The wrong type shows wrong values, but does no harm to a sensor.",
  "device.disabled": "Turn it off for privacy. Then there are no live pictures, no motion, and no alert pictures.",
  "device.schedule": "When the camera is on, for example only at night.",
  "device.watch": "The NetBotz compares pictures and reports motion as a sensor. You see it in the motion list, and a threshold can send an alert.",
  "device.sensitivity": "How much a spot must change to count as motion. 1 notices the smallest change, 15 only large ones. Raise it if light or noise causes false alerts.",
  "device.area": "How large the moving part must be. 1 is the smallest, for example a mouse. 15 needs something large.",
  "device.outline": "Marks the moving part in the picture with a dotted line.",
  "device.mask": "Motion in the red squares is ignored. The camera still shows them.",
  "device.brightness": "From 0 to 255. Try small steps, and look at the live picture after saving.",
  "device.gamma": "Makes dark parts lighter without changing the bright ones much. From 1 to 3.55. 1.8 is usual.",
  "device.light": "The kind of light in the room, so that white looks white. Automatic suits a room where the light changes.",
  "device.red": "How strong red is, from 0 to 254.",
  "device.blue": "How strong blue is, from 0 to 254.",
  "device.flip": "For a camera that hangs upside down. This turns the picture in the NetBotz itself, also in its alerts. If you already turned it in the settings of this dashboard, undo it there.",
  "device.stamp": "Where the NetBotz writes the date and time in the picture.",
  "device.wide": "The camera sees more than it sends at 640x480. Show all of it in a smaller scale, or only a part in full detail. With a part, only motion inside of it counts.",
  "device.pan_x": "Which part of the whole picture to show, from left to right. The middle is 0.",
  "device.pan_y": "Which part of the whole picture to show, from top to bottom. The middle is 0.",
  "device.mode": "How large alert pictures are. Larger ones need more room, so fewer fit.",
  "device.quality": "How much alert pictures are compressed. More compression saves room but loses detail.",
  "device.interval": "How many alert pictures are taken each second. 1 or 2 are enough to recognize someone.",
  "device.after": "For how long pictures are taken after the alert.",
  "device.before": "Also keeps pictures from before the alert, so you see what led to it. Only a few seconds fit. This cannot be used together with a wait.",
  "device.delay": "Waits before the first picture, for example until a light is on. Only possible without pictures from before the alert.",
  "device.max_percent": "Limits how fast live pictures can be for everyone who watches. Lower it if the NetBotz becomes slow.",
  "device.max_mode": "The largest live picture that anyone can choose. Lower it if the NetBotz becomes slow.",
  // Live view
  "live.size": "The largest size shows the most detail and is best for focusing, but is a little slower. This does not change the size in the widget.",
  "live.zoom": "Enlarges a part of the picture. Drag the picture to look at another part. For focusing, use the largest size and 2× or more.",
  "live.focus": "How sharp the middle of what you see is. Point the camera at something with fine detail, such as print, in good light. Turn the lens slowly until the bar reaches its highest mark. Keep everything still, because motion changes it too.",
  // Alerts of the NetBotz, reports, and export
  "alerts.clear": "Takes an alert that is over off this list, for everyone. Nothing is deleted in the NetBotz. A problem that is still there stays visible: mark it as seen or as resolved instead.",
  "alerts.resolve": "For thresholds that wait for someone to confirm them, or if you have seen enough of an alert. Everyone with the login can do it, and the name of the dashboard's user is noted.",
  "alerts.note": "What was wrong or what you did, for example: fan replaced. It is kept as long as the alert.",
  "report.enable": "Turn it off to keep the settings without sending anything.",
  "report.minutes": "How often the report is sent. Once a day is usual.",
  "report.schedule": "When reports may be sent, for example only on working days.",
  "report.sensors": "Which readings are in the report. Without shared pods or scanned devices, all three choices give the same.",
  "report.pictures": "Adds one current picture of each camera.",
  "report.maps": "Adds the maps that were made in Advanced View.",
  "report.graphs": "Adds graphs of the sensors.",
  "report.graph_hours": "How far back the graphs go. The NetBotz must keep that much history, which you set for each sensor under Devices.",
  "report.addresses": "Who gets the report, one address on each line.",
  "report.hostname": "The name or address of the FTP server.",
  "report.url": "The address that receives the report, starting with http:// or https://. It must understand the format of NetBotz.",
  "report.userid": "User name, if the server needs a login. Otherwise empty.",
  "report.password": "Password for that user. Empty keeps the one it has.", // pragma: allowlist secret
  "report.path": "The folder for the files. Missing folders are created. ${SERIAL} and ${DATE} are filled in by the NetBotz.",
  "report.fname": "The name of the files, without an ending. With ${TIME} in it, a new report does not replace an old one.",
  "report.security": "How carefully an https server is checked. Checking is safer, but fails with a certificate that you made yourself.",
  "export.open": "Save the readings of several sensors as a file for a spreadsheet.",
  "export.from": "The first moment to include. The first row of each sensor is the reading that was in force then.",
  "export.to": "The last moment to include.",
  "export.separator": "Choose semicolon if your spreadsheet puts everything into one column, as it does in many European languages.",
  "export.times": "Date and time use the time zone of this dashboard. Milliseconds are for programs.",
  // Mail server
  "mail.test": "Sends one e-mail to this address through the saved mail server, so save your changes first. If nothing arrives in a few minutes, check the settings above and your spam folder.",
  "mail.from": "The sender of the e-mails. Some mail servers accept only addresses that they know.",
  "mail.hostname": "The name or address of your mail server, for example smtp.example.com. Empty means none.",
  "mail.port": "Often 25 without encryption, or 587 with it. Your mail provider tells which one.",
  "mail.usessl": "Required is safer, because the password is never sent in the open. If it does not work, the server may be too new for this old device.",
  "mail.user": "Only if the server needs a login. Leave it empty otherwise. This also removes the stored password.",
  "mail.password": "The password for that user. Empty keeps the one it has. Some providers need a special app password here.", // pragma: allowlist secret
};

// ---- The bubble ----
let bubble = null; // { node, owner, pinned }
let leaving = 0; // a short wait, so that the mouse can move onto the bubble
function hideHelp() {
  clearTimeout(leaving);
  if (!bubble) return;
  bubble.owner.setAttribute("aria-expanded", "false"); bubble.owner.removeAttribute("aria-describedby"); bubble.node.remove(); bubble = null;
}
function leaveHelp(e) {
  if (e.pointerType !== "mouse" || !bubble || bubble.pinned) return;
  clearTimeout(leaving); leaving = setTimeout(hideHelp, 300);
}
/** Ties a label to its control. Otherwise a click on the words would go to the
 *  first thing inside that can be pressed, which is the "?". */
let labelled = 0;
function tie(label, control) {
  control.id ||= `control-${++labelled}`; label.htmlFor = control.id;
  return label;
}
function showHelp(owner, text, pinned) {
  clearTimeout(leaving);
  if (bubble && bubble.owner === owner) { bubble.pinned = bubble.pinned || pinned; return; }
  hideHelp();
  const node = document.createElement("div");
  node.className = "help-bubble"; node.id = "help-bubble"; node.setAttribute("role", "tooltip"); node.textContent = text;
  // Inside an open dialog, because nothing outside of it can be on top of it.
  (owner.closest("dialog") || document.body).append(node);
  const at = owner.getBoundingClientRect(), size = node.getBoundingClientRect(), edge = 8;
  const below = at.bottom + 6 + size.height < innerHeight - edge;
  node.style.left = `${Math.max(edge, Math.min(at.left + at.width / 2 - size.width / 2, innerWidth - size.width - edge))}px`;
  node.style.top = `${below ? at.bottom + 6 : Math.max(edge, at.top - size.height - 6)}px`;
  owner.setAttribute("aria-expanded", "true"); owner.setAttribute("aria-describedby", "help-bubble");
  node.onpointerenter = () => clearTimeout(leaving); node.onpointerleave = leaveHelp;
  bubble = { node, owner, pinned };
}
/** A "?" for the setting, or nothing if there is no text for it. */
function helpFor(key, label = "this setting") {
  const text = HELP[key];
  if (!text) return [];
  const b = document.createElement("button");
  b.type = "button"; b.className = "help"; b.textContent = "?"; b.dataset.key = key;
  b.setAttribute("aria-label", `What is “${label}”?`); b.setAttribute("aria-expanded", "false");
  // A tap also sends mouse events, so only a real mouse opens it by hovering.
  b.onpointerenter = (e) => { if (e.pointerType === "mouse") showHelp(b, text, false); };
  b.onpointerleave = leaveHelp;
  b.onclick = (e) => { e.preventDefault(); e.stopPropagation(); if (bubble && bubble.owner === b && bubble.pinned) hideHelp(); else showHelp(b, text, true); };
  return [b];
}
document.addEventListener("click", (e) => { if (bubble && !bubble.node.contains(e.target)) hideHelp(); });
document.addEventListener("scroll", hideHelp, true);
document.addEventListener("close", hideHelp, true);
addEventListener("resize", hideHelp);
// Escape closes the bubble first, and the dialog only after that.
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && bubble) { e.preventDefault(); e.stopPropagation(); hideHelp(); } }, true);

// Settings that are written in index.html say which text they need.
for (const node of document.querySelectorAll("[data-help]")) {
  const text = HELP[node.dataset.help];
  if (node.tagName === "BUTTON") { node.title = text; continue; }
  const control = node.querySelector("input, select"), words = node.firstChild ? node.firstChild.textContent.trim() : "these buttons";
  if (control) { tie(node, control); control.setAttribute("aria-label", words); control.setAttribute("aria-description", text); control.before(...helpFor(node.dataset.help, words)); }
  else node.append(" ", ...helpFor(node.dataset.help, words));
}
