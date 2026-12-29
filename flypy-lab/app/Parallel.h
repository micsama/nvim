#pragma once
#include <Accelerate/Accelerate.h>
#include <math.h>
#include <stdint.h>
#include <string.h>

static const float *dense(const float *w, const float *x, float *y, int n,
                          int in, int out) {
  const float *bias = w + in * out;
  cblas_sgemm(CblasRowMajor, CblasNoTrans, CblasTrans, n, out, in, 1, x, in, w,
              in, 0, y, out);
  for (int i = 0; i < n; i++)
    vDSP_vadd(y + i * out, 1, bias, 1, y + i * out, 1, out);
  return bias + out;
}

// Caller validates n <= 32 and all embedding indices.
static const float *parallel128(const float *emb, int vocab, int n,
                                const int32_t *tokens, float h[][128]) {
  enum { W = 128 };
  const float *p = emb + W * vocab;
  const int dilations[] = {1,1,2,4};
  float context[32][3 * W], y[32][W];
  for (int i=0; i<n; i++) {
    for (int j=0; j<W; j++) h[i][j]=8.f*emb[tokens[i]*W+j];
  }
  for (int l=0; l<4; l++) {
    int d=dilations[l];
    for (int i=0; i<n; i++) {
      for (int k=-1; k<=1; k++) {
        int pos = i+k*d;
        float *dest = context[i]+(k+1)*W;
        if (pos<0 || pos>=n) memset(dest,0,sizeof(h[0]));
        else memcpy(dest,h[pos],sizeof(h[0]));
      }
    }
    p=dense(p,&context[0][0],&y[0][0],n,3*W,W);
    for (int i=0; i<n; i++) {
      float mu=0,var=0;
      for (int j=0; j<W; j++) {
        h[i][j]+=fmaxf(0,y[i][j]);
        mu+=h[i][j];
      }
      mu/=W;
      for (int j=0; j<W; j++) {
        h[i][j]-=mu;
        var+=h[i][j]*h[i][j];
      }
      float scale=1.f/sqrtf(var/W+1e-5f);
      for (int j=0; j<W; j++) h[i][j]=h[i][j]*scale*p[j]+p[W+j];
    }
    p+=2*W;
  }
  return p;
}
