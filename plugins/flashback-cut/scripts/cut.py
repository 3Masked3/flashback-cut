"""Flashback Cut. Standard library only, Python 3.10+."""
import argparse
import bisect
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import uuid
import zipfile

LIMIT = 32 << 20
TRACKS = {"camera": ("CAMERA", "camera"), "speed": ("SPEED", "tickrate"),
          "fov": ("FOV", "fov"), "time": ("TIME_OF_DAY", "time")}
CURVES = "SMOOTH LINEAR EASE_IN EASE_OUT EASE_IN_OUT HOLD HERMITE".split()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    obj = {}
    for key, value in pairs:
        check(key not in obj, f"Chave JSON repetida: {key}")
        obj[key] = value
    return obj


def read_json(stream):
    raw = stream.read(LIMIT + 1)
    check(len(raw) <= LIMIT, "JSON maior que 32 MiB")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    check(isinstance(data, dict), "Esperado objeto JSON")
    encode(data)
    return data


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")


def fields(data, allowed):
    check(isinstance(data, dict), "Esperado objeto")
    check(not set(data).difference(allowed), f"Campos inválidos. Use {list(allowed)}")


def number(n, low, high, integer=False):
    check(type(n) in ((int,) if integer else (float, int)) and low <= n <= high,
          f"Número inválido {n}, esperado {low}..{high}" + (" inteiro" if integer else ""))
    return n


def label(s):
    check(isinstance(s, str) and s.strip() and len(s) <= 256 and s.isprintable(),
          "Nome ou descrição inválida")
    return s


def track(kind, keys, start, end):
    check(isinstance(keys, list) and keys, f"Trilha vazia: {kind}")
    ident, tag = TRACKS[kind]
    frames = {}
    for key in keys:
        fields(key, ["tick", "curve"] + (["position", "yaw", "pitch", "roll"]
                                         if kind == "camera" else ["value"]))
        tick = number(key["tick"], start, end, True)
        check(tick not in frames, f"Tick repetido em {kind}: {tick}")
        curve = key.get("curve", "LINEAR")
        check(curve in CURVES, f"Curva inválida: {curve}")
        frame = {"type": tag, "interpolation_type": curve}
        if kind == "camera":
            pos = key["position"]
            check(isinstance(pos, list) and len(pos) == 3, "Use posição [x,y,z]")
            frame.update(position=[number(x, -30000000, 30000000) for x in pos],
                         yaw=number(key["yaw"], -1e6, 1e6),
                         pitch=number(key["pitch"], -90, 90),
                         roll=number(key.get("roll", 0), -1e6, 1e6))
        elif kind == "speed":
            frame[tag] = number(key["value"], 0.05, 10) * 20
        elif kind == "time":
            frame[tag] = number(key["value"], 0, 23999, True)
        else:
            frame[tag] = number(key["value"], 1, 179)
        frames[tick] = frame
    return dict(keyframeType=ident, enabled=True, customColour=0,
                keyframesByTick=dict(sorted(frames.items())))


def follow_track(options, start, end):
    """Track a recorded player. This is a camera, not spectator mode."""
    fields(options, ["player", "highlights"])
    player = str(uuid.UUID(options["player"]))
    spans = options.get("highlights", [])
    check(isinstance(spans, list), "highlights deve ser uma lista")

    def pose(outside):
        return dict(type="track_entity", target=player, interpolation_type="HOLD",
                    bodyPart="BODY" if outside else "HEAD", roll=0,
                    yawOffset=0, pitchOffset=12 if outside else 0,
                    positionOffset=[0, 0, 0],
                    viewOffset=[0, 0, 4] if outside else [0, 0, -0.35])

    frames = {start: pose(False)}
    previous = start
    for span in spans:
        fields(span, ["start", "end"])
        first = number(span["start"], previous + 1, end - 2, True)
        last = number(span["end"], first + 1, end - 1, True)
        frames[first] = pose(True)
        frames[last] = pose(False)
        previous = last
    frames[end] = pose(False)
    return dict(keyframeType="TRACK_ENTITY", enabled=True, customColour=0,
                keyframesByTick=frames)


def scene(spec, total):
    fields(spec, ["name", "start", "end", "follow", *TRACKS])
    start = number(spec.get("start", 0), 0, total - 1, True)
    end = number(spec.get("end", total), start + 1, total, True)
    tracks = [track(k, spec[k], start, end) for k in TRACKS if k in spec]
    if "follow" in spec:
        check("camera" not in spec, "Escolha camera ou follow para a cena")
        tracks.append(follow_track(spec["follow"], start, end))
    return dict(name=label(spec["name"]), exportStartTicks=start, exportEndTicks=end,
                keyframeTracks=tracks,
                history=dict(entries=[], position=0))


