import asyncio
from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import types

import pytest

BASE = Path("custom_components/aseko_asin_aqua_home")
PACKAGE = "aseko_cloud_forwarding_test"
PRODUCTION_SHIFTED_CAPTURE = bytes.fromhex(
    "02a4069132d702011a06120f191e000002c6001a001a00299a017200fb6eaa0c1d81"
    "00000000004b023f069132d702031a06120f191e4703001c090012001600171e02ba01"
    "02050c0006012802580384b271069132d702021a06120f191e0026003c003c003c0001"
    "6c6d6e6f012c2002580f0f0f"
)


class FakeDataUpdateCoordinator:
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, hass, logger, *, name):
        self.hass = hass
        self.logger = logger
        self.name = name
        self.data = None
        self.update_listener_calls = 0

    def async_set_updated_data(self, data):
        self.data = data

    def async_update_listeners(self):
        self.update_listener_calls += 1


class FakeStore:
    def __init__(self, *args):
        self.saved = None

    async def async_load(self):
        return None

    async def async_save(self, data):
        self.saved = data

    def async_delay_save(self, get_data, delay):
        self.saved = get_data()


def install_homeassistant_stubs(monkeypatch):
    homeassistant = types.ModuleType("homeassistant")
    config_entries = types.ModuleType("homeassistant.config_entries")
    core = types.ModuleType("homeassistant.core")
    ha_const = types.ModuleType("homeassistant.const")
    ha_const.EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"
    helpers = types.ModuleType("homeassistant.helpers")
    event = types.ModuleType("homeassistant.helpers.event")
    update_coordinator = types.ModuleType("homeassistant.helpers.update_coordinator")
    storage = types.ModuleType("homeassistant.helpers.storage")
    util = types.ModuleType("homeassistant.util")
    dt = types.ModuleType("homeassistant.util.dt")
    dt.as_local = lambda value: value.astimezone(timezone.utc)
    entity_registry = types.ModuleType("homeassistant.helpers.entity_registry")

    def callback(func):
        return func

    def async_track_time_interval(*args, **kwargs):
        def cancel():
            return None

        return cancel

    class ConfigEntry:
        pass

    core.HomeAssistant = object
    core.callback = callback
    config_entries.ConfigEntry = ConfigEntry
    event.async_track_time_interval = async_track_time_interval
    event.async_track_time_change = async_track_time_interval
    update_coordinator.DataUpdateCoordinator = FakeDataUpdateCoordinator
    storage.Store = FakeStore

    class Registry:
        def async_get(self, entity_id):
            return None

        def async_update_entity(self, entity_id, **kwargs):
            return None

    entity_registry.async_get = lambda hass: Registry()
    helpers.entity_registry = entity_registry

    for name, module in {
        "homeassistant": homeassistant,
        "homeassistant.const": ha_const,
        "homeassistant.util": util,
        "homeassistant.util.dt": dt,
        "homeassistant.config_entries": config_entries,
        "homeassistant.core": core,
        "homeassistant.helpers": helpers,
        "homeassistant.helpers.event": event,
        "homeassistant.helpers.update_coordinator": update_coordinator,
        "homeassistant.helpers.storage": storage,
        "homeassistant.helpers.entity_registry": entity_registry,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)


@pytest.fixture
def modules(monkeypatch):
    install_homeassistant_stubs(monkeypatch)
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(BASE)]
    monkeypatch.setitem(sys.modules, PACKAGE, package)

    loaded = {}
    for module_name in (
        "const",
        "dosing_tracker",
        "backwash_tracker",
        "protocol",
        "coordinator",
    ):
        spec = importlib.util.spec_from_file_location(
            f"{PACKAGE}.{module_name}", BASE / f"{module_name}.py"
        )
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, module)
        spec.loader.exec_module(module)
        loaded[module_name] = module

    spec = importlib.util.spec_from_file_location(
        PACKAGE,
        BASE / "__init__.py",
        submodule_search_locations=[str(BASE)],
    )
    init_module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, PACKAGE, init_module)
    spec.loader.exec_module(init_module)
    loaded["init"] = init_module
    return loaded


class FakeWriter:
    def __init__(self):
        self.closed = False
        self.wait_closed_called = False
        self.writes = []
        self.drain_calls = 0

    def write(self, chunk):
        self.writes.append(chunk)

    async def drain(self):
        self.drain_calls += 1

    def close(self):
        self.closed = True

    async def wait_closed(self):
        self.wait_closed_called = True

    def get_extra_info(self, name):
        return ("127.0.0.1", 12345) if name == "peername" else None


class FailingDrainWriter(FakeWriter):
    async def drain(self):
        raise ConnectionError("cloud unavailable")


class EmptyReader:
    async def read(self, size):
        return b""


class NeverReader:
    async def read(self, size):
        await asyncio.sleep(60)
        return b""


