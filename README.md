# md2pdf — Markdown & AsciiDoc to PDF, PostScript, DjVu, EPUB, and Other E-Book Formats

`md2pdf` is a command-line tool written in Python. It converts a **Markdown** or **AsciiDoc** document into typeset-quality **PDF**, **PostScript**, and **DjVu**, as well as e-books (**EPUB 2/3, FB2, MOBI, AZW3**). It also generates standalone **HTML**, **DOCX**, **ODT**, **RTF**, and **LaTeX**.

It relies on **pandoc**, a **LaTeX** engine (lualatex preferred), and, depending on the target format, **Asciidoctor**, **poppler**, **pdf2djvu**, and **Calibre**. It has no third-party Python dependencies.

---

## Table of Contents

1. [Features](#-features)
2. [Supported Formats](#-supported-formats)
3. [Installing Dependencies](#-installing-dependencies)
4. [Usage](#️-usage)
5. [Option Reference](#-option-reference)
6. [AsciiDoc: How It Works and Caveats](#-asciidoc-how-it-works-and-caveats)
7. [Metadata Precedence](#-metadata-precedence)
8. [Robustness and Error Handling](#️-robustness-and-error-handling)
9. [Exit Codes](#-exit-codes)
10. [Troubleshooting](#-troubleshooting)
11. [Architecture](#️-architecture)
12. [Testing](#-testing)

---

## 🚀 Features

- **Two input languages**: Markdown (pandoc, GFM, CommonMark) and AsciiDoc (via Asciidoctor).
- **13 output formats**, several per run (`--to pdf,epub,mobi`), with predefined groups: `ebooks`, `print`, `all`.
- **High-quality PDF output**: LaTeX, clickable table of contents, colored links, syntax highlighting.
- **ASCII diagrams preserved**: box-drawing characters such as `┌─┐` are rendered with the `DejaVu Sans Mono` font, including inside AsciiDoc literal blocks.
- **Intermediate files reused**: the PDF is generated only once for `pdf`, `ps`, and `djvu`, and the EPUB only once for `epub`, `mobi`, and `azw3`.
- **Built-in diagnostics** (`--check-deps`): detects the Linux distribution and prints the exact install command.
- **Production-ready**: upfront dependency checks, atomic writes, verification of the actual file type of each output, timeouts, graceful shutdown, and standardized exit codes. See [Robustness](#️-robustness-and-error-handling).
- **No Python dependencies**: standard library only (Python ≥ 3.10).

---

## 📚 Supported Formats

### Input

| Format | Recognized extensions | Reader |
| :--- | :--- | :--- |
| Markdown (pandoc) | `.md .markdown .mdown .mkd .mkdn .txt` | pandoc, directly |
| GitHub Flavored Markdown | via `--from gfm` | pandoc, directly |
| CommonMark | via `--from commonmark` | pandoc, directly |
| **AsciiDoc** | `.adoc .asciidoc` (or `--from asciidoc`) | Asciidoctor → DocBook 5 → pandoc |

### Output (`--to`)

| Key | Extension | Description | Pipeline | Required tools |
| :--- | :--- | :--- | :--- | :--- |
| `pdf` | `.pdf` | PDF *(default)* | pandoc + LaTeX | pandoc, lualatex/xelatex… |
| `ps` | `.ps` | PostScript Level 3 | PDF → `pdftops` (falls back to `pdf2ps`) | + poppler-utils or ghostscript |
| `djvu` | `.djvu` | DjVu | PDF → `pdf2djvu` | + pdf2djvu |
| `epub` | `.epub` | EPUB 3 | pandoc | pandoc |
| `epub2` | `.epub` | EPUB 2 (legacy e-readers) | pandoc | pandoc |
| `fb2` | `.fb2` | FictionBook 2 | pandoc | pandoc |
| `mobi` | `.mobi` | Mobipocket (older Kindle devices) | EPUB → `ebook-convert` | + Calibre |
| `azw3` | `.azw3` | Kindle KF8 | EPUB → `ebook-convert` | + Calibre |
| `html` | `.html` | Standalone HTML5 (embedded images) | pandoc | pandoc |
| `docx` | `.docx` | Microsoft Word | pandoc | pandoc |
| `odt` | `.odt` | OpenDocument Text | pandoc | pandoc |
| `rtf` | `.rtf` | Rich Text Format | pandoc | pandoc |
| `tex` | `.tex` | Standalone LaTeX source | pandoc | pandoc |

**Groups**: `ebooks` = epub, fb2, mobi, azw3 · `print` = pdf, ps, djvu · `all` = every format (except epub2).
**Aliases**: `epub3`, `htm`, `html5`, `postscript`, `kindle`/`kf8` (azw3), `latex` (tex), `fictionbook` (fb2).

> ℹ️ Amazon no longer accepts MOBI files through Send to Kindle: use **EPUB**, or **AZW3** for USB transfer. MOBI is still useful for older e-readers.

`./md2pdf.py --list-formats` prints this list from the program itself.

---

## 📦 Installing Dependencies

> **Easiest path**: run `./md2pdf.py --check-deps`. The program detects your distribution, lists what is missing, and prints the matching install command.

### What Needs to Be Installed?

| Tool | Required for | Status |
| :--- | :--- | :--- |
| Python ≥ 3.10 | running the script | **required** |
| pandoc ≥ 2.0 (≥ 2.19 recommended) | all conversions | **required** |
| lualatex *(or xelatex, tectonic, pdflatex)* | pdf, ps, djvu | format-dependent |
| DejaVu Sans Mono font + fontconfig | box-drawing characters in ASCII diagrams | recommended |
| texlive-lang-french (or equivalent) | documents whose `lang` is `fr` | language-dependent |
| asciidoctor | `.adoc` input | input-dependent |
| pdftops (poppler) **or** pdf2ps (ghostscript) | ps | format-dependent |
| pdf2djvu | djvu | format-dependent |
| ebook-convert (Calibre) | mobi, azw3 | format-dependent |

The epub, epub2, fb2, html, docx, odt, rtf, and tex formats require **only pandoc**.

### 🐧 Debian / Ubuntu / Linux Mint

```bash
sudo apt update

# Core: Markdown -> PDF, EPUB, HTML, DOCX...
sudo apt install pandoc \
                 texlive-luatex texlive-latex-recommended texlive-latex-extra \
                 texlive-fonts-recommended lmodern \
                 fonts-dejavu-core fontconfig

# French-language documents (hyphenation, typography, babel "french")
sudo apt install texlive-lang-french

# AsciiDoc input
sudo apt install asciidoctor

# PostScript, DjVu, MOBI/AZW3 output
sudo apt install poppler-utils pdf2djvu calibre
```

> Pandoc versions in the distribution repositories: Ubuntu 22.04 and Mint 21 ship pandoc 2.9 (sufficient), Debian 12 ships 2.17, and Ubuntu 24.04 and Mint 22 ship 3.1. For a newer version, use the official `.deb` package: <https://github.com/jgm/pandoc/releases>.

### 🎩 Fedora

```bash
# Core. 'tex(xxx.sty)' installs the TeX package that provides that file
sudo dnf install pandoc texlive-luatex \
     texlive-collection-latexrecommended texlive-collection-fontsrecommended \
     'tex(unicode-math.sty)' 'tex(framed.sty)' 'tex(upquote.sty)' \
     'tex(microtype.sty)' 'tex(parskip.sty)' 'tex(xurl.sty)' \
     'tex(bookmark.sty)' 'tex(footnotehyper.sty)' \
     dejavu-sans-mono-fonts fontconfig

# French-language documents
sudo dnf install 'tex(french.ldf)'

# AsciiDoc, PostScript, DjVu, MOBI/AZW3
sudo dnf install rubygem-asciidoctor poppler-utils pdf2djvu calibre
```

### 🎩 Red Hat Enterprise Linux / Rocky Linux / AlmaLinux / CentOS Stream

On RHEL and its derivatives, some packages come from **EPEL**, which itself depends on the **CRB** (CodeReady Builder) repository.

```bash
# 1. Enable CRB + EPEL
#   Rocky / Alma / CentOS Stream:
sudo dnf config-manager --set-enabled crb
sudo dnf install epel-release
#   RHEL (with a subscription):
sudo subscription-manager repos --enable codeready-builder-for-rhel-$(rpm -E %rhel)-$(arch)-rpms
sudo dnf install https://dl.fedoraproject.org/pub/epel/epel-release-latest-$(rpm -E %rhel).noarch.rpm

# 2. Packages (availability varies by major release)
sudo dnf install texlive-luatex texlive-collection-latexrecommended \
     texlive-collection-fontsrecommended dejavu-sans-mono-fonts fontconfig \
     poppler-utils
sudo dnf install pandoc rubygem-asciidoctor
```

If a tool is missing from your repositories:

| Tool | Workaround |
| :--- | :--- |
| pandoc | Official binary. Replace `X.Y.Z` with the latest release listed at <https://github.com/jgm/pandoc/releases>:<br>`curl -LO https://github.com/jgm/pandoc/releases/download/X.Y.Z/pandoc-X.Y.Z-linux-amd64.tar.gz`<br>`sudo tar xzf pandoc-X.Y.Z-linux-amd64.tar.gz --strip-components 1 -C /usr/local` |
| asciidoctor | `sudo dnf install ruby && sudo gem install asciidoctor` |
| calibre | Official installer: `sudo -v && wget -nv -O- https://download.calibre-ebook.com/linux-installer.sh \| sudo sh /dev/stdin` |
| pdf2djvu | Not packaged: build from source at <https://github.com/jwilk/pdf2djvu> |
| missing `.sty` / `.ldf` file | `sudo dnf install 'tex(name.sty)'` |

### For Reference: Arch Linux and macOS

```bash
# Arch / Manjaro (pdf2djvu: AUR)
sudo pacman -S --needed pandoc-cli texlive-basic texlive-latex texlive-latexrecommended \
     texlive-latexextra texlive-fontsrecommended texlive-luatex texlive-langfrench \
     ttf-dejavu fontconfig asciidoctor poppler calibre

# macOS (Homebrew)
brew install pandoc asciidoctor poppler
brew install --cask mactex-no-gui calibre font-dejavu
```

### Installing the Script

```bash
chmod +x md2pdf.py
sudo install -m 0755 md2pdf.py /usr/local/bin/md2pdf   # optional: system-wide install
md2pdf --check-deps
```

---

## 🛠️ Usage

```text
md2pdf [options] INPUT [OUTPUT]
```

- **Single format**: `OUTPUT` is the output file. If `--to` is omitted, the format is inferred from its extension.
- **Multiple formats**: `OUTPUT` (or `--outdir`) is a directory.
- **No `OUTPUT`**: files are created next to the source, with the same base name.

### Examples

```bash
# Markdown -> PDF (report.pdf next to the source)
./md2pdf.py report.md

# AsciiDoc -> PDF
./md2pdf.py guide.adoc

# Explicit output name and engine
./md2pdf.py report.md final.pdf --engine xelatex

# Format inferred from the output extension
./md2pdf.py report.md book.epub

# Multiple formats into a directory
./md2pdf.py book.md --to pdf,epub,mobi --outdir build/

# All e-book formats, with a cover image, in French
./md2pdf.py book.adoc --to ebooks --cover cover.jpg --lang fr

# Print formats: PDF + PostScript + DjVu (single LaTeX pass)
./md2pdf.py thesis.md --to print -d output/

# Generate everything; a failing format does not stop the others
./md2pdf.py doc.md --to all -d dist/

# Page layout
./md2pdf.py doc.md --margin 2cm --fontsize 12pt --papersize letter --no-toc -N

# AsciiDoc attributes
./md2pdf.py manual.adoc -a version=2.1 -a sectnums -a experimental

# Raw argument passed through to pandoc (use the --xarg=... form)
./md2pdf.py doc.md --xarg=--shift-heading-level-by=-1

# Debugging: print executed commands + keep intermediate files
./md2pdf.py doc.adoc -v --keep-temp
```

---

## 📖 Option Reference

| Option | Default | Description |
| :--- | :--- | :--- |
| `-t, --to FORMAT` | `pdf` | Output format(s). Repeatable; accepts comma-separated values, groups, and aliases. |
| `-f, --from FORMAT` | `auto` | `markdown`, `gfm`, `commonmark`, or `asciidoc`. With `auto`, the format is inferred from the file extension. |
| `-o, --output OUTPUT` | — | Same as the positional `OUTPUT` argument. |
| `-d, --outdir DIR` | source directory | Output directory. |
| `--engine` | auto | `lualatex`, `xelatex`, `tectonic`, or `pdflatex`. |
| `--margin` | `2.4cm` | Margins: `2cm`, `25mm`, `1in`… |
| `--papersize` | `a4` | `a4`, `a5`, `letter`… |
| `--fontsize` | `11pt` | `10pt`, `11pt`, or `12pt`. |
| `--toc` / `--no-toc` | enabled | Table of contents. |
| `--toc-depth` | `3` | Table of contents depth (1 to 6). |
| `-N, --number-sections` | off | Number sections. |
| `--highlight-style` | `tango` | Syntax highlighting style. |
| `--lang` | document's language | Language (`fr`, `fr-FR`, `en-US`…): drives hyphenation, quotation marks, and e-book metadata. |
| `--cover IMAGE` | — | Cover image for e-books (jpg, png, gif, svg). |
| `--djvu-dpi` | `300` | DjVu resolution (72 to 1200). |
| `-a, --adoc-attr` | — | AsciiDoc attribute: `name`, `name!`, or `name=value` (repeatable). |
| `--adoc-safe-mode` | `safe` | Asciidoctor safe mode: `unsafe`, `safe`, `server`, or `secure`. |
| `--strict` | off | Treat pandoc and Asciidoctor warnings as errors. |
| `--fail-fast` / `--keep-going` | keep-going | Stop at the first failure, or continue with the remaining formats. |
| `--timeout S` | `600` | Maximum run time allowed for each external tool, in seconds. |
| `--keep-temp` | off | Keep the working directory (DocBook, intermediate PDF…). |
| `--xarg=ARG` | — | Argument passed verbatim to pandoc (repeatable). |
| `--check-deps` | — | Run the dependency check, then exit. |
| `--list-formats` | — | List supported formats, then exit. |
| `-v` / `-q` | — | Verbose mode (commands, timings, stack traces) or quiet mode. |
| `--no-color` | — | Disable colored output (the `NO_COLOR` environment variable is also honored). |
| `--version` | — | Print the version number (`md2pdf 3.0.0`) and exit. |

### Environment Variables

| Variable | Effect |
| :--- | :--- |
| `NO_COLOR` | Disables colored output. |
| `MD2PDF_PANDOC`, `MD2PDF_ASCIIDOCTOR`, `MD2PDF_EBOOK_CONVERT`, `MD2PDF_PDF2DJVU`, `MD2PDF_PDFTOPS`, `MD2PDF_LUALATEX`… | Explicit path to a tool, overriding the one found on `PATH`. The variable name is the tool name in uppercase, with `-` replaced by `_`. |

---

## 📝 AsciiDoc: How It Works and Caveats

pandoc **cannot read AsciiDoc**; it can only write it. `md2pdf` therefore goes through Asciidoctor, the reference implementation of the language:

```text
document.adoc ──asciidoctor -b docbook5──▶ DocBook 5 ──pandoc──▶ PDF / EPUB / ...
```

- **Includes** (`include::`) and **images** are resolved relative to the document's directory.
- **`safe` mode** (default): includes are restricted to the document's directory. To include a file located elsewhere, use `--adoc-safe-mode unsafe`, and only on trusted documents.
- **Fail on error**: an Asciidoctor error, such as a missing include, makes the conversion fail instead of producing an incomplete document. With `--strict`, warnings also cause the conversion to fail.
- **Literal blocks** (`....`): Asciidoctor translates them into `<literallayout>`, which pandoc would render in a proportional font, breaking diagrams. `md2pdf` automatically converts them into monospace code blocks.
- **Metadata**: the title, author, date, and `:lang:` from the AsciiDoc header are carried over.
- **Limitations**: DocBook does not carry everything. Custom CSS roles, some admonition styling, and style attributes specific to `asciidoctor-pdf` are not rendered. The layout is the pandoc/LaTeX layout, identical to that of Markdown input.

---

## 🔀 Metadata Precedence

On the command line, pandoc gives `-V` and `-M` precedence **over** the document's own metadata. To avoid overriding your settings, `md2pdf` first reads the document's metadata (YAML front matter or AsciiDoc header), then applies the following order:

1. **Explicitly passed option** (`--fontsize 12pt`, `--lang fr`…): it **takes precedence** over the document.
2. **Value set in the document** (for example, `fontsize: 10pt` in the YAML): it is **preserved**.
3. **md2pdf default value**: applied **only if** the document does not set anything.

Example of a recognized Markdown header:

```yaml
---
title: My Report
author: Jane Smith
lang: en-US
fontsize: 12pt
geometry: margin=2cm
toc: true
---
```

If an e-book (EPUB or FB2) has no title, the file name is used, since these formats require one.

---

## 🛡️ Robustness and Error Handling

| Mechanism | Details |
| :--- | :--- |
| **Early validation** | Options are validated (margins, sizes, language, attributes, cover), as is the source: existence, permissions, non-empty file, **UTF-8 encoding**, detection of UTF-16 and binary files, with a suggested `iconv` command. |
| **Upfront dependency check** | **All** dependencies required by the requested formats are checked before starting, with the install command for the detected distribution. You won't find out Calibre is missing after ten minutes of LaTeX. |
| **Pandoc version** | Minimum version enforced; options are adapted to the installed version (`--embed-resources` vs. `--self-contained`, `--syntax-highlighting` vs. `--highlight-style`). |
| **Collisions** | Refuses to overwrite the source file, and refuses to let two formats write to the same file. |
| **Isolated working directory** | Intermediate files are placed in a temporary directory that is always deleted, unless `--keep-temp` is set. |
| **Atomic publishing** | Each file is written next to its destination, flushed to disk (`fsync`), then renamed with `os.replace`. An output file is **never** truncated, and any previous version remains intact on failure. File permissions honor the `umask`. |
| **Output verification** | Each file is checked against its magic signature: `%PDF-`, `%!PS`, `AT&TFORM`, `BOOKMOBI`, EPUB or ODT `mimetype`, etc. |
| **Timeouts** | `--timeout` per tool. When the timeout expires, **the entire process group** is terminated (pandoc **and** lualatex), first with SIGTERM, then with SIGKILL. |
| **Signals** | Ctrl-C (130), SIGTERM and SIGHUP (143): child processes are terminated, temporary files are cleaned up, and no partial file is left behind. |
| **Partial failures** | In multi-format mode, one failure does not stop the other formats, unless `--fail-fast` is set. Formats that depend on a failed intermediate are reported. A summary is printed at the end and the exit code is 4. |
| **Targeted diagnostics** | A missing babel language, a missing `.sty` file, or a missing font produces an explanation along with the install command for the detected distribution. Missing glyphs are grouped together. |
| **Security** | No shell is invoked (no injection possible), `stdin` is closed, and Asciidoctor runs in `safe` mode. |
| **Internal errors** | Unexpected exceptions are caught: clear message, exit code 70, full stack trace with `--verbose`. |

---

## 📊 Exit Codes

| Code | Meaning |
| :--- | :--- |
| **0** | Success |
| **1** | Invalid input or option (missing file, bad encoding, invalid value…) |
| **2** | Missing or outdated system dependency |
| **3** | Conversion failed |
| **4** | Partial failure: at least one format succeeded and at least one failed |
| **70** | Unexpected internal error |
| **130** | Interrupted (Ctrl-C) |
| **143** | Termination requested (SIGTERM or SIGHUP) |

---

## 🩺 Troubleshooting

| Symptom | Cause and fix |
| :--- | :--- |
| `LaTeX language "french" is not installed` | The babel package for the language is missing. Debian/Ubuntu/Mint: `sudo apt install texlive-lang-french`. Fedora/RHEL: `sudo dnf install 'tex(french.ldf)'`. Workaround: `--lang en`. |
| `Missing LaTeX file(s): xxx.sty` | Fedora/RHEL: `sudo dnf install 'tex(xxx.sty)'`. Debian: `apt-file search xxx.sty` (often in `texlive-latex-extra`). |
| Box-drawing characters `┌─┐` missing or replaced by squares | The DejaVu Sans Mono font is missing (`fonts-dejavu-core` or `dejavu-sans-mono-fonts`), or the engine is `pdflatex`. Use lualatex instead. |
| `timed out` | Large document, or first LaTeX run (font cache being built): `--timeout 1800`. |
| `ebook-convert` fails on a headless server | md2pdf forces `QT_QPA_PLATFORM=offscreen`. Check that Calibre starts with `ebook-convert --version`. |
| `Asciidoctor failed … include file not found` | Include not found, or located outside the document's directory: fix the path, or use `--adoc-safe-mode unsafe`. |
| `is not valid UTF-8` | `iconv -f ISO-8859-15 -t UTF-8 doc.md -o doc-utf8.md` |
| Unexpected behavior | `-v` prints each command and its duration; `--keep-temp` keeps the DocBook and intermediate files. |

---

## 🏗️ Architecture

A single file (`md2pdf.py`), organized by responsibility:

| Component | Pattern | Role |
| :--- | :--- | :--- |
| `Console` | Singleton | Colored logging (stderr) and reports (stdout). |
| `Platform`, `OsFamily` | — | Distribution detection (`/etc/os-release`). |
| `DEPENDENCIES`, `FORMATS` | Registry | Catalog of tools (packages per OS family) and formats (pipeline, signature). |
| `Toolbox`, `ProcessRunner` | — | Tool lookup (`MD2PDF_*` variables) and safe execution (process groups, timeouts). |
| `EngineResolver` | Chain of Responsibility | LaTeX engine selection. |
| `SourceReader` (`PandocNativeReader`, `AsciiDocReader`) | Strategy | Source preparation; AsciiDoc → DocBook, then `DocBookPostProcessor`. |
| `PandocCommandBuilder` | Builder | Builds the pandoc command line while honoring the document's metadata. |
| `Producer` (`PandocProducer`, `PdfDerivedProducer`, `CalibreProducer`) | Strategy | Generates each format, with cached intermediates. |
| `Publisher` | — | Atomic publishing. |
| `DocumentConverter` | Facade | Orchestration: validation → dependency check → preparation → generation → verification → publishing. |
| `Doctor`, `Cli` | — | Diagnostics and command-line interface. |

To add a format, declare a `FormatSpec` in `FORMATS` (with its optional intermediate format, dependencies, and signature) and, if needed, a `Producer`.

---

## 🧪 Testing

```bash
python3 -m unittest discover -s tests -v
```

- **Unit tests** require no external tools: format and distribution detection, install hints, Builder, DocBook post-processing, signatures, timeouts, validation.
- **Integration tests** are skipped automatically when the required tool is missing: pandoc, LaTeX, Asciidoctor, or pdftops. Calibre and pdf2djvu are **mocked** with fake executables, so the mobi/azw3/djvu pipeline can be tested anywhere.
- To use an Asciidoctor installed outside `PATH`: `MD2PDF_ASCIIDOCTOR=/path/to/asciidoctor python3 -m unittest ...`.

---

## ⚖️ License & Author

- **Author**: LinuXMaine.org
- **License**: MIT
