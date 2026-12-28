#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# @Author: José Sánchez-Gallego (gallegoj@uw.edu)
# @Date: 2019-10-04
# @Filename: test_actor.py
# @License: BSD 3-clause (http://www.opensource.org/licenses/BSD-3-Clause)

import logging

import click
import pytest

from clu.parsers.click import CluGroup
from clu.tools import ActorHandler

from basecam import BaseCamera
from basecam.actor import CameraActor
from basecam.actor.actor import BaseCameraActor
from basecam.actor.commands import camera_parser
from basecam.actor.tools import get_schema
from basecam.models import Extension, FITSModel, HeaderModel

from .conftest import CameraSystemTester, VirtualCamera


def create_actor(camera_system, **kwargs):
    """Creates an actor without starting it."""

    return CameraActor(
        camera_system, name="test", host="localhost", port=9999, **kwargs
    )


async def test_actor_basic(actor, config):
    actor_config = config["actor"]

    assert actor.host == actor_config["host"]
    assert actor.port == actor_config["port"]

    actor.write(text="test message")
    assert len(actor.mock_replies) > 0
    assert "text" in actor.mock_replies[0]
    assert actor.mock_replies[0]["text"] == "test message"


async def test_logger(actor):
    assert actor.log is not None
    assert len(actor.log.handlers) == 1
    # It's one because we don't have a file handler for testing.

    assert any(
        [
            isinstance(handler, ActorHandler)
            for handler in actor.camera_system.logger.handlers
        ]
    )


async def test_check_abstract(camera_system):
    with pytest.raises(TypeError):
        # The test checks that it cannot be instantiated.
        BaseCameraActor(camera_system)  # ty: ignore[abstract-class-instantiation]


async def test_check_subclass(camera_system):
    class TestActor(BaseCameraActor, list):
        def write(self, *args, **kwargs):
            pass

        def new_command(self):
            pass

        def parse_command(self, command):
            pass

        def start(self):
            pass

    with pytest.raises(RuntimeError):
        # list.__new__ does not check the abstract methods, so __init__ is called.
        TestActor(camera_system)  # ty: ignore[abstract-class-instantiation]


async def test_arguments_from_config(actor):
    assert actor.config is not None
    assert "default_cameras" in actor.config["actor"]

    assert actor.default_cameras == ["test_camera"]


async def test_set_default_cameras(actor):
    assert actor.default_cameras == ["test_camera"]

    actor.set_default_cameras()
    assert actor.default_cameras is None

    actor.set_default_cameras("sp1,sp2")
    assert actor.default_cameras == ["sp1", "sp2"]

    actor.set_default_cameras("test_camera")
    assert actor.default_cameras == ["test_camera"]

    actor.set_default_cameras(["test_camera"])
    assert actor.default_cameras == ["test_camera"]

    with pytest.raises(ValueError):
        actor.set_default_cameras({"bad_input": 1})


def test_get_schema():
    schema = get_schema()
    assert isinstance(schema, dict)
    assert "properties" in schema


async def test_set_default_cameras_not_connected(actor, mocker):
    warning = mocker.patch.object(actor.log, "warning")

    actor.set_default_cameras(["test_camera"])
    warning.assert_not_called()

    actor.set_default_cameras(["other"])
    warning.assert_called_once_with("camera 'other' made default but is not connected.")


async def test_fits_model_context(actor):
    camera = actor.camera_system.cameras[0]
    assert camera.fits_model.context["__actor__"] is actor

    header_model = HeaderModel([("ACTOR", "{__actor__.name}")])
    model = FITSModel([Extension(header_model=header_model)], camera.fits_model.context)
    exposure = await camera.expose(1, fits_model=model)
    assert exposure.to_hdu()[0].header["ACTOR"] == "test_camera"


async def test_camera_log_is_output(actor):
    camera = actor.camera_system.cameras[0]
    camera.log("a debug message", logging.DEBUG)
    camera.log("an info message", logging.INFO)
    camera.log("a warning", logging.WARNING)

    assert [(reply.flag, reply["text"]) for reply in actor.mock_replies] == [
        ("d", "[TEST_CAMERA]: an info message"),
        ("w", "[TEST_CAMERA]: a warning"),
    ]


async def test_schema_validation(actor):
    actor.write("i", unknown_keyword=1)
    assert list(actor.mock_replies[0]) == ["error"]
    assert "does not match the schema" in actor.mock_replies[0]["error"]


async def test_custom_schema(camera_system):
    schema = get_schema()
    schema["properties"]["reboot"] = {"type": "string"}

    actor = create_actor(camera_system, schema=schema)
    assert actor.model is not None
    assert "reboot" in actor.model
    assert "shutter" in actor.model


async def test_no_schema(camera_system):
    # CLU always defines some keywords, but the ones from basecam are not included.
    model = create_actor(camera_system, schema=None).model
    assert model is not None
    assert "text" in model
    assert "shutter" not in model


async def test_custom_parser(camera_system):
    @click.group(cls=CluGroup)
    def parser():
        pass

    actor = create_actor(camera_system, command_parser=parser)

    # The commands for the mixins are not added to a custom parser.
    assert actor.parser is parser
    assert set(parser.commands).isdisjoint(OPTIONAL_COMMANDS)


class SimpleCamera(BaseCamera):
    async def _connect_internal(self, **conn_params):
        pass

    async def _expose_internal(self, exposure, **kwargs):
        pass


OPTIONAL_COMMANDS = {"shutter", "temperature", "binning", "area"}


async def test_commands_without_mixins():
    actor = create_actor(CameraSystemTester(SimpleCamera))
    commands = set(actor.parser.commands)

    assert commands.isdisjoint(OPTIONAL_COMMANDS)
    assert {"expose", "list", "reconnect", "set-default", "status"} <= commands


async def test_commands_with_mixins(camera_system):
    actor = create_actor(camera_system)
    assert OPTIONAL_COMMANDS <= set(actor.parser.commands)

    # Some libraries pass the internal parser explicitly.
    actor = create_actor(camera_system, command_parser=camera_parser)
    assert OPTIONAL_COMMANDS <= set(actor.parser.commands)
    assert set(camera_parser.commands).isdisjoint(OPTIONAL_COMMANDS)


async def test_commands_added_to_camera_parser(actor):
    # It should not matter if the actor has already been created.
    @camera_parser.command(aliases=["restart"])
    async def reboot(command):
        command.finish(text="rebooting")

    for name in ["reboot", "restart"]:
        command = await actor.invoke_mock_command(name)
        assert command.status.did_succeed
        assert "rebooting" in actor.mock_replies
        actor.mock_replies.clear()


async def test_commands_not_shared(camera_system):
    create_actor(camera_system)
    actor = create_actor(CameraSystemTester(SimpleCamera))
    assert set(actor.parser.commands).isdisjoint(OPTIONAL_COMMANDS)


async def test_commands_inherited_mixins():
    class ChildCamera(VirtualCamera):
        pass

    actor = create_actor(CameraSystemTester(ChildCamera))
    assert OPTIONAL_COMMANDS <= set(actor.parser.commands)