def apply_plan(meta, state, plan, total):
    fields(plan, ["name", "markers", "scenes"])
    specs, marks = plan.get("scenes", []), plan.get("markers", [])
    check(isinstance(specs, list) and isinstance(marks, list), "Use listas para scenes e markers")
    check(specs or marks or "name" in plan, "Plano vazio")
    if "name" in plan:
        meta["name"] = label(plan["name"])
    for mark in marks:
        fields(mark, ["tick", "text", "color"])
        tick = str(number(mark["tick"], 0, total, True))
        markers = meta.setdefault("markers", {})
        check(tick not in markers, f"Já há marcador no tick {tick}")
        markers[tick] = dict(description=label(mark["text"]),
                             colour=number(mark.get("color", 0xFFAA00), 0, 0xFFFFFF, True))
    for spec in specs:
        if isinstance(spec, dict) and isinstance(spec.get("follow"), dict):
            check(uuid.UUID(spec["follow"]["player"]) != uuid.UUID(meta["uuid"]),
                  "Use o UUID do jogador, não o da gravação")
    scenes = state.setdefault("scenes", [])
    if specs or not scenes:
        state["sceneIndex"] = len(scenes)
        scenes.extend(scene(s, total) for s in specs or [{"name": "Replay"}])
    state["usedByPaths"] = []
    meta["uuid"] = str(uuid.uuid4())


def read_replay(archive):
    names = set()
    size = 0
    for entry in archive.infolist():
        name = entry.filename
        parts = name.rstrip("/").split("/")
        check(name == entry.orig_filename and "\\" not in name and ":" not in name
              and all(p not in ("", ".", "..") for p in parts)
              and name.casefold() not in names, "Caminho ZIP inseguro ou duplicado")
        check(entry.compress_type in (0, 8) and not entry.flag_bits & 1,
              "Compressão incompatível ou entrada criptografada")
        names.add(name.casefold())
        size += entry.file_size
    check(size <= 128 << 30, "Limite de 128 GiB descompactados")
    with archive.open("metadata.json") as stream:
        meta = read_json(stream)
    uuid.UUID(meta["uuid"])
    check(isinstance(meta["name"], str), "Nome ausente")
    chunks = meta["chunks"]
    check(isinstance(chunks, dict) and chunks, "Sem chunks Flashback")
    ticks = 0
    for filename, chunk in chunks.items():
        check(archive.getinfo(filename).file_size > 0 and filename != "metadata.json",
              f"Chunk inválido: {filename}")
        ticks += number(chunk["duration"], 0, 2147483647, True)
    total = number(meta.get("total_ticks", ticks), 1, 2147483647, True)
    check(isinstance(meta.get("markers", {}), dict), "Marcadores inválidos")
    return meta, total, ticks


def summary(meta, total, ticks, state):
    return dict(name=meta["name"], uuid=meta["uuid"], version=meta.get("version_string"),
                ticks=total, seconds_at_1x=total / 20, chunks=len(meta["chunks"]),
                chunk_ticks=ticks, markers=meta.get("markers", {}),
                scenes=[dict(name=s["name"], start=s.get("exportStartTicks", -1),
                             end=s.get("exportEndTicks", -1),
                             tracks=[t["keyframeType"] for t in s["keyframeTracks"]])
                        for s in state.get("scenes", [])])


def save(source, meta, state, root):
    # Finish both files before exposing the ZIP to the replay browser.
    uid = meta["uuid"]
    replay = root / "replays" / f"cut-{uid}.zip"
    side = root / "editor_states" / f"{uid}.json"
    for folder in (replay.parent, side.parent):
        check(not folder.is_symlink() and folder.resolve().parent == root.resolve(),
              "Diretório de saída redirecionado")
        folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        data = Path(tmp) / "replay.tmp"
        config = Path(tmp) / "state.tmp"
        config.write_bytes(encode(state))
        with zipfile.ZipFile(data, "w", compression=8, compresslevel=1) as dst:
            for entry in source.infolist():
                if entry.filename == "metadata.json":
                    dst.writestr(entry.filename, encode(meta))
                elif entry.is_dir():
                    dst.writestr(entry.filename, b"")
                else:
                    with source.open(entry) as inp, dst.open(entry.filename, "w",
                            force_zip64=entry.file_size >= zipfile.ZIP64_LIMIT) as out:
                        shutil.copyfileobj(inp, out, 1024 * 1024)
        with zipfile.ZipFile(data) as result:
            check(result.testzip() is None, "Erro de CRC na saída")
            check(read_replay(result)[0] == meta, "Erro ao gravar metadados")
        # Hard links fail atomically if a destination already exists.
        os.link(config, side)
        try:
            os.link(data, replay)
        except BaseException:
            side.unlink()
            raise
    return dict(zip=str(replay), state=str(side))


