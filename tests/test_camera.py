#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# @Author: José Sánchez-Gallego (gallegoj@uw.edu)
# @Date: 2019-10-03
# @Filename: test_camera.py
# @License: BSD 3-clause (http://www.opensource.org/licenses/BSD-3-Clause)

import asyncio
import os
import sys
import warnings

import astropy
import astropy.io.fits
import numpy
import pytest

from basecam import (
    BaseCamera,
    CameraConnectionError,
    CameraError,
    CameraEvent,
    CameraWarning,
    Exposure,
    ExposureError,
    ExposureWarning,
)
from basecam.exposure import ImageNamer
from basecam.models import Extension, FITSModel

from .conftest import EXPOSURE_DIR, CameraSystemTester, VirtualCamera


async def test_camera(camera):
    assert isinstance(camera, VirtualCamera)


async def test_status(camera):
    status = camera.get_status()
    assert status["temperature"] == 25.0

    status_2 = camera.status
    assert status == status_2


async def test_connect_fails(camera, mocker):
    mocker.patch.object(camera, "_connect_internal", side_effect=CameraConnectionError)
    with pytest.raises(CameraConnectionError):
        # Force reconnect.
        await camera.connect(force=True)


async def test_disconnect_fails(camera, mocker):
    mocker.patch.object(
        camera, "_disconnect_internal", side_effect=CameraConnectionError
    )
    with pytest.raises(CameraConnectionError):
        await camera.disconnect()


async def test_expose(camera):
    exposure = await camera.expose(1.0)
    assert isinstance(exposure, Exposure)

    hdu = exposure.to_hdu()

    data = hdu[0].data
    assert data.dtype == numpy.dtype("uint16")
    assert numpy.any(data > 0)

    tai_time = astropy.time.Time("2000-01-01 00:00:00").tai.isot

    header = hdu[0].header
    assert isinstance(header, astropy.io.fits.Header)
    assert header["EXPTIME"] == 1.0
    assert header["IMAGETYP"] == "object"
    assert header["DATE-OBS"] == tai_time
    assert header["CAMNAME"] == camera.name


async def test_expose_negative_exptime(camera):
    with pytest.raises(ExposureError):
        await camera.expose(-0.1)


async def test_expose_bias_positive_exptime(camera):
    with pytest.warns(ExposureWarning):
        await camera.expose(1, image_type="bias")


async def test_expose_write(camera, tmp_path):
    filename = tmp_path / "test.fits"

    await camera.expose(1.0, write=True, filename=filename)

    assert filename.exists()


async def test_expose_bad_data(camera):
    camera.data = None

    with pytest.raises(ExposureError) as ee:
        await camera.expose(0.1)

    assert "data was not taken." in str(ee)


async def test_reconnect_fails(camera):
    with pytest.raises(CameraConnectionError):
        await camera.connect()


async def test_expose_no_filename(camera):
    exposure = await camera.expose(1.0)

    assert exposure.filename is not None

    await exposure.write()
    assert os.path.exists(exposure.filename)
    assert camera.name in str(exposure.filename)


@pytest.mark.parametrize(
    "image_namer",
    (
        ImageNamer(),
        {"basename": "{camera.name}-{num:04d}.fits", "dirname": EXPOSURE_DIR.name},
        None,
    ),
)
async def test_expose_image_namer(camera_system, image_namer):
    camera = VirtualCamera("test_camera", camera_system, image_namer=image_namer)
    await camera.connect()

    exposure = await camera.expose(1.0)

    assert exposure.filename is not None

    await exposure.write()
    assert os.path.exists(exposure.filename)
    assert camera.name in str(exposure.filename)


async def test_bad_image_namer(camera_system):
    with pytest.raises(CameraError):
        VirtualCamera("test_camera", camera_system, image_namer="bad_value")


async def test_expose_stack_two(camera):
    exposure = await camera.expose(1.0, stack=2)

    assert exposure.data.dtype == numpy.dtype("float32")

    hdu = exposure.to_hdu()
    assert hdu[0].header["EXPTIME"] == 1.0
    assert hdu[0].header["EXPTIMEN"] == 2.0
    assert hdu[0].header["STACK"] == 2
    assert hdu[0].header["STACKFUN"] == "median"


async def test_instantiate_no_config():
    camera_system = CameraSystemTester(VirtualCamera)

    assert camera_system._config is None


async def test_instantiate_bad_file():
    with pytest.raises(FileNotFoundError):
        CameraSystemTester(VirtualCamera, camera_config="bad_config")


