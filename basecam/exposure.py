#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# @Author: José Sánchez-Gallego (gallegoj@uw.edu)
# @Date: 2020-01-10
# @Filename: exposure.py
# @License: BSD 3-clause (http://www.opensource.org/licenses/BSD-3-Clause)

from __future__ import annotations

import asyncio
import functools
import os
import pathlib
import re
import shutil
import tempfile
import uuid
import warnings
from time import perf_counter

from typing import Callable, List, Optional, Tuple, Union

import astropy
import astropy.io.fits as fits
import astropy.time
import astropy.wcs
import numpy
from astropy.io.fits import BinTableHDU, HDUList, ImageHDU

from sdsstools.time import get_sjd

import basecam.camera
import basecam.models
from basecam.exceptions import ExposureError

from .utils import gzip_async


__all__ = ["Exposure", "ImageNamer"]


def _move_scale_cards(header: bytes) -> bytes:
    """Moves ``BSCALE`` and ``BZERO`` to the end of a header, as stored in a file.

    The cards are placed after the last one that is not blank or a commentary. The
    size of the header does not change. Neither does its checksum, which is a sum of
    4-byte words and does not depend on the order of the 80-byte cards.
    """

    cards = [header[ii : ii + 80] for ii in range(0, len(header), 80)]
    end = next((ii for ii, card in enumerate(cards) if card.rstrip() == b"END"), None)
    if end is None:
        return header

    scale = [
        card
        for keyword in (b"BSCALE  ", b"BZERO   ")
        for card in cards[:end]
        if card.startswith(keyword)
    ]
    others = [card for card in cards[:end] if card not in scale]

    last = len(others)
    while last > 0 and others[last - 1][:8].strip() in (b"", b"COMMENT", b"HISTORY"):
        last -= 1

    return b"".join(others[:last] + scale + others[last:] + cards[end:])


def _write_hdulist(hdulist: HDUList, path: str, checksum: bool = True):
    """Writes an HDU list to a (local) file and fixes the compressed headers."""

    hdulist.writeto(path, checksum=checksum)

    # Some software needs BSCALE and BZERO to be the last keywords. Change the file
    # directly instead of opening it with astropy in update mode, which since version 7
    # does not change the order in compressed images and removes their checksums. Using
    # disable_image_compression would prevent that, but in astropy 6 it is not
    # thread-safe and can disable the decompression of images in the entire process.
    with fits.open(path) as written:
        infos = [hdu.fileinfo() for hdu in written]

    with open(path, "r+b") as file:
        for info in infos:
            file.seek(info["hdrLoc"])
            header = file.read(info["datLoc"] - info["hdrLoc"])
            new_header = _move_scale_cards(header)
            if new_header != header:
                file.seek(info["hdrLoc"])
                file.write(new_header)


def _check_overwrite(filename: str, overwrite: bool):
    """Raises an error if the file exists and it should not be overwritten."""

    # Compressed files have always been overwritten.
    if not overwrite and not filename.endswith(".gz") and os.path.exists(filename):
        raise OSError(f"File {filename!r} already exists.")


def _copy_to_destination(path: str, filename: str, overwrite: bool = False):
    """Copies a file to its final location, where it appears already complete."""

    dirname = os.path.realpath(os.path.dirname(filename))
    os.makedirs(dirname, exist_ok=True)

    # The temporary file must be in the same directory for the renaming to be atomic.
    # Do not use the name of the image, which could match the pattern of an image namer.
    tmp_path = os.path.join(dirname, f".{uuid.uuid4().hex}.tmp")

    try:
        # copyfile() does not copy the permissions. As for any new file, those
        # depend on the umask and the directory.
        shutil.copyfile(path, tmp_path)
        _check_overwrite(filename, overwrite)
        os.replace(tmp_path, os.path.join(dirname, os.path.basename(filename)))
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


