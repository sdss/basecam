#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# @Author: José Sánchez-Gallego (gallegoj@uw.edu)
# @Date: 2019-10-03
# @Filename: test_camera_system.py
# @License: BSD 3-clause (http://www.opensource.org/licenses/BSD-3-Clause)

import asyncio
import logging

import pytest

from basecam import CameraConnectionError, CameraError, CameraSystemEvent

from .conftest import TEST_CONFIG_FILE, CameraSystemTester, VirtualCamera


async def test_load_config():
    camera_system = CameraSystemTester(VirtualCamera, camera_config=TEST_CONFIG_FILE)

    assert isinstance(camera_system, CameraSystemTester)
    assert camera_system._config is not None
    assert "test_camera" in camera_system._config


async def test_discover(camera_system):
    await camera_system.start_camera_poller(0.1)
    camera_system._connected_cameras = ["DEV_12345"]

    await asyncio.sleep(0.2)

    assert len(camera_system.cameras) == 1
    assert isinstance(camera_system.cameras[0], VirtualCamera)

    camera_system._connected_cameras = []

    await asyncio.sleep(0.2)

    assert len(camera_system.cameras) == 0


async def test_camera_connected(camera_system):
    camera_system.on_camera_connected("DEV_12345")

    await asyncio.sleep(0.1)

    assert len(camera_system.cameras) == 1
    assert isinstance(camera_system.cameras[0], VirtualCamera)

    camera_system.on_camera_disconnected("DEV_12345")

    await asyncio.sleep(0.1)

    assert len(camera_system.cameras) == 0


async def test_get_cameras_not_implemented(camera_system, mocker):
    camera_system.list_available_cameras = mocker.Mock(side_effect=NotImplementedError)

    await camera_system.start_camera_poller(0.1)
    await asyncio.sleep(0.5)

    assert camera_system._camera_poller is not None
    assert camera_system._camera_poller.running is False


async def test_config_bad_name(camera_system):
    data = camera_system.get_camera_config("BAD_CAMERA")
    assert data is None


async def test_config_bad_uid(camera_system):
    data = camera_system.get_camera_config(uid="BAD_UID")
    assert data is None


async def test_no_config(camera_system):
    camera_system._config = None

    data = camera_system.get_camera_config("test_camera")
    assert data is None


async def test_config_from_uid(camera_system):
    data = camera_system.get_camera_config(uid="DEV_12345")

    assert data["name"] == "test_camera"
    assert data["uid"] == "DEV_12345"


@pytest.mark.parametrize("param,value", [("name", "test_camera"), ("uid", "DEV_12345")])
async def test_add_camerera_already_connected(camera_system, caplog, param, value):
    camera = await eval(f"camera_system.add_camera({param}={value!r})")
    assert camera
    assert getattr(camera, param) == value

    caplog.clear()

    new_camera = await camera_system.add_camera(name="test_camera")

    assert len(caplog.record_tuples) > 0

    last_record = caplog.record_tuples[-1]
    assert last_record[1] == logging.WARNING
    assert "already connected" in last_record[2]

    assert new_camera == camera


async def test_remove_camera_not_connected(camera_system):
    with pytest.raises(ValueError):
        await camera_system.remove_camera("not_connected_camera")


@pytest.mark.parametrize(
    "params",
    ['name="test_camera"', 'uid="DEV_12345"', 'name="test_camera", uid="DEV_12345"'],
)
async def test_get_camera(camera_system, params):
    await camera_system.add_camera(name="test_camera")

    camera = eval(f"camera_system.get_camera({params})")

    assert camera.name == "test_camera"
    assert camera.uid == "DEV_12345"


async def test_get_camera_not_found(camera_system):
    camera = camera_system.get_camera("bad_camera")

    assert camera is False


async def test_get_camera_no_params(camera_system):
    await camera_system.add_camera(name="test_camera")
    camera = camera_system.get_camera()

    assert camera


async def test_add_camera_autoconnect(camera_system):
    camera = await camera_system.add_camera(name="test_camera")
    assert camera.connected


async def test_bad_camera_class():
    with pytest.raises(ValueError):
        CameraSystemTester(dict)


