import sys

import mkb_core


def test_runtime_and_package_version() -> None:
    assert sys.version_info[:2] == (3, 12)
    assert mkb_core.__version__ == "0.1.0"
