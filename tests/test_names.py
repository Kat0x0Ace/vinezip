import unittest
import zipfile

from vinezip.names import plan_names


def infos(*names: str) -> list[zipfile.ZipInfo]:
    result = []
    for n in names:
        info = zipfile.ZipInfo(n)
        info.flag_bits |= 0x800
        result.append(info)
    return result


def targets(*names: str) -> list[str | None]:
    plan = plan_names(infos(*names))
    return [None if t is None else "/".join(t) for t in plan.targets]


class CaseCollisions(unittest.TestCase):
    def test_folders_differing_by_case_stay_separate(self):
        got = targets("demo-app/app.py", "Demo-App/app.py", "Demo-App/b.py", "demo-app/c.py")
        self.assertEqual(got, [
            "demo-app/app.py",
            "Demo-App (case-collision 2)/app.py",
            "Demo-App (case-collision 2)/b.py",
            "demo-app/c.py",
        ])

    def test_files_differing_by_case_keep_extension(self):
        self.assertEqual(targets("README.md", "readme.md"), ["README.md", "readme (case-collision 2).md"])

    def test_three_way_collision(self):
        self.assertEqual(targets("a.txt", "A.txt", "A.TXT"),
                         ["a.txt", "A (case-collision 2).txt", "A (case-collision 3).TXT"])

    def test_exact_duplicate_entries(self):
        self.assertEqual(targets("a.txt", "a.txt"), ["a.txt", "a (duplicate 2).txt"])

    def test_names_that_collide_only_after_sanitizing(self):
        got = targets("a:b.txt", "a_b.txt")
        self.assertEqual(len(set(got)), 2)

    def test_directory_entry_then_files(self):
        self.assertEqual(targets("docs/", "docs/x.md"), ["docs", "docs/x.md"])


class UnsafeNames(unittest.TestCase):
    def test_escape_attempts_are_blocked(self):
        bad = ["../evil.txt", "/etc/passwd", "C:/Windows/x.dll", "a/../../b.txt", "..\\evil.txt", "\\\\server\\x"]
        plan = plan_names(infos(*bad))
        self.assertEqual(plan.targets, [None] * len(bad))
        self.assertEqual(len(plan.blocked), len(bad))


class Sanitizing(unittest.TestCase):
    def test_windows_illegal_names(self):
        self.assertEqual(targets("what?.md", "CON.txt", "trail. ", "x|y"),
                         ["what_.md", "_CON.txt", "trail_", "x_y"])

    def test_emoji_and_zwj_left_untouched(self):
        name = "📚 Reading/🧑🏻‍💻 Coding/🫆 note.md"
        plan = plan_names(infos(name))
        self.assertEqual("/".join(plan.targets[0]), name)
        self.assertEqual(plan.renamed, [])

    def test_legacy_encoding_is_flagged(self):
        info = zipfile.ZipInfo("café.txt")
        info.flag_bits = 0  # not marked UTF-8
        self.assertEqual(plan_names([info]).legacy_encoding, ["café.txt"])


if __name__ == "__main__":
    unittest.main()
