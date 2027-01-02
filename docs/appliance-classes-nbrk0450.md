# What a NetBotz Rack Monitor 450 (NBRK0450), firmware 4.6.4 holds

Made by `scripts/survey_appliance.py`. It lists names and types only. Query a
class with `<type-class-query class="NAME"/>`, where NAME is the last part of its
path. See [the XML reference](xml-reference.md).

120 classes, 684 variables.

## /

- Variables: 1, type struct
- Fields: `enclosure` varid, `errortype` varid, `severity` string, `starttime` utc-msec
- Details: `nbDescription`, `nbEncID`, `nbErroResolved`, `nbErrorTypeID`, `nbLabel`

## /nbAPCTrapReceiverSettings

- Variables: 1, type struct
- Details: `nbEncID`

## /nbAdvancedViewSettings

- Variables: 1, type string

## /nbAlertAction

- Variables: 9, type struct
- Fields: `class` varid, `errtypes` varid-list, `incgraph` bool, `incmap` bool, `incpix` u32, `incsnd` bool, `indefaultsched` bool, `parm_N` struct, `sched` string, `secopt` i32, `sevlist` string-list
- Details: `nbAlertActionCls`, `nbLabel`

## /nbAlertActionClass

- Variables: 19, type struct
- Fields: `canincgraph` bool, `canincmap` bool, `canincpix` bool, `canincsnd` bool, `exec` string, `locale` string, `max_runs` u32, `parm_N` struct, `usesnet` bool
- Details: `nbLabel`

## /nbAlertProfile

- Variables: 2, type struct
- Fields: `sched_N` struct
- Details: `nbLabel`

## /nbApp

- Variables: 4, type struct
- Fields: `product` string, `vendor` string, `version` string

## /nbArgusWireless/nbArgusCommissionList

- Variables: 1, type string-list

## /nbArgusWireless/nbArgusCommissionListUpdate

- Variables: 1, type i64
- Details: `addNodes`, `deleteNodes`

## /nbArgusWireless/nbArgusOpenJoinCls

- Variables: 1, type string-list
- Details: `enableTime`, `enabled`, `expirePeriod`, `maxNodes`, `uniqueId`

## /nbArgusWireless/nbArgusOpenJoinStateCls

- Variables: 1, type u32

## /nbArgusWireless/nbArgusRejectList

- Variables: 1, type string-list

## /nbArgusWireless/nbArgusWirelessDeviceSettings

- Variables: 1, type null
- Details: `connected`, `ctrl`, `debugCmd`, `firmwareUpgradeReady`, `firmwareUpgradeStart`, `handlerId`, `pid`, `portDev`, `reset`, `sku`, `spmState`, `timestamp`, `usbPort`

## /nbArgusWirelessDaemonStats

- Variables: 1, type null
- Details: `fwUpgPriorTransfer`, `lastCommListModifyTime`, `lastCoordinatorConnectTime`, `lastDaemonExitTime`, `lastFirmwareSwitchTime`, `lastFirmwareXferCompleteTime`, `lastFirmwareXferStartTime`, `lastHotshotSentTime`, `lastZCResetTime`, `networkSize`, `packetCount`, `sjoinRejectCount`, `zcHotshotSentCount`, `zcXAddress`

## /nbAudioClip

- Variables: 62, type struct
- Fields: `clipfile` string, `format` string
- Details: `nbLabel`

## /nbAudioIn/nbOwlAudioIn

- Variables: 1, type struct
- Details: `nbAudioCaptureCap`, `nbAudioCaptureDef`, `nbAudioDSPDev`, `nbAudioIntEnable`, `nbAudioIntEnableOnAlarm`, `nbAudioIntSupported`, `nbAudioMixerDev`, `nbAudioModeLabels`, `nbAudioModeRates`, `nbAudioModes`, `nbEncID`, `nbLabel`

## /nbAudioOut/nbOwlAudioOut

- Variables: 1, type struct
- Details: `nbAudioDSPDev`, `nbAudioIntSupported`, `nbAudioMixerDev`, `nbAudioModeLabels`, `nbAudioModeRates`, `nbAudioModes`, `nbEncID`, `nbLabel`

## /nbBootEnviron

