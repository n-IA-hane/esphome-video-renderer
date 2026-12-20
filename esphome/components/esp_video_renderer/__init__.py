# From https://github.com/n-IA-hane/esphome-video-renderer
# If my work has helped you, please consider a donation.
# Your support helps me maintain this project and build new ones.
# https://github.com/sponsors/n-IA-hane

"""Bounded protocol-neutral software JPEG renderer."""

from esphome import automation
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components.esp32 import (
    VARIANT_ESP32P4,
    VARIANT_ESP32S3,
    add_idf_component,
    add_idf_sdkconfig_option,
    get_esp32_variant,
    only_on_variant,
)
from esphome.components.lvgl.defines import add_lv_use
from esphome.components import video_renderer
from esphome.const import CONF_BUILD_FLAGS, CONF_ESPHOME, CONF_ID
from esphome.core import CORE

CODEOWNERS = ["@n-IA-hane"]
DEPENDENCIES = ["esp32", "lvgl"]
AUTO_LOAD = ["video_renderer"]

NEW_JPEG_FLAG = "-DUSE_ESP_VIDEO_RENDERER_NEW_JPEG"
CONF_WIDTH = "width"
CONF_HEIGHT = "height"
CONF_MAX_DECODE_WIDTH = "max_decode_width"
CONF_MAX_DECODE_HEIGHT = "max_decode_height"
CONF_FRAMERATE = "framerate"
CONF_FRAME_TIMEOUT = "frame_timeout"
CONF_MAX_JPEG_BYTES = "max_jpeg_bytes"
CONF_TASK_CORE = "task_core"
CONF_TASK_PRIORITY = "task_priority"
CONF_TASK_STACK_SIZE = "task_stack_size"
CONF_TASK_STACK_IN_PSRAM = "task_stack_in_psram"
CONF_BUFFER_IN_PSRAM = "buffer_in_psram"
CONF_ON_FIRST_FRAME = "on_first_frame"
CONF_ON_VIDEO_ENDED = "on_video_ended"

ns = cg.esphome_ns.namespace("esp_video_renderer")
EspVideoRenderer = ns.class_("EspVideoRenderer", cg.Component, video_renderer.EncodedFrameRenderer)
StartAction = ns.class_("StartAction", automation.Action)
StopAction = ns.class_("StopAction", automation.Action)


def _task_core(value):
    if isinstance(value, str) and value.lower() == "any":
        return "any"
    return cv.int_range(min=0, max=1)(value)


def _stack_size(value):
    size = cv.int_range(min=4096, max=65536)(cv.validate_bytes(value))
    if size % 16:
        raise cv.Invalid("task_stack_size must be a multiple of 16 bytes")
    return size


def _dimensions(config):
    for key in (CONF_WIDTH, CONF_HEIGHT):
        if config[key] % 8:
            raise cv.Invalid(f"{key} must be a multiple of 8")
    if config[CONF_WIDTH] * config[CONF_HEIGHT] > 640 * 480:
        raise cv.Invalid("software renderer supports at most 640x480 pixels")
    for output, limit in ((CONF_WIDTH, CONF_MAX_DECODE_WIDTH), (CONF_HEIGHT, CONF_MAX_DECODE_HEIGHT)):
        if limit in config and (config[limit] % 8 or config[limit] > min(1280, config[output] * 4)):
            raise cv.Invalid(f"{limit} must be a multiple of 8 within the output's fourfold decode bound")
    if config.get(CONF_MAX_DECODE_WIDTH, config[CONF_WIDTH]) * config.get(CONF_MAX_DECODE_HEIGHT, config[CONF_HEIGHT]) > 1280 * 960:
        raise cv.Invalid("JPEG input supports at most 1280x960 pixels")
    return config


