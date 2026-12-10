"""Bootstrap the IVX2 tool for scoped IVKB creation and extension."""

from build_native_tool import build_tool


if __name__ == "__main__":
    build_tool("native-kernel-bundler.s", __doc__, data_pages=2)
