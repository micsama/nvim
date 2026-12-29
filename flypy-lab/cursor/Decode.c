#define ACCELERATE_NEW_LAPACK
#include "Decode.h"
#include "../app/Parallel.h"

bool cursor_logits(const void *data, size_t bytes, const int32_t *tokens, int prefix,
                   int count, const int32_t *starts, const int32_t *sizes,
                   float *out, int capacity) {
  enum { W = 128, S = 5387, C = 5113 };
  if (!data || bytes != 1547257 * sizeof(float) || count < 1 || count > 24 ||
      prefix < 0 || prefix > 8) return false;
  for (int i=0;i<prefix+count;i++)
    if (tokens[i]<=0 || tokens[i]>=S) return false;
  float h[32][W];
  const float *head = parallel128(data,S,prefix+count,tokens,h);
  const float *bias = head + C*W;
  for (int i=0; i<count; i++) {
    int j=starts[i], n=sizes[i];
    if (j<0 || n<1 || n>C || j>C-n || n>capacity) return false;
    for (int k=j; k<j+n; k++) {
      *out++ = bias[k] + cblas_sdot(W,h[prefix+i],1,head+k*W,1);
    }
    capacity -= n;
  }
  return capacity==0;
}
