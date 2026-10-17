# Runtime build-root package inventory

`scripts/runtime-sbom.py` exports the package provenance from a managed-runtime
build as SPDX 2.3 JSON. It runs offline and uses only Python's standard library:

```sh
python3 scripts/runtime-sbom.py runtime-provenance.json runtime-build.spdx.json
```

Use `--created YYYY-MM-DDTHH:MM:SSZ` for repeatable creation metadata. The
document namespace depends on its canonical content. Existing output files
are never replaced. Input is bounded regular JSON; duplicate JSON keys,
duplicate package/architecture entries, mismatched architecture suffixes,
invalid package/version fields and missing release records are refused.

The inventory preserves Debian binary package names, full versions including
epochs/revisions, architectures and Package URL identifiers. Recorded source
entries and signed-release hashes remain attached as builder provenance.
This exporter does not reverify those signatures or download any package.

Its scope is the clean Debian build root recorded before runtime assembly.
The runtime copies selected files/configuration and removes elevated bits;
the inventory does not establish that complete original package payloads are
present. Package file analysis is disabled, file checksums are not invented,
and licenses remain `NOASSERTION`. It supplies neither a dependency graph nor
a vulnerability scan. Final runtime/ISO file inventories, source/component
attribution, license review and authenticated release manifests remain open.

The retained successful gate38986419492 produced a 555-package provenance
record. Its exported inventory was validated against the
[official SPDX 2.3 JSON schema](https://github.com/spdx/spdx-spec/blob/v2.3/schemas/spdx-schema.json)
(schema SHA-256 `239208b7ac287b3cf5d9a9af23f9d69863971102a5e1587a27a398b43490b89b`).
Package identifiers follow the
[Package URL specification](https://github.com/package-url/purl-spec).
Schema validity does not certify completeness or security.
