#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

bool cursor_logits(const void *data, int W, int S, int C,
                   const int32_t *dilations, int layers, int d, int heads, int global_layers, int ffn,
                   float *scratch, const int32_t *tokens, int prefix,
                   int count, const int32_t *starts, const int32_t *sizes,
                   float *out, int capacity);

bool script_logits(const void *data, int width, int vocab, int heads,
                   const int32_t *dilations, int layers, float *scratch,
                   const int32_t *tokens, int count, float *out);
