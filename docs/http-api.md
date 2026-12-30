# SCSGATE HTTP API (firmware 7.004)

## v0.4 Device Manager boundary

Device Manager adds no arbitrary HTTP calls. Its display reads the cached
`/mqttdevices` table. Sync queries the fixed route below and reconciles MQTT
Discovery through Home Assistant's configured broker. Periodic checks use the
same query. Stale
Discovery cleanup is an explicit broker operation after backup, preview, and
confirmation; it is not a firmware HTTP route.

All observed routes use unauthenticated HTTP GET. Keep gateway reachable only on a trusted LAN/VLAN.

| Route | Client method | Risk |
| --- | --- | --- |
| `/`, `/help`, `/test`, `/request` | read pages | low |
| `/status` | status page; asks PIC for firmware version over UART | medium |
| `/devicename` | list/save device | medium |
| `/mqttdevices?request=query` | list devices; reads position data from the PIC over UART for cover types 9/19 | medium |
| `/mqttdevices?request=prepare,start,stop,resend` | PIC learn mode, asynchronous table import, stop/save, Discovery republish | medium |
| `/mqttdevices?request=clear` | erase census | destructive |
| `/mqttcfg` | broker settings: `broker`, `port`, `user`, `pswd`, `dom`, `dopt`, `log`, `persistence`, `alexa`; GET includes password | secret/high |
| `/setting` | Wi-Fi settings: `ssid`, `pass`, `ip`, `rip`, `uport`; GET includes password | secret/high |
| `/callback`, `/backsetting` | read/write callback | medium |
| `/reset?device=mqtt,esp,pic,all` | reboot subsystem | high except MQTT |
| `/picprog?program=T,Y` | test/flash PIC | destructive for `Y` |

`/scan` intentionally has no client method: firmware can reveal stored Wi-Fi data. `/gate` exposes only typed raw-telegram parameters (`type`, `from`, `to`, `cmd`, `resp`); no generic request proxy exists.

The integration's status and Device Manager displays use cached data. Existing
coordinator polling and manual synchronization routes continue to contact the
gateway and PIC as before.

`/request` is an HTML form for sending `/gate` commands; it is not a received
message viewer. The `log` field in `/mqttcfg` is stored by firmware, but its
`SCSLOG` publisher is enclosed in `#ifdef MQTTLOG` and the official 7.004 source
leaves that define commented out. The integration therefore monitors the
normal `scs/#` output and `SCSERROR`, while accepting `SCSLOG` when a compatible
custom firmware build publishes it.

Firmware exposes one global `prepare/start/query/stop` census. It does not
provide a separate cover-only discovery request. The integration's
**Discover covers** action therefore supplies cover-specific UP/STOP/DOWN
instructions while still preserving and presenting the complete global result.

The integration caps callback strings at 97 visible characters. Firmware starts
the callback at EEPROM offset 102 and the next field at 200, so the apparent
128-character web form can overwrite adjacent EEPROM fields.

Editing a device first reads the complete live device table, then loads its
current name, type, percentage-cover calibration (when applicable) and stored
type-1 representation. Before any write, the record is read again. An
unavailable, ambiguous, incomplete or changed record is not overwritten.
For devices without a reported maximum position, the edit does not invent one;
converting a device to percentage cover requires an explicit calibration value.
Credential input is visually masked; it is still sent once using HTTP GET, not
encrypted on the network.
