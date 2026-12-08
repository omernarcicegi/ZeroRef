# ZeroRef Install and First-Run Guide

## What ZeroRef is

ZeroRef is a command-line tool that finds and reports variables and struct members in the C code of TI C2000 projects that are never used, or that are written but never read. It does not change the code and removes nothing; it only writes a report.

The six cases it finds:

| Rule | Meaning |
| --- | --- |
| unused-global | A global variable is never used |
| write-only-global | A global variable is written but never read |
| unused-static | A static variable is never used |
| write-only-static | A static variable is written but never read |
| unused-member | A struct member is never used |
| write-only-member | A struct member is written but never read |

It reads the settings of the CCS project itself: include paths, defines, build configurations and the C28x, CLA or CM core. It does not need the compiler for the analysis.

Reports are in English; add `--lang tr` to `zeroref analyze` for a report in Turkish.

## Requirements

What the computer needs:

- Windows 10 or 11, and PowerShell (it comes with Windows)
- Internet access during the install (GitHub and PyPI). The analysis needs no internet.
- Code Composer Studio (CCS) and C2000Ware for the project you try. The project needs them, not ZeroRef; they are most likely installed already.

What you do not need to install: Python, Git, the TI compiler, LLVM/Clang or Visual Studio. ZeroRef brings everything it needs when it is installed.

## Install

The install takes about 5 minutes. Run every command in PowerShell; to open it, type "PowerShell" in the Start menu.

**Step 1: Install uv.** uv is a small tool that downloads and installs ZeroRef and the Python it needs. It is used only to install and to update.

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**Step 2: Close the PowerShell window and open it again.** Only then are the new commands known.

**Step 3: Install ZeroRef.**

```powershell
uv tool install https://github.com/omernarcicegi/ZeroRef/archive/refs/tags/v0.1.0.zip
```

**Step 4: Check the install.**

```powershell
zeroref --version
```

The output should be `zeroref 0.1.0`. If PowerShell says that `zeroref` is not recognized, run `uv tool update-shell` and open PowerShell again.

**Step 5: Try it on a small example.** The commands below create a one-file project with an unused variable and analyze it:

```powershell
mkdir $HOME\zr-try; cd $HOME\zr-try
Set-Content -Path main.c -Value "int unusedGlobal;`nint main(void) { return 0; }" -Encoding ascii
zeroref init
zeroref analyze
```

The expected output:

```text
main.c:1:5: warning: global variable 'unusedGlobal' is never used [unused-global]

findings: 1 (certain: 1, uncertain: 0)
```

If you see this output, the install is complete.

## Running on your own CCS project

**Step 1: Build the project in CCS.** ZeroRef analyzes one build configuration of each project, for example CPU1_RAM or CPU1_FLASH. Build the configuration you will analyze at least once. SysConfig generates files such as `board.h` during the build, into the `syscfg` subfolder of the configuration's folder, and ZeroRef reads them from there. A configuration that was never built gets a degraded analysis because of the missing files.

**Step 2: Create the settings file.** In PowerShell, go to the folder that holds the project's `.cproject` file:

```powershell
cd C:\path\workspace\myproject
zeroref init --from-ccs .
```

This command reads the CCS settings and writes `zeroref.toml` into the same folder. Note the `warning:` lines it prints; "Troubleshooting" explains what they mean.

If the project's configurations build differently, `init` asks which one to analyze. For example, CPU1_FLASH may have an extra `_FLASH` define or other files:

```text
myproject: the build configurations differ. Which one should be analyzed?
  1) CPU1_RAM
  2) CPU1_FLASH
