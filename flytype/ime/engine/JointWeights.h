#pragma once
#include <stdint.h>
#include <string.h>
#if defined(__aarch64__)
#include <arm_neon.h>
#endif

// Matches training/model/joint_quant.py. Each block starts with a little-endian
// binary16 scale. In W4 the high nibbles represent the second 32 values.
static inline int block_bytes(int bits) { return bits==32 ? 256 : 2 + 8*bits; }
static inline size_t matrix_words(size_t count, int bits) {
  // All input dimensions are multiples of 128, so biases stay float-aligned.
  return (count / 64) * block_bytes(bits) / sizeof(float);
}

#if defined(__aarch64__)
static inline void expand16(int8x16_t values, float scale, float *dst) {
  int16x8_t a = vmovl_s8(vget_low_s8(values)), b = vmovl_high_s8(values);
  vst1q_f32(dst, vmulq_n_f32(vcvtq_f32_s32(vmovl_s16(vget_low_s16(a))), scale));
  vst1q_f32(dst+4, vmulq_n_f32(vcvtq_f32_s32(vmovl_high_s16(a)), scale));
  vst1q_f32(dst+8, vmulq_n_f32(vcvtq_f32_s32(vmovl_s16(vget_low_s16(b))), scale));
  vst1q_f32(dst+12, vmulq_n_f32(vcvtq_f32_s32(vmovl_high_s16(b)), scale));
}
#endif

static inline const float *unpack_weights(const float *p, int bits, int count, float *dst) {
  if (bits==32) return p;
  const int8_t *src=(const int8_t *)p;
  for (int i=0; i<count; i+=64,src+=block_bytes(bits)) {
    _Float16 half;
    memcpy(&half,src,sizeof(half));
    float scale=half;
    const int8_t *q=src+2;
#if defined(__aarch64__)
    if (bits==4) {
      for (int k=0;k<32;k+=16) {
        int8x16_t v=vld1q_s8(q+k);
        expand16(vshrq_n_s8(vshlq_n_s8(v,4),4),scale,dst+i+k);
        expand16(vshrq_n_s8(v,4),scale,dst+i+k+32);
      }
    } else {
      for (int k=0;k<64;k+=16) expand16(vld1q_s8(q+k),scale,dst+i+k);
    }
#else
    for (int k=0;k<64;k++) {
      int v=0;
      if (bits==4) {
        v=((uint8_t)q[k%32] >> (k>=32 ? 4 : 0)) & 15;
        if (v>=8) v-=16;
      } else v=q[k];
      dst[i+k]=scale*v;
    }
#endif
  }
  return dst;
}