def coordinator(modules, *, forward_enabled=False):
    return modules["coordinator"].AsekoCoordinator(
        types.SimpleNamespace(),
        "entry-1",
        {
            "listen_host": "0.0.0.0",
            "listen_port": 47524,
            "forward_enabled": forward_enabled,
            "forward_host": "pool.aseko.com",
            "forward_port": 47524,
            "protocol_debug": False,
            "capture_enabled": False,
            "max_chlorine": 20.0,
            "water_level_offset": 33,
            "water_level_error_labels": False,
            "time_correction_threshold_minutes": 5,
            "chlorine_container_size": 20.0,
            "chlorine_flow_rate": 0.0,
            "ph_minus_container_size": 20.0,
            "ph_minus_flow_rate": 0.0,
            "flocculation_container_size": 6.0,
            "flocculation_flow_rate": 0.0,
            "algicide_container_size": 6.0,
            "algicide_flow_rate": 0.0,
        },
    )


async def open_connection_factory(opened):
    opened.append(True)
    return NeverReader(), FakeWriter()


def add_session(coord, module):
    writer = FakeWriter()
    session = module.GatewaySession(gateway_writer=writer)
    coord._sessions[writer] = session
    return session, writer


def test_cloud_forwarding_enabled_without_integration_reload(modules):
    init = modules["init"]
    entry = types.SimpleNamespace(
        data={}, options={"forward_enabled": True}, entry_id="entry-1"
    )
    coord = coordinator(modules, forward_enabled=False)
    reloads = []

    class ConfigEntries:
        async def async_reload(self, entry_id):
            reloads.append(entry_id)

    hass = types.SimpleNamespace(
        data={init.DOMAIN: {entry.entry_id: coord}}, config_entries=ConfigEntries()
    )
    asyncio.run(init._reload(hass, entry))
    assert reloads == []
    assert coord.options["forward_enabled"] is True


def test_cloud_forwarding_disabled_without_integration_reload(modules):
    init = modules["init"]
    entry = types.SimpleNamespace(
        data={}, options={"forward_enabled": False}, entry_id="entry-1"
    )
    coord = coordinator(modules, forward_enabled=True)
    reloads = []

    class ConfigEntries:
        async def async_reload(self, entry_id):
            reloads.append(entry_id)

    hass = types.SimpleNamespace(
        data={init.DOMAIN: {entry.entry_id: coord}}, config_entries=ConfigEntries()
    )
    asyncio.run(init._reload(hass, entry))
    assert reloads == []
    assert coord.options["forward_enabled"] is False


def test_no_double_reload_occurs_when_only_forwarding_changes(modules):
    init = modules["init"]
    entry = types.SimpleNamespace(
        data={}, options={"forward_enabled": False}, entry_id="entry-1"
    )
    coord = coordinator(modules, forward_enabled=True)
    reloads = []

    class ConfigEntries:
        async def async_reload(self, entry_id):
            reloads.append(entry_id)

    hass = types.SimpleNamespace(
        data={init.DOMAIN: {entry.entry_id: coord}}, config_entries=ConfigEntries()
    )
    asyncio.run(init._reload(hass, entry))
    asyncio.run(init._reload(hass, entry))
    assert reloads == []


def test_listener_reloads_when_non_live_option_changes(modules):
    init = modules["init"]
    entry = types.SimpleNamespace(
        data={}, options={"listen_port": 12345}, entry_id="entry-1"
    )
    coord = coordinator(modules, forward_enabled=True)
    reloads = []

    class ConfigEntries:
        async def async_reload(self, entry_id):
            reloads.append(entry_id)

    hass = types.SimpleNamespace(
        data={init.DOMAIN: {entry.entry_id: coord}}, config_entries=ConfigEntries()
    )
    asyncio.run(init._reload(hass, entry))
    assert reloads == ["entry-1"]


def test_local_gateway_writer_remains_open_when_forwarding_is_enabled(
    modules, monkeypatch
):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=False)
    session, gateway_writer = add_session(coord, module)
    opened = []
    monkeypatch.setattr(
        module.asyncio, "open_connection", lambda *args: open_connection_factory(opened)
    )
    asyncio.run(coord.async_set_forwarding_enabled(True))
    assert opened == [True]
    assert session.cloud_writer is not None
    assert gateway_writer.closed is False


def test_local_gateway_writer_remains_open_when_forwarding_is_disabled(modules):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=True)
    session, gateway_writer = add_session(coord, module)

    async def run():
        session.cloud_writer = FakeWriter()
        session.cloud_discard_task = asyncio.create_task(asyncio.sleep(60))
        await coord.async_set_forwarding_enabled(False)

    asyncio.run(run())
    assert session.cloud_writer is None
    assert gateway_writer.closed is False


