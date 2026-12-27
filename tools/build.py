"""Builds the download for the releases: python tools/build.py <version> -> dist/Live-Stats-Dashboard.exe

Needs Windows, Python 3.12 from python.org (64 bit) and Pillow. The EXE is a small launcher that carries the dashboard and just
enough of this Python to run it, so nobody has to install anything. It contains no files of the game.
"""
import html
import importlib.metadata
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import PIL

ROOT = Path(__file__).resolve().parent.parent
PYTHON, PILLOW = Path(sys.base_prefix), Path(PIL.__file__).parent
COMPILER = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
LATEST = "https://api.github.com/repos/Tangos-Mods/Live-Stats-Dashboard/releases/latest"       # where the EXE looks for updates
TAG = f"python{sys.version_info.major}{sys.version_info.minor}"
PROGRAM = ("pythonw.exe", f"{TAG}.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll")
MODULES = ("_ctypes.pyd", "libffi-8.dll", "_sqlite3.pyd", "sqlite3.dll", "_socket.pyd", "select.pyd", "_queue.pyd", "_elementtree.pyd",
           "pyexpat.pyd", "unicodedata.pyd")
LEFT_OUT = {"test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "site-packages", "lib2to3", "venv", "pydoc_data", "msilib",
            "distutils", "unittest", "asyncio", "multiprocessing", "concurrent", "curses", "dbm", "wsgiref", "xmlrpc", "__pycache__"}


def compiled(source, name):
    """Byte code of a file, without the path it had on this PC."""
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "code.pyc"
        py_compile.compile(str(source), str(target), dfile=name, doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
        return target.read_bytes()


def runtime(target):
    """Python as in its "embeddable package": the ._pth file keeps it apart from any other Python on the PC."""
    target.mkdir(parents=True)
    for name in PROGRAM:
        shutil.copy(PYTHON / name, target)
    for name in MODULES:
        shutil.copy(PYTHON / "DLLs" / name, target)
    with zipfile.ZipFile(target / f"{TAG}.zip", "w", zipfile.ZIP_DEFLATED) as library:
        for source in sorted((PYTHON / "Lib").rglob("*.py")):
            name = source.relative_to(PYTHON / "Lib")
            if not LEFT_OUT.intersection(name.parts):
                library.writestr(name.with_suffix(".pyc").as_posix(), compiled(source, name.as_posix()))
    (target / "PIL").mkdir()
    for source in sorted(PILLOW.glob("*.py")):
        (target / "PIL" / f"{source.stem}.pyc").write_bytes(compiled(source, f"PIL/{source.name}"))
    shutil.copy(next(PILLOW.glob("_imaging.*.pyd")), target / "PIL")
    (target / f"{TAG}._pth").write_text(f"{TAG}.zip\n.\n../app\n")
    shutil.copy(PYTHON / "LICENSE.txt", target / "LICENSE-Python.txt")
    page = (PYTHON / "Doc/html/license.html").read_text("utf-8")            # licences of code that is part of Python
    part = page[page.index('<section id="licenses-and-acknowledgements-for-incorporated-software">'):page.index('<div class="sphinxsidebar"')]
    (target / "LICENSE-Python-incorporated.txt").write_text(html.unescape(re.sub(r"<[^>]+>", "", part)), "utf-8-sig")
    pillow = importlib.metadata.distribution("pillow")
    shutil.copy(next(pillow.locate_file(f) for f in pillow.files if f.name == "LICENSE"), target / "LICENSE-Pillow.txt")


def launcher(version, payload, program, latest=LATEST, *options):
    """Compiles tools/launcher.cs with the payload inside."""
    source = Path(program).with_suffix(".cs")
    source.write_text((ROOT / "tools/launcher.cs").read_text("utf-8").replace("@VERSION@", version).replace("@LATEST@", latest), "utf-8-sig")
    subprocess.run([COMPILER, "/nologo", "/target:winexe", "/optimize", f"/resource:{payload},payload.zip",
                    "/reference:System.Windows.Forms.dll", "/reference:System.Web.Extensions.dll", "/reference:System.IO.Compression.dll",
                    "/reference:System.IO.Compression.FileSystem.dll", *options, f"/out:{program}", source], check=True)
    source.unlink()


def main(version):
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        sys.exit("version must look like 1.2.3")
    dist = ROOT / "dist"
    folder = dist / "payload"                                   # what the EXE unpacks on the user's PC
    shutil.rmtree(folder, ignore_errors=True)
    app = folder / "app"
    shutil.copytree(ROOT / "dashboard", app, ignore=lambda path, names: (
        {"data", "tests", "icons", "fonts", "__pycache__"} & set(names)))        # own figures and files of the game stay here
    (app / "version.txt").write_text(version, "utf-8")          # shown in the title of the window
    runtime(folder / "runtime")
    shutil.copy(ROOT / "LICENSE", folder / "LICENSE.txt")
    payload = dist / "payload.zip"
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for file in sorted(folder.rglob("*")):
            if file.is_file():
                z.write(file, file.relative_to(folder).as_posix())
    program = dist / "Live-Stats-Dashboard.exe"                 # the same name in every release: mod.io links to it, updates look for it
    launcher(version, payload, program, LATEST, f"/win32icon:{app / 'web/app.ico'}")
    payload.unlink()
    shutil.rmtree(folder)
    print(f"{program}: {program.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(*sys.argv[1:] or [""])