- Variables: 1, type struct
- Fields: `autoload` string, `baudrate` string, `boardid` string, `bootcmd` string, `bootdelay` string, `bootstopkey` string, `bootversion` string, `compactflash` string, `defhostname` string, `ethact` string, `ethaddr` string, `featureflags` string, `gatewayip` string, `hostname` string, `ipaddr` string, `ipv6addr` string, `manuf` string, `manuf_date` string, `mechtype` string, `mtdparts` string, `nbErasLimit` string, `nbErasPodShareEnable` string, `nbHawkLimit` string, `nbOwlLimit` string, `nbRmtCamLimit` string, `nbSPSharedLimit` string, `nbSmkLimit` string, `nbSplkLimit` string, `nbUnregCardLimit` string, `netmask` string, `numusbports` string, `objid` string, `pciretry` string, `prodfullmodel` string, `prodmodel` string, `prodsubmodel` string, `prodtype` string, `resetpin` string, `revision` string, `root` string, `rootfstype` string, `serial#` string, `stderr` string, `stdin` string, `stdout` string, `svc_date` string, `syscon` string, `vendor` string

## /nbCCReportHTTPSettings

- Variables: 1, type struct
- Fields: `enable` bool, `incpix` bool, `interval` u32, `locale_N` string, `password_N` password, `schedule` string, `secopt` u32, `sensorprio` i32, `url_N` string, `userid_N` string
- Details: `nbLabel`

## /nbCamera/nbMdgCamera

- Variables: 1, type struct
- Fields: `motion` u32
- Details: `nbCamerModeTypicalPicSize`, `nbCameraAssocSensors`, `nbCameraAudioIn`, `nbCameraAudioOut`, `nbCameraBalancePresetIndex`, `nbCameraBalancePresets`, `nbCameraBlueBalance`, `nbCameraBrightness`, `nbCameraCaptureDef`, `nbCameraDev`, `nbCameraDisable`, `nbCameraDisableSched`, `nbCameraFlip`, `nbCameraFullView`, `nbCameraMaxIntMode`, `nbCameraMaxIntPct`, `nbCameraModeLabels`, `nbCameraModeMaxCaptureCount`, `nbCameraModeMaxRate`, `nbCameraModePanRange`, `nbCameraModeRes`, `nbCameraModes`, `nbCameraMotionCap`, `nbCameraMotionCfg`, `nbCameraMotionDisabled`, `nbCameraMotionID`, `nbCameraOverlayZones`, `nbCameraQualModeInfo`, `nbCameraQuality`, `nbCameraQualityModeLabels`, `nbCameraQualityModes`, `nbCameraRedBalance`, `nbCameraSurveilCap`, `nbCameraTimePlacement`, `nbEncID`, `nbGammaCorrection`, `nbLabel`, `nbSNMPEnterpriseOID`

## /nbCaptureLimit

- Variables: 1, type struct
- Fields: `maxduration` u32, `preeventaudiosupport` bool, `preeventpixratelimit` double, `preeventpixsizelimit` u32, `totalsizelimit` u32

## /nbCaptureStoreConfig

- Variables: 1, type struct
- Fields: `do_claim` bool, `do_init` bool, `do_status_update` bool, `do_swap` bool, `domain` string, `drive` string, `maxspace` u32, `net_fs` string, `password` password, `uid` u32, `userid` string
- Details: `nbIsLicensed`, `nbUpdateScript`

## /nbCaptureStoreState

- Variables: 1, type struct
- Fields: `available_drive_sizes` string-list, `available_drives` string-list, `available_net_fs` string-list, `configured_drive` string, `configured_net_fs` string, `configured_subdir` string, `curquota` u32, `curused` u32, `drive_status` string, `drivesize` u32, `mounted_drive` string, `mounted_net_fs` string

## /nbCertificate

- Variables: 2, type struct
- Fields: `certificate` string, `hostname` string, `privkey` password
- Details: `nbEncID`, `nbUpdateScript`

## /nbClipExportFormat

- Variables: 2, type struct
- Details: `nbLabel`

## /nbClock

- Variables: 1, type utc
- Details: `nbUpdateScript`

## /nbConfigSerialCls

- Variables: 1, type string

## /nbConfigUpdTimeCls

