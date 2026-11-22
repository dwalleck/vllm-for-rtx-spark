"""Ticket 10 quality reference: run only while the caller holds the GPU lock."""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, suppress
import csv
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess as sp
import sys
import sysconfig
import time
import zipfile
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
HOST, MODEL_ID, CONTEXT = "127.0.0.1", "Qwen/Qwen3.8-Flash-Next", 409600
MODEL = Path("C:/models/Qwen3.8-Flash-Next-FP4-Local")
REV = "b9ce18a6887e18c089fdea8509a33e63429a3300"
PORT_COMMIT = "39953840fc8d4ff751996cf4a99882089e600d70"
PORT_TREE = "a787318951afd48b84b43cd35c8d608d8ddfc2ab"
UPSTREAM_COMMIT = "5df63a7203cdb9328d824a27b682e77c7b9928be"
WHEEL = "vllm-0.32.0+rtx_spark.0.1.3-cp313-cp313-win_arm64.whl"
WHEEL_SHA = "58e51e75bbe45792a6590eb0c3eba80d087fa14345e43409f9a0683378ada7de"
PROFILE_SHA = "42089047992c063c4156afa57f92eb211c3f8a4bc275be433b49705db82f2af5"
MAP = "map-9745478ddb83"
MAP_BYTES = 31_207_772_160
FLOOR = 2 << 30
# 03 retry memory.csv: preload headroom minus minimum sampled during startup
# (15:26:13.040Z), not the larger headroom sampled after readiness.
BASELINE_CHARGE = 120_423_092_224 - 4_858_847_232
SAMPLE_INTERVAL = 1.0  # as in ticket 03; discrete observations only

# Reuse the Windows job, locked-reader and telemetry implementation of ticket 09.
_spec = importlib.util.spec_from_file_location("basalt_smoke", HERE.parent / "basalt-serve/smoke.py")
win = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(win)

# The native developer session from 03-env-session.ps1, plus read-only host checks.
DEV_ENV = r"""
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or [Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture -ne 'Arm64') {
    throw 'Run with native ARM64 PowerShell on Windows.'
}
$vs = 'C:/Program Files/Microsoft Visual Studio/2022/Community'
Import-Module "$vs/Common7/Tools/Microsoft.VisualStudio.DevShell.dll" -ErrorAction Stop
Enter-VsDevShell -VsInstallPath $vs -SkipAutomaticLocation -DevCmdArguments '-arch=arm64 -host_arch=arm64 -vcvars_ver=14.44 -winsdk=10.0.22621.0' -ErrorAction Stop
if ($env:VSCMD_ARG_HOST_ARCH -ne 'arm64' -or $env:VSCMD_ARG_TGT_ARCH -ne 'arm64' -or $env:VCToolsVersion -ne '14.44.35207' -or $env:WindowsSDKVersion.TrimEnd('\') -ne '10.0.22621.0') {
    throw 'Visual Studio dev shell selected the wrong host, target, tools or SDK.'
}
$cl = (Get-Command cl.exe -CommandType Application | Select-Object -First 1).Source
$os = Get-CimInstance Win32_ComputerSystem
[Console]::OutputEncoding = [Text.Encoding]::UTF8
'{0}{1}' -f 'TICKET10_ENV:', (@{
    vars = [Environment]::GetEnvironmentVariables();
    cl = $cl; cl_version = (Get-Item -LiteralPath $cl).VersionInfo.FileVersion;
    pagefile_automatic = $os.AutomaticManagedPagefile;
    pagefile_policy = @(Get-CimInstance Win32_PageFileSetting | Select-Object Name, InitialSize, MaximumSize);
    pagefile_usage = @(Get-CimInstance Win32_PageFileUsage | Select-Object Name, AllocatedBaseSize)
} | ConvertTo-Json -Compress -Depth 6)
"""


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def text_cmd(argv, **kwargs):
    return sp.check_output(argv, timeout=30, encoding="utf-8", **kwargs).strip()


def git(path, *args):
    return text_cmd(["git", "--no-optional-locks", "-C", str(path), *args])


