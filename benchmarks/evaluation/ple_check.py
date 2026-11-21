"""Evaluate the existing packed PLE map; never create or convert table data."""
from contextlib import redirect_stdout
from hashlib import file_digest, sha256
import json
from pathlib import Path
import platform
import sys
import sysconfig
from time import perf_counter_ns

from ple_candidate import COMMIT, WHEEL_SHA256, probe_candidate


PIN = {'release': '0.7.5', 'commit': COMMIT, 'wheel_sha256': WHEEL_SHA256}
MODEL_REVISION = 'b9ce18a6887e18c089fdea8509a33e63429a3300'
# Independent full-file read of this specific historical cache entry, not a vendor checksum.
MAP_SHA256 = 'cdd2cd9923278a0b013b223145c9e6d4ccee210f959c9e1728f8eca57138268a'


class GateFailed(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def map_identity(table):
    s = table.stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


def module_snapshot(process):
    return sorted({Path(m.path).name.lower() for m in process.memory_maps()
                   if m.path.lower().endswith(('.dll', '.pyd', '.so'))})


def measure(details, model, table, wheel):
    if sysconfig.get_platform() != 'win-arm64':
        raise ValueError('Ticket 05 requires a native Windows ARM64 Python process')
    import psutil
    from ple_inputs import inspect_inputs

    with wheel.open('rb') as f:
        if file_digest(f, 'sha256').hexdigest() != PIN['wheel_sha256']:
            raise ValueError('FlashInfer wheel digest differs from the pinned artifact')
    process = psutil.Process()
    details.update(platform=platform.platform(), python=sys.version, process_arch=sysconfig.get_platform())
    modules = set(module_snapshot(process))
    try:
        before = map_identity(table)
        if before[2] != 31_207_772_160:
            raise ValueError('Expected the existing 31,207,772,160-byte table map')
        metadata, rows = inspect_inputs(model, table)
        # All 256 plane extents were validated; keep a compact, reproducible receipt.
        extents = metadata['shards']
        details['metadata'] = {k: v for k, v in metadata.items() if k != 'shards'}
        details['metadata'].update(verified_shards=len(extents), boundary_shards=[extents[0], extents[-1]],
                                   extents_sha256=sha256(json.dumps(extents, sort_keys=True,
                                                                    separators=(',', ':')).encode()).hexdigest())
        records = []
        for r in rows:
            same = r['map_weight'] == r['source_weight'] and r['map_scale'] == r['source_scale']
            records.append({**{k: v for k, v in r.items() if not isinstance(v, bytes)},
                            **{k + '_sha256': sha256(v).hexdigest() for k, v in r.items() if isinstance(v, bytes)},
                            'both_planes_identical': same})
        details['oracle_rows'] = records
        start = perf_counter_ns()
        with table.open('rb', buffering=0) as f:
            opened = perf_counter_ns()
            block = memoryview(bytearray(8 << 20))
            hasher = sha256()
            nbytes = 0
            while (length := f.readinto(block)):
                hasher.update(block[:length])
                nbytes += length
            digest = hasher.hexdigest()
        details['full_map'] = {'file': table.name, 'bytes_read': nbytes, 'sha256': digest,
                               'open_ns': opened - start, 'stream_ns': perf_counter_ns() - opened}
        if nbytes != before[2] or map_identity(table) != before:
            raise ValueError('Map changed or short checksum read')
        if digest != MAP_SHA256:
            raise ValueError('Full-map digest differs from the pinned original file; not a candidate failure')
        if len({r['id'] for r in records}) != 13 or not all(r['both_planes_identical'] for r in records):
            raise GateFailed('ple_oracle_mismatch', 'Map samples do not match the 13 checkpoint rows on both planes.')
        candidate = probe_candidate(wheel, table, metadata, rows)
        details['public_reader'] = candidate
        if map_identity(table) != before:
            raise ValueError('Map identity changed during candidate probe')
        if candidate['audit']['closed_table_modules']:
            raise GateFailed('ple_closed_table_loaded', 'The public-reader worker loaded a closed table module.')
        if not candidate['audit']['passed']:
            raise ValueError('The worker module inventory was incomplete or included another Python environment')
        if candidate['format_incompatible']:
            if not candidate['opened_existing_map'] and candidate['native_stage'] == 'load':
                raise GateFailed('ple_backend_unavailable_and_format_incompatible',
                                 'Native backend did not load; no candidate rows. Independently verified: '
                                 'public planar addresses differ from the packed map at checkpoint shard geometry.')
            raise GateFailed('ple_format_incompatible', 'The public per-shard planar reader cannot address the existing packed map.')
        if not candidate.get('public_registration_complete'):
            error = candidate['public_imports'][-1].get('error', {}).get('message', 'registration incomplete')
            raise ValueError(f'Public PLE DiskTable did not register the full map: {error}')
        if not candidate['opened_existing_map'] or candidate['rows_returned'] != 13:
            raise ValueError('The public reader did not open the map and return all 13 rows')
        if not candidate['all_planes_identical']:
            raise GateFailed('ple_public_rows_differ', 'Public PLE output differs from source tensors.')
    finally:
        modules.update(module_snapshot(process))
        found = sorted(n for n in modules if n.startswith(('mbx_ple', 'libmbx_ple', 'libmbx_table', 'mbx_table')))
        details['module_audit'] = {'scope': 'current native process, before and after probe',
                                   'mapped_basenames': sorted(modules), 'closed_table_modules': found}
        details['peak_working_set_bytes'] = process.memory_info().peak_wset
        if found:
            raise GateFailed('ple_closed_table_loaded', f'Closed table module loaded: {found}')


def run_ple(result, model, table, wheel, output):
    if any(PIN.get(k) != v for k, v in (result['candidate_version'] or {}).items()):
        result.update(status='fail', failure_reason={'code': 'candidate_pin_mismatch',
                      'message': 'Requested PLE pin does not match the evaluated FlashInfer wheel.'})
        return
    result['candidate_version'] = PIN
    details = {'check': 'ple', 'candidate_version': PIN, 'checkpoint_revision': MODEL_REVISION}
    try:
        with output.open('xb') as stream:
            try:
                with redirect_stdout(sys.stderr):
                    measure(details, model, table, wheel)
            except GateFailed as exc:
                result.update(status='fail', failure_reason={'code': exc.code, 'message': str(exc)})
            except Exception as exc:
                result.update(status='inconclusive', failure_reason={'code': 'ple_execution_incomplete',
                              'message': f'{type(exc).__name__}: {exc}'})
            else:
                result.update(status='pass', failure_reason=None)
            details.update(status=result['status'], failure_reason=result['failure_reason'])
            payload = (json.dumps(details, indent=2, sort_keys=True) + '\n').encode()
            stream.write(payload)
        result['evidence'] = [{'name': output.name, 'sha256': sha256(payload).hexdigest()}]
    except OSError as exc:
        result.update(status='fail', failure_reason={'code': 'ple_evidence_unwritable', 'message': str(exc)})
