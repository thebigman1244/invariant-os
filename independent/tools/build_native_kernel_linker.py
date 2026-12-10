"""Bootstrap the IVX2 linker for a bounded kernel module and boot probe."""

from build_native_tool import build_tool


if __name__ == "__main__":
    build_tool("native-kernel-linker.s", __doc__, data_pages=5)
