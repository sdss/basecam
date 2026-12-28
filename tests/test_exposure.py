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
import warnings

import numpy
import pytest
from astropy.io import fits
from astropy.io.fits import BinTableHDU, ImageHDU
from astropy.table import Table

from sdsstools.time import get_sjd

import basecam
from basecam import exposure as exposure_module
from basecam.exceptions import ExposureError
from basecam.exposure import Exposure, ImageNamer, _move_scale_cards
from basecam.models import (
    Extension,
    FITSModel,
    HeaderModel,
    basic_fits_model,
    basic_fz_fits_model,
    basic_header_model,
)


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


def test_exposure_extra_hdu_first(exposure):
    exposure.add_hdu(ImageHDU(numpy.ones((3, 3))), index=0)
    assert exposure.to_hdu()[0].data.shape == (3, 3)


async def test_exposure_extra_table_first(exposure, tmp_path):
    # A table cannot be the primary HDU, so astropy adds an empty one before it.
    exposure.fits_model = basic_fits_model
    exposure.add_hdu(BinTableHDU(Table({"a": [1, 2]}), name="TABLE"), index=0)
    await exposure.write(tmp_path / "test.fits")

    with fits.open(tmp_path / "test.fits") as hdul:
        assert [hdu.data is None for hdu in hdul] == [True, False, False]
        assert hdul[1].name == "TABLE"
        assert numpy.array_equal(hdul[2].data, exposure.data)
        assert hdul[2].header["CAMNAME"] == "test_camera"


def test_exposure_extra_hdu_invalid(exposure):
    with pytest.raises(AssertionError, match="invalid HDU type"):
        exposure.add_hdu(numpy.zeros((3, 3)))


async def test_exposure_write_headers(exposure, tmp_path):
    exposure.fits_model = basic_fits_model
    exposure.exptime_n = 3.0
    exposure.stack = 3
    exposure.stack_function = numpy.median
    exposure.obstime = "2026-01-02 03:04:05"

    hdulist = await exposure.write(tmp_path / "test.fits")
    assert isinstance(hdulist, fits.HDUList)

    with fits.open(tmp_path / "test.fits", checksum=True) as hdul:
        assert len(hdul) == 1
        assert numpy.array_equal(hdul[0].data, exposure.data)

        header = hdul[0].header
        expected = {
            "VCAM": "0.1.0",
            "BASECAMV": basecam.__version__,
            "CAMNAME": "test_camera",
            "CAMUID": "DEV_12345",
            "IMAGETYP": "object",
            "EXPTIME": 1.0,
            "EXPTIMEN": 3.0,
            "STACK": 3,
            "STACKFUN": "median",
            "TIMESYS": "TAI",
            "DATE-OBS": "2026-01-02T03:04:42.000",
        }
        assert {key: header[key] for key in expected} == expected
        assert "CHECKSUM" in header
        assert "DATASUM" in header


async def test_exposure_write_no_checksum(exposure, tmp_path):
    await exposure.write(tmp_path / "test.fits", checksum=False)
    assert "CHECKSUM" not in fits.getheader(tmp_path / "test.fits")


async def test_exposure_write_basic_fz(exposure, tmp_path):
    exposure.fits_model = basic_fz_fits_model
    exposure.data = numpy.arange(10000, dtype=numpy.uint16).reshape(100, 100) + 40000
    await exposure.write(tmp_path / "test.fits.fz")

    with fits.open(tmp_path / "test.fits.fz") as hdul:
        # BSCALE and BZERO must be the last ones for some software to read the image.
        # Check it before accessing the data, which removes them in astropy 6. Some
        # versions also add blank cards.
        header = hdul[1].header
        assert [keyword for keyword in header if keyword][-2:] == ["BSCALE", "BZERO"]
        assert (header["BSCALE"], header["BZERO"]) == (1, 2**15)

        assert len(hdul) == 2
        assert hdul[0].data is None
        assert numpy.array_equal(hdul[1].data, exposure.data)

    with fits.open(tmp_path / "test.fits.fz", disable_image_compression=True) as hdul:
        assert hdul[1].header["ZCMPTYPE"] == "RICE_1"


