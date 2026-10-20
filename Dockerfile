FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
ENV INVARIANT_BUILD_CONTAINER=1
ENV PYTHONDONTWRITEBYTECODE=1
RUN apt-get update && apt-get install -y --no-install-recommends \
    live-build debootstrap squashfs-tools xorriso \
    isolinux syslinux-common syslinux-utils \
    grub-pc-bin grub-efi-amd64-bin mtools dosfstools \
    ca-certificates gnupg gpgv debian-archive-keyring cpio file \
    python3 python3-yaml python3-pyte python3-dbus python3-gi gir1.2-glib-2.0 dbus-daemon \
    shellcheck desktop-file-utils gcc binutils libc6-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY . /src
# No dependence on executable flags surviving a browser upload.
ENTRYPOINT ["bash", "/src/scripts/build-iso.sh"]
