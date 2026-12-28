#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# @Author: José Sánchez-Gallego (gallegoj@uw.edu)
# @Date: 2019-10-04
# @Filename: test_actor_commands.py
# @License: BSD 3-clause (http://www.opensource.org/licenses/BSD-3-Clause)

import asyncio
import os
import sys
import types

import astropy.io.fits
import pytest

import clu.testing

from basecam import CameraConnectionError, CameraError, ExposureError
from basecam.actor.commands.expose import report_exposure_state
from basecam.actor.tools import get_cameras
from basecam.events import CameraEvent, CameraSystemEvent


SCHEMA_ERROR = "Failed validating the reply"


def get_keyword(actor, keyword):
    """Returns all the values of a keyword output by the actor."""

    return [reply[keyword] for reply in actor.mock_replies if keyword in reply]


@pytest.fixture
async def second_camera(actor):
    """Adds a second camera to the actor and makes both default."""

    camera = await actor.camera_system.add_camera(uid="AAA", force=True)
    actor.set_default_cameras(["test_camera", "AAA"])

    return camera


async def test_ping(actor):
    command = await actor.invoke_mock_command("ping")

    assert command.status.did_succeed
    assert "Pong" in actor.mock_replies


async def test_help(actor):
    command = await actor.invoke_mock_command("help")

    assert command.status.did_succeed
    assert len(actor.mock_replies) == 2
    assert actor.mock_replies[-1]["help"] is not None


async def test_list(actor):
    command = await actor.invoke_mock_command("list")

    assert command.status.did_succeed
    assert len(actor.mock_replies) == 2
    assert actor.mock_replies[1]["cameras"] == ["test_camera"]


@pytest.mark.parametrize("fail_command", (True, False))
@pytest.mark.parametrize("check_cameras", (True, False))
async def test_get_cameras(command, fail_command, check_cameras):
    assert command.actor.default_cameras == ["test_camera"]
    assert command.status == command.flags.READY

    assert (
        get_cameras(command, fail_command=fail_command, check_cameras=check_cameras)
        == command.actor.camera_system.cameras
    )


@pytest.mark.parametrize("fail_command", (True, False))
@pytest.mark.parametrize("check_cameras", (True, False))
async def test_get_cameras_no_default(command, fail_command, check_cameras):
    command.actor.set_default_cameras()
    cameras = get_cameras(
        command, fail_command=fail_command, check_cameras=check_cameras
    )

    assert cameras
    assert len(cameras) == 1
    assert cameras[0] == command.actor.camera_system.cameras[0]


@pytest.mark.parametrize("fail_command", (True, False))
@pytest.mark.parametrize("check_cameras", (True, False))
async def test_get_cameras_no_cameras(command, fail_command, check_cameras):
    command.actor.default_cameras = []
    command.actor.camera_system.cameras = []
    assert (
        get_cameras(
            command, cameras=[], check_cameras=check_cameras, fail_command=fail_command
        )
        is False
    )

    if fail_command:
        assert command.status.did_fail


@pytest.mark.parametrize("fail_command", (True, False))
@pytest.mark.parametrize("check_cameras", (True, False))
async def test_get_cameras_bad_default(command, fail_command, check_cameras):
    command.actor.set_default_cameras("bad_camera")
    assert (
        get_cameras(command, check_cameras=check_cameras, fail_command=fail_command)
        is False
    )

    if fail_command:
        assert command.status.did_fail


@pytest.mark.parametrize("fail_command", (True, False))
@pytest.mark.parametrize("check_cameras", (True, False))
async def test_get_cameras_pass_cameras(command, fail_command, check_cameras):
    assert (
        get_cameras(
            command,
            ["test_camera"],
            check_cameras=check_cameras,
            fail_command=fail_command,
        )
        == command.actor.camera_system.cameras
    )


@pytest.mark.parametrize("fail_command", (True, False))
async def test_get_cameras_check(command, fail_command):
    command.actor.set_default_cameras("test_camera")
    assert command.actor.camera_system.cameras[0].name == "test_camera"
    command.actor.camera_system.cameras[0].connected = False

    assert get_cameras(command, check_cameras=True, fail_command=fail_command) is False

    if fail_command:
        assert command.status.did_fail

    command.actor.camera_system.cameras[0].connected = True