class Exposure(object):
    """Exposure class. Represents an exposure data and its metadata.

    An `.Exposure` is defined by the raw image taken by the camera, a series
    of attributes that define the exposure (exposure time, shutter, etc.) and
    a data model that is used to generate the FITS file for the exposure.

    Parameters
    ----------
    camera
        The instance of a subclass of `.BaseCamera` that took this exposure.
    filename
        The filename of the FITS image generated.
    data
        The exposure raw data, as a 2D array.
    fits_model
        The `model <.FITSModel>` to create the FITS image. If `None`, a single
        extension with a basic header will be used.
    wcs
        The WCS object describing the astrometry of this exposure.

    Attributes
    ----------
    image_type
        The type of image, one of ``bias``, ``flat``, ``dark``, ``object``.
    exptime : float
        The exposure time, in seconds, of a single integration.
    exptime_n : float
        The total exposure time, in seconds. If the image is stacked, this is
        the total time, i.e., the sum of the exposure time of each stacked
        image.
    stack : int
        Number of exposures stacked.
    stack_function
        Name of the function used for stacking.
    filename
        The path where to write the image.
    wcs : ~astropy.wcs.WCS
        The WCS object describing the astrometry of this exposure.
    """

    def __init__(
        self,
        camera: basecam.camera.BaseCamera,
        filename: Optional[str] = None,
        data: Optional[numpy.ndarray] = None,
        fits_model: Optional[basecam.models.FITSModel] = None,
        wcs: Optional[astropy.wcs.WCS] = None,
    ):
        self.camera = camera
        self.data = data
        self.fits_model = fits_model.copy() if fits_model else None
        self.filename = filename

        self._obstime: astropy.time.Time = astropy.time.Time.now()

        self.exptime: Optional[float] = None
        self.exptime_n: Optional[float] = None
        self.stack: int = 1
        self.stack_function: Optional[Callable[..., numpy.ndarray]] = None
        self.image_type: Optional[str] = None

        self._extra_hdus: List[Tuple[Union[BinTableHDU, ImageHDU], Optional[int]]] = []

        self.wcs = wcs

    @property
    def obstime(self) -> astropy.time.Time:
        """The time at the beginning of the observation.

        It must be an `astropy.time.Time` object or a datetime in ISO
        format; in the latter case, UTC scale is assumed.
        """

        return self._obstime

    @obstime.setter
    def obstime(self, value: astropy.time.Time):
        if isinstance(value, astropy.time.Time):
            self._obstime = value
        elif isinstance(value, str):
            self._obstime = astropy.time.Time(value, format="iso", scale="utc")
        else:
            raise ExposureError(f"invalid obstime {value}")

    def add_hdu(self, hdu: Union[BinTableHDU, ImageHDU], index: Optional[int] = None):
        """Adds an HDU to the list of extensions.

        Parameters
        ----------
        hdu
            The `~astropy.io.fits.BinTableHDU` or `~astropy.io.fits.ImageHDU` HDU to
            append.
        index
            The index where the extension will be added. Extra HDUs are inserted in
            order after the FITS model has been generated. ``index=None`` appends the
            new HDU at the end of the list. Note that ``astropy.io.fits`` may change
            the final order of the extensions to ensure that a primary HDU remains
            as the first HDU.
        """

        assert isinstance(hdu, (BinTableHDU, ImageHDU)), "invalid HDU type"

        self._extra_hdus.append((hdu, index))

    def to_hdu(self, context={}) -> HDUList:
        """Return an `~astropy.io.fits.HDUList` for the image.

        Parameters
        ----------
        context
            A dictionary of arguments used to evaluate the FITS model.

        Returns
        -------
        hdulist
            A list of HDUs in which the FITS data model has been evaluated
            for this exposure.
        """

        fits_model = self.fits_model or basecam.models.FITSModel()

        hdulist = fits_model.to_hdu(self, context=context)
        for hdu, index in self._extra_hdus:
            if index is not None:
                hdulist.insert(index, hdu)
            else:
                hdulist.append(hdu)

        return hdulist

    async def write(
        self,
        filename: Optional[str] = None,
        context={},
        overwrite=False,
        checksum=True,
        retry=True,
    ) -> HDUList:
        """Writes the image to disk.

        The file is prepared in a local temporary directory (which can be changed with
        the environment variable ``TMPDIR``) and then copied to its destination. This
        is faster when the destination is a network volume, and the image is never
        visible there until it is complete.

        Parameters
        ----------
        filename
            The path where to write the file. If not provided, uses
            ``Exposure.filename``.
        context
            A dictionary of arguments used to evaluate the FITS model.
        overwrite
            Whether to overwrite the image if it exists.
        checksum
            When `True` adds both ``DATASUM`` and ``CHECKSUM`` cards to the
            headers of all HDUs written to the file.
        retry
            If `True` and the image fails to write, tries again. This can be
            useful when writing to network volumen where failures are more
            frequent.

        Returns
        -------
        hdulist
            A list of HDUs in which the FITS data model has been evaluated
            for this exposure.
        """

        filename = filename or self.filename
        if not filename:
            raise ExposureError("filename not set.")

        filename = str(filename)

        hdulist = self.to_hdu(context=context)

        for ntry in range(2):
            try:
                await self._write_internal(hdulist, filename, overwrite, checksum)
                break
            except Exception as err:
                if ntry == 0 and retry is True:
                    warnings.warn(
                        f"Retrying after exposure writing failed with error: {err}"
                    )
                    continue
                else:
                    raise ExposureError(f"Failed writing exposure to disk: {err}")

        return hdulist

    async def _write_internal(
        self,
        hdulist: HDUList,
        filename: str,
        overwrite: bool,
        checksum: bool,
    ):
        """Prepares the file in a local directory and copies it to its destination."""

        loop = asyncio.get_running_loop()

        _check_overwrite(filename, overwrite)

        with tempfile.TemporaryDirectory(prefix="basecam-") as tmp_dir:
            t0 = perf_counter()

            # Astropy compresses with gzip -9 which takes forever.
            # Instead we compress manually with -1, which is still pretty good.
            is_gzip = filename.endswith(".gz")
            basename = os.path.basename(filename)
            tmp_path = os.path.join(tmp_dir, basename[:-3] if is_gzip else basename)

            write_partial = functools.partial(
                _write_hdulist,
                hdulist,
                tmp_path,
                checksum=checksum,
            )
            await loop.run_in_executor(None, write_partial)

            if is_gzip:
                await gzip_async(tmp_path, complevel=1)
                tmp_path += ".gz"

            t1 = perf_counter()

            copy_partial = functools.partial(
                _copy_to_destination,
                tmp_path,
                filename,
                overwrite=overwrite,
            )
            await loop.run_in_executor(None, copy_partial)

            t2 = perf_counter()

        logger = getattr(self.camera, "logger", None)
        if logger:
            logger.info(
                f"Image {basename} prepared in {t1 - t0:.3f} s "
                f"and copied in {t2 - t1:.3f} s."
            )


