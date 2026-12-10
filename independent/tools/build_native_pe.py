"""Bootstrap the IVX2 tool that wraps a position-independent EFI payload."""

from build_native_tool import build_tool


if __name__ == "__main__":
    build_tool("native-pe.s", __doc__, data_pages=4)
