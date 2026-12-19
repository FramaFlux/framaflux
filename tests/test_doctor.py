from framaflux.doctor import Check, check_python


def test_python_check_is_ok() -> None:
    result = check_python()
    assert isinstance(result, Check)
    assert result.ok is True
    assert result.required is True


def test_check_is_frozen() -> None:
    check = Check("Test", True, "ok")
    try:
        check.ok = False  # type: ignore[misc]
    except Exception:
        pass
    else:
        raise AssertionError("Check should be immutable")
