# TensorFold 1.3.10: do the published binaries match the public source?

Checked 6 December 2026. Hashes recomputed 7 December 2026.

## Result

I rebuilt TensorFold 1.3.10 from the public source at the tagged commit and compared the output with the binaries published on the GitHub release.

| Published binary | Size matches | Bytes that differ | What the differing bytes are |
|---|---|---|---|
| macOS arm64 `tensorfold-native` | yes (25,606,928) | 6,646 | build ID, SDK version stamps, Metal library hashes and version bytes, code signature |
| Linux aarch64 `tensorfold-native` | yes (330,711,336) | 485 | compiler-generated symbol names inside four CUDA kernel images |
| Linux x86_64 `tensorfold-native` | yes (334,000,136) | 485 | the same symbol names |
| `libtfgrammar` (all three platforms) | yes | 0 | identical |

All executable code and data sections are byte-identical on all three platforms. I found no code in these binaries that is absent from the source.

This is a statement about whether the binaries match the source. It is not a review of what the source does, and it says nothing about the people or accounts involved.

## What was compared

| Item | Value |
|---|---|
| Repository | `ashhart/TensorFold`, mirrored 6 December 2026 |
| Tag | `v1.3.10` (tag object `8702fea0c3ecd06fc8940b17f6855f09c5b3d6a4`) |
| Commit | `45aae07beacc2100ff9c72988b0d95878bd3615f`, dated 4 December 2026 23:56 UTC |
| Tree | `3a91393b42fb2b211538459f5d565e4968294daf` |
| Zig | 0.17.0 (macOS arm64 archive sha256 `b607e9b9234790a008116ae5bdb71c6243b84b9fb42a53a9e70fde41c06c536a`) |
| xgrammar | `v0.2.8`, commit `97787376faee5ed8466cfad57c99855e4ce2f6aa` |
| CUDA compiler | `cuda-nvcc-13-0=13.0.88-1` from NVIDIA's Ubuntu 24.04 arm64 (sbsa) repository |
| Build host | Apple silicon Mac, macOS 27.0.1, Xcode 27.0 |

The published Linux binaries carry the stamp "Cuda compilation tools, release 13.0, V13.0.88" in their kernel images, which is how I chose the compiler version.

## Steps

`$W` is an empty working directory. `$MIRROR` is a clone of the repository.

1. **Export the source at the tag**, twice, so the CUDA build has its own tree:

   ```sh
   git -C $MIRROR archive --prefix=src/ v1.3.10 | tar -x -C $W
   git -C $MIRROR archive --prefix=src-cuda/ v1.3.10 | tar -x -C $W
   git clone --branch v0.2.8 https://github.com/mlc-ai/xgrammar $W/xgrammar
   ```

2. **Build the macOS binary** without CUDA kernels (macOS does not use them):

   ```sh
   cd $W/src
   zig build dist -Dversion=1.3.10 -Ddist-host-only=true -Dxgrammar=$W/xgrammar -j2
   ```

3. **Build a compiler-only CUDA image.** No GPU or driver is needed to compile kernels:

   ```dockerfile
   FROM ubuntu:24.04
   RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl xz-utils gnupg g++ && \
       curl -fsSLO https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2404/sbsa/cuda-keyring_1.1-1_all.deb && \
       dpkg -i cuda-keyring_1.1-1_all.deb && rm cuda-keyring_1.1-1_all.deb && apt-get update && \
       apt-get install -y --no-install-recommends cuda-nvcc-13-0=13.0.88-1 cuda-cudart-dev-13-0 && \
       rm -rf /var/lib/apt/lists/*
   RUN curl -fsSL -o /tmp/zig.tar.xz https://ziglang.org/download/0.17.0/zig-aarch64-linux-0.17.0.tar.xz && \
       mkdir /opt/zig && tar -xf /tmp/zig.tar.xz -C /opt/zig --strip-components=1 && rm /tmp/zig.tar.xz
   ENV PATH=/usr/local/cuda-13.0/bin:/opt/zig:$PATH
   ```

4. **Compile the CUDA kernels** inside that image, with `$W/src-cuda` mounted:

   ```sh
   zig build fatbins -Dtarget=aarch64-linux-gnu -Dnvcc=/usr/local/cuda-13.0/bin/nvcc -Dsm=80,86,110,120,121 -j4
   ```

   This produces 179 kernel images in `zig-out/fatbin/`.

5. **Build the full release** on the Mac, embedding those kernel images:

   ```sh
   cd $W/src
   zig build dist -Dversion=1.3.10 -Ddist-fatbins=$W/src-cuda/zig-out/fatbin \
     -Dxgrammar=$W/xgrammar -j2 --prefix $W/full-out
   ```

