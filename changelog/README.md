# Change files

A pull request that changes code adds its own small file here and leaves `CHANGELOG.md` alone. Two pull requests then never edit the same line, so the changelog cannot cause a merge conflict.

1. Name the file after the change and its type, for example `mono-sound.fixed.md`. The types are `added`, `changed`, `deprecated`, `removed`, `fixed` and `security`.
2. Write one entry as plain text, without a heading or a bullet:

```text
Mono sound from `compose()` plays at the right speed on both channels.
```

A pull request with two separate changes adds two files. `python scripts/changelog.py` prints everything that waits for the next release, and the release moves it to `CHANGELOG.md`.
