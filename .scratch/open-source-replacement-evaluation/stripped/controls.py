"""Exercise the actual stripped-artifact rejection paths with harmless, disposable identities."""
import importlib.util
import json
import os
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
    from stripped_inventory import install_audit_hook, preflight, prepare_worker, snapshot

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
    audit = install_audit_hook()
    try:
        with os.add_dll_directory(str(tree.parent)):
            raise RuntimeError('Foreign search root accepted')
    except PermissionError:
        policy = audit()
    if policy['status'] != 'inconclusive' or policy['closed_attempt_count'] != 0:
        raise RuntimeError('A foreign search root was misreported as a closed artifact')
    try:
        cubin.read_bytes()
    except PermissionError:
        closed = audit()
    else:
        raise RuntimeError('Open for a closed identity was not denied')
    if closed['status'] != 'fail' or closed['closed_attempt_count'] != 1:
        raise RuntimeError('Closed-identity denial was not recorded')
    print(json.dumps({'absent_tree_rejection': disk, 'loaded_module_rejection': memory,
                      'foreign_resolver_denial': policy, 'closed_open_denial': closed}, indent=2))


if __name__ == '__main__':
    main(*(Path(value).resolve() for value in sys.argv[1:]))
