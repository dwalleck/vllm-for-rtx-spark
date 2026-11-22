"""Windows ARM64 adapter audit, not a sandbox or an OS-wide file-open trace."""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from hashlib import file_digest
import os
from pathlib import Path, PurePosixPath
import re
import site
import stat
import sys
import sysconfig
import tempfile
from zipfile import BadZipFile, ZipFile


_WHEEL_SHA256 = "f7f3ba5c7e6b437734e9687d59ce6f5258642d5ac17c3ffbda78e290fe650ec3"
_SOURCE_FILES = frozenset(
    Path(f"benchmarks/evaluation/{name}.py") for name in (
        "run", "csf_check", "csf_inputs", "csf_candidate", "ple_check", "ple_inputs", "ple_candidate",
        "loader_check", "loader_oracle", "loader_candidate", "stripped_check", "stripped_inventory",
    )
) | {Path(f"src/recipes/qwen3_8/helpers/{name}.py") for name in ("raw_reader", "csf_codec")}
_CYTHON_NAMES = {"mbx_csf", "mbx_depth", "mbx_loader", "mbx_marlin_csf", "mbx_proxy"}
_NATIVE_NAMES = _CYTHON_NAMES | {"mbx_original_csf_native_host", "mbx_mtp", "mbx_ple", "mbx_table"}
_BARE_NAMES = _NATIVE_NAMES | {f"lib{name}" for name in _NATIVE_NAMES}
_NATIVE_CLOSED = re.compile(
    rf"(?:lib)?(?:{'|'.join(sorted(_NATIVE_NAMES))})(?:[._-].*)?\.(?:dll|pyd|so(?:\.[\d.]+)?)$"
)
_ARCHIVE_SUFFIXES = {".zip", ".whl", ".egg", ".pyz"}
_SITE_DIRS = {"site-packages", "dist-packages"}
_REQUIRED_CACHE_VARS = (
    "TEMP", "TMP", "FLASHINFER_WORKSPACE_BASE", "XDG_CACHE_HOME", "TORCH_EXTENSIONS_DIR",
    "TRITON_CACHE_DIR", "CUDA_CACHE_PATH", "CUTE_DSL_CACHE_DIR",
)
_OTHER_CACHE_VARS = (
    "TMPDIR", "FLASHINFER_WORKSPACE_DIR", "FLASHINFER_CUBIN_DIR", "FLASHINFER_JIT_DIR", "TRITON_HOME",
    "TORCH_HOME", "TORCHINDUCTOR_CACHE_DIR", "CCACHE_DIR", "LOCALAPPDATA_OVERRIDE",
)
_PTH_LINES = {
    "nvidia_cutlass_dsl_packages.pth": (
        "import sys, os, nvidia_cutlass_dsl; sys.path.insert(0, os.path.join(nvidia_cutlass_dsl.__path__[0], 'dsl_packages'))",
    ),
    "pywin32.pth": ("win32", "win32\\lib", "pythonwin", "import pywin32_bootstrap"),
    "distutils-precedence.pth": (
        "import os; var = 'SETUPTOOLS_USE_DISTUTILS'; enabled = os.environ.get(var, 'local') == 'local'; "
        "enabled and __import__('_distutils_hack').add_shim();",
    ),
}


class InventoryError(RuntimeError):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code = code
        self.details = details


def _invalid(message, **details):
    raise InventoryError("stripped_environment_invalid", message, **details)


def _closed_component(part):
    name = part.rstrip(" .").casefold()
    return (name in _BARE_NAMES
            or name.partition(".")[0] in _CYTHON_NAMES and name.endswith((".py", ".pyc", ".pyd", ".so"))
            or _NATIVE_CLOSED.fullmatch(name) is not None
            or name.startswith("marlin_csf") and name.endswith(".cubin"))


def _closed_path(path):
    return any(_closed_component(part.split(":", 1)[0]) for part in Path(path).parts)


def _closed_module(name):
    return any(part.casefold() in _CYTHON_NAMES for part in name.split("."))


def _reject_closed(path, *, basename=False):
    closed = _closed_component(path.name) if basename else _closed_path(path)
    if closed:
        raise InventoryError("stripped_closed_artifact", f"Closed identity found: {path}", path=str(path))