async def test_camera_error_from_camera_system():
    class TestCameraSystem(CameraSystemTester):
        def raise_camera_error(self):
            raise CameraError("this is a test")

    with pytest.raises(CameraError) as ee:
        camera_system = TestCameraSystem(VirtualCamera)
        camera_system.raise_camera_error()

    assert "CAMERA_SYSTEM" in str(ee)


async def test_camera_error(camera_system):
    class TestCamera(VirtualCamera):
        def raise_camera_error(self):
            raise CameraError("this is a test")

    with pytest.raises(CameraError) as ee:
        camera = TestCamera("FAKE_UID", camera_system)
        camera.raise_camera_error()

    assert "FAKE_UID" in str(ee)
    assert "this is a test" in str(ee)


async def test_camera_error_no_self():
    with pytest.raises(CameraError) as ee:
        raise CameraError("test")

    assert " - " not in str(ee)


async def test_camera_warning(camera_system):
    class TestCamera(VirtualCamera):
        def raise_camera_warning(self):
            warnings.warn("this is a test", CameraWarning)

    with pytest.warns(CameraWarning) as ww:
        camera = TestCamera("FAKE_UID", camera_system)
        camera.raise_camera_warning()

    assert "FAKE_UID" in str(ww[0].message)
    assert "this is a test" in str(ww[0].message)


async def test_camera_warning_no_self():
    with pytest.warns(CameraWarning) as ww:
        warnings.warn("test", CameraWarning)

    assert " - " not in str(ww[0].message)


async def test_camera_warning_camera_system():
    class TestCameraSystem(CameraSystemTester):
        def warns_camera_warning(self):
            warnings.warn("this is a test", CameraWarning)

    with pytest.warns(CameraWarning) as ww:
        camera_system = TestCameraSystem(VirtualCamera)
        camera_system.warns_camera_warning()

    assert "CAMERA_SYSTEM - " in str(ww[0].message)


async def test_camera_exception_unknown():
    class Test:
        def warns_camera_warning(self):
            warnings.warn("this is a test", CameraWarning)

    with pytest.warns(CameraWarning) as ww:
        Test().warns_camera_warning()

    assert "UNKNOWN - " in str(ww[0].message)


@pytest.mark.skipif(
    sys.version_info < (3, 8),
    reason="Mocker fails with coroutines in PY<=37",
)
@pytest.mark.parametrize("postprocess", [True, False])
async def test_camera_post_process(postprocess, camera, mocker):
    ppi = mocker.patch.object(camera, "_post_process_internal")
    await camera.expose(0.1, postprocess=postprocess)

    if postprocess:
        ppi.assert_awaited()
    else:
        ppi.assert_not_awaited()


async def test_camera_post_process_fails(camera, mocker):
    mocker.patch.object(camera, "_post_process_internal", side_effect=ExposureError)
    with pytest.raises(ExposureError):
        await camera.expose(0.1, postprocess=True)


async def test_connect_parameters(camera, mocker):
    connect = mocker.spy(camera, "_connect_internal")

    await camera.connect(force=True)
    connect.assert_called_with(device="/dev/camera")

    # The arguments override the configuration, but do not change it.
    await camera.connect(force=True, device="/dev/other", speed=1)
    connect.assert_called_with(device="/dev/other", speed=1)
    assert camera.camera_params["connection"] == {"device": "/dev/camera"}


async def test_connect_events(camera, mocker):
    await camera.connect(force=True)

    mocker.patch.object(
        camera, "_connect_internal", side_effect=CameraConnectionError("no power")
    )
    with pytest.raises(CameraConnectionError, match="no power"):
        await camera.connect(force=True)
    assert camera.connected is False

    await asyncio.sleep(0.01)
    assert [event for event, _ in camera.events] == [
        CameraEvent.CAMERA_CONNECTED,
        CameraEvent.CAMERA_CONNECT_FAILED,
    ]
    assert camera.events[0][1] == {
        "uid": "DEV_12345",
        "name": "test_camera",
        "camera": camera,
    }


async def test_disconnect_events(camera, mocker):
    assert await camera.disconnect() is True

    mocker.patch.object(
        camera, "_disconnect_internal", side_effect=CameraConnectionError
    )
    with pytest.raises(CameraConnectionError, match="failed to disconnect"):
        await camera.disconnect()

    await asyncio.sleep(0.01)
    assert [event for event, _ in camera.events] == [
        CameraEvent.CAMERA_DISCONNECTED,
        CameraEvent.CAMERA_DISCONNECT_FAILED,
    ]


async def test_disconnect_connected(camera):
    await camera.disconnect()
    assert camera.connected is False

    await camera.connect()
    assert camera.connected is True


