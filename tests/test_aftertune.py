"""Tests con archivos de juguete en directorios temporales.

Sin red y sin descargas: el género viene de reglas locales o de un
detector inyectado. Ejecutar con:

    PYTHONPATH=src python3 -m unittest discover -s tests -v
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from aftertune import config as cfg_module
from aftertune import organizer
from aftertune.main import choose_usb, main
from aftertune.organizer import (
    apply_plan, build_plan, genre_dir, move_file, organize_folder,
    simplify_genre, undo_manifest,
)
from aftertune.utils import safe_name

CFG = {
    "extensions": [".mp3", ".flac"],
    "unknown_folder": "Unknown",
    "genre_map": {},
    "rules": {"bachata": "Bachata", "rock": "Rock"},
    "email": "",
}


def make(root: Path, rel: str, content: bytes = b"fake-audio") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    return p


def quiet(fn, *args, **kwargs):
    with redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class SafeNameTests(unittest.TestCase):
    def test_dotdot_neutralised(self):
        self.assertEqual(safe_name(".."), "Unknown")
        self.assertEqual(safe_name("."), "Unknown")
        self.assertEqual(safe_name("..."), "Unknown")
        self.assertEqual(safe_name(""), "Unknown")
        self.assertEqual(safe_name(None), "Unknown")

    def test_separators_removed(self):
        for raw in ("../etc", "..\\windows", "a/b", "Rock/Pop", "/abs"):
            name = safe_name(raw)
            self.assertNotIn("/", name)
            self.assertNotIn("\\", name)
            self.assertNotIn(name, (".", ".."))

    def test_normal_genre_kept(self):
        self.assertEqual(safe_name("Hip Hop"), "Hip Hop")
        self.assertEqual(safe_name("R&B"), "R&B")


class SimplifyGenreTests(unittest.TestCase):
    def test_microgeneros_electronicos_se_generalizan(self):
        for genre in ("Drone", "Lowercase", "Seapunk", "Vaporwave",
                      "Skweee", "Dark Ambient", "Future Bass", "IDM"):
            self.assertEqual(simplify_genre(genre, {}), "Electronica", genre)

    def test_lo_especifico_manda_sobre_lo_generico(self):
        self.assertEqual(simplify_genre("Drone Metal", {}), "Metal")
        self.assertEqual(simplify_genre("Noise Rock", {}), "Rock")
        self.assertEqual(simplify_genre("Latin Trap", {}), "Reggaeton")
        self.assertEqual(simplify_genre("Emo Rap", {}), "Hip Hop")
        self.assertEqual(simplify_genre("Electropop", {}), "Pop")
        self.assertEqual(simplify_genre("Minimalism", {}), "Classical")

    def test_generos_propios_se_respetan(self):
        for genre in ("Phonk", "Lofi", "Bachata", "Salsa", "Cumbia"):
            self.assertEqual(simplify_genre(genre, {}), genre)

    def test_mapa_del_usuario_manda(self):
        self.assertEqual(
            simplify_genre("Drone", {"Drone": "Ambient"}), "Ambient")


class MoveFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.dest = self.root / "lib"
        self.dest.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_move_file_basic(self):
        src = make(self.root, "in/song.mp3")
        target = move_file(src, "Rock", self.dest)
        self.assertEqual(target, self.dest.resolve() / "Rock" / "song.mp3")
        self.assertTrue(target.exists())
        self.assertFalse(src.exists())

    def test_move_file_idempotent_same_place(self):
        src = make(self.dest, "Rock/song.mp3")
        target = move_file(src, "Rock", self.dest)
        self.assertEqual(target.name, "song.mp3")  # no "song (1).mp3"
        self.assertTrue(src.exists())
        self.assertEqual(sorted(p.name for p in (self.dest / "Rock").iterdir()),
                         ["song.mp3"])

    def test_move_file_collision_renames_once(self):
        make(self.dest, "Rock/song.mp3", b"original")
        src = make(self.root, "in/song.mp3", b"nuevo")
        target = move_file(src, "Rock", self.dest)
        self.assertEqual(target.name, "song (1).mp3")
        self.assertEqual((self.dest / "Rock" / "song.mp3").read_bytes(), b"original")

    def test_genre_dotdot_does_not_escape(self):
        src = make(self.root, "in/evil.mp3")
        target = move_file(src, "..", self.dest)
        self.assertTrue(target.resolve().is_relative_to(self.dest.resolve()))
        self.assertEqual(target.parent.name, "Unknown")
        self.assertFalse((self.root / "evil.mp3").exists())

    def test_genre_with_separators_does_not_escape(self):
        for genre in ("../../fuera", "..\\..\\fuera", "/tmp/fuera"):
            src = make(self.root, "in/x.mp3")
            target = move_file(src, genre, self.dest)
            self.assertTrue(target.resolve().is_relative_to(self.dest.resolve()),
                            genre)
            self.assertEqual(target.parent.parent, self.dest.resolve())

    def test_genre_dir_contained(self):
        self.assertEqual(genre_dir(self.dest, ".."),
                         self.dest.resolve() / "Unknown")


class OrganizeFolderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.lib = self.root / "lib"
        self.lib.mkdir()
        # Sin red: MusicBrainz/iTunes desactivados en estos tests.
        patchers = [
            mock.patch.object(organizer, "genre_from_musicbrainz", return_value=None),
            mock.patch.object(organizer, "genre_from_itunes", return_value=None),
            mock.patch.object(organizer, "genre_from_tags", return_value=None),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def _seed(self):
        make(self.lib, "Artista/Album/tema bachata.mp3")
        make(self.lib, "suelto rock.flac")
        make(self.lib, "sin genero.mp3")
        make(self.lib, "notas.txt")  # no es audio: se ignora

    def test_dry_run_moves_nothing(self):
        self._seed()
        result = quiet(organize_folder, self.lib, self.lib, CFG, dry_run=True)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(len(result.plans), 3)
        self.assertEqual(result.moved, [])
        self.assertTrue((self.lib / "Artista/Album/tema bachata.mp3").exists())
        self.assertFalse((self.lib / "Bachata").exists())
        self.assertIsNone(result.manifest_path)

    def test_cancelled_confirmation_moves_nothing(self):
        self._seed()
        result = quiet(organize_folder, self.lib, self.lib, CFG,
                       confirm=lambda prompt: "n")
        self.assertTrue(result.cancelled)
        self.assertEqual(result.exit_code, 2)
        self.assertTrue((self.lib / "suelto rock.flac").exists())
        self.assertFalse((self.lib / "Rock").exists())

    def test_apply_with_yes_moves_and_writes_manifest(self):
        self._seed()
        result = quiet(organize_folder, self.lib, self.lib, CFG, assume_yes=True)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(len(result.moved), 3)
        self.assertTrue((self.lib / "Bachata/tema bachata.mp3").exists())
        self.assertTrue((self.lib / "Rock/suelto rock.flac").exists())
        self.assertTrue((self.lib / "Unknown/sin genero.mp3").exists())
        self.assertTrue((self.lib / "notas.txt").exists())
        self.assertIsNotNone(result.manifest_path)
        data = json.loads(result.manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(len(data["moves"]), 3)
        for move in data["moves"]:
            self.assertTrue(Path(move["target"]).exists())

    def test_rerun_is_idempotent(self):
        self._seed()
        quiet(organize_folder, self.lib, self.lib, CFG, assume_yes=True)
        result = quiet(organize_folder, self.lib, self.lib, CFG, assume_yes=True)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.moved, [])
        self.assertEqual(len(result.skipped), 3)
        names = sorted(p.name for p in self.lib.rglob("*.mp3"))
        self.assertFalse(any("(1)" in n for n in names), names)

    def test_undo_restores_original_layout(self):
        self._seed()
        result = quiet(organize_folder, self.lib, self.lib, CFG, assume_yes=True)
        undo = quiet(undo_manifest, result.manifest_path, assume_yes=True)
        self.assertEqual(undo.exit_code, 0)
        self.assertEqual(len(undo.moved), 3)
        self.assertTrue((self.lib / "Artista/Album/tema bachata.mp3").exists())
        self.assertTrue((self.lib / "suelto rock.flac").exists())
        self.assertFalse((self.lib / "Bachata/tema bachata.mp3").exists())
        data = json.loads(result.manifest_path.read_text(encoding="utf-8"))
        self.assertIsNotNone(data["undone_at"])

    def test_undo_never_overwrites(self):
        self._seed()
        result = quiet(organize_folder, self.lib, self.lib, CFG, assume_yes=True)
        make(self.lib, "suelto rock.flac", b"ocupado")  # origen reocupado
        undo = quiet(undo_manifest, result.manifest_path, assume_yes=True)
        self.assertEqual(undo.exit_code, 1)
        self.assertEqual(len(undo.errors), 1)
        self.assertEqual((self.lib / "suelto rock.flac").read_bytes(), b"ocupado")
        self.assertTrue((self.lib / "Rock/suelto rock.flac").exists())

    def test_one_error_does_not_abort_batch(self):
        make(self.lib, "uno rock.mp3")
        make(self.lib, "dos rock.mp3")
        plans = quiet(build_plan, self.lib, self.lib, CFG)
        # Un origen desaparece entre el plan y la aplicación.
        (self.lib / "uno rock.mp3").unlink()
        result = quiet(apply_plan, plans, self.lib, src=self.lib)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(len(result.moved), 1)
        self.assertTrue((self.lib / "Rock/dos rock.mp3").exists())
        data = json.loads(result.manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(len(data["moves"]), 1)
        self.assertEqual(len(data["errors"]), 1)

    def test_duplicate_names_in_plan_get_distinct_targets(self):
        make(self.lib, "a/tema rock.mp3", b"a")
        make(self.lib, "b/tema rock.mp3", b"b")
        result = quiet(organize_folder, self.lib, self.lib, CFG, assume_yes=True)
        self.assertEqual(result.exit_code, 0)
        targets = sorted(p.target.name for p in result.moved)
        self.assertEqual(targets, ["tema rock (1).mp3", "tema rock.mp3"])

    def test_missing_folder_is_error(self):
        result = quiet(organize_folder, self.root / "nope", self.lib, CFG,
                       assume_yes=True)
        self.assertEqual(result.exit_code, 1)


class UsbChoiceTests(unittest.TestCase):
    def test_single_usb_requires_confirmation(self):
        usb = [Path("/media/usb1")]
        self.assertIsNone(quiet(choose_usb, usb, input_fn=lambda p: "n"))
        self.assertIsNone(quiet(choose_usb, usb, input_fn=lambda p: ""))
        self.assertEqual(quiet(choose_usb, usb, input_fn=lambda p: "s"), usb[0])

    def test_multiple_usb_requires_choice(self):
        usb = [Path("/media/a"), Path("/media/b")]
        self.assertEqual(quiet(choose_usb, usb, input_fn=lambda p: "2"), usb[1])
        self.assertIsNone(quiet(choose_usb, usb, input_fn=lambda p: "0"))
        self.assertIsNone(quiet(choose_usb, usb, input_fn=lambda p: "basura"))

    def test_no_usb(self):
        self.assertIsNone(choose_usb([]))


class ConfigTests(unittest.TestCase):
    def test_remix_typo_fixed(self):
        self.assertIn("remix", cfg_module.DEFAULTS["rules"])
        self.assertNotIn("remerix", cfg_module.DEFAULTS["rules"])

    def test_load_expands_user(self):
        with tempfile.TemporaryDirectory() as td:
            fake_cfg = Path(td) / "config.json"
            fake_cfg.write_text(json.dumps({"music_dir": "~/Music"}),
                                encoding="utf-8")
            with mock.patch.object(cfg_module, "CONFIG_FILE", fake_cfg):
                cfg = cfg_module.load()
            self.assertEqual(cfg["music_dir"], str(Path.home() / "Music"))

    def test_check_dependencies_never_installs(self):
        # Sin yt-dlp/mutagen en el entorno de test debe informar, no instalar:
        # si intentara subprocess, este mock lo delataría.
        with mock.patch("subprocess.run",
                        side_effect=AssertionError("no debe ejecutar nada")):
            with redirect_stdout(io.StringIO()):
                cfg_module.check_dependencies()


class CliTests(unittest.TestCase):
    def test_cli_organize_dry_run_and_yes_and_undo(self):
        with tempfile.TemporaryDirectory() as td:
            lib = Path(td) / "lib"
            lib.mkdir()
            make(lib, "tema bachata.mp3")
            with mock.patch.object(organizer, "genre_from_musicbrainz",
                                   return_value=None), \
                 mock.patch.object(organizer, "genre_from_itunes",
                                   return_value=None), \
                 mock.patch.object(organizer, "genre_from_tags",
                                   return_value=None):
                code = quiet(main, ["--organize", str(lib), "--dry-run"])
                self.assertEqual(code, 0)
                self.assertTrue((lib / "tema bachata.mp3").exists())

                code = quiet(main, ["--organize", str(lib), "--yes"])
                self.assertEqual(code, 0)
                self.assertTrue((lib / "Bachata/tema bachata.mp3").exists())

                manifests = list((lib / ".aftertune-manifests").glob("*.json"))
                self.assertEqual(len(manifests), 1)
                code = quiet(main, ["--undo", str(manifests[0]), "--yes"])
                self.assertEqual(code, 0)
                self.assertTrue((lib / "tema bachata.mp3").exists())


if __name__ == "__main__":
    unittest.main()