- Variables: 1, type utc

## /nbCrawlerCap

- Variables: 1, type struct
- Fields: `can_add_ddfs` bool, `cur_adv_crawlers` u32, `ddf_format` string, `ddf_format_rev` i32, `max_adv_crawlers` u32, `max_devices` u32, `min_interval` u32

## /nbCrawlerConfig/nbCrawledDDF

- Variables: 1, type string-list
- Details: `nbLabel`

## /nbCrawlerConfig/nbCrawledObject

- Variables: 1, type struct
- Fields: `devicealarmprofile` varid, `nbCommunity` string, `nbDoTraceRoute` bool, `nbMaxHop` u32, `nbOfflinePingFail` bool, `nbOfflineScanFail` bool, `nbPeriodicUpdate` u32, `nbPort` u32, `nbRetries` u32, `nbTimeout` u32
- Details: `nbSNMPScanNow`

## /nbCrawlerConfig/nbSNMPScanDDF

- Variables: 50, type xml

## /nbCrawlerOIDsVer

- Variables: 1, type u32

## /nbDINSensorType

- Variables: 45, type struct
- Fields: `class` string, `parms` struct, `ver` i64
- Details: `nbLabel`

## /nbDNSSettings

- Variables: 1, type struct
- Fields: `dns1` string, `dns2` string, `dns3` string, `domain` string, `ipv6dns1` string, `ipv6dns2` string, `ipv6dns3` string, `ipv6domain` string
- Details: `nbEncID`, `nbUpdateScript`

## /nbDNSSettingsStatus

- Variables: 1, type struct
- Fields: `dns1` string, `dns2` string, `dns3` string, `domain` string, `ipv6dns1` string, `ipv6dns2` string, `ipv6dns3` string, `ipv6domain` string

## /nbDataSetList

- Variables: 1, type string-list

## /nbDebugLevelCls

- Variables: 30, type u32
- Details: `nbLabel`

## /nbDefCamera

- Variables: 1, type varid

## /nbDefaultRouteCls

- Variables: 1, type varid
- Details: `nbUpdateScript`

## /nbDynDNSCap

- Variables: 1, type struct
- Fields: `ip_addr_opt_lbls` nls-string-list, `ip_addr_opts` string-list, `svc_opt_lbls` nls-string-list, `svc_opts` string-list

## /nbDynDNSCnf

- Variables: 1, type struct
- Fields: `enable` bool, `hostname` string, `ip_addr_opt` string, `last_good_ip` string, `last_good_ip_time` utc, `last_update_msg` nls-string, `password` password, `stopped_by_error` bool, `svc_opt` string, `userid` string
- Details: `nbUpdateScript`

## /nbEncFolder

- Variables: 10, type struct
- Fields: `desc` nls-string, `hasIPMI` bool, `hasSNMP` bool, `hascamera` bool, `hasrackaccess` bool, `icon` string, `label` nls-string, `title` nls-string

## /nbEnclosure

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbClassLabel`, `nbDefLabel`, `nbEncFolderID`, `nbEncMenuIcons`, `nbEncNBCIcon`, `nbEncUnplugProfile`, `nbEncUnplugSev`, `nbEnum`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbProductData`, `nbSNMPEnterpriseOID`, `nbSerialNum`, `nbSortPrio`, `nbStartupTime`, `nbUpdateScript`

