# OpenURL Prefs

A ReAction preferences editor for OpenURL 7.18 on AmigaOS 3.2 and 68020
or later. Install the original OpenURL package and start the editor as
`Prefs/OpenURL`. Keep the original `openurl.library`, command and catalogs.

## Build

Use a local Git checkout of [libopenurl](https://github.com/jens-maus/libopenurl)
that contains commit `21eefc6424b59013e6da8a7a09410e19bbafb9f9`.

```sh
make UPSTREAM=/path/to/libopenurl
```

The build stages the upstream ReAction editor, headers and locale inputs in a
temporary directory, applies this project's editor patch, and uses Docker
with the image pinned in `config/gcc-image`. The output is `build/OpenURL`.
The default upstream path is `../openurl-reaction`, the local port checkout.
The split reproduces the editor at port revision
`b475c174f179d29119bddf8b85cf0744f52f95f4`. See [COPYING](COPYING) and the
source notices preserved by the patch.

## Verify

```sh
python3 -B tests/winuae/smoke.py --editor build/OpenURL
```

The runner uses the local BestClassicWB references, the Launcher Benchmarks
WinUAE kit and the serial session helper from the sibling `fblit-prefs`
checkout. Use `--help` for path overrides. The original OpenURL editor,
runtime and guest disks are external test inputs.