choice [1-2]:
```

Type its number or its name and press Enter. The choice is written into `zeroref.toml` as a line `configuration = "CPU1_FLASH"`; to analyze the other configuration, change the name on that line. To choose without the question, add `--configuration`: `zeroref init --from-ccs . --configuration CPU1_FLASH`. If the configurations build alike, there is no question: the first one is analyzed, or the only one that was built in CCS.

`init` looks for the C2000Ware the project uses in `C:\ti`, where CCS installs its products, and in its subfolders (for example `C:\ti\c2000`). For each product it finds, it prints a line such as `found C2000WARE 5.04.00.00 in C:\ti\c2000\C2000Ware_5_04_00_00` and adds the C2000Ware folder to `zeroref.toml` itself. If it finds no product, it prints `no TI products found in C:\ti`. If you see that line, or if C2000Ware is installed somewhere else, give the folder it is installed in, or a folder above it:

```powershell
zeroref init --from-ccs . --product-root D:\ti
```

A `zeroref.toml` created earlier does not get this search. Create it again with `zeroref init --from-ccs . --force`; this removes any changes you made to the file by hand.

**Step 3: Run the analysis.**

```powershell
zeroref analyze
```

Each finding is one line, in the format of a compiler warning. The last line is the summary: `findings: N (certain: …, uncertain: …)`.

**Step 4: Create an HTML report if you like.**

```powershell
zeroref analyze --format html
start zeroref-reports
```

The report is written into the `zeroref-reports` folder of the folder you run the command in, and is named after the date and time of the run, for example `zeroref-report_20261207_143015.html`. Older reports are therefore kept. The second command opens this folder; open the newest file. The command also prints the full path of the report (`report written to …`). For a file name of your own, add `--output report.html`.

The HTML report shows the source lines of each finding. Do not send it outside your organization. If the project is kept in git, add the line `zeroref-reports/` to `.gitignore` so that reports stay out of the repository. Parse errors are in a folded section named "Errors and warnings (N)" at the top of the report; click its title to open it. The report opens in the light or dark theme of the computer. The "Dark theme" or "Light theme" button at the top right changes the theme for the open page only.

**Dual-core projects** (CPU1, CPU2, CM): go to the folder that holds the projects and give them all in one command: `zeroref init --from-ccs cpu1_project cpu2_project cm_project`.

## Reading the report

ZeroRef only reports; it removes nothing from the code. Each finding is certain or uncertain:

| Name in the summary | Tag on the line | Meaning |
| --- | --- | --- |
| certain | no `[uncertain: …]` | No analyzed code uses the symbol. |
| uncertain | `[uncertain: <reason>]` | Code that was not analyzed may use the symbol; check the source. |

The reasons for an uncertain finding:

| Reason | Meaning |
| --- | --- |
| `inactive-mention` | The symbol appears in code that is not built: in a skipped `#ifdef` branch, or in the code of a configuration that was not analyzed. |
| `degraded` | The analysis is degraded; some files could not be fully parsed (see below). |
| `macro-generated` | The symbol is declared inside a macro; since a macro makes its name, not every use of it may be seen. |

**Risk tag:** `[risk: <tag>]` does not change whether a finding is certain or uncertain. It says what to check first if you decide to remove the symbol:

| Tag | Meaning |
| --- | --- |
| `layout-sensitive(<reason>)` | The place or layout of the symbol in memory matters. Removing a struct member can move the other members. The reason in parentheses says why, for example `union`, `bitfield`, `volatile` or `pointer-cast`. `section` means that the variable or struct is placed in a memory section with `#pragma DATA_SECTION`; global variables get it too. |
| `volatile` | Hardware or an interrupt may read the variable. |
| `brace-elision`, `in-macro` | The struct is initialized with values given in order; if you remove the member, you must fix those values too. |
| `public-api` | The symbol is in a file that the `public_api` setting of `zeroref.toml` covers; other projects may use it. |

The HTML report shows the same information in the tags in the title of each finding; the "Confidence" and "Risk" filters select findings.

**Degraded analysis warning:** If the output has an `analysis is DEGRADED` line, some files could not be fully parsed and every finding counts as uncertain. The cause is almost always a missing header. "Troubleshooting" has the fix.

**The analyzed configuration:** In a project with more than one configuration, a line such as `build configuration of myproject: CPU1_FLASH (not analyzed: CPU1_RAM)` comes before the summary line. In the HTML report, the same information is on the "Build configurations" line at the top. The code of the configuration that is not analyzed is not compiled. A variable read only there, for example in an `#ifdef _RAM` block, in a file that only CPU1_RAM builds, or in a header that only such a file includes, is reported as "never used" with the tag `[uncertain: inactive-mention]`. When you check such a finding, think of the other configuration too.