def test_existing_local_sensors_and_last_valid_frame_remain_available_after_toggling(
    modules,
):
    coord = coordinator(modules, forward_enabled=False)
    data = types.SimpleNamespace(relays={})
    coord.async_set_updated_data(data)
    coord.last_valid_frame = datetime.now(timezone.utc)
    asyncio.run(coord.async_set_forwarding_enabled(True))
    asyncio.run(coord.async_set_forwarding_enabled(False))
    assert coord.data is data
    assert coord.last_valid_frame is not None
    assert coord.data_available is True


def test_dosing_tracker_state_is_preserved_after_toggling(modules):
    coord = coordinator(modules, forward_enabled=False)
    coord.dosing_tracker.states["chlorine"].accumulated_runtime_seconds = 123
    asyncio.run(coord.async_set_forwarding_enabled(True))
    asyncio.run(coord.async_set_forwarding_enabled(False))
    assert coord.dosing_tracker.states["chlorine"].accumulated_runtime_seconds == 123


def test_all_unrelated_config_entry_options_remain_unchanged(modules):
    init = modules["init"]
    entry = types.SimpleNamespace(
        data={},
        options={
            "water_level_offset": 12,
            "max_chlorine": 10.5,
            "forward_enabled": False,
        },
        entry_id="entry-1",
    )
    coord = coordinator(modules, forward_enabled=True)
    coord.options["water_level_offset"] = 12
    coord.options["max_chlorine"] = 10.5

    class ConfigEntries:
        async def async_reload(self, entry_id):
            raise AssertionError("reload should not be called")

    hass = types.SimpleNamespace(
        data={init.DOMAIN: {entry.entry_id: coord}}, config_entries=ConfigEntries()
    )
    asyncio.run(init._reload(hass, entry))
    assert entry.options == {
        "water_level_offset": 12,
        "max_chlorine": 10.5,
        "forward_enabled": False,
    }


def test_protocol_options_update_active_parser_without_reload(modules):
    init = modules["init"]
    protocol = modules["protocol"]
    entry = types.SimpleNamespace(
        data={"forward_enabled": False},
        options={
            "max_chlorine": 8.0,
            "water_level_offset": 12,
            "water_level_error_labels": True,
            "time_correction_threshold_minutes": 3,
        },
        entry_id="entry-1",
    )
    coord = coordinator(modules, forward_enabled=False)
    session, _ = add_session(coord, modules["coordinator"])
    session.parser = protocol.FrameBuffer(
        max_chlorine=20.0,
        water_level_offset=33,
        water_level_error_labels=False,
        time_correction_threshold_minutes=5,
    )

    class ConfigEntries:
        async def async_reload(self, entry_id):
            raise AssertionError("reload should not be called")

    hass = types.SimpleNamespace(
        data={init.DOMAIN: {entry.entry_id: coord}}, config_entries=ConfigEntries()
    )
    asyncio.run(init._reload(hass, entry))

    decoder = session.parser._decoder
    assert decoder._max_chlorine == 8.0
    assert decoder._water_level_offset == 12
    assert decoder._water_level_error_labels is True
    assert decoder._time_correction_threshold_seconds == 180
    assert coord.update_listener_calls == 1


def test_listener_port_change_still_triggers_full_reload(modules):
    init = modules["init"]
    entry = types.SimpleNamespace(
        data={}, options={"listen_port": 47525}, entry_id="entry-1"
    )
    coord = coordinator(modules, forward_enabled=False)
    reloads = []

    class ConfigEntries:
        async def async_reload(self, entry_id):
            reloads.append(entry_id)

    hass = types.SimpleNamespace(
        data={init.DOMAIN: {entry.entry_id: coord}}, config_entries=ConfigEntries()
    )
    asyncio.run(init._reload(hass, entry))

    assert reloads == ["entry-1"]

def test_cloud_connection_failure_does_not_interrupt_local_sensor_updates(
    modules, monkeypatch
):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=False)
    _, gateway_writer = add_session(coord, module)
    coord.async_set_updated_data(types.SimpleNamespace(relays={}))
    coord.last_valid_frame = datetime.now(timezone.utc)

    async def fail_open(*args):
        raise OSError("refused")

    monkeypatch.setattr(module.asyncio, "open_connection", fail_open)
    asyncio.run(coord.async_set_forwarding_enabled(True))
    assert gateway_writer.closed is False
    assert coord.data_available is True


def test_new_gateway_session_opens_cloud_forwarding_when_enabled(modules, monkeypatch):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=True)
    opened = []
    monkeypatch.setattr(
        module.asyncio, "open_connection", lambda *args: open_connection_factory(opened)
    )
    asyncio.run(coord._handle_client(EmptyReader(), FakeWriter()))
    assert opened == [True]


