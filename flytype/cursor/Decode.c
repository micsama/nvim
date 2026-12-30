#define ACCELERATE_NEW_LAPACK
#include "Decode.h"
#include "Parallel.h"
#include <dispatch/dispatch.h>
#include <pthread.h>
#include <stdatomic.h>
#include <time.h>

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

// h is retained for the local residual. tmp and qkv are reused by the FFN.
static const float *global_context(const float *p, float *h, int n, int w,
                                   int d, int heads, int layers, int ffn) {
  float *x=h+n*w, *tmp=x+n*d, *qkv=tmp+n*d;
  p=dense(p,h,x,n,w,d);
  for (int l=0;l<layers;l++) {
    p=normalize(p,x,tmp,n,d);
    p=dense(p,tmp,qkv,n,d,3*d);
    attention(qkv,tmp,n,d,heads);
    p=dense(p,tmp,qkv,n,d,d);
    vDSP_vadd(x,1,qkv,1,x,1,n*d);
    p=normalize(p,x,tmp,n,d);
    p=dense(p,tmp,qkv,n,d,ffn);
    for (int j=0;j<n*ffn;j++) qkv[j]=fmaxf(0,qkv[j]);
    p=dense(p,qkv,tmp,n,ffn,d);
    vDSP_vadd(x,1,tmp,1,x,1,n*d);
  }
  p=normalize(p,x,tmp,n,d);
  p=dense(p,tmp,x,n,d,w);
  vDSP_vadd(h,1,x,1,h,1,n*w);
  return p;
}

bool cursor_logits(const void *data, int W, int S, int C,
                   const int32_t *dilations, int layers, int d, int heads, int global_layers, int ffn,
                   float *scratch, const int32_t *tokens, int prefix,
                   int count, const int32_t *starts, const int32_t *sizes,
                   float *out, int capacity) {
  if (!data || count < 1 || prefix < 0) return false;
  for (int i=0;i<prefix+count;i++)
    if (tokens[i]<=0 || tokens[i]>=S) return false;
  float (*h)[W] = (void *)scratch;
  const float *head = parallel(data,S,prefix+count,W,layers,dilations,tokens,h);
  if (global_layers) {
    // Attention weights live on the stack: 256 KB per head at this length.
    if (prefix+count>256 || heads<1 || d%heads || d<W) return false;
    head=global_context(head,scratch,prefix+count,W,d,heads,global_layers,ffn);
  }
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

// Segmentation uses the same convolution trunk, then optional global attention.
// The trunk's 5*n*W scratch is reused for hidden states, QKV and context.
bool script_logits(const void *data, int W, int vocab, int heads,
                   const int32_t *dilations, int layers, float *scratch,
                   const int32_t *tokens, int n, float *out) {
  if (n < 1 || n > 64 || W < 1 || heads < 0 || (heads && W%heads)) return false;
  float (*h)[W] = (void *)scratch;
  const float *p = parallel(data,vocab,n,W,layers,dilations,tokens,h);
  if (heads) {
    float *qkv = scratch+n*W, *ctx = scratch+4*n*W;
    p = dense(p,scratch,qkv,n,W,3*W);
    attention(qkv,ctx,n,W,heads);
    p = dense(p,ctx,qkv,n,W,W);
    for (int i=0;i<n;i++) {
      float mean=0,var=0;
      for (int j=0;j<W;j++) mean+=(h[i][j]+=qkv[i*W+j]);
      mean/=W;
      for (int j=0;j<W;j++) { h[i][j]-=mean; var+=h[i][j]*h[i][j]; }
      float scale=1.f/sqrtf(var/W+1e-5f);
      for (int j=0;j<W;j++) h[i][j]=h[i][j]*scale*p[j]+p[W+j];
    }
    p+=2*W;
  }
  dense(p,scratch,out,n,W,4);
  return true;
}

#if defined(__arm64__)
static _Atomic uint64_t warm_deadline;
static atomic_bool warm_running;
static dispatch_semaphore_t warm_signal;

static bool warm_wanted(void) {
  return clock_gettime_nsec_np(CLOCK_UPTIME_RAW) < atomic_load(&warm_deadline);
}
static void *warm_loop(void *unused) {
  for (;;) {
    dispatch_semaphore_wait(warm_signal, DISPATCH_TIME_FOREVER);
    do {
      // The core sleeps inside wfe until the next event tick, about ten times
      // cheaper than spinning. The scheduler still counts it as busy.
      while (warm_wanted())
        for (int i=0;i<8;i++) __asm__ volatile("wfe");
      atomic_store(&warm_running, false);
      // A key may have extended the deadline just before the flag was cleared.
    } while (warm_wanted() && !atomic_exchange(&warm_running, true));
  }
  return NULL;
}
void keep_warm(uint64_t ns) {
  static dispatch_once_t once;
  dispatch_once(&once, ^{
    warm_signal = dispatch_semaphore_create(0);
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    pthread_attr_set_qos_class_np(&attr, QOS_CLASS_USER_INTERACTIVE, 0);
    pthread_t thread;
    pthread_create(&thread, &attr, warm_loop, NULL);
    pthread_attr_destroy(&attr);
  });
  atomic_store(&warm_deadline, ns ? clock_gettime_nsec_np(CLOCK_UPTIME_RAW) + ns : 0);
  if (ns && !atomic_exchange(&warm_running, true)) dispatch_semaphore_signal(warm_signal);
}
#else
void keep_warm(uint64_t ns) {}
#endif