async def test_set_default(actor):
    actor.set_default_cameras()

    await actor.invoke_mock_command("set-default test_camera")
    assert actor.default_cameras == ["test_camera"]

    actor.set_default_cameras()

    command_result = await actor.invoke_mock_command("set-default bad_camera")
    assert command_result.status.did_fail

    command_result = await actor.invoke_mock_command("set-default -f bad_camera")
    assert command_result.status == command_result.status.DONE
    assert actor.default_cameras == ["bad_camera"]

    command_result = await actor.invoke_mock_command("set-default -f sp1 sp2")
    assert command_result.status == command_result.status.DONE
    assert actor.default_cameras == ["sp1", "sp2"]

    command_result = await actor.invoke_mock_command("set-default -f sp1,sp2 sp3")
    assert command_result.status == command_result.status.DONE
    assert actor.default_cameras == ["sp1", "sp2", "sp3"]


async def test_status(actor):
    command = await actor.invoke_mock_command("status")

    assert command.status.did_succeed
    assert len(actor.mock_replies) == 3  # Running, status reply, and done reply.
    assert actor.mock_replies[1]["status"] == {
        "camera": "test_camera",
        "temperature": 25.0,
        "cooler": 10.0,
    }


async def test_reconnect(actor):
    command = await actor.invoke_mock_command("reconnect")

    assert command.status.did_succeed


async def test_reconnect_disconnect_fails(actor, mocker):
    camera = actor.camera_system.cameras[0]

    mocker.patch.object(
        camera,
        "_disconnect_internal",
        side_effect=CameraConnectionError,
    )

    command = await actor.invoke_mock_command("reconnect")

    assert "failed to disconnect" in actor.mock_replies
    assert command.status.did_succeed


async def test_reconnect_connect_fails(actor, mocker):
    camera = actor.camera_system.cameras[0]

    mocker.patch.object(
        camera,
        "_connect_internal",
        side_effect=CameraConnectionError,
    )

    command = await actor.invoke_mock_command("reconnect")

    assert "failed to connect" in actor.mock_replies
    assert command.status.did_fail


async def test_reconnect_timesout(actor):
    async def _sleeper(self, *args, **kwargs):
        await asyncio.sleep(1)
        return True

    camera = actor.camera_system.cameras[0]
    camera._disconnect_internal = types.MethodType(_sleeper, camera)
    camera._connect_internal = types.MethodType(_sleeper, camera)

    command = await actor.invoke_mock_command("reconnect --timeout 0.05")

    assert command.status.did_fail
    assert "timed out" in actor.mock_replies


@pytest.mark.parametrize("image_type", (None, "object", "flat", "bias", "dark"))
async def test_expose(actor, tmp_path, image_type):
    filename = tmp_path / "test_exposure.fits"

    command_str = f"expose 1 --filename {filename}"
    if image_type:
        command_str += f" --{image_type}"

    command = await actor.invoke_mock_command(command_str)

    assert command.status.did_succeed

    assert any(["integrating" in str(mr) for mr in actor.mock_replies])
    assert any(["reading" in str(mr) for mr in actor.mock_replies])

    image_type = image_type or "object"

    hdu = astropy.io.fits.open(filename)
    assert hdu[0].data is not None
    assert hdu[0].header["IMAGETYP"] == image_type

    if image_type != "bias":
        assert hdu[0].header["EXPTIME"] == 1.0
    else:
        assert hdu[0].header["EXPTIME"] == 0.0
        assert "Setting exposure time for bias to 0 seconds." in actor.mock_replies


async def test_expose_stack(actor):
    command = await actor.invoke_mock_command("expose 1 --stack 2")

    assert command.status.did_succeed

    image_name = actor.mock_replies[-3]["filename"]["filename"]
    assert os.path.exists(image_name)

    hdu = astropy.io.fits.open(image_name)
    assert hdu[0].data is not None
    assert hdu[0].header["EXPTIME"] == 1.0
    assert hdu[0].header["EXPTIMEN"] == 2.0
    assert hdu[0].header["STACK"] == 2


