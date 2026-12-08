# ZeroRef

Find and report unused and write-only symbols in TI C2000 C code.

ZeroRef analyzes C sources written for TI C2000 microcontrollers and reports
struct members, global variables and static variables that are never used, or
that are written but never read. It only reports; it never changes the code.
It works from the command line, independent of Code Composer Studio.

> **Status:** v0.1.0, the first release. Install and first steps:
> [docs/install.en.md](docs/install.en.md) (Turkish: [docs/install.tr.md](docs/install.tr.md)).

## License

[MIT](LICENSE)
