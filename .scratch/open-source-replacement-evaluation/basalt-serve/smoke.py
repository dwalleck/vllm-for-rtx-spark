"""Native Basalt smoke and product evidence. Run in the isolated ARM64 venv with GPU 0 reserved."""

import argparse
import contextlib
import ctypes as ct
from ctypes import wintypes as wt
from datetime import datetime, timezone
from functools import cache
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import socket
import struct
import subprocess as sp
import sys
import threading
import time


COMMIT = "2ec7a844f9d83cda0fa579801f85cd8898a12bec"
TREE = "08ee1401029283655b3494f199bf3a1daafd015c"
PACK = "Qwen3.8-FN-NVFP4-DQ6_K.basalt"
PACK_BYTES = 131_681_979_197
PACK_SHA256 = "177f9b70c63ecd7efd17fc705ad85a8c8253d59e4f04dd10a001b556d15fad33"
HOST, MODEL, CONTEXT = "127.0.0.1", "qwen3.8-flash-next", 4096
GIB = 1 << 30
CLOSED = re.compile(
    r"(?:lib)?mbx_(?:csf|depth|loader|marlin_csf|proxy|original_csf_native_host|mtp|ple|table)"
    r"(?:[._-].*)?$|marlin_csf[^/\\]*\.cubin$", re.IGNORECASE
)


def closed(value):
    return isinstance(value, str) and any(
        CLOSED.fullmatch(part.rstrip(" .")) for part in re.split(r"[/\\:]", value)
    )


def utc():
    return datetime.now(timezone.utc).isoformat()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    tmp.replace(path)


@cache
def api(name, result, *args):
    func = getattr(ct.WinDLL("kernel32.dll", use_last_error=True), name)
    func.restype, func.argtypes = result, args
    return func


def checked(result):
    if not result:
        raise ct.WinError(ct.get_last_error())
    return result


def close_handle(handle):
    checked(api("CloseHandle", wt.BOOL, wt.HANDLE)(handle))


def arm64_pe(path):
    with open(path, "rb") as f:
        header = f.read(64)
        if len(header) != 64 or header[:2] != b"MZ":
            return False
        f.seek(struct.unpack_from("<I", header, 60)[0])
        return f.read(6) == b"PE\0\0\x64\xaa"


