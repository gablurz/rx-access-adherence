from saa import __version__, config


def test_version() -> None:
    assert __version__ == "0.1.0"


def test_layer_dirs_order() -> None:
    names = [p.name for p in config.layer_dirs()]
    assert names == ["raw", "bronze", "silver", "gold"]


def test_thresholds_sane() -> None:
    assert config.MIN_PERSONS_PER_CLASS >= 100
    assert config.MIN_CELL_SIZE_FOR_EXPORT >= 11
    assert 0 < config.PDC_THRESHOLD < 1
