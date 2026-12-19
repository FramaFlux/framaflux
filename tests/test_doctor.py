from dataclasses import FrozenInstanceError

import pytest

from framaflux.doctor import Check, check_python


def test_python_check_is_ok() -> None:
    result = check_python()
    assert isinstance(result, Check)
    assert result.ok is True
    assert result.required is True


def test_check_is_frozen() -> None:
    check = Check("Test", True, "ok")
    with pytest.raises(FrozenInstanceError):
        check.ok = False  # type: ignore[misc]
