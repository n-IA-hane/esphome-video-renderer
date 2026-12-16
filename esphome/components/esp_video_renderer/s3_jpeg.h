// From https://github.com/n-IA-hane/esphome-video-renderer
// If my work has helped you, please consider a donation.
// Your support helps me maintain this project and build new ones.
// https://github.com/sponsors/n-IA-hane

#pragma once

#ifdef USE_ESP_VIDEO_RENDERER_NEW_JPEG
#include "esp_jpeg_dec.h"
#include "jpeg_frame.h"

namespace esphome::esp_video_renderer {

// Worker-owned. The first compatible frame fixes the geometry for this
// generation. Alternating sizes cannot trigger repeated heap allocation.
class S3JpegDecoder {
 public:
  void close() {
    if (this->handle_ != nullptr) {
      jpeg_dec_close(this->handle_);
      this->handle_ = nullptr;
    }
  }

  bool decode(const JpegDecodePlan &plan, uint32_t generation, uint8_t *input, size_t length,
              uint8_t *output, size_t capacity) {
    // The vendor API has no capacity argument. Require exact RGB565 output
    // and leave odd reductions and unsupported scale targets to esp_jpeg.
    const size_t bytes = size_t(plan.output.width) * plan.output.height * 2;
    if (bytes > capacity || (reinterpret_cast<uintptr_t>(output) & 15) != 0 ||
        ((plan.input.width | plan.input.height | plan.output.width | plan.output.height) & 7) != 0)
      return false;
    if (generation != this->generation_) {
      this->close();
      this->generation_ = generation;
      this->input_ = plan.input;
      jpeg_dec_config_t config = DEFAULT_JPEG_DEC_CONFIG();
      config.output_type = JPEG_PIXEL_FORMAT_RGB565_LE;
      if (plan.scale != 0)
        config.scale = {plan.output.width, plan.output.height};
      if (jpeg_dec_open(&config, &this->handle_) != JPEG_ERR_OK) {
        this->handle_ = nullptr;
        return false;
      }
    }
    if (this->handle_ == nullptr || plan.input.width != this->input_.width || plan.input.height != this->input_.height)
      return false;
    jpeg_dec_io_t io{};
    io.inbuf = input;
    io.inbuf_len = static_cast<int>(length);
    jpeg_dec_header_info_t header{};
    int required = 0;
    if (jpeg_dec_parse_header(this->handle_, &io, &header) == JPEG_ERR_OK &&
        header.width == plan.output.width && header.height == plan.output.height &&
        jpeg_dec_get_outbuf_len(this->handle_, &required) == JPEG_ERR_OK && required == static_cast<int>(bytes)) {
      io.outbuf = output;
      if (jpeg_dec_process(this->handle_, &io) == JPEG_ERR_OK && io.out_size == required)
        return true;
    }
    this->close();
    return false;
  }

 private:
  jpeg_dec_handle_t handle_{nullptr};
  uint32_t generation_{0};
  JpegGeometry input_{};
};

}  // namespace esphome::esp_video_renderer
#endif
