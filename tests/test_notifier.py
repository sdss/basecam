#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# @Author: José Sánchez-Gallego (gallegoj@uw.edu)
# @Date: 2019-10-06
# @Filename: test_notifier.py
# @License: BSD 3-clause (http://www.opensource.org/licenses/BSD-3-Clause)

import asyncio

import pytest

from basecam.events import CameraEvent, CameraSystemEvent
from basecam.notifier import EventListener, EventNotifier

from .markers import bug


@pytest.fixture()
async def listener():
    listener = EventListener()

    yield listener

    await listener.stop_listening()


@pytest.fixture()
async def camera_system(camera_system, listener):
    camera_system.notifier.register_listener(listener)

    camera_system.events = []

    async def record_event(event, __):
        camera_system.events.append(event)

    listener.register_callback(record_event)

    yield camera_system

    for listener in camera_system.notifier.listeners:
        await listener.stop_listening()

    camera_system.events = []
    if record_event in listener.callbacks:
        listener.remove_callback(record_event)
    if listener in camera_system.notifier.listeners:
        camera_system.notifier.remove_listener(listener)


async def test_listener(camera_system, listener):
    events = camera_system.events

    await camera_system.add_camera("test_camera")
    await asyncio.sleep(0.1)

    n_events = len(events)
    assert n_events > 0

    # Stop the listener and check that we don't receive more events
    await listener.stop_listening()
    await camera_system.remove_camera("test_camera")
    assert len(events) == n_events

    # Restart
    await listener.start_listening()
    await camera_system.add_camera("test_camera")
    await asyncio.sleep(0.1)

    assert len(events) > n_events


async def test_callback_function(camera_system, listener, mocker):
    func_callback = mocker.MagicMock()

    listener.register_callback(func_callback)

    await camera_system.add_camera("test_camera")
    await asyncio.sleep(0.1)

    func_callback.assert_called()


async def test_remove_callback(camera_system, listener):
    assert len(listener.callbacks) == 1
    cb = listener.callbacks[0]

    listener.remove_callback(cb)
    assert cb not in listener.callbacks


async def test_remove_bad_callback(listener):
    async def bad_callback(event, payload):
        return

    with pytest.raises(ValueError):
        listener.remove_callback(bad_callback)


async def test_add_same_listener(camera_system, listener):
    camera_system.notifier.register_listener(listener)
    assert len(camera_system.notifier.listeners) == 1


async def test_remove_not_registered_listener(camera_system):
    listener_new = EventListener()

    with pytest.raises(ValueError):
        camera_system.notifier.remove_listener(listener_new)

    await listener_new.stop_listening()


async def test_filter_notifications(camera_system, listener):
    filtered_listener = EventListener(filter_events=CameraSystemEvent.CAMERA_ADDED)

    camera_system.notifier.remove_listener(listener)
    camera_system.notifier.register_listener(filtered_listener)

    async def record_event(event, __):
        camera_system.events.append(event)

    filtered_listener.register_callback(record_event)

    events = camera_system.events

    await camera_system.add_camera("test_camera")
    await camera_system.remove_camera("test_camera")

    await asyncio.sleep(0.2)

    assert len(events) == 1

    await filtered_listener.stop_listening()


async def test_listener_wait_for(camera_system, listener):
    async def add_camera_delayed():
        await asyncio.sleep(0.1)
        await camera_system.add_camera("test_camera")

    task = asyncio.create_task(add_camera_delayed())

    result = await listener.wait_for(CameraSystemEvent.CAMERA_ADDED)
    assert CameraSystemEvent.CAMERA_ADDED in result

    await task


async def test_listener_wait_for_timeout(camera_system, listener):
    async def add_camera_delayed():
        await asyncio.sleep(0.2)
        await camera_system.add_camera("test_camera")

    task = asyncio.create_task(add_camera_delayed())

    result = await listener.wait_for(CameraSystemEvent.CAMERA_ADDED, 0.1)
    assert result is False

    await task


async def test_listener_wait_until_processed(listener):
    events = []
    listener.register_callback(lambda event, payload: events.append(payload))

    for ii in range(5):
        listener.put_nowait((CameraSystemEvent.CAMERA_ADDED, ii))

    assert events == []
    assert await listener.wait_until_processed(timeout=1) is True
    assert events == [0, 1, 2, 3, 4]

    # Nothing to wait for.
    assert await listener.wait_until_processed(timeout=1) is True


