# Build evidence helpers

`latest_upstream.py` requires the official upstream branch to match the
reviewed commit in `../UPSTREAM.json`. Network failures and changed commits
stop compilation; they do not silently substitute sources.

`evidence.py` checks original Quartus synthesis, timing and constraint reports.
The build wrapper retains failed reports and any newly generated experimental
RBF without claiming stable or hardware acceptance.

## Compiler environment

The Python wrapper runs on the host and invokes Quartus tools in the immutable
`raetro/quartus@sha256:55442b161163dc7723e3d4917ce046fcb682478365fe9320756c9a4ae7d7d4ce`
image. Its `mister`/`17.0` release is documented as Quartus Lite 17.0.2.602 by
[the image project](https://github.com/raetro/sdk-docker-fpga), and the
[official ao486 build instructions](https://github.com/MiSTer-devel/ao486_MiSTer#building-core)
use the same image family. Python does not depend on the older container OS.
The original version output must identify **17.0.2 Build 602 Lite Edition**
before compilation starts. A different compiler is rejected.

Each compiler command mounts the checkout at the same absolute host/container
path and records the image, complete Docker command and unique container name.
The wrapper removes that container after success, failure or its own timeout;
cleanup failures reject the build. The image pull has a separate timeout and
log, so downloading the image cannot consume the version-probe timeout.
No QSF/QIP version aliases or source-change exceptions are applied. Original
and compiled settings snapshots remain separate, and any tracked-byte change
still rejects the build. The native generated `build_id.v` is captured separately.

Run the rejection tests with:

```sh
python3 -m unittest discover -s llapi/build_helpers -p 'test_*.py' -v
```
