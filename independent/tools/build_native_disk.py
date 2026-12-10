"""Bootstrap the IVX2 tool that packages a sparse native installer payload."""

from build_native_tool import build_tool


if __name__ == "__main__":
    build_tool("native-disk.s", __doc__, data_pages=7)
