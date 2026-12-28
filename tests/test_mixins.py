#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# @Author: José Sánchez-Gallego (gallegoj@uw.edu)
# @Date: 2020-01-20
# @Filename: test_mixins.py
# @License: BSD 3-clause (http://www.opensource.org/licenses/BSD-3-Clause)

import asyncio

import pytest

from basecam import CameraError
from basecam.events import CameraEvent


async def test_bias(camera, mocker):
    mock = mocker.patch.object(
        camera,
        "_set_shutter_internal",
        wraps=camera._set_shutter_internal,
    )

    # Open the shutter
    await camera.open_shutter()

    exposure = await camera.bias()
    hdu = exposure.to_hdu()

    assert hdu[0].header["EXPTIME"] == 0.0
    assert hdu[0].header["IMAGETYP"] == "bias"

    calls = mock.mock_calls
    assert len(calls) == 2
    assert calls[1][1][0] is False


async def test_dark(camera, mocker):
    mock = mocker.patch.object(
        camera,
        "_set_shutter_internal",
        wraps=camera._set_shutter_internal,
    )

    exposure = await camera.dark(5)
    hdu = exposure.to_hdu()

    assert hdu[0].header["EXPTIME"] == 5
    assert hdu[0].header["IMAGETYP"] == "dark"

    calls = mock.mock_calls
    assert len(calls) == 0


async def test_flat(camera, mocker):
    mock = mocker.patch.object(
        camera,
        "_set_shutter_internal",
        wraps=camera._set_shutter_internal,
    )

    exposure = await camera.flat(5)
    hdu = exposure.to_hdu()

    assert hdu[0].header["EXPTIME"] == 5
    assert hdu[0].header["IMAGETYP"] == "flat"

    calls = mock.mock_calls
    assert len(calls) == 2
    assert calls[0][1][0] is True
    assert calls[1][1][0] is False


async def test_object(camera, mocker):
    mock = mocker.patch.object(
        camera,
        "_set_shutter_internal",
        wraps=camera._set_shutter_internal,
    )

    exposure = await camera.object(5)
    hdu = exposure.to_hdu()

    assert hdu[0].header["EXPTIME"] == 5
    assert hdu[0].header["IMAGETYP"] == "object"

    calls = mock.mock_calls
    assert len(calls) == 2
    assert calls[0][1][0] is True
    assert calls[1][1][0] is False


async def test_shutter(camera):
    assert await camera.get_shutter() is False

    await camera.open_shutter()
    assert await camera.get_shutter() is True

    await camera.close_shutter()
    assert await camera.get_shutter() is False


async def test_get_temperature(camera):
    assert await camera.get_temperature() == camera.temperature


async def test_set_temperature(camera):
    await camera.set_temperature(100.0)

    assert await camera.get_temperature() == 100.0

    assert CameraEvent.NEW_SET_POINT in camera.events[0]
    assert camera.events[0][1]["temperature"] == 100.0
    assert CameraEvent.SET_POINT_REACHED in camera.events[1]


async def test_set_temperature_override(camera):
    await camera.set_temperature(100.0)

    await asyncio.sleep(0.01)
    await camera.set_temperature(0.0)

    assert await camera.get_temperature() == 0.0
    assert CameraEvent.SET_POINT_REACHED in camera.events[-1]


async def test_get_binning(camera):
    assert await camera.get_binning() == (1, 1)


async def test_set_binning(camera):
    await camera.set_binning(2, 2)
    assert await camera.get_binning() == (2, 2)


async def test_set_binning_only_hbin(camera):
    await camera.set_binning(2)
    assert await camera.get_binning() == (2, 2)


async def test_get_image_area(camera):
    assert await camera.get_image_area() == (1, camera.width, 1, camera.height)


async def test_set_image_area(camera):
    await camera.set_image_area((10, 100, 20, 40))
    assert await camera.get_image_area() == (10, 100, 20, 40)

    await camera.set_image_area()
    assert await camera.get_image_area() == (1, camera.width, 1, camera.height)


async def test_shutter_already_in_position(camera, mocker):
    set_shutter = mocker.spy(camera, "_set_shutter_internal")

    await camera.set_shutter(False)
    set_shutter.assert_not_called()

    await camera.set_shutter(False, force=True)
    set_shutter.assert_called_once_with(False)


async def test_image_type_cannot_be_overridden(camera):
    exposure = await camera.dark(1, image_type="object", stack=2)
    assert exposure.image_type == "dark"
    assert exposure.stack == 2


async def test_set_temperature_set_point_changes(camera, fast_sleep):
    # The documentation says that it blocks until the set point changes.
    first = asyncio.create_task(camera.set_temperature(100))
    await asyncio.sleep(0.01)
    await camera.set_temperature(50)

    await asyncio.wait([first])
    assert not first.cancelled()
    assert first.result() is False


async def test_set_temperature_result(camera, fast_sleep):
    assert await camera.set_temperature(100) is True


async def test_set_temperature_cancelled(camera, mocker):
    mocker.patch.object(camera, "_set_temperature_internal")
    task = asyncio.create_task(camera.set_temperature(100))
    await asyncio.sleep(0.01)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0)
    assert camera._set_temperature_task.cancelled()


async def test_set_temperature_read_fails(camera, mocker):
    mocker.patch.object(camera, "_get_temperature_internal", side_effect=CameraError)
    with pytest.raises(CameraError):
        await camera.set_temperature(100)


async def test_set_temperature_fails(camera, mocker):
    mocker.patch.object(camera, "_set_temperature_internal", side_effect=CameraError)
    with pytest.raises(CameraError):
        await camera.set_temperature(10)

    await asyncio.sleep(0.01)
    assert camera.events == []


@pytest.mark.parametrize("binning", [(1.5,), (1, 2.5)])
async def test_set_binning_invalid(camera, binning):
    with pytest.raises(AssertionError, match="must be an integer"):
        await camera.set_binning(*binning)
