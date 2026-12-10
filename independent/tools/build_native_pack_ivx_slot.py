"""Bootstrap the scoped IVX1 writer for the kernel's empty include slots."""

from build_native_tool import build_tool


if __name__ == "__main__":
    build_tool("native-pack-ivx-slot.s", __doc__, data_pages=9)