## /nbEnclosure/nbAlinkEnc/nbAlinkSP150IntEnc

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbClassLabel`, `nbDefLabel`, `nbDockedToEncID`, `nbEncFolderID`, `nbEncMenuIcons`, `nbEncNBCIcon`, `nbEncUnplugProfile`, `nbEncUnplugSev`, `nbEnum`, `nbErrorStatusAlarmCfg`, `nbErrorStatusAlarmOpts`, `nbIcon`, `nbIsIntegratedPod`, `nbLabel`, `nbLocationData`, `nbParentEnc`, `nbProductData`, `nbSNMPEnterpriseOID`, `nbSerialNum`, `nbSortPrio`, `nbStartupTime`

## /nbEnclosure/nbUSBEnclosure/nbOwlEnc

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbClassLabel`, `nbDefLabel`, `nbEncFolderID`, `nbEncMenuIcons`, `nbEncNBCIcon`, `nbEncUnplugProfile`, `nbEncUnplugSev`, `nbEnum`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbParentEnc`, `nbPortID`, `nbProductData`, `nbSNMPEnterpriseOID`, `nbSerialNum`, `nbSortPrio`, `nbStartupTime`, `nbUSBDevMap`, `nbUSBDevPath`

## /nbErrorCondSettings

- Variables: 1, type struct
- Fields: `maxresolved` u32, `maxresolvedage` u32

## /nbErrorType

- Variables: 23, type struct
- Fields: `abbrev` string, `nbdesc` nls-string-list, `nblabel` nls-string, `rtn_txtmsg` nls-string-list, `rtn_txttitle` nls-string, `snmpv1specificrtntype` u32, `snmpv1specifictype` u32, `txtmsg` nls-string-list, `txttitle` nls-string
- Details: `nbAudioClipID`, `nbLabel`

## /nbEventLogSettings

- Variables: 1, type struct
- Fields: `enabled` bool, `extended_pathname` string, `maxfiles` u32, `maxsize` u32, `pages` u32, `pathname` string, `period` u32

## /nbFTPDSettings

- Variables: 1, type struct
- Fields: `enabled` bool, `pwd` password, `uid` string, `upgradeallowed` bool
- Details: `nbUpdateScript`

## /nbFeature

- Variables: 79, type null
- Details: `nbIsEnabled`, `nbIsLicensed`, `nbLicenseRequired`, `nbMaxValue`

## /nbFeatureList

- Variables: 11, type null
- Details: `featurelist`, `version`

## /nbFileObj/nbAudioClipFileObj

- Variables: 2, type struct
- Fields: `fmt` string, `maxsize` u32, `md5` octet, `size` u32
- Details: `nbLabel`, `nbUpdateScript`

## /nbFileObjCapabilities

- Variables: 1, type struct
- Fields: `curcount` u32, `curtotalsize` u32, `maxcount` u32, `maxtotalsize` u32

## /nbGlobalAlertProfile

- Variables: 1, type struct
- Fields: `disableuntil` utc, `sched_N` struct
- Details: `nbLabel`

## /nbHTMLPanel

- Variables: 6, type struct
- Fields: `img` string, `pass_encid` bool, `priv` i32, `sortweight` i32, `tabname` nls-string, `url` string
- Details: `nbLabel`

## /nbIPFilterOptions

- Variables: 1, type struct
- Fields: `advanced` bool
- Details: `acceptNames`, `includeNames`, `protocolNames`

## /nbIPFilterSettings

- Variables: 1, type struct
- Details: `nbEncID`, `nbUpdateScript`

## /nbIPInterface

- Variables: 1, type struct
- Fields: `enable` bool, `gateway` string, `hostname` string, `interface` string, `ip` string, `ipv6Addr` string-list, `ipv6Enable` bool, `ipv6EnableNeighborDiscovery` bool, `ipv6EnableRouterDiscovery` bool, `ipv6UseDhcp` bool, `media` u32, `mtu` u32, `natalias` string, `subnet` string, `updatetoggle` bool, `usedhcp` bool
- Details: `nbEncID`, `nbLabel`, `nbUpdateScript`

## /nbIPInterfaceStatus

- Variables: 1, type struct
- Fields: `enable` bool, `gateway` string, `hostname` string, `interface` string, `ip` string, `ipv6Addr` string-list, `ipv6DhcpMode` u32, `ipv6Enable` bool, `ipv6EnableMulticast` bool, `ipv6LinkLocalAddr` string, `ipv6StatelessAddr` string-list, `ipv6StaticAddr` string, `ipv6UseDhcp` bool, `linkisup` bool, `subnet` string, `usedhcp` bool
- Details: `nbEncID`

## /nbIPMICap

- Variables: 1, type struct
- Fields: `max_devices` u32

## /nbKnownSerialNums

- Variables: 1, type string-list

## /nbLanguageSettings

- Variables: 1, type struct
- Fields: `enable` bool, `languages` string-list, `maximum` u32, `versions` string-list

## /nbLicensableFunc

- Variables: 2, type struct
- Fields: `funccode` i32, `needreboot` bool
- Details: `nbIsLicensed`, `nbLabel`, `nbLicenseKeyID`, `nbMaxScannerPacks`, `nbNumMonitoredDevices`, `nbNumScannerPacks`, `nbProductData`, `nbUpdateScript`

## /nbLocalAdmin

- Variables: 1, type struct
- Fields: `password` password
- Details: `nbUpdateScript`

## /nbLocaleSettings

- Variables: 1, type struct
- Fields: `language` string, `timezone` string
- Details: `nbEncID`, `nbLanguageSelections`, `nbTimeZoneSelections`, `nbUpdateScript`, `nbUse12HourMode`

## /nbMapCapabilities

- Variables: 1, type struct
- Fields: `map_fmts` string-list, `map_types` string-list, `max_dim_sample` string, `max_pixels` u32

## /nbModbusOptions

- Variables: 1, type struct
- Fields: `nbRegisterConfigOpts` struct, `nbSerialOpts` struct

## /nbModbusSlave/nbModbusSlaveDeviceSettings

- Variables: 1, type struct
- Fields: `nbSerialSettings` struct, `nbTCPSettings` struct
- Details: `nbAlertsMax`, `nbReadMax`, `nbReadMin`, `nbResvMax`, `nbResvMin`, `nbTCPPortMax`, `nbTCPPortMin`, `nbWriteMax`, `nbWriteMin`

## /nbModemResetSettings

- Variables: 1, type struct
- Fields: `enabled` bool
- Details: `nbEncID`, `nbUpdateScript`

## /nbModemSettings

- Variables: 18, type struct
- Fields: `CountryCode_Cmd` string, `SupportedCountries` string-list, `fixed_baud` string, `has_SIM` bool, `nbPPP_Settings` struct, `nbSMS_Settings` struct
- Details: `nbLabel`

## /nbNTPSettings

- Variables: 1, type struct
- Fields: `enable` bool, `ntp1` string, `ntp2` string, `ntp3` string
- Details: `nbEncID`, `nbNTPServerPool`, `nbUpdateScript`

## /nbPeriodicExec

- Variables: 1, type struct
- Fields: `command` string, `interval` u32, `schedule` string

## /nbPeriodicReport/nbPeriodicReportEmail

- Variables: 1, type struct
- Fields: `enable` bool, `graphprio` i32, `graphtime` u32, `incpix` bool, `interval` u32, `locale` string-list, `schedule` string, `sensorprio` i32, `targets` string-list
- Details: `nbLabel`, `nbUpdateScript`

## /nbPeriodicReport/nbPeriodicReportFTP

- Variables: 1, type struct
- Fields: `enable` bool, `fname_N` string, `graphprio` i32, `graphtime` u32, `hostname_N` string, `incmaps` bool, `incpix` bool, `interval` u32, `locale_N` string, `password_N` password, `path_N` string, `schedule` string, `sensorprio` i32, `userid_N` string
- Details: `nbLabel`, `nbUpdateScript`

## /nbPeriodicReport/nbPeriodicReportHTTP

- Variables: 1, type struct
- Fields: `enable` bool, `incpix` bool, `interval` u32, `locale_N` string, `password_N` password, `schedule` string, `secopt` u32, `sensorprio` i32, `url_N` string, `userid_N` string
- Details: `nbLabel`, `nbUpdateScript`

## /nbPolicyBlock

- Variables: 14, type struct
- Fields: `class` varid, `inp_N` struct, `parm_N` struct
- Details: `nbLabel`, `nbPolicyBlockCls`, `nbSensorID`

## /nbPolicyClass/nbPrimitivePolicyClass

- Variables: 47, type struct
- Fields: `inp_N` struct, `inpset_N` struct, `out_N` struct, `parm_N` struct
- Details: `nbLabel`

## /nbPolicyClass/nbSimpleThreshPolicyClass

- Variables: 18, type struct
- Fields: `inp_N` struct, `parm_N` struct
- Details: `nbLabel`

## /nbPort/nbDINPort/nbAlinkCurrentInput

- Variables: 4, type u32
- Details: `nbAudioClipID`, `nbClassLabel`, `nbDINSensorIDSuffix`, `nbDINSupports4to20mA`, `nbDINSupportsAverage`, `nbDINSupportsDryContact`, `nbDINSupportsRMS`, `nbDefLabel`, `nbEncID`, `nbEnum`, `nbLabel`, `nbSNMPEnterpriseOID`

## /nbPort/nbDINPort/nbAlinkDryContact

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbClassLabel`, `nbDINSensorDef`, `nbDINSensorIDSuffix`, `nbDINSupports4to20mA`, `nbDINSupportsAverage`, `nbDINSupportsDryContact`, `nbDINSupportsRMS`, `nbDefLabel`, `nbEncID`, `nbEnum`, `nbLabel`, `nbSNMPEnterpriseOID`

