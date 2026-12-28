#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# @Author: José Sánchez-Gallego (gallegoj@uw.edu)
# @Date: 2021-02-14
# @Filename: status.py
# @License: BSD 3-clause (http://www.opensource.org/licenses/BSD-3-Clause)

import click

from ..tools import get_cameras
from .base import camera_parser


__all__ = ["status"]


@camera_parser.command()
@click.argument("CAMERAS", nargs=-1, type=str, required=False)
async def status(command, cameras):
    """Returns the status of a camera."""

    cameras = get_cameras(command, cameras=cameras, fail_command=True)
    if not cameras:  # pragma: no cover
        return

    failed = False
    for camera in cameras:
        status = camera.get_status(update=True)

        # An empty status is valid, since cameras are not required to report one.
        if status is None or camera.status_error is not None:
            error = "Camera did not respond to status request."
            if camera.status_error is not None:
                error = str(camera.status_error) or repr(camera.status_error)
            command.error(error={"camera": camera.name, "error": error})
            failed = True
            continue

        command.info(status={"camera": camera.name, **status})

    if failed:
        return command.fail("failed to get the status of one or more cameras.")
    else:
        return command.finish()
