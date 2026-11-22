# Benchmarks

Reproduce the performance tables in the [main README](../README.md). Run commands from the repository root against an already running server; replace `MODEL_ID` with its served model ID from `/v1/models`.

| Directory | Contents |
|---|---|
| [evaluation/](evaluation/) | Open-source replacement evaluation harness |
| [throughput/](throughput/) | Workload runner and fixed prompts |
| [reference/](reference/README.md) | NVIDIA reference benchmarks and upstream tools |
| [tests/](tests/) | Offline runner tests |
| `results/` | Local outputs, excluded from Git |

## Workload throughput

Install the client dependency and run:

```powershell
python -m pip install -r benchmarks/requirements.txt
python benchmarks/throughput/run.py --base-url http://127.0.0.1:8000 --model MODEL_ID --output benchmarks/results/throughput --execute
```

Or use uv:

```powershell
uv run --no-project --with-requirements benchmarks/requirements.txt python benchmarks/throughput/run.py --base-url http://127.0.0.1:8000 --model MODEL_ID --output benchmarks/results/throughput --execute
```

Omit `--execute` to inspect the plan without sending requests. Use a fresh output directory for each run.

The fixed workloads are Mixed, Code, JSON schema and Prose. Mixed cycles eight prompts. Each workload runs at concurrency 1 and 16 for two 20-second windows after one 32-token warmup request, with a 512-token output cap.

Sampling uses temperature 1, top-p 0.95, thinking off and natural EOS. Other sampling parameters follow the model's generation config. Start the server with `--enable-prefix-caching` to match the reported workload measurements.

Throughput is the number of output token IDs received inside each window divided by 20 seconds, averaged across both runs. Warmup and tokens received after the window are excluded; concurrency 16 reports aggregate throughput. The runner requires SSE token IDs and matching completion usage.

JSON uses schema-constrained generation. Only EOS-complete JSON responses are checked against the schema; capped responses are marked incomplete. Throughput is not a correctness score. Settings, prompts, streams and per-request results are saved in the output directory.

## Open-source replacement evaluation

Without adapter inputs, the harness uses only the Python standard library.
It never starts a server or sends requests.

```powershell
$Py = (uv python find --no-python-downloads 3.13).Trim()
& $Py benchmarks/evaluation/run.py
```

To save a report, put your pins in `benchmarks/results/candidate-pins.json` and use
[PowerShell 7.4 or later](https://learn.microsoft.com/powershell/module/microsoft.powershell.core/about/about_redirection#redirecting-output-from-native-commands),
which preserves the native stdout bytes when redirecting to a file.

```powershell
New-Item -ItemType Directory -Force benchmarks/results | Out-Null
& $Py benchmarks/evaluation/run.py --check csf --check ple --pins benchmarks/results/candidate-pins.json > benchmarks/results/report.json
```

Omit `--check` to select all checks: `csf`, `ple`, `loader`, `windows-build`,
`stripped-artifacts`, `baseline`, and `basalt`. Repeat `--check` to select a subset.
Reports list each selected check once, in the order above.

The optional `--pins` file is a UTF-8 JSON object keyed by check name, with or without
a UTF-8 BOM. Each entry is a nonempty object of nonblank string keys and values,
such as `{"csf": {"release": "0.7.5"}}`.
Use separate fields for revisions and artifact digests (for example, Basalt's `commit`
and `model_pack_sha256`). Without execution the harness only records the supplied
pins. Executed CSF and PLE checks verify the candidate pin and report its identity.
Unexecuted checks with omitted pins report `null`. Malformed
pin entries fail their selected checks; an unreadable or invalid file fails all
selected checks. These input failures do not indicate candidate incompatibility.

An evaluation writes one UTF-8 JSON report to stdout. Version 1 has `schema_version`,
overall `status`, and a `checks` array. Each entry has a `check` name, `status`
(`pass`, `fail`, `inconclusive`, or `not_run`), `evidence` (an array of records with
`name` and lowercase hex `sha256`), `candidate_version`, and `failure_reason`.
`failure_reason` is `null` on pass; otherwise its `code` is machine-readable and its
`message` explains the result.

| Exit code | Report status | Meaning |
|---|---|---|
| 0 | `pass` | Every selected check passed. |
| 1 | `fail` | At least one selected check failed, even if others did not run. |
| 3 | `inconclusive` | No check failed, but at least one was inconclusive or did not run. |

Invalid CLI arguments exit 2 with a usage error and no report. To execute the
CSF format check, supply `--check csf --csf-model <local-checkpoint> --csf-evidence <new-json-file>`
in the isolated b12x GPU environment. See the [ticket 04 replay and evidence](../.scratch/open-source-replacement-evaluation/csf/README.md).
For the native Windows ARM64 PLE check, supply `--check ple --ple-model <local-checkpoint> --ple-map <existing-file> --ple-wheel <flashinfer-wheel> --ple-evidence <new-json-file>`. It streams the full 31 GB map read-only. A match against source tensor rows is not a public-reader pass. See [ticket 05 replay and evidence](../.scratch/open-source-replacement-evaluation/ple/README.md). Without the required inputs each adapter stays `not_run`.

For loader read-through, supply `--check loader --loader-model <local-checkpoint> --loader-wheel <flashinfer-wheel> --loader-evidence <new-json-file>`. [Ticket 06](../.scratch/open-source-replacement-evaluation/loader/README.md) distinguishes native CUDA payload reads from Linux diagnostic results; a successful Linux comparison cannot pass the Windows gate.

For native Windows imports, use `--check windows-build --windows-wheel <flashinfer-wheel> --windows-evidence <new-json-file>` from the isolated probe environment. [Ticket 07](../.scratch/open-source-replacement-evaluation/windows-build/README.md) reports which public symbols imported, stock versus diagnostic pytest results, and the limits of that evidence. An import is not a kernel build or a model load.

For the three-adapter stripped proof, use the [ticket 08 replay](../.scratch/open-source-replacement-evaluation/stripped/README.md). It launches `--check stripped-artifacts` from an allowlisted source export and a private Windows ARM64 venv, not from the serving checkout. Inspect both the artifact inventory and the underlying adapter results; clean inventories alone do not establish compatibility.

## NVIDIA reference

The main README also includes figures from NVIDIA's Windows llama.cpp recipe. These use separate benchmarks and clients:

| Benchmark | Workload | Metric |
|---|---|---|
| SPEED-Bench coding | 80 coding conversations | Mean decode tok/s, higher is better |
| AA-AgentPerf-local | Full recorded agent replay | Completion seconds, lower is better |

See [reference setup and measurement definitions](reference/README.md). Quantization and timing boundaries differ from this project's workload runner.
