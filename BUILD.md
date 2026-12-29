# Building the macOS app

The standalone build targets Apple silicon and declares macOS 26.0 as its minimum. The verified environment was an Apple M4 running macOS 27.2.1 with Python 3.12.13. Use a local graphical login. MediaPipe may require access to graphics services even for CPU inference.

## From source to a bundle

Start at the repository root with Python 3.12 on your PATH and the macOS command-line developer tools installed.

```bash
bash setup.sh
FOCUS_SIGN_IDENTITY=- bash scripts/build_app.sh
bash test.sh
```

1. Setup creates a local Python environment, installs the [pinned wheels](requirements.txt), downloads three models and verifies the SHA-256 digests in [models.tsv](scripts/models.tsv). If a download fails, rerun setup. Keep the final filenames and digests together.
2. The [build script](scripts/build_app.sh) creates a second environment in `build.noindex/venv`, installs [PyInstaller and build dependencies](packaging/requirements-build.txt) and checks the local weights again.
3. The [bundle recipe](packaging/FocusTracker.spec) includes the models, Qt assets, MediaPipe native library and component notices. The script signs native libraries, frameworks and the bundle, then checks the signature.
4. The script calls [verify_app.sh](scripts/verify_app.sh) on a temporary copy. Its sandbox blocks network, camera, microphone and access to the checkout. The [self-test](focustracker/selfcheck.py) runs the real models on two fixture images, exercises the timer and checks history, CSV export, backup, import and restore.

The result is `build.noindex/Focus Tracker.app`. Run `VERBOSE=1 bash scripts/verify_app.sh` for per-check results. The verifier uses macOS `sandbox-exec`. Running it in an already restricted environment may prevent the nested sandbox from starting.

## Signing and installation

The command above uses an ad-hoc signature for local testing. If you omit `FOCUS_SIGN_IDENTITY`, the script selects the first available signing identity and falls back to ad-hoc signing. It does not notarize the app. A changed signature can require granting camera permission again.

To install, quit any running copy and run `bash scripts/install_app.sh`. This replaces the app in `~/Applications`. On first installation, if the source checkout has a database and the destination has none, the installer also imports history from `data/`. Later updates leave the installed history in place. The separate test for this installer runs only when a bundle exists and uses temporary folders.

## Managing local data

Source runs use `data/`. The installed app uses `~/Library/Application Support/Focus Tracker/`. Use the executable belonging to the history you want to manage. For example, to back up the installed history to a dated folder, run

```bash
APP="$HOME/Applications/Focus Tracker.app/Contents/MacOS/Focus Tracker"
"$APP" --backup "$HOME/Documents"
```

Quit the app before using `--restore BACKUP_FOLDER` or `--import-data DATA_FOLDER`. Restore sets the previous data aside. Import adds missing sessions and leaves existing ones intact. Backups, exports and folders set aside during restore can retain records deleted later. Treat them as private.
