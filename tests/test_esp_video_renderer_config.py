"""Validate independent and VoIP-connected software rendering with ESPHome."""

import os
import re
import textwrap
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]

BASE = """
esphome:
  name: jpeg-renderer-test
  build_path: BUILD_PATH
  on_boot:
    priority: -100
    then:
      - esp_video_renderer.start: renderer
esp32:
  board: esp32-s3-devkitc-1
  variant: esp32s3
  framework:
    type: esp-idf
psram:
  mode: octal
  speed: 80MHz
logger:
external_components:
  - source: SOURCE
    components: [video_renderer, esp_video_renderer]VOIP_SOURCE
spi:
  clk_pin: GPIO4
  mosi_pin: GPIO2
display:
  - platform: mipi_spi
    id: lcd
    model: ST7789V
    cs_pin: GPIO5
    dc_pin: GPIO6
    reset_pin: GPIO7
    dimensions:
      width: 240
      height: 320
    auto_clear_enabled: false
lvgl:
  rotation: 90
  on_boot:
    - lambda: id(renderer).attach_video_container(id(video_surface));
  pages:
    - id: video_page
      widgets:
        - obj:
            id: video_surface
            width: 320
            height: 240
esp_video_renderer:
  id: renderer
RENDERER
"""


def generate(tmp_path, extra="", renderer="", components="", new_jpeg=False):
    text = BASE.replace("source: SOURCE", "source: " + str(ROOT / "esphome/components"))
    text = text.replace("BUILD_PATH", str(tmp_path / "build"))
    if new_jpeg:
        text = text.replace("  name: jpeg-renderer-test", "  name: jpeg-renderer-test\n  build_flags: [-DUSE_ESP_VIDEO_RENDERER_NEW_JPEG]")
    voip_source = ""
    if components:
        dependency = os.environ.get("VOIP_STACK_SOURCE")
        if not dependency:
            pytest.skip("Set VOIP_STACK_SOURCE to a real esphome-voip-stack checkout")
        source = Path(dependency).resolve() / "esphome/components"
        assert (source / "voip_stack/__init__.py").is_file()
        voip_source = f"\n  - source: {source}\n    components: [voip_stack]"
    text = text.replace("VOIP_SOURCE", voip_source).replace("\nRENDERER\n", f"\n{renderer}\n") + extra
    config = tmp_path / "renderer.yaml"
    config.write_text(text)
    result = subprocess.run([
        os.environ.get("ESPHOME_PYTHON", sys.executable), "-m", "esphome",
        "compile", str(config), "--only-generate",
    ], capture_output=True, text=True, timeout=90)
    return result


