# Security policy

## Reporting a vulnerability
Please use GitHub's **private vulnerability reporting**: open the *Security* tab of this repository
and choose *Report a vulnerability*. Please do not open a public issue for security problems.
You will get a reply as soon as possible; this is a small hobby project, so there is no fixed schedule.

## What the program is designed to guarantee
- **Offline:** no network access at runtime. A switch at program start refuses connections to other
  computers and name lookups from Python code; every release build is also tested while a Windows
  firewall rule blocks all network access of the program (with a control showing that the rule
  works). Limit: the switch covers Python code; compiled libraries (Qt,
  onnxruntime) do not use the network in this program but are not covered by it.
- **Only your file, only your output:** the program reads the image you pick and writes the files you
  save plus a private temporary folder that it deletes.
- **Hardened input:** files are identified by content (PNG/JPEG only), size and pixel limits apply
  before decoding, and the image is re-encoded without metadata. MusicXML is parsed with `defusedxml`
  (no DTDs, no entities, no external references).
- **Pinned models:** three ONNX model files, verified by SHA-256 on every start. The release contains no
  pickle-style files (`.pt`, `.pth`, `.pkl`, …) that could run code when loaded.
- **Supply chain:** all dependencies are pinned with hashes in `uv.lock` and installed as wheels only;
  GitHub Actions are pinned to commit hashes with read-only tokens; Dependabot proposes updates.

## Known limits
- The Windows program is **not code-signed** (no paid certificate), so SmartScreen may warn. Verify the
  SHA-256 and, if you can, the build provenance (see the README).
- The recognition library (homr) and its dependencies are third-party code. They contain code that
  could use the network (for example to download models); the program never calls it and the kill-switch
  would block it.
- Recognition results can be wrong. This is a quality limit, not a security one, but check the result.

## Supported versions
Only the latest release receives fixes.