async def test_expose_reports_all_filenames(actor):
    await actor.camera_system.add_camera(name="AAA", uid="AAA", force=True)
    actor.set_default_cameras(["test_camera", "AAA"])

    for _ in range(3):
        actor.mock_replies.clear()
        command = await actor.invoke_mock_command("expose 1")
        replies = list(actor.mock_replies)

        assert command.status.did_succeed

        filenames = [reply["filename"] for reply in replies if "filename" in reply]
        assert {ff["camera"] for ff in filenames} == {"test_camera", "AAA"}
        assert all(os.path.exists(ff["filename"]) for ff in filenames)

        # The cameras are reported as idle after everything else.
        states = [rr["exposure_state"] for rr in replies if "exposure_state" in rr]
        assert [state["state"] for state in states[-2:]] == ["idle", "idle"]

    assert len(actor.listener.callbacks) == 0


async def test_expose_does_not_sleep(actor, mocker):
    sleep = mocker.spy(asyncio, "sleep")
    command = await actor.invoke_mock_command("expose 1")

    assert command.status.did_succeed
    assert all(call.args[0] < 0.1 for call in sleep.call_args_list)


async def test_expose_events_time_out(actor, mocker):
    mocker.patch.object(actor.listener, "wait_until_processed", return_value=False)
    command = await actor.invoke_mock_command("expose 1")

    assert command.status.did_succeed
    assert "Timed out waiting for the camera events." in actor.mock_replies


async def test_expose_fails(actor, mocker):
    camera = actor.camera_system.cameras[0]

    mocker.patch.object(camera, "_expose_internal", side_effect=ExposureError)

    command = await actor.invoke_mock_command("expose 1")

    assert command.status.did_fail


async def test_expose_post_process_fails(actor, mocker):
    camera = actor.camera_system.cameras[0]
    mocker.patch.object(camera, "_post_process_internal", side_effect=ExposureError)
    command = await actor.invoke_mock_command("expose 1")
    assert command.status.did_fail


async def test_expose_filename_fails(actor, tmp_path):
    filename = tmp_path / "test.fits"

    await actor.camera_system.add_camera(name="AAA", uid="AAA", force=True)
    actor.camera_system.cameras[1].connected = True

    command = await actor.invoke_mock_command(
        f"expose test_camera AAA 1 --filename {filename}"
    )

    assert command.status.did_fail
    assert "--filename can only be used with a single camera." in actor.mock_replies


@pytest.mark.skipif(
    sys.version_info < (3, 8),
    reason="Mocker fails with coroutines in PY<=37",
)
async def test_expose_post_process_callback(actor, mocker):
    cb = mocker.AsyncMock()
    actor.context_obj["post_process_callback"] = cb
    await actor.invoke_mock_command("expose 1")
    cb.assert_awaited()


async def test_shutter_command_exists(actor):
    assert "shutter" in actor.parser.commands


async def test_get_shutter(actor):
    command = await actor.invoke_mock_command("shutter")
    assert command.status.did_succeed
    assert actor.mock_replies[-2]["shutter"]["shutter"] == "closed"


@pytest.mark.parametrize("shutter_position", ("open", "close"))
async def test_set_shutter(actor, shutter_position):
    command = await actor.invoke_mock_command(f"shutter --{shutter_position}")
    assert command.status.did_succeed
    assert actor.camera_system.cameras[0]._shutter_position == (
        shutter_position == "open"
    )


@pytest.mark.parametrize(
    ("option", "reported"),
    [
        ("open", "open"),
        ("close", "closed"),
    ],
)
async def test_set_shutter_reports_position(actor, option, reported):
    await actor.invoke_mock_command(f"shutter --{option}")

    assert get_keyword(actor, "shutter") == [
        {"camera": "test_camera", "shutter": reported}
    ]


async def test_set_shutter_fails(actor, mocker):
    camera = actor.camera_system.cameras[0]

    mocker.patch.object(camera, "_set_shutter_internal", side_effect=CameraError)

    command = await actor.invoke_mock_command("shutter --open")
    assert command.status.did_fail


async def test_get_temperature(actor):
    temperature = actor.camera_system.cameras[0].temperature

    command = await actor.invoke_mock_command("temperature")

    assert command.status.did_succeed
    assert actor.mock_replies[1]["temperature"]["ccd_temp"] == temperature


async def test_set_temperature(actor):
    command = await actor.invoke_mock_command("temperature 100")
    await command

    assert command.status.did_succeed
    assert actor.camera_system.cameras[0].temperature == 100


