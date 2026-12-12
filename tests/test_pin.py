import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("pin_image", Path(__file__).resolve().parents[1] / "targets/pin_image.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PinTests(unittest.TestCase):
    def test_update_preserves_other_services_and_mode(self):
        old = "sha256:" + "1" * 64
        new = "sha256:" + "2" * 64
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "compose.yaml"
            source = f"    image: registry/service@{old}\n    image: registry/other@{old}\n"
            path.write_text(source)
            path.chmod(0o600)
            module.pin(path, "registry/service", new)
            self.assertEqual(path.read_text(), source.replace(old, new, 1))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(ValueError):
                module.pin(path, "registry/missing", new)
