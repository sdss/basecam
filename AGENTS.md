# AGENTS.md

## Mission

`basecam` provides the base classes to write camera libraries for SDSS, and an SDSS-style actor to control them. A camera library subclasses `CameraSystem` and `BaseCamera`, implements the internal methods that talk to the camera API, and gets for free the exposure logic, FITS files, event notifications, and the actor with its commands.

It is an `asyncio` library, published on PyPI as `sdss-basecam` and imported as `basecam`. It does not control any hardware by itself, but `flicamera`, `lvmcam`, `araviscam`, `thorcam`, `skymakercam`, and `mantacam` depend on it, so a change in behaviour here propagates to code that takes science and guide images at the observatories.

Keep changes small, correct, and consistent with the existing architecture. Prefer the least invasive fix that preserves the public API and the behaviour of the actor.

## Project structure

- `basecam/camera.py` — `CameraSystem` (configuration, adding and removing cameras, polling for connected cameras) and `BaseCamera` (connection, status, and `expose()`).
- `basecam/exposure.py` — `Exposure` (data, metadata, and writing to disk) and `ImageNamer` (sequential file names).
- `basecam/mixins.py` — Optional features of a camera: `ShutterMixIn`, `ExposureTypeMixIn`, `CoolerMixIn`, and `ImageAreaMixIn`.
- `basecam/models/` — FITS data model. `card.py` defines the header cards, groups, and macros, and the default cards; `fits.py` defines `FITSModel`, `Extension`, and `HeaderModel`; `builtin.py` has the basic models.
- `basecam/events.py`, `basecam/notifier.py` — Camera events, and the notifier and listeners that dispatch them.
- `basecam/exceptions.py` — Exceptions and warnings. `CameraError` and `CameraWarning` add the name of the camera to the message by inspecting the `self` of the caller.
- `basecam/utils.py` — Logging mixin, `Poller`, and helpers to run subprocesses.
- `basecam/actor/` — The actor. `actor.py` defines `BaseCameraActor`, to be subclassed along with a CLU actor class, and `CameraActor`, which uses `JSONActor`. `schema.json` is the schema of the keywords.
- `basecam/actor/commands/` — One module per command. `__doc_parser.py` is only used to build the documentation.
- `tests/` — `pytest` tests, normally with one file per module. They run the real code of `basecam` with a virtual camera.
  - `conftest.py` — The virtual camera (`VirtualCamera`) and camera system (`CameraSystemTester`), and the fixtures.
  - `markers.py` — `bug("reason")` marks a test that describes the correct behaviour but that fails due to a known bug.
  - `run_test_actor.py` — Starts an actor with a virtual camera, to test it by hand. It is not a `pytest` file.
- `docs/` — Sphinx documentation.
- `pyproject.toml` — Package configuration, dependencies, and `ruff`, `ty`, and `pytest` settings. Dependencies are managed with `uv` (`uv.lock`).

## Working rules

- Preserve backwards compatibility of the public API unless a task explicitly requires a breaking change. This includes the internal methods that the camera libraries override (`_connect_internal()`, `_expose_internal()`, `_post_process_internal()`, `_set_shutter_internal()`, etc.), the attributes that they set in `Exposure`, and the events.
- The output of the actor is also a public interface: names of the commands and their options, keywords, and `schema.json`. New or modified keywords must be added to the schema, since CLU replaces any message that fails the validation with an error. The keywords must work with JSON and AMQP actors and with `LegacyActor`.
- The names and headers of the FITS files are data products. Do not change the default cards, the default file name, or the compression without calling it out.
- An exposure cannot be repeated. Do not add code that can fail between reading the camera and writing the image, and never overwrite an image unless requested (compressed `.gz` files are always overwritten).
- Shutter, temperature, and binning commands act on real hardware in the libraries that use `basecam`. A command that queries a value must never change it.
- Commands for a camera feature are only added to the actor if the camera class has the mixin (`_MIXIN_TO_COMMANDS` in `basecam/actor/commands/__init__.py`).
- `basecam/__init__.py`, `basecam/exposure.py`, `basecam/camera.py`, and `basecam/models/` import each other. The order of the imports in `basecam/__init__.py` matters.
- `Card` values and `ImageNamer.dirname` are evaluated with `eval()`. Never pass them values from commands or other external input.
- Do not block the event loop. Run blocking or CPU-heavy work in an executor.
- In commands, report to the user through the command (`command.info()`, `command.fail()`, etc.) Everywhere else use the logger of the camera or camera system (`self.log()`). The actor also outputs the messages from that logger with level `INFO` or higher.
- Keep the code compatible with all the supported versions of Python (3.10 to 3.15). The `ruff` target is `py310`, so `ruff` flags newer syntax, but not features of the standard library that are missing in older versions.
- `numpy` and `click` are used directly but not declared as dependencies: they are installed by `astropy` and `sdss-clu`.
- Add dependencies with `uv add` (or `uv add --group test`, or `uv add --dev`) and keep `uv.lock` in sync. Do not upgrade unrelated packages.
- Avoid unrelated refactors or broad cleanup in the same patch.
- Match the surrounding style and naming conventions of the file being edited. New Python files start with the same header as the existing files, followed by `from __future__ import annotations`.
- Update the Sphinx documentation when a change affects usage. Keep `README.md` for high-level descriptions.

