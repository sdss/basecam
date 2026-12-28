#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# @Author: José Sánchez-Gallego (gallegoj@uw.edu)
# @Date: 2020-01-20
# @Filename: test_utils.py
# @License: BSD 3-clause (http://www.opensource.org/licenses/BSD-3-Clause)

import asyncio
import gzip
from subprocess import CalledProcessError

import pytest

from basecam.utils import Poller, cancel_task, gzip_async, subprocess_run_async

from .markers import bug


async def test_cancel_task():
    task = asyncio.create_task(asyncio.sleep(3))

    assert await cancel_task(task) is None


async def test_cancel_None():
    assert await cancel_task(None) is None


async def test_cancel_done_task():
    task = asyncio.create_task(asyncio.sleep(0))
    await task
    assert await cancel_task(task) is None
    assert not task.cancelled()


async def test_subprocess_run():
    assert await subprocess_run_async("echo", "hello") == "hello\n"
    assert await subprocess_run_async("echo $((1 + 2))", shell=True) == "3\n"
    assert await subprocess_run_async("true") is None


async def test_subprocess_run_fails():
    with pytest.raises(CalledProcessError) as err:
        await subprocess_run_async("echo out; echo bad >&2; exit 3", shell=True)

    assert err.value.returncode == 3
    assert err.value.output == b"out\n"
    assert err.value.stderr == b"bad\n"


@bug("a process terminated by a signal is considered successful")
async def test_subprocess_run_killed():
    with pytest.raises(CalledProcessError):
        await subprocess_run_async("kill -9 $$", shell=True)


async def test_gzip(tmp_path):
    path = tmp_path / "test.txt"
    path.write_text("some text")
    await gzip_async(path)

    assert not path.exists()
    assert gzip.decompress((tmp_path / "test.txt.gz").read_bytes()) == b"some text"


async def test_gzip_fails(tmp_path):
    with pytest.raises(FileNotFoundError):
        await gzip_async(tmp_path / "test.txt")

    # gzip does not compress directories.
    with pytest.raises(OSError, match="Failed compressing file"):
        await gzip_async(tmp_path)


@pytest.fixture
async def poller():
    """A poller that counts how many times it has been called."""

    calls = []

    async def callback():
        calls.append(1)

    poller = Poller("test", callback, delay=0.01)
    poller.calls = calls  # ty: ignore[missing-attribute] (only used in the tests)

    yield poller

    await poller.stop()


async def test_poller(poller):
    assert not poller.running
    await poller.stop()  # Does nothing.

    assert poller.start() is poller
    assert poller.running
    await asyncio.sleep(0.1)
    assert len(poller.calls) >= 2

    await poller.stop()
    assert not poller.running
    n_calls = len(poller.calls)
    await asyncio.sleep(0.03)
    assert len(poller.calls) == n_calls


async def test_poller_callback_error(mocker):
    callback = mocker.MagicMock(side_effect=ValueError)
    poller = Poller("test", callback, delay=0.01)
    handler = mocker.patch.object(poller.loop, "call_exception_handler")

    poller.start()
    await asyncio.sleep(0.1)
    await poller.stop()

    # It continues running after an error.
    assert callback.call_count >= 2
    assert isinstance(handler.call_args.args[0]["exception"], ValueError)


async def test_poller_set_delay(poller):
    await poller.set_delay(5)
    assert poller.delay == 0.01  # It was not running.

    poller.start()
    task = poller._task
    await poller.set_delay(5)
    assert poller.delay == 5
    assert poller._task is task

    await poller.set_delay(6, immediate=True)
    assert poller.delay == 6
    assert poller._task is not task

    await poller.set_delay()
    assert poller.delay == 0.01


async def test_poller_call_now(poller, mocker):
    await poller.call_now()
    assert len(poller.calls) == 1
    assert not poller.running

    poller.start(delay=5)
    await asyncio.sleep(0.01)
    await poller.call_now()
    assert len(poller.calls) == 3
    assert poller.running
    assert poller.delay == 5

    callback = mocker.MagicMock()
    await Poller("test", callback).call_now()
    callback.assert_called_once_with()