async def test_listener_wait_until_processed_timeout(listener):
    await listener.stop_listening()
    listener.put_nowait((CameraSystemEvent.CAMERA_ADDED, {}))

    assert await listener.wait_until_processed(timeout=0.01) is False

    # The events that were purged do not count.
    await listener.start_listening()
    assert await listener.wait_until_processed(timeout=1) is True


async def test_register_invalid_listener():
    with pytest.raises(AssertionError, match="invalid listener"):
        EventNotifier().register_listener(asyncio.Queue())


async def test_notify_invalid_event():
    with pytest.raises(AssertionError, match="not an enum"):
        EventNotifier().notify("event")


async def test_notify_payload(listener, mocker):
    callback = mocker.MagicMock()
    listener.register_callback(callback)
    listener.register_callback(callback)  # It's only registered once.

    notifier = EventNotifier()
    notifier.register_listener(listener)
    assert notifier.notify(CameraSystemEvent.CAMERA_ADDED, {"uid": "A"}) is True
    await listener.wait_until_processed(1)

    callback.assert_called_once_with(CameraSystemEvent.CAMERA_ADDED, {"uid": "A"})


async def test_filter_several_events(mocker):
    callback = mocker.MagicMock()
    filter_events = [CameraEvent.EXPOSURE_DONE, CameraEvent.EXPOSURE_FAILED]
    listener = EventListener(filter_events=filter_events)
    listener.register_callback(callback)

    notifier = EventNotifier()
    notifier.register_listener(listener)
    for event in CameraEvent:
        notifier.notify(event)
    await listener.wait_until_processed(1)
    await listener.stop_listening()

    # In the order in which they are emitted.
    assert [call.args[0] for call in callback.call_args_list] == [
        CameraEvent.EXPOSURE_DONE,
        CameraEvent.EXPOSURE_FAILED,
    ]


@bug("an event ignored by a listener is not sent to the ones registered after it")
async def test_filter_does_not_affect_other_listeners(listener):
    filtered = EventListener(filter_events=CameraEvent.EXPOSURE_DONE, autostart=False)
    received = []
    listener.register_callback(lambda event, _: received.append(event))

    notifier = EventNotifier()
    notifier.register_listener(filtered)
    notifier.register_listener(listener)
    notifier.notify(CameraEvent.EXPOSURE_READING)
    await listener.wait_until_processed(1)

    assert received == [CameraEvent.EXPOSURE_READING]


@bug("an error in a callback stops the listener")
async def test_callback_error():
    received = []

    def callback(event, payload):
        received.append(event)
        if len(received) == 1:
            raise ValueError

    listener = EventListener()
    listener.register_callback(callback)

    for _ in range(2):
        listener.put_nowait((CameraEvent.EXPOSURE_DONE, {}))
    await listener.wait_until_processed(0.1)

    task = listener.listerner_task
    assert task is not None
    if task.done():
        task.exception()  # Prevents a warning because it was never retrieved.

    assert len(received) == 2
    await listener.stop_listening()


async def test_listener_no_autostart(mocker):
    callback = mocker.MagicMock()
    listener = EventListener(autostart=False)
    listener.register_callback(callback)
    await listener.stop_listening()  # Does nothing.

    # The events received before starting are discarded.
    listener.put_nowait((CameraEvent.EXPOSURE_DONE, {}))
    await listener.start_listening()
    listener.put_nowait((CameraEvent.EXPOSURE_READ, {}))
    await listener.wait_until_processed(1)
    await listener.stop_listening()

    callback.assert_called_once_with(CameraEvent.EXPOSURE_READ, {})


async def test_listener_ignores_invalid_items(listener, mocker):
    callback = mocker.MagicMock()
    listener.register_callback(callback)

    listener.put_nowait(None)
    listener.put_nowait((CameraEvent.EXPOSURE_READ, {}))
    await asyncio.sleep(0.01)

    callback.assert_called_once_with(CameraEvent.EXPOSURE_READ, {})


async def test_listener_wait_for_several(listener):
    events = [CameraEvent.EXPOSURE_DONE, CameraEvent.EXPOSURE_FAILED]
    waiter = asyncio.create_task(listener.wait_for(events, timeout=1))
    await asyncio.sleep(0.01)

    listener.put_nowait((CameraEvent.EXPOSURE_READING, {}))
    await asyncio.sleep(0.01)
    assert not waiter.done()

    listener.put_nowait((CameraEvent.EXPOSURE_FAILED, {}))
    assert await waiter == {CameraEvent.EXPOSURE_FAILED}
