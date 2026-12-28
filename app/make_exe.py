"""Makes Rezilon.exe, so Windows lists her as Rezilon instead of Python. Run it again if the file ever goes missing.

It is a copy of the Python program that runs her, with her name and icon on it. Nothing else is different.
"""

import ctypes
import ctypes.wintypes as wt
import shutil
import struct
import sys
from pathlib import Path

NAME, ICON = "Rezilon", Path(__file__).parent / "ui" / "rezilon.ico"
BASE, HOME = Path(sys.base_prefix), Path(sys.prefix) / "Scripts"
RT_ICON, RT_GROUP_ICON, RT_VERSION, ENGLISH = 3, 14, 16, 1033
k = ctypes.WinDLL("kernel32", use_last_error=True)
P = ctypes.c_void_p
NAMES, LANGS = ctypes.WINFUNCTYPE(wt.BOOL, P, P, P, P), ctypes.WINFUNCTYPE(wt.BOOL, P, P, P, wt.WORD, P)
for f, res, args in ((k.LoadLibraryExW, P, [wt.LPCWSTR, P, wt.DWORD]), (k.FreeLibrary, wt.BOOL, [P]), (k.EnumResourceNamesW, wt.BOOL, [P, P, NAMES, P]), (k.EnumResourceLanguagesW, wt.BOOL, [P, P, P, LANGS, P]),
                     (k.BeginUpdateResourceW, P, [wt.LPCWSTR, wt.BOOL]), (k.UpdateResourceW, wt.BOOL, [P, P, P, wt.WORD, P, wt.DWORD]), (k.EndUpdateResourceW, wt.BOOL, [P, wt.BOOL])):
    f.restype, f.argtypes = res, args


def block(key, value=b"", length=0, text=0, inside=()):
    """One piece of Windows' version information. Every part starts on a multiple of 4."""
    pad = lambda b: b + b"\0" * (-len(b) % 4)
    body = pad(pad(b"\0" * 6 + (key + "\0").encode("utf-16-le")) + value)
    for piece in inside:
        body = pad(body) + piece
    return struct.pack("<HHH", len(body), length, text) + body[6:]


def version():
    words = {"FileDescription": NAME, "ProductName": NAME, "InternalName": NAME, "OriginalFilename": f"{NAME}.exe", "FileVersion": "1.0", "ProductVersion": "1.0", "Comments": "Runs on Python"}
    strings = [block(a, (b + "\0").encode("utf-16-le"), len(b) + 1, 1) for a, b in words.items()]
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x10000, 0x10000, 0, 0x10000, 0, 0x3F, 0, 0x40004, 1, 0, 0, 0)
    return block("VS_VERSION_INFO", fixed, len(fixed), 0, [block("StringFileInfo", text=1, inside=[block("040904B0", text=1, inside=strings)]),
                                                           block("VarFileInfo", text=1, inside=[block("Translation", struct.pack("<HH", ENGLISH, 1200), 4)])])


def old_ones(path):
    """The icons and version information the copy still has from Python."""
    found, module = [], k.LoadLibraryExW(str(path), None, 0x22)
    for kind in (RT_ICON, RT_GROUP_ICON, RT_VERSION):
        names = []
        k.EnumResourceNamesW(module, kind, NAMES(lambda m, t, n, x: names.append(n) or True), None)
        for n in names:
            if n < 65536:
                k.EnumResourceLanguagesW(module, kind, n, LANGS(lambda m, t, n2, lang, x: found.append((kind, n, lang)) or True), None)
    k.FreeLibrary(module)
    return found


def main():
    new, exe = HOME / f"{NAME}.new.exe", HOME / f"{NAME}.exe"
    shutil.copyfile(BASE / "pythonw.exe", new)
    for dll in [*BASE.glob("python3*.dll"), *BASE.glob("vcruntime*.dll")]:
        if not (HOME / dll.name).exists():
            shutil.copyfile(dll, HOME / dll.name)
    ico = ICON.read_bytes()
    count = struct.unpack_from("<H", ico, 4)[0]
    pictures = [struct.unpack_from("<BBBBHHII", ico, 6 + 16 * i) for i in range(count)]
    group = struct.pack("<HHH", 0, 1, count) + b"".join(struct.pack("<BBBBHHIH", *p[:7], i + 1) for i, p in enumerate(pictures))
    old = old_ones(new)
    job = k.BeginUpdateResourceW(str(new), False)
    put = lambda kind, n, lang, data: k.UpdateResourceW(job, kind, n, lang, data, len(data) if data else 0)
    good = all([put(*o, None) for o in old] + [put(RT_ICON, i + 1, ENGLISH, ico[p[7]:p[7] + p[6]]) for i, p in enumerate(pictures)]
               + [put(RT_GROUP_ICON, 1, ENGLISH, group), put(RT_VERSION, 1, ENGLISH, version())])
    if not k.EndUpdateResourceW(job, not good) or not good:
        new.unlink()
        raise SystemExit(f"Windows wouldn't change the file (error {ctypes.get_last_error()}).")
    new.replace(exe)
    print(exe)


if __name__ == "__main__":
    main()