def verify_environment(home, out, report):
    powershell = shutil.which("pwsh.exe")
    win.require(powershell, "Native pwsh.exe is required")
    encoded = base64.b64encode(DEV_ENV.encode("utf-16-le")).decode("ascii")
    response = text_cmd([powershell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded])
    data = json.loads(response.rsplit("TICKET10_ENV:", 1)[1])
    # Carry the full compiler environment into the child but only publish the explicit facts below.
    env = {name.upper(): value for name, value in data["vars"].items()}
    report["host"] = {k: data[k] for k in ("pagefile_automatic", "pagefile_policy", "pagefile_usage")}
    win.require(data["pagefile_automatic"] is False and data["pagefile_policy"] == [
        {"Name": r"C:\pagefile.sys", "InitialSize": 98304, "MaximumSize": 131072}
    ], f"Pagefile policy differs from ticket 03: {report['host']}")
    serve = home / "sb03/serve"
    cuda = home / "sb01/cuda-13.4.3"
    torch = serve / "Lib/site-packages/torch/lib"
    ple = Path(env["LOCALAPPDATA"]) / "vllm-rtx-spark/ple-nvme"
    prefixes = (serve / "Scripts", torch, cuda / "bin", cuda / "bin/arm64")
    cache = home / "sb03/cache"
    cache_paths = dict(VLLM_RTX_SPARK_CACHE=cache / "rtx-spark", VLLM_CACHE_ROOT=cache / "vllm",
                       TRITON_CACHE_DIR=cache / "triton", FLASHINFER_WORKSPACE_BASE=cache / "flashinfer",
                       TORCHINDUCTOR_CACHE_DIR=cache / "torchinductor")
    for path in (*prefixes, *cache_paths.values()):
        win.require(path.is_dir(), f"Missing pinned compiler/runtime/cache directory: {path}")
    for path in (torch / "cudart64_13.dll", cuda / "bin/nvcc.exe", cuda / "include/cuda.h",
                 cuda / "lib/arm64/cuda.lib", Path(data["cl"])):
        win.require(path.is_file(), f"Missing pinned compiler/runtime file: {path}")
    win.require((ple / MAP).stat().st_size == MAP_BYTES, "Pinned ticket 03 PLE cache has the wrong size")
    report["compiler"] = {"cl": data["cl"], "cl_version": data["cl_version"],
                          "msvc": env["VCTOOLSVERSION"], "sdk": env["WINDOWSSDKVERSION"],
                          "host": env["VSCMD_ARG_HOST_ARCH"], "target": env["VSCMD_ARG_TGT_ARCH"],
                          "nvcc": text_cmd([str(cuda / "bin/nvcc.exe"), "--version"], env=env)}
    win.require("19.44.35230" in data["cl_version"] and "V13.4.92" in report["compiler"]["nvcc"],
                "Compiler binaries differ from ticket 03")
    for var in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "CONDA_PREFIX", "CC", "CXX"):
        env.pop(var, None)
    settings = dict(PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1",
                    CUDA_HOME=str(cuda), CUDA_PATH=str(cuda), VLLM_CUDART_SO_PATH=str(torch / "cudart64_13.dll"),
                    VIRTUAL_ENV=str(serve), CUDA_VISIBLE_DEVICES="0", HF_HUB_OFFLINE="1",
                    MBX_PLE_NVME_DIR=str(ple), MBX_DEPTH_STATS=str(out / "depth-stats.json"),
                    MBX_DEPTH_STEPTIME=str(out / "depth-steptime.json"),
                    **{name: str(path) for name, path in cache_paths.items()})
    env.update(settings, PATH=os.pathsep.join([*(str(p) for p in prefixes), env["PATH"]]))
    report["environment"] = {**settings, "path_prefix": [str(p) for p in prefixes],
                             "ple_map": MAP, "ple_map_bytes": MAP_BYTES}
    return env


