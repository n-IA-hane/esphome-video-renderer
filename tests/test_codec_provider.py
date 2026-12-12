"""Both producer and renderer call the same dependency owner."""

from pathlib import Path
import runpy

import pytest
from esphome import git
from esphome.components import esp32
from esphome.core import CORE, EsphomeError


MODULE = Path(__file__).parents[1] / "esphome/components/video_renderer/__init__.py"


@pytest.mark.parametrize("local", [False, True])
def test_codec_provider_is_registered_once(monkeypatch, tmp_path, local):
    resolve = runpy.run_path(str(MODULE))["add_h264_component"]
    monkeypatch.setattr(CORE, "data", {})
    component = tmp_path / "esp_h264"
    component.mkdir()
    (component / "idf_component.yml").write_text('version: "1.5.1"\n')
    if local:
        monkeypatch.setenv("ESPHOME_ESP_H264_SOURCE", str(tmp_path))
    else:
        monkeypatch.delenv("ESPHOME_ESP_H264_SOURCE", raising=False)
    fetches, components = [], []

    def clone(**kwargs):
        fetches.append(kwargs)
        return tmp_path, None

    monkeypatch.setattr(git, "clone_or_update", clone)
    monkeypatch.setattr(esp32, "add_idf_component", lambda **args: components.append(args))
    resolve()
    resolve()
    assert components == [{"name": "espressif/esp_h264", "path": str(component)}]
    if local:
        assert not fetches
    else:
        assert len(fetches) == 1
        assert fetches[0]["url"] == "https://github.com/n-IA-hane/esp-h264-component.git"
        assert fetches[0]["ref"] == "176cda67716c24deef0e76e4451048981e154bd4"


def test_bad_local_source_fails_before_network_or_registration(monkeypatch, tmp_path):
    resolve = runpy.run_path(str(MODULE))["add_h264_component"]
    monkeypatch.setattr(CORE, "data", {})
    monkeypatch.setenv("ESPHOME_ESP_H264_SOURCE", str(tmp_path))
    monkeypatch.setattr(git, "clone_or_update", lambda **kw: pytest.fail("unexpected fetch"))
    monkeypatch.setattr(esp32, "add_idf_component", lambda **kw: pytest.fail("unexpected registration"))
    with pytest.raises(EsphomeError, match="esp_h264/idf_component.yml"):
        resolve()
