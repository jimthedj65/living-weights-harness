# TensorFold: follow-up checks on the items first listed as "not covered"

Run 8 December 2026 against the same mirror of `ashhart/TensorFold` (taken 6 December 2026). This extends [REPORT.md](REPORT.md) and [BUILD-VERIFICATION-1.3.10.md](BUILD-VERIFICATION-1.3.10.md).

Facts only. Each item says what was done, what was found, and what is still open.

## Status

| Item | Status | Finding |
|---|---|---|
| Windows Vulkan zip, 1.3.10 | verified | rebuilt zip is bit-identical; shaders match source apart from a one-byte compiler version stamp |
| `tensorfold-engine` Metal archive, 1.3.10 | verified | same binary and grammar library as the macOS archive already checked |
| `mlx_tf` macOS archive, 1.3.10 | **not reproduced** | close to a source build but the code section differs; see section 3 |
| Desktop app 1.0.0 | partly checked | Apple-notarized; bundled engine matches the 1.2.0 release; the app's own code was not rebuilt |
| Homebrew install path | verified | formula points at the verified archive; an installed copy matches the published file |
| A second version (1.2.9, macOS) | verified | same result pattern as 1.3.10 |
| Source audit | not done | outbound network surface listed only; see section 7 |
| Independent second rebuild | not done | still one person, one machine |

## 1. Windows Vulkan zip (1.3.10)

Published file: `tensorfold-1.3.10-windows-x86_64-vulkan.zip`, sha256 `56e75f9de1b065980eeed7bc3673c9e2ae43d736e91760c741f0b761fe905ecf`.

The release step builds the Windows executable from source but takes 28 precompiled GPU shader images as an input. So this was checked in two halves.

**Executable.** The 28 shader images were extracted from the published `vulkan_tf.exe` ([tools/spvscan.py](tools/spvscan.py)) and fed back into the documented release command:

```sh
zig build dist-vulkan-tf-windows -j2 -Dversion=1.3.10 \
  -Dstandalone-qwen4-tokenizer=TOKENIZER_DIR \
  -Ddist-vulkan-shaders=EXTRACTED_SPV_DIR -Ddist-vulkan-include=Vulkan-Headers/include
```

- Tokenizer files: taken from the published archive; the build checks them against hashes pinned in the source.
- Vulkan headers: `KhronosGroup/Vulkan-Headers` at `73622037ccd882a139502ab40c5e01e73bf14808`.
- Result: the rebuilt zip has the same sha256 as the published zip. `vulkan_tf.exe` inside is `3f9518d4ab1bae0851796be673486668c79ac9186f2c8cbadf19be2f729cc79a` in both.

**Shaders.** The 28 images were then compiled from the GLSL sources in `zig/kernels/vulkan/` with `glslc --target-env=vulkan1.2`, unoptimized (shaderc 2023.8 on Ubuntu 24.04; recipe in [tools/compile-vulkan-shaders.sh](tools/compile-vulkan-shaders.sh)).

- All 28 are the same size as the published images.
- Each differs in exactly one byte, at offset 8: the compiler's version number in the file header (10 in the published images, 11 in mine).
- The source-file and define mapping for each image is not written down in the repository; it was inferred from the shader sources. That it reproduces all 28 confirms the mapping.

Hash lists: [published-vulkan-shaders-1.3.10.sha256](published-vulkan-shaders-1.3.10.sha256), [rebuilt-vulkan-shaders-1.3.10.sha256](rebuilt-vulkan-shaders-1.3.10.sha256).

## 2. `tensorfold-engine` Metal archive (1.3.10)

`tensorfold-engine-1.3.10-darwin-arm64-metal.tar.gz`, sha256 `fe20daf2bc15a60ceabde20d5e4051fb58b42181c732a3904e98e4a147ba35d2`.

It contains `bin/tensorfold-native` (`e5597ce8…cd11`) and `lib/libtfgrammar.dylib` (`3982aa2a…9809`). Both are byte-identical to the files in the macOS archive verified earlier.

## 3. `mlx_tf` macOS archive (1.3.10): not reproduced

`tensorfold-1.3.10-macos-arm64-mlx_tf.tar.gz`, sha256 `23e87ef60eb88e3777f3f31e15c543123621d8dfa8b301a6cfa9e6a127ee1e77`; `bin/mlx_tf` is `c488169d0edd1f46f443fcd0672e764766b46a35a3c1c4d403e3bd9e135a369c`, 4,120,928 bytes.

- **Packaging:** the release step (`dist-mlx-tf`) does not build this executable. It packages a prebuilt one passed in with `-Ddist-mlx-tf-binary`. The packaging notes describe it as coming from "the separately owned Qwen4 frontend build".
- **Source build:** `zig build mlx-qwen4-build` at the tag builds the same engine from source.
- **What matches:** the string section is byte-identical, and the constant and data sections are the same size.
- **What differs:** the published code section is 2,556,104 bytes; mine is 2,563,328 (7,224 bytes, 0.3% larger). Because the code is laid out differently, most other bytes differ too.
- **What was tried:** building for Apple M1, M2, M4 and generic targets; building at four earlier commits (`653995230b`, `4002ad3b6d`, `21a59be13c`, `843d0a25ce`); building with debug info stripped (which gives 2,427,652 bytes, smaller than the published one). None reproduced it.
- **Version label:** the published binary contains the version string `TensorFold mlx_tf 0.4.0` and no `1.3.10`. The packaging notes say its `--version` must print `TensorFold mlx_tf 1.3.10`.

