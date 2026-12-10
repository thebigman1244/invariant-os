"""Verify that guest assembly includes only its explicitly supplied dependency."""

from dataclasses import replace
import subprocess
import sys

from directory_volume import Entry, EntryType
from native_assembler_qemu import OLD_EXECUTABLE, exit_status
from native_data_directives_qemu import HEADER, clang_reference
from native_memory_qemu import run_assembly_fixture
from run_qemu import ROOT

from language.assembler import AssemblyError, assemble_source


DEPENDENCY = "boot/scoped-abi.inc"
OUTPUT = "/notes/include.ivx"
INCLUDE = f'.include "{DEPENDENCY}"'
MAIN = HEADER + f"""start:
    call .Lcalculate
    mov eax,1
    int 0x80
    ud2
{INCLUDE}
.Lcontinuation:
    add edi,IMAGE_VERSION
    ret
"""
DEPENDENCY_HELPER = """
.equ ScopedStatusBase, IMAGE_HEADER + CTX_ROOT
.Lcalculate:
    mov edi,ScopedStatusBase
    call .Lcontinuation
    ret"""
RUN = f"run {OUTPUT}".encode("ascii")
PRIOR = RUN, exit_status(17)
READY = RUN, exit_status(73)


def assemble_include(source, status=0, dependency="/" + DEPENDENCY):
    args = f"run assembler.ivx {source} {OUTPUT}"
    if dependency is not None:
        args += f" {dependency}"
    return args.encode("ascii"), exit_status(status)


def path_binding_probe(dependency):
    return assemble_source(HEADER + f"""start:
    mov r12,rdi
    mov r13,rsi
    mov r14,rdx

    mov rdi,r14
    lea rsi,[rip + .Ldependency]
    mov edx,{len(DEPENDENCY)}
    mov eax,44
    int 0x80
    test rax,rax
    jne .Lfail

    mov rdi,r12
    lea rsi,[rip + .Ldependency]
    mov edx,{len(DEPENDENCY)}
    mov eax,44
    int 0x80
    cmp rax,-13
    jne .Lfail

    mov rdi,r13
    lea rsi,[rip + .Loutput]
    mov edx,{len(OUTPUT)}
    mov eax,44
    int 0x80
    cmp rax,-13
    jne .Lfail

    mov rdi,r14
    mov esi,0x40004fff
    mov edx,2
    mov eax,44
    int 0x80
    cmp rax,-14
    jne .Lfail

    mov rdi,r14
    xor esi,esi
    mov edx,0x40004000
    mov r10d,1
    mov eax,13
    int 0x80
    cmp rax,1
    jne .Lfail
    mov edx,0x40004000
    cmp byte ptr [rdx],{ord(dependency[0])}
    jne .Lfail

    mov edi,73
    jmp .Lexit
.Lfail:
    mov edi,1
.Lexit:
    mov eax,1
    int 0x80
    ud2
.Ldependency: .ascii "{DEPENDENCY}"
.Loutput: .ascii "{OUTPUT}"
""")