def test_new_gateway_session_does_not_open_cloud_forwarding_when_disabled(
    modules, monkeypatch
):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=False)
    opened = []
    monkeypatch.setattr(
        module.asyncio, "open_connection", lambda *args: open_connection_factory(opened)
    )
    asyncio.run(coord._handle_client(EmptyReader(), FakeWriter()))
    assert opened == []


def test_cloud_writer_closes_cleanly_when_forwarding_is_disabled(modules):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=True)
    session, _ = add_session(coord, module)
    cloud_writer = FakeWriter()
    session.cloud_writer = cloud_writer
    asyncio.run(coord.async_set_forwarding_enabled(False))
    assert cloud_writer.closed is True
    assert cloud_writer.wait_closed_called is True
    assert session.cloud_writer is None


def test_cloud_response_discard_task_is_cancelled_cleanly(modules):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=True)
    session, _ = add_session(coord, module)

    async def sleep_forever():
        await asyncio.sleep(60)

    async def run():
        session.cloud_discard_task = asyncio.create_task(sleep_forever())
        await coord.async_set_forwarding_enabled(False)
        assert session.cloud_discard_task is None

    asyncio.run(run())


def test_cloud_write_failure_keeps_local_gateway_open(modules):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=True)
    session, gateway_writer = add_session(coord, module)
    cloud_writer = FailingDrainWriter()
    session.cloud_writer = cloud_writer
    asyncio.run(coord._forward_chunk_to_cloud(session, b"abc"))
    assert cloud_writer.closed is True
    assert gateway_writer.closed is False
    assert session.cloud_writer is None


class HangingCloseWriter(FakeWriter):
    async def wait_closed(self):
        self.wait_closed_called = True
        await asyncio.sleep(60)


class FakeServer:
    def __init__(self):
        self.closed = False
        self.wait_closed_called = False

    def close(self):
        self.closed = True

    async def wait_closed(self):
        self.wait_closed_called = True


class FakeConfigEntriesForUnload:
    def __init__(self):
        self.unloaded_entries = []

    async def async_unload_platforms(self, entry, platforms):
        self.unloaded_entries.append((entry.entry_id, tuple(platforms)))
        return True


def unload_hass(init, coord, entry_id="entry-1"):
    return types.SimpleNamespace(
        data={init.DOMAIN: {entry_id: coord}},
        config_entries=FakeConfigEntriesForUnload(),
    )


def test_config_entry_unload_completes_when_no_clients_are_connected(modules):
    init = modules["init"]
    coord = coordinator(modules)
    server = FakeServer()
    coord.server = server
    entry = types.SimpleNamespace(entry_id="entry-1")
    hass = unload_hass(init, coord)

    assert asyncio.run(init.async_unload_entry(hass, entry)) is True
    assert server.closed is True
    assert server.wait_closed_called is True
    assert hass.data[init.DOMAIN] == {}


def test_midnight_updates_and_saves_daily_consumption_without_packets(modules):
    coord = coordinator(modules)
    state = coord.dosing_tracker.states["chlorine"]
    state.accumulated_runtime_seconds = 1234
    state.daily_runtime_seconds = 234
    state.daily_runtime_date = "2026-09-01"
    asyncio.run(coord._async_day_changed(datetime(2026, 9, 2, tzinfo=timezone.utc)))
    assert state.daily_runtime_seconds == 0
    assert state.accumulated_runtime_seconds == 1234
    assert coord.dosing_tracker._store.saved["channels"]["chlorine"]["daily_runtime_seconds"] == 0
    assert coord.update_listener_calls == 1


def test_start_registers_local_midnight_and_stop_cancels_it(modules, monkeypatch):
    module = modules["coordinator"]
    from unittest.mock import AsyncMock, Mock
    server = FakeServer()
    monkeypatch.setattr(module.asyncio, "start_server", AsyncMock(return_value=server))
    cancel = Mock()
    register = Mock(return_value=cancel)
    monkeypatch.setattr(module, "async_track_time_change", register)
    coord = coordinator(modules)

    async def run():
        await coord.async_start()
        register.assert_called_once_with(coord.hass, coord._async_day_changed, hour=0, minute=0, second=0)
        await coord.async_stop()
        cancel.assert_called_once()
    asyncio.run(run())


def test_future_dosing_storage_prevents_listener_start_and_overwrite(modules, monkeypatch):
    from unittest.mock import AsyncMock
    module = modules["coordinator"]
    server = AsyncMock()
    monkeypatch.setattr(module.asyncio, "start_server", server)
    coord = coordinator(modules)
    coord.dosing_tracker._store.async_load = AsyncMock(return_value={"version": 99})
    coord.dosing_tracker._store.async_save = AsyncMock()
    with pytest.raises(ValueError, match="preserving"):
        asyncio.run(coord.async_start())
    asyncio.run(coord.async_stop())
    server.assert_not_called()
    coord.dosing_tracker._store.async_save.assert_not_called()


