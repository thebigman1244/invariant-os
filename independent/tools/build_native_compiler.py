"""Bootstrap the IVX2 tool that compiles Invariant Language inside the guest."""

from build_native_tool import build_tool


if __name__ == "__main__":
    build_tool("native-compiler.s", __doc__,
               includes=("native-compile-lex.inc", "native-compile-emit.inc"), data_pages=3)
