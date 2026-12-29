#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

bool cursor_logits(const void *data, size_t bytes, const int32_t *tokens, int prefix,
                   int count, const int32_t *starts, const int32_t *sizes,
                   float *out, int capacity);