Conclusion: the published `mlx_tf` is consistent with a build of the public source under settings I could not determine. It is not verified. Nothing found points to added functionality, but a byte-level match is the only thing that would rule it out.

## 4. Desktop app 1.0.0

`TensorFold-1.0.0-arm64.zip`, sha256 `f501e457952408adbe356049b94e87e6516c1be0a5a5f35bdf74c32411fc7bd5`; `TensorFold-1.0.0-arm64.dmg`, sha256 `a673279fb5abbd2e1fe0f44882deecd6eddb16745264fe7b038b8586ecdd58cc`. This is the only app release in the mirror. The app was unpacked, not run.

- **Signature:** signed with an Apple Developer ID certificate (team `DF57Y7HUT7`), signature timestamp 2 November 2026, notarization ticket stapled. macOS Gatekeeper reports "accepted, Notarized Developer ID".
- **Bundled engine:** labelled 1.2.0. Every section of its `tensorfold-native` and `libtfgrammar.dylib` is identical to the published 1.2.0 release files; the remaining differences are the Developer ID re-signing.
- **Engine download on the same release:** `tensorfold-engine-1.2.1-darwin-arm64-metal.tar.gz` contains the same binary as the published 1.2.1 release.
- **Not checked:** the app's own code (a 195 MB Electron bundle) was not rebuilt from source, and neither engine version (1.2.0, 1.2.1) was itself rebuilt.

## 5. Homebrew install path

- The tap's formula at the mirror date installs `tensorfold-1.3.10-macos-arm64.tar.gz` with sha256 `0ec7f60b3ba2f8159c1f70e7413b37f0ef968f7031a3d62f35c8e074fb3f9a73`, which is the archive verified in the main report.
- The formula copies the archive's files into place, builds `libjpeg-turbo` 3.1.4.1 from its upstream source (checksum pinned), and adds two symlinks. It runs nothing else.
- A machine with 1.2.9 installed through Homebrew was checked: the installed `tensorfold-native` is byte-identical to the one in the published 1.2.9 archive (`7996ad177f9c7983deee3354fe189bab55b5f6dbc65fd2d84a1a57159e976da6`). The installed `libtfgrammar.dylib` matches in all 17 sections; it differs only where Homebrew rewrites the library's install path and re-signs it.

## 6. A second version: 1.2.9 (macOS)

Tag `v1.2.9`, commit `6b9de695104b6b8b30c20458da87ac06c9480289`. Same toolchain and command as the 1.3.10 macOS build, with `-Dversion=1.2.9`.

| | Published | Rebuilt |
|---|---|---|
| `tensorfold-native` size | 16,656,064 | 16,656,064 |
| `tensorfold-native` sha256 | `7996ad177f9c7983deee3354fe189bab55b5f6dbc65fd2d84a1a57159e976da6` | `01cdd465f9c07ea47fa3a0bd83aa68b0caa908f71255a8b7e9f89b29b7151d0f` |
| `libtfgrammar.dylib` sha256 | `39fb8edb3492bea7807e52eed9971a873fe8b6c101e44c687422fa0903b73c25` | identical |

6,654 bytes differ, in the same places as 1.3.10: 23 in the header (build ID and SDK version stamps), 4,748 inside the embedded Metal shader libraries, 1,883 in the code signature. Code, strings and data are identical. The Linux builds of 1.2.9 were not rebuilt.

## 7. Outbound network surface (not an audit)

This lists where the 1.3.10 native binary can reach out, from the web addresses embedded in it and the source files that open outbound connections. It does not trace every code path.

| Destination | Used by, per the source |
|---|---|
| `huggingface.co`, `github.com`, `raw.githubusercontent.com` | model download (`tensorfold pull`) and model metadata |
| `tensorfold.dev/api/benchmarks/v1` | benchmark result upload; the source file describes it as opt-in, with a login step |
| `duckduckgo.com`, `api.search.brave.com` | the built-in web search tool a model can call |
| any URL | the built-in web fetch tool, and fetching images given by URL in a request |
| `pypi.org`, `registry.npmjs.org`, `crates.io` | named in the web tool's source files |
| `cdn.jsdelivr.net` | one pinned JavaScript library for the web UI, with an integrity hash |
| `127.0.0.1` | command-line clients talking to the local server |

The word "telemetry" appears in the source as the name of per-request engine counters returned to the local caller; whether anything else reports usage was not traced. The Windows `vulkan_tf.exe` and the `mlx_tf` binary contain no web addresses.

Separately, the repository's contributor instructions describe a coordination tool for people running coding agents against the repo, which reports session details to the maintainer's site. That concerns contributors' tooling, not the released binaries.

## Still open

- **`mlx_tf` 1.3.10:** not reproduced (section 3).
- **Desktop app code:** not rebuilt.
- **Other versions:** only 1.3.10 (all platforms) and 1.2.9 (macOS) were rebuilt, out of 74 releases.
- **Metal shaders:** on both versions 4,748 bytes inside the embedded Metal libraries differ (hash fields plus scattered bytes), consistent with a different Metal compiler version; not proven equivalent.
- **Source audit:** not done.
- **People, accounts and money:** not addressed.
- **Independence:** one person, one machine.
