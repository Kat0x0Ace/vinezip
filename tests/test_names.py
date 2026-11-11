import unittest

from vinezip.archive import Entry
from vinezip.names import plan_names


def infos(*names: str) -> list[Entry]:
    return [Entry(n, "dir" if n.endswith("/") else "file", 0, None, True) for n in names]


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
        entry = Entry("café.txt", "file", 0, None, utf8_flagged=False)
        self.assertEqual(plan_names([entry]).legacy_encoding, ["café.txt"])

    def test_undecodable_bytes_are_replaced(self):
        name = "bad\udce9name.txt"  # how tarfile represents a byte that wasn't valid UTF-8
        self.assertEqual(targets(name), ["bad_name.txt"])


class TarStyleNames(unittest.TestCase):
    def test_dot_slash_prefix_is_ignored(self):
        self.assertEqual(targets("./docs/a.md", "docs/b.md"), ["docs/a.md", "docs/b.md"])

    def test_archive_root_folder_is_not_an_error(self):
        plan = plan_names([Entry("./", "dir", 0, None, True), Entry("./a.md", "file", 0, None, True)])
        self.assertEqual(plan.blocked, [])
        self.assertEqual(plan.targets, [None, ("a.md",)])

    def test_links_are_skipped_not_created(self):
        plan = plan_names([Entry("link", "symlink", 0, None, True), Entry("hard", "hardlink", 0, None, True),
                           Entry("dev", "other", 0, None, True)])
        self.assertEqual(plan.targets, [None, None, None])
        self.assertEqual(len(plan.skipped_links), 3)
        self.assertEqual(plan.blocked, [])


if __name__ == "__main__":
    unittest.main()
