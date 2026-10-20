# Start here

The current source is **0.5.0-alpha4**, based on the newer 0.4 branch
rather than the original main-branch starter. It adds a native language/compiler
prototype, a custom terminal and an experimental interactive live installer.

Ongoing development uses the E: source checkout with Windows/WSL and x86-64 CI.
The Pi's PC emulation is too slow for regular interactive use. Preserve its
working disk and backup, and keep image candidates private. The user
decides when it is ready to move toward physical dual boot and publication;
see the [development order](docs/ROADMAP.md#development-order).

The saved alpha3 ISO passed BIOS/UEFI X11 live boots, a fresh UEFI installation
and an installed native Wayland desktop check. Alpha4 changes the normal live
entry to Wayland and adds explicit X11 compatibility/fail-safe entries; its
new ISO needs independent boot and install gates. The Pi guest is an older build.
Start a project using `ivc new hello`, then `cd hello`
and `ivc run`. See [project commands](docs/LANGUAGES.md#projects-ivc-02--os-source-alpha2).
Use `ivc run --isolated` for a fresh offline console instance. See the full
[release requirements](docs/RELEASE-READINESS.md) and [security model](SECURITY.md).

1. Read [validation](docs/VALIDATION.md) for actual results.
2. Get every asset from the specific build's private draft release into one
   folder. Run `python assemble-iso.py` to reconstruct and verify the ISO.
3. Read the latest `boot-evidence-RUN-ATTEMPT.zip` for BIOS/UEFI results. A successful image build alone
   does not show that it reaches the desktop.
4. Test the live image in a fresh VM with 4 GB RAM and no attached personal
   disks. The default entry starts the temporary live desktop.
5. Open Invariant Terminal in Center and try the packaged examples:

```bash
ivc run /usr/share/invariant/examples/hello.iv
ivc run /usr/share/invariant/examples/fibonacci.iv
ivc run /usr/share/invariant/examples/hello.ivl
ivc build /usr/share/invariant/examples/hello.iv -o ./hello
./hello
```

The `live` account is temporary. Source examples and the offline language guide
are included in the image. Invariant Terminal uses Bash; standard programming
tools and Konsole are also included. The two new languages are small alphas,
without functions, imports or a general standard library yet.

The separate installer boot-menu entry uses Debian Installer in live mode to
copy Invariant's filesystem. It is experimental: the required installation and
Windows dual-boot tests are listed in [INSTALLATION.md](docs/INSTALLATION.md).
The earlier `36add91` ISO needs an installed APT source repair; the current Pi VM
is repaired and has passed the stronger installed-system checks. The rebuilt
`e9f98e2` image includes the mirror component and passes BIOS/UEFI live tests.
All 16 fresh installed-system checks and clean shutdown passed without a
repair. See the validation record.
Inspect the real PC's disk/EFI/encryption layout and complete those VM tests
before attempting physical installation. No host partitions are changed by
building the project or running its diskless boot checks.

Development details: [0.5 components](docs/DEVELOPMENT-0.5.md),
[languages](docs/LANGUAGES.md), [roadmap](docs/ROADMAP.md).
Earlier 0.2/0.3/0.4 documents describe the components introduced at those stages.
