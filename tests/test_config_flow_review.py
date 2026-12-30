"""Regression tests for the HACS configuration flow review."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.data_entry_flow import AbortFlow, FlowResultType
from homeassistant.helpers import selector

from custom_components.scsgate.api import (
    GatewayConnectionError,
    GatewayResponseError,
    GatewayValidationError,
)
from custom_components.scsgate.config_flow import ScsGateConfigFlow, ScsGateOptionsFlow
from custom_components.scsgate.const import CONF_TYPE_OVERRIDES, DOMAIN
from custom_components.scsgate.models import GatewayDevice

ERROR_TYPES = [
    (GatewayConnectionError, "cannot_connect"),
    (GatewayResponseError, "invalid_gateway_response"),
    (GatewayValidationError, "invalid_gateway_values"),
]


@pytest.fixture
def options_flow(monkeypatch):
    client = SimpleNamespace(
        async_get_status=AsyncMock(return_value={"mac": "GATEWAY"}),
        async_query_devices_with_state=AsyncMock(return_value=(True, [])),
        async_query_devices=AsyncMock(return_value=[]),
        async_update_device=AsyncMock(),
        async_mqtt_devices=AsyncMock(),
        async_configure_mqtt=AsyncMock(),
        async_configure_network=AsyncMock(),
        async_reset=AsyncMock(),
        async_pic_program=AsyncMock(),
    )
    entry = SimpleNamespace(
        entry_id="test-entry",
        options={CONF_TYPE_OVERRIDES: {"24": "light"}},
        unique_id="GATEWAY",
        data={"host": "127.0.0.1", "port": 80},
    )
    monkeypatch.setattr(ScsGateOptionsFlow, "_client", property(lambda _flow: client))
    flow = ScsGateOptionsFlow()
    flow.hass = SimpleNamespace(
        data={DOMAIN: {}},
        config_entries=SimpleNamespace(async_get_known_entry=lambda _entry_id: entry),
    )
    flow.handler = entry.entry_id
    return flow, client, entry


@pytest.mark.parametrize("method", ["_mqtt_schema", "_network_schema"])
def test_password_fields_use_password_selector(options_flow, method):
    flow, _, _ = options_flow
    schema = getattr(flow, method)()
    password = next(value for key, value in schema.schema.items() if key == "password")
    assert isinstance(password, selector.TextSelector)
    assert password.config["type"] == selector.TextSelectorType.PASSWORD


async def test_duplicate_gateway_aborts_with_correct_reason(monkeypatch):
    client = SimpleNamespace(
        async_get_status=AsyncMock(return_value={"mac": "GATEWAY"})
    )
    monkeypatch.setattr(
        "custom_components.scsgate.config_flow.GatewayClient", Mock(return_value=client)
    )
    monkeypatch.setattr(
        "custom_components.scsgate.config_flow.async_get_clientsession", Mock()
    )
    flow = ScsGateConfigFlow()
    flow.hass = SimpleNamespace()
    monkeypatch.setattr(flow, "async_set_unique_id", AsyncMock())
    monkeypatch.setattr(
        flow,
        "_abort_if_unique_id_configured",
        Mock(side_effect=AbortFlow("already_configured")),
    )
    with pytest.raises(AbortFlow) as abort:
        await flow.async_step_user({"host": "127.0.0.1", "port": 80})
    assert abort.value.reason == "already_configured"


@pytest.mark.parametrize("device_type", [9, 19])
async def test_rename_percentage_cover_preserves_calibration(options_flow, device_type):
    flow, client, _ = options_flow
    device = GatewayDevice(bus_id="42", type=device_type, name="Blind", maxpos=160)
    client.async_query_devices_with_state.return_value = (True, [device])
    select = await flow.async_step_device_edit()
    assert select["step_id"] == "device_edit"
    client.async_update_device.assert_not_awaited()
    form = await flow.async_step_device_edit({"busid": "42"})
    assert form["step_id"] == "device_edit_details"
    values = form["data_schema"]({"devname": "Renamed"})
    assert values["type"] == device_type
    assert values["maxpos"] == 160
    assert "busid" not in values
    result = await flow.async_step_device_edit_details(values)
    assert result["type"] == FlowResultType.CREATE_ENTRY
    client.async_update_device.assert_awaited_once_with(
        "42", device_type=device_type, name="Renamed", max_position=160
    )


async def test_rename_light_preserves_override_and_omits_unknown_maxpos(options_flow):
    flow, client, _ = options_flow
    client.async_query_devices_with_state.return_value = (
        True,
        [GatewayDevice(bus_id="24", type=1, name="Light")],
    )
    form = await flow.async_step_device_edit({"busid": "24"})
    values = form["data_schema"]({"devname": "Renamed light"})
    assert values["type1_mode"] == "light"
    assert "maxpos" not in values
    result = await flow.async_step_device_edit_details(values)
    assert result["data"][CONF_TYPE_OVERRIDES] == {"24": "light"}
    client.async_update_device.assert_awaited_once_with(
        "24", device_type=1, name="Renamed light", max_position=None
    )


@pytest.mark.parametrize(
    "devices",
    [
        [],
        [GatewayDevice(bus_id="42", type=9, name="Blind")],
        [GatewayDevice(bus_id="42", type=None, name="Blind")],
        [GatewayDevice(bus_id="42", type=9, name="Blind", maxpos=160)] * 2,
    ],
)
async def test_cannot_edit_unreadable_or_ambiguous_device(options_flow, devices):
    flow, client, _ = options_flow
    client.async_query_devices_with_state.return_value = (True, devices)
    result = await flow.async_step_device_edit({"busid": "42"})
    assert result["step_id"] == "device_edit"
    assert result["errors"] == {"base": "device_unavailable"}
    client.async_update_device.assert_not_awaited()


async def test_device_changed_after_form_refreshes_without_writing(options_flow):
    flow, client, _ = options_flow
    device = GatewayDevice(bus_id="42", type=19, name="Blind", maxpos=160)
    updated = GatewayDevice(bus_id="42", type=19, name="Blind", maxpos=180)
    client.async_query_devices_with_state.side_effect = [
        (True, [device]),
        (True, [updated]),
    ]
    form = await flow.async_step_device_edit({"busid": "42"})
    values = form["data_schema"]({"devname": "New"})
    result = await flow.async_step_device_edit_details(values)
    assert result["step_id"] == "device_edit_details"
    assert result["errors"] == {"base": "device_changed"}
    assert result["data_schema"]({})["maxpos"] == 180
    client.async_update_device.assert_not_awaited()


async def test_percentage_conversion_requires_explicit_maxpos(options_flow):
    flow, client, _ = options_flow
    client.async_query_devices_with_state.return_value = (
        True,
        [GatewayDevice(bus_id="24", type=1, name="Light")],
    )
    form = await flow.async_step_device_edit({"busid": "24"})
    values = form["data_schema"]({"type": 9})
    result = await flow.async_step_device_edit_details(values)
    assert result["errors"] == {"maxpos": "invalid_gateway_values"}
    client.async_update_device.assert_not_awaited()


@pytest.mark.parametrize(("exception", "error_key"), ERROR_TYPES)
async def test_device_read_error_before_write_is_safe(
    options_flow, exception, error_key
):
    flow, client, _ = options_flow
    device = GatewayDevice(bus_id="42", type=9, name="Blind", maxpos=160)
    client.async_query_devices_with_state.side_effect = [
        (True, [device]),
        exception("private"),
    ]
    form = await flow.async_step_device_edit({"busid": "42"})
    values = form["data_schema"]({"devname": "New"})
    result = await flow.async_step_device_edit_details(values)
    assert result["step_id"] == "device_edit_details"
    assert result["errors"] == {"base": error_key}
    client.async_update_device.assert_not_awaited()
    client.async_mqtt_devices.assert_not_awaited()


@pytest.mark.parametrize(("exception", "error_key"), ERROR_TYPES)
async def test_device_edit_write_error_stays_on_edit_form(
    options_flow, exception, error_key
):
    flow, client, _ = options_flow
    device = GatewayDevice(bus_id="42", type=9, name="Blind", maxpos=160)
    client.async_query_devices_with_state.return_value = (True, [device])
    form = await flow.async_step_device_edit({"busid": "42"})
    client.async_update_device.side_effect = exception("private")
    result = await flow.async_step_device_edit_details(
        form["data_schema"]({"devname": "New"})
    )
    assert result["step_id"] == "device_edit_details"
    assert result["errors"] == {"base": error_key}
    assert result["data_schema"]({})["maxpos"] == 160
    client.async_mqtt_devices.assert_not_awaited()


@pytest.mark.parametrize(("exception", "error_key"), ERROR_TYPES)
@pytest.mark.parametrize(
    ("step", "operation", "fields"),
    [
        (
            "device_add",
            "async_update_device",
            {"busid": "24", "type": 1, "devname": "Test"},
        ),
        (
            "mqtt",
            "async_configure_mqtt",
            {"broker": "test", "password": "secret", "domain": "x"},
        ),
        (
            "network",
            "async_get_status",
            {
                "ssid": "test",
                "password": "secret",
                "ip": "127.0.0.1",
                "gateway": "127.0.0.1",
                "confirm_mac": "GATEWAY",
            },
        ),
        (
            "network",
            "async_configure_network",
            {
                "ssid": "test",
                "password": "secret",
                "ip": "127.0.0.1",
                "gateway": "127.0.0.1",
                "confirm_mac": "GATEWAY",
            },
        ),
        (
            "reset_advanced",
            "async_get_status",
            {"device": "esp", "confirm_mac": "GATEWAY"},
        ),
        ("reset_advanced", "async_reset", {"device": "esp", "confirm_mac": "GATEWAY"}),
        ("picprog_flash", "async_get_status", {"confirm": "FLASH GATEWAY"}),
        ("picprog_flash", "async_pic_program", {"confirm": "FLASH GATEWAY"}),
        ("danger", "async_get_status", {"confirm": "CLEAR GATEWAY"}),
        ("danger", "async_query_devices", {"confirm": "CLEAR GATEWAY"}),
        ("danger", "async_mqtt_devices", {"confirm": "CLEAR GATEWAY"}),
    ],
)
async def test_admin_errors_return_same_safe_form(
    options_flow, exception, error_key, step, operation, fields
):
    flow, client, entry = options_flow
    step_method = getattr(flow, f"async_step_{step}")
    form = await step_method()
    getattr(client, operation).side_effect = exception("private response secret")
    result = await step_method(form["data_schema"](fields))
    assert result["step_id"] == step
    assert result["errors"] == {"base": error_key}
    assert result["type"] == FlowResultType.FORM
    assert "private response secret" not in str(result)
    assert entry.options == {CONF_TYPE_OVERRIDES: {"24": "light"}}
    if step in {"mqtt", "network"}:
        assert result["data_schema"](fields | {"password": ""})["password"] == ""
        assert "secret" not in str(result["data_schema"])


@pytest.mark.parametrize(("exception", "error_key"), ERROR_TYPES)
async def test_danger_prepare_failure_stops_learning_and_reprompts(
    options_flow, exception, error_key
):
    flow, client, _ = options_flow
    client.async_mqtt_devices.side_effect = [None, exception("private"), None]
    result = await flow.async_step_danger({"confirm": "CLEAR GATEWAY"})
    assert result["step_id"] == "danger"
    assert result["errors"] == {"base": error_key}
    assert [call.args[0] for call in client.async_mqtt_devices.await_args_list] == [
        "clear",
        "prepare",
        "stop",
    ]
    assert flow._census_active is False