## /nbPort/nbRelayOutPort/nbAlinkRelayOutPort

- Variables: 2, type u32
- Details: `nbAudioClipID`, `nbDefLabel`, `nbEncID`, `nbEnum`, `nbLabel`, `nbRelayOutCurState`, `nbRelayOutIDSuffix`, `nbSNMPEnterpriseOID`

## /nbPort/nbUSBPort

- Variables: 5, type u32
- Details: `nbAudioClipID`, `nbDefLabel`, `nbEncID`, `nbEnum`, `nbLabel`, `nbSNMPEnterpriseOID`, `nbUSBBusMap`

## /nbPrivSet

- Variables: 5, type struct
- Fields: `privflags` octet
- Details: `nbIsEnabled`, `nbLabel`

## /nbProxySettings

- Variables: 1, type struct
- Fields: `httphost` string, `httppassword` password, `httpport` u32, `httpuserid` string, `sockshost` string, `sockspassword` password, `socksport` u32, `socksuserid` string

## /nbRackAccess/nbRackAccessCards

- Variables: 1, type struct-list
- Details: `nbLastUpdate`, `nbMaxCards`, `nbUpdateScript`

## /nbRackAccess/nbRackAccessOptions

- Variables: 1, type u32
- Details: `nbAutolockMax`, `nbAutolockMin`, `nbCardFormats`, `nbCardPrivileges`, `nbGroupMax`, `nbLastUpdate`