**Symbols that could not be evaluated:** In a file with parse errors, ZeroRef cannot see two kinds of code: the lines with errors, and every use of a field whose type is not known. A type is not known, for example, when the header that defines `Uint16` is not found. A symbol whose uses may be hidden this way is not written as a finding. It is listed after the findings, on a `note:` line that says it "could not be evaluated":

```text
types.h:10:12: note: member 'overVoltage' of 'faultCounters_t' could not be evaluated: its declaration has an error, such as an unknown type [unused-member]
main.c:5:5: note: global variable 'gScale' could not be evaluated: code that may use it has an error [write-only-global]
main.c:24:32: note: 'gScale' may be used here, in code with an error
```

These lines are not findings: they do not change the exit code and are not written into the baseline. Their count is at the end of the summary line, for example `findings: 1 (…); not evaluated: 5`. The HTML report lists them in a folded section named "Symbols that could not be evaluated"; click its title to open it. Once the missing header is added and the DEGRADED warning is gone, these symbols are evaluated as usual.

**Limiting the report to folders:** If you need the findings of one folder only, or want to keep a folder of old code out of the report, use `--include` and `--exclude`:

```powershell
zeroref analyze --include app --exclude app\legacy
```

`--include` reports only the symbols defined in the given folder or file; `--exclude` leaves out the symbols defined in the given place. Both can be given more than once, and paths are relative to the folder you run the command in. A path with `*` is read as a pattern, for example `--exclude "*\legacy"`. A path that is not a pattern and does not exist counts as a typing mistake, and the command fails. The command also fails if no analyzed symbol is defined in a path given with `--include`, since the report would be empty; for `--exclude`, it prints only a `warning:` line in that case. A limited report has a line `report scope: included: app; excluded: app\legacy` before the summary line. The exit code depends only on the findings in the report.

Files in an excluded folder are still read, so the uses in them still count. For example, a variable read only in `app\legacy` is not reported as "never used" even with `--exclude app\legacy`. If a folder should not be read at all (for example, code that is never built), add a line such as `exclude = ["app/legacy/**"]` at the top of `zeroref.toml`.

**Variables kept on purpose:** A variable that you watch in the Expressions window of the debugger, or keep for another reason, is rightly reported, because the code never reads it. To silence it, add a comment on the line of its declaration:

```c
uint16_t debugCounter;  // zeroref:keep
uint16_t lastFault;     // zeroref:keep(write-only-global)
```

The first keeps the line out of every rule, the second only out of the named rule. A comment on a line of its own keeps the line below it.

**Exit code:** When there are findings, `zeroref analyze` ends with exit code 1. This is not a crash; it is for using the command in automated builds (CI).

## Troubleshooting

What to do for each message you may see:

