"""Run the CSF harness under Linux strace; retain raw files outside the checkout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


# A cubin is not an ELF host mapping. Trace successful file opens in the whole
# worker/JIT process tree as well as checking the harness's /proc/self/maps.
CLOSED = re.compile(r'(?:marlin_csf[^/"<> ]*\.cubin|(?:libmbx_marlin_csf|mbx_original_csf_native_host)[^/"<> ]*\.(?:dll|so))', re.I)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('harness', type=Path)
    parser.add_argument('model', type=Path)
    parser.add_argument('out', type=Path, help='A new external output directory.')
    args = parser.parse_args()
    args.out.mkdir(exist_ok=False)
    trace = args.out / 'opens.trace'
    report = args.out / 'report.json'
    with report.open('xb') as stdout, (args.out / 'runtime.log').open('xb') as stderr:
        child = subprocess.run(['strace', '-f', '-qq', '-s', '4096', '-yy', '-e', 'trace=open,openat,openat2',
                                '-o', str(trace), sys.executable, str(args.harness), '--check', 'csf',
                                '--csf-model', str(args.model), '--csf-evidence', str(args.out / 'details.json')],
                               env={**os.environ, 'B12X_COMPILE_DISK_CACHE': '0'}, stdout=stdout, stderr=stderr)
    matches = []
    opens = 0
    with trace.open(errors='replace') as stream:
        for line in stream:
            # With -yy a successful open ends in fd<resolved path>, including
            # resumed syscalls. An unsuccessful lookup is not a loaded file.
            match = re.search(r'= \d+<(.+)>\s*$', line)
            if match:
                opens += 1
                if CLOSED.search(match[1]):
                    matches.append(match[1])
    with trace.open('rb') as stream:
        trace_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
    evidence = dict(successful_opens=opens, forbidden_opens=matches, trace_sha256=trace_hash,
                    harness_exit=child.returncode, report_sha256=hashlib.sha256(report.read_bytes()).hexdigest())
    print(json.dumps(evidence, indent=2))
    (args.out / 'trace-result.json').write_text(json.dumps(evidence, indent=2) + '\n')
    return 1 if not opens or matches else child.returncode


if __name__ == '__main__':
    sys.exit(main())