## /nbRackAccess/nbRackAccessSettings

- Variables: 1, type struct
- Fields: `nbAutolock` u32, `nbCardFormat` u32
- Details: `nbLastUpdate`, `nbUpdateScript`

## /nbRegistration

- Variables: 1, type struct
- Fields: `registered` bool, `registered_cookie` string, `registered_date` utc, `registered_guid` string, `registered_userid` string
- Details: `nbEncID`

## /nbRelayOutType

- Variables: 7, type struct
- Fields: `class` string, `parms` struct, `ver` i64
- Details: `nbLabel`

## /nbRemoteConnections

- Variables: 1, type struct
- Fields: `enabled` bool, `maxconnections` u32, `timeperiod` u32
- Details: `connections`, `timestamps`

## /nbRemoteLogCls

- Variables: 1, type struct
- Fields: `hostname` string, `port` u32
- Details: `nbUpdateScript`

## /nbRmtLinkCap

- Variables: 1, type struct
- Fields: `max_camera_pods` u32, `max_links` u32, `max_pods` u32

## /nbSMTPSettings

- Variables: 1, type struct
- Fields: `from` string, `mail_N` struct
- Details: `nbEncID`

## /nbSNMPScanSensorMapCls

- Variables: 3, type struct-list

## /nbSNMPScanUserOptions

- Variables: 1, type struct
- Fields: `fielddefaults_N` bool, `fieldids` string-list, `fieldlabels` nls-string-list, `prereqfieldids` string-list

## /nbSNMPSettings

- Variables: 1, type struct
- Fields: `enabled` bool, `oid_bits` u32, `port` u32, `read_community` password, `read_write_community` password, `snmpv3enc` string, `snmpv3ids` varid-list, `snmpv3md` string
- Details: `nbEncID`, `nbUpdateScript`

## /nbSensor/nbNumSensor/nbDewPointSensor/nbAlinkDewPointSensor

