# Changelog

## 1.0.0 - December 27, 2026

### 💥 Breaking changes

* [#47](https://github.com/sdss/basecam/pull/47): Drop support for Python 3.8 and 3.9. Python 3.10 to 3.15 are supported.

### 🚀 New

* [#46](https://github.com/sdss/basecam/pull/46): Add `EventListener.wait_until_processed()`.

### ✨ Improved

* [#46](https://github.com/sdss/basecam/pull/46):
  * Prepare the images in a local temporary directory and copy them once to their destination, without blocking the event loop. This is faster when writing to a network volume, and images are not visible until they are complete. The time that each step takes is logged.
  * The `expose` command does not wait 0.5 seconds after the exposure to output the last messages. It now finishes as soon as they have been output.

### 🔧 Fixed

* [#55](https://github.com/sdss/basecam/pull/55):
  * Reading the binning of several cameras with `binning` does not set the binning of the first one in the others.
  * `shutter --close` reports that the shutter is closed.
  * `temperature 0` sets the temperature instead of reporting it.
  * `temperature` fails if there is an unexpected error, and outputs a warning if the set point is replaced before reaching it. `CoolerMixIn.set_temperature()` returns `False` in that case, instead of being cancelled, and `True` if it reached the temperature.
  * Write NaN and infinite values as strings in the header. Previously the image was not written.
  * Keep the checksums in `uint16` compressed images with `astropy` 7 and later, and store `BSCALE` and `BZERO` at the end of the header.
  * An error in the callback of an `EventListener` does not stop the listener.
  * An event filtered out by a listener is sent to the other listeners.
  * `BaseCamera.disconnect()` sets `connected` to `False`. The `reconnect` command accepts cameras that are not connected.
  * A camera that cannot be added or removed does not prevent the camera poller from handling the others.
  * `expose` waits for all the cameras if there is an unexpected error in one of them, and outputs the error.
* [#56](https://github.com/sdss/basecam/pull/56):
  * Report the post-processing of an exposure, and its error if it fails, as part of `exposure_state`. The event `EXPOSURE_POST_PROCESS_FAILED` includes the error.
  * `status` fails if a camera does not report its status, after outputting the status of the others. The error is available as `BaseCamera.status_error`.
  * Cameras can be selected by UID in the commands and in `default_cameras`.
  * The commands for the mixins of a camera are added if the mixins are inherited from a parent class, and are not added to other actors in the same process.
  * The replies of `reconnect`, and of `list` without default cameras, do not fail the schema validation. Added the `camera` keyword to the schema.
  * Fix the error messages of `set-default` when the camera is not connected, and of `area`.
* [#57](https://github.com/sdss/basecam/pull/57):
  * Cameras that share an `ImageNamer`, such as the default one, have independent sequence numbers if the names of their images are different. The directory is evaluated with the camera that is exposing.
  * `ImageNamer` accepts `{num}` without a format, and other placeholders after the number.
  * `ImageNamer` ignores the images of cameras whose name ends the same, for example `bgfa1` and `gfa1`, and does not fail if there are files without a number.
  * Accept 0 as the sequence number of an exposure.
  * `CameraSystem.add_camera()` uses the name of a camera that is not in the configuration, and the event `CAMERA_ADDED` always includes the name and UID.
* [#58](https://github.com/sdss/basecam/pull/58):
  * Add the title of a card group or macro, and other comments, in their place in the header, and not at the end ([#15](https://github.com/sdss/basecam/issues/15)).
  * Use the default value of a `Card` if it is `0`, `False`, or an empty string.
  * `HeaderModel` accepts the names of default cards in lower case, and `HeaderModel.describe()` ignores empty cards.
  * The instances of `FITSModel` created without a context do not share the same one.
  * `Exposure.add_hdu()` with `index=0` adds the HDU at the beginning.
  * `subprocess_run_async()` and `gzip_async()` fail if the process is terminated by a signal.
* [#59](https://github.com/sdss/basecam/pull/59):
  * `CameraSystem.disconnect()` disconnects and removes all the cameras. Previously it only stopped the camera poller.
  * `expose --count` with `--num` increases the number for each image, and fails before exposing if used with `--filename`. Previously all the images had the same name and only the first one was written.
  * Changing the extensions or header model of `Exposure.fits_model` does not affect other exposures.
  * Write `CAMNAME`, `CAMUID`, `VCAM`, and `BASECAMV` always as strings. For other cards, integers with leading zeros, such as `0012`, are not cast.
  * Add the event `EXPOSURE_WRITE_FAILED`.
  * The documentation refers to the `connection` section of the camera configuration and `BaseCamera.camera_params`, instead of `connection_params` and `camera_config`.
* [#60](https://github.com/sdss/basecam/issues/60): Cameras that expose at the same time and whose images have the same names do not get the same sequence number. The numbers of images that could not be written are not used again.

### ⚙️ Engineering

* [#47](https://github.com/sdss/basecam/pull/47):
  * Add `AGENTS.md` with instructions for AI agents and developers.
  * Type check with `ty`, and lint, format, and type check the package and the tests in CI.
  * Run the tests in CI with all the supported versions of Python. Previously all the jobs used Python 3.13.
  * Extend the test suite to describe the current behaviour, with the known bugs marked as expected failures.
  * Create a pre-release in GitHub when tagging alpha, beta, and release candidate versions.
  * Update the development dependencies, and remove `flake8`, `isort`, and `asynctest`.

## 0.8.2 - August 10, 2025

### ✨ Improved

* Add `version` command to camera parser.
* Update `sdss-clu` to `2.5.3`.

## 0.8.1 - February 24, 2025

### ⚙️ Engineering

* Use `uv` for dependency management.
* Update workflows and RTDs.

## 0.8.0 - January 16, 2024

### ✨ Improved

* Cast output ``exposure_time`` to float.

### ⚙️ Engineering

* Lint using `ruff`.
* Update workflows.
* Update RTD config and docs building.

## 0.7.2 - April 27, 2023

### ✨ Improved

* Improved overwritting of `BSCALE` and `BZERO` for compressed headers.
* Cast data to `float32` before stacking multiple exposures.

## 0.7.1 - March 10, 2023

### ✨ Improved

* Updated to using `sdss-clu 2.0.0`.

## 0.7.1b1 - March 10, 2023

### ✨ Improved

* Updated to using `sdss-clu 2.0.0b2`.

## 0.7.0 - December 22, 2022

### 💥 Breaking changes

* Dropped Python 3.7 to allow newer versions of `numpy` and `scipy`. `numpy` is not explicitely in the requirements and is installed by `astropy` (see [#31](https://github.com/sdss/basecam/issues/31)).

### ✨ Improved

* Compress gzipped FITS file in temporary directory before moving it to the final location.

## 0.6.3 - June 29, 2022

### 🔧 Fixed

* Fix the use of `--count` with the `expose` command.
* [#28](https://github.com/sdss/basecam/issues/28) Deal with `numpy.asscalar` being deprecated in `numpy` 1.23. Restricted `numpy<1.22.0` to prevent `astropy` 4 running along with `numpy` 1.23.

## 0.6.2 - June 4, 2022

### 🚀 New

* Adjust dependencies to support Python 3.10

### 🔧 Fixed

* Force `sdsstools>=0.5.2` to fix the calculation of SJD.

## 0.6.1 - June 4, 2022

### ✨ Improved

* Support defining a card in `HeaderModel` with a list `(name, value, [comment])`, e.g., `header_model.append(("BIASFILE", "/data/bias.fits"))`.

## 0.6.0 - June 4, 2022

### 🚀 New

* [#26](https://github.com/sdss/basecam/issues/26) The `dirname` in an `ImageNamer` now accepts the `{sjd}` placeholder which will be filled out with the SDSS-style MJD (as returned by sdsstools `get_sjd()`).

### 🔧 Fixed

* Prevent a problem in which if an exposure fails with an uncaught error the listener callback was not removed, which would cause duplicate messages being output in successive exposures.
* Try and except when saving exposures to disk.
* Fix case in actor when camera fails to return status.
* Issues with zero seconds exposure time.

## 0.5.4 - January 7, 2022

### 🚀 New

* Allow to list available cameras.
* Make expose command unique.

### 🔧 Fixed

* Really (I hope) fixed the issue with compressed headers.

## 0.5.3 - December 14, 2021

### 🚀 New

* Added a `--count` flag to the `expose` command to issue a number of continous exposures.
* It's now possible to pass a `-n` flag to `expose` to se the sequence number of the exposure. Useful when commanding multiple cameras that one wants to keep in sync.

### 🔧 Fixed

* Finally (?) fixed the problem of compressed headers not being read by some software like JS9. The solution is a bit of a hack that requires updating the file headers after writing them, but seems to work fine.

## 0.5.2 - November 24, 2021

### ✨ Improved

* Add `basecam` version to default header.
* Prevent isse when multiple cameras try to create the same directory at once.

## 0.5.1 - August 2, 2021

### ✨ Improved

* Use `furo` and `myst-parser` for the documentation.
* `ImageNamer`: allow to reset the sequence number when the directory changes.

## 0.5.0 - May 16, 2021

### 🚀 New

* [#19](https://github.com/sdss/basecam/issues/19) `Extension` now accepts `compression_params` that are passed to `CompImageHDU`.
* [#20](https://github.com/sdss/basecam/issues/20) Allow to dynamically add extra HDUs to `Exposure`.
* [#21](https://github.com/sdss/basecam/issues/21) Allow to pass extra arguments to `_expose_internal` from the actor command.
* Make `BaseCamera.notify` a public method.
* [#22](https://github.com/sdss/basecam/issues/22) Add optional post-process step during exposure.
* Add hook to invoke a post-process callback coroutine in the `expose` actor command.
* Add `get_schema` to retrieve the actor schema as a dictionary.

### ✨ Improved

* Update CLU to `^1.0.0`.

## 0.4.2 - February 16, 2021

### 🚀 New

* [#16](https://github.com/sdss/basecam/issues/16) Use JSONSchema validation for actor keyword datamodel. The datamodel of the actor has been updated. The schema should work for all CLU actors, including `LegacyActor` although in this case the keywords will be flattened into a list.
* `CardGroup` now accepts string items that are evaluated to default cards.
* Complete version of the documentation.

### ✨ Improved

* [#18](https://github.com/sdss/basecam/issues/18) Improve notifications during an exposure.

## 0.4.1 - February 13, 2021

### 🚀 New

* [#13](https://github.com/sdss/basecam/issues/13) Add a `WCSCards` macro that expands into full WCS header information.
* Allow `MacroCard.macro` to return `Card` or `CardGroup`.
* Allow `HeaderModel` to accept `None` as an item. This is useful to programmatically define cards that in some cases may not be added.

## 0.4.0 - February 12, 2021

### 🚀 New

* `Card` now accepts a `type` to which to be cast. By default `autocast=True` will try to cast the value to the correct type after evaluating.
* `Card` now accepts a default value to which it reverts if the value cannot be evaluated correctly.
* Allow re-setting the `ImageNamer` basename dynamically. Call `ImageNamer` with the camera by default.

### ✨ Improved

* Simplify default cards.
* Format using `black` and add type hinting to most of the codebase.

## 0.3.3 - December 7, 2020

### 🔧 Fixed

* Retag of 0.3.2 with syntax error fixed.

## 0.3.2 - December 7, 2020

### 🔧 Fixed

* Do not try to set logger format if it failed to create the file logger.

## 0.3.1 - October 31, 2020

### ✨ Improved

* When `verbose=False` set the `StreamHandler` level to `WARNING`.

## 0.3.0 - August 1, 2020

### 🚀 New

* [#11](https://github.com/sdss/basecam/issues/11) **Breaking change.** `Exposure.write` is now a coroutine and must be awaited if called directly. `HDUList.writeto()` is run in an executor.

### 🔧 Fixed

* When `verbose=False` set the `StreamHandler` level to `ERROR` to allow tracebacks.

## 0.2.0 - July 31, 2020

### ✨ Improved

* Significant refactor. Most functionality is not affected but things are handled a bit differently, with some simplifications.
* Use GitHub Workflows.

### 🔧 Fixed

* Fix `CameraWarning` when used from a `CameraSystem` instance.

## 0.1.1 - January 24, 2020

### ✨ Improved

* Allow to use `camera` substitutions in `ImageNamer`.
* Use asyncio exception handler in `Poller`.
* Create intermediate directories when writing file.
* Run `exposure.write()` in executor.

## 0.1.0 - January 20, 2020

### 🚀 New

* Initial release.
