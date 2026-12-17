"""The offline reviewer must not carry local Cargo and checkout paths."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "app" / "build_reviewer.py"
SPEC = spec_from_file_location("build_reviewer", SCRIPT)
build = module_from_spec(SPEC)
SPEC.loader.exec_module(build)


class BrowserBuildTests(unittest.TestCase):
    def test_nested_cache_paths_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix="review source ") as folder:
            source = Path(folder).resolve()
            cargo = source / "cargo cache"
            self.assertEqual(
                build.mappings(source, cargo),
                [(str(source), "/source"), (str(cargo), "/cargo")],
            )

    def test_linked_cache_has_both_rules(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            cache = base / "actual"
            cache.mkdir()
            link = base / "linked"
            try:
                link.symlink_to(cache, target_is_directory=True)
            except OSError as error:
                self.skipTest(str(error))
            roots = dict(build.mappings(base / "src", link))
            self.assertEqual(roots[str(link)], "/cargo")
            self.assertEqual(roots[str(cache)], "/cargo")

    def test_rejects_argument_separators(self):
        for separator in ("\x1f", "\n", "\r"):
            with self.subTest(separator=separator), self.assertRaises(ValueError):
                build.mappings(Path("src"), Path("dir" + separator + "option"))

    def test_rejects_replaced_or_missing_reviewer(self):
        page = 'const WASM_BASE64 = "AGFzbQ==";\n'
        build.embedded_module(page, b"\0asm")
        for bad in ("", page * 2, page.replace("AGFz", "AAAz"),
                    page.replace("==", ""), page.replace("==", "*=")):
            with self.subTest(page=bad), self.assertRaises(ValueError):
                build.embedded_module(bad, b"\0asm")

    def test_windows_paths_ignore_case_and_separators(self):
        with self.assertRaises(ValueError):
            build.check_paths(b"c:/Users/BUILDER\\project", [r"C:\Users\builder"])

    def test_build_paths_are_removed(self):
        for prefix in ("/home/builder", r"C:\Users\builder", "D:/cargo dir"):
            for separator in ("/", "\\"):
                with self.subTest(prefix=prefix, sep=separator), self.assertRaises(ValueError):
                    build.check_paths((prefix + separator + "src").encode(), [prefix])
            build.check_paths(b"/source/src/lib.rs /cargo/registry", [prefix])


if __name__ == "__main__":
    unittest.main()