- Variables: 2, type double
- Details: `myTempSensor`, `nbAudioClipID`, `nbEncID`, `nbEncMenuIcons`, `nbHistoryTime`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbMaxHistoryTime`, `nbMaxVal`, `nbMinVal`, `nbPrintPattern`, `nbPrintfFmt`, `nbReportPrio`, `nbSNMPEnterpriseOID`, `nbSensorIsUnplugged`, `nbSensorMonitored`, `nbSensorPlugged`, `nbSensorTimeBlocked`, `nbSimpleThreshDef`, `nbSimpleThreshDefDone`, `nbSortPrio`, `nbSugThreshCls`, `nbUnitsID`, `nbValInc`

## /nbSensor/nbNumSensor/nbHumidSensor/nbAlinkHumidSensor

- Variables: 2, type double
- Details: `nbAdjust`, `nbAudioClipID`, `nbEncID`, `nbEncMenuIcons`, `nbHistoryTime`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbMaxHistoryTime`, `nbMaxVal`, `nbMinVal`, `nbPrintPattern`, `nbPrintfFmt`, `nbReportPrio`, `nbSNMPEnterpriseOID`, `nbSensorIsUnplugged`, `nbSensorMonitored`, `nbSensorPlugged`, `nbSensorTimeBlocked`, `nbSimpleThreshDef`, `nbSimpleThreshDefDone`, `nbSortPrio`, `nbSugThreshCls`, `nbUnitsID`, `nbValInc`

## /nbSensor/nbNumSensor/nbTempSensor/nbAlinkTempSensor

