"""Run native CPU contracts without mixing checkout and installed vLLM."""

from importlib.metadata import PackageNotFoundError, distribution
from importlib.util import find_spec
import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import unittest

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
ROPE_TEST = TESTS / "yarn_rope_contract_test.py"


class CheckoutLoader(unittest.TestLoader):
    def _match_path(self, path, full_path, pattern):
        # Exclude the exact file before unittest imports it.
        return Path(full_path) != ROPE_TEST and super()._match_path(path, full_path, pattern)


def check_runtime() -> Path:
    manifest = json.loads((ROOT / "patches/vllm/manifest.json").read_text(encoding="utf-8"))
    platform = manifest["platform"]
    version = ".".join(map(str, sys.version_info[:2]))
    if (sysconfig.get_platform(), sys.implementation.name, version) != ("win-arm64", "cpython", platform["python"]):
        raise SystemExit(f"Native checks require Windows ARM64 CPython {platform['python']}; got {sys.executable}")

    installations = {}
    missing = []
    for name in ("numpy", "packaging", "torch", "vllm"):
        try:
            installations[name] = distribution(name)
        except PackageNotFoundError:
            missing.append(name)
        else:
            if find_spec(name) is None:
                missing.append(name)
    if missing:
        raise SystemExit(f"Missing runtime dependencies in {sys.executable}: {', '.join(missing)}. "
                         "Pass -RuntimePython with an existing vLLM runtime environment.")
    if installations["torch"].version != platform["torch"]:
        raise SystemExit(f"Native checks require torch=={platform['torch']} in {sys.executable}; "
                         f"found {installations['torch'].version}")

    # The existing --source option accepts a root containing vllm/. Point it
    # at the installed wheel, never at a checkout or an editable import hook.
    vllm_init = Path(installations["vllm"].locate_file("vllm/__init__.py")).resolve()
    if not vllm_init.is_file():
        raise SystemExit(f"Use an installed native vLLM wheel in {sys.executable}; missing {vllm_init}")
    return vllm_init.parent.parent


def main() -> int:
    runtime_site = check_runtime()
    rope = subprocess.run([sys.executable, "-I", "-B", str(ROPE_TEST), "--source", str(runtime_site)], cwd=ROOT)

    os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    os.chdir(ROOT)
    suite = CheckoutLoader().discover(str(TESTS), pattern="*_test.py")
    result = unittest.TextTestRunner().run(suite)
    if rope.returncode:
        return rope.returncode
    if not result.wasSuccessful():
        return 1
    return 0 if result.testsRun or result.skipped else 5  # Match unittest's no-tests-collected status.


if __name__ == "__main__":
    sys.exit(main())
