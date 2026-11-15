"""CPU contract for the fixed-K depth fallback and live off switch."""

import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCES = tuple(path for path in (
    ROOT / "src/recipes/qwen3_8/helpers/mbx_depth.py",
    ROOT / "src/recipes/qwen3_8_flash_next/helpers/mbx_depth.py",
) if path.exists())


def load(source):
    tree = ast.parse(source.read_text(encoding="utf-8"))
    nodes = {node.name: node for node in tree.body
             if isinstance(node, ast.FunctionDef) and node.name in ("_apply", "init")}
    assert set(nodes) == {"_apply", "init"}, source

    state = SimpleNamespace()
    calls = []
    infos = []

    class FakeTorch:
        @staticmethod
        def full(*args, **kwargs):
            calls.append("torch")
            raise AssertionError("torch allocation must not run when depth is off")

        @staticmethod
        def zeros(*args, **kwargs):
            calls.append("torch")
            raise AssertionError("torch allocation must not run when depth is off")

    def _tp():
        calls.append("tp")
        return None

    def validate(config, *, world_size):
        calls.append("validate")
        assert str(config.get("mode", "off")).lower() == "dynamic"

    def apply_dynamic(config):
        calls.append("dynamic")
        state.mode = "dynamic"
        state.active = True
        return "dynamic"

    def _lib():
        calls.append("lib")
        return SimpleNamespace(mbx_d_ring=lambda: 0, mbx_d_start=lambda: 0)

    def _cfg(sync):
        namespace["_apply"]({"mode": "off"})

    namespace = {
        "D": state,
        "os": __import__("os"),
        "LIB": __file__,
        "torch": FakeTorch,
        "_tp": _tp,
        "validate_recipe_domain": validate,
        "_apply_dynamic_original_region": apply_dynamic,
        "_lib": _lib,
        "_cfg": _cfg,
        "_opt_seed_prior": lambda: calls.append("seed"),
        "log": SimpleNamespace(info=lambda message, *args: infos.append(message % args),
                               warning=lambda *args: None),
    }
    module = ast.Module(body=[nodes["_apply"], nodes["init"]], type_ignores=[])
    exec(compile(module, str(source), "exec"), namespace)

    def reset():
        state.__dict__.clear()
        calls.clear()
        infos.clear()

    return namespace["_apply"], namespace["init"], state, calls, infos, reset


class DepthModeTest(unittest.TestCase):
    def test_off_apply_disables_depth_without_native_init(self):
        for source in SOURCES:
            with self.subTest(source=source.name):
                apply, _, state, calls, infos, reset = load(source)
                reset()
                state.K = 7
                state.mode = "dynamic"
                state.active = True
                state.on = True
                apply({"mode": "OFF"})
                self.assertEqual(state.mode, "off")
                self.assertFalse(state.active)
                self.assertFalse(state.on)
                self.assertNotIn("lib", calls)
                self.assertNotIn("validate", calls)
                self.assertEqual(len(infos), 1)
                self.assertIn("fixed K=7", infos[0])

    def test_init_off_returns_before_native_load_and_allocations(self):
        for source in SOURCES:
            with self.subTest(source=source.name):
                _, init, state, calls, infos, reset = load(source)
                reset()
                init(SimpleNamespace(num_speculative_steps=3, device="cpu", max_num_reqs=8))
                self.assertEqual(state.K, 3)
                self.assertEqual(state.mode, "off")
                self.assertFalse(state.on)
                self.assertFalse(hasattr(state, "ring"))
                self.assertNotIn("lib", calls)
                self.assertNotIn("torch", calls)
                self.assertNotIn("tp", calls)
                self.assertEqual(len(infos), 1)

    def test_dynamic_apply_still_reaches_policy(self):
        for source in SOURCES:
            with self.subTest(source=source.name):
                apply, _, state, calls, _, reset = load(source)
                reset()
                self.assertEqual(apply({"mode": "dynamic"}), "dynamic")
                self.assertEqual(calls, ["tp", "validate", "dynamic"])
                self.assertEqual(state.mode, "dynamic")
                self.assertTrue(state.active)


if __name__ == "__main__":
    unittest.main()
