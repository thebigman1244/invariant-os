"""Bootstrap the IVX2 tool that compiles Invariant Language inside the guest."""

from build_native_tool import build_tool


if __name__ == "__main__":
    build_tool("native-compiler.s", __doc__,
               includes=("native-compile-lex.inc", "native-compile-emit.inc",
                         "native-compile-functions-layout.inc", "native-compile-functions-scan.inc",
                         "native-compile-functions-emit.inc", "native-compile-functions-driver.inc"),
               data_pages=5)
