# Contributing to Invariant OS

Build and boot the independent system before changing it. The [build guide](independent/README.md) lists the host tools and console commands. The [architecture](independent/docs/ARCHITECTURE.md) describes the boot, process, and storage boundaries.

From the repository root:

```sh
cd independent
python3 tools/build.py
python3 -m unittest discover -s tests
python3 tests/check.py --jobs 2 --evidence-dir build/evidence
```

Use regular disk image files with QEMU. The [testing guide](independent/docs/TESTING.md) lists coverage, host requirements, and diagnostic options.

- Keep changes focused. Update the matching format or ABI documentation when changing an on-disk structure or system call.
- Exercise both successful and rejected operations when changing guest memory, capabilities, or file access. Include a fresh boot when changing persistence.
- In a pull request, list the commands you ran, the host and emulator versions, and relevant serial diagnostics. Keep generated images and evidence under the ignored `independent/build/` directory.
- Check the [development roadmap](independent/docs/NEXT-STEPS.md) before starting work that spans multiple subsystems.

Original Invariant OS contributions are covered by the [MIT License](LICENSE). Preserve third-party copyright and license notices for any code or assets you add.