def test_upgrade_and_restart_preserve_all_four_existing_container_states(modules, monkeypatch):
    from copy import deepcopy
    from unittest.mock import AsyncMock
    module = modules["coordinator"]
    coord = coordinator(modules)
    now = datetime.now(timezone.utc)
    payload = {"version": 2, "channels": {}}
    for index, channel in enumerate(modules["dosing_tracker"].DOSING_CHANNELS):
        payload["channels"][channel.key] = {
            "accumulated_runtime_seconds": 1234.5 + index,
            "last_relay_state": False,
            "last_observed_timestamp": now.isoformat(),
            "last_container_replacement_timestamp": "2026-08-01T10:00:00+00:00",
            "last_calculated_flow_rate": 25.5 + index,
            "daily_runtime_seconds": 123 + index,
            "daily_runtime_date": now.date().isoformat(),
        }
    backwash = {"version": 1, "state": {
        "last_backwash_timestamp": "2026-09-01T12:00:00+00:00",
        "active_since_timestamp": None,
        "last_relay_state": False,
        "last_observed_timestamp": now.isoformat(),
        "event_recorded_for_current_cycle": False,
    }}
    coord.dosing_tracker._store.async_load = AsyncMock(return_value=deepcopy(payload))
    coord.backwash_tracker._store.async_load = AsyncMock(return_value=deepcopy(backwash))
    monkeypatch.setattr(module.asyncio, "start_server", AsyncMock(return_value=FakeServer()))

    async def run():
        await coord.async_start()
        assert coord.dosing_tracker.as_dict() == payload
        assert coord.backwash_tracker.as_dict() == backwash
        assert all(not days for days in coord.forecast.days.values())
        await coord.async_stop()
        assert coord.dosing_tracker._store.saved == payload
        # Backwash requires no rewrite when unchanged.
        assert coord.backwash_tracker.as_dict() == backwash
        reloaded = modules["dosing_tracker"].DosingTracker(None, "entry-1")
        reloaded._store.async_load = AsyncMock(return_value=deepcopy(coord.dosing_tracker._store.saved))
        await reloaded.async_load()
        assert reloaded.as_dict() == payload
    asyncio.run(run())


def test_config_entry_unload_completes_with_active_gateway_session(
    modules, monkeypatch
):
    init = modules["init"]
    module = modules["coordinator"]
    monkeypatch.setattr(module, "_CLOSE_TIMEOUT", 0.01)
    coord = coordinator(modules)
    entry = types.SimpleNamespace(entry_id="entry-1")
    hass = unload_hass(init, coord)
    gateway_writer = FakeWriter()

    async def run():
        task = asyncio.create_task(coord._handle_client(NeverReader(), gateway_writer))
        await asyncio.sleep(0)
        assert coord._sessions
        unloaded = await init.async_unload_entry(hass, entry)
        assert unloaded is True
        assert task.done()

    asyncio.run(run())
    assert gateway_writer.closed is True
    assert gateway_writer.wait_closed_called is True
    assert coord._sessions == {}
    assert coord.clients == 0


def test_config_entry_unload_completes_with_active_cloud_writer(modules):
    init = modules["init"]
    module = modules["coordinator"]
    coord = coordinator(modules)
    session, _ = add_session(coord, module)
    cloud_writer = FakeWriter()
    session.cloud_writer = cloud_writer
    entry = types.SimpleNamespace(entry_id="entry-1")
    hass = unload_hass(init, coord)

    assert asyncio.run(init.async_unload_entry(hass, entry)) is True
    assert cloud_writer.closed is True
    assert cloud_writer.wait_closed_called is True
    assert session.cloud_writer is None


def test_config_entry_unload_completes_when_cloud_writer_wait_closed_hangs(
    modules, monkeypatch
):
    init = modules["init"]
    module = modules["coordinator"]
    monkeypatch.setattr(module, "_CLOSE_TIMEOUT", 0.01)
    coord = coordinator(modules)
    session, _ = add_session(coord, module)
    cloud_writer = HangingCloseWriter()
    session.cloud_writer = cloud_writer
    entry = types.SimpleNamespace(entry_id="entry-1")
    hass = unload_hass(init, coord)

    assert asyncio.run(init.async_unload_entry(hass, entry)) is True
    assert cloud_writer.closed is True
    assert cloud_writer.wait_closed_called is True
    assert coord._sessions == {}