def verify_wheel(locks, home, report, env):
    wheel = home / "sb01/dist-pinned" / WHEEL
    serve = home / "sb03/serve"
    site = serve / "Lib/site-packages"
    image = serve / "Scripts/vllm.exe"
    f = locks.enter_context(win.locked_reader(wheel))
    digest = hashlib.file_digest(f, "sha256").hexdigest()
    report["wheel"] = {"path": str(wheel), "sha256": digest, "bytes": os.fstat(f.fileno()).st_size,
                       "upstream_commit": UPSTREAM_COMMIT}
    win.require(digest == WHEEL_SHA and report["wheel"]["bytes"] == 80_044_960, "Clean-wheel pin mismatch")
    # Verify the isolated, installed payload against the ORIGINAL wheel RECORD, not a local rewrite.
    with zipfile.ZipFile(f) as archive:
        record, = (n for n in archive.namelist() if n.endswith(".dist-info/RECORD") and n.count("/") == 1)
        rows = tuple(csv.reader(io.StringIO(archive.read(record).decode("utf-8"))))
    count = 0
    for name, digest, size in rows:
        if name == record:
            continue  # uv rewrites the installed RECORD to account for the launcher.
        path = site / name
        algorithm, expected = digest.split("=", 1)
        with path.open("rb") as f:
            actual = base64.urlsafe_b64encode(hashlib.file_digest(f, algorithm).digest()).decode().rstrip("=")
            win.require(actual == expected and os.fstat(f.fileno()).st_size == int(size), f"Wheel payload changed: {name}")
        count += 1
    win.require(count == 8019, f"Unexpected verified wheel payload count: {count}")
    direct = json.loads((site / record).with_name("direct_url.json").read_text(encoding="utf-8"))
    win.require(unquote(direct["url"]) == f"{unquote(wheel.as_uri())}#sha256={WHEEL_SHA}",
                "Installed wheel provenance changed")
    server_python = serve / "Scripts/python.exe"
    identity = text_cmd([str(server_python), "-IB", "-c", "import sys, sysconfig, platform; "
                         "print(platform.python_version(), sysconfig.get_platform(), sys.prefix)"], env=env)
    version, arch, prefix = identity.split(maxsplit=2)
    win.require((version, arch, Path(prefix)) == ("3.13.18", "win-arm64", serve)
                and win.arm64_pe(image), f"Wrong isolated server runtime: {identity}")
    report["wheel"].update(verified_installed_files=count, provenance=direct["url"],
                           launcher_sha256=sha(image), runtime=identity)
    return image


def verify_model(locks, home, report):
    pinned = home / ".cache/huggingface/hub/models--nvidia--Qwen3.8-Flash-Next-FP4-Local/snapshots" / REV
    snapshot = MODEL.resolve(strict=True)
    win.require(snapshot == pinned, f"Model junction resolved to {snapshot}, not {pinned}")
    index = "model.safetensors.index.json"
    metadata = {}
    for name, expected in {
        "config.json": "b50dbc52a0c83b0cd2a44a372c1fb6b5e0e6827d22f2611c97d4d030f92f6b28",
        index: "5fa166bbb1cf25adda455117563efa72a2072272001f459eedece131ffc913e1",
    }.items():
        f = locks.enter_context(win.locked_reader(snapshot / name))
        metadata[name] = hashlib.file_digest(f, "sha256").hexdigest()
        win.require(metadata[name] == expected, f"Pinned model metadata changed: {name}")
        if name == index:
            f.seek(0)
            shards = sorted(set(json.load(f)["weight_map"].values()))
    win.require(shards == [f"tensors/model-{n:05d}-of-00021.safetensors" for n in range(1, 22)],
                "Unexpected pinned model shards")
    shard_bytes = {name: os.fstat(locks.enter_context(win.locked_reader(snapshot / name)).fileno()).st_size
                   for name in shards}
    win.require(sum(shard_bytes.values()) == 102_192_011_716, "Unexpected pinned model shard total")
    for name in ("tokenizer.json", "tokenizer_config.json", "vocab.json", "merges.txt", "chat_template.jinja",
                 "generation_config.json", "preprocessor_config.json", "video_preprocessor_config.json"):
        locks.enter_context(win.locked_reader(snapshot / name))
    report["model"] = {"path": str(MODEL), "snapshot": str(snapshot), "revision": REV, "served_id": MODEL_ID,
                       "metadata_sha256": metadata, "shards_bytes": shard_bytes, "shards_content_hashed": False}


class TcpRow(ct.Structure):
    _fields_ = [(field, wt.DWORD) for field in ("state", "addr", "port", "remote_addr", "remote_port", "pid")]