### Tests

- Add or update tests for any bug fix or feature change that affects runtime behaviour. Aim for full coverage of new and changed code; the overall coverage should not decrease.
- Tests must not require a camera, a running actor, or access to the network, which is blocked. Use the fixtures in `tests/conftest.py`: `camera_system`; `camera`, which records the events that it emits in `camera.events`; `exposure`; and `actor`, whose replies are in `actor.mock_replies`. Send commands with `await actor.invoke_mock_command("expose 1")`. `test_actor_legacy.py` does the same with a `LegacyActor`.
- To simulate a failure of the camera, patch its internal methods (for example `_expose_internal()`) and not the public ones.
- Keep tests independent and fast. Mock long waits, or use the `fast_sleep` fixture. The objects shared by all the cameras and actors (default cards and models, command parser, image namer) are restored after each test by `restore_global_state`; add to it any new global state.
- When fixing a bug that has a test marked with `bug()`, remove the mark. The mark is strict, so the test fails if the bug is fixed and the mark remains. List the known bugs with `uv run pytest --no-cov -rx`, and use `--runxfail` to see how they fail. A marked test must fail because of the bug and not because of an error in the test.
- The other tests describe the current behaviour. If a change breaks one, decide whether the change in behaviour is intended, and call it out.
- `asyncio_mode` is `auto`, so asynchronous tests do not need a decorator.
- The tests follow the same linting, formatting, and type checking rules as the package.
- Do not commit coverage output (`.coverage`, `coverage.xml`, `htmlcov/`) or cache directories.

### Git and GitHub workflow

- Do not commit or push anything without explicit permission.
- Unless explicitly asked, commit the changes directly to `main`, but do not commit and push in one action, since the user may want to open a PR with the just committed changes.
- Commit messages are short and imperative. Aim for 72 characters or fewer in the subject, and no more than 80 if necessary for clarity.
- Keep PR titles reasonably short (ideally no more than 60 characters).
- Use the `gh` CLI for all GitHub interactions.
- When asked to work on an issue, assign it to the user and create a branch prefixed with the type and issue number (for example `fix/42-short-description` or `feat/42-short-description`).
- Reference the issue number in commit messages, and include `Closes #42` (or `Fixes #42`) in the PR description so that GitHub closes the issue on merge.

### Maintaining the CHANGELOG.md file

- The second level header is the release version, in the format `## <version> - <release-date>` (for example `## 0.8.2 - August 10, 2025`). Changes to the currently untagged version go under `## Next release`.
- Possible subsections, in this order, are:
  - `### 💥 Breaking changes` for breaking changes.
  - `### 🚀 New` for new features.
  - `### ✨ Improved` for improvements on existing features.
  - `### 🔧 Fixed` for bug fixes.
  - `### ⚙️ Engineering` for behind-the-scenes changes that do not affect the user (packaging, linting, build system, etc.)
- Use `*` for list items. Changes that come from a PR start with a full link to it: `* [#<PR-number>](https://github.com/sdss/basecam/pull/<PR-number>): <text describing the change>`. If a change comes from several PRs, link all of them, separated by commas.
- If a PR has multiple changes in the same subsection, list the PR once, followed by a nested list with one sub-item per change.
- Keep the entries short, with items with PR numbers on top and ordered by PR.
- Do not hard-wrap lines in Markdown files, and keep them properly formatted and linted.

### Tagging

- Only tag when asked. If the request does not include a version or the semantic part to update (for example `Tag a new minor version`), confirm it with the user first.
- Tag names are not prefixed by a `v`. Update the version in `pyproject.toml` and `uv.lock` (with `uv lock`), convert the `Next release` section in `CHANGELOG.md` to the released format, and commit as `Release <version>`.
- Pushing a tag triggers the release workflow, which creates the GitHub release from `CHANGELOG.md` and publishes the package to PyPI.
- After tagging and pushing, bump the version to the next alpha release using PEP 440 format (for example, from `1.0.0` to `1.0.1a1`), also in `uv.lock`, with a commit message `Bump version to <version>`. Do not add the `Next release` header until the first change.

## Validation commands

Set up the environment with `uv sync`. Run the smallest relevant validation for the scope of the change first, then the full checks:

- `uv run pytest --no-cov tests/test_exposure.py` (focused tests)
- `uv run pytest`
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run ty check`
- `uv run sphinx-build -b html docs docs/_build/html` for documentation changes

Use `uv run --isolated --python 3.10 --no-dev --group test pytest --no-cov` to run the tests with another version of Python.

If a `ty` diagnostic cannot reasonably be fixed, silence it on that line with `# ty: ignore[<rule>]` and a short comment explaining why.

## Before finishing

- Verify the relevant checks pass before claiming completion.
- Summarise the verification commands and outcomes in the final response.
- Keep commit messages and PR summaries focused on the behaviour that changed.

## Communication expectations

- Be explicit about assumptions when something is ambiguous.
- Call out risk or edge cases when a fix changes observable behaviour, especially anything that affects the camera libraries, the actor keywords, or the images.
- If a task is blocked by missing context, ask for the required information instead of guessing.
