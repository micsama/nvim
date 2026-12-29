// Fixed architecture for the optional BypBERT-tiny-zh-v1 reference checkpoint.
// All candidates share the same forward pass for an equal-length masked span.
#define ACCELERATE_NEW_LAPACK
#include "Bridge.h"
#include <Accelerate/Accelerate.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

enum { D = 256, H = 64, N = 24, V = 21128 };
typedef struct {
  float x[N * D], a[N * D], b[N * D], work[N * D * 4], act[N * D * 4],
      attention[N * N];
} Scratch;

#include "Parallel.h"

static const float *norm(const float *w, float *x, int rows) {
  for (int i = 0; i < rows; i++, x += D) {
    float mu, var;
    vDSP_meanv(x, 1, &mu, D);
    mu = -mu;
    vDSP_vsadd(x, 1, &mu, x, 1, D);
    vDSP_measqv(x, 1, &var, D);
    float scale = 1.f / sqrtf(var + 1e-12f);
    for (int j = 0; j < D; j++)
      x[j] = x[j] * scale * w[j] + w[D + j];
  }
  return w + 2 * D;
}

static void gelu(float *x, float *tmp, int len) {
  for (int i = 0; i < len; i++)
    tmp[i] = 0.79788456f * x[i] * (1 + .044715f * x[i] * x[i]);
  vvtanhf(tmp, tmp, &len);
  for (int i = 0; i < len; i++)
    x[i] = x[i] * .5f * (1 + tmp[i]);
}

bool fh_score(const void *model, size_t bytes, const int32_t *context, int n,
              const int32_t *options, int count, int width, float *scores) {
  if (!model || bytes != 34754080 || width < 1 || width > 2 || n < 1 ||
      n > N - width - 2 || count < 2 || count > 16)
    return false;
  for (int i = 0; i < n; i++)
    if (context[i] < 0 || context[i] >= V)
      return false;
  for (int i = 0; i < count * width; i++)
    if (options[i] < 0 || options[i] >= V)
      return false;
  Scratch *s = malloc(sizeof(*s));
  if (!s)
    return false;
  const float *emb = model, *pos = emb + V * D, *bias = pos + 128 * D,
              *w = bias + V;
  int rows = n + width + 2;
  for (int i = 0; i < rows; i++) {
    int token =
        i == 0 ? 101 : (i == rows - 1 ? 102 : (i <= n ? context[i - 1] : 103));
    vDSP_vadd(emb + token * D, 1, pos + i * D, 1, s->x + i * D, 1, D);
  }
  w = norm(w, s->x, rows);
  for (int layer = 0; layer < 4; layer++) {
    w = dense(w, s->x, s->work, rows, D, 3 * D);
    for (int offset = 0; offset < D; offset += H) {
      float *q = s->work + offset;
      cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasTrans, rows, rows, H, .125f,
                  q, 3 * D, q + D, 3 * D, 0, s->attention, rows);
      for (int i = 0; i < rows; i++) {
        float *a = s->attention + i * rows;
        float largest, sum;
        vDSP_maxv(a, 1, &largest, rows);
        largest = -largest;
        vDSP_vsadd(a, 1, &largest, a, 1, rows);
        vvexpf(a, a, &rows);
        vDSP_sve(a, 1, &sum, rows);
        vDSP_vsdiv(a, 1, &sum, a, 1, rows);
      }
      cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasNoTrans, rows, H, rows, 1,
                  s->attention, rows, q + 2 * D, 3 * D, 0, s->a + offset, D);
    }
    w = dense(w, s->a, s->b, rows, D, D);
    vDSP_vadd(s->b, 1, s->x, 1, s->x, 1, rows * D);
    w = norm(w, s->x, rows);
    w = dense(w, s->x, s->work, rows, D, 4 * D);
    gelu(s->work, s->act, rows * 4 * D);
    w = dense(w, s->work, s->b, rows, 4 * D, D);
    vDSP_vadd(s->b, 1, s->x, 1, s->x, 1, rows * D);
    w = norm(w, s->x, rows);
  }
  w = dense(w, s->x + (n + 1) * D, s->a, width, D, D);
  gelu(s->a, s->act, width * D);
  w = norm(w, s->a, width);
  for (int i = 0; i < count; i++) {
    scores[i] = 0;
    for (int j = 0; j < width; j++) {
      int id = options[i * width + j];
      scores[i] += bias[id] + cblas_sdot(D, s->a + j * D, 1, emb + id * D, 1);
    }
  }
  free(s);
  return (size_t)(w - emb) * sizeof(float) == bytes;
}

// Four noncausal dilated layers. Project only the homophones of each input.
bool fh_sentence(const void *data, size_t bytes, int n, const int32_t *tokens,
                 const int32_t *starts, const int32_t *sizes, const int32_t *base,
                 int32_t *top, int32_t *fused) {
  enum { W = 128, S = 404, C = 5113 };
  if (!data || bytes != 909433 * sizeof(float) || n < 1 || n > 24) return false;
  const float *emb = data, *p;
  float h[24][W];
  for (int i=0; i<n; i++) {
    if (tokens[i]<=0 || tokens[i]>=S || starts[i]<0 || sizes[i]<1 ||
        sizes[i]>C || starts[i]>C-sizes[i] || base[i]<0 || base[i]>=sizes[i]) return false;
  }
  p = parallel128(emb,S,n,tokens,h);
  const float *bias=p+C*W;
  for (int i=0;i<n;i++) {
    float max=-INFINITY, original=-INFINITY;
    top[i]=0;
    for(int j=0;j<sizes[i];j++) {
      int t=starts[i]+j;
      float logit=bias[t]+cblas_sdot(W,h[i],1,p+t*W,1);
      if(!isfinite(logit)) return false;
      if(j==base[i]) original=logit;
      if(logit>max) {max=logit; top[i]=j;}
    }
    // Logit advantage selected on validation replies, shared across all words.
    fused[i]=max>original+2.5f ? top[i] : base[i];
  }
  return true;
}
