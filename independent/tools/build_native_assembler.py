"""Bootstrap the IVX2 tool that assembles source inside Invariant OS."""

from build_native_tool import build_tool


if __name__ == "__main__":
    build_tool("native-assembler.s", __doc__, includes=("native-encode.inc", "native-memory.inc"),
               data_pages=9, supports_include=True, supports_kernel=True)