CONFIG_SCHEMA = cv.All(
    cv.require_esphome_version(2026, 12, 0),
    cv.Schema(
        {
            cv.GenerateID(): cv.declare_id(EspVideoRenderer),
            cv.Optional(CONF_WIDTH, default=320): cv.int_range(min=8, max=640),
            cv.Optional(CONF_HEIGHT, default=240): cv.int_range(min=8, max=640),
            cv.Optional(CONF_MAX_DECODE_WIDTH): cv.int_range(min=8, max=1280),
            cv.Optional(CONF_MAX_DECODE_HEIGHT): cv.int_range(min=8, max=1280),
            cv.Optional(CONF_FRAMERATE, default=2): cv.int_range(min=1, max=60),
            cv.Optional(CONF_FRAME_TIMEOUT): cv.All(
                cv.positive_time_period_milliseconds,
                cv.Range(max=cv.TimePeriod(milliseconds=0x7FFFFFFF)),
            ),
            cv.Optional(CONF_MAX_JPEG_BYTES, default=131072): cv.int_range(
                min=4096, max=524288
            ),
            cv.Optional(CONF_TASK_CORE, default="any"): _task_core,
            cv.Optional(CONF_TASK_PRIORITY, default=5): cv.int_range(min=1, max=24),
            cv.Optional(CONF_TASK_STACK_SIZE, default=8192): _stack_size,
            cv.Optional(CONF_TASK_STACK_IN_PSRAM, default=True): cv.boolean,
            cv.Optional(CONF_BUFFER_IN_PSRAM, default=True): cv.boolean,
            cv.Optional(CONF_ON_FIRST_FRAME): automation.validate_automation(
                single=True
            ),
            cv.Optional(CONF_ON_VIDEO_ENDED): automation.validate_automation(
                single=True
            ),
        }
    ).extend(cv.COMPONENT_SCHEMA),
    _dimensions,
    cv.only_on_esp32,
    only_on_variant(supported=[VARIANT_ESP32S3, VARIANT_ESP32P4]),
)


def _final_validate(config):
    from esphome import final_validate as fv

    if not CORE.using_toolchain_esp_idf:
        raise cv.Invalid("esp_video_renderer requires the esp-idf framework")
    full = fv.full_config.get()
    if NEW_JPEG_FLAG in full[CONF_ESPHOME].get(CONF_BUILD_FLAGS, []) and get_esp32_variant() != VARIANT_ESP32S3:
        raise cv.Invalid("The esp_new_jpeg renderer requires ESP32-S3")
    if (config[CONF_TASK_STACK_IN_PSRAM] or config[CONF_BUFFER_IN_PSRAM]) and "psram" not in full:
        raise cv.Invalid("PSRAM placement requires the psram component; choose internal placement explicitly otherwise")
    return config


FINAL_VALIDATE_SCHEMA = _final_validate


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    for key in (CONF_WIDTH, CONF_HEIGHT, CONF_FRAMERATE, CONF_MAX_JPEG_BYTES,
                CONF_TASK_PRIORITY, CONF_TASK_STACK_SIZE,
                CONF_TASK_STACK_IN_PSRAM, CONF_BUFFER_IN_PSRAM):
        cg.add(getattr(var, f"set_{key}")(config[key]))
    for key in (CONF_MAX_DECODE_WIDTH, CONF_MAX_DECODE_HEIGHT):
        if key in config:
            cg.add(getattr(var, f"set_{key}")(config[key]))
    if CONF_FRAME_TIMEOUT in config and config[CONF_FRAME_TIMEOUT].total_milliseconds:
        cg.add_define("USE_ESP_VIDEO_RENDERER_FRAME_TIMEOUT")
        cg.add(var.set_frame_timeout(config[CONF_FRAME_TIMEOUT].total_milliseconds))
    cg.add(var.set_task_core(-1 if config[CONF_TASK_CORE] == "any" else config[CONF_TASK_CORE]))
    add_idf_component(name="espressif/esp_jpeg", ref="1.3.2")
    if get_esp32_variant() == VARIANT_ESP32S3:
        cg.add_build_flag(NEW_JPEG_FLAG)
        add_idf_component(name="espressif/esp_new_jpeg", ref="1.0.2")
    if config[CONF_TASK_STACK_IN_PSRAM]:
        add_idf_sdkconfig_option("CONFIG_FREERTOS_TASK_CREATE_ALLOW_EXT_MEM", True)
    add_lv_use("image", "label")
    for key, method in (
        (CONF_ON_FIRST_FRAME, "get_first_frame_trigger"),
        (CONF_ON_VIDEO_ENDED, "get_video_ended_trigger"),
    ):
        if key in config:
            await automation.build_automation(getattr(var, method)(), [], config[key])


@automation.register_action(
    "esp_video_renderer.start", StartAction,
    automation.maybe_simple_id({cv.Required(CONF_ID): cv.use_id(EspVideoRenderer)}),
    synchronous=True,
)
@automation.register_action(
    "esp_video_renderer.stop", StopAction,
    automation.maybe_simple_id({cv.Required(CONF_ID): cv.use_id(EspVideoRenderer)}),
    synchronous=True,
)
async def action_to_code(config, action_id, template_arg, args):
    parent = await cg.get_variable(config[CONF_ID])
    return cg.new_Pvariable(action_id, template_arg, parent)
