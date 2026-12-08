# TensorFold: independent checks of the published binaries, and which AI agents appear in its history

Checks run 6 to 8 December 2026 against a mirror of `ashhart/TensorFold` taken on 6 December 2026. Follow-up checks on the remaining release files are in [FORENSIC-TRAIL.md](FORENSIC-TRAIL.md).

This is offered as information, not as a position on the dispute around the project. It reports what was checked, what was found and what was not checked.

## Summary

- **Binaries match source (1.3.10):** rebuilding release 1.3.10 from the public source reproduces the published macOS arm64, Linux aarch64 and Linux x86_64 binaries. All code and data sections are byte-identical. The few bytes that differ are build IDs, signatures, version stamps and compiler-generated symbol names.
- **CUDA kernels match source (1.3.10):** all 179 compiled GPU kernel images embedded in the Linux binaries were recompiled from source. 175 are byte-identical; the other 4 differ only in symbol names, with identical machine code.
- **Windows build matches source (1.3.10):** the rebuilt Windows Vulkan zip is bit-identical to the published one, and its 28 GPU shaders match the source apart from a one-byte compiler version stamp.
- **A second version matches (1.2.9, macOS):** same result pattern as 1.3.10.
- **One file is not reproduced:** the standalone `mlx_tf` macOS binary for 1.3.10 is close to a source build but does not match it, and the release process packages it as a prebuilt input. It is unverified.
- **Release downloads are intact:** every published checksum file in the release history matches its download (134 of 134).
- **AI agents are named in the history:** about 560 commits carry an AI co-author line, from 47 authors. Almost all are from outside contributors. The maintainer's own commits rarely name a tool.

No hidden code was found in the binaries that were reproduced. That finding is limited to the files and versions listed here; see "Not covered".

## 1. Mirror and release archive

| Item | Value |
|---|---|
| Repository mirror | all branches and tags, 75 tags, `main` at `ecb6eff2cd` |
| Commits | 14,568 on `main`; 52,882 across all branches |
| Releases archived | 74 releases, 399 files, 6.2 GB |
| Download sizes | all match the sizes GitHub reports |
| Published checksums | 134 of 134 `.sha256` files match their download |
| Issues and pull requests | 6,624 archived, with 22,780 comments |

23 older tags have no downloadable files attached, so there was nothing to archive for them.

## 2. Rebuild of 1.3.10 from source

Source: tag `v1.3.10`, commit `45aae07beacc2100ff9c72988b0d95878bd3615f`.

| Published binary | Size matches | Bytes that differ | What the differing bytes are |
|---|---|---|---|
| macOS arm64 `tensorfold-native` | yes (25,606,928) | 6,646 | build ID, SDK version stamps, Metal library hashes and version bytes, code signature |
| Linux aarch64 `tensorfold-native` | yes (330,711,336) | 485 | compiler-generated symbol names in four CUDA kernel images |
| Linux x86_64 `tensorfold-native` | yes (334,000,136) | 485 | the same symbol names |
| `libtfgrammar` (all three) | yes | 0 | identical |

Full steps, toolchain versions and hashes are in [BUILD-VERIFICATION-1.3.10.md](BUILD-VERIFICATION-1.3.10.md). Anyone with an Apple silicon Mac and Docker can repeat it.

One part is explained but not proven: 955 bytes inside the three embedded Metal shader libraries differ in a way consistent with a different Metal compiler version. The compiled shaders were not shown to be equivalent instruction for instruction.

## 3. CUDA kernel chain

The Linux binaries embed GPU kernels compiled ahead of time, which is where code could sit without appearing in a normal source build. These were checked separately.

- The published binaries are stamped "Cuda compilation tools, release 13.0, V13.0.88".
- The same compiler (`cuda-nvcc-13-0=13.0.88-1`, from NVIDIA's own package repository) was installed in a container and used to compile every kernel from the tagged source, for the five GPU targets the release uses (`sm` 80, 86, 110, 120, 121).
- 179 images were produced, the same number found inside the published binary.
- 175 are byte-identical to the published ones.
- 4 (`ernie5_5_index`, `glm_index`, `ernie5_5_hca`, `glm_glue`) differ only in names of the form `_INTERNAL_<8 hex digits>_…`, which the compiler generates per build. Their machine code is identical.

Hashes of all 179 rebuilt images are in [rebuilt-fatbins-1.3.10.sha256](rebuilt-fatbins-1.3.10.sha256).

## 4. AI agents named in the commit history

Counted from co-author lines and agent markers across all branches of the mirror.

| Agent named | Commits |
|---|---|
| Claude Opus 5.5 (including 9 marked "1M context") | 494 |
| Devin | 37 |
| Claude Sonnet 5.5 | 11 |
| Claude Fable 5.1 | 9 |
| Cursor | 7 |
| Claude Opus 4.8 | 1 |

Other markers:

- **Claude Code session lines:** 209 commits carry a `Claude-Session` line, all from outside contributors.
- **Devin "generated with" lines:** 44 commits.
- **Commits authored under an agent's name:** Devin 2, Codex 1.

What this does and does not show:

- **Mostly contributors:** of the roughly 560 commits with an AI co-author line, 3 are the maintainer's, all naming Devin, in November 2026.
- **Maintainer's tooling is mostly unrecorded:** the maintainer account wrote about 57% of `main` and those commits almost never name a tool. Two of the maintainer's branches use the `codex/` prefix, replies are signed "Synthena (Ash's Agent)", and the maintainer publishes a tool for coordinating several coding agents on one repository. None of that identifies a model.
- **The first version is unattributed:** the public history starts on 25 September 2026 with a single commit of 79 files and no AI attribution. Which tool, if any, wrote it cannot be determined from the public record.
- **A floor, not a total:** co-author lines are optional. Agents that left no line are not counted.

## 5. Functional testing of Living Weights

Separately from the provenance checks, the Living Weights feature (teaching a running model new facts) was tested with a 155-question panel across releases 1.1.1, 1.2.5 and 1.2.9. These tests measure whether the feature works, not whether the project is trustworthy.

Latest run (1.2.9, drift gate on):

| Measure | Result |
|---|---|
| Lessons the gate kept | 5 of 29 |
| Taught facts recalled | 9 of 40 |
| Private facts leaked into unrelated answers | 0 of 20 |
| Control questions still correct | 15 of 15 |
| Unrelated answers that changed | 14 of 115 |

## Not covered

- **`mlx_tf` 1.3.10:** not reproduced from source; unverified. Details in [FORENSIC-TRAIL.md](FORENSIC-TRAIL.md).
- **Desktop app:** signature and bundled engine were checked; the app's own code was not rebuilt.
- **Other versions:** 1.3.10 (all platforms) and 1.2.9 (macOS) were rebuilt, out of 74 releases.
- **The source itself:** a binary that matches its source hides nothing beyond that source. The source has not been audited line by line; only its outbound network destinations were listed.
- **Install path:** the Homebrew formula installs the prebuilt binary, and was confirmed to point at the verified archive. The binaries are ad-hoc signed and do not record the commit they were built from.
- **People, accounts and money:** nothing here addresses who is behind the project, the social media accounts, or donations.
- **Independence:** one rebuild, by one person, on one machine. A second independent rebuild would strengthen it.
