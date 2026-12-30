#define ACCELERATE_NEW_LAPACK
#include "Decode.h"
#include "Parallel.h"
#include <stdlib.h>

// Order is shared with general/export_transducer.py. All dimensions are fixed
// for the deployed checkpoint. Projection rows remain directly addressable.
enum { V=7995, K=384, H=256, N=97, B=4, P=33, Nodes=P+2*64*B };
#define BLOCK(D) (10*(D)*(D)+12*(D))
typedef struct {
  float keys[V][K], keyPos[N][K], noise[2][K], english[K][5];
  float encoder[8][BLOCK(K)], keyNorm[2*K];
  float symbols[V][H], pos[N][H], history[4][BLOCK(H)], norm[2*H];
  float fuse[(K+H+1)*H], delta[(H+1)*(K+1)];
  float keyHead[V][K], keyBias[V], textHead[V][H], textBias[V];
} Weights;
_Static_assert(sizeof(Weights)==25045751*sizeof(float), "joint weight layout");

typedef struct {
  int parent, depth;
  float kv[4][2][H], h[H];
} Node;
struct JointState {
  Node node[Nodes];
  float encoded[N][K], tmp[N*K], qkv[3*N*K];
};

JointState *joint_create(void) { return calloc(1,sizeof(JointState)); }
void joint_destroy(JointState *s) { free(s); }
void joint_reset(JointState *s) { memset(s,0,sizeof(*s)); }
size_t joint_bytes(void) { return sizeof(Weights); }

bool joint_encode(JointState *s, const void *data, int n, const int32_t *ids, const float *features) {
  if (n<1 || n>N) return false;
  const Weights *m=data;
  float *x=s->encoded[0], *tmp=s->tmp, *qkv=s->qkv;
  for (int i=0;i<n;i++) {
    if (ids[i]<1 || ids[i]>=V) return false;
    for (int j=0;j<K;j++) {
      float v=m->keys[ids[i]][j]+m->keyPos[i][j]+m->keys[0][j]+(m->noise[0][j]+m->noise[1][j]);
      for (int a=0;a<5;a++) v+=features[i*5+a]*m->english[j][a];
      s->encoded[i][j]=v;
    }
  }
  for (int l=0;l<8;l++) {
    const float *p=normalize(m->encoder[l],x,tmp,n,K);
    p=dense(p,tmp,qkv,n,K,3*K);
    attention(qkv,tmp,n,K,8);
    p=dense(p,tmp,qkv,n,K,K);
    vDSP_vadd(x,1,qkv,1,x,1,n*K);
    p=normalize(p,x,tmp,n,K);
    p=dense(p,tmp,qkv,n,K,3*K);
    for (int j=0;j<n*3*K;j++) qkv[j]=fmaxf(0,qkv[j]);
    dense(p,qkv,tmp,n,3*K,K);
    vDSP_vadd(x,1,tmp,1,x,1,n*K);
  }
  normalize(m->keyNorm,x,x,n,K);
  return true;
}

