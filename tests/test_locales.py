"""Bundled locale catalogs must be valid, complete and fully translated."""

from __future__ import annotations

import json

import pytest

from config import paths

LANGUAGES = ("en", "fr", "ar")


@pytest.fixture(scope="module")
def catalogs():
    result = {}
    for code in LANGUAGES:
        path = paths.locale_dir() / f"{code}.json"
        assert path.exists(), f"missing locale catalog: {path}"
        result[code] = json.loads(path.read_text(encoding="utf-8"))
    return result


def test_catalogs_share_the_same_keys(catalogs):
    baseline = set(catalogs["en"])
    assert baseline
    for code, catalog in catalogs.items():
        missing = baseline - set(catalog)
        extra = set(catalog) - baseline
        assert not missing, f"{code} is missing keys: {sorted(missing)[:5]}"
        assert not extra, f"{code} has unknown keys: {sorted(extra)[:5]}"


def test_catalog_values_are_non_empty_strings(catalogs):
    for code, catalog in catalogs.items():
        for key, value in catalog.items():
            assert isinstance(value, str) and value.strip(), f"{code}:{key} is empty"


def test_simulation_and_navigation_keys_exist(catalogs):
    required = {"nav.simulation", "simulation.start", "simulation.report_title"}
    for code, catalog in catalogs.items():
        assert required <= set(catalog), f"{code} lacks {required - set(catalog)}"