async def test_set_temperature_fails(actor, mocker):
    camera = actor.camera_system.cameras[0]

    mocker.patch.object(
        camera,
        "_set_temperature_internal",
        side_effect=CameraError("failed to set temperature"),
    )

    command = await actor.invoke_mock_command("temperature 100")

    assert command.status.did_fail
    assert "failed to set temperature" in actor.mock_replies[1]["error"]["error"]


async def test_get_binning(actor):
    command = await actor.invoke_mock_command("binning")

    assert command.status.did_succeed

    assert actor.mock_replies[1]["binning"]["horizontal"] == 1
    assert actor.mock_replies[1]["binning"]["vertical"] == 1


async def test_set_binning(actor):
    command = await actor.invoke_mock_command("binning 2 2")

    assert command.status.did_succeed

    assert actor.mock_replies[1]["binning"]["horizontal"] == 2
    assert actor.mock_replies[1]["binning"]["vertical"] == 2


async def test_set_binning_fails(actor, mocker):
    camera = actor.camera_system.cameras[0]

    mocker.patch.object(camera, "_set_binning_internal", side_effect=CameraError)

    command = await actor.invoke_mock_command("binning 2 2")

    assert command.status.did_fail


async def test_get_area(actor):
    camera = actor.camera_system.cameras[0]

    command = await actor.invoke_mock_command("area")

    assert command.status.did_succeed

    assert actor.mock_replies[1]["area"]["area"] == [1, camera.width, 1, camera.height]


async def test_set_area(actor):
    command = await actor.invoke_mock_command("area 10 100 20 40")

    assert command.status.did_succeed

    assert actor.mock_replies[1]["area"]["area"] == [10, 100, 20, 40]


async def test_set_area_reset(actor):
    camera = actor.camera_system.cameras[0]

    command = await actor.invoke_mock_command("area 10 100 20 40 --reset")

    assert command.status.did_succeed

    assert actor.mock_replies[1]["area"]["area"] == [1, camera.width, 1, camera.height]


async def test_set_area_fails(actor, mocker):
    camera = actor.camera_system.cameras[0]

    mocker.patch.object(
        camera,
        "_set_image_area_internal",
        side_effect=CameraError,
    )

    command = await actor.invoke_mock_command("area 10 100 20 40")

    assert command.status.did_fail


async def test_list_available(actor, mocker):
    mocker.patch.object(
        actor.camera_system, "list_available_cameras", return_value=["A", "B"]
    )
    command = await actor.invoke_mock_command("list --available")

    assert command.status.did_succeed
    assert get_keyword(actor, "cameras") == [["A", "B"]]


async def test_list_no_default_cameras(actor):
    actor.set_default_cameras(None)
    await actor.invoke_mock_command("list")

    assert get_keyword(actor, "cameras") == [["test_camera"]]
    assert get_keyword(actor, "default_cameras") == [[]]


async def test_set_default_not_connected_message(actor):
    command = await actor.invoke_mock_command("set-default bad_camera")

    assert command.status.did_fail
    assert "camera bad_camera is not connected." in actor.mock_replies


async def test_get_cameras_uid(command):
    # The documentation of default_cameras says that it accepts names or UIDs.
    cameras = get_cameras(command, cameras=["DEV_12345"])
    assert cameras == command.actor.camera_system.cameras

    # Do not command the same camera twice.
    cameras = get_cameras(command, cameras=["test_camera", "DEV_12345"])
    assert cameras == command.actor.camera_system.cameras


async def test_set_default_uid(actor, mocker):
    warning = mocker.patch.object(actor.log, "warning")
    command = await actor.invoke_mock_command("set-default DEV_12345")
    assert command.status.did_succeed
    assert actor.default_cameras == ["DEV_12345"]
    warning.assert_not_called()

    command = await actor.invoke_mock_command("expose 1")
    assert command.status.did_succeed
    assert get_keyword(actor, "filename")[0]["camera"] == "test_camera"