def test_config_entry_unload_completes_when_gateway_writer_wait_closed_hangs(
    modules, monkeypatch
):
    init = modules["init"]
    module = modules["coordinator"]
    monkeypatch.setattr(module, "_CLOSE_TIMEOUT", 0.01)
    coord = coordinator(modules)
    session, gateway_writer = add_session(coord, module)
    hanging_gateway_writer = HangingCloseWriter()
    session.gateway_writer = hanging_gateway_writer
    coord._sessions = {hanging_gateway_writer: session}
    entry = types.SimpleNamespace(entry_id="entry-1")
    hass = unload_hass(init, coord)

    assert asyncio.run(init.async_unload_entry(hass, entry)) is True
    assert hanging_gateway_writer.closed is True
    assert hanging_gateway_writer.wait_closed_called is True
    assert coord._sessions == {}


def test_active_sessions_are_cleared_after_unload(modules):
    init = modules["init"]
    module = modules["coordinator"]
    coord = coordinator(modules)
    add_session(coord, module)
    add_session(coord, module)
    entry = types.SimpleNamespace(entry_id="entry-1")
    hass = unload_hass(init, coord)

    assert asyncio.run(init.async_unload_entry(hass, entry)) is True
    assert coord._sessions == {}
    assert coord.clients == 0


def test_persistent_dosing_state_is_saved_before_unload_completes(modules):
    init = modules["init"]
    coord = coordinator(modules)
    coord.dosing_tracker.states["chlorine"].accumulated_runtime_seconds = 321
    entry = types.SimpleNamespace(entry_id="entry-1")
    hass = unload_hass(init, coord)

    assert asyncio.run(init.async_unload_entry(hass, entry)) is True
    assert (
        coord.dosing_tracker._store.saved["channels"]["chlorine"][
            "accumulated_runtime_seconds"
        ]
        == 321
    )


def test_persistent_backwash_state_is_saved_before_unload_completes(modules):
    init = modules["init"]
    coord = coordinator(modules)
    coord.backwash_tracker.state.last_backwash_timestamp = "2026-06-03T10:00:00+00:00"
    coord.backwash_tracker._dirty = True
    entry = types.SimpleNamespace(entry_id="entry-1")
    hass = unload_hass(init, coord)

    assert asyncio.run(init.async_unload_entry(hass, entry)) is True
    assert (
        coord.backwash_tracker._store.saved["state"]["last_backwash_timestamp"]
        == "2026-06-03T10:00:00+00:00"
    )


def test_forward_host_change_reconfigures_without_integration_reload(modules, monkeypatch):
    init = modules["init"]
    module = modules["coordinator"]
    entry = types.SimpleNamespace(
        data={}, options={"forward_host": "new.cloud.example"}, entry_id="entry-1"
    )
    coord = coordinator(modules, forward_enabled=True)
    add_session(coord, module)
    reloads = []
    opened = []

    class ConfigEntries:
        async def async_reload(self, entry_id):
            reloads.append(entry_id)

    async def open_connection(host, port):
        opened.append((host, port))
        return NeverReader(), FakeWriter()

    monkeypatch.setattr(module.asyncio, "open_connection", open_connection)
    hass = types.SimpleNamespace(
        data={init.DOMAIN: {entry.entry_id: coord}}, config_entries=ConfigEntries()
    )

    asyncio.run(init._reload(hass, entry))

    assert reloads == []
    assert opened == [("new.cloud.example", 47524)]
    assert coord.options["forward_host"] == "new.cloud.example"


def test_forward_port_change_reconfigures_without_integration_reload(modules, monkeypatch):
    init = modules["init"]
    module = modules["coordinator"]
    entry = types.SimpleNamespace(
        data={}, options={"forward_port": 12345}, entry_id="entry-1"
    )
    coord = coordinator(modules, forward_enabled=True)
    add_session(coord, module)
    reloads = []
    opened = []

    class ConfigEntries:
        async def async_reload(self, entry_id):
            reloads.append(entry_id)

    async def open_connection(host, port):
        opened.append((host, port))
        return NeverReader(), FakeWriter()

    monkeypatch.setattr(module.asyncio, "open_connection", open_connection)
    hass = types.SimpleNamespace(
        data={init.DOMAIN: {entry.entry_id: coord}}, config_entries=ConfigEntries()
    )

    asyncio.run(init._reload(hass, entry))

    assert reloads == []
    assert opened == [("pool.aseko.com", 12345)]
    assert coord.options["forward_port"] == 12345


def test_cloud_writer_is_closed_before_reconnect(modules, monkeypatch):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=True)
    session, gateway_writer = add_session(coord, module)
    old_writer = FakeWriter()
    session.cloud_writer = old_writer
    events = []

    async def open_connection(host, port):
        events.append(("open", host, port, old_writer.closed))
        return NeverReader(), FakeWriter()

    monkeypatch.setattr(module.asyncio, "open_connection", open_connection)

    asyncio.run(
        coord.async_reconfigure_cloud_forwarding(
            enabled=True, host="new.cloud.example", port=12345
        )
    )

    assert old_writer.closed is True
    assert events == [("open", "new.cloud.example", 12345, True)]
    assert session.cloud_writer is not old_writer
    assert gateway_writer.closed is False


