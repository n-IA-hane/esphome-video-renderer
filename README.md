# ESPHome Video Renderer

A bounded video renderer for ESPHome. An image producer supplies complete
encoded frames. The software `esp_video_renderer` decodes JPEG to an LVGL image;
`p4_video_renderer` uses hardware JPEG or software H.264 and a display-owned
pixel transaction. The renderer owns decoder resources, scheduling and input
lifetime. Your application owns the image source, display configuration,
container and page navigation.

**ESPHome 2026.12.0 or newer, ESP-IDF, ESP32-S3 or ESP32-P4, and LVGL are required.** Development CI
uses ESPHome 2026.12.0 with its recommended ESP-IDF 6.1.1.
The default configuration also requires working PSRAM. This repository has its
own release version in [VERSION](VERSION) and history in
[CHANGELOG.md](CHANGELOG.md).

The component works without VoIP, SIP, RTP, Home Assistant, a camera or an HTTP
server. Adapters in
[ESPHome VoIP Stack](https://github.com/n-IA-hane/esphome-voip-stack) connect the
same renderer to that component's video sink.
There is one rendering implementation in both configurations.

## Sharing the P4 JPEG decoder with LVGL Media

When both components are present, [LVGL Media](https://github.com/n-IA-hane/esphome-lvgl-media)
can use the renderer’s existing hardware decoder between video sessions.
A prepared session reserves the decoder until the video worker releases its
last frame. During that time the clip player can decode in software. Each
component keeps its own pixel buffers. No additional YAML is needed.

## Install and display JPEG images

Use the independent repository through ESPHome's native
[external components](https://esphome.io/components/external_components/):

```yaml
external_components:
  - source: github://n-IA-hane/esphome-video-renderer@main
    components: [video_renderer, esp_video_renderer]
```

The `main` branch tracks stable releases. Pin a reviewed commit when reproducible
builds are required. Keep your board's `spi`, `display`, `psram` and
[LVGL](https://esphome.io/components/lvgl/) declarations, then add:

```yaml
esp_video_renderer:
  id: incoming_video
  width: 320
  height: 240
  framerate: 2

lvgl:
  on_boot:
    - lambda: id(incoming_video).attach_video_container(id(video_surface));
  pages:
    - id: video_page
      widgets:
        - obj:
            id: video_surface
            width: 320
            height: 240
            pad_all: 0
            border_width: 0
```

Start from an existing automation:

```yaml
- esp_video_renderer.start: incoming_video
```

An existing source component or lambda can submit a complete image:

```cpp
bool accepted = id(incoming_video).submit_jpeg(jpeg_data, jpeg_length);
```

The data is borrowed only for this function call. On admission the renderer
copies it before returning, so the source can immediately reuse its buffer.
`false` means no image was accepted, for example because the receiver is stopped,
the rate budget is exhausted, the input is too large, or the mailbox is busy.
An accepted image still undergoes full JPEG validation and can subsequently
fail decoding. The call neither transfers ownership nor blocks until display.

Stop from an automation with `esp_video_renderer.stop: incoming_video`.
`start()` and `stop()` are also available from C++. The renderer reserves its
resources at boot; starting and stopping preserve those allocations.

[examples/standalone.yaml](examples/standalone.yaml) is a complete local-source
ESP32-S3/ST7789V compile fixture. It includes
[examples/display-base.yaml](examples/display-base.yaml), which contains the
board, PSRAM, display and LVGL configuration. Adjust pins and PSRAM mode to the
actual board. [examples/standalone-remote.yaml](examples/standalone-remote.yaml)
uses the independent GitHub source with the same display fixture. Neither
example supplies an image source; compilation checks the real renderer and
display integration without introducing an artificial transport.

### Hide the picture when a live camera pauses

If a caller turns off their camera, the connection can stay open without
sending another image. Add `frame_timeout: 3s` under `esp_video_renderer` to
hide the last picture after three seconds. Use `on_video_ended` to return
to the call controls and `on_first_frame` to show the video again when a
fresh image arrives. The receiver stays ready throughout the pause.

Choose a timeout longer than the normal gap between pictures, including
network and decoding delays. A long interruption has the same effect as
turning the camera off. For still images, omit the option or set it to
`0s` to keep the last picture until you deactivate the renderer.

## Configuration and budgets

The following settings and software JPEG lifetime describe `esp_video_renderer`.
The [P4 ownership contract](docs/MIGRATION_RENDERER_OWNERSHIP.md#display-presentation)
describes the hardware renderer separately.

| Option | Default | Contract |
| --- | --- | --- |
| `width` | `320` | Maximum decoded width, 8-640, multiple of 8. |
| `height` | `240` | Maximum decoded height, 8-640, multiple of 8. |
| `max_decode_width` | omitted | Optional JPEG input width, multiple of 8, at most 1280 and four times `width`. Sessions default to `width`. |
| `max_decode_height` | omitted | Optional JPEG input height, multiple of 8, at most 1280 and four times `height`. Sessions default to `height`. |
| `framerate` | `2` | Configured admission ceiling, 1-60 FPS. Actual decode and display rates depend on the board and workload. |
| `frame_timeout` | disabled | Hide a live picture after this time without a fresh frame, for example `3s`. Set `0s` to disable. |
| `max_jpeg_bytes` | `131072` | Bytes in each compressed slot, 4096-524288. |
| `task_core` | `any` | Worker affinity: `any`, `0` or `1`; the core must exist. |
| `task_priority` | `5` | FreeRTOS worker priority, 1-24. |
| `task_stack_size` | `8192` | Bytes, 4096-65536, multiple of 16. |
| `task_stack_in_psram` | `true` | Reserve the worker stack in PSRAM. |
| `buffer_in_psram` | `true` | Reserve JPEG slots, RGB surfaces and decoder workspace in PSRAM. |
| `on_first_frame` | absent | Runs when the first image reaches LVGL and when a fresh image arrives after a timeout. |
| `on_video_ended` | absent | Runs after deactivation. With a timeout enabled, runs once per visible picture sequence when it expires or the renderer is deactivated. |

The decoded area must not exceed 640x480 pixels. Dimensions bound storage, rather
than requiring every source image to have that exact size. A portrait surface is
also supported within the same area budget.

The image buffers reserve `2 * max_jpeg_bytes + 4 * width * height` bytes.
Defaults reserve 569,344 bytes, plus a 3,100-byte ROM/basic decoder workspace and
an 8 KiB worker stack. A portable decoder build with `CONFIG_JD_FASTDECODE=1`
uses 3,488 bytes to accommodate 4:2:0 MCU storage with the default 512-byte
stream buffer. `CONFIG_JD_FASTDECODE=2` uses 65,472 bytes instead. Task control
structures stay in internal memory.
LVGL buffers, your display driver, source acquisition and any transport or audio
stack need their own budgets.

Both placement options require a declared `psram` component when true. Failed
allocation fails component setup explicitly; there is no silent internal-memory
fallback. Choosing internal placement requires reducing capacities to fit the
available memory. Affinity and priority are application choices: account for
Wi-Fi, display transfers and other real-time tasks before changing them.

The default admission ceiling is 2 FPS. A maintained Spotpear profile in the
[Intercom project](https://github.com/n-IA-hane/esphome-intercom) uses a 10 FPS
ceiling for its qualified configuration. That is a board/profile choice, not a
universal performance guarantee. Actual output depends on JPEG dimensions and
complexity, decoder settings, display bandwidth, memory placement, Wi-Fi and
concurrent features. Supplying images near the destination resolution avoids
spending decoder time on detail that would be discarded.

## JPEG format and lifetime

On ESP32-S3, the development branch automatically selects Espressif's
[`esp_new_jpeg` 1.0.2](https://components.espressif.com/components/espressif/esp_new_jpeg/versions/1.0.2/readme)
for compatible frames. No YAML changes are needed. The software renderer keeps
[`esp_jpeg` 1.3.2](https://components.espressif.com/components/espressif/esp_jpeg/versions/1.3.2/readme)
as a fallback on S3 and uses it directly on P4. For hardware JPEG or software
H.264 on P4, use the separate `p4_video_renderer` component.

The software renderer accepts complete single-scan baseline JPEGs.

Before decoding, the renderer validates bounded headers, geometry, tables, scan
structure and the end marker. Native input is bounded to four times each output
dimension, at most 1280 pixels per axis and 1,228,800 pixels total, as well as
`max_jpeg_bytes`. The decoder chooses native, half or quarter size, using the
finest reduction that fits both dimensions. For a 320x240 surface, 640x360 and
1280x720 input both produce 320x180 output. Smaller images retain native size.
Odd reduced dimensions round down, dropping the last partial row or column.
Images are centered without upscaling or aspect distortion.

An explicit `max_decode_width` or `max_decode_height` limits both declared
streams and actual encoded frames. Omitted input limits preserve the raw
`submit_jpeg()` reduction envelope above; declared sessions still default to
`width` and `height`. The input rectangle may not exceed 1,228,800 pixels.
For example, a 320x240 renderer with both input limits set to 800 can receive
800x800 JPEG and decode it directly to a centered 200x200 image. The compressed
buffers, RGB565 surfaces and worker remain the same size. A larger input raises
decode work even though it does not reserve a larger decoded surface.

The S3 worker opens one decoder for the first compatible image size in a
session. It writes little-endian RGB565 into the existing aligned back surface.
Input and output dimensions must be multiples of eight. Other sizes and
changes from the initial size use `esp_jpeg`. If decoding fails, the worker
retries that frame with `esp_jpeg` and keeps using it until the next session.
The fallback workspace remains reserved. Use `dump_state()` to see how many
frames the S3 decoder completed and how often the fallback was attempted.

### Round displays

A centered picture fits a round panel when its **diagonal** fits the diameter.
On a 360-pixel panel, a 360×360 image fills the framebuffer but loses its
corners. A 240×240 picture fits with room to spare. The largest square with
sides divisible by eight is 248×248. A 288×216 picture fits exactly at 4:3.
Choose a source size that fits the visible area and the configured limits.
Changing the decoder preserves the existing layout.

One worker blocks on notifications when idle. It owns two JPEG slots, and keeps
only the latest queued image while an in-flight decode retains its own slot.
Two RGB565 surfaces separate decoder output from display input. A decoded back
surface remains reserved until the main loop takes it. With both surfaces
occupied, decoding waits for the handoff notification while newer compressed
images may replace the queued successor. Work and memory remain bounded under
sustained input. The wall-clock admission budget retains one frame of recovery
credit for small arrival jitter; long idle gaps cannot accumulate unbounded work.

Only the main loop calls LVGL. The front surface stays immutable while LVGL
references it; refresh completion permits the next surface swap. Session
generations discard stale work after stop, suspension or restart. Shutdown keeps
possibly referenced surfaces until reset rather than freeing display memory
prematurely. Attach the container once from `lvgl.on_boot` and keep it alive for
the renderer's lifetime.

The optional timeout measures the age of the image submitted to LVGL from
its local arrival time. A rejected or undecodable image cannot prolong the
display. One scheduled check follows the latest visible frame. It stops
when the picture disappears. Builds without the option omit the timer code.

`get_stats()` exposes admitted, replaced and rejected frames,
decodes, errors, LVGL submissions, maximum decode elapsed time and maximum frame
age at submission. `dump_state()` logs these counters at INFO on demand. Elapsed
decode time includes scheduling; it is not exclusive CPU time. Submission counts
are not physical panel qualification.

## Optional VoIP adapter

Load the independent renderer and VoIP sources explicitly:

```yaml
external_components:
  - source: github://n-IA-hane/esphome-video-renderer@main
    components: [video_renderer, esp_video_renderer]
  - source: github://n-IA-hane/esphome-voip-stack@main
    components: [voip_stack]

esp_video_renderer:
  id: incoming_video
  width: 320
  height: 240
  framerate: 2

voip_stack:
  video:
    codec: jpeg
    sink: incoming_video
    width: 320
    height: 240
    framerate: 2
```

The rest of the native VoIP microphone/speaker, network and display configuration
is still required. [examples/voip.yaml](examples/voip.yaml) supplies a complete
microphone-only outgoing-audio/display example once Wi-Fi secrets and board pins
are provided. Add a supported speaker and camera through VoIP Stack's own
configuration when needed.

`video.sink` references the renderer ID directly. VoIP Stack creates its own
`S3RendererVideoSink` adapter and retains SIP/SDP negotiation, RTP reassembly and
call lifecycle. The renderer receives a protocol-neutral complete frame. An
accepted leased frame is copied and released by the renderer; a rejected frame
remains the caller's responsibility. Standalone builds have no VoIP dependency.

ESP32-P4 receive rendering lives in `p4_video_renderer` in this same repository.
The S3 backend publishes an LVGL image. P4 uses a compatible MIPI display-owned
pixel transaction without a video image. See the
[ownership migration guide](docs/MIGRATION_RENDERER_OWNERSHIP.md) for custom
configurations and the P4 component's resource and presentation contract.

On P4, `display_id` selects a display advertising the public owned-transform
capability. LVGL supplies page visibility and the logical container rectangle;
the display owns RGB/YUV conversion, scale, rotation, framebuffer writes and
serialization with UI drawing. JPEG retains its hardware-decoded RGB565 buffer;
H.264 retains its existing decoder, packed-YUV conversion and IDR recovery.
There is no second P4 `lv_image` presentation path. Renderer IDs and
`attach_video_container` are unchanged; the redundant `display_rotation` field
is accepted with a deprecation warning because rotation belongs to the display.

The coordinated P4 provider supplies the public MIPI transform API. Profiles
follow ESPHome's recommended SDK. The display provider applies build-local
backports only to SDK versions with a matching source checksum.

The P4 H.264 path uses `esp_image_effects` 1.2.2 for I420 conversion.
The engineering-sample board selects the pre-v3 P4 library. JPEG builds
omit both the H.264 codec and the image effects library.

The default H.264 provider remains the published
[SPIRAM-capable fork revision](https://github.com/n-IA-hane/esp-h264-component/commit/176cda67716c24deef0e76e4451048981e154bd4).
To test a different checkout locally, set `ESPHOME_ESP_H264_SOURCE` to its
repository root containing `esp_h264/idf_component.yml`. Both the producer
and renderer use that checkout. For duplex P4 builds, use a checkout with
`ESP_H264_HW_ENCODER_PREFER_DB_SPIRAM` support to preserve internal DMA
memory for concurrent audio. Unset the variable to restore the public source.

## Development and validation

Install the pinned test environment and run checks from this checkout:

```sh
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m ruff check esphome tests tools
.venv/bin/python -m pytest -q
.venv/bin/python -m esphome compile examples/standalone.yaml
```

The focused test modules exercise the production renderer's threaded
lifecycle, stale generations and borrowed-buffer lifetime, refresh handoff and
sustained input, admission jitter/clock wrap/overload, bounded malformed-JPEG
rejection and native/half/quarter decode planning. Configuration tests generate
real ESPHome sources and prove standalone builds omit SIP. Adapter/codegen tests
need a separate actual VoIP Stack checkout and skip explicitly when it is absent:

```sh
VOIP_STACK_SOURCE=../esphome-voip-stack .venv/bin/python -m pytest -q
```

`VOIP_STACK_SOURCE` points to the repository root. CI fetches that optional
dependency, tests its real header and builds the standalone S3 and P4 examples
with the same ESPHome version. Host mocks model RTOS, decoder and display
boundaries. Physical scheduling, ROM execution and panel output still require
identified hardware.

For independent pixels and sanitizers, use the official component downloaded by
the SDK build:

```sh
.venv/bin/python tools/qualify_esp_video_renderer_jpeg.py \
  --component examples/.esphome/build/jpeg-display/managed_components/espressif__esp_jpeg \
  --output test-results/pixels
```

This tool executes the official wrapper and source decoder under ASan/UBSan,
checks RGB565 byte order and color error for 4:4:4, 4:2:2, 4:2:0 and grayscale at
native/half/quarter size, odd dimensions, output bounds, malformed headers and
truncated prefixes. Add `--input-jpeg captured.jpg` to replay a real source image.
It writes decoded PNGs and a JSON receipt. Set `TMPDIR` to persistent build
storage where required by the development environment.

## Source and license

Extracted from
[`n-IA-hane/esphome-voip-stack`](https://github.com/n-IA-hane/esphome-voip-stack),
with component origin and hashes recorded in [SOURCE.md](SOURCE.md). The initial
five component files are byte-for-byte identical to that source revision.
MIT license, preserving the original notice in [LICENSE](LICENSE). ESPHome and
Espressif dependencies retain their own licenses and are fetched by the official
builder, rather than copied into this repository.
