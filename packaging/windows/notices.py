"""Write THIRD_PARTY_NOTICES.txt for the frozen Desktop payload (run with the pinned build Python).

Lists every runtime distribution pinned in requirements-build.txt (build-only tools excluded) with its version,
declared license and the license/notice files shipped in its metadata, plus the CPython license, the
PyInstaller bootloader exception and the Microsoft WebView2 SDK assemblies bundled by pywebview.
Offline: reads installed metadata only.

    python notices.py <requirements-build.txt> <output THIRD_PARTY_NOTICES.txt>
"""

import sys
from importlib import metadata
from pathlib import Path

# Used only to build the executable; not part of the shipped payload (the PyInstaller bootloader is covered below).
BUILD_ONLY = {"pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "pefile", "setuptools", "pip",
              "types-certifi", "types-toml"}
LICENSE_HINTS = ("license", "licence", "copying", "notice", "authors")


def requirement_names(path):
    names = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line and "==" in line:
            names.append(line.split("==", 1)[0].strip())
    return names


def license_texts(dist):
    texts = []
    for file in dist.files or ():
        name = file.name.lower()
        if ".dist-info" in str(file).lower() and any(hint in name for hint in LICENSE_HINTS):
            path = Path(dist.locate_file(file))
            if path.is_file():
                texts.append((file.name, path.read_text(encoding="utf-8", errors="replace").strip()))
    return texts


def render(names):
    out = ["Product Classifier V2 - third-party notices", "=" * 44, "",
           "Internal use only. This Windows application bundles the components below; each remains under its",
           "own license. The Modal worker image is built on the user's own Modal account from the pinned",
           "worker requirements and is not part of this payload.", ""]
    base = Path(sys.base_prefix) / "LICENSE.txt"
    out += ["-" * 78, f"CPython {sys.version.split()[0]} (PSF License)", "-" * 78,
            base.read_text(encoding="utf-8", errors="replace").strip() if base.is_file() else "PSF-2.0", ""]
    out += ["-" * 78, "PyInstaller bootloader",
            "-" * 78, "GPL-2.0-or-later with the PyInstaller bootloader exception, which permits distributing",
            "the bootloader with programs built by PyInstaller under any license.", ""]
    out += ["-" * 78, "Microsoft Edge WebView2 SDK (Microsoft.Web.WebView2.*.dll, WebView2Loader.dll)", "-" * 78,
            "Redistributed inside pywebview under the Microsoft WebView2 SDK license. The WebView2 Runtime",
            "itself is provided by Windows and is not bundled.", ""]
    for name in sorted(set(names) - BUILD_ONLY, key=str.lower):
        dist = metadata.distribution(name)
        meta = dist.metadata
        declared = meta.get("License-Expression") or (meta.get("License") or "").splitlines()[0:1]
        declared = declared if isinstance(declared, str) else (declared[0] if declared else "")
        if not declared:
            classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or () if c.startswith("License")]
            declared = ", ".join(classifiers) or "see project metadata"
        out += ["-" * 78, f"{meta['Name']} {dist.version} - {declared}", "-" * 78]
        texts = license_texts(dist)
        if not texts:
            out.append("(No license file in the installed metadata; license as declared above.)")
        for file_name, text in texts:
            out += [f"[{file_name}]", text, ""]
        out.append("")
    return "\n".join(out) + "\n"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        raise SystemExit(__doc__)
    Path(argv[1]).write_text(render(requirement_names(argv[0])), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
