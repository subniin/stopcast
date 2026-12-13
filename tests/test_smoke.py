"""Placeholder test to confirm the CI pipeline runs end-to-end."""

import stopcast


def test_package_importable() -> None:
    assert stopcast is not None