async def test_status_fails(actor, mocker):
    camera = actor.camera_system.cameras[0]
    mocker.patch.object(camera, "_status_internal", side_effect=CameraError("failed"))

    command = await actor.invoke_mock_command("status")
    assert command.status.did_fail
    assert SCHEMA_ERROR not in actor.mock_replies
    assert get_keyword(actor, "status") == []
    assert get_keyword(actor, "error")[0] == {
        "camera": "test_camera",
        "error": "failed",
    }

    # The error is not kept if the camera responds again.
    mocker.stopall()
    command = await actor.invoke_mock_command("status")
    assert command.status.did_succeed


async def test_status_fails_one_camera(actor, second_camera, mocker):
    # Some cameras return None if they cannot get the status.
    camera = actor.camera_system.cameras[0]
    mocker.patch.object(camera, "_status_internal", return_value=None)

    command = await actor.invoke_mock_command("status")
    assert command.status.did_fail
    assert SCHEMA_ERROR not in actor.mock_replies
    assert [status["camera"] for status in get_keyword(actor, "status")] == ["AAA"]


async def test_status_empty(actor, mocker):
    # This is the default if a camera does not define _status_internal().
    camera = actor.camera_system.cameras[0]
    mocker.patch.object(camera, "_status_internal", return_value={})

    command = await actor.invoke_mock_command("status")
    assert command.status.did_succeed
    assert get_keyword(actor, "status") == [{"camera": "test_camera"}]


async def test_reconnect_keywords(actor):
    await actor.invoke_mock_command("reconnect")

    assert SCHEMA_ERROR not in actor.mock_replies
    assert "camera 'test_camera' was reconnected." in actor.mock_replies


async def test_reconnect_after_failure(actor, mocker):
    camera = actor.camera_system.cameras[0]
    connect = mocker.patch.object(
        camera, "_connect_internal", side_effect=CameraConnectionError
    )
    assert (await actor.invoke_mock_command("reconnect")).status.did_fail
    assert camera.connected is False

    connect.side_effect = None
    assert (await actor.invoke_mock_command("reconnect")).status.did_succeed
    assert camera.connected is True


async def test_reconnect_calls_camera(actor, mocker):
    camera = actor.camera_system.cameras[0]
    disconnect = mocker.spy(camera, "_disconnect_internal")
    connect = mocker.spy(camera, "_connect_internal")

    await actor.invoke_mock_command("reconnect")

    disconnect.assert_called_once_with()
    connect.assert_called_once_with(device="/dev/camera")
    assert camera.connected


async def test_expose_exposure_state(actor):
    await actor.invoke_mock_command("expose 1.5 --flat")

    states = get_keyword(actor, "exposure_state")
    assert [state["state"] for state in states] == [
        "integrating",
        "integrating",
        "reading",
        "done",
        "post_processing",
        "idle",
    ]

    assert states[0] == {
        "camera": "test_camera",
        "state": "integrating",
        "image_type": "flat",
        "remaining_time": 1.5,
        "exposure_time": 1.5,
        "current_stack": 1,
        "n_stack": 1,
    }
    assert states[2]["remaining_time"] == 0
    assert states[-1] == {
        "camera": "test_camera",
        "state": "idle",
        "image_type": "NA",
        "remaining_time": 0,
        "exposure_time": 0,
        "current_stack": 0,
        "n_stack": 0,
    }


async def test_expose_post_processing_state(actor):
    await actor.invoke_mock_command("expose 1")
    assert SCHEMA_ERROR not in actor.mock_replies

    states = get_keyword(actor, "exposure_state")
    post_processing = [ss for ss in states if ss["state"] == "post_processing"]
    assert post_processing == [
        {
            "camera": "test_camera",
            "state": "post_processing",
            "image_type": "object",
            "remaining_time": 0,
            "exposure_time": 1.0,
            "current_stack": 0,
            "n_stack": 0,
        }
    ]


@pytest.mark.parametrize(
    "side_effect, error",
    [(ExposureError("bad image"), "bad image"), (ExposureError, "Error unknown")],
)
async def test_expose_post_process_failed_state(actor, mocker, side_effect, error):
    camera = actor.camera_system.cameras[0]
    mocker.patch.object(camera, "_post_process_internal", side_effect=side_effect)
    await actor.invoke_mock_command("expose 1")

    assert SCHEMA_ERROR not in actor.mock_replies
    state = get_keyword(actor, "exposure_state")[-1]
    assert (state["state"], state["error"]) == ("post_process_failed", error)

    # LegacyActor does not output the names of the values.
    assert list(state)[-1] == "error"