| Message | What to do |
| --- | --- |
| `<path>\.cproject: configuration <name> uses an unsupported toolchain (...); only C2000 and Arm (TMS470) projects are supported` | `init` did not find the TI compiler (toolchain) entry of the named configuration (for example Release) in the `.cproject` file, and did not write `zeroref.toml`. If the parentheses name a compiler (for example `MSP430`), the project is not built with the C2000 or Arm (TMS470) compiler; ZeroRef does not support such projects. If they say `none`, ZeroRef could not read the compiler entry of this configuration. Since `init` reads every configuration, choosing another one with `--configuration` does not get past this error. The fix: make a copy of the `.cproject` file. In CCS, right-click the project, select this configuration in **Build Configurations → Manage...**, press **Delete**, and run `zeroref init --from-ccs .` again. If you still use the configuration, close CCS and put the copy back; `zeroref analyze` reads only `zeroref.toml`. If the configuration builds in CCS without problems, this may be a ZeroRef bug; let us know (see "Feedback"). |
| `the build configurations of <project> differ in ...; choose the one to analyze with a line configuration = "..." under [[projects]]` | `zeroref.toml` was created by a ZeroRef version from before configurations could be chosen. Add the `configuration = "..."` line of the message to the `[[projects]]` section of `zeroref.toml`, before the first `[[projects.configurations]]` line. Put the name of the configuration you want to analyze between the quotes. Creating the file again with `--force` works too, but it removes any changes you made by hand. |
| `SysConfig output not found for <configuration>; build the project in CCS once ...` | Build the analyzed configuration in CCS and run `zeroref analyze` again. |
| `the project uses CCS products (...); include paths and symbols they add were not imported` or `${COM_TI_..._INCLUDE_PATH} is set by a CCS product and was not imported` | `init` did not find the CCS product in the parentheses (for example C2000Ware or SysConfig) on this computer; the include paths the product adds were not imported. If the analysis cannot find a header, see the rows below. |
| `CCS product C2000WARE <version> was not found ...`, `... is installed in more than one folder ...` or `the build configurations use different versions of a CCS product ...` | `init` could not decide which C2000Ware folder to use. There are three possible causes: the version the project asks for is not installed, the same version is installed in more than one folder, or the configurations ask for different versions. ZeroRef uses one C2000Ware folder for all configurations of a project. If the message lists installed versions, the `[variables]` section at the top of `zeroref.toml` has a commented line for each of them, in the form `# COM_TI_C2000WARE_INSTALL_DIR = "..."`. Delete the `# ` at the start of the line to use; uncomment only one line. If the message lists no installed version, or C2000Ware is in another folder, create the file again with `--product-root` (see "Running on your own CCS project", step 2). |
| `error: 'driverlib.h' file not found` and `analysis is DEGRADED` | A header is missing. If the `init` output has no `found C2000WARE ...` line, first do what the row above says. If the error stays, look for the file in the C2000Ware folder (for example with Windows Explorer, in `C:\ti\c2000`). Add the folder it is in to the `include_dirs` list of **every** `[[projects.configurations]]` block of `zeroref.toml` (example below). |
| `variable <NAME> points to <path>, which does not exist on this computer` | In the `[variables]` section at the top of `zeroref.toml`, change the value of that variable to the right folder on this computer. |
| `unresolved variables in zeroref.toml (define them in [variables] or in the environment)` | Add the listed variable to the `[variables]` section, for example `NAME = "C:/ti/c2000/C2000Ware_5_04_00_00"`. `COM_TI_C2000WARE_INSTALL_DIR` is the folder C2000Ware is installed in. |
| The `zeroref` command is not recognized | Run `uv tool update-shell` and open PowerShell again. |

**Example: adding the folder of a missing header.** The lines that `init` wrote stay; the new folder goes at the end of the list. Make the same addition in every configuration block:

```toml
[[projects.configurations]]
name = "CPU1_FLASH"
core = "c28x"
include_dirs = [
    "${PROJECT_ROOT}",
    "C:/ti/c2000/C2000Ware_5_04_00_00/driverlib/f2838x/driverlib",
]
```

In paths, use forward slashes (`/`) instead of backslashes (`\`); a backslash is a special character in this file format and breaks the file. The C2000Ware version and the device folder (f2838x, f28004x, f2837xd and so on) must match your own install. After adding it, run `zeroref analyze` again; the DEGRADED warning should be gone.

**If uv cannot be installed** (for example, if your organization does not allow it): install Python 3.11 or later from python.org. During the install, tick "Add python.exe to PATH". Then:

```powershell
py -m venv C:\zeroref
C:\zeroref\Scripts\pip install https://github.com/omernarcicegi/ZeroRef/archive/refs/tags/v0.1.0.zip
C:\zeroref\Scripts\zeroref --version
```

ZeroRef installed this way runs by its full path, `C:\zeroref\Scripts\zeroref`; for the short `zeroref` command, add this folder to PATH.

**If the computer has no internet access:** let us know; an offline install package with every dependency can be prepared on a computer with internet access.

**Updating:** Released versions are on https://github.com/omernarcicegi/ZeroRef/releases. To install a new version, write its number instead of `v0.1.0` in the command below:

```powershell
uv tool install --force --reinstall --refresh https://github.com/omernarcicegi/ZeroRef/archive/refs/tags/v0.1.0.zip
```

## Feedback

You do not need to share any code. It is enough to send:

- the `warning:` lines that `zeroref init` prints
- the header names on the `file not found` lines of the `zeroref analyze` output
- the last line of the output (`findings: …`)
- for a finding you think is wrong, the rule name and a short reason (for example "this variable is read in an interrupt routine"). If sharing the variable name is a problem, the rule and the reason are enough.

The HTML report contains source lines, and `zeroref.toml` contains project folders and defines. Do not send these two files outside your organization.
