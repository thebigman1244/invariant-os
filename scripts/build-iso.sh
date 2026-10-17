#!/usr/bin/env bash
set -Eeuo pipefail

# Only use this in the supplied disposable container. No host block devices,
# Windows partitions or host bootloaders are targets of any operation here.
if [[ "${INVARIANT_BUILD_CONTAINER:-}" != "1" || "${EUID}" -ne 0 ]]; then
    echo "Use the supplied Docker build on a disposable Linux builder." >&2
    exit 2
fi
if [[ "$(dpkg --print-architecture)" != "amd64" ]]; then
    echo "This prototype requires an amd64 build machine." >&2
    exit 2
fi
if ! grep -q '^VERSION_CODENAME=trixie$' /etc/os-release; then
    echo "The builder must be Debian 13 (trixie)." >&2
    exit 2
fi
if [[ -e /build/invariant-started ]]; then
    echo "This build directory was already used; create a fresh container." >&2
    exit 2
fi
mkdir -p /out /build/live /build/package
if [[ -n "$(find /out -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
    echo "The output directory must be empty. Move earlier results first." >&2
    exit 2
fi
touch /build/invariant-started
exec > >(tee /out/build.log) 2>&1

cd /src
python3 scripts/check.py --strict-tools
# live-build excludes this udeb by default, leaving installed live copies with
# only disabled CD-ROM sources. Include it and ask anna to load it normally.
python3 scripts/prepare-installer.py /usr/share/live/build/data/debian-cd/trixie
python3 scripts/make-deb.py --output /build/package
cp -a /src/live/. /build/live/
mkdir -p /build/live/config/packages.chroot
cp /build/package/*.deb /build/live/config/packages.chroot/
chmod +x /build/live/auto/config
find /build/live/config/hooks -type f -name '*.hook.*' -exec chmod +x '{}' +

cd /build/live
lb config
lb build
# Keep package-status changes made by live-build visible: never deliver an image
# whose pinned generation became stale after its chroot hook.
chroot /build/live/chroot /usr/bin/invariant-runtime status --image
cp chroot/usr/share/invariant/managed-image.json /out/managed-image.json
chroot /build/live/chroot /usr/bin/python3 -I - > /out/managed-runtime-provenance.json <<'PY'
import sys
from pathlib import Path
sys.path.insert(0,'/usr/lib/invariant')
from managed_runtime import open_image_runtime,_read_root
runtime=open_image_runtime()
sys.stdout.buffer.write(_read_root(runtime.expected.runtime_files/'share/invariant/runtime-provenance.json',16*1024*1024))
PY
python3 /src/scripts/check-boot-menu.py binary > /out/boot-menu.json
# A package-list edit alone is insufficient: verify both the installer payload
# and anna's load list in the generated image tree before delivering an ISO.
mapfile -t mirror_udebs < <(find binary/pool-udeb -type f -name 'apt-mirror-setup_*.udeb')
if [[ "${#mirror_udebs[@]}" -ne 1 ]] || ! grep -qxF apt-mirror-setup binary/.disk/udeb_include; then
    echo "The generated installer is missing network-mirror setup." >&2
    exit 1
fi

mapfile -t images < <(find /build/live -maxdepth 1 -type f -name '*.iso')
if [[ "${#images[@]}" -ne 1 ]]; then
    echo "Expected one completed ISO, found ${#images[@]}." >&2
    exit 1
fi
version=$(python3 -c 'import json; print(json.load(open("/src/release.json"))["version"])')
cp "${images[0]}" "/out/invariant-os-${version}-amd64.iso"
cp /build/package/*.deb /out/
cp /src/release.json /out/
chroot /build/live/chroot dpkg-query -W -f='${binary:Package}\t${Version}\n' > /out/packages.tsv
cp /src/docs/LIVE-TESTING.md /out/LIVE-TESTING.md
python3 /src/scripts/build-info.py /out/build-info.json
cd /out
sha256sum ./*.iso ./*.deb > SHA256SUMS
printf '\nBuild files created. A successful build is NOT a passed VM boot test.\n'
