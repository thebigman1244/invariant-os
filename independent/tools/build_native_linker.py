"""Bootstrap the IVX1 tool that links two IVXO objects inside Invariant OS."""

from build_native_tool import build_tool


if __name__ == "__main__":
    build_tool("native-linker.s", __doc__)
