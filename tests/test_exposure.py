#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# @Author: José Sánchez-Gallego (gallegoj@uw.edu)
# @Date: 2020-01-12
# @Filename: test_exposure.py
# @License: BSD 3-clause (http://www.opensource.org/licenses/BSD-3-Clause)

import asyncio
import os
import shutil
import threading

import numpy
import pytest
from astropy.io import fits
from astropy.io.fits import BinTableHDU
from astropy.table import Table

from sdsstools.time import get_sjd

from basecam import exposure as exposure_module
from basecam.exceptions import ExposureError
from basecam.exposure import ImageNamer
from basecam.models import Extension, FITSModel, basic_header_model


def test_exposure_no_model(exposure):
    exposure.fits_model = None
    hdulist = exposure.to_hdu()

    assert len(hdulist) == 1
    assert hdulist[0].data is not None
    assert "IMAGETYP" not in hdulist[0].header


@pytest.mark.asyncio
async def test_exposure_write(exposure, tmp_path):
    test_filename = tmp_path / "test.fits"
    assert not test_filename.exists()

    exposure.filename = str(test_filename)
    await exposure.write()
    assert test_filename.exists()

    test_filename2 = tmp_path / "test2.fits"
    await exposure.write(filename=test_filename2)
    assert test_filename2.exists()


@pytest.mark.asyncio
async def test_exposure_write_fails(exposure):
    exposure.filename = None

    with pytest.raises(ExposureError):
        await exposure.write()


async def test_exposure_write_compressed(exposure, tmp_path):
    data = numpy.arange(10000, dtype=numpy.uint16).reshape(100, 100) + 30000

    exposure.data = data
    exposure.fits_model = FITSModel(
        [Extension(header_model=basic_header_model, compressed="RICE_1", name="RAW")]
    )
    await exposure.write(tmp_path / "test.fits")

    with fits.open(tmp_path / "test.fits") as hdul:
        assert hdul["RAW"].data.dtype == numpy.uint16
        assert numpy.array_equal(hdul["RAW"].data, data)
        assert hdul["RAW"].header["IMAGETYP"] == "object"


async def test_exposure_write_gzip(exposure, tmp_path):
    filename = tmp_path / "test.fits.gz"

    for value in [1, 2]:  # Compressed files are always overwritten.
        exposure.data[:] = value
        await exposure.write(filename)

        assert filename.read_bytes()[:2] == b"\x1f\x8b"
        assert (fits.getdata(filename) == value).all()

    assert os.listdir(tmp_path) == ["test.fits.gz"]


async def test_exposure_write_overwrite(exposure, tmp_path):
    filename = tmp_path / "test.fits"
    await exposure.write(filename)

    exposure.data[:] = 5

    with pytest.raises(ExposureError, match="already exists"):
        await exposure.write(filename, retry=False)
    assert (fits.getdata(filename) == 0).all()

    await exposure.write(filename, overwrite=True)
    assert (fits.getdata(filename) == 5).all()

    assert os.listdir(tmp_path) == ["test.fits"]


async def test_exposure_write_does_not_block(exposure, tmp_path, mocker):
    threads = []

    def record(func):
        def wrapper(*args, **kwargs):
            threads.append(threading.current_thread())
            return func(*args, **kwargs)

        return wrapper

    for name in ["_write_hdulist", "_copy_to_destination"]:
        func = getattr(exposure_module, name)
        mocker.patch.object(exposure_module, name, record(func))

    await exposure.write(tmp_path / "test.fits")

    assert len(threads) == 2
    assert threading.main_thread() not in threads


async def test_exposure_write_simultaneous(exposure, tmp_path, mocker):
    # Each copy waits for the other one to start. It fails if they are sequential.
    barrier = threading.Barrier(2, timeout=5)
    copyfile = shutil.copyfile

    def copy(*args):
        barrier.wait()
        return copyfile(*args)

    mocker.patch.object(exposure_module.shutil, "copyfile", copy)

    await asyncio.gather(
        *[exposure.write(tmp_path / f"{ii}.fits", retry=False) for ii in range(2)]
    )
    assert sorted(os.listdir(tmp_path)) == ["0.fits", "1.fits"]


async def test_exposure_write_not_visible_until_complete(exposure, tmp_path, mocker):
    filename = tmp_path / "test.fits"
    copyfile = shutil.copyfile

    def copy(*args):
        copyfile(*args)
        assert not filename.exists()

    copy_mock = mocker.patch.object(
        exposure_module.shutil, "copyfile", side_effect=copy
    )

    await exposure.write(filename, retry=False)

    copy_mock.assert_called_once()
    assert filename.exists()


async def test_exposure_write_permissions(exposure, tmp_path):
    umask = os.umask(0o002)
    try:
        await exposure.write(tmp_path / "test.fits")
    finally:
        os.umask(umask)

    assert (tmp_path / "test.fits").stat().st_mode & 0o777 == 0o664