- Variables: 2, type double
- Details: `nbAdjust`, `nbAudioClipID`, `nbEncID`, `nbEncMenuIcons`, `nbHistoryTime`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbMaxHistoryTime`, `nbMaxVal`, `nbMinVal`, `nbPrintPattern`, `nbPrintfFmt`, `nbReportPrio`, `nbSNMPEnterpriseOID`, `nbSensorIsUnplugged`, `nbSensorMonitored`, `nbSensorPlugged`, `nbSensorTimeBlocked`, `nbSimpleThreshDef`, `nbSimpleThreshDefDone`, `nbSortPrio`, `nbSugThreshCls`, `nbUnitsID`, `nbValInc`

## /nbSensor/nbStateSensor/nbAlinkRopeLeakSensor

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbEncID`, `nbEnum`, `nbHistoryTime`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbMaxHistoryTime`, `nbReportPrio`, `nbSNMPEnterpriseOID`, `nbSensorIsUnplugged`, `nbSensorMonitored`, `nbSensorPlugged`, `nbSensorTimeBlocked`, `nbSimpleThreshDef`, `nbSimpleThreshDefDone`, `nbSortPrio`, `nbSugThreshCls`

## /nbSensor/nbStateSensor/nbBoolSensor/nbCamMotSnr

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbDefault`, `nbEncID`, `nbEnum`, `nbHistoryTime`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbMaxHistoryTime`, `nbReportPrio`, `nbSNMPEnterpriseOID`, `nbSensorMonitored`, `nbSensorTimeBlocked`, `nbSimpleThreshDef`, `nbSimpleThreshDefDone`, `nbSortPrio`, `nbSugDefCamera`, `nbSugThreshCls`

## /nbSensor/nbStateSensor/nbBoolSensor/nbDoorSensor

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbEncID`, `nbEncMenuIcons`, `nbEnum`, `nbHistoryTime`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbMaxHistoryTime`, `nbReportPrio`, `nbSNMPEnterpriseOID`, `nbSensorIsUnplugged`, `nbSensorMonitored`, `nbSensorNeverPlugged`, `nbSensorPlugged`, `nbSensorTimeBlocked`, `nbSimpleThreshDef`, `nbSimpleThreshDefDone`, `nbSortPrio`, `nbSugDefCamera`, `nbSugThreshCls`

## /nbSensor/nbStateSensor/nbBoolSensor/nbDryContactSnr/nbDINDryContact

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbDefault`, `nbEncID`, `nbEncMenuIcons`, `nbEnum`, `nbHistoryTime`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbMaxHistoryTime`, `nbPortID`, `nbReportPrio`, `nbSNMPEnterpriseOID`, `nbSensorMonitored`, `nbSensorTimeBlocked`, `nbSimpleThreshDef`, `nbSimpleThreshDefDone`, `nbSortPrio`, `nbSugDefCamera`, `nbSugThreshCls`

## /nbSensor/nbStateSensor/nbBoolSensor/nbLinkStatusSnr

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbDefault`, `nbEncID`, `nbEnum`, `nbHistoryTime`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbMaxHistoryTime`, `nbReportPrio`, `nbSNMPEnterpriseOID`, `nbSensorMonitored`, `nbSensorTimeBlocked`, `nbSimpleThreshDef`, `nbSimpleThreshDefDone`, `nbSortPrio`, `nbSugThreshCls`

## /nbSensor/nbStateSensor/nbBoolSensor/nbLinkStatusSnr/nbAlinkBusPowerSensor

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbDefault`, `nbEncID`, `nbEnum`, `nbHistoryTime`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbMaxHistoryTime`, `nbReportPrio`, `nbSNMPEnterpriseOID`, `nbSensorMonitored`, `nbSensorTimeBlocked`, `nbSimpleThreshDef`, `nbSimpleThreshDefDone`, `nbSortPrio`, `nbSugThreshCls`

## /nbSensor/nbStateSensor/nbBoolSensor/nbMicPlugSnr

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbDefault`, `nbEncID`, `nbEnum`, `nbHistoryTime`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbMaxHistoryTime`, `nbReportPrio`, `nbSNMPEnterpriseOID`, `nbSensorMonitored`, `nbSensorTimeBlocked`, `nbSimpleThreshDef`, `nbSimpleThreshDefDone`, `nbSortPrio`, `nbSugDefCamera`, `nbSugThreshCls`

## /nbSensor/nbStateSensor/nbBoolSensor/nbSpeakerPlugSnr

- Variables: 1, type u32
- Details: `nbAudioClipID`, `nbDefault`, `nbEncID`, `nbEnum`, `nbHistoryTime`, `nbIcon`, `nbLabel`, `nbLocationData`, `nbMaxHistoryTime`, `nbReportPrio`, `nbSNMPEnterpriseOID`, `nbSensorMonitored`, `nbSensorTimeBlocked`, `nbSimpleThreshDef`, `nbSimpleThreshDefDone`, `nbSortPrio`, `nbSugDefCamera`, `nbSugThreshCls`

## /nbSensorSet

- Variables: 1, type varid-list
- Details: `nbEncMenuIcons`, `nbLabel`

## /nbSerialPortHandlerCls

- Variables: 14, type struct
- Fields: `class_id` varid, `entrypoint` string, `library` string, `singleinst` bool
- Details: `nbLabel`

## /nbSimpleThreshPolicyBlockDef

- Variables: 37, type struct
- Fields: `class` varid, `inp_N` struct, `parm_N` struct

## /nbSoftUpgradeCls

- Variables: 1, type struct
- Fields: `arch` string, `arch_label` nls-string, `av_family` string, `base_patches` string-list, `patch_extension` string, `updates_root` string, `upgrade_arch_ver` u32

## /nbSurveilSettings

- Variables: 1, type struct
- Fields: `enabled` bool
- Details: `nbUpdateScript`

## /nbTelnetSettings

- Variables: 1, type struct
- Fields: `enabled` bool
- Details: `nbEncID`, `nbUpdateScript`

## /nbUnits

- Variables: 57, type struct
- Fields: `alternate` varid, `alternate_add` double, `alternate_scale` double, `ddfunitid` string, `ismetric` bool, `shortlabel` nls-string
- Details: `nbAltUnitsID`, `nbLabel`

## /nbUser

- Variables: 3, type struct
- Fields: `password` password, `privset` varid, `userid` string
- Details: `nbEncID`, `nbLabel`, `nbUpdateScript`

## /nbUserSecurity

- Variables: 1, type struct
- Fields: `loginfailureprofile` varid, `loginfailuresev` i32

## /nbWebServerSettings

- Variables: 1, type struct
- Fields: `http_port` u32, `https_port` u32
- Details: `nbEncID`, `nbUpdateScript`

## /nbWebServerStatus

- Variables: 1, type struct
- Fields: `http_port` u32, `http_private` bool, `https_port` u32

## /nbXbWireless/nbXbWirelessDeviceSettings

- Variables: 1, type null
- Details: `connected`, `handlerId`, `pid`, `portDev`
