"""Smoke tests for the project skeleton (T01).

These tests only prove that the content-toolchain package is importable
and that the interpreter meets the declared minimum. Real tests arrive
with the tasks that add behaviour.
"""

import sys
import unittest

import scripts


class SkeletonSmokeTest(unittest.TestCase):
    """The project skeleton must be importable and runnable."""

    def test_scripts_package_imports(self) -> None:
        self.assertIsNotNone(scripts.__doc__)

    def test_python_version_supported(self) -> None:
        self.assertGreaterEqual(sys.version_info, (3, 11))


if __name__ == "__main__":
    unittest.main()
