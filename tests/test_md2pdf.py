#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
md2pdf tests (standard library only).

    python3 -m unittest discover -s tests -v

Unit tests require no external tools. Integration tests are skipped
automatically when pandoc, a LaTeX engine, Asciidoctor, or pdftops is
missing. Calibre and pdf2djvu are mocked with fake executables
(MD2PDF_EBOOK_CONVERT / MD2PDF_PDF2DJVU variables).
"""

from __future__ import annotations

import importlib.util
import io
import os
import shutil
import stat
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("md2pdf", ROOT / "md2pdf.py")
md2pdf = importlib.util.module_from_spec(_spec)
sys.modules["md2pdf"] = md2pdf
_spec.loader.exec_module(md2pdf)

md2pdf.Console().configure(quiet=True, color=False)

HAS_PANDOC = shutil.which("pandoc") is not None
HAS_LATEX = any(shutil.which(e) for e in ("lualatex", "xelatex"))
HAS_ASCIIDOCTOR = bool(os.environ.get("MD2PDF_ASCIIDOCTOR") or shutil.which("asciidoctor"))
HAS_PDFTOPS = shutil.which("pdftops") is not None

SAMPLE_MD = textwrap.dedent("""\
    ---
    title: Sample
    lang: en
    ---

    # Heading

    Some **bold** text.

    ```
    ┌──┐
    └──┘
    ```
    """)

SAMPLE_ADOC = textwrap.dedent("""\
    = AsciiDoc Sample
    :lang: en

    == Section

    Some *bold* text.

    ....
    ┌──┐
    └──┘
    ....
    """)


def run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = md2pdf.Cli().execute(["--no-color", *argv])
    md2pdf.Console().configure(quiet=True, color=False)
    return code, out.getvalue(), err.getvalue()


def make_tool(directory: Path, name: str, script: str) -> Path:
    path = directory / name
    path.write_text("#!/bin/sh\n" + script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class TempDirTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, name: str, content: str | bytes) -> Path:
        path = self.dir / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
        return path


# --------------------------------------------------------------------------- #
#  Unit tests                                                                  #
# --------------------------------------------------------------------------- #


class InputFormatTests(unittest.TestCase):
    def test_suffix_detection(self):
        self.assertIs(md2pdf.InputFormat.from_suffix(".adoc"), md2pdf.InputFormat.ASCIIDOC)
        self.assertIs(md2pdf.InputFormat.from_suffix(".ASCIIDOC"), md2pdf.InputFormat.ASCIIDOC)
        self.assertIs(md2pdf.InputFormat.from_suffix(".md"), md2pdf.InputFormat.MARKDOWN)
        self.assertIsNone(md2pdf.InputFormat.from_suffix(".docx"))


class FormatListTests(unittest.TestCase):
    def test_aliases_groups_and_dedup(self):
        self.assertEqual(md2pdf.parse_format_list(["pdf,epub3", "ebooks", "kindle"]),
                         ["pdf", "epub", "fb2", "mobi", "azw3"])

    def test_unknown_format(self):
        with self.assertRaises(md2pdf.InputValidationError):
            md2pdf.parse_format_list(["pdf,nope"])

    def test_derivations_are_consistent(self):
        for key, spec in md2pdf.FORMATS.items():
            if spec.derived_from:
                self.assertIn(spec.derived_from, md2pdf.FORMATS, key)
            for dep in spec.requires:
                self.assertIn(dep, md2pdf.DEPENDENCIES, key)


class PlatformTests(TempDirTestCase):
    def detect(self, content: str) -> md2pdf.Platform:
        path = self.write("os-release", content)
        with mock.patch.object(md2pdf.sys, "platform", "linux"):
            return md2pdf.Platform.detect(path)

    def test_families(self):
        cases = {
            'ID=linuxmint\nID_LIKE="ubuntu debian"\n': md2pdf.OsFamily.DEBIAN,
            "ID=ubuntu\nID_LIKE=debian\n": md2pdf.OsFamily.DEBIAN,
            "ID=fedora\n": md2pdf.OsFamily.FEDORA,
            'ID="rocky"\nID_LIKE="rhel centos fedora"\n': md2pdf.OsFamily.RHEL,
            'ID="rhel"\n': md2pdf.OsFamily.RHEL,
            "ID=gentoo\n": md2pdf.OsFamily.UNKNOWN,
        }
        for content, family in cases.items():
            with self.subTest(content=content):
                self.assertIs(self.detect(content).family, family)

    def test_missing_os_release(self):
        with mock.patch.object(md2pdf.sys, "platform", "linux"):
            platform = md2pdf.Platform.detect(self.dir / "absent")
        self.assertIs(platform.family, md2pdf.OsFamily.UNKNOWN)

    def test_install_hints(self):
        deb = md2pdf.Platform(md2pdf.OsFamily.DEBIAN, "Debian")
        rhel = md2pdf.Platform(md2pdf.OsFamily.RHEL, "Rocky")
        self.assertEqual(md2pdf.DEPENDENCIES["asciidoctor"].install_hint(deb),
                         "sudo apt install asciidoctor")
        self.assertIn("rubygem-asciidoctor", md2pdf.DEPENDENCIES["asciidoctor"].install_hint(rhel))
        self.assertIn("linux-installer", md2pdf.DEPENDENCIES["calibre"].install_hint(rhel))
        self.assertEqual(md2pdf.latex_package_hint("framed.sty", rhel), "sudo dnf install 'tex(framed.sty)'")
        self.assertEqual(md2pdf.babel_language_hint("french", deb), "sudo apt install texlive-lang-french")


class VersionTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(md2pdf.parse_version("pandoc 2.9.2.1"), (2, 9, 2))
        self.assertEqual(md2pdf.parse_version("Asciidoctor 2.0.26 [https://...]"), (2, 0, 26))
        self.assertEqual(md2pdf.parse_version("pandoc 3.1"), (3, 1))
        self.assertIsNone(md2pdf.parse_version("nothing"))


class ToolboxTests(TempDirTestCase):
    def test_env_override(self):
        tool = make_tool(self.dir, "fake", "exit 0\n")
        box = md2pdf.Toolbox({"MD2PDF_EBOOK_CONVERT": str(tool)})
        self.assertEqual(box.find("ebook-convert"), str(tool))

    def test_invalid_override_is_missing(self):
        box = md2pdf.Toolbox({"MD2PDF_PANDOC": str(self.dir / "absent")})
        self.assertIsNone(box.find("pandoc"))


class BuilderTests(unittest.TestCase):
    def test_document_metadata_wins_unless_forced(self):
        prepared = md2pdf.PreparedSource(Path("/d/x.md"), "markdown", Path("/d"))
        builder = md2pdf.PandocCommandBuilder("pandoc", prepared, Path("/o/x.pdf"), "latex",
                                              frozenset({"fontsize", "title"}))
        builder.variable("fontsize", "11pt").variable("papersize", "a4")
        builder.metadata("title", "x").metadata("lang", "fr", force=True)
        args = builder.build()
        self.assertNotIn("fontsize=11pt", args)
        self.assertNotIn("title=x", args)
        self.assertIn("papersize=a4", args)
        self.assertIn("lang=fr", args)
        self.assertEqual(sorted(builder.skipped), ["fontsize", "title"])
        self.assertEqual(args[1:4], ["/d/x.md", "--from", "markdown"])


class EngineResolverTests(unittest.TestCase):
    def test_preference_and_explicit(self):
        available = {"xelatex": "/bin/xelatex", "pdflatex": "/bin/pdflatex"}
        resolver = md2pdf.EngineResolver(available.get)
        self.assertEqual(resolver.resolve(None).name, "xelatex")
        self.assertFalse(resolver.resolve("pdflatex").supports_system_fonts)
        with self.assertRaises(md2pdf.EngineNotFoundError):
            resolver.resolve("lualatex")

    def test_none_available(self):
        with self.assertRaises(md2pdf.EngineNotFoundError):
            md2pdf.EngineResolver(lambda name: None).resolve(None)


class DocBookPostProcessorTests(TempDirTestCase):
    def test_monospaced_literallayout_becomes_programlisting(self):
        path = self.write("d.xml", (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<article xmlns="http://docbook.org/ns/docbook" version="5.0">'
            '<literallayout class="monospaced">┌─┐</literallayout>'
            '<literallayout>verse</literallayout></article>'))
        self.assertEqual(md2pdf.DocBookPostProcessor().process(path), 1)
        text = path.read_text(encoding="utf-8")
        self.assertIn("<programlisting>┌─┐</programlisting>", text)
        self.assertIn("<literallayout>verse</literallayout>", text)
        self.assertNotIn("ns0:", text)

    def test_invalid_xml(self):
        path = self.write("bad.xml", "<article>")
        with self.assertRaises(md2pdf.ConversionError):
            md2pdf.DocBookPostProcessor().process(path)


class SignatureTests(TempDirTestCase):
    def test_magic_numbers(self):
        self.assertTrue(md2pdf.FORMATS["pdf"].check(self.write("a.pdf", b"%PDF-1.5\n")))
        self.assertFalse(md2pdf.FORMATS["pdf"].check(self.write("b.pdf", b"<html>")))
        self.assertTrue(md2pdf.FORMATS["djvu"].check(self.write("a.djvu", b"AT&TFORM\x00\x00")))
        self.assertTrue(md2pdf.FORMATS["mobi"].check(self.write("a.mobi", b"\0" * 60 + b"BOOKMOBI")))
        self.assertFalse(md2pdf.FORMATS["azw3"].check(self.write("a.azw3", b"garbage")))
        self.assertFalse(md2pdf.FORMATS["epub"].check(self.write("a.epub", b"PK not a zip")))


class ProcessRunnerTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix" and shutil.which("sleep"), "POSIX required")
    def test_timeout_raises_conversion_error(self):
        runner = md2pdf.ProcessRunner(md2pdf.Console())
        with self.assertRaises(md2pdf.ConversionError):
            runner.run(["sleep", "10"], timeout=0.3)

    def test_missing_binary(self):
        runner = md2pdf.ProcessRunner(md2pdf.Console())
        with self.assertRaises(md2pdf.DependencyError):
            runner.run(["/nonexistent/tool"], timeout=5)


class CliValidationTests(TempDirTestCase):
    def test_input_errors(self):
        self.write("empty.md", "")
        self.write("latin1.md", b"caf\xe9\n")
        self.write("utf16.md", b"\xff\xfeh\x00")
        for name in ("absent.md", "empty.md", "latin1.md", "utf16.md"):
            with self.subTest(name=name):
                code, _, _ = run_cli(str(self.dir / name))
                self.assertEqual(code, md2pdf.ExitCode.INPUT_ERROR)

    def test_option_errors(self):
        src = self.write("d.md", "# x\n")
        for extra in (["--margin", "2"], ["--toc-depth", "0"], ["--lang", "fr fr"],
                      ["--to", "nope"], ["--fontsize", "big"], ["--timeout", "0"],
                      ["-a", "=bad"], ["--to", "epub", "--cover", str(self.dir / "x.jpg")]):
            with self.subTest(extra=extra):
                code, _, _ = run_cli(str(src), *extra)
                self.assertEqual(code, md2pdf.ExitCode.INPUT_ERROR)

    def test_output_overwriting_source_is_refused(self):
        src = self.write("d.tex", "x")
        code, _, err = run_cli(str(src), "--from", "markdown", "--to", "tex", str(src))
        self.assertEqual(code, md2pdf.ExitCode.INPUT_ERROR)
        self.assertIn("would overwrite", err)

    def test_missing_dependency_is_reported_before_work(self):
        src = self.write("d.md", "# x\n")
        with mock.patch.dict(os.environ, {"MD2PDF_PDF2DJVU": str(self.dir / "none")}):
            code, _, err = run_cli(str(src), "--to", "djvu", "--outdir", str(self.dir / "o"))
        if not HAS_PANDOC:
            self.skipTest("pandoc not installed")
        self.assertEqual(code, md2pdf.ExitCode.DEPENDENCY_ERROR)
        self.assertIn("pdf2djvu", err)
        self.assertFalse((self.dir / "o").exists())

    def test_output_resolution(self):
        cli = md2pdf.Cli()
        src = self.dir / "doc.md"
        ns = cli._parser.parse_args([str(src), "--to", "epub,epub2,mobi", "-d", str(self.dir / "b")])
        outputs = cli._resolve_outputs(ns, src)
        self.assertEqual({k: p.name for k, p in outputs.items()},
                         {"epub": "doc.epub", "epub2": "doc.epub2.epub", "mobi": "doc.mobi"})
        ns = cli._parser.parse_args([str(src), str(self.dir / "book.epub")])
        self.assertEqual(list(cli._resolve_outputs(ns, src)), ["epub"])

    @unittest.skipUnless(os.name == "posix", "POSIX required")
    def test_closed_stdout_pipe_is_silent(self):
        import subprocess
        proc = subprocess.Popen([sys.executable, str(ROOT / "md2pdf.py"), "--list-formats"],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        # Like "| head": close the reading end before the child writes anything,
        # so that every write hits a closed pipe (deterministic, no race).
        proc.stdout.close()
        stderr = proc.stderr.read().decode()
        proc.stderr.close()
        self.assertEqual(proc.wait(timeout=30), 0)
        self.assertNotIn("BrokenPipeError", stderr)

    def test_list_formats_and_check_deps(self):
        code, out, _ = run_cli("--list-formats")
        self.assertEqual(code, 0)
        self.assertIn("djvu", out)
        code, out, _ = run_cli("--check-deps")
        self.assertIn("pandoc", out)
        self.assertIn(code, (0, 2))


# --------------------------------------------------------------------------- #
#  Integration tests                                                           #
# --------------------------------------------------------------------------- #


@unittest.skipUnless(HAS_PANDOC, "pandoc not installed")
class IntegrationTests(TempDirTestCase):
    def test_markdown_to_pandoc_formats(self):
        src = self.write("doc.md", SAMPLE_MD)
        out = self.dir / "out"
        code, _, err = run_cli(str(src), "--to", "epub,epub2,fb2,html,docx,odt,rtf,tex",
                               "--outdir", str(out))
        self.assertEqual(code, 0, err)
        for name in ("doc.epub", "doc.epub2.epub", "doc.fb2", "doc.html", "doc.docx",
                     "doc.odt", "doc.rtf", "doc.tex"):
            self.assertTrue((out / name).stat().st_size > 0, name)
        self.assertEqual([p.name for p in out.iterdir() if p.name.endswith(".part")], [])

    @unittest.skipUnless(HAS_LATEX, "no LaTeX engine with system font support")
    def test_markdown_to_pdf_and_ps(self):
        src = self.write("doc.md", SAMPLE_MD)
        formats = "pdf,ps" if HAS_PDFTOPS else "pdf"
        code, _, err = run_cli(str(src), "--to", formats, "--outdir", str(self.dir / "o"))
        self.assertEqual(code, 0, err)
        self.assertTrue((self.dir / "o" / "doc.pdf").read_bytes().startswith(b"%PDF-"))

    @unittest.skipUnless(HAS_LATEX, "no LaTeX engine with system font support")
    def test_fake_calibre_and_pdf2djvu(self):
        """EPUB -> Calibre and PDF -> pdf2djvu chaining, with mocked tools."""
        src = self.write("doc.md", SAMPLE_MD)
        tools = self.dir / "tools"
        tools.mkdir()
        # ebook-convert IN OUT; pdf2djvu --dpi=N -o OUT IN
        calibre = make_tool(tools, "ebook-convert",
                            'head -c 60 /dev/zero > "$2"; printf BOOKMOBI >> "$2"\n')
        djvu = make_tool(tools, "pdf2djvu", 'printf "AT&TFORMxxxx" > "$3"\n')
        env = {"MD2PDF_EBOOK_CONVERT": str(calibre), "MD2PDF_PDF2DJVU": str(djvu)}
        with mock.patch.dict(os.environ, env):
            code, _, err = run_cli(str(src), "--to", "mobi,azw3,djvu", "-d", str(self.dir / "o"))
        self.assertEqual(code, 0, err)
        for name in ("doc.mobi", "doc.azw3", "doc.djvu"):
            self.assertTrue((self.dir / "o" / name).is_file(), name)

    def test_partial_failure_with_invalid_output(self):
        src = self.write("doc.md", SAMPLE_MD)
        tools = self.dir / "tools"
        tools.mkdir()
        broken = make_tool(tools, "ebook-convert", 'echo garbage > "$2"\n')
        with mock.patch.dict(os.environ, {"MD2PDF_EBOOK_CONVERT": str(broken)}):
            code, _, err = run_cli(str(src), "--to", "epub,mobi", "-d", str(self.dir / "o"))
        self.assertEqual(code, md2pdf.ExitCode.PARTIAL_FAILURE, err)
        self.assertTrue((self.dir / "o" / "doc.epub").is_file())
        self.assertFalse((self.dir / "o" / "doc.mobi").exists())

    @unittest.skipUnless(HAS_ASCIIDOCTOR, "Asciidoctor not installed")
    def test_asciidoc_input(self):
        src = self.write("doc.adoc", SAMPLE_ADOC)
        code, _, err = run_cli(str(src), "--to", "html,epub", "-d", str(self.dir / "o"))
        self.assertEqual(code, 0, err)
        html = (self.dir / "o" / "doc.html").read_text(encoding="utf-8")
        self.assertIn("AsciiDoc Sample", html)
        self.assertIn("<pre", html)  # literal block rendered in monospace

    @unittest.skipUnless(HAS_ASCIIDOCTOR, "Asciidoctor not installed")
    def test_asciidoc_missing_include_fails(self):
        src = self.write("bad.adoc", "= T\n\ninclude::absent.adoc[]\n")
        code, _, err = run_cli(str(src), "--to", "html")
        self.assertEqual(code, md2pdf.ExitCode.CONVERSION_ERROR)
        self.assertIn("include", err)


if __name__ == "__main__":
    unittest.main()