async def test_expose_post_process_fails_event(camera, mocker):
    mocker.patch.object(
        camera, "_post_process_internal", side_effect=ExposureError("bad image")
    )
    with pytest.raises(ExposureError):
        await camera.expose(1)
    await asyncio.sleep(0.01)

    event, payload = camera.events[-1]
    assert event == CameraEvent.EXPOSURE_POST_PROCESS_FAILED
    assert payload.get("error") == "bad image"


async def test_expose_no_exptime(actor):
    command = await actor.invoke_mock_command("expose")

    assert command.status.did_fail
    assert "Exposure time not provided." in actor.mock_replies


async def test_expose_bias_no_exptime(actor):
    command = await actor.invoke_mock_command("expose --bias")

    assert command.status.did_succeed
    assert get_keyword(actor, "exposure_state")[0]["image_type"] == "bias"


async def test_expose_camera_not_connected(actor):
    command = await actor.invoke_mock_command("expose bad_camera 1")

    assert command.status.did_fail
    assert get_keyword(actor, "exposure_state") == []


async def test_expose_fails_state(actor, mocker):
    camera = actor.camera_system.cameras[0]
    mocker.patch.object(camera, "_expose_internal", side_effect=ValueError("no data"))

    command = await actor.invoke_mock_command("expose 1")

    assert command.status.did_fail
    assert get_keyword(actor, "exposure_state")[-1]["state"] == "failed"
    assert {"camera": "test_camera", "error": "no data"} in get_keyword(actor, "error")
    assert len(actor.listener.callbacks) == 0


async def test_expose_one_camera_fails(actor, second_camera, mocker):
    mocker.patch.object(second_camera, "_expose_internal", side_effect=ExposureError)
    command = await actor.invoke_mock_command("expose 1")

    # The image from the other camera is written.
    assert command.status.did_fail
    assert [ff["camera"] for ff in get_keyword(actor, "filename")] == ["test_camera"]


async def test_expose_post_process_callback_error(actor, mocker):
    callback = mocker.AsyncMock(side_effect=RuntimeError("callback error"))
    actor.context_obj["post_process_callback"] = callback
    command = await actor.invoke_mock_command("expose 1")

    assert command.status.did_fail
    assert {
        "camera": "test_camera",
        "error": "RuntimeError('callback error')",
    } in get_keyword(actor, "error")


async def test_expose_waits_for_all_cameras(actor, second_camera, mocker):
    finish = asyncio.Event()
    expose_internal = second_camera._expose_internal

    async def slow_expose(exposure, **kwargs):
        await finish.wait()
        await expose_internal(exposure, **kwargs)

    mocker.patch.object(second_camera, "_expose_internal", slow_expose)
    mocker.patch.object(
        actor.camera_system.cameras[0],
        "_post_process_internal",
        side_effect=ValueError,
    )

    command = actor.invoke_mock_command("expose 1")
    asyncio.get_running_loop().call_later(0.1, finish.set)
    await command

    assert finish.is_set()
    assert [ff["camera"] for ff in get_keyword(actor, "filename")] == ["AAA"]


async def test_expose_count(actor):
    command = await actor.invoke_mock_command("expose 1 --count 3")

    assert command.status.did_succeed
    assert "Taking exposure 3 of 3" in actor.mock_replies

    names = [os.path.basename(ff["filename"]) for ff in get_keyword(actor, "filename")]
    assert names == [f"test_camera-000{ii}.fits" for ii in [1, 2, 3]]


async def test_expose_num(actor):
    command = await actor.invoke_mock_command("expose 1 --num 12")

    assert command.status.did_succeed
    filename = get_keyword(actor, "filename")[0]["filename"]
    assert os.path.basename(filename) == "test_camera-0012.fits"


async def test_expose_count_num(actor):
    command = await actor.invoke_mock_command("expose 1 --count 3 --num 0")

    assert command.status.did_succeed
    filenames = [ff["filename"] for ff in get_keyword(actor, "filename")]
    assert [os.path.basename(filename) for filename in filenames] == [
        f"test_camera-{num:04d}.fits" for num in range(3)
    ]