def _reparse(info):
    return bool(info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _absolute(path):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        _invalid(f"Non-absolute or traversing path: {path}")
    return path


def _plain_path(path, *, directory=True):
    path = _absolute(path)
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if _reparse(info):
            _invalid(f"Reparse point in a proof path: {part}")
    if directory and not stat.S_ISDIR(info.st_mode):
        _invalid(f"Expected a directory: {path}")
    if not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        _invalid(f"Expected a private regular file: {path}")
    return path.resolve(strict=True)


def _scan_archive(archive, label, stats, depth=0):
    for member in archive.infolist():
        stats["archive_members"] += 1
        if stats["archive_members"] > 250_000:
            _invalid(f"Archive-member scan bound exceeded at {label}")
        name = PurePosixPath(member.filename.replace("\\", "/"))
        if any(_closed_component(part) for part in name.parts):
            path = f"{label}!/{member.filename}"
            raise InventoryError("stripped_closed_artifact", f"Closed archive member: {path}", path=path)
        if (name.is_absolute() or ".." in name.parts or any(":" in part for part in name.parts)
                or stat.S_ISLNK(member.external_attr >> 16)):
            _invalid(f"Redirecting member in archive {label}: {member.filename}")
        if not member.is_dir() and name.suffix.casefold() in _ARCHIVE_SUFFIXES:
            if depth == 3 or member.file_size > 128 * 1024 * 1024:
                _invalid(f"Nested archive exceeds scan bound: {label}!/{member.filename}")
            with archive.open(member) as stream, ZipFile(stream) as nested:
                _scan_archive(nested, f"{label}!/{member.filename}", stats, depth + 1)


def _scan(root, *, private=False, source=False, shallow=False, startup=False):
    _reject_closed(root)
    count = {"entries": 0, "archives": 0, "archive_members": 0}
    found = set()
    found_directories = set()
    pending = [root]
    while pending:
        directory = pending.pop()
        if source:
            found_directories.add(directory.relative_to(root))
        with os.scandir(directory) as entries:
            for entry in entries:
                count["entries"] += 1
                if count["entries"] > 250_000:
                    _invalid(f"Filesystem scan bound exceeded under {root}")
                path = Path(entry.path)
                _reject_closed(path, basename=True)
                # DirEntry.stat() does not report hardlink counts on Windows.
                info = path.lstat() if not shallow else None
                if not shallow and _reparse(info):
                    _invalid(f"Reparse point under scanned root: {path}")
                if entry.is_dir(follow_symlinks=False):
                    if not shallow:
                        pending.append(path)
                    continue
                if not shallow and (not stat.S_ISREG(info.st_mode) or private and info.st_nlink != 1):
                    _invalid(f"Not an unredirected regular file under {root}: {path}")
                if source:
                    found.add(path.relative_to(root))
                if startup and (path.name.casefold() in {"sitecustomize.py", "usercustomize.py"}
                                or path.suffix.casefold() == ".egg-link" or path.name.endswith("._pth")):
                    _invalid(f"Unapproved Python startup or editable-install file: {path}")
                if startup and path.suffix.casefold() == ".pth" and path.parent.name.casefold() in _SITE_DIRS:
                    lines = tuple(line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines()
                                  if line.strip() and not line.startswith("#"))
                    if lines != _PTH_LINES.get(path.name.casefold()):
                        _invalid(f"Unapproved Python startup instructions: {path}")
                if not shallow and path.suffix.casefold() in _ARCHIVE_SUFFIXES:
                    count["archives"] += 1
                    with ZipFile(path) as archive:
                        _scan_archive(archive, str(path), count)
    if source:
        directories = {parent for path in _SOURCE_FILES for parent in path.parents}
        if found != _SOURCE_FILES or found_directories != directories:
            _invalid("Extracted harness manifest differs from its allowlist",
                     unexpected=sorted(map(str, (found - _SOURCE_FILES) | (found_directories - directories))),
                     missing=sorted(map(str, _SOURCE_FILES - found)))
    return count


@dataclass(frozen=True)
class _Roots:
    tree: Path
    work: Path
    venv: Path
    base: Path
    site: Path
    windows: Path
    tools: tuple[Path, ...]
    imports: frozenset[Path]
    path: tuple[Path, ...]
    caches: dict[str, str]


_ROOTS: _Roots | None = None


def _under(path, roots):
    return any(path.is_relative_to(root) for root in roots)


def _tool_roots():
    roots = []
    program_files = {Path(os.environ[var]).resolve(strict=True) for var in ("ProgramFiles", "ProgramFiles(x86)")
                     if os.environ.get(var)}
    standard = tuple(folder / name for folder in program_files
                     for name in ("Microsoft Visual Studio", "Windows Kits", "LLVM"))
    for var in ("VCToolsInstallDir", "WindowsSdkDir"):
        if os.environ.get(var):
            root = _absolute(os.environ[var]).resolve(strict=True)
            if not _under(root, standard):
                _invalid(f"{var} is not in a standard Windows toolchain installation: {root}")
            roots.append(root)
    for var in ("CUDA_PATH", "CUDA_HOME", "CUDAToolkit_ROOT"):
        if os.environ.get(var):
            root = _absolute(os.environ[var]).resolve(strict=True)
            if not (root / "bin/nvcc.exe").is_file() or not (root / "include/cuda.h").is_file():
                _invalid(f"{var} is not a CUDA toolkit: {root}")
            roots.append(root)
    for var in ("CC", "CXX", "CUDACXX"):
        if os.environ.get(var):
            compiler = _absolute(os.environ[var]).resolve(strict=True)
            msys = Path(compiler.anchor) / "msys64/clangarm64"
            if (not compiler.is_file() or compiler.name.casefold() not in
                    {"cl.exe", "clang.exe", "clang++.exe", "clang-cl.exe", "nvcc.exe"}
                    or not _under(compiler, (*standard, *roots, msys))):
                _invalid(f"{var} is not a trusted native toolchain executable: {compiler}")
            if not _under(compiler, roots):
                roots.append(compiler.parent)
    return tuple(dict.fromkeys(roots))


def _get_import_roots(roots, extra=()):
    result = []
    for value in sys.path:
        path = _absolute(value)
        resolved = path.resolve()
        _reject_closed(path)
        _reject_closed(resolved)
        if (_external_site(path, roots, extra) or resolved not in roots.imports and resolved not in extra
                or resolved.is_file() and resolved.suffix.casefold() not in _ARCHIVE_SUFFIXES):
            _invalid(f"Unexpected Python import root: {path}", path=str(path))
        result.append(resolved)
    if roots.site not in result:
        _invalid("The private site-packages directory is not on sys.path")
    return tuple(result)


def _private_location(value, work):
    path = _absolute(value)
    if not path.resolve().is_relative_to(work):
        _invalid(f"Cache/temporary path outside the private workspace: {path}")
    for part in (path, *path.parents):
        if part == work:
            return path.resolve()
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if _reparse(info):
            _invalid(f"Reparse point on a cache/temporary path: {part}")
    _invalid(f"Cache/temporary path is not lexically inside the private workspace: {path}")


def _cache_paths(work):
    paths = {var: str(_private_location(os.environ.get(var, ""), work)) for var in _REQUIRED_CACHE_VARS}
    paths.update({var: str(_private_location(os.environ[var], work)) for var in _OTHER_CACHE_VARS
                  if os.environ.get(var)})
    if sys.pycache_prefix:
        paths["pycache_prefix"] = str(_private_location(sys.pycache_prefix, work))
    _private_location(tempfile.gettempdir(), work)
    return paths


def _windows_directory():
    function = ctypes.WinDLL("kernel32.dll", use_last_error=True).GetSystemWindowsDirectoryW
    function.argtypes = (wintypes.LPWSTR, wintypes.UINT)
    function.restype = wintypes.UINT
    buffer = ctypes.create_unicode_buffer(32_768)
    copied = function(buffer, len(buffer))
    if not 0 < copied < len(buffer):
        raise ctypes.WinError(ctypes.get_last_error())
    return _absolute(buffer.value).resolve(strict=True)


def prepare_worker(tree: Path) -> dict:
    """Check this process's resolver; the parent preflights the shared files."""
    global _ROOTS
    _ROOTS = None
    try:
        if sys.platform != "win32" or sysconfig.get_platform() != "win-arm64":
            _invalid("A native Windows ARM64 Python process is required")
        if not sys.flags.isolated or not sys.dont_write_bytecode or site.ENABLE_USER_SITE is not False:
            _invalid("Launch the private interpreter using -I -B without user site-packages")
        tree = _plain_path(tree)
        parent = tree.parent
        venv = _plain_path(Path(sys.prefix))
        base = _plain_path(Path(sys.base_prefix))
        work = _plain_path(parent / "work")
        if (tree != parent / "tree" or venv != parent / "venv" or base.is_relative_to(parent)
                or Path(sys.executable).resolve(strict=True) != venv / "Scripts/python.exe"
                or not _plain_path(Path.cwd()).is_relative_to(work)):
            _invalid("Use sibling tree, venv and work directories with cwd under work")
        cfg = dict(line.partition("=")[::2] for line in (venv / "pyvenv.cfg").read_text(encoding="utf-8").splitlines())
        cfg = {key.strip().casefold(): value.strip() for key, value in cfg.items()}
        if (cfg.get("include-system-site-packages", "").casefold() != "false"
                or _absolute(cfg.get("home", "")).resolve(strict=True) != base):
            _invalid("Expected a dedicated venv without system site-packages")
        for var in ("PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE", "PYTHONSTARTUP", "VLLM_PLUGINS",
                    "CONDA_PREFIX", "LD_PRELOAD", "CUDA_INJECTION64_PATH", "CMAKE_TOOLCHAIN_FILE"):
            if os.environ.get(var):
                _invalid(f"Unexpected environment override: {var}")
        if os.environ.get("VIRTUAL_ENV") and Path(os.environ["VIRTUAL_ENV"]).resolve() != venv:
            _invalid("VIRTUAL_ENV points to a foreign virtual environment")
        caches = _cache_paths(work)
        windows = _windows_directory()
        if _absolute(os.environ["SystemRoot"]).resolve(strict=True) != windows:
            _invalid("SystemRoot differs from the Windows installation directory")
        tools = _tool_roots()
        path = tuple(_absolute(folder).resolve(strict=True) for folder in os.environ["PATH"].split(os.pathsep))
        for folder in path:
            if (not folder.is_dir() or folder not in (venv / "Scripts", windows, windows / "System32")
                    and not _under(folder, tools) or any(part.casefold() in _SITE_DIRS for part in folder.parts)):
                _invalid(f"Unexpected native search directory on PATH: {folder}")
        for var in ("INCLUDE", "LIB", "LIBPATH", "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH",
                    "PKG_CONFIG_PATH", "PKG_CONFIG_LIBDIR", "CMAKE_PREFIX_PATH"):
            for value in filter(None, os.environ.get(var, "").split(os.pathsep)):
                folder = _absolute(value).resolve()
                if not _under(folder, tools) or any(part.casefold() in _SITE_DIRS for part in folder.parts):
                    _invalid(f"Unexpected toolchain search directory in {var}: {folder}")
        installed = _plain_path(venv / "Lib/site-packages")
        if Path(sysconfig.get_path("purelib")).resolve() != installed:
            _invalid("sysconfig does not point at the private site-packages directory")
        stdlib_zip = base / f"python{sys.version_info.major}{sys.version_info.minor}.zip"
        imports = frozenset((base, base / "DLLs", base / "Lib", stdlib_zip, venv, installed,
                             tree / "benchmarks/evaluation", installed / "win32", installed / "win32/lib",
                             installed / "pythonwin", installed / "nvidia_cutlass_dsl/dsl_packages"))
        roots = _Roots(tree, work, venv, base, installed, windows, tools, imports, path, caches)
        import_roots = _get_import_roots(roots)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise InventoryError("stripped_environment_invalid", f"Cannot validate private resolver: {exc}") from exc
    _ROOTS = roots
    return {"status": "pass", "tree": str(tree), "work": str(work), "venv": str(venv),
            "base_python": str(base), "cwd": str(Path.cwd()), "path": list(map(str, path)), "cache_paths": caches,
            "import_roots": list(map(str, import_roots)), "toolchain_roots": list(map(str, tools))}


def preflight(tree: Path, wheel: Path) -> dict:
    """Validate the private filesystem and the only supplied distribution archive."""
    global _ROOTS
    report = prepare_worker(tree)
    roots = _ROOTS
    try:
        wheel = _plain_path(wheel, directory=False)
        _reject_closed(wheel)
        scans = {"source": _scan(roots.tree, private=True, source=True),
                 "venv": _scan(roots.venv, private=True, startup=True),
                 "work": _scan(roots.work, private=True),
                 "base_python": _scan(roots.base, startup=True),
                 "native_search": {str(folder): _scan(folder, shallow=True) for folder in dict.fromkeys(roots.path)
                                   if not folder.is_relative_to(roots.venv)}}
        stats = {"archive_members": 0}
        with wheel.open("rb") as handle:
            with ZipFile(handle) as archive:
                _scan_archive(archive, str(wheel), stats)
            handle.seek(0)
            digest = file_digest(handle, "sha256").hexdigest()
        if digest != _WHEEL_SHA256:
            _invalid(f"FlashInfer wheel SHA-256 mismatch: {digest}", path=str(wheel), sha256=digest)
    except InventoryError:
        _ROOTS = None
        raise
    except (OSError, ValueError, RuntimeError, KeyError, BadZipFile) as exc:
        _ROOTS = None
        raise InventoryError("stripped_inventory_error", f"Filesystem/archive enumeration failed: {exc}") from exc
    return {**report, "filesystem_scans": scans, "wheel": {"path": str(wheel), "sha256": digest, **stats},
            "method": "Omission from allowlisted Git export and private copied venv; validated resolver/search roots. "
                      "Host installations were not removed or denied OS-wide."}


def scan_model(root: Path) -> dict:
    """Resolve a checkpoint junction explicitly; scan names, not tensor contents."""
    try:
        original = _absolute(root)
        root = original.resolve(strict=True)
        _reject_closed(original)
        _reject_closed(root)
        return {"status": "pass", "input": str(original), "resolved": str(root), "scan": _scan(root)}
    except (OSError, ValueError, KeyError, BadZipFile) as exc:
        raise InventoryError("stripped_inventory_error", f"Checkpoint enumeration failed: {exc}") from exc


def _native_images():
    # These are loader images, not CUDA driver cubins or arbitrary memory maps.
    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)
    current = kernel.GetCurrentProcess
    current.argtypes, current.restype = (), wintypes.HANDLE
    enumerate_modules = kernel.K32EnumProcessModulesEx
    enumerate_modules.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE), wintypes.DWORD,
                                  ctypes.POINTER(wintypes.DWORD), wintypes.DWORD)
    enumerate_modules.restype = wintypes.BOOL
    module_filename = kernel.GetModuleFileNameW
    module_filename.argtypes = (wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD)
    module_filename.restype = wintypes.DWORD
    process = current()
    needed = wintypes.DWORD()
    capacity = 256
    while capacity <= 16_384:
        modules = (wintypes.HMODULE * capacity)()
        if not enumerate_modules(process, modules, ctypes.sizeof(modules), ctypes.byref(needed), 3):
            raise ctypes.WinError(ctypes.get_last_error())
        if needed.value <= ctypes.sizeof(modules):
            break
        capacity = max(capacity * 2, needed.value // ctypes.sizeof(wintypes.HMODULE) + 1)
    else:
        raise RuntimeError("Native module count exceeds the inventory bound")
    count, remainder = divmod(needed.value, ctypes.sizeof(wintypes.HMODULE))
    if not count or remainder:
        raise RuntimeError("Incomplete native module inventory")
    buffer = ctypes.create_unicode_buffer(32_768)
    paths = set()
    for index in range(count):
        copied = module_filename(modules[index], buffer, len(buffer))
        if not copied or copied == len(buffer):
            raise ctypes.WinError(ctypes.get_last_error())
        paths.add(_absolute(buffer.value))
    return sorted(paths)


def _external_site(path, roots, extra=()):
    return any(part.casefold() in _SITE_DIRS for part in path.parts) and not _under(path, (roots.site, *extra))


def _native_allowed(path, roots):
    if _under(path, (roots.windows, roots.venv, roots.base, roots.work, *roots.tools)):
        return True
    # Windows Defender injects this OS image into JIT/compiler processes. Do
    # not admit the whole ProgramData tree or grant a new DLL search root.
    defender = Path(os.environ["ProgramData"]) / "Microsoft/Windows Defender/Platform"
    if path.parent.parent == defender and path.name.casefold() == "mpoav.dll":
        with path.open("rb") as handle:
            return file_digest(handle, "sha256").hexdigest() == "33bd1161a183241cc55cab987506ebe003162b1b3adf04051f2b00c8e99ad607"
    return False


def _python_allowed(path, roots, extra):
    return (_under(path, (roots.tree, roots.venv, roots.base, *extra))
            or path.is_relative_to(roots.work) and path.suffix.casefold() == ".pyd")


def _prepared():
    if _ROOTS is None:
        raise InventoryError("stripped_inventory_error", "Prepare this worker before taking inventories")
    return _ROOTS


def snapshot(*, extra_import_roots: tuple[Path, ...] = ()) -> dict:
    """Take a fail-closed snapshot of this worker's native and Python loaders."""
    roots = _prepared()
    result = {"status": "fail", "native_images": [], "python_modules": [], "import_roots": [],
              "closed_images": [], "closed_python_modules": [], "external_site_images": [],
              "unexpected_native_images": [], "unexpected_python_origins": []}
    try:
        extra = tuple(_plain_path(path) for path in extra_import_roots)
        for directory in extra:
            if directory == roots.work or not directory.is_relative_to(roots.work):
                _invalid(f"Candidate extraction must be inside private work: {directory}")
            _scan(directory, private=True)
        result["import_roots"] = list(map(str, _get_import_roots(roots, extra)))
        current_path = tuple(_absolute(value).resolve(strict=True) for value in os.environ["PATH"].split(os.pathsep))
        if (current_path != roots.path or _cache_paths(roots.work) != roots.caches
                or not _plain_path(Path.cwd()).is_relative_to(roots.work)):
            _invalid("Native search PATH, caches or cwd changed after resolver preparation")
        for path in _native_images():
            result["native_images"].append(str(path))
            canonical = path.resolve(strict=True)
            if _closed_path(path) or _closed_path(canonical):
                result["closed_images"].append(str(path))
            if _external_site(path, roots) or _external_site(canonical, roots):
                result["external_site_images"].append(str(path))
            if not _native_allowed(canonical, roots):
                result["unexpected_native_images"].append(str(path))
        canonical_paths = {}
        for name, module in sorted(sys.modules.copy().items()):
            attributes = vars(module) if module is not None else {}
            spec = attributes.get("__spec__")
            file = attributes.get("__file__")
            origin = getattr(spec, "origin", None)
            locations = sorted(set(attributes.get("__path__") or ()) |
                               set(getattr(spec, "submodule_search_locations", None) or ()))
            result["python_modules"].append({"name": name, "file": file, "origin": origin, "search_locations": locations})
            closed = _closed_module(name)
            for value in (file, origin, *locations):
                if value is None or value in {"built-in", "frozen", "namespace"}:
                    continue
                if value not in canonical_paths:
                    path = _absolute(value)
                    resolved = path.resolve()  # zipimport origins need not be real filesystem files.
                    canonical_paths[value] = (_closed_path(path) or _closed_path(resolved),
                                              _external_site(path, roots, extra) or _external_site(resolved, roots, extra)
                                              or not _python_allowed(resolved, roots, extra))
                closed_path, wrong_origin = canonical_paths[value]
                closed |= closed_path
                if wrong_origin:
                    result["unexpected_python_origins"].append({"name": name, "path": str(value)})
            if closed:
                result["closed_python_modules"].append(name)
    except InventoryError as exc:
        exc.details = {**result, **exc.details}
        raise
    except Exception as exc:
        raise InventoryError("stripped_inventory_error", f"Process inventory failed: {exc}", **result) from exc
    if result["closed_images"] or result["closed_python_modules"]:
        raise InventoryError("stripped_closed_artifact", "Closed identities appeared in the process inventory", **result)
    if result["external_site_images"] or result["unexpected_native_images"] or result["unexpected_python_origins"]:
        raise InventoryError("stripped_environment_invalid", "Unexpected origins appeared in the process inventory", **result)
    result["status"] = "pass"
    return result


def install_audit_hook():
    """Deny Python audit events for closed identities; native opens are not traced."""
    roots = _prepared()
    attempts = []
    count = closed = 0

    def deny(event, target, *, closed_identity=True):
        nonlocal count, closed
        count += 1
        closed += int(closed_identity)
        if len(attempts) < 100:
            attempts.append({"event": event, "target": str(target),
                             "kind": "closed_identity" if closed_identity else "foreign_search_root"})
        raise PermissionError(f"Stripped proof denied {event}: {target}")

    def hook(event, args):
        if event == "import":
            if _closed_module(args[0]):
                deny(event, args[0])
            value = args[1]
        elif event in {"open", "ctypes.dlopen", "os.add_dll_directory"}:
            value = args[0]
        else:
            return
        if isinstance(value, (str, bytes)):
            path = Path(os.fsdecode(value))
            if _closed_path(path):
                deny(event, value)
            if event == "os.add_dll_directory":
                try:
                    canonical = path.resolve(strict=True)
                except OSError:
                    deny(event, value, closed_identity=False)
                if (not path.is_absolute() or not _native_allowed(canonical, roots)
                        or _external_site(path, roots) or _external_site(canonical, roots)):
                    deny(event, value, closed_identity=False)

    def receipt():
        return {"status": "fail" if closed else "inconclusive" if count else "pass",
                "denied_attempt_count": count, "closed_attempt_count": closed,
                "denied_attempts": list(attempts), "method": "CPython audit events only; no native/OS-open tracing"}

    sys.addaudithook(hook)
    return receipt
