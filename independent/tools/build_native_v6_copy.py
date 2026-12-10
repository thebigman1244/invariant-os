"""Bootstrap the native scoped V6 streamed-copy command."""

from build_native_tool import build_tool


if __name__ == "__main__":
    build_tool("native-v6-copy.s", __doc__, data_pages=1)