async def test_exposure_write_compressed_checksum(exposure, tmp_path):
    exposure.fits_model = basic_fz_fits_model
    await exposure.write(tmp_path / "test.fits.fz", checksum=True)

    with fits.open(tmp_path / "test.fits.fz", disable_image_compression=True) as hdul:
        assert "CHECKSUM" in hdul[1].header
        assert "DATASUM" in hdul[1].header
        keywords = [keyword for keyword in hdul[1].header if keyword]
        assert keywords[-2:] == ["BSCALE", "BZERO"]

    # Astropy emits a warning if the checksums are not valid.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with fits.open(
            tmp_path / "test.fits.fz", checksum=True, disable_image_compression=True
        ) as hdul:
            assert hdul[1].data is not None


async def test_exposure_write_compressed_concurrent(camera, tmp_path):
    # Images from several cameras are written at the same time in different threads.
    # This must not change how astropy opens compressed images.
    data = numpy.arange(10000, dtype=numpy.uint16).reshape(100, 100) + 40000
    paths = [tmp_path / f"test-{ii}.fits.fz" for ii in range(50)]

    exposures = []
    for _ in paths:
        exposure = Exposure(camera, data=data, fits_model=basic_fz_fits_model)
        exposure.exptime = 1.0
        exposures.append(exposure)

    await asyncio.gather(*[exp.write(path) for exp, path in zip(exposures, paths)])

    for path in paths:
        with fits.open(path) as hdul:
            assert isinstance(hdul[1], fits.CompImageHDU)
            assert numpy.array_equal(hdul[1].data, data)


def test_move_scale_cards():
    def to_bytes(cards):
        return b"".join(card.ljust(80).encode() for card in cards)

    header = to_bytes(
        [
            "SIMPLE  =                    T",
            "BZERO   =                32768",
            "BSCALE  =                    1",
            "EXPTIME =                  1.0",
            "COMMENT A comment",
            "",
            "END",
            "",
        ]
    )
    expected = to_bytes(
        [
            "SIMPLE  =                    T",
            "EXPTIME =                  1.0",
            "BSCALE  =                    1",
            "BZERO   =                32768",
            "COMMENT A comment",
            "",
            "END",
            "",
        ]
    )

    assert _move_scale_cards(header) == expected
    assert _move_scale_cards(expected) == expected

    # Not a FITS header.
    assert _move_scale_cards(b"something else") == b"something else"


async def test_exposure_write_context(exposure, tmp_path):
    exposure.fits_model = FITSModel(
        [Extension(header_model=HeaderModel([("OBSERVER", "{observer}")]))]
    )
    await exposure.write(tmp_path / "test.fits", context={"observer": "Someone"})
    assert fits.getheader(tmp_path / "test.fits")["OBSERVER"] == "Someone"


async def test_exposure_write_nan_card(exposure, tmp_path):
    exposure.fits_model = FITSModel(
        [Extension(header_model=HeaderModel([("CCDTEMP", "{temperature}")]))]
    )
    context = {"temperature": float("nan")}
    await exposure.write(tmp_path / "test.fits", context=context, retry=False)
    assert fits.getheader(tmp_path / "test.fits")["CCDTEMP"] == "nan"


def test_image_namer_camera_and_date(camera, tmp_path):
    image_namer = ImageNamer(
        "{camera.uid}-{num:04d}.fits",
        dirname=f"{tmp_path}/{{camera.name}}/{{date.scale}}",
        camera=camera,
    )
    assert image_namer() == tmp_path / "test_camera/utc/DEV_12345-0001.fits"


def test_image_namer_no_update(tmp_path):
    image_namer = ImageNamer("test-{num:04d}.fits", dirname=tmp_path)
    for _ in range(2):
        assert image_namer(update_num=False) == tmp_path / "test-0001.fits"


def test_image_namer_num(tmp_path):
    image_namer = ImageNamer("test-{num:04d}.fits", dirname=tmp_path)

    assert image_namer(num=20) == tmp_path / "test-0020.fits"
    assert image_namer() == tmp_path / "test-0021.fits"


