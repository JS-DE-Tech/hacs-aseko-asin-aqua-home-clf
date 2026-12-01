# Changelog

## 1.0.14

- Turn on the time-correction alarm at the configured threshold and clear it
  one minute below that threshold. The default is on at 5:00 and off at 4:00
  of displayed clock deviation. The binary sensor and combined error status
  follow the same rule.
- Remember an active time-correction alarm across gateway reconnects and
  Home Assistant restarts. A change to the threshold takes effect on the next
  valid reading.

## 1.0.13

- Replace the deprecated concentration constant with
  `UnitOfRatio.PARTS_PER_MILLION` for chlorine and chlorine target sensors.
  Values and serialized units remain unchanged (`ppm`). Preserve the declared
  Home Assistant 2024.6 minimum with a compatibility enum when the new API is
  absent, without importing the deprecated constant.
- Leave entity identities, storage, calculations and the 1.0.12 shutdown fix
  unchanged. Test sensor imports with and without the new unit enum.

## 1.0.12

- Fix delayed Home Assistant shutdown/reload with active TCP gateways: close
  the listener, gateway/cloud connections and session tasks before waiting for
  the server to close (required by Python 3.12+).
- Bound network cleanup waits and abort stalled transports. Register accepted
  connections synchronously and reject late arrivals during shutdown.
- Share cleanup between concurrent stop/unload calls, propagate cancellation to
  callers, and retain the coordinator until cleanup completes. Preserve the
  final dosing, backwash and forecast state after session processing stops.
- Add real local TCP regression tests for idle/connected shutdown, multiple
  clients, blocked cloud connection/write/close, late accepts, repeated unload,
  concurrent cleanup, cancellation and persisted state.

## 1.0.11

- Restore the complete integration runtime and translations from 1.0.9 after
  1.0.10 accidentally reverted them to 1.0.6.
- Restore container forecasts, calculated-flow-rate fallback, extended alarms,
  entity-ID preservation, option preservation, and persistent-state protections.
- Restore regression tests and CI removed in 1.0.10.
- Keep the dashboard, screenshots, and installation notes added in 1.0.10;
  restore documentation and release history for 1.0.7 through 1.0.9.

## 1.0.10

- Expand the README with desktop and mobile Pool Cockpit screenshots and notes about required additional sensors.
- Add sanitized Pool Cockpit v2.7.9 source, installation instructions, and standalone previews under `dashboard/`.
- Add a reference to the local BADU FlowSonic Plus connection through the ifm AL1350/AL1352 integration.
- This release was intended to change documentation only, but accidentally included the integration runtime from 1.0.6. Version 1.0.11 restores the 1.0.9 runtime.

## 1.0.9

- Add estimated remaining days and a translated forecast status for each of the
  four dosing containers, with independent persistent daily observation history.
- Recognize algicide/flocculation pauses when the controller dose is zero. Exclude
  pauses and unobserved gaps from consumption averages; mark stale estimates as
  provisional after long pauses.
- Preserve all existing entity IDs, including legacy duplicated-prefix IDs.
- Preserve number-entity calibration and container options when the options
  dialog is saved.
- Refuse unsupported newer tracker storage instead of overwriting it with defaults.
- Reset today's consumption at local midnight even when no gateway data arrives,
  preserving accumulated runtime and container/replacement/calibration state.
- Run Python regression tests on pushes, pull requests, and published releases.

## 1.0.8

- Use the persisted calculated pump flow rate as a fallback for consumed volume,
  remaining volume, remaining percent, and daily consumption when the editable
  configured flow rate is still `0 ml/min`.
- Keep active TCP gateway sessions alive when decoder-only options change, such as
  water-level offset, water-level alarm labels, maximum chlorine, and the time
  correction threshold.
- Keep configuration number entities available independently of the live ASEKO data
  stream.
- Leave the 120-byte TCP framing, cloud forwarding, and backwash logic unchanged.

## 1.0.7

- Add extended ASIN AQUA Home alarm handling, including the confirmed
  `data[12] & 0x04` rapid pH-change alarm.
- Add a combined disturbance status sensor that lists active alarms without
  repeating the `Störung:` prefix in the value.
- Add binary sensors for `Status: 24h NONSTOP` and `Status: Timer`, decoded from
  the observed filtration mode byte.
- Add an option to display the buffer-tank alarm entities and combined status as
  water-level alarms instead.
- Replace the separate time-correction recommendation sensor with a configurable
  threshold that drives `Störung: Zeitkorrektur`.

## 1.0.6

- Store and display dosing pump flow rates in `ml/min` instead of `l/h`, with
  automatic migration for existing config entries and stored suggested flow rates.
- Add per-channel daily consumption sensors in `ml`, persisted across restarts and
  reset at the local Home Assistant midnight.
- Keep total consumed volume and remaining volume in liters without requiring
  recalibration.

## 1.0.5

- Treat firmware-v7 port 47524 binary traffic as 120-byte wire frames while
  keeping the current decoded field mapping limited to bytes 0..115.
- Retain partial synchronized frames across TCP reads and reject shifted or
  malformed frames before updating entities or persistent relay trackers.
- Preserve bytes 116..119 for diagnostics as an undecoded wire-frame tail.