async def test_verbose():
    camera_system = CameraSystemTester(VirtualCamera, verbose=True)
    assert camera_system.logger.sh.level == 1

    camera_system = CameraSystemTester(VirtualCamera, verbose=False)
    assert camera_system.logger.sh.level == logging.WARNING


async def test_log_file(tmp_path):
    log_file = tmp_path / "logfile.log"

    camera_system = CameraSystemTester(VirtualCamera, log_file=log_file)

    assert camera_system.logger.fh is not None

    text = log_file.read_text()
    assert "logging to " + str(log_file) in text

    # Remove the fh handler so that test_log_file_bad_path doesn't inherit it.
    camera_system.logger.handlers.remove(camera_system.logger.fh)
    camera_system.logger.fh = None


@pytest.fixture
def system_events(camera_system, mocker):
    """Records the events emitted by the camera system."""

    return mocker.spy(camera_system.notifier, "notify")


async def test_config_path_and_dict_are_equivalent(config):
    from_file = CameraSystemTester(VirtualCamera, camera_config=TEST_CONFIG_FILE)
    from_dict = CameraSystemTester(VirtualCamera, camera_config=config["cameras"])

    assert from_file._config == from_dict._config == config["cameras"]


async def test_repeated_uids():
    config = {"A": {"uid": "1"}, "B": {"uid": "1"}}
    with pytest.raises(ValueError, match="repeated UIDs"):
        CameraSystemTester(VirtualCamera, camera_config=config)


async def test_setup(config):
    camera_system = CameraSystemTester(VirtualCamera, camera_config=config)
    assert camera_system.running is False
    assert camera_system.setup() is camera_system
    assert camera_system.running is True


async def test_disconnect(camera_system, system_events):
    camera = await camera_system.add_camera("test_camera")
    await camera_system.start_camera_poller(0.1)
    await camera_system.disconnect()

    assert camera_system.running is False
    assert camera_system._camera_poller.running is False

    assert camera_system.cameras == []
    assert camera.connected is False
    assert system_events.call_args.args == (
        CameraSystemEvent.CAMERA_REMOVED,
        {"uid": "DEV_12345", "name": "test_camera"},
    )


async def test_disconnect_camera_fails(camera_system, mocker):
    cameras = [await camera_system.add_camera(uid=uid) for uid in ["A", "B", "C"]]
    mocker.patch.object(
        cameras[0], "_disconnect_internal", side_effect=CameraConnectionError("failed")
    )

    # Libraries can disconnect the cameras before. Do not do it twice.
    await cameras[1].disconnect()
    disconnect = mocker.spy(cameras[1], "_disconnect_internal")

    log = mocker.spy(camera_system, "log")
    await camera_system.disconnect()

    assert camera_system.running is False
    assert camera_system.cameras == [cameras[0]]
    assert [camera.connected for camera in cameras] == [True, False, False]
    assert any("failed to disconnect camera 'A'" in cc.args[0] for cc in log.mock_calls)
    disconnect.assert_not_called()


async def test_add_camera_from_config(camera_system, system_events):
    camera = await camera_system.add_camera(uid="DEV_12345")

    assert camera.name == "test_camera"
    assert camera.connected
    assert camera.camera_params["connection"] == {"device": "/dev/camera"}

    event, payload = system_events.call_args.args
    assert event == CameraSystemEvent.CAMERA_ADDED
    assert payload["uid"] == "DEV_12345"
    assert payload["name"] == "test_camera"


async def test_add_camera_overrides_config(camera_system):
    camera = await camera_system.add_camera("test_camera", connection={"port": 1})
    assert camera.camera_params["connection"] == {"port": 1}
    assert camera_system.get_camera_config("test_camera")["connection"] == {
        "device": "/dev/camera"
    }


async def test_add_camera_no_uid(camera_system):
    with pytest.raises(CameraError, match="No camera UID provided"):
        await camera_system.add_camera(name="unknown")


@pytest.mark.parametrize("from_config", [True, False])
async def test_add_camera_no_autoconnect(config, from_config):
    cameras = {"test_camera": {**config["cameras"]["test_camera"]}}
    cameras["test_camera"]["autoconnect"] = not from_config
    camera_system = CameraSystemTester(VirtualCamera, camera_config=cameras)

    camera = await camera_system.add_camera("test_camera", autoconnect=from_config)
    assert camera.connected is False
    assert camera_system.cameras == [camera]