def import_path(path, title):
    """Map ReplayMod path milliseconds to Flashback recording ticks."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z, z.open("timelines.json") as stream:
            timelines = read_json(stream)
    else:
        with path.open("rb") as stream:
            timelines = read_json(stream)
    if title is None:
        check(len(timelines) == 1, f"Selecione --timeline entre {list(timelines)}")
        title = next(iter(timelines))
    clock, cameras = {}, {}
    for lane in timelines[title]:
        for key in lane["keyframes"]:
            ms = number(key["time"], 0, 2**40, True)
            props = key["properties"]
            if "timestamp" in props:
                check(ms not in clock, "Tempo duplicado")
                clock[ms] = number(props["timestamp"], 0, 2**40, True)
            if "camera:position" in props or "camera:rotation" in props:
                check(ms not in cameras, "Câmera duplicada")
                yaw, pitch, roll = props["camera:rotation"]
                cameras[ms] = dict(position=props["camera:position"], yaw=yaw, pitch=pitch, roll=roll)
    check(len(cameras) >= 2, "São necessárias duas poses de câmera")
    times = sorted(clock)
    check(not times or len(times) >= 2, "Mapa de tempo incompleto")
    speeds = []
    for a, b in zip(times, times[1:]):
        check(clock[b] > clock[a], "Pausas e reversões exigem ajuste manual")
        speeds.append(dict(tick=round(clock[a]/50), value=(clock[b]-clock[a])/(b-a), curve="HOLD"))
    for ms, pose in cameras.items():
        timestamp = ms
        if times:
            check(times[0] <= ms <= times[-1], "Pose fora do mapa de tempo")
            i = max(1, bisect.bisect_left(times, ms))
            a, b = times[i-1:i+1]
            timestamp = clock[a] + (ms-a)*(clock[b]-clock[a])/(b-a)
        pose["tick"] = round(timestamp / 50)
    poses = [cameras[t] for t in sorted(cameras)]
    spec = dict(name=title or "ReplayMod", camera=poses, start=poses[0]["tick"], end=poses[-1]["tick"])
    if speeds:
        spec.update(start=speeds[0]["tick"], end=round(clock[times[-1]] / 50))
        spec["speed"] = speeds + [dict(speeds[-1], tick=spec["end"])]
    scene(spec, spec["end"])
    return {"scenes": [spec]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    imp = sub.add_parser("import-camera")
    imp.add_argument("source", type=Path)
    imp.add_argument("--timeline")
    imp.add_argument("--plan", required=True, type=Path)
    for cmd in ("inspect", "verify", "edit"):
        p = sub.add_parser(cmd)
        p.add_argument("source", type=Path)
        p.add_argument("--state", type=Path)
        if cmd == "edit":
            p.add_argument("plan", type=Path)
            group = p.add_mutually_exclusive_group(required=True)
            group.add_argument("--out", type=Path)
            group.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.cmd == "import-camera":
        plan = import_path(args.source, args.timeline)
        with args.plan.open("xb") as out:
            out.write(encode(plan))
        return dict(plan=str(args.plan), approximation="linear, 50 ms/tick")
    with zipfile.ZipFile(args.source) as archive:
        meta, total, ticks = read_replay(archive)
        path = args.state or args.source.parent.parent / "editor_states" / (str(uuid.UUID(meta["uuid"])) + ".json")
        state = {}
        if args.state or (args.source.parent.name == "replays" and path.is_file()):
            with path.open("rb") as stream:
                state = read_json(stream)
            check(isinstance(state.get("scenes"), list), "Estado sem cenas")
            summary(meta, total, ticks, state)
        if args.cmd == "verify":
            check(archive.testzip() is None, "CRC inválido")
        if args.cmd != "edit":
            return dict(summary(meta, total, ticks, state), crc_checked=args.cmd == "verify")
        with args.plan.open("rb") as stream:
            apply_plan(meta, state, read_json(stream), total)
        result = summary(meta, total, ticks, state)
        if not args.dry_run:
            result.update(save(archive, meta, state, args.out))
        return dict(result, dry_run=args.dry_run)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), indent=2))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError,
            EOFError, OverflowError, zipfile.BadZipFile) as error:
        sys.exit(f"Erro de arquivo ou plano: {error}")