async def test_expose_count_filename(actor, mocker, tmp_path):
    expose = mocker.spy(actor.camera_system.cameras[0], "expose")
    command = await actor.invoke_mock_command(
        f"expose 1 --count 2 --filename {tmp_path}/a.fits"
    )

    assert command.status.did_fail
    assert "--filename cannot be used with --count." in actor.mock_replies
    expose.assert_not_called()


async def test_report_exposure_state_ignored_events(actor):
    command = clu.testing.TestCommand(commander_id=1, actor=actor)

    for event, payload in [
        (CameraEvent.EXPOSURE_DONE, {}),
        (CameraEvent.CAMERA_CONNECTED, {"name": "test_camera"}),
        (CameraSystemEvent.CAMERA_ADDED, {"name": "test_camera"}),
    ]:
        report_exposure_state(command, event, payload)

    assert len(actor.mock_replies) == 0


async def test_shutter_does_not_move_if_in_position(actor, mocker):
    camera = actor.camera_system.cameras[0]
    set_shutter = mocker.spy(camera, "_set_shutter_internal")

    await actor.invoke_mock_command("shutter --close")
    set_shutter.assert_not_called()


@pytest.mark.parametrize("temperature", ["-110.5", "20"])
async def test_set_temperature_values(actor, fast_sleep, temperature):
    command = await actor.invoke_mock_command(f"temperature {temperature}")

    assert command.status.did_succeed
    assert actor.camera_system.cameras[0].temperature == float(temperature)


async def test_set_temperature_zero(actor, fast_sleep):
    await actor.invoke_mock_command("temperature 0")
    assert actor.camera_system.cameras[0].temperature == 0


async def test_set_temperature_unexpected_error(actor, mocker):
    camera = actor.camera_system.cameras[0]
    mocker.patch.object(camera, "_set_temperature_internal", side_effect=OSError)

    command = await actor.invoke_mock_command("temperature 10")
    assert command.status.did_fail
    assert get_keyword(actor, "error")[0] == {
        "camera": "test_camera",
        "error": "OSError()",
    }


async def test_set_temperature_replaced(actor, mocker):
    camera = actor.camera_system.cameras[0]
    mocker.patch.object(camera, "_set_temperature_internal")  # It never gets there.

    first = actor.invoke_mock_command("temperature 100")
    await asyncio.sleep(0.05)
    second = actor.invoke_mock_command("temperature 50")
    await asyncio.wait_for(first, 1)

    camera.temperature = 50
    await asyncio.wait_for(second, 1)

    text = "all cameras have reached their set points."
    assert get_keyword(actor, "text").count(text) == 1

    assert first.status.did_succeed
    assert "the set point of camera 'test_camera' was replaced." in actor.mock_replies


async def test_get_temperature_two_cameras(actor, second_camera):
    second_camera.temperature = -5
    await actor.invoke_mock_command("temperature")

    assert get_keyword(actor, "temperature") == [
        {"camera": "test_camera", "ccd_temp": 25},
        {"camera": "AAA", "ccd_temp": -5},
    ]


async def test_get_binning_two_cameras(actor, second_camera):
    actor.camera_system.cameras[0]._binning = (4, 2)
    await actor.invoke_mock_command("binning")

    assert second_camera._binning == (1, 1)
    assert get_keyword(actor, "binning") == [
        {"camera": "test_camera", "horizontal": 4, "vertical": 2},
        {"camera": "AAA", "horizontal": 1, "vertical": 1},
    ]


async def test_set_binning_two_cameras(actor, second_camera):
    await actor.invoke_mock_command("binning 2 3")
    assert [cam._binning for cam in actor.camera_system.cameras] == [(2, 3), (2, 3)]


async def test_get_area_two_cameras(actor, second_camera):
    second_camera._image_area = (1, 10, 1, 20)
    await actor.invoke_mock_command("area")

    assert second_camera._image_area == (1, 10, 1, 20)
    assert [area["area"] for area in get_keyword(actor, "area")] == [
        [1, 640, 1, 480],
        [1, 10, 1, 20],
    ]


async def test_set_area_fails_message(actor, mocker):
    camera = actor.camera_system.cameras[0]
    mocker.patch.object(camera, "_set_image_area_internal", side_effect=CameraError)
    await actor.invoke_mock_command("area 10 100 20 40")

    assert "binning" not in actor.mock_replies