def test_renderer_standalone_has_no_sip_dependency(tmp_path):
    result = generate(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    code = next(tmp_path.rglob("main.cpp")).read_text()
    defines = next(tmp_path.rglob("defines.h")).read_text()
    assert "esp_video_renderer::EspVideoRenderer();" in code
    assert "voip_stack::VoipStack" not in code
    assert "USE_ESP_VIDEO_RENDERER_VOIP" not in defines
    assert "USE_ESP_VIDEO_RENDERER_FRAME_TIMEOUT" not in defines
    assert "renderer->set_frame_timeout(" not in code
    assert "renderer->set_max_decode_width(" not in code
    assert "renderer->set_max_decode_height(" not in code
    assert not list(tmp_path.rglob("sip_transport.cpp"))
    manifest = yaml.safe_load(next(tmp_path.rglob("idf_component.yml")).read_text())
    assert manifest["dependencies"]["espressif/esp_jpeg"]["version"] == "1.3.2"
    assert manifest["dependencies"]["espressif/esp_new_jpeg"]["version"] == "1.0.2"
    assert "-DUSE_ESP_VIDEO_RENDERER_NEW_JPEG" in (tmp_path / "build/CMakeLists.txt").read_text()


def test_s3_legacy_build_flag_still_works(tmp_path):
    result = generate(tmp_path, new_jpeg=True)
    assert result.returncode == 0, result.stdout + result.stderr
    manifest = yaml.safe_load(next(tmp_path.rglob("idf_component.yml")).read_text())
    assert manifest["dependencies"]["espressif/esp_jpeg"]["version"] == "1.3.2"
    assert manifest["dependencies"]["espressif/esp_new_jpeg"]["version"] == "1.0.2"
    assert next(tmp_path.rglob("s3_jpeg.h")).is_file()
    assert "-DUSE_ESP_VIDEO_RENDERER_NEW_JPEG" in (tmp_path / "build/CMakeLists.txt").read_text()


@pytest.mark.parametrize("legacy_flag", [False, True])
def test_p4_software_renderer_keeps_standard_decoder(tmp_path, monkeypatch, legacy_flag):
    profile = BASE.replace("esp32-s3-devkitc-1", "esp32-p4-evboard").replace("esp32s3", "esp32p4")
    profile = profile.replace("mode: octal", "mode: hex").replace("speed: 80MHz", "speed: 200MHz")
    monkeypatch.setitem(globals(), "BASE", profile)
    result = generate(tmp_path, new_jpeg=legacy_flag)
    if legacy_flag:
        assert result.returncode != 0
        assert "esp_new_jpeg renderer requires ESP32-S3" in result.stdout + result.stderr
        return
    assert result.returncode == 0, result.stdout + result.stderr
    manifest = yaml.safe_load(next(tmp_path.rglob("idf_component.yml")).read_text())
    assert "espressif/esp_new_jpeg" not in manifest["dependencies"]
    assert "espressif/esp_jpeg" in manifest["dependencies"]
    assert "USE_ESP_VIDEO_RENDERER_NEW_JPEG" not in (tmp_path / "build/CMakeLists.txt").read_text()


def test_explicit_decode_input_preserves_small_output_surfaces(tmp_path):
    result = generate(tmp_path, renderer="  max_decode_width: 800\n  max_decode_height: 800\n")
    assert result.returncode == 0, result.stdout + result.stderr
    code = next(tmp_path.rglob("main.cpp")).read_text()
    for call in ("renderer->set_width(320)", "renderer->set_height(240)",
                 "renderer->set_max_decode_width(800)", "renderer->set_max_decode_height(800)"):
        assert call in code


@pytest.mark.parametrize("setting", [
    "  max_decode_width: 801\n",
    "  max_decode_width: 1288\n",
    "  max_decode_height: 968\n",
    "  width: 640\n  height: 480\n  max_decode_width: 1280\n  max_decode_height: 1280\n",
    "  width: 64\n  max_decode_width: 264\n",
])
def test_decode_input_rejects_limits_beyond_native_reduction(tmp_path, setting):
    result = generate(tmp_path, renderer=setting)
    assert result.returncode != 0
    assert "max_decode_" in result.stdout + result.stderr or "JPEG input" in result.stdout + result.stderr


def test_renderer_voip_sink_is_automatic(tmp_path):
    result = generate(tmp_path, """
wifi:
  ssid: test-network
  password: test-password
i2s_audio:
  i2s_bclk_pin: GPIO9
  i2s_lrclk_pin: GPIO10
microphone:
  - platform: i2s_audio
    id: mic
    adc_type: external
    i2s_din_pin: GPIO11
    sample_rate: 16000
    bits_per_sample: 16bit
voip_stack:
  id: phone
  microphone_source:
    microphone: mic
  audio:
    codecs:
      - codec: pcm
        tx:
          - sample_rate: 16000
            pcm_format: s16le
            channels: 1
            frame_ms: 20
          - sample_rate: 16000
            pcm_format: s16le
            channels: 1
            frame_ms: 10
  video:
    codec: jpeg
    sink: renderer
    width: 320
    height: 240
    framerate: 2
""", "", ", voip_stack")
    assert result.returncode == 0, result.stdout + result.stderr
    code = next(tmp_path.rglob("main.cpp")).read_text()
    assert "voip_stack::S3RendererVideoSink(renderer);" in code
    assert re.search(r"phone->set_video_sink\([A-Za-z_][A-Za-z_0-9]*\)", code)
    defines = next(tmp_path.rglob("defines.h")).read_text()
    assert "USE_ESPHOME_VOIP_STACK_MIC" in defines
    assert "USE_ESPHOME_VOIP_STACK_SPEAKER" not in defines
    assert "phone->set_rx_audio_format(" not in code


@pytest.mark.parametrize("setting", ["  width: 319\n", "  width: 640\n  height: 640\n"])
def test_invalid_geometry_is_rejected_before_build(tmp_path, setting):
    result = generate(tmp_path, renderer=setting)
    assert result.returncode != 0
    assert "multiple of 8" in result.stdout or "at most 640x480" in result.stdout


@pytest.mark.parametrize("framerate", [1, 30, 60])
def test_renderer_codegen_accepts_explicit_native_framerate_envelope(tmp_path, framerate):
    result = generate(tmp_path, renderer=f"  framerate: {framerate}\n")
    assert result.returncode == 0, result.stdout + result.stderr
    code = next(tmp_path.rglob("main.cpp")).read_text()
    assert f"set_framerate({framerate})" in code


@pytest.mark.parametrize("framerate", [0, 61])
def test_renderer_rejects_framerate_outside_native_envelope(tmp_path, framerate):
    result = generate(tmp_path, renderer=f"  framerate: {framerate}\n")
    assert result.returncode != 0
    assert "framerate" in result.stdout + result.stderr


@pytest.mark.parametrize("period, milliseconds", [("3s", 3000), ("250ms", 250), ("0s", 0)])
def test_optional_frame_timeout_codegen(tmp_path, period, milliseconds):
    result = generate(tmp_path, renderer=f"  frame_timeout: {period}\n")
    assert result.returncode == 0, result.stdout + result.stderr
    code = next(tmp_path.rglob("main.cpp")).read_text()
    defines = next(tmp_path.rglob("defines.h")).read_text()
    assert ("USE_ESP_VIDEO_RENDERER_FRAME_TIMEOUT" in defines) == bool(milliseconds)
    if milliseconds:
        assert f"renderer->set_frame_timeout({milliseconds})" in code
    else:
        assert "renderer->set_frame_timeout(" not in code


@pytest.mark.parametrize("period", ["-1s", "1us", "2147483648ms"])
def test_invalid_frame_timeout(tmp_path, period):
    result = generate(tmp_path, renderer=f"  frame_timeout: {period}\n")
    assert result.returncode != 0
    assert "frame_timeout" in result.stdout + result.stderr


def test_renderer_codegen_applies_explicit_task_and_memory_choices(tmp_path):
    result = generate(tmp_path, renderer="""  task_core: 1
  task_priority: 7
  task_stack_size: 12kB
  task_stack_in_psram: false
  buffer_in_psram: false
""")
    assert result.returncode == 0, result.stdout + result.stderr
    code = next(tmp_path.rglob("main.cpp")).read_text()
    for call in ("set_task_core(1)", "set_task_priority(7)", "set_task_stack_size(12000)",
                 "set_task_stack_in_psram(false)", "set_buffer_in_psram(false)"):
        assert call in code


@pytest.mark.parametrize("setting", ["  task_core: 2\n", "  task_priority: 25\n", "  task_stack_size: 8193\n"])
def test_renderer_rejects_invalid_task_geometry(tmp_path, setting):
    result = generate(tmp_path, renderer=setting)
    assert result.returncode != 0


def test_renderer_requires_declared_psram_for_external_placement(tmp_path, monkeypatch):
    monkeypatch.setitem(globals(), "BASE", BASE.replace("psram:\n  mode: octal\n  speed: 80MHz\n", ""))
    result = generate(tmp_path)
    assert result.returncode != 0
    assert "PSRAM placement requires" in result.stdout + result.stderr
    result = generate(tmp_path, renderer="  task_stack_in_psram: false\n  buffer_in_psram: false\n")
    assert result.returncode == 0, result.stdout + result.stderr


def test_renderer_expanded_component_roundtrip_preserves_any_core(tmp_path):
    result = generate(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    config = tmp_path / "renderer.yaml"
    expanded = subprocess.run([
        os.environ.get("ESPHOME_PYTHON", sys.executable), "-m", "esphome", "config", str(config),
    ], capture_output=True, text=True, timeout=60)
    assert expanded.returncode == 0, expanded.stdout + expanded.stderr
    assert "task_core: any" in expanded.stdout
    block = re.search(r"(?m)^esp_video_renderer:\n(?:[ \t].*\n|\n)*", expanded.stdout)
    component = yaml.safe_load(block.group())["esp_video_renderer"]
    component.pop("id")
    regenerated = generate(tmp_path, renderer=textwrap.indent(yaml.safe_dump(component), "  "))
    assert regenerated.returncode == 0, regenerated.stdout + regenerated.stderr


@pytest.mark.parametrize("example", ["standalone", "standalone-remote", "voip"])
def test_documented_display_examples_generate_with_real_sources(tmp_path, example):
    voip_source = os.environ.get("VOIP_STACK_SOURCE")
    if example == "voip" and not voip_source:
        pytest.skip("Set VOIP_STACK_SOURCE to a real esphome-voip-stack checkout")
    for original in (ROOT / "examples").glob("*.yaml"):
        text = original.read_text()
        text = text.replace("../esphome/components", str(ROOT / "esphome/components"))
        text = text.replace("github://n-IA-hane/esphome-video-renderer@main", str(ROOT / "esphome/components"))
        if voip_source:
            text = text.replace("github://n-IA-hane/esphome-voip-stack@main", str(Path(voip_source).resolve() / "esphome/components"))
        text = text.replace("  name: jpeg-display\n", f"  name: jpeg-display\n  build_path: {tmp_path / 'build'}\n")
        (tmp_path / original.name).write_text(text)
    (tmp_path / "secrets.yaml").write_text("wifi_ssid: test-network\nwifi_password: test-password\n")
    result = subprocess.run([
        os.environ.get("ESPHOME_PYTHON", sys.executable), "-m", "esphome",
        "compile", str(tmp_path / f"{example}.yaml"), "--only-generate",
    ], capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr
    defines = next(tmp_path.rglob("defines.h")).read_text()
    assert ("USE_ESPHOME_VOIP_STACK_VIDEO_RENDERER" in defines) == (example == "voip")
    if example == "voip":
        assert "USE_ESPHOME_VOIP_STACK_MIC" in defines
        assert "USE_ESPHOME_VOIP_STACK_SPEAKER" not in defines