def test_new_cloud_host_and_port_are_used_after_reconfiguration(modules, monkeypatch):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=True)
    session, _ = add_session(coord, module)
    opened = []

    async def open_connection(host, port):
        opened.append((host, port))
        return NeverReader(), FakeWriter()

    monkeypatch.setattr(module.asyncio, "open_connection", open_connection)

    asyncio.run(
        coord.async_reconfigure_cloud_forwarding(
            enabled=True, host="replacement.cloud.example", port=54321
        )
    )

    assert opened == [("replacement.cloud.example", 54321)]
    assert session.cloud_writer is not None


def test_unreachable_cloud_host_times_out_cleanly(modules, monkeypatch, caplog):
    module = modules["coordinator"]
    monkeypatch.setattr(module, "_CLOUD_CONNECT_TIMEOUT", 0.01)
    coord = coordinator(modules, forward_enabled=False)
    session, gateway_writer = add_session(coord, module)

    async def open_connection(host, port):
        await asyncio.sleep(60)

    monkeypatch.setattr(module.asyncio, "open_connection", open_connection)

    asyncio.run(
        coord.async_reconfigure_cloud_forwarding(
            enabled=True, host="192.0.2.1", port=47524
        )
    )

    assert gateway_writer.closed is False
    assert session.cloud_writer is None
    assert "failed or timed out" in caplog.text


def test_dns_failure_does_not_break_local_gateway_session(modules, monkeypatch):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=False)
    session, gateway_writer = add_session(coord, module)

    async def open_connection(host, port):
        raise OSError("Name or service not known")

    monkeypatch.setattr(module.asyncio, "open_connection", open_connection)

    asyncio.run(
        coord.async_reconfigure_cloud_forwarding(
            enabled=True, host="missing.example.invalid", port=47524
        )
    )

    assert gateway_writer.closed is False
    assert session.gateway_writer is gateway_writer
    assert session.cloud_writer is None


def frame(module, **values):
    data = bytearray(module.FRAME_LENGTH)
    now = datetime.now()
    data[0:4] = b"\x06\x91\x32\xd7"
    data[4:6] = bytes([2, 1])
    data[40:46] = b"\x06\x91\x32\xd7\x02\x03"
    data[80:86] = b"\x06\x91\x32\xd7\x02\x02"
    data[6:12] = bytes(
        [now.year - 2000, now.month, now.day, now.hour, now.minute, now.second]
    )
    data[14:18] = bytes([0, 0x2D, 0, 0x7B])
    data[23:27] = bytes([0, 200, 0, 250])
    for index, value in values.items():
        data[int(index)] = value
    return bytes(data)


def wire_frame(module, **values):
    return frame(module, **values) + b"\xa5\xc3\x5a\x7e"


class ChunkReader:
    def __init__(self, *chunks):
        self.chunks = list(chunks)

    async def read(self, size):
        if self.chunks:
            return self.chunks.pop(0)
        return b""


def test_time_alarm_survives_reconnect_and_restart_and_uses_live_setting(modules, monkeypatch):
    from unittest.mock import AsyncMock

    protocol = modules["protocol"]
    wall_time = datetime(2026, 8, 16, 12, 0)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return wall_time

    monkeypatch.setattr(protocol, "datetime", FrozenDateTime)
    monkeypatch.setattr(asyncio, "start_server", AsyncMock(return_value=FakeServer()))

    async def read_drift(coord, seconds):
        clock = wall_time - timedelta(seconds=seconds)
        payload = wire_frame(protocol, **{"6": 26, "7": 8, "8": 16, "9": clock.hour,
                                         "10": clock.minute, "11": clock.second})
        await coord._handle_client(ChunkReader(payload), FakeWriter())
        return coord.data.errors["time_correction"]

    async def run():
        coord = coordinator(modules)
        await coord.async_start()
        assert await read_drift(coord, 300)
        assert coord._clock_store.saved == {"active": True}
        assert await read_drift(coord, 299)
        await coord.async_stop()

        restarted = coordinator(modules)
        restarted._clock_store.async_load = AsyncMock(return_value=coord._clock_store.saved)
        await restarted.async_start()
        assert await read_drift(restarted, 270)
        session, _ = add_session(restarted, modules["coordinator"])
        session.parser = restarted._new_parser()
        entry = types.SimpleNamespace(data=restarted.options.copy(),
                                      options={"time_correction_threshold_minutes": 8},
                                      entry_id="entry-1")
        hass = types.SimpleNamespace(data={modules["init"].DOMAIN: {"entry-1": restarted}})
        await modules["init"]._reload(hass, entry)
        assert not await read_drift(restarted, 420)
        assert restarted._clock_store.saved == {"active": False}
        assert not await read_drift(restarted, 479)
        assert await read_drift(restarted, 480)
        assert await read_drift(restarted, 421)
        assert not await read_drift(restarted, 420)
        await restarted.async_stop()

    asyncio.run(run())