// Each node stores one token's K,V at every layer, and links to its prefix.
// The initial context can be evaluated in one causal batch. Later batches
// contain only new siblings from the beam at a single consumed key offset.
bool joint_history(JointState *s, const void *data, int start, int count,
                   const int32_t *tokens, const int32_t *parents, const int32_t *reuse) {
  if (count<1 || count>P || start<0 || start>Nodes-count) return false;
  const Weights *m=data;
  int slots[P], n=0;
  float x[P*H], *tmp=s->tmp, *qkv=s->qkv;
  for (int i=0;i<count;i++) {
    int id=start+i, parent=parents[i], old=reuse[i];
    if (parent < -1 || parent>=id || old>=Nodes || tokens[i]<1 || tokens[i]>=V) return false;
    Node *node=s->node+id;
    int depth=parent<0 ? 0 : s->node[parent].depth+1;
    if (depth>=N) return false;
    if (old>=0) {
      *node=s->node[old];
    } else {
      slots[n]=id;
      vDSP_vadd(m->symbols[tokens[i]],1,m->pos[depth],1,x+n*H,1,H);
      n++;
    }
    node->parent=parent;
    node->depth=depth;
  }
  if (!n) return true;
  for (int l=0;l<4;l++) {
    const float *p=normalize(m->history[l],x,tmp,n,H);
    p=dense(p,tmp,qkv,n,H,3*H);
    for (int i=0;i<n;i++) {
      Node *node=s->node+slots[i];
      float *src=qkv+3*i*H;
      memcpy(node->kv[l],src+H,2*H*sizeof(float));
      const Node *chain[N];
      int length=0;
      for (int k=slots[i];k>=0;k=s->node[k].parent) chain[length++]=s->node+k;
      for (int a=0;a<H;a+=64) {
        float *dst=tmp+i*H+a, w[N], max=-INFINITY, total=0;
        for (int j=0;j<length;j++) {
          w[j]=cblas_sdot(64,src+a,1,chain[j]->kv[l][0]+a,1)*0.125f;
          max=fmaxf(max,w[j]);
        }
        for (int j=0;j<length;j++) total+=(w[j]=expf(w[j]-max));
        memset(dst,0,64*sizeof(float));
        for (int j=0;j<length;j++) {
          const float *v=chain[j]->kv[l][1]+a;
          float alpha=w[j]/total;
          for (int k=0;k<64;k++) dst[k]+=alpha*v[k];
        }
      }
    }
    p=dense(p,tmp,qkv,n,H,H);
    vDSP_vadd(x,1,qkv,1,x,1,n*H);
    p=normalize(p,x,tmp,n,H);
    p=dense(p,tmp,qkv,n,H,3*H);
    int size=n*H*3;
    float scale=M_SQRT1_2;
    vDSP_vsmul(qkv,1,&scale,tmp,1,size);
    for (int j=0;j<size;j++) tmp[j]=erff(tmp[j]);
    for (int j=0;j<size;j++) qkv[j]*=.5f*(1+tmp[j]);
    dense(p,qkv,tmp,n,3*H,H);
    vDSP_vadd(x,1,tmp,1,x,1,n*H);
  }
  normalize(m->norm,x,tmp,n,H);
  for (int i=0;i<n;i++) memcpy(s->node[slots[i]].h,tmp+i*H,H*sizeof(float));
  return true;
}

bool joint_scores(JointState *s, const void *data, int at, int literal,
                  int start, int count, const int32_t *ids, int choices, float *out) {
  if (at<0 || at>=N || literal<1 || literal>=V || count<1 || count>B ||
      start<0 || start>Nodes-count || choices<1 || choices>V) return false;
  const Weights *m=data;
  float input[B][K+H], hidden[B*H], delta[B][K+1];
  for (int i=0;i<count;i++) {
    memcpy(input[i],s->encoded[at],K*sizeof(float));
    memcpy(input[i]+K,s->node[start+i].h,H*sizeof(float));
  }
  dense(m->fuse,input[0],hidden,count,K+H,H);
  for (int i=0;i<count*H;i++) hidden[i]/=1+expf(-hidden[i]);
  dense(m->delta,hidden,delta[0],count,H,K+1);
  for (int i=0;i<count;i++,out+=choices) {
    vDSP_vadd(s->encoded[at],1,delta[i],1,delta[i],1,K);
    float gate=1/(1+expf(1.5f-delta[i][K])), max=-INFINITY, sum=0;
    for (int j=0;j<choices;j++) {
      int k=ids[j], t=j ? k : literal;
      if (k<0 || k>=V) return false;
      float text=m->textBias[t]+cblas_sdot(H,s->node[start+i].h,1,m->textHead[t],1);
      out[j]=m->keyBias[k]+cblas_sdot(K,delta[i],1,m->keyHead[k],1)+gate*text;
      max=fmaxf(max,out[j]);
    }
    for (int j=0;j<choices;j++) sum+=expf(out[j]-max);
    float norm=max+logf(sum);
    if (!isfinite(norm)) return false;
    for (int j=0;j<choices;j++) out[j]-=norm;
  }
  return true;
}