@contextlib.contextmanager
def locked_reader(path):
    import msvcrt

    create = api("CreateFileW", wt.HANDLE, wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID,
                 wt.DWORD, wt.DWORD, wt.HANDLE)
    # Allow other readers, but neither writes nor deletion/replacement between hash and load.
    h = create(str(path), 0x80000000, 1, None, 3, 0x08000000, None)
    if h == wt.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(h, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        close_handle(h)
        raise
    with os.fdopen(fd, "rb") as f:
        yield f


@contextlib.contextmanager
def verified_pack(path, receipt):
    require(path.name == PACK, f"Expected the pinned pack filename {PACK}")
    with locked_reader(path) as f:
        receipt["bytes"] = os.fstat(f.fileno()).st_size
        require(receipt["bytes"] == PACK_BYTES, f"Pack size mismatch: {receipt['bytes']}")
        print(f"Verifying SHA-256 of {PACK_BYTES} bytes before loading", flush=True)
        receipt["sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
        require(receipt["sha256"] == PACK_SHA256, f"Pack SHA-256 mismatch: {receipt['sha256']}")
        yield


class JobLimits(ct.Structure):
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, using native alignment and pointer width.
    _fields_ = [("times", ct.c_longlong * 2), ("flags", wt.DWORD),
                ("min_work", ct.c_size_t), ("max_work", ct.c_size_t), ("active_limit", wt.DWORD),
                ("affinity", ct.c_size_t), ("priority", wt.DWORD), ("scheduling", wt.DWORD),
                ("io", ct.c_ulonglong * 6), ("memory_limits", ct.c_size_t * 4)]


class JobAccounting(ct.Structure):
    _fields_ = [("times", ct.c_longlong * 4), ("faults", wt.DWORD), ("total", wt.DWORD),
                ("active", wt.DWORD), ("terminated", wt.DWORD)]


@contextlib.contextmanager
def owned_job():
    h = checked(api("CreateJobObjectW", wt.HANDLE, wt.LPVOID, wt.LPCWSTR)(None, None))
    try:
        limits = JobLimits()
        limits.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        set_info = api("SetInformationJobObject", wt.BOOL, wt.HANDLE, ct.c_int, wt.LPVOID, wt.DWORD)
        checked(set_info(h, 9, ct.byref(limits), ct.sizeof(limits)))
        yield h
    finally:
        close_handle(h)


def assign_job(job, pid):
    open_process = api("OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
    # PROCESS_SET_QUOTA | PROCESS_TERMINATE. Assign the real interpreter before releasing its gate.
    h = checked(open_process(0x0101, False, pid))
    try:
        checked(api("AssignProcessToJobObject", wt.BOOL, wt.HANDLE, wt.HANDLE)(job, h))
    finally:
        close_handle(h)


def job_active(job):
    info = JobAccounting()
    query = api("QueryInformationJobObject", wt.BOOL, wt.HANDLE, ct.c_int, wt.LPVOID,
                wt.DWORD, ct.POINTER(wt.DWORD))
    checked(query(job, 1, ct.byref(info), ct.sizeof(info), None))
    return info.active


def native_images(pid):
    open_process = api("OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
    h = checked(open_process(0x0410, False, pid))  # QUERY_INFORMATION | VM_READ
    try:
        enumerate_images = api("K32EnumProcessModulesEx", wt.BOOL, wt.HANDLE, ct.POINTER(wt.HMODULE),
                               wt.DWORD, ct.POINTER(wt.DWORD), wt.DWORD)
        image_path = api("K32GetModuleFileNameExW", wt.DWORD, wt.HANDLE, wt.HMODULE, wt.LPWSTR, wt.DWORD)
        needed = wt.DWORD()
        for capacity in (256, 1024, 4096, 16384):
            images = (wt.HMODULE * capacity)()
            checked(enumerate_images(h, images, ct.sizeof(images), ct.byref(needed), 3))
            if needed.value <= ct.sizeof(images):
                break
        else:
            raise RuntimeError(f"Native image inventory exceeded its bound for PID {pid}")
        count, remainder = divmod(needed.value, ct.sizeof(wt.HMODULE))
        require(count and not remainder, f"Incomplete native image inventory for PID {pid}")
        buffer = ct.create_unicode_buffer(32768)
        paths = set()
        for i in range(count):
            copied = checked(image_path(h, images[i], buffer, len(buffer)))
            require(copied < len(buffer), f"Truncated native image path for PID {pid}")
            paths.add(buffer.value)
        return sorted(paths)
    finally:
        close_handle(h)


class PerformanceInfo(ct.Structure):
    _fields_ = [("cb", wt.DWORD), ("commit_total", ct.c_size_t), ("commit_limit", ct.c_size_t),
                ("other_page_counts", ct.c_size_t * 7), ("page_size", ct.c_size_t),
                ("system_counts", wt.DWORD * 3)]


class CommitFloor(RuntimeError):
    pass


def observe_memory(smi, phase, report, out):
    info = PerformanceInfo()
    info.cb = ct.sizeof(info)
    checked(api("K32GetPerformanceInfo", wt.BOOL, ct.POINTER(PerformanceInfo), wt.DWORD)(
        ct.byref(info), info.cb
    ))
    committed, limit = info.commit_total * info.page_size, info.commit_limit * info.page_size
    require(committed > 0 and limit > 0, "Windows commit counters are unavailable")
    sample = {"utc": utc(), "phase": phase, "committed_bytes": committed, "commit_limit_bytes": limit,
              "headroom_bytes": limit - committed, "headroom_gib": (limit - committed) / GIB}
    try:
        if sample["headroom_bytes"] < 2 * GIB:
            sample.update(gpu_used_mib=None, gpu_total_mib=None)
            raise CommitFloor("Safety stop: system commit headroom below 2 GiB; skipped GPU query")
        gpu = sp.check_output(smi, text=True, timeout=10).strip()
        used, total = (int(v) for v in gpu.split(","))
        require(0 <= used <= total and total > 0, f"Unexpected nvidia-smi GPU 0 reading: {gpu}")
        sample.update(gpu_utc=utc(), gpu_used_mib=used, gpu_total_mib=total)
    except Exception as exc:
        sample["gpu_error"] = str(exc)
        raise
    finally:
        report["memory"]["samples"] += 1
        report["memory"]["last_sample"] = sample
        with (out / "memory.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(sample) + "\n")
        if phase != "loading":
            report["memory"][phase] = sample
        if phase in ("loading", "ready"):
            lowest = report["memory"].get("lowest_loading_headroom")
            if lowest is None or sample["headroom_bytes"] < lowest["headroom_bytes"]:
                report["memory"]["lowest_loading_headroom"] = sample


def python_images():
    rows = []
    for name, mod in sorted(sys.modules.copy().items()):
        if mod is None:
            continue
        attrs = vars(mod)
        spec = attrs.get("__spec__")
        rows.append({"name": name, "file": attrs.get("__file__"),
                     "origin": getattr(spec, "origin", None),
                     "package_paths": list(getattr(spec, "submodule_search_locations", None) or [])})
    return rows


def server_worker(out, source, args):
    """Observability only; run the native launcher's unmodified Python entry point."""
    import _thread

    # Prevent an unresolved runtime DLL from leaving a modal dialog during unattended load.
    api("SetErrorMode", wt.UINT, wt.UINT)(0x8003)
    write_json(out / "server-pid.json", {"pid": os.getpid(), "executable": sys.executable,
                                        "prefix": sys.prefix, "base_executable": sys._base_executable})
    if sys.stdin.readline() != "start\n":  # never load before the controller owns the real server
        return 1

    def commands():
        for line in sys.stdin:
            stage = line.strip()
            if stage == "stop":
                break
            if stage in ("ready", "completion"):
                try:
                    write_json(out / f"python-{stage}.json", {"pid": os.getpid(), "sys_path": sys.path,
                                                            "modules": python_images()})
                except Exception as exc:
                    write_json(out / f"python-{stage}.json", {"error": repr(exc)})
        _thread.interrupt_main()

    with (out / "closed-audit.jsonl").open("a", encoding="utf-8") as audit_log:
        def audit(event, values):
            if event == "import":
                name, path = values[:2]
                match = any(closed(part) for part in name.split(".")) or closed(path)
                item = (name, path)
            elif event in ("open", "ctypes.dlopen"):
                item = (values[0],)
                match = closed(values[0])
            else:
                return
            if match and not audit_log.closed:
                audit_log.write(json.dumps({"event": event, "items": item}) + "\n")
                audit_log.flush()

        sys.addaudithook(audit)
        threading.Thread(target=commands, daemon=True).start()
        sys.path.insert(0, str(source))
        sys.argv = [str(source / "serve" / "server.py"), *args]
        runpy.run_module("serve.server", run_name="__main__", alter_sys=True)
    return 0


def request(port, route, payload=None, timeout=5):
    connection = http.client.HTTPConnection(HOST, port, timeout=timeout)
    try:
        connection.request("GET" if payload is None else "POST", route,
                           None if payload is None else json.dumps(payload),
                           {"Content-Type": "application/json"} if payload is not None else {})
        response = connection.getresponse()
        text = response.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(text)
        except ValueError:
            body = text
        return {"utc": utc(), "route": route, "status": response.status,
                "request": payload, "body": body}
    finally:
        connection.close()


def completion_ok(response, chat=False):
    if response["status"] != 200:
        return False
    try:
        body = response["body"]
        choice = body["choices"][0]
        tokens = body["usage"]["completion_tokens"]
        text = choice["message"]["content"] if chat else choice["text"]
        return (body["model"] == MODEL and type(tokens) is int and tokens > 0
                and isinstance(text, str) and bool(text.strip()))
    except (KeyError, IndexError, TypeError):
        return False


def wait_json(path, wrapper, timeout):
    deadline = time.monotonic() + timeout
    while not path.is_file():
        require(wrapper.poll() is None, f"Server exited {wrapper.returncode}; see server.log")
        require(time.monotonic() < deadline, f"Timed out waiting for {path.name}")
        time.sleep(0.1)
    return json.loads(path.read_text(encoding="utf-8"))


def send(wrapper, line):
    wrapper.stdin.write((line + "\n").encode("ascii"))
    wrapper.stdin.flush()


def process_info(proc):
    return {"pid": proc.pid, "parent_pid": proc.ppid(), "created": proc.create_time(),
            "exe": proc.exe(), "argv": proc.cmdline()}


def listening(server, port):
    import psutil

    listeners = [(row.laddr.ip, row.laddr.port) for row in server.net_connections(kind="tcp")
                 if row.status == psutil.CONN_LISTEN]
    if listeners:
        require(listeners == [(HOST, port)], f"Unexpected live server listener(s): {listeners}")
    return bool(listeners)


def engine_child(server, engine, pack):
    import psutil

    candidates = []
    for child in server.children():
        try:
            argv = child.cmdline()
            if argv[1:2] == ["--serve"] and Path(child.exe()).samefile(engine):
                candidates.append((child, argv))
        except (psutil.NoSuchProcess, FileNotFoundError):
            continue
    require(len(candidates) == 1, "Expected one live child from the selected basalt.exe with --serve")
    child, argv = candidates[0]
    for flag, wanted in (("--gpu", "0"), ("--max-context", str(CONTEXT)), ("--kv", "int8")):
        require(argv.count(flag) == 1 and argv[argv.index(flag) + 1:][:1] == [wanted],
                f"Unexpected real engine argument: {flag}")
    require(argv.count("--model") == 1 and Path(argv[argv.index("--model") + 1]).samefile(pack),
            "Live engine is not using the verified pack")
    visible = child.environ().get("CUDA_VISIBLE_DEVICES")
    require(visible == "0", f"Unexpected live engine CUDA_VISIBLE_DEVICES: {visible!r}")
    return child, {**process_info(child), "cuda_visible_devices": visible}


class ClosedArtifact(RuntimeError):
    pass


def take_inventory(stage, wrapper, server, engine, source, out):
    send(wrapper, stage)
    path = out / f"python-{stage}.json"
    py = wait_json(path, wrapper, 15)
    require(py.get("pid") == server.pid, f"No live server Python inventory: {py.get('error')}")
    modules = py["modules"]
    expected = source / "serve" / "server.py"
    require(any(row["file"] and Path(row["file"]) == expected for row in modules),
            f"Live Python inventory did not contain {expected}")
    images = {"server": {"pid": server.pid, "images": native_images(server.pid)},
              "engine": {"pid": engine.pid, "images": native_images(engine.pid)}}
    write_json(out / f"native-{stage}.json", images)
    hits = {path for group in images.values() for path in group["images"] if closed(path)}
    hits.update(path for path in py["sys_path"] if closed(path))
    for mod in modules:
        if any(closed(piece) for piece in mod["name"].split(".")):
            hits.add(mod["name"])
        hits.update(path for path in (mod["file"], mod["origin"], *mod["package_paths"]) if closed(path))
    if hits:
        raise ClosedArtifact(f"Known closed artifact identities found: {sorted(hits)}")
    if (out / "closed-audit.jsonl").stat().st_size:
        raise ClosedArtifact("Known closed identity seen in Python audit")
    return {"python": path.name, "native": f"native-{stage}.json"}


def effective_config(report, out):
    # LoadProgress::kv in the pinned include/basalt/core/load_progress.hpp.
    kv_line = re.compile(r"basalt load: kv (?:(slot|draft) )?(\S+) (\d+) (\d+) (\d+)")
    logs = list((out / "home" / ".cache" / "basalt").glob("*/engine.log"))
    require(len(logs) == 1, "Expected the pinned server's isolated native engine log")
    allocations = []
    with logs[0].open(encoding="utf-8", errors="replace") as log:
        for line in log:
            match = kv_line.fullmatch(line.strip())
            if match:
                kind, target, mapped, tokens, cap = match.groups()
                allocations.append({"kind": kind or "solo", "target": target, "allocated_bytes": int(mapped),
                                    "tokens": int(tokens), "max_bytes": int(cap)})
    facts = report["engine_metrics_at_ready"]
    status = report["service_status"]
    context = report["health"]["body"]["max_context"]
    report["effective_config"] = {
        "context_tokens": context, "kv_mode": facts.get("kv"),
        "kv_and_state_allocations": allocations, "engine_log": str(logs[0].relative_to(out)),
    }
    require(status["status"] == 200 and status["body"]["context"]["native"] == context,
            "The pinned server did not report the loaded context")
    flags = report["launch"]["server_argv"]
    slots = int(flags[flags.index("--parallel") + 1])
    kind = "solo" if slots == 1 else "slot"
    active = [a for a in allocations if a["kind"] == kind and a["target"] == "cuda0"
              and a["tokens"] == context and a["allocated_bytes"] > 0]
    require(facts.get("kv") == "int8" and len(active) == slots
            and (slots == 1 or facts.get("batch_slots") == slots),
            f"Expected {slots} nonempty {kind} INT8 KV/state allocations at the advertised context")


def stop(wrapper, job, started, force=False):
    if wrapper is not None:
        with contextlib.suppress(OSError):
            if started and not force and wrapper.poll() is None:
                send(wrapper, "stop")
        with contextlib.suppress(OSError):
            wrapper.stdin.close()
        if not force:
            with contextlib.suppress(sp.TimeoutExpired):
                wrapper.wait(timeout=20 if started else 5)
    remaining = job_active(job)
    if remaining:
        checked(api("TerminateJobObject", wt.BOOL, wt.HANDLE, wt.UINT)(job, 1))
        deadline = time.monotonic() + 20
        while job_active(job):
            require(time.monotonic() < deadline, "Owned job did not drain after termination")
            time.sleep(0.1)
    if wrapper is not None:
        try:
            wrapper.wait(timeout=5)
        except sp.TimeoutExpired:
            wrapper.kill()  # the original Popen handle only (may be the venv redirector)
            wrapper.wait(timeout=5)
    return {"job_processes_before_force": remaining, "job_active_after_stop": job_active(job),
            "launcher_exit": None if wrapper is None else wrapper.returncode}


def finish_product_collection(report, out):
    client = report["clients"]
    product = json.loads((out / "product.json").read_bytes())
    perf = json.loads((out / "performance/report.json").read_bytes())
    report["product_collection"] = product["status"]
    report["benchmark_outcome"] = perf["benchmark"]["status"]
    report["speed_gate"] = perf["ten_percent_gate"]["status"]
    require(client["product"]["exit_code"] == 0 and product["status"] == "complete"
            and perf["benchmark"]["exit_code"] is not None
            and (client["performance"]["exit_code"] == 0
                 or (client["performance"]["exit_code"] == 3 and report["speed_gate"] == "inconclusive")),
            "Client collection failed; see product/performance receipts")


def run_product_clients(python, port, out, report, smi, server):
    clients = Path(__file__).resolve().parent.parent / "basalt-product"
    report["clients"] = {}
    for name in ("product", "performance"):
        require(listening(server, port), "Lost the owned loopback listener")
        report["phase"] = name
        output = out / ("product.json" if name == "product" else "performance")
        script = clients / f"{name}.py"
        argv = [str(python), "-IB", "-X", "utf8", str(script), "--port", str(port),
                "--model", MODEL, "--output", str(output)]
        if name == "product":
            argv += ["--engine", "basalt"]
        entry = report["clients"][name] = {"argv": argv, "script_sha256": hashlib.sha256(script.read_bytes()).hexdigest()}
        with (out / f"{name}.log").open("xb") as log, owned_job() as job:
            client = sp.Popen(argv, stdout=log, stderr=sp.STDOUT)
            try:
                assign_job(job, client.pid)
                deadline = time.monotonic() + 2400
                while client.poll() is None:
                    observe_memory(smi, name, report, out)
                    require(time.monotonic() < deadline, f"{name} deadline exceeded")
                    try:
                        client.wait(timeout=1)
                    except sp.TimeoutExpired:
                        continue
            finally:
                if client.poll() is None:
                    client.kill()
                client.wait()
                if job_active(job):
                    checked(api("TerminateJobObject", wt.BOOL, wt.HANDLE, wt.UINT)(job, 1))
            entry["exit_code"] = client.returncode


def serve(args, report, smi, out):
    report["phase"] = "start_server"
    import psutil

    source, engine, pack = args.source, args.engine, args.pack
    cuda, scripts = args.cuda_root, Path(sys.executable).parent
    windows = Path(os.environ["SystemRoot"])
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("MBX", "BASALT", "VLLM", "FLASHINFER", "TRITON", "PYTHON", "CUDA"))}
    for folder in ("home", "tmp", "cuda-cache"):
        (out / folder).mkdir()
    env.update(PATH=os.pathsep.join(map(str, (scripts, cuda / "bin" / "arm64", cuda / "bin",
                                           windows / "System32", windows))),
               CUDA_VISIBLE_DEVICES="0", CUDA_DEVICE_ORDER="PCI_BUS_ID", CUDA_HOME=str(cuda), CUDA_PATH=str(cuda),
               CUDA_CACHE_PATH=str(out / "cuda-cache"), USERPROFILE=str(out / "home"),
               TEMP=str(out / "tmp"), TMP=str(out / "tmp"))
    flags = ["--engine-bin", str(engine), "--model", str(pack), "--alias", MODEL,
             "--host", HOST, "--port", str(args.port), "--gpu", "0", "--parallel", "8" if args.product_python else "1",
             "--vision", "off", "--max-context", str(CONTEXT), "--kv", "int8"]
    if args.product_python:
        flags.append("--slot-full-context")
    argv = [sys.executable, "-IBu", "-X", "utf8", str(Path(__file__).resolve()),
            "--_server", str(out), str(source), *flags]
    report["launch"] = {"argv": argv, "upstream_module": "serve.server", "server_argv": flags,
                        "cwd": str(source), "path": env["PATH"], "cuda_visible_devices": "0",
                        "cuda_device_order": "PCI_BUS_ID"}
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind((HOST, args.port))
    with owned_job() as job:
        wrapper, started, force_stop = None, False, False
        try:
            with (out / "server.log").open("wb") as log:
                wrapper = sp.Popen(argv, cwd=source, env=env, stdin=sp.PIPE, stdout=log, stderr=sp.STDOUT,
                                   creationflags=sp.CREATE_NEW_PROCESS_GROUP)
            launcher = psutil.Process(wrapper.pid)
            handshake = wait_json(out / "server-pid.json", wrapper, 30)
            server = psutil.Process(handshake["pid"])
            require(server == launcher or launcher in server.parents(), "Server PID is not owned by this launch")
            require(Path(handshake["prefix"]).samefile(sys.prefix)
                    and Path(handshake["executable"]).samefile(sys.executable)
                    and any(Path(server.exe()).samefile(p) for p in (sys._base_executable, sys.executable))
                    and arm64_pe(server.exe()),
                    "Live server is not using the selected native ARM64 venv")
            report["server"] = {**process_info(server), **handshake, "launcher_pid": wrapper.pid}
            assign_job(job, server.pid)
            report["phase"] = "before_load"
            observe_memory(smi, "before_load", report, out)
            send(wrapper, "start")
            started = True
            report["phase"] = "loading"
            deadline = time.monotonic() + args.startup_timeout
            while True:
                require(wrapper.poll() is None, f"Server exited {wrapper.returncode} during load; see server.log")
                require(time.monotonic() < deadline, "Engine did not become ready before the startup timeout")
                observe_memory(smi, "loading", report, out)
                if listening(server, args.port):
                    health = report["health"] = request(args.port, "/health")
                    body = health["body"]
                    require(health["status"] == 200 and isinstance(body, dict)
                            and body.get("status") == "ok" and body.get("service") == "basalt"
                            and body.get("model") == MODEL, f"Unexpected health response: {health}")
                    if body.get("loaded") is True and type(body.get("max_context")) is int and body["max_context"] > 0:
                        break
                time.sleep(1)
            report["phase"] = "ready"
            observe_memory(smi, "ready", report, out)
            child, report["engine"] = engine_child(server, engine, pack)
            models = report["models"] = request(args.port, "/v1/models")
            require(models["status"] == 200 and [m["id"] for m in models["body"]["data"]] == [MODEL],
                    f"Unexpected models response: {models}")
            report["service_status"] = request(args.port, "/v1/status")
            metrics = request(args.port, "/metrics")
            require(metrics["status"] == 200 and metrics["body"]["engine"]["model"] == MODEL,
                    f"Unexpected metrics response: {metrics}")
            report["engine_metrics_at_ready"] = metrics["body"]["engine"]
            effective_config(report, out)
            report["inventory"]["ready"] = take_inventory("ready", wrapper, server, child, source, out)
            report["checks"]["clean_load"] = "pass"

            prompt = "Count in English: one, two, three,"
            payload = {"model": MODEL, "max_tokens": 16, "temperature": 0, "stream": False}
            report["phase"] = "text_completion"
            require(listening(server, args.port), "Owned loopback server stopped before completion")
            report["checks"]["text_completion"] = "attempted"
            text = report["text_completion"] = request(args.port, "/v1/completions",
                                                      {**payload, "prompt": prompt}, timeout=240)
            text_ok = completion_ok(text)
            report["checks"]["text_completion"] = "pass" if text_ok else "fail"
            chat_ok = False
            if not text_ok:
                report["phase"] = "chat_diagnostic"
                require(listening(server, args.port), "Owned loopback server stopped before the chat diagnostic")
                report["checks"]["chat_completion"] = "attempted"
                chat = report["chat_completion"] = request(
                    args.port, "/v1/chat/completions",
                    {**payload, "messages": [{"role": "user", "content": "What is 2 + 2? Answer briefly."}],
                     "chat_template_kwargs": {"enable_thinking": False}}, timeout=240
                )
                chat_ok = completion_ok(chat, chat=True)
                report["checks"]["chat_completion"] = "pass" if chat_ok else "fail"
            if args.product_python:
                run_product_clients(args.product_python, args.port, out, report, smi, server)
            report["phase"] = "completion_evidence"
            observe_memory(smi, "completion" if text_ok or chat_ok else "after_completion_probe", report, out)
            require(listening(server, args.port), "Owned loopback server stopped during completion")
            current, report["engine_after_completion"] = engine_child(server, engine, pack)
            require(child == current, "Native engine restarted during the smoke request")
            report["inventory"]["completion"] = take_inventory("completion", wrapper, server, current, source, out)
            report["checks"]["closed_artifacts"] = "no_known_names_observed"
            if not args.product_python:
                report["phase"] = "text_completion"
                require(text_ok, f"Pinned POST /v1/completions did not return a nonempty completion (HTTP {text['status']})")
            else:
                finish_product_collection(report, out)
        except CommitFloor:
            force_stop = True
            raise
        finally:
            try:
                report["cleanup"] = stop(wrapper, job, started, force=force_stop)
            except Exception as exc:
                report["cleanup_error"] = repr(exc)


def verify_build(args, image, report):
    raw = args.build_receipt.read_bytes()
    receipt = json.loads(raw)
    report["build_receipt"] = {"path": str(args.build_receipt), "sha256": hashlib.sha256(raw).hexdigest()}
    require(receipt.get("status") == "passed", "Build receipt does not record a successful build")
    src = receipt["source"]
    require(src["identity"] == {"commit": COMMIT, "tree": TREE}
            and src["pin"] == COMMIT and src["expected_tree"] == TREE
            and src["tracked_clean_after_build"] is True,
            "Build receipt does not identify the clean pinned source tree")
    require(Path(src["path"]).is_absolute() and Path(src["path"]).resolve() == args.source,
            "Build receipt source does not match the serving checkout")
    artifact = receipt["artifact"]
    require(args.engine == args.source / "bin" / "basalt.exe"
            and Path(artifact["path"]).is_absolute() and Path(artifact["path"]).resolve() == args.engine,
            "Engine must be the receipt's bin/basalt.exe in the measured checkout")
    require(artifact["pe_machine"] == "AA64" and arm64_pe(args.engine), "Engine is not native ARM64")
    actual = report["engine_file"] = {
        "path": str(args.engine), "machine": "AA64", "bytes": os.fstat(image.fileno()).st_size,
        "sha256": hashlib.file_digest(image, "sha256").hexdigest(),
    }
    require(actual["bytes"] == artifact["bytes"] and actual["sha256"] == artifact["sha256"],
            "Live engine file size or SHA-256 does not match the build receipt")
    report["build_receipt"]["verified"] = True


def scan_closed_inputs(source, venv, report):
    def fail_walk(exc):
        raise exc

    roots = report["closed_input_scan"] = []
    for root in (source, venv):
        result = {"root": str(root), "entries": 0, "hits": [], "links_not_traversed": 0}
        roots.append(result)
        for folder, dirs, files in os.walk(root, onerror=fail_walk, followlinks=False):
            parent = Path(folder)
            dirs[:] = [name for name in dirs if name.casefold() != ".git"]
            for name in (*dirs, *(file for file in files if file.casefold() != ".git")):
                result["entries"] += 1
                if closed(name):
                    result["hits"].append(str(parent / name))
            for name in list(dirs):
                entry = parent / name
                if entry.is_symlink() or entry.is_junction():
                    result["links_not_traversed"] += 1
                    dirs.remove(name)
    hits = [hit for result in roots for hit in result["hits"]]
    if hits:
        raise ClosedArtifact(f"Known closed names in serving inputs: {hits}")


def run(args):
    for name in ("source", "engine", "build_receipt", "cuda_root", "pack"):
        setattr(args, name, getattr(args, name).resolve())
    out = args.output.resolve()
    require(not out.is_relative_to(args.source) and not out.is_relative_to(Path(__file__).resolve().parents[3]),
            "Evidence output must be outside the upstream and evaluation worktrees")
    out.mkdir()
    report = {"schema": 1, "started_utc": utc(), "passed": False, "pin": COMMIT, "source_tree": TREE,
              "phase": "preflight",
              "pack": {"path": str(args.pack), "expected_bytes": PACK_BYTES, "expected_sha256": PACK_SHA256},
              "checks": {"clean_load": "not_measured", "text_completion": "not_measured",
                         "chat_completion": "not_measured", "closed_artifacts": "not_measured"},
              "memory": {"samples": 0, "last_sample": None, "commit_metric": "GetPerformanceInfo commit pages × page size",
                         "gpu_metric": "nvidia-smi GPU 0 memory.used/total MiB, device-wide framebuffer; excludes Windows shared GPU memory"},
              "inventory": {}, "limitations": [
                  "Ready/completion snapshots cover Windows loader images of the live server and native engine and the server's Python sys.modules; not transient helper processes or unloaded images.",
                  "The preflight filename scan covers the checkout and private venv, except Git metadata and directory links; it does not inspect archive members.",
                  "Python audit observes named imports/opens in the server after its interpreter started. No native file-open trace, CUDA cubin/map inspection, or protection against renamed artifacts.",
                  "Memory peaks between samples may be missed; framebuffer accounting is not Windows shared GPU or per-engine memory.",
                  "Full-file verification precedes memory sampling and may affect filesystem-cache state. This is not a benchmark.",
              ]}
    try:
        require(sys.version_info >= (3, 12) and sys.flags.isolated and sys.prefix != sys.base_prefix
                and arm64_pe(sys._base_executable),
                "Use -IB with a native ARM64 Python 3.12+ isolated venv containing upstream requirements.txt")
        venv = (Path(sys.prefix) / "pyvenv.cfg").read_text(encoding="utf-8")
        require(re.search(r"^include-system-site-packages\s*=\s*false\s*$", venv, re.I | re.M),
                "Use a venv without system site packages")
        require((args.cuda_root / "bin" / "arm64").is_dir(), "CUDA root must contain bin/arm64 runtime DLLs")
        git_exe = shutil.which("git.exe")
        require(git_exe, "Put the directory containing git.exe on PATH")
        git = [str(Path(git_exe).resolve(strict=True)), "-C", str(args.source)]
        identity = sp.check_output([*git, "rev-parse", "--show-toplevel", "HEAD", "HEAD^{tree}"],
                                   text=True, encoding="utf-8", timeout=30).splitlines()
        require(len(identity) == 3 and Path(identity[0]).resolve() == args.source
                and identity[1:] == [COMMIT, TREE], f"Wrong Basalt checkout: {identity}")
        sp.run([*git, "diff", "--quiet", "HEAD", "--"], check=True, timeout=30)
        require(not sp.check_output([*git, "status", "--porcelain", "--untracked-files=normal", "--",
                                     "serve", "tools"], timeout=30), "Upstream serving inputs must be clean")
        smi = shutil.which("nvidia-smi.exe")
        require(smi, "nvidia-smi.exe is required for the same GPU 0 metric as ticket 03")
        smi = [smi, "-i", "0", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"]
        report["memory"]["gpu_argv"] = smi
        report["phase"] = "build_identity"
        with locked_reader(args.engine) as image:
            verify_build(args, image, report)
            report["phase"] = "closed_input_scan"
            scan_closed_inputs(args.source, Path(sys.prefix).resolve(), report)
            report["phase"] = "verify_pack"
            with verified_pack(args.pack, report["pack"]):
                serve(args, report, smi, out)
        report["passed"] = "cleanup_error" not in report
        if not report["passed"]:
            report["failure_phase"] = "shutdown"
    except ClosedArtifact as exc:
        report["failure_phase"] = report["phase"]
        report["checks"]["closed_artifacts"] = "fail"
        report["error"] = str(exc)
    except (Exception, KeyboardInterrupt) as exc:
        report["failure_phase"] = report["phase"]
        report["error"] = repr(exc)
    finally:
        audit = out / "closed-audit.jsonl"
        if audit.is_file() and audit.stat().st_size:
            report.setdefault("failure_phase", "python_audit")
            report["checks"]["closed_artifacts"] = "fail"
            report["error"] = "Known closed identity seen in Python audit; see closed-audit.jsonl"
            report["passed"] = False
        report.pop("phase")
        report["ended_utc"] = utc()
        write_json(out / "report.json", report)
    print(f"{'PASS' if report['passed'] else 'FAIL'}: {out / 'report.json'}", flush=True)
    return 0 if report["passed"] else 1


def main():
    if os.name != "nt":
        raise SystemExit("This collector requires native Windows ARM64")
    if sys.argv[1:2] == ["--_server"]:
        return server_worker(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4:])
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "engine", "build-receipt", "cuda-root", "pack", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--product-python", type=Path,
                        help="Ticket 10: client interpreter with benchmarks/requirements.txt; exercise eight engine slots")
    parser.add_argument("--startup-timeout", type=float, default=1800)
    args = parser.parse_args()
    if not (1 <= args.port <= 65535 and 1 <= args.startup_timeout <= 7200):
        parser.error("port must be 1..65535 and startup-timeout must be 1..7200 seconds")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