def test_local_decoded_sensor_updates_continue_when_cloud_connection_fails(
    modules, monkeypatch
):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=True)
    gateway_writer = FakeWriter()

    async def open_connection(host, port):
        raise OSError("cloud unavailable")

    monkeypatch.setattr(module.asyncio, "open_connection", open_connection)

    asyncio.run(
        coord._handle_client(
            ChunkReader(wire_frame(modules["protocol"])), gateway_writer
        )
    )

    assert coord.data is not None
    assert coord.data.sensors["ph"] == 0.45
    assert coord.last_valid_frame is not None


def test_shifted_partial_capture_does_not_update_local_state(modules):
    module = modules["coordinator"]
    coord = coordinator(modules)

    asyncio.run(coord._handle_client(ChunkReader(PRODUCTION_SHIFTED_CAPTURE), FakeWriter()))

    assert coord.data is None
    assert coord.last_valid_frame is None
    assert all(
        state.accumulated_runtime_seconds == 0
        and state.last_observed_timestamp is None
        for state in coord.dosing_tracker.states.values()
    )
    assert coord.backwash_tracker.state.last_observed_timestamp is None


def test_invalid_structural_relay_bytes_do_not_increment_dosing_runtime(modules):
    module = modules["coordinator"]
    coord = coordinator(modules)
    state = coord.dosing_tracker.states["chlorine"]
    state.last_relay_state = True
    state.last_observed_timestamp = (
        datetime.now(timezone.utc) - timedelta(seconds=10)
    ).isoformat()
    invalid = bytearray(wire_frame(modules["protocol"], **{"29": 0x40}))
    invalid[45] = 4

    asyncio.run(coord._handle_client(ChunkReader(bytes(invalid)), FakeWriter()))

    assert state.accumulated_runtime_seconds == 0
    assert coord.data is None
    assert coord.last_valid_frame is None


def test_cloud_forwarding_keeps_original_raw_chunks_for_shifted_input(
    modules, monkeypatch
):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=True)
    cloud_writer = FakeWriter()
    chunks = (PRODUCTION_SHIFTED_CAPTURE[:17], PRODUCTION_SHIFTED_CAPTURE[17:])

    async def open_connection(host, port):
        return NeverReader(), cloud_writer

    monkeypatch.setattr(module.asyncio, "open_connection", open_connection)

    asyncio.run(coord._handle_client(ChunkReader(*chunks), FakeWriter()))

    assert cloud_writer.writes == list(chunks)
    assert coord.data is None


def test_options_update_completes_after_cloud_timeout(modules, monkeypatch):
    module = modules["coordinator"]
    monkeypatch.setattr(module, "_CLOUD_CONNECT_TIMEOUT", 0.01)
    coord = coordinator(modules, forward_enabled=False)
    add_session(coord, module)

    async def open_connection(host, port):
        await asyncio.sleep(60)

    monkeypatch.setattr(module.asyncio, "open_connection", open_connection)

    asyncio.run(
        coord.async_reconfigure_cloud_forwarding(
            enabled=True, host="timeout.example", port=23456
        )
    )

    assert coord.options["forward_enabled"] is True
    assert coord.options["forward_host"] == "timeout.example"
    assert coord.options["forward_port"] == 23456


def test_repeated_reconfiguration_leaves_single_cloud_discard_task(
    modules, monkeypatch
):
    module = modules["coordinator"]
    coord = coordinator(modules, forward_enabled=True)
    session, gateway_writer = add_session(coord, module)
    writers = []

    async def open_connection(host, port):
        writer = FakeWriter()
        writers.append(writer)
        return NeverReader(), writer

    monkeypatch.setattr(module.asyncio, "open_connection", open_connection)

    async def run():
        await coord.async_reconfigure_cloud_forwarding(
            enabled=True, host="first.example", port=10001
        )
        first_task = session.cloud_discard_task
        await coord.async_reconfigure_cloud_forwarding(
            enabled=True, host="second.example", port=10002
        )
        second_task = session.cloud_discard_task
        await coord.async_reconfigure_cloud_forwarding(
            enabled=True, host="third.example", port=10003
        )
        third_task = session.cloud_discard_task
        assert first_task is not None and first_task.cancelled()
        assert second_task is not None and second_task.cancelled()
        assert third_task is not None and not third_task.done()
        await coord.async_reconfigure_cloud_forwarding(
            enabled=False, host="third.example", port=10003
        )
        assert third_task.cancelled()

    asyncio.run(run())

    assert len(writers) == 3
    assert all(writer.closed for writer in writers)
    assert gateway_writer.closed is False
    assert session.cloud_discard_task is None