def test_image_namer_no_reset_sequence(tmp_path):
    image_namer = ImageNamer(
        "test-{num:04d}.fits", dirname=tmp_path / "a", reset_sequence=False
    )
    assert image_namer() == tmp_path / "a/test-0001.fits"

    image_namer.dirname = tmp_path / "b"
    assert image_namer() == tmp_path / "b/test-0002.fits"


def test_image_namer_change_basename(tmp_path):
    image_namer = ImageNamer("test-{num:04d}.fits", dirname=tmp_path)
    image_namer.basename = "other-{num:02d}.fits"
    assert image_namer() == tmp_path / "other-01.fits"


def test_image_namer_no_num():
    with pytest.raises(AssertionError, match="invalid basename"):
        ImageNamer("test.fits")


def test_image_namer_num_no_format(camera, tmp_path):
    # This is one of the examples in the documentation of the class.
    image_namer = ImageNamer("{camera.name}-{num}.fits", dirname=tmp_path)
    assert image_namer(camera) == tmp_path / "test_camera-1.fits"

    (tmp_path / "test_camera-12.fits").touch()
    assert image_namer(camera) == tmp_path / "test_camera-13.fits"


def test_image_namer_placeholder_after_num(camera, tmp_path):
    image_namer = ImageNamer("img-{num:04d}-{camera.name}.fits", dirname=tmp_path)
    assert image_namer(camera) == tmp_path / "img-0001-test_camera.fits"

    (tmp_path / "img-0004-test_camera.fits").touch()
    (tmp_path / "img-0007-other.fits").touch()
    assert image_namer(camera) == tmp_path / "img-0005-test_camera.fits"


def test_image_namer_call_camera_dirname(camera, tmp_path):
    image_namer = ImageNamer(dirname=f"{tmp_path}/{{camera.name}}")
    expected = tmp_path / "test_camera" / "test_camera-0001.fits"
    assert image_namer(camera=camera) == expected


def test_image_namer_similar_names(tmp_path):
    (tmp_path / "bgfa1-0009.fits").touch()
    image_namer = ImageNamer("gfa1-{num:04d}.fits", dirname=tmp_path)
    assert image_namer() == tmp_path / "gfa1-0001.fits"


def test_image_namer_not_written(tmp_path):
    (tmp_path / "test-0003.fits").touch()
    image_namer = ImageNamer("test-{num:04d}.fits", dirname=tmp_path)

    # The numbers are not repeated even if the images have not been written yet.
    names = [image_namer().name for _ in range(3)]
    assert names == ["test-0004.fits", "test-0005.fits", "test-0006.fits"]

    # The files have a larger number, for example if they come from another process.
    (tmp_path / "test-0010.fits").touch()
    assert image_namer() == tmp_path / "test-0011.fits"

    # The sequence starts again in a new directory.
    image_namer.dirname = tmp_path / "other"
    assert image_namer() == tmp_path / "other" / "test-0001.fits"


def test_image_namer_compressed_files(tmp_path):
    # Images that were compressed after writing them are part of the sequence.
    (tmp_path / "test-0003.fits.gz").touch()
    image_namer = ImageNamer("test-{num:04d}.fits", dirname=tmp_path)
    assert image_namer() == tmp_path / "test-0004.fits"


def test_image_namer_special_characters(tmp_path):
    (tmp_path / "test+a-0003.fits").touch()
    (tmp_path / "test+a-0009xfits").touch()
    image_namer = ImageNamer("test+a-{num:04d}.fits", dirname=tmp_path)
    assert image_namer() == tmp_path / "test+a-0004.fits"


def test_image_namer_repeated_num(tmp_path):
    (tmp_path / "test-2-0002.fits").touch()
    image_namer = ImageNamer("test-{num}-{num:04d}.fits", dirname=tmp_path)
    assert image_namer() == tmp_path / "test-3-0003.fits"


def test_image_namer_file_without_num(tmp_path):
    (tmp_path / "test-.fits").touch()
    image_namer = ImageNamer("test-{num:04d}.fits", dirname=tmp_path)
    assert image_namer() == tmp_path / "test-0001.fits"
