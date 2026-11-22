"""Exercise the actual stripped-artifact rejection paths with harmless, disposable identities."""
import importlib.util
import json
from pathlib import Path
import sys


def rejected(probe):
    from stripped_inventory import InventoryError

    try:
        probe()
    except InventoryError as exc:
        if exc.code != 'stripped_closed_artifact':
            raise
        return {'code': exc.code, 'message': str(exc)}
    raise RuntimeError('Contamination control was accepted')


def main(tree, wheel):
    source = tree / 'benchmarks/evaluation'
    sys.path.insert(0, str(source))
    from stripped_inventory import preflight, prepare_worker, snapshot

    cubin = source / 'marlin_csf.sm_121a.cubin'
    with cubin.open('xb') as marker:
        marker.write(b'not executable; inventory control')
    try:
        disk = rejected(lambda: preflight(tree, wheel))
    finally:
        cubin.unlink()
    prepare_worker(tree)

    name = 'mbx_depth'
    if name in sys.modules:
        raise RuntimeError('Control identity already present')
    wrapper = Path.cwd() / (name + '.py')
    with wrapper.open('x', encoding='utf-8') as marker:
        marker.write('# temporary inert module for inventory control\n')
    try:
        spec = importlib.util.spec_from_file_location(name, wrapper)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        memory = rejected(snapshot)
    finally:
        sys.modules.pop(name, None)
        wrapper.unlink()
    print(json.dumps({'absent_tree_rejection': disk, 'loaded_module_rejection': memory}, indent=2))


if __name__ == '__main__':
    main(*(Path(value).resolve() for value in sys.argv[1:]))