def check_native_include(configuration, scratch, image, clang, timeout, evidence):
    scratch.mkdir()
    dependency = (ROOT / "boot/abi.inc").read_text(encoding="ascii") + DEPENDENCY_HELPER
    if dependency.endswith("\n"):
        raise RuntimeError("native include fixture must exercise an unterminated dependency line")
    reference_dependency = scratch / DEPENDENCY
    reference_dependency.parent.mkdir()
    reference_dependency.write_text(dependency, encoding="ascii")
    reference = clang_reference(MAIN, clang, scratch)
    absolute = MAIN.replace(DEPENDENCY, "/" + DEPENDENCY)
    hosted = assemble_source(MAIN, include_file=(DEPENDENCY, dependency))
    if reference != hosted or assemble_source(absolute, include_file=(DEPENDENCY, dependency)) != reference:
        raise RuntimeError("hosted assembly of the include fixture differs from Clang")

    binary = scratch / "assembler.ivx"
    subprocess.run([sys.executable, str(ROOT / "tools/build_native_assembler.py"), str(binary),
                    "--clang", clang, "--with-include"], check=True, timeout=timeout)
    boot, depname = DEPENDENCY.split("/")
    files = (
        Entry(2, 1, EntryType.DIRECTORY, "notes"),
        Entry(3, 1, EntryType.FILE, "assembler.ivx", binary.read_bytes()),
        Entry(4, 1, EntryType.DIRECTORY, boot),
        Entry(5, 4, EntryType.FILE, depname, dependency.encode("ascii")),
    )
    output = Entry(9, 2, EntryType.FILE, "include.ivx", OLD_EXECUTABLE)
    published = replace(output, data=reference)
    wrong_path = f"/wrong/{depname}"
    for binding in (None, (wrong_path, dependency)):
        try:
            assemble_source(MAIN, include_file=binding)
        except AssemblyError:
            pass
        else:
            raise RuntimeError("hosted assembler accepted a missing or different include path")
    positive = files + (
        Entry(6, 1, EntryType.DIRECTORY, "wrong"),
        Entry(7, 6, EntryType.FILE, depname, dependency.encode("ascii")),
        Entry(8, 1, EntryType.FILE, "main.asm", MAIN.encode("ascii")),
    )
    example = scratch / "relative-include"
    relative_log = run_assembly_fixture(
        configuration, example, image, timeout, positive + (output,), positive + (published,), 2,
        [PRIOR, assemble_include("main.asm", 1, None), PRIOR,
         assemble_include("main.asm", 1, wrong_path), PRIOR,
         (f"run assembler.ivx main.asm {OUTPUT} missing.inc".encode("ascii"), b"Cannot run file"),
         assemble_include("main.asm"), READY,
         assemble_include("main.asm", 1, wrong_path), READY], [READY], version=5,
    )

    malformed = {
        "duplicate.asm": MAIN.replace(INCLUDE, INCLUDE + "\n" + INCLUDE),
        "unclosed.asm": MAIN.replace(INCLUDE, INCLUDE[:-1]),
        "traversal.asm": MAIN.replace(DEPENDENCY, f"{boot}/../{DEPENDENCY}"),
    }
    invalid = files + tuple(Entry(index, 1, EntryType.FILE, name, source.encode("ascii"))
                            for index, (name, source) in enumerate(malformed.items(), 6)) + (output,)
    invalid_log = run_assembly_fixture(
        configuration, scratch / "invalid-include", image, timeout, invalid, invalid, 1,
        [PRIOR, *(command for name in malformed for command in (assemble_include(name, 1), PRIOR))],
        [PRIOR], version=5,
    )

    nested = MAIN.replace(DEPENDENCY, "nested.inc")
    variants = files + (
        Entry(6, 1, EntryType.FILE, "absolute.asm", absolute.encode("ascii")),
        Entry(7, 1, EntryType.FILE, "nested.asm", nested.encode("ascii")),
        Entry(8, 1, EntryType.FILE, "nested.inc", (INCLUDE + "\n" + dependency).encode("ascii")),
    )
    variants_log = run_assembly_fixture(
        configuration, scratch / "absolute-and-nested", image, timeout, variants + (output,),
        variants + (published,), 2,
        [assemble_include("nested.asm", 1, "nested.inc"), PRIOR,
         assemble_include("absolute.asm"), READY,
         assemble_include("nested.asm", 1, "nested.inc"), READY], [READY], version=5,
    )
    auth = files[0:1] + files[2:] + (
        Entry(6, 1, EntryType.FILE, "probe.ivx", path_binding_probe(dependency)),
        Entry(7, 1, EntryType.FILE, "decoy.inc", dependency.encode("ascii")),
        output,
    )
    probe = f"run probe.ivx decoy.inc {OUTPUT} /{DEPENDENCY}".encode("ascii")
    authority_log = run_assembly_fixture(
        configuration, scratch / "include-authority", image, timeout, auth, auth, 1,
        [PRIOR, (probe, exit_status(73)), PRIOR], [PRIOR], version=5,
    )
    if evidence:
        (evidence / "native-assembler-include.txt").write_bytes(
            relative_log + invalid_log + variants_log + authority_log
        )
        (evidence / "native-assembler-include.asm").write_text(MAIN, encoding="ascii")
        (evidence / "native-assembler-include.inc").write_text(dependency, encoding="ascii")
        (evidence / "native-assembler-include.ivx").write_bytes(reference)
        (evidence / "native-assembler-include-seed.raw").write_bytes((example / "source.raw").read_bytes())
        (evidence / "native-assembler-include-export.raw").write_bytes((example / "export.raw").read_bytes())
    print("PASS native assembler includes the scoped dependency, matches Clang, rejects alternate paths "
          "and malformed directives, checks syscall rights, and runs after cold boot", flush=True)