6. **Compare.** Unpack the published and rebuilt archives side by side, then:

   ```sh
   cmp -l published/bin/tensorfold-native rebuilt/bin/tensorfold-native | wc -l
   ```

   I then mapped each differing byte to its section (Mach-O on macOS, ELF on Linux) to see what it belongs to. For the CUDA side I also located every kernel image inside the published Linux binary by its container signature and compared each one with the image I compiled.

## Hashes

### Published release archives (as downloaded from GitHub)

| File | Size | sha256 |
|---|---|---|
| `tensorfold-1.3.10-macos-arm64.tar.gz` | 14,188,368 | `0ec7f60b3ba2f8159c1f70e7413b37f0ef968f7031a3d62f35c8e074fb3f9a73` |
| `tensorfold-1.3.10-linux-aarch64.tar.gz` | 82,271,756 | `7273f32282456f31ae7fc0c5300dde14aedb1c15b28137a98084ad698f77bb1f` |
| `tensorfold-1.3.10-linux-x86_64.tar.gz` | 82,933,611 | `ee871ee2438b4e4c6a46fcc04fb99f614d72629693906985836c22c2a8c6e483` |

Each matches the `.sha256` file published beside it.

### `bin/tensorfold-native`

| Platform | Published | Rebuilt |
|---|---|---|
| macOS arm64 | `e5597ce82469beb85dff544d2b35e354e627f33b5e813707eccbdaa9a913cd11` | `d63bf6eecf0cb88f61c8ab46cb7cbf53d1f2af42d8e7b1fe70a8e60afc08a35f` |
| Linux aarch64 | `7d1ae0f4075e080088cf0bb1c978afda87bd7080fdca0059ac25026878c0789d` | `ad60c9103bbbe19a887a68442ae66e5e06218e5355ef4ff894684e466f15f4c6` |
| Linux x86_64 | `67d5c91357c240f9e1926ee19f1807b4d79f616825595f9c17ca0b0cc7b90c5f` | `864df1da632843376aaf7c1e019c1fc45666653239eda9f19d92731f08dd4b39` |

The whole-file hashes differ because of the bytes described below. A rebuild on another machine will give a third hash for the same reason; compare by section, not by file hash.

### `lib/libtfgrammar` (published and rebuilt are identical)

| Platform | sha256 |
|---|---|
| macOS arm64 `.dylib` | `3982aa2a0d27c108e08bc37301b2958884a7c846573e1bff60a07b6ebfa39809` |
| Linux aarch64 `.so` | `71f717598c2e959ab7063dc6355b87d4d7f936bbc6e685e84067c1ba18bdc477` |
| Linux x86_64 `.so` | `d28cf847c83d2bf39567cff04f3610e6c36e093c69a7bd951befe87a474ea6d3` |

### Rebuilt CUDA kernel images

Per-file hashes of all 179 are in `rebuilt-fatbins-1.3.10.sha256` beside this document.

## The bytes that differ

### macOS (6,646 bytes)

| Where | Bytes | What |
|---|---|---|
| Mach-O header | 23 | the build's unique ID and the SDK point-version stamps |
| Three embedded Metal shader libraries | 4,748 | each library's hash field, plus 955 scattered bytes |
| Code signature | 1,875 | ad-hoc signature, which is recomputed from the file contents |

The code (`__text`), string and data sections are identical.

The 955 scattered bytes inside the Metal libraries sit where a different Metal compiler version would leave its mark, and the publisher's Xcode point version differs from mine. I did not prove the compiled shaders are equivalent instruction for instruction, so that part is "consistent with a toolchain difference", not "verified identical".

### Linux (485 bytes on each architecture)

- 175 of the 179 CUDA kernel images are byte-identical to the ones I compiled.
- The other 4 (`ernie5_5_index`, `glm_index`, `ernie5_5_hca`, `glm_glue`) differ only in symbol names of the form `_INTERNAL_<8 hex digits>_…`. The compiler derives those 8 digits per build for file-local functions. The kernel machine code in those 4 images is identical.
- Every other section of the binary is identical. All 485 bytes fall inside those symbol names.

### Archive contents

The published archives are about 3.6 MB larger than mine because they also include a Qwen4 tokenizer folder. The build documents this as an optional input; I did not supply it. It is data, not executable code.

## What this does not cover

- **Other release files for 1.3.10:** the Windows Vulkan zip, the `mlx_tf` macOS archive, the `tensorfold-engine` Metal archive and the desktop app were not rebuilt.
- **Other versions:** only 1.3.10 was checked. Earlier and later releases are unverified.
- **Metal shaders:** see above; the difference is explained but not proven equivalent.
- **The source itself:** matching the source means the binary hides nothing beyond it. It does not mean the source has been audited.
- **Install path:** the Homebrew formula installs the prebuilt binary, so users get the published file, not a local build. The binaries are ad-hoc signed and do not embed the commit they were built from.
- **Independence:** this is one rebuild by one person on one machine. A second independent rebuild would strengthen it.
