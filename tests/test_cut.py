import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid
import zipfile

PLUGIN = Path(__file__).resolve().parents[1] / "plugins/flashback-cut"


class Offline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "replays/teste.zip"
        self.source.parent.mkdir()
        self.uid = str(uuid.uuid4())
        with zipfile.ZipFile(self.source, "w") as z:
            z.writestr("metadata.json", json.dumps(dict(uuid=self.uid, name="A",
                       custom=True, chunks={"c.flashback": {"duration": 200}})))
            z.writestr("c.flashback", b"synthetic payload")
            z.writestr("extra/file", b"extra")
        self.plan = self.root / "plano.json"
        self.plan.write_bytes((PLUGIN / "example.json").read_bytes())
        self.out = self.root / "saida"

    def cli(self, *args, fail=False):
        result = subprocess.run([sys.executable, PLUGIN / "scripts/cut.py", *args],
                                capture_output=True)
        self.assertEqual(result.returncode, int(fail), result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)
        if not fail:
            return json.loads(result.stdout)

    def test_full(self):
        original = self.source.read_bytes()
        self.cli("edit", self.source, self.plan, "--dry-run")
        self.assertFalse(self.out.exists())
        result = self.cli("edit", self.source, self.plan, "--out", self.out)
        self.assertEqual(original, self.source.read_bytes())
        self.assertNotEqual(self.uid, result["uuid"])
        self.assertEqual(Path(result["state"]).stem, result["uuid"])
        with zipfile.ZipFile(result["zip"]) as z:
            self.assertEqual(z.read("c.flashback"), b"synthetic payload")
            self.assertEqual(z.read("extra/file"), b"extra")
            self.assertTrue(json.loads(z.read("metadata.json"))["custom"])
        check = self.cli("verify", result["zip"])
        self.assertTrue(check["crc_checked"])
        self.assertEqual(check["markers"]["40"]["description"], "Entrada")
        self.assertEqual(check["scenes"][0]["tracks"], ["CAMERA", "SPEED", "FOV", "TIME_OF_DAY"])
        state = json.loads(Path(result["state"]).read_bytes())
        tracks = state["scenes"][0]["keyframeTracks"]
        self.assertEqual(tracks[1]["keyframesByTick"]["60"]["tickrate"], 10)
        self.assertEqual(tracks[0]["keyframesByTick"]["0"]["position"], [10,70,10])

    def test_preserve(self):
        side = self.root / "editor_states" / (self.uid + ".json")
        side.parent.mkdir()
        side.write_text('{"extra":5,"scenes":[{"name":"A","keyframeTracks":[]}]}')
        result = self.cli("edit", self.source, self.plan, "--out", self.out)
        state = json.loads(Path(result["state"]).read_bytes())
        self.assertEqual(state["extra"], 5)
        self.assertEqual(state["sceneIndex"], 1)
        self.assertEqual(state["scenes"][0]["name"], "A")

    def test_invalid(self):
        for plan in [{"scenes":[{"name":"A","end":201}]},
                     {"scenes":[{"name":"A","speed":[{"tick":2,"value":1}]*2}]},
                     {"markers":[{"tick":2,"text":"A"}]*2},
                     {"name":"X","typo":2}]:
            self.plan.write_text(json.dumps(plan))
            self.cli("edit", self.source, self.plan, "--out", self.out, fail=True)
            self.assertFalse(self.out.exists())

    def test_follow(self):
        player = str(uuid.uuid4())
        spec = {"name":"POV","follow":{"player":player,"highlights":[
            {"start":40,"end":80},{"start":120,"end":160}]}}
        self.plan.write_text(json.dumps({"scenes":[spec]}))
        result = self.cli("edit", self.source, self.plan, "--out", self.out)
        state = json.loads(Path(result["state"]).read_bytes())
        track = state["scenes"][0]["keyframeTracks"][0]
        self.assertEqual(track["keyframeType"], "TRACK_ENTITY")
        frames = track["keyframesByTick"]
        self.assertEqual(list(frames), ["0","40","80","120","160","200"])
        self.assertEqual([k["bodyPart"] for k in frames.values()],
                         ["HEAD","BODY","HEAD","BODY","HEAD","HEAD"])
        self.assertTrue(all(k["target"] == player and k["interpolation_type"] == "HOLD"
                            for k in frames.values()))
        self.assertEqual(frames["40"]["viewOffset"], [0,0,4])

    def test_follow_validation(self):
        follow = {"player":str(uuid.uuid4())}
        for spec in [{"follow":{"player":self.uid}}, {"follow":{"player":"nick"}},
                     {"follow":follow,"camera":[{"tick":0,"yaw":0,"pitch":0,"position":[0,0,0]}]},
                     {"follow":dict(follow,highlights=[{"start":10,"end":30},{"start":20,"end":40}])},
                     {"follow":dict(follow,highlights=[{"start":100,"end":201}])}]:
            self.plan.write_text(json.dumps({"scenes":[dict(spec,name="A")]}))
            self.cli("edit", self.source, self.plan, "--dry-run", fail=True)

    def test_crc(self):
        self.source.write_bytes(self.source.read_bytes().replace(b"synthetic", b"Synthetic"))
        self.cli("verify", self.source, fail=True)
        self.cli("edit", self.source, self.plan, "--out", self.out, fail=True)
        self.assertFalse(list(self.out.rglob("*.zip")))

    def test_unsafe(self):
        with zipfile.ZipFile(self.source, "a") as z:
            z.writestr("../file", b"test")
        self.cli("inspect", self.source, fail=True)

    def test_import(self):
        src = self.root / "a.mcpr"
        poses = [{"time":ms,"properties":{"camera:position":[1,2,3],"camera:rotation":[4,5,6]}}
                 for ms in [0,1000,2000]]
        times = [{"time":ms,"properties":{"timestamp":1000+ms//2}} for ms in [0,2000]]
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("timelines.json", json.dumps({"A":[{"keyframes":poses},{"keyframes":times}]}))
        plan = self.root / "novo.json"
        self.cli("import-camera", src, "--plan", plan)
        spec = json.loads(plan.read_bytes())["scenes"][0]
        self.assertEqual(spec["camera"][1]["tick"], 30)
        self.assertEqual(spec["speed"][0]["value"], 0.5)
        self.cli("edit", self.source, plan, "--dry-run")
        self.cli("import-camera", src, "--plan", plan, fail=True)
        times[1]["properties"]["timestamp"] = 200
        src.write_text(json.dumps({"A":[{"keyframes":poses},{"keyframes":times}]}))
        self.cli("import-camera", src, "--plan", self.root / "reverse.json", fail=True)
