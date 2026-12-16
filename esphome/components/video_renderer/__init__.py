# From https://github.com/n-IA-hane/esphome-video-renderer
# If my work has helped you, please consider a donation.
# Your support helps me maintain this project and build new ones.
# https://github.com/sponsors/n-IA-hane

"""Protocol-neutral encoded-frame renderer interfaces and codec dependencies."""

import os
from pathlib import Path

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome import git
from esphome.components import esp32
from esphome.core import CORE, EsphomeError

CODEOWNERS = ["@n-IA-hane"]
CONFIG_SCHEMA = cv.All(cv.require_esphome_version(2026, 12, 0), cv.Schema({}))
ns = cg.esphome_ns.namespace("video_renderer")
EncodedFrameRenderer = ns.class_("EncodedFrameRenderer")


def add_h264_component():
    """Register one encoder/decoder dependency for the whole configuration."""
    if "video_renderer_h264_repository" in CORE.data:
        return
    if local := os.environ.get("ESPHOME_ESP_H264_SOURCE"):
        repository = Path(local).expanduser().resolve()
        if not (repository / "esp_h264" / "idf_component.yml").is_file():
            raise EsphomeError(
                "ESPHOME_ESP_H264_SOURCE must point to an esp-h264-component "
                "checkout containing esp_h264/idf_component.yml"
            )
    else:
        repository, _ = git.clone_or_update(
            url="https://github.com/n-IA-hane/esp-h264-component.git",
            ref="176cda67716c24deef0e76e4451048981e154bd4",
            refresh=None, domain="idf_components",
        )
    esp32.add_idf_component(name="espressif/esp_h264", path=str(repository / "esp_h264"))
    CORE.data["video_renderer_h264_repository"] = repository
