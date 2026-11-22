"""The ticket 04 format gate. No vLLM package or serving code is imported."""
from contextlib import redirect_stdout
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
import sys

from csf_candidate import COMMIT, SOURCE_SHA256, load_candidate
from csf_inputs import projections


ORACLE = Path(__file__).resolve().parents[2] / 'src/recipes/qwen3_8/helpers/csf_codec.py'
ORACLE_SHA256 = '926ae2b070a377e8b85254f8dba22eed5dd6ff0374665f07383e8ed01a2bf31e'
INDEX_SHA256 = '5fa166bbb1cf25adda455117563efa72a2072272001f459eedece131ffc913e1'
MODEL_REVISION = 'b9ce18a6887e18c089fdea8509a33e63429a3300'
PIN = {'release': '0.7.5', 'commit': COMMIT, 'source_sha256': SOURCE_SHA256}


class ComparisonFailed(Exception):
    pass


def mapped_libraries():
    if sys.platform == 'win32':
        import psutil
        paths = sorted({entry.path for entry in psutil.Process().memory_maps(grouped=False)
                        if Path(entry.path).suffix.lower() in {'.dll', '.pyd', '.exe', '.cubin'}})
    else:
        lines = Path('/proc/self/maps').read_text().splitlines()
        paths = sorted({line.split(maxsplit=5)[5] for line in lines if len(line.split(maxsplit=5)) == 6
                        and line.split(maxsplit=5)[5].startswith('/')})
    forbidden = [p for p in paths if 'marlin_csf' in p.lower() or 'mbx_original_csf' in p.lower()]
    if forbidden:
        raise ComparisonFailed(f'Closed CSF mapping: {forbidden}')
    return paths


def compare(model, details):
    with (model / 'model.safetensors.index.json').open('rb') as stream:
        if file_digest(stream, 'sha256').hexdigest() != INDEX_SHA256:
            raise ValueError('Checkpoint index differs from the pinned evaluation input')
    source = ORACLE.read_bytes()
    if sha256(source).hexdigest() != ORACLE_SHA256:
        raise ValueError('Port oracle differs from its pinned source')
    oracle_module = {}
    exec(compile(source, str(ORACLE), 'exec'), oracle_module)
    oracle = oracle_module['decode_csf_byte_window']
    mapped_libraries()
    decode = load_candidate()
    import torch
    details.update(platform=platform.platform(), torch=str(torch.__version__), cuda=torch.version.cuda,
                   cutlass=version('nvidia-cutlass-dsl'), gpu=torch.cuda.get_device_name(),
                   capability=list(torch.cuda.get_device_capability()))
    for attempt in range(2):
        records = []
        for item in projections(model):
            fixed, exceptions = item.pop('fixed'), item.pop('exceptions')
            rows, columns = item['rows'], item['columns']
            if rows % 128 or item['codec'] != 0 or item['layout'] != 0:
                raise ValueError(f"Out-of-domain input: {item['name']}")
            reference = oracle(fixed, exceptions, rows, columns, codec=item['codec'], layout=item['layout'])
            details['last_candidate_call'] = {'symbol': 'decode_nvfp4_csf_pair adapter', 'projection': item['name'],
                                              'attempt': attempt + 1}
            actual = decode(fixed, exceptions, rows, columns)
            details['decode_returns'] += 1
            match = len(reference) == rows * columns and reference == actual
            item.update(fixed_bytes=len(fixed), exception_bytes=len(exceptions), scale_bytes=len(actual),
                        fixed_sha256=sha256(fixed).hexdigest(), exceptions_sha256=sha256(exceptions).hexdigest(),
                        oracle_sha256=sha256(reference).hexdigest(), candidate_sha256=sha256(actual).hexdigest(),
                        scale_prefix_hex=actual[:16].hex(), byte_identical=match)
            records.append(item)
            if not match:
                details['mismatch'] = item
                raise ComparisonFailed(f"Public output differs from port oracle: {item['name']}")
        if (len(records) != 10 or len({p['name'] for p in records}) != 10
                or {p['layer'] for p in records} != {0, 1, 2, 47}):
            raise ValueError('Expected ten distinct projections spanning layers 0, 1, 2 and 47')
        mapped = mapped_libraries()
        if attempt == 0:
            details['projections'] = records
        elif records != details['projections']:
            raise ComparisonFailed('Projection inputs or outputs changed between passes')
        details['completed_passes'] += 1
    details['mapped_library_basenames'] = sorted({Path(p).name for p in mapped
                                                  if '.so' in Path(p).name or Path(p).suffix.lower() in {'.pyd', '.dll'}})


def run_csf(result, model, output):
    supplied = result['candidate_version'] or {}
    if any(PIN.get(k) != v for k, v in supplied.items()):
        result.update(status='fail', failure_reason={'code': 'candidate_pin_mismatch',
                      'message': 'Requested CSF pin does not match the measured FlashInfer source.'})
        return
    result['candidate_version'] = PIN
    details = dict(check='csf', candidate_version=PIN, checkpoint_revision=MODEL_REVISION,
                   checkpoint_index_sha256=INDEX_SHA256, oracle_sha256=ORACLE_SHA256, completed_passes=0, decode_returns=0)
    try:
        # Never overwrite a previous receipt (including on a failed run).
        with output.open('xb') as stream:
            try:
                with redirect_stdout(sys.stderr):
                    compare(model, details)
            except ComparisonFailed as exc:
                result.update(status='fail', failure_reason={'code': 'csf_comparison_failed', 'message': str(exc)})
            except Exception as exc:
                result.update(status='inconclusive', failure_reason={'code': 'csf_execution_incomplete',
                              'message': f'{type(exc).__name__}: {exc}'})
            else:
                result.update(status='pass', failure_reason=None)
            details.update(status=result['status'], failure_reason=result['failure_reason'])
            payload = (json.dumps(details, indent=2, sort_keys=True) + '\n').encode()
            stream.write(payload)
        result['evidence'] = [{'name': output.name, 'sha256': sha256(payload).hexdigest()}]
    except OSError as exc:
        result.update(status='fail', failure_reason={'code': 'csf_evidence_unwritable', 'message': str(exc)})
