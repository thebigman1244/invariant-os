"""Bootstrap the IVX2 tool that generates the kernel interrupt vector table."""

from build_native_tool import build_tool


if __name__ == "__main__":
    build_tool("native-vector-table.s", __doc__, data_pages=2)
