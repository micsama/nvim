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

static inline const float *parallel(const float *emb, int vocab, int n, int W,
                             int layers, const int32_t *dilations,
                             const int32_t *tokens, float h[][W]) {
  const float *p = emb + W * vocab;
  float (*context)[3 * W] = (void *)(h+n);
  float (*y)[W] = h+4*n;
  for (int i=0; i<n; i++) {
    for (int j=0; j<W; j++) h[i][j]=8.f*emb[tokens[i]*W+j];
  }
  for (int l=0; l<layers; l++) {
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

static void attention(float *qkv, float *ctx, int n, int W, int heads) {
    int d = W/heads;
    for (int a=0;a<heads;a++) {
      float weights[n*n];
      float *q = qkv+a*d, *k = q+W, *v = k+W;
      cblas_sgemm(CblasRowMajor,CblasNoTrans,CblasTrans,n,n,d,1.f/sqrtf(d),
                  q,3*W,k,3*W,0,weights,n);
      for (int i=0;i<n;i++) {
        float *row=weights+i*n, m=row[0], total=0;
        for (int j=1;j<n;j++) m=fmaxf(m,row[j]);
        for (int j=0;j<n;j++) total+=(row[j]=expf(row[j]-m));
        for (int j=0;j<n;j++) row[j]/=total;
      }
      cblas_sgemm(CblasRowMajor,CblasNoTrans,CblasNoTrans,n,d,n,1,weights,n,
                  v,3*W,0,ctx+a*d,W);
    }
}

static const float *normalize(const float *p, const float *x, float *y, int n, int d) {
  for (int i=0;i<n;i++,x+=d,y+=d) {
    float mean=0, var=0;
    for (int j=0;j<d;j++) mean+=x[j];
    mean/=d;
    for (int j=0;j<d;j++) { y[j]=x[j]-mean; var+=y[j]*y[j]; }
    float scale=1.f/sqrtf(var/d+1e-5f);
    for (int j=0;j<d;j++) y[j]=y[j]*scale*p[j]+p[d+j];
  }
  return p+2*d;
}
