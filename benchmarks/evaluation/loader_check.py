"""Ticket 06: compare exact checkpoint bytes, never count a Linux control as a Windows pass."""
from contextlib import redirect_stdout
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import sys
import sysconfig

from loader_candidate import COMMIT, WHEEL_SHA256, candidate_read
from loader_oracle import oracle_rows

PIN = {'release': '0.7.5', 'commit': COMMIT, 'wheel_sha256': WHEEL_SHA256}
HELPERS = Path(__file__).resolve().parents[2] / 'src/recipes/qwen3_8/helpers'
CLOSED = ('mbx_loader', 'libmbx_loader', 'mbx_csf', 'mbx_depth', 'mbx_marlin_csf', 'mbx_proxy')


def images():
    if sys.platform == 'win32':
        import psutil
        paths = [m.path for m in psutil.Process().memory_maps(grouped=False)]
    else:
        paths = [line.split(maxsplit=5)[-1] for line in Path('/proc/self/maps').read_text().splitlines()]
    return {Path(p) for p in paths if p.startswith('/') or Path(p).is_absolute()}


def audit(paths):
    loaded = sorted({p.name.lower() for p in paths if p.suffix.lower() in {'.dll', '.pyd'} or '.so' in p.name})
    foreign = sorted({p.name for p in paths if sys.platform == 'win32' and 'site-packages' in p.as_posix().lower().split('/')
                      and not p.resolve().is_relative_to(Path(sys.prefix).resolve())})
    return {'native_images': loaded, 'foreign_site_images': foreign,
            'closed_images': [n for n in loaded if n.startswith(CLOSED)],
            'closed_python_modules': sorted(n for n in sys.modules if n.rsplit('.', 1)[-1].lower().startswith(CLOSED))}


def compare(details, model, wheel, host_values):
    native = sysconfig.get_platform() == 'win-arm64'
    if not native and not (sys.platform == 'linux' and platform.machine() == 'aarch64'):
        raise ValueError('Requires native Windows ARM64 or a clearly labelled Linux ARM64 control')
    if host_values and native:
        raise ValueError('Explicit host values are only a Linux diagnostic, never the Windows gate')
    details.update(host=sysconfig.get_platform(), python=platform.python_version(),
                   scope='native_windows' if native else ('linux_host_values_only' if host_values else 'linux_cuda_control'))
    if os.environ.get('MBX_LOADER_PREPARE', '0') != '0':
        raise ValueError('Exact read-through requires MBX_LOADER_PREPARE=0')
    before = images()
    try:
        rows = oracle_rows(model, HELPERS)
        details['port_rows'] = rows
        selectors = [{'name': r['name'], 'shard': r['shard']} for r in rows]
        candidate = candidate_read(model, wheel, selectors, host_values=host_values)
        details['public_reader'] = candidate
    finally:
        details['module_audit'] = audit(before | images())
    inventory = details['module_audit']
    if inventory['closed_images'] or inventory['closed_python_modules']:
        return 'fail', 'loader_closed_artifact', 'A closed loader or Cython module appeared in the process inventory.'
    if inventory['foreign_site_images']:
        return 'inconclusive', 'loader_unisolated_process', 'A native image mapped from another Python environment.'
    if candidate['status'] != 'completed':
        err = candidate['error']
        if native and candidate['stage'] == 'native_build' and any(
                token in err['message'] for token in ('O_DIRECT', 'pread', 'O_CLOEXEC', 'fcntl')):
            return 'fail', 'loader_windows_transport_unavailable', 'The pinned native loader did not build against Windows. No Windows hash-parity claim.'
        return 'inconclusive', 'loader_execution_incomplete', f"Public {candidate['stage']} failed: {err['type']}. See detail receipt."
    fields = ('name', 'dtype', 'shape', 'nbytes', 'sha256')
    expected = {r['name']: {k: r[k] for k in fields} for r in rows}
    actual = {r['name']: {k: r[k] for k in fields} for r in candidate['rows']}
    if not expected or len(actual) != len(candidate['rows']) or expected != actual:
        return 'fail', 'loader_tensor_mismatch', 'Public output set, dtype, shape, length or SHA-256 differs from the port.'
    details['matched_tensors'] = len(expected)
    if not native:
        return 'inconclusive', 'loader_linux_control_only', 'All control tensors matched; Linux cannot satisfy native Windows acceptance.'
    return 'pass', None, None


def run_loader(result, model, wheel, output, *, host_values=False):
    if any(PIN.get(k) != v for k, v in (result['candidate_version'] or {}).items()):
        result.update(status='fail', failure_reason={'code': 'candidate_pin_mismatch', 'message': 'Requested loader pin differs from FlashInfer 0.7.5.'})
        return
    result['candidate_version'] = PIN
    details = {'check': 'loader', 'candidate_version': PIN, 'matched_tensors': 0,
               'checkpoint_revision': 'b9ce18a6887e18c089fdea8509a33e63429a3300',
               'port_mode': '0 / exact read-through; no activation tag or MBXC preparation',
               'public_mode': 'DirectWeightSession / bounce / no shared read group or weight transform',
               'destination': 'explicit CPU values (diagnostic only)' if host_values else 'CUDA weights'}
    try:
        with output.open('xb') as stream:
            try:
                with redirect_stdout(sys.stderr):
                    status, code, message = compare(details, model, wheel, host_values)
            except Exception as exc:
                status, code, message = 'inconclusive', 'loader_execution_incomplete', f'{type(exc).__name__}: {exc}'
            reason = {'code': code, 'message': message} if code else None
            result.update(status=status, failure_reason=reason)
            details.update(status=status, failure_reason=reason)
            payload = (json.dumps(details, indent=2, sort_keys=True) + '\n').encode()
            stream.write(payload)
        result['evidence'] = [{'name': output.name, 'sha256': sha256(payload).hexdigest()}]
    except OSError as exc:
        result.update(status='fail', failure_reason={'code': 'loader_evidence_unwritable', 'message': str(exc)})
