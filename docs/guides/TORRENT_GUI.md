# TJ Torrent GUI

The native GUI is the default for TJ Torrent. Build the GUI and downloader
from the repository root and keep the executables together.

```sh
bash scripts/bootstrap/bootstrap.sh -O0
./tjc-stage2-rebuilt build examples/tj-torrent.tj -O3 -o tj-torrent
./tjc-stage2-rebuilt build examples/tj-torrent-native-gui.tj -O3 -o tj-torrent-native-gui
./tj-torrent-native-gui
```

Choose a **.torrent** file, a destination file or directory, and **Start**.
The downloader verifies pieces and reports verified bytes. The GUI stays
responsive while the child runs. **Stop** terminates the child and leaves
verified resume data available. The activity log expands as the window grows.

See the
[native GUI guide](NATIVE_GUI_TJ.md#independent-torrent-gui) for packaging.
On macOS, package the app with its downloader using:

```sh
sh dist/scripts/package-gui-app.sh ./tj-torrent-native-gui TJTorrentNative.app --companion ./tj-torrent
open TJTorrentNative.app
```

Run the end-to-end qualification with both compilers. The test downloads
from a local peer, checks invalid input and cancellation, verifies link
dependencies, and repeats the checks after relocating the application.

```sh
sh scripts/test/test-native-torrent-gui.sh ./tjc ./tjc-stage2-rebuilt
```
