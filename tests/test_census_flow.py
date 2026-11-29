"""Guided census flow presentation tests."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

from custom_components.scsgate.config_flow import ScsGateConfigFlow, ScsGateOptionsFlow
from custom_components.scsgate.models import GatewayDevice


def test_options_flow_factory_does_not_assign_managed_config_entry() -> None:
    """Home Assistant owns OptionsFlow.config_entry on current releases."""
    flow = ScsGateConfigFlow.async_get_options_flow(SimpleNamespace())

    assert isinstance(flow, ScsGateOptionsFlow)


async def test_device_query_returns_one_visible_line_per_device(monkeypatch) -> None:
    client = SimpleNamespace(
        async_query_devices=AsyncMock(
            return_value=[
                GatewayDevice(bus_id="24", type=1, name="Kitchen"),
                GatewayDevice(bus_id="34", type=3, name="Dining"),
                GatewayDevice(bus_id="42", type=19, name="Blind", maxpos=160),
            ]
        )
    )
    monkeypatch.setattr(ScsGateOptionsFlow, "_client", property(lambda _flow: client))
    flow = ScsGateOptionsFlow()

    result = await flow.async_step_device_query({"query": True})

    assert result["step_id"] == "device_query_results"
    placeholders = result["description_placeholders"]
    assert placeholders["count"] == "3"
    assert placeholders["cover_count"] == "1"
    assert placeholders["devices"].splitlines() == [
        "1. 24 — type 1 (switch/light) — Kitchen",
        "2. 34 — type 3 (dimmer) — Dining",
        "3. 42 — type 19 (percentage cover U) — Blind — maxpos 160",
    ]


async def test_status_refresh_displays_gateway_health_without_identifiers(
    monkeypatch,
) -> None:
    status = SimpleNamespace(
        host="192.168.1.10",
        mac="AA:BB:CC:DD:EE:FF",
        firmware_esp="7.004",
        firmware_pic="2.1",
        rssi=0,
        mqtt_connected=False,
        device_count=0,
    )
    get_status = AsyncMock(side_effect=AssertionError("must use cached status"))
    monkeypatch.setattr(ScsGateOptionsFlow, "_status", get_status)
    flow = ScsGateOptionsFlow()
    entry = SimpleNamespace(entry_id="entry", options={})
    coordinator = SimpleNamespace(data=status, last_update_success=True)
    flow.hass = SimpleNamespace(
        data={"scsgate": {"entry": SimpleNamespace(coordinator=coordinator)}},
        config_entries=SimpleNamespace(async_get_known_entry=lambda _entry_id: entry),
    )
    flow.handler = "entry"

    result = await flow.async_step_status({"refresh": True})

    assert result["step_id"] == "status_results"
    placeholders = result["description_placeholders"]
    assert placeholders == {
        "firmware_esp": "7.004",
        "firmware_pic": "2.1",
        "rssi": "0 dBm",
        "mqtt_connected": "false",
        "device_count": "0",
        "poll_status": "true",
    }
    assert "192.168" not in str(placeholders)
    assert "AA:BB" not in str(placeholders)
    assert "done" in result["data_schema"]({"done": True})
    get_status.assert_not_awaited()


async def test_device_manager_inventory_is_read_only(monkeypatch) -> None:
    client = SimpleNamespace(
        async_query_devices=AsyncMock(),
        async_mqtt_devices=AsyncMock(),
    )
    manager = SimpleNamespace(
        inventory=[
            SimpleNamespace(
                bus_id="24",
                device_type=1,
                name="Kitchen",
                component="light",
                entity_id="light.kitchen",
                health="available",
            )
        ],
        async_sync=AsyncMock(),
    )
    monkeypatch.setattr(ScsGateOptionsFlow, "_client", property(lambda _flow: client))
    flow = ScsGateOptionsFlow()
    entry = SimpleNamespace(entry_id="entry", options={})
    flow.hass = SimpleNamespace(
        data={"scsgate": {"entry": SimpleNamespace(device_manager=manager)}},
        config_entries=SimpleNamespace(async_get_known_entry=lambda _entry_id: entry),
    )
    flow.handler = "entry"

    result = await flow.async_step_device_manager()

    assert result["step_id"] == "device_manager"
    assert "Kitchen" in result["description_placeholders"]["devices"]
    client.async_query_devices.assert_not_awaited()
    client.async_mqtt_devices.assert_not_awaited()
    manager.async_sync.assert_not_awaited()


async def test_disabled_device_manager_shows_unavailable_without_gateway_calls(
    monkeypatch,
) -> None:
    client = SimpleNamespace(
        async_query_devices=AsyncMock(),
        async_mqtt_devices=AsyncMock(),
    )
    monkeypatch.setattr(ScsGateOptionsFlow, "_client", property(lambda _flow: client))
    flow = ScsGateOptionsFlow()
    entry = SimpleNamespace(entry_id="entry", options={})
    flow.hass = SimpleNamespace(
        data={"scsgate": {"entry": SimpleNamespace(device_manager=None)}},
        config_entries=SimpleNamespace(async_get_known_entry=lambda _entry_id: entry),
    )
    flow.handler = "entry"

    result = await flow.async_step_device_manager()

    assert result["errors"] == {"base": "manager_unavailable"}
    client.async_query_devices.assert_not_awaited()
    client.async_mqtt_devices.assert_not_awaited()

    sync = await flow.async_step_device_manager({"action": "sync"})
    repair = await flow.async_step_device_manager({"action": "repair"})
    direct_repair = await flow.async_step_repair_preview()
    assert sync["errors"] == {"base": "manager_unavailable"}
    assert repair["errors"] == {"base": "manager_unavailable"}
    assert direct_repair["step_id"] == "device_manager"
    assert direct_repair["errors"] == {"base": "manager_unavailable"}
    assert "devices" in direct_repair["description_placeholders"]


async def test_device_menu_exposes_general_and_cover_discovery() -> None:
    result = await ScsGateOptionsFlow().async_step_devices()

    assert "guided_census" in result["menu_options"]
    assert "discover_devices" in result["menu_options"]
    assert "discover_covers" in result["menu_options"]


async def test_guided_census_captures_baseline_and_expected_total(
    monkeypatch,
) -> None:
    baseline = [
        GatewayDevice(bus_id="11", type=1, name="Kitchen"),
        GatewayDevice(bus_id="12", type=3, name="Dining"),
    ]
    client = SimpleNamespace(
        async_query_devices=AsyncMock(return_value=baseline),
        async_mqtt_devices=AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(ScsGateOptionsFlow, "_client", property(lambda _flow: client))
    flow = ScsGateOptionsFlow()
    flow._schedule_census_cleanup = Mock()

    intro = await flow.async_step_guided_census()
    result = await flow.async_step_guided_census(
        {"new_device_count": 4, "include_covers": True, "confirm": True}
    )

    assert intro["description_placeholders"]["known_count"] == "2"
    assert result["step_id"] == "census_start"
    assert result["description_placeholders"] == {
        "known_count": "2",
        "new_count": "4",
        "expected_count": "6",
    }
    assert flow._census_focus == "covers"
    assert flow._census_expected_new == 4
    assert client.async_query_devices.await_count == 1
    client.async_mqtt_devices.assert_awaited_once_with("prepare")


async def test_guided_review_counts_new_bus_ids_and_blocks_easy_accept() -> None:
    flow = ScsGateOptionsFlow()
    flow._census_baseline_devices = [
        GatewayDevice(bus_id="11", type=1, name="Kitchen"),
        GatewayDevice(bus_id="12", type=3, name="Dining"),
    ]
    flow._census_expected_new = 4
    flow._census_devices = [
        *flow._census_baseline_devices,
        GatewayDevice(bus_id="21", type=1, name="New light"),
        GatewayDevice(bus_id="22", type=4, name="New dimmer"),
    ]

    result = await flow.async_step_census_review()

    placeholders = result["description_placeholders"]
    assert placeholders["known_count"] == "2"
    assert placeholders["expected_new"] == "4"
    assert placeholders["new_count"] == "2"
    assert placeholders["missing_count"] == "2"
    assert "21" in placeholders["new_devices"]
    schema = result["data_schema"]
    assert schema({"action": "scan_again"})["action"] == "scan_again"
    assert schema({"action": "add_manual"})["action"] == "add_manual"
    assert schema({"action": "accept_anyway"})["action"] == "accept_anyway"


async def test_manual_add_stays_in_wizard_and_refreshes_comparison(
    monkeypatch,
) -> None:
    devices = [GatewayDevice(bus_id="21", type=1, name="New light")]
    client = SimpleNamespace(
        async_update_device=AsyncMock(),
        async_query_devices=AsyncMock(return_value=devices),
    )
    monkeypatch.setattr(ScsGateOptionsFlow, "_client", property(lambda _flow: client))
    flow = ScsGateOptionsFlow()
    flow._census_expected_new = 1

    result = await flow.async_step_census_manual_add(
        {
            "busid": "21",
            "type": 1,
            "devname": "New light",
            "maxpos": 100,
        }
    )

    assert result["step_id"] == "census_review"
    assert result["description_placeholders"]["new_count"] == "1"
    client.async_update_device.assert_awaited_once_with(
        "21", device_type=1, name="New light", max_position=100
    )
    client.async_query_devices.assert_awaited_once()


async def test_cover_discovery_prepares_real_global_census(monkeypatch) -> None:
    client = SimpleNamespace(async_mqtt_devices=AsyncMock(return_value=[]))
    monkeypatch.setattr(ScsGateOptionsFlow, "_client", property(lambda _flow: client))
    flow = ScsGateOptionsFlow()
    flow._schedule_census_cleanup = Mock()

    result = await flow.async_step_discover_covers({"confirm": True})

    assert result["step_id"] == "census_start"
    assert flow._census_focus == "covers"
    assert flow._census_active is True
    client.async_mqtt_devices.assert_awaited_once_with("prepare")


async def test_accepting_census_stops_before_resending_discovery(
    monkeypatch,
) -> None:
    client = SimpleNamespace(async_mqtt_devices=AsyncMock(return_value=[]))
    monkeypatch.setattr(ScsGateOptionsFlow, "_client", property(lambda _flow: client))
    flow = ScsGateOptionsFlow()
    finish = Mock(return_value={"type": "create_entry"})
    monkeypatch.setattr(flow, "_finish", finish)

    result = await flow.async_step_census_stop({"confirm": True})

    assert result == {"type": "create_entry"}
    assert client.async_mqtt_devices.await_args_list == [call("stop"), call("resend")]
    finish.assert_called_once()


async def test_census_review_shows_every_detected_type() -> None:
    entry = SimpleNamespace()
    flow = ScsGateOptionsFlow()
    flow.hass = SimpleNamespace(
        config_entries=SimpleNamespace(async_get_known_entry=lambda _entry_id: entry)
    )
    flow.handler = "entry"
    flow._census_devices = [
        GatewayDevice(bus_id="24", type=1, name="Kitchen\x00\nprivate"),
        GatewayDevice(bus_id="34", type=3, name="Dining"),
        GatewayDevice(bus_id="41", type=8, name=None),
    ]

    result = await flow.async_step_census_review()

    assert result["type"] == "form"
    assert result["step_id"] == "census_review"
    placeholders = result["description_placeholders"]
    assert placeholders["count"] == "3"
    assert placeholders["cover_count"] == "1"
    assert "1. 24 — type 1 (switch/light)" in placeholders["devices"]
    assert "2. 34 — type 3 (dimmer)" in placeholders["devices"]
    assert "3. 41 — type 8 (cover)" in placeholders["devices"]
    assert "\x00" not in placeholders["devices"]


async def test_census_poll_timeout_stops_firmware(monkeypatch) -> None:
    client = SimpleNamespace(
        async_query_devices_with_state=AsyncMock(return_value=(False, [])),
        async_mqtt_devices=AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(ScsGateOptionsFlow, "_client", property(lambda _flow: client))
    monkeypatch.setattr(
        "custom_components.scsgate.config_flow.asyncio.sleep", AsyncMock()
    )
    flow = ScsGateOptionsFlow()
    flow._census_active = True

    result = await flow._poll_census()

    assert result["step_id"] == "census_prepare"
    assert result["errors"] == {"base": "census_still_running"}
    client.async_mqtt_devices.assert_awaited_once_with("stop")


async def test_explicit_recovery_does_not_claim_success_when_stop_fails(
    monkeypatch,
) -> None:
    client = SimpleNamespace(
        async_mqtt_devices=AsyncMock(side_effect=OSError("offline"))
    )
    monkeypatch.setattr(ScsGateOptionsFlow, "_client", property(lambda _flow: client))
    flow = ScsGateOptionsFlow()

    result = await flow.async_step_census_recovery_stop({"confirm": True})

    assert result["step_id"] == "census_recovery_stop"
    assert result["errors"] == {"base": "cannot_connect"}
    assert flow._census_active is True


async def test_prepare_is_blocked_until_uncertain_census_is_stopped(
    monkeypatch,
) -> None:
    client = SimpleNamespace(async_mqtt_devices=AsyncMock())
    monkeypatch.setattr(ScsGateOptionsFlow, "_client", property(lambda _flow: client))
    flow = ScsGateOptionsFlow()
    flow._census_active = True

    result = await flow.async_step_census_prepare({"confirm": True})

    assert result["step_id"] == "census_recovery_stop"
    assert result["errors"] == {"base": "census_recovery_required"}
    client.async_mqtt_devices.assert_not_awaited()