async def test_disconnect_fails_connected(camera, mocker):
    mocker.patch.object(
        camera, "_disconnect_internal", side_effect=CameraConnectionError
    )
    with pytest.raises(CameraConnectionError):
        await camera.disconnect()
    assert camera.connected is True


async def test_mismatching_uid(camera_system):
    with pytest.raises(CameraError, match="Mismatching UIDs"):
        VirtualCamera("A", camera_system, camera_params={"uid": "B"})


async def test_status_is_cached(camera):
    assert camera.status["temperature"] == 25

    camera.temperature = 10
    assert camera.status["temperature"] == 25
    assert camera.get_status(update=True)["temperature"] == 10
    assert camera.status["temperature"] == 10


async def test_status_fails(camera, mocker):
    mocker.patch.object(camera, "_status_internal", side_effect=OSError)
    assert camera.get_status(update=True) == {}


async def test_minimal_camera(camera_system):
    class MinimalCamera(BaseCamera):
        async def _connect_internal(self, **conn_params):
            pass

        async def _expose_internal(self, exposure, **kwargs):
            exposure.data = numpy.ones((2, 2), dtype=numpy.uint16)

    camera = await MinimalCamera("A", camera_system).connect()
    assert camera.name == "A"
    assert camera.status == {}

    exposure = await camera.expose(1)
    assert exposure.filename == "A-0001.fits"
    assert exposure.to_hdu()[0].header["CAMUID"] == "A"

    assert await camera.disconnect() is True


async def test_expose_events(camera, tmp_path):
    filename = tmp_path / "test.fits"
    await camera.expose(2, stack=2, write=True, filename=filename)
    await asyncio.sleep(0.01)

    flushing = CameraEvent.EXPOSURE_FLUSHING
    integrating = CameraEvent.EXPOSURE_INTEGRATING
    reading = CameraEvent.EXPOSURE_READING

    # The virtual camera emits flushing, a second integrating, and reading.
    assert [event for event, _ in camera.events] == [
        *[integrating, flushing, integrating, reading] * 2,
        CameraEvent.EXPOSURE_DONE,
        CameraEvent.EXPOSURE_POST_PROCESSING,
        CameraEvent.EXPOSURE_POST_PROCESS_DONE,
        CameraEvent.EXPOSURE_WRITING,
        CameraEvent.EXPOSURE_WRITTEN,
    ]

    basic = {"uid": "DEV_12345", "name": "test_camera", "camera": camera}
    payloads = [payload for _, payload in camera.events]
    for index, current_stack in [(0, 1), (4, 2)]:
        assert payloads[index] == {
            **basic,
            "exptime": 2,
            "remaining_time": 2,
            "image_type": "object",
            "n_stack": 2,
            "current_stack": current_stack,
        }
    assert payloads[8] == {
        **basic,
        "exptime_total": 4,
        "image_type": "object",
        "n_stack": 0,
        "current_stack": 0,
    }
    assert payloads[-1] == {**basic, "filename": os.path.realpath(filename)}


async def test_expose_fails(camera, mocker):
    mocker.patch.object(camera, "_expose_internal", side_effect=OSError("USB error"))
    with pytest.raises(ExposureError, match="USB error"):
        await camera.expose(1)

    await asyncio.sleep(0.01)
    event, payload = camera.events[-1]
    assert event == CameraEvent.EXPOSURE_FAILED
    assert payload["error"] == "USB error"


@pytest.mark.filterwarnings("ignore:Retrying after exposure")
async def test_expose_write_fails(camera, tmp_path):
    filename = tmp_path / "test.fits"
    filename.touch()

    with pytest.raises(ExposureError, match="Failed writing image to disk"):
        await camera.expose(1, write=True, filename=filename)
    assert filename.read_bytes() == b""

    await asyncio.sleep(0.01)
    event, payload = camera.events[-1]
    assert event == CameraEvent.EXPOSURE_WRITE_FAILED
    assert payload["name"] == "test_camera"
    assert payload["filename"] == os.path.realpath(filename)
    assert "already exists" in payload["error"]


async def test_expose_no_exptime(camera):
    exposure = await camera.expose(None)
    assert exposure.exptime == 0


async def test_expose_simultaneous_same_name(camera_system, tmp_path):
    # The names of the images do not include the camera.
    (tmp_path / "img-0001.fits").touch()
    namer = ImageNamer("img-{num:04d}.fits")
    cameras = [
        VirtualCamera(uid, camera_system, image_namer=namer) for uid in ["A", "B", "C"]
    ]
    namer.dirname = tmp_path  # VirtualCamera changes it.

    await asyncio.gather(*[camera.expose(0.1, write=True) for camera in cameras])
    assert sorted(path.name for path in tmp_path.glob("*")) == [
        f"img-{num:04d}.fits" for num in range(1, 5)
    ]


