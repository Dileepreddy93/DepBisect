import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from depbisect.__main__ import main
from depbisect.wheelhouse import inventory

try:
    import packaging
except ImportError:
    packaging = None


@unittest.skipUnless(packaging, "wheelhouse inventory uses the optional packaging extra")
class WheelhouseInventoryTests(unittest.TestCase):
    def test_filename_matching_and_invalid_artifacts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for filename in ("my_package-1.0-py3-none-any.whl", "my_package-2.0-py3-none-any.whl",
                             "my_package-2.0-cp312-cp312-win_amd64.whl", "bad.whl",
                             "other-1.2-xx.whl", "missing-3-py3-none-any.WHL", "archive.tar.gz"):
                (root / filename).touch()
            (root / "fake-1.0-py3-none-any.whl").mkdir()
            result = inventory({"My.Package": "v1.0.0", "missing": "3"}, {"my-package": "2", "missing": "3.0"}, root)
            self.assertEqual([(x["name"], x["snapshots"]) for x in result["missing"]],
                             [("missing", ["good", "bad"])])
            self.assertEqual(len(result["required"]), 3)
            self.assertEqual([len(x["wheels"]) for x in result["required"]], [0, 1, 2])
            self.assertEqual(result["ignored_wheel_filenames"],
                             ["bad.whl", "fake-1.0-py3-none-any.whl", "missing-3-py3-none-any.WHL", "other-1.2-xx.whl"])

    def test_cli_static_no_execution_and_return_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            good, bad, wheels = root / "good.txt", root / "bad.txt", root / "wheels"
            good.write_text("demo-lib==1.0\n")
            bad.write_text("demo_lib==2.0\n")
            wheels.mkdir()
            (wheels / "demo_lib-1.0-py3-none-any.whl").touch()
            base = ["check-wheelhouse", str(good), str(bad), "--wheelhouse", str(wheels), "--json"]
            with patch("depbisect.__main__.Runner") as runner, contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(base), 1)
            runner.assert_not_called()
            report = json.loads(output.getvalue())
            self.assertEqual(report["missing"][0]["snapshots"], ["bad"])
            self.assertIn("compatibility", report["note"])
            (wheels / "demo_lib-2.0-py3-none-any.whl").touch()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(base), 0)

    def test_stdin_inventory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            bad = root / "bad.txt"
            bad.write_text("package==1\n")
            (root / "package-1-py3-none-any.whl").touch()
            stream = io.TextIOWrapper(io.BytesIO(b"package==1.0\n"))
            with patch("sys.stdin", stream), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(["check-wheelhouse", "-", str(bad), "--input-format", "flat",
                                       "--wheelhouse", folder, "--json"]), 0)
            self.assertEqual(json.loads(out.getvalue())["missing"], [])

    @unittest.skipUnless(__import__("sys").version_info >= (3, 11), "uv TOML support requires 3.11")
    def test_uv_snapshots(self):
        fixture = Path(__file__).parent / "fixtures"
        with tempfile.TemporaryDirectory() as folder:
            wheels = Path(folder)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["check-wheelhouse", str(fixture / "good.uv.lock"),
                             str(fixture / "bad.uv.lock"), "--wheelhouse", folder, "--json"])
            self.assertEqual(code, 1)
            report = json.loads(out.getvalue())
            self.assertTrue(any(entry["name"] == "idna" for entry in report["missing"]))
            self.assertGreater(len(report["missing"]), 1)

    def test_host_tags_distinguish_incompatible_and_missing_pins(self):
        from packaging.tags import Tag

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for filename in ("plain-1-py3-none-any.whl", "multi-1-py2.py3-none-any.whl",
                             "native-1-cp312-cp312-win_amd64.whl", "native-1-cp311-cp311-win_amd64.whl",
                             "foreign-1-cp312-cp312-manylinux_2_17_x86_64.whl"):
                (root / filename).touch()
            pins = dict.fromkeys(("plain", "multi", "native", "foreign", "absent"), "1")
            tags = [Tag("py3", "none", "any"), Tag("cp312", "cp312", "win_amd64")]
            with patch("packaging.tags.sys_tags", return_value=iter(tags)):
                result = inventory(pins, pins, root, check_tags=True)
            self.assertEqual([x["name"] for x in result["missing"]], ["absent"])
            self.assertEqual([x["name"] for x in result["incompatible"]], ["foreign"])
            by_name = {x["name"]: x for x in result["required"]}
            self.assertEqual(by_name["native"]["compatible_wheels"], ["native-1-cp312-cp312-win_amd64.whl"])
            self.assertEqual(by_name["multi"]["compatible_wheels"], ["multi-1-py2.py3-none-any.whl"])
            self.assertEqual(len(by_name["native"]["wheels"]), 2)

    def test_check_tags_is_opt_in_and_changes_exit_status(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pins = root / "pins.txt"
            pins.write_text("demo==1\n")
            (root / "demo-1-py2-none-any.whl").touch()
            args = ["check-wheelhouse", str(pins), str(pins), "--wheelhouse", folder]
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(args + ["--json"]), 0)
            self.assertNotIn("incompatible", json.loads(out.getvalue()))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(args + ["--check-tags"]), 1)
            self.assertIn("Incompatible: demo==1", out.getvalue())
            (root / "demo-1-py3-none-any.whl").touch()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(args + ["--check-tags", "--json"]), 0)
            self.assertEqual(json.loads(out.getvalue())["incompatible"], [])