class ImageNamer(object):
    """Creates a new sequential filename for an image.

    Parameters
    ----------
    basename
        The basename of the image filenames. Must contain a placeholder
        ``num`` in the place where to insert the sequence number. For example,
        ``'test-{num:04d}.fits'`` will produce image names ``test-0001.fits``,
        ``test-0002.fits``, etc. It's also possible to use placeholders for
        camera values, e.g. ``{camera.name}-{num}.fits``. If several cameras use
        the same image namer, each one has its own sequence unless their images
        have the same names.
    dirname
        The directory for the images. Can include an expression based on the
        ``date`` substitution which is a `~astropy.time.Time.now` object. For
        example: ``dirname='/data/{camera.uid}/{int(date.mjd)}'``.
    overwrite
        If `True`, the sequence will start at 1 regardless of the existing
        images. If `False`, the first element in the sequence will be selected
        to avoid colliding with any image already existing in the directory.
    camera
        A `.BaseCamera` instance. It can also be passed when calling the
        instance.
    reset_sequence
        Resets the sequence number when the directory changes (for example when
        the MJD rolls over).

    Examples
    --------
    >>> namer = ImageNamer('{camera.name}-{num:04d}.fits', dirname='testdir')
    >>> namer(camera=camera)
    PosixPath('testdir/my_camera-0001.fits')
    >>> namer(camera=camera)
    PosixPath('testdir/my_camera-0002.fits')
    """

    # The placeholder for the sequence number, with or without a format.
    _NUM_REGEX = re.compile(r"\{num(?:[!:][^{}]*)?\}")

    def __init__(
        self,
        basename: str = "{camera.name}-{num:04d}.fits",
        dirname: str = ".",
        overwrite: bool = False,
        camera: Optional[basecam.camera.BaseCamera] = None,
        reset_sequence: bool = True,
    ):
        num_match = self._NUM_REGEX.search(basename, 1)
        assert num_match and num_match.end() < len(basename), "invalid basename."

        self._basename: str
        self.basename = basename

        self.dirname: Union[pathlib.Path, str] = pathlib.Path(dirname)
        self.overwrite: bool = overwrite

        # Last number and directory of the current sequence, and of all the others.
        self._last_num: int = 0
        self._previous_dirname: str | None = None

        self._sequence: tuple[str, str | None] | None = None
        self._sequences: dict[tuple[str, str | None], tuple[int, str | None]] = {}

        self._reset_sequence = reset_sequence

        self.camera = camera

    @property
    def basename(self) -> str:
        """The image name pattern."""
        return self._basename

    @basename.setter
    def basename(self, value: str):
        """Sets the basename."""
        # We want to expand everything except the num first so we "double-escape" it.
        self._basename = self._NUM_REGEX.sub(r"{\g<0>}", value)

    def get_dirname(
        self,
        camera: Optional[basecam.camera.BaseCamera] = None,
    ) -> pathlib.Path:
        """Returns the evaluated dirname.

        Parameters
        ----------
        camera
            The camera used to evaluate the directory. If not provided, uses the
            camera associated with the image namer.
        """

        camera = camera or self.camera

        date = astropy.time.Time.now()
        sjd = get_sjd(raise_error=False)

        return pathlib.Path(
            eval(
                f'f"{self.dirname}"',
                {},
                {"date": date, "camera": camera, "sjd": sjd},
            )
        )

    def _select_sequence(
        self,
        basename: str,
        camera: Optional[basecam.camera.BaseCamera] = None,
    ):
        """Restores the last number and directory for the images of a camera.

        The sequence depends on the names of the images, and not only on the camera,
        because two cameras whose images have the same names must not use the same
        number, except if they write to different directories.
        """

        use_camera_dir = re.search(r"\{[^{}]*\bcamera\b", str(self.dirname))
        sequence = (basename, camera.uid if camera and use_camera_dir else None)

        if self._sequence is not None and sequence != self._sequence:
            current = (self._last_num, self._previous_dirname)
            self._sequences = {**self._sequences, self._sequence: current}
            self._last_num, self._previous_dirname = self._sequences.get(
                sequence, (0, None)
            )

        self._sequence = sequence

    def _get_num(self, basename: str, dirname: pathlib.Path) -> int:
        """Returns the counter value."""

        if self.overwrite:
            return self._last_num + 1

        # Match the beginning of the name, but not the end, so that the numbers of
        # images that have been compressed later (.fits.gz) are not used again.
        before, *after = map(re.escape, self._NUM_REGEX.split(basename))
        regex = re.compile(before + "([0-9]+)" + "[0-9]+".join(after))

        matches = [regex.match(file.name) for file in dirname.glob("*")]
        values = [int(match.group(1)) for match in matches if match is not None]

        # Include the last number assigned. That image may not have been written yet
        # if several cameras with the same image names expose at the same time.
        return max([self._last_num, *values]) + 1

    def __call__(
        self,
        camera: Optional[basecam.camera.BaseCamera] = None,
        update_num: bool = True,
        num: Optional[int] = None,
    ) -> pathlib.Path:
        camera = camera or self.camera

        if camera:
            expanded_basename = self.basename.format(camera=camera)
        else:
            expanded_basename = self.basename.format()

        self._select_sequence(expanded_basename, camera)

        dirname = self.get_dirname(camera)
        if self._previous_dirname and self._previous_dirname != str(dirname):
            if self._reset_sequence:
                self._last_num = 0
        self._previous_dirname = str(dirname)

        if num is None:
            num = self._get_num(expanded_basename, dirname)
        path = dirname / expanded_basename.format(num=num)

        if update_num:
            self._last_num = num

        return path