async def test_expose_extra_arguments(camera, mocker):
    expose = mocker.spy(camera, "_expose_internal")
    post_process = mocker.spy(camera, "_post_process_internal")

    exposure = await camera.expose(1, gain=5)

    expose.assert_called_once_with(exposure, gain=5)
    post_process.assert_called_once_with(exposure, gain=5)


async def test_expose_post_process_result(camera, mocker):
    other = Exposure(camera)
    mocker.patch.object(camera, "_post_process_internal", return_value=other)
    assert await camera.expose(1) is other


async def test_expose_filename_from_camera(camera, mocker, tmp_path):
    expose_internal = camera._expose_internal

    async def _expose(exposure, **kwargs):
        await expose_internal(exposure, **kwargs)
        exposure.filename = "from_camera.fits"

    mocker.patch.object(camera, "_expose_internal", _expose)

    assert (await camera.expose(1)).filename == "from_camera.fits"
    assert (await camera.expose(1, filename="mine.fits")).filename == "mine.fits"


async def test_expose_fits_model(camera):
    model = FITSModel([Extension(name="PRIMARY")])
    exposure = await camera.expose(1, fits_model=model)

    assert "CAMNAME" not in exposure.to_hdu()[0].header


@pytest.mark.parametrize(
    ("function", "expected"),
    [(numpy.median, 20), (numpy.mean, 40), (numpy.sum, 120)],
)
async def test_expose_stack_function(camera, mocker, function, expected):
    values = iter([10, 20, 90])

    async def _expose(exposure, **kwargs):
        exposure.data = numpy.full((3, 3), next(values), dtype=numpy.uint16)

    mocker.patch.object(camera, "_expose_internal", _expose)
    exposure = await camera.expose(1, stack=3, stack_function=function)

    assert numpy.array_equal(exposure.data, numpy.full((3, 3), expected))
    assert exposure.exptime == 1
    assert exposure.exptime_n == 3
    assert exposure.to_hdu()[0].header["STACKFUN"] == function.__name__


async def test_expose_num(camera):
    exposure = await camera.expose(1, num=15)
    assert os.path.basename(exposure.filename) == "test_camera-0015.fits"


async def test_expose_num_zero(camera):
    exposure = await camera.expose(1, num=0)
    assert os.path.basename(exposure.filename) == "test_camera-0000.fits"


async def test_default_image_namer_sequence(camera_system):
    names = []
    for uid in ["A", "B"]:
        camera = await camera_system.add_camera(uid=uid)
        exposure = await camera.expose(1)
        names.append(os.path.basename(exposure.filename))

    assert names == ["A-0001.fits", "B-0001.fits"]


async def test_default_image_namer_dirname(camera_system, tmp_path, monkeypatch):
    class Camera(VirtualCamera):
        image_namer = ImageNamer()

    cameras = [Camera(uid, camera_system) for uid in ["A", "B"]]
    Camera.image_namer.dirname = f"{tmp_path}/{{camera.name}}"

    exposure = await cameras[0].expose(1)
    assert exposure.filename == str(tmp_path / "A" / "A-0001.fits")


@pytest.mark.parametrize("overwrite", [True, False])
@pytest.mark.parametrize(
    "dirname, basename, expected",
    [
        # Different names. Each camera has its own sequence.
        ("", "{camera.name}-{num}.fits", ["A-1", "B-1", "A-2", "B-2"]),
        # The names are the same. The images must not collide.
        ("", "img-{num}.fits", ["img-1", "img-2", "img-3", "img-4"]),
        # Same names but different directories.
        (
            "/{camera.name}",
            "img-{num}.fits",
            ["A/img-1", "B/img-1"] + ["A/img-2", "B/img-2"],
        ),
    ],
)
def test_shared_image_namer(
    camera_system, tmp_path, overwrite, dirname, basename, expected
):
    namer = ImageNamer(basename, dirname=f"{tmp_path}{dirname}", overwrite=overwrite)
    cameras = [
        VirtualCamera(uid, camera_system, image_namer=namer) for uid in ["A", "B"]
    ]
    namer.dirname = f"{tmp_path}{dirname}"  # VirtualCamera changes it.

    # The images are not written, as if the cameras were still exposing.
    names = [namer(camera) for camera in cameras * 2]
    assert names == [tmp_path / f"{name}.fits" for name in expected]