async def test_exposure_write_retry(exposure, tmp_path, mocker):
    copyfile = shutil.copyfile

    def fail_once(src, dst):
        if copy_mock.call_count == 1:
            open(dst, "w").close()  # An incomplete file.
            raise OSError("NFS error")
        return copyfile(src, dst)

    copy_mock = mocker.patch.object(
        exposure_module.shutil,
        "copyfile",
        side_effect=fail_once,
    )

    with pytest.warns(UserWarning, match="NFS error"):
        await exposure.write(tmp_path / "test.fits")

    assert os.listdir(tmp_path) == ["test.fits"]
    assert fits.getdata(tmp_path / "test.fits").shape == (10, 10)


async def test_exposure_write_copy_fails(exposure, tmp_path, mocker):
    mocker.patch.object(
        exposure_module.os,
        "replace",
        side_effect=OSError("NFS error"),
    )

    with pytest.raises(ExposureError, match="NFS error"):
        await exposure.write(tmp_path / "test.fits", retry=False)

    assert os.listdir(tmp_path) == []


async def test_exposure_write_logs_times(exposure, tmp_path, mocker):
    log = mocker.patch.object(exposure.camera.logger, "info")
    await exposure.write(tmp_path / "test.fits")

    log.assert_called_once()
    assert "Image test.fits prepared in" in log.call_args.args[0]


def test_obstime_fails(exposure):
    with pytest.raises(ExposureError):
        exposure.obstime = 12345


def test_obstime_str(exposure):
    test_date = "2019-01-01 00:00:00.000"
    exposure.obstime = test_date

    # The setter converts the string to a Time, but ty uses the assigned type.
    assert exposure.obstime.utc.iso == test_date  # ty: ignore[missing-attribute]


@pytest.mark.parametrize("index", [None, 1])
def test_exposure_extra_hdu(exposure, index):
    extra_hdu = BinTableHDU(Table(rows=[[1, 2, 3]], names=["a", "b", "c"]))
    exposure.add_hdu(extra_hdu, index=index)

    hdulist = exposure.to_hdu()
    assert len(hdulist) == 2

    hdu_index = 1 if index is None else index
    assert isinstance(hdulist[hdu_index], BinTableHDU)


def test_image_namer(tmp_path):
    image_namer = ImageNamer("test_{num:04d}.fits", dirname=tmp_path)

    assert image_namer() == tmp_path / "test_0001.fits"
    assert image_namer._last_num == 1


def test_image_namer_sjd(tmp_path, monkeypatch):
    monkeypatch.setenv("OBSERVATORY", "APO")

    image_namer = ImageNamer("test_{num:04d}.fits", dirname=str(tmp_path) + "/{sjd}")
    sjd = get_sjd("APO")

    assert image_namer() == tmp_path / f"{sjd}/test_0001.fits"
    assert image_namer._last_num == 1


def test_image_namer_overwrite(tmp_path):
    (tmp_path / "test_0001.fits").touch()

    image_namer = ImageNamer("test_{num:04d}.fits", dirname=tmp_path, overwrite=True)

    assert image_namer() == tmp_path / "test_0001.fits"
    assert image_namer._last_num == 1


def test_image_namer_files_exist(tmp_path):
    (tmp_path / "test_0001.fits").touch()
    (tmp_path / "test_0004.fits").touch()

    image_namer = ImageNamer("test_{num:04d}.fits", dirname=tmp_path)

    assert image_namer() == tmp_path / "test_0005.fits"
    assert image_namer._last_num == 5


@pytest.mark.asyncio
async def test_image_name_non_existent_directory(exposure, tmp_path):
    test_filename = tmp_path / "test_dir/another_dir/test.fits"
    assert not test_filename.exists()

    exposure.filename = str(test_filename)
    await exposure.write()
    assert test_filename.exists()


def test_image_namer_files_exist_fz(camera, tmp_path):
    (tmp_path / "test_camera_0001.fits.fz").touch()

    image_namer = ImageNamer("{camera.name}_{num:04d}.fits.fz", dirname=tmp_path)

    assert image_namer(camera=camera) == tmp_path / "test_camera_0002.fits.fz"
    assert image_namer._last_num == 2


def test_image_name_dirname_changes(camera, tmp_path):
    image_namer = ImageNamer(
        "{camera.name}_{num:04d}.fits.fz",
        dirname=tmp_path,
        overwrite=True,
    )

    image_namer._last_num = 5

    assert image_namer(camera=camera) == tmp_path / "test_camera_0006.fits.fz"
    assert image_namer._previous_dirname is not None

    image_namer._previous_dirname = "/home/test"
    assert image_namer(camera=camera) == tmp_path / "test_camera_0001.fits.fz"