async def test_add_camera_connection_fails(camera_system, mocker):
    mocker.patch.object(
        VirtualCamera, "_connect_internal", side_effect=CameraConnectionError
    )
    with pytest.raises(CameraConnectionError):
        await camera_system.add_camera("test_camera")

    assert camera_system.cameras == []


async def test_add_camera_name_and_uid(camera_system):
    # This is the example in the documentation.
    camera = await camera_system.add_camera(name="my_camera", uid="S12345")
    assert (camera.name, camera.uid) == ("my_camera", "S12345")


async def test_add_camera_event_not_in_config(camera_system, system_events):
    await camera_system.add_camera(uid="S12345")
    assert system_events.call_args.args[1] == {"uid": "S12345", "name": "S12345"}


async def test_remove_camera(camera_system, system_events):
    await camera_system.add_camera("test_camera")
    await camera_system.add_camera(uid="OTHER")
    await camera_system.remove_camera(uid="DEV_12345")

    assert [camera.uid for camera in camera_system.cameras] == ["OTHER"]
    assert system_events.call_args.args == (
        CameraSystemEvent.CAMERA_REMOVED,
        {"uid": "DEV_12345", "name": "test_camera"},
    )


async def test_remove_camera_disconnect_fails(camera_system, mocker):
    camera = await camera_system.add_camera("test_camera")
    mocker.patch.object(
        camera, "_disconnect_internal", side_effect=CameraConnectionError
    )
    with pytest.raises(CameraConnectionError):
        await camera_system.remove_camera("test_camera")

    assert camera_system.cameras == [camera]


async def test_get_camera_mismatch(camera_system):
    await camera_system.add_camera("test_camera")
    with pytest.raises(AssertionError, match="does not match uid"):
        camera_system.get_camera(name="test_camera", uid="OTHER")


async def test_get_camera_several(camera_system):
    await camera_system.add_camera("test_camera")
    await camera_system.add_camera(uid="OTHER")
    assert camera_system.get_camera() is False


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({}, ["A", "B", "C"]),
        ({"include": ["A", "C"]}, ["A", "C"]),
        ({"exclude": ["A"]}, ["B", "C"]),
        ({"include": ["A", "B"], "exclude": ["B"]}, ["A"]),
    ],
)
async def test_check_cameras_filters(mocker, params, expected):
    camera_system = CameraSystemTester(VirtualCamera, **params)
    mocker.patch.object(camera_system, "_connected_cameras", ["A", "B", "C"])

    await camera_system._check_cameras()
    assert [camera.uid for camera in camera_system.cameras] == expected

    # Nothing changes if the cameras are the same.
    cameras = list(camera_system.cameras)
    await camera_system._check_cameras()
    assert camera_system.cameras == cameras


async def test_check_cameras_force(camera_system):
    await camera_system.add_camera("test_camera")
    await camera_system.add_camera(uid="FORCED", force=True)

    await camera_system._check_cameras()
    assert [camera.uid for camera in camera_system.cameras] == ["FORCED"]


async def test_check_cameras_one_fails(camera_system, mocker):
    connect = VirtualCamera._connect_internal

    async def _connect(self, **kwargs):
        if self.uid == "A":
            raise CameraConnectionError("no power")
        return await connect(self, **kwargs)

    mocker.patch.object(VirtualCamera, "_connect_internal", _connect)
    mocker.patch.object(camera_system, "_connected_cameras", ["A", "B"])

    await camera_system.start_camera_poller(0.01)
    await asyncio.sleep(0.1)

    assert "B" in [camera.uid for camera in camera_system.cameras]


async def test_check_cameras_remove_fails(camera_system, mocker):
    camera = await camera_system.add_camera("test_camera")
    await camera_system.add_camera(uid="A")
    mocker.patch.object(
        camera, "_disconnect_internal", side_effect=CameraConnectionError
    )
    mocker.patch.object(camera_system, "_connected_cameras", ["B"])

    await camera_system._check_cameras()
    assert [camera.uid for camera in camera_system.cameras] == ["DEV_12345", "B"]