def listener(port, job, expected=None):
    """Read all IPv4 listeners on the target port, then require one owned loopback listener."""
    size = wt.ULONG(4096)
    query = ct.WinDLL("iphlpapi.dll").GetExtendedTcpTable
    query.argtypes = [wt.LPVOID, ct.POINTER(wt.ULONG), wt.BOOL, wt.ULONG, ct.c_int, wt.ULONG]
    query.restype = wt.DWORD
    while True:
        buf = ct.create_string_buffer(size.value)
        status = query(buf, ct.byref(size), False, socket.AF_INET, 3, 0)  # TCP_TABLE_OWNER_PID_LISTENER
        if status != 122:  # ERROR_INSUFFICIENT_BUFFER; size will contain the new requirement.
            break
    if status:
        raise ct.WinError(status)
    count = wt.DWORD.from_buffer(buf).value
    matches = [(socket.inet_ntoa(row.addr.to_bytes(4, "little")), row.pid)
               for row in (TcpRow * count).from_buffer(buf, ct.sizeof(wt.DWORD))
               if socket.ntohs(row.port & 0xffff) == port]
    if not matches and expected is None:
        return None
    win.require(len(matches) == 1 and matches[0][0] == HOST, f"Unexpected port {port} listeners: {matches}")
    pid = matches[0][1]
    win.require(expected is None or pid == expected, f"Listener PID changed from {expected} to {pid}")
    proc = win.checked(win.api("OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)(0x0400, False, pid))
    try:
        in_job = wt.BOOL()
        win.checked(win.api("IsProcessInJob", wt.BOOL, wt.HANDLE, wt.HANDLE, ct.POINTER(wt.BOOL))(
            proc, job, ct.byref(in_job)))
        win.require(in_job.value, f"Refusing unrelated listener PID {pid} on {HOST}:{port}")
    finally:
        win.close_handle(proc)
    return pid


# Gate before any executable is started: assigning a running launcher would race its child creation.
GATE = "import subprocess, sys; sys.exit(subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL) if sys.stdin.buffer.read(1) == b'1' else 1)"


def spawn(job, argv, log, cwd, env=None, before_release=lambda: None):
    with log.open("xb") as f:
        proc = sp.Popen([sys.executable, "-IB", "-c", GATE, *argv], cwd=cwd, env=env,
                        stdin=sp.PIPE, stdout=f, stderr=sp.STDOUT)
    try:
        win.assign_job(job, proc.pid)
        before_release()
        proc.stdin.write(b"1")
        proc.stdin.close()
    except BaseException:
        with suppress(OSError):
            proc.stdin.close()
        if proc.poll() is None:
            proc.kill()  # Only the still-referenced Popen handle, never a process looked up by PID.
        proc.wait(timeout=5)
        raise
    return proc


def stop(job, proc):
    if win.job_active(job):
        win.checked(win.api("TerminateJobObject", wt.BOOL, wt.HANDLE, wt.UINT)(job, 1))
    deadline = time.monotonic() + 20
    while win.job_active(job):
        win.require(time.monotonic() < deadline, "Owned job did not drain after termination")
        time.sleep(0.1)
    if proc is not None:
        proc.wait(timeout=5)


def startup_facts(out):
    log = (out / "server.log").read_text(encoding="utf-8", errors="replace")
    args = re.search(r"non-default args: (\{.*\})", log)
    depth = re.search(r"mbx depth: dynamic.*?min (\d+).*?max (\d+)", log)
    kv = re.search(r"GPU KV cache size: ([\d,]+) tokens", log)
    win.require(args and depth and kv, "Server did not report effective options, MTP depth and allocated KV")
    # The historical line includes enum/object reprs; this is not a Python literal or JSON.
    budget = re.search(r"'kv_cache_memory_bytes': (\d+)", args[1])
    facts = {"effective_options_log": args[1], "dynamic_mtp_depth": [int(depth[1]), int(depth[2])],
             "kv_capacity_tokens": int(kv[1].replace(",", "")),
             "kv_budget_bytes": int(budget[1]) if budget else None}
    win.require(facts["dynamic_mtp_depth"] == [3, 7] and facts["kv_budget_bytes"] == 18_000_000_000,
                "Expected dynamic K=3–7 and original KV byte budget")
    return facts


def serve(args, worktree, env, server_cmd, out, report, smi):
    def sample(phase):
        mem = report["memory"]
        try:
            win.observe_memory(smi, phase, report, out)
        finally:
            row = mem["last_sample"]
            lowest = mem.get("lowest_headroom")
            if row is not None and (lowest is None or row["headroom_bytes"] < lowest["headroom_bytes"]):
                mem["lowest_headroom"] = row
        return row

    def prelaunch():
        expected = BASELINE_CHARGE + FLOOR
        try:
            row = sample("preload")
        finally:
            observed = report["memory"]["last_sample"]
            if observed is not None:
                report["prelaunch_gate"].update(observed_bytes=observed["headroom_bytes"],
                    deficit_bytes=max(0, expected - observed["headroom_bytes"]))
        win.require(row["headroom_bytes"] >= expected,
                    f"Insufficient prelaunch commit headroom: observed {row['headroom_bytes']} bytes; "
                    f"require {expected} (deficit {expected - row['headroom_bytes']})")
        report["events"]["server_launch"] = win.utc()

    port = args.port
    with socket.socket() as reserve:
        reserve.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        reserve.bind((HOST, port))  # Never probe or kill a pre-existing listener.
    product = HERE / "product.py"
    report["product"] = {"client_sha256": sha(product)}
    server = client = None
    with win.owned_job() as server_job, win.owned_job() as client_job, ThreadPoolExecutor(1) as http:
        try:
            report["phase"] = "prelaunch"
            server = spawn(server_job, server_cmd, out / "server.log", worktree, env, prelaunch)
            report["server_supervisor_pid"] = server.pid

            def alive(expected=None):
                win.require(server.poll() is None, f"Server exited {server.returncode}; see server.log")
                return listener(port, server_job, expected)

            report["phase"] = "loading"
            deadline = time.monotonic() + 3600
            while True:
                sample("loading")
                pid = alive()
                if pid is not None:
                    try:
                        health = win.request(port, "/health", timeout=1)
                    except OSError:
                        health = None  # vLLM binds its own socket before it is ready to serve.
                    if health is not None and health["status"] == 200:
                        alive(pid)
                        break
                win.require(time.monotonic() < deadline, "No healthy owned server within one hour")
                time.sleep(SAMPLE_INTERVAL)
            report["events"]["healthy"] = win.utc()
            report["listener"] = {"host": HOST, "port": port, "pid": pid}
            report["health"] = health
            sample("ready")

            def guarded_http(path, payload=None, timeout=5):
                alive(pid)
                operation = http.submit(win.request, port, path, payload, timeout)
                while not operation.done():
                    sample(report["phase"])
                    alive(pid)
                    time.sleep(SAMPLE_INTERVAL)
                alive(pid)
                return operation.result()

            report["phase"] = "model_identity"
            models = guarded_http("/v1/models")
            win.write_json(out / "models.json", models)
            win.require(models["status"] == 200, "Could not list models")
            served, = models["body"]["data"]
            win.require(served["id"] == MODEL_ID and served["owned_by"] == "vllm"
                        and Path(served["root"]) == MODEL and MODEL.resolve() == Path(report["model"]["snapshot"])
                        and served["max_model_len"] == CONTEXT, f"Unexpected served model: {served}")
            report["model"]["served"] = served
            report["startup"] = startup_facts(out)
            report["phase"] = "smoke"
            smoke = guarded_http("/v1/completions", {"model": MODEL_ID, "prompt": "Count: one, two,",
                                                      "max_tokens": 12, "temperature": 0}, timeout=240)
            win.write_json(out / "completion.json", smoke)
            win.require(smoke["status"] == 200 and smoke["body"]["model"] == MODEL_ID
                        and smoke["body"]["usage"]["completion_tokens"] > 0
                        and bool(smoke["body"]["choices"][0]["text"].strip()), "No real completion from the reference")
            report["events"]["smoke_passed"] = win.utc()
            sample("pre_product")

            report["phase"] = "product"
            argv = [sys.executable, "-IB", "-X", "utf8", str(product), "--port", str(port), "--model", MODEL_ID,
                    "--output", str(out / "product.json"), "--engine", "vllm"]
            report["product"]["argv"] = argv
            alive(pid)
            client = spawn(client_job, argv, out / "product.log", HERE)
            deadline = time.monotonic() + 2400
            while client.poll() is None:
                sample("product")
                alive(pid)
                win.require(time.monotonic() < deadline, "Product client deadline exceeded")
                time.sleep(SAMPLE_INTERVAL)
            report["product"]["exit"] = client.returncode
            sample("post_product")
            alive(pid)
            win.require(client.returncode == 0 and (out / "product.json").is_file(), "Product client failed; see product.log")
            report["product"]["result_sha256"] = sha(out / "product.json")
            report["events"]["product_completed"] = win.utc()
        finally:
            report["memory"]["last_live_sample"] = report["memory"]["last_sample"]
            try:
                stop(client_job, client)
            finally:
                stop(server_job, server)
            report["cleanup"] = {"server_job_active": win.job_active(server_job),
                                 "client_job_active": win.job_active(client_job), "ended_utc": win.utc()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--output", type=Path, required=True, help="new evidence directory, outside both repos")
    args = parser.parse_args()
    if os.name != "nt" or sysconfig.get_platform() != "win-arm64" or sys.version_info[:3] != (3, 13, 18):
        parser.error("Run with uv's native Windows ARM64 CPython 3.13.18")
    if not 1 <= args.port <= 65535:
        parser.error("--port must be in 1..65535")
    home, out = Path.home(), args.output.resolve()
    worktree = home / "sb03/port"
    if any(out.is_relative_to(root.resolve()) for root in (home / "sb03", HERE.parents[2], MODEL)):
        parser.error("Evidence must be outside the model, ticket 03 inputs and ticket 10 worktree")
    out.mkdir()
    report = {"schema": 1, "passed": False, "phase": "preflight", "events": {"start": win.utc()},
              "reference_only": True, "historical_attempt": "03-run-20261121T151916Z (quality replay; not throughput)",
              "memory": {"samples": 0, "last_sample": None, "floor_bytes": FLOOR,
                         "commit_metric": "GetPerformanceInfo commit pages × page size (system commit bytes and limit)",
                         "gpu_metric": "nvidia-smi GPU 0 device-wide framebuffer MiB; excludes Windows shared GPU memory"},
              "prelaunch_gate": {"minimum_bytes": BASELINE_CHARGE + FLOOR, "historical_charge_bytes": BASELINE_CHARGE},
              "limitations": ["Commit/GPU observations are discrete; peaks between samples are not measured.",
                              "Checkpoint metadata and shard names/sizes checked; weight bytes not streamed or hashed."]}
    try:
        report["launcher"] = {"commit": git(HERE, "rev-parse", "HEAD"), "sha256": sha(Path(__file__)),
                              "windows_helpers_sha256": sha(Path(win.__file__))}
        with ExitStack() as locks:
            commit, tree = git(worktree, "rev-parse", "HEAD", "HEAD^{tree}").splitlines()
            report["reference_source"] = {"path": str(worktree), "commit": commit, "tree": tree}
            win.require((commit, tree) == (PORT_COMMIT, PORT_TREE)
                        and not git(worktree, "status", "--porcelain", "--untracked-files=no"), "Pinned port tree changed")
            profile = worktree / "configs/qwen3.8-flash-next/gpu-96gb-draft-kv-bf16.yaml"
            profile_stream = locks.enter_context(win.locked_reader(profile))
            report["profile"] = {"path": str(profile), "sha256": hashlib.file_digest(profile_stream, "sha256").hexdigest()}
            win.require(report["profile"]["sha256"] == PROFILE_SHA, "Original serving profile changed")
            env = verify_environment(home, out, report)
            image = verify_wheel(locks, home, report, env)
            verify_model(locks, home, report)
            server_cmd = [str(image), "serve", str(MODEL), "--config", str(profile),
                          "--host", HOST, "--port", str(args.port)]
            report["server_argv"] = server_cmd
            nvidia = shutil.which("nvidia-smi.exe")
            win.require(nvidia, "nvidia-smi.exe is required")
            smi = [nvidia, "-i", "0", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"]
            report["memory"]["gpu_argv"] = smi
            report["host"]["gpu_uuid_driver"] = text_cmd([nvidia, "-i", "0", "--query-gpu=uuid,driver_version",
                                                        "--format=csv,noheader,nounits"])
            serve(args, worktree, env, server_cmd, out, report, smi)
        report["passed"] = True
    except (Exception, KeyboardInterrupt) as exc:
        report["failure_phase"] = report["phase"]
        report["error"] = str(exc) or type(exc).__name__
        print(report["error"], file=sys.stderr, flush=True)
    finally:
        report["events"]["end"] = win.utc()
        win.write_json(out / "report.json", report)
    print(f"{'PASS' if report['passed'] else 'FAIL'}: {out / 'report.json'}", flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
