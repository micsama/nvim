#define ACCELERATE_NEW_LAPACK
#include "Decode.h"
#include "Parallel.h"
#include "JointWeights.h"
#include <stdlib.h>

// Order is shared with training/model/export_transducer.py. All dimensions are fixed
// for the deployed checkpoint. Projection rows remain directly addressable.
enum { V=7995, K=384, H=256, N=97, B=4, P=33, Nodes=P+2*64*B };
// Offsets are in 32-bit words. Only the large matrices use block storage.
typedef struct {
  size_t keyPos, noise, english, encoder, keyBlock, keyNorm;
  size_t symbols, pos, history, histBlock, norm;
  size_t fuse, delta, keyHead, keyBias, textHead, textBias, size;
} Layout;

static Layout layout(int bits) {
  Layout t;
  t.keyPos=matrix_words(V*K,bits);
  t.noise=t.keyPos+N*K;
  t.english=t.noise+2*K;
  t.encoder=t.english+K*5;
  t.keyBlock=matrix_words(10*K*K,bits)+12*K;
  t.keyNorm=t.encoder+8*t.keyBlock;
  t.symbols=t.keyNorm+2*K;
  t.pos=t.symbols+matrix_words(V*H,bits);
  t.history=t.pos+N*H;
  t.histBlock=matrix_words(10*H*H,bits)+12*H;
  t.norm=t.history+4*t.histBlock;
  t.fuse=t.norm+2*H;
  t.delta=t.fuse+matrix_words((K+H)*H,bits)+H;
  t.keyHead=t.delta+matrix_words(H*(K+1),bits)+K+1;
  t.keyBias=t.keyHead+matrix_words(V*K,bits);
  t.textHead=t.keyBias+V;
  t.textBias=t.textHead+matrix_words(V*H,bits);
  t.size=t.textBias+V;
  return t;
}

typedef struct {
  int parent, depth;
  float kv[4][2][H], h[H];
} Node;
// History and fusion run repeatedly within one keypress. Expand only their
// matrices once. The large encoder streams through one reusable scratch block.
enum { Scratch=3*K*K, Hot=4*10*H*H+(K+H)*H+H*(K+1) };
struct JointState {
  int bits;
  Layout w;
  Node node[Nodes];
  float encoded[N][K], tmp[N*K], qkv[3*N*K];
  const float *hot[18];
  size_t used;
  float scratch[];
};

size_t joint_bytes(int bits) {
  if (bits!=4 && bits!=8 && bits!=32) return 0;
  return layout(bits).size*sizeof(float);
}
JointState *joint_create(int bits) {
  if (!joint_bytes(bits)) return NULL;
  size_t extra=bits==32 ? 0 : (Scratch+Hot)*sizeof(float);
  JointState *s=calloc(1,sizeof(*s)+extra);
  if (s) { s->bits=bits; s->w=layout(bits); }
  return s;
}
void joint_destroy(JointState *s) { free(s); }
void joint_reset(JointState *s) {
  memset(s->node,0,sizeof(s->node));
}

static const float *project(JointState *s,const float *p,const float *x,float *y,
                            int n,int in,int out,int slot) {
  if (s->bits==32) return dense(p,x,y,n,in,out);
  const float *bias=p+matrix_words(in*out,s->bits);
  const float *w;
  if (slot<0) {
    w=unpack_weights(p,s->bits,in*out,s->scratch);
  } else {
    if (!s->hot[slot]) {
      s->hot[slot]=unpack_weights(p,s->bits,in*out,s->scratch+Scratch+s->used);
      s->used+=in*out;
    }
    w=s->hot[slot];
  }
  cblas_sgemm(CblasRowMajor,CblasNoTrans,CblasTrans,n,out,in,1,x,in,w,in,0,y,out);
  for (int i=0;i<n;i++) vDSP_vadd(y+i*out,1,bias,1,y+i*out,1,out);
  return bias+out;
}

static inline const float *row(JointState *s,const float *p,int r,int width,float *buf) {
  return unpack_weights(p+matrix_words(r*width,s->bits),s->bits,width,buf);
}

bool joint_encode(JointState *s, const void *data, int n, const int32_t *ids, const float *features) {
  if (n<1 || n>N) return false;
  const float *m=data;
  const Layout w=s->w;
  float *x=s->encoded[0], *tmp=s->tmp, *qkv=s->qkv;
  float zero[K], token[K];
  const float *blank=row(s,m,0,K,zero);
  for (int i=0;i<n;i++) {
    if (ids[i]<1 || ids[i]>=V) return false;
    const float *key=row(s,m,ids[i],K,token);
    for (int j=0;j<K;j++) {
      float v=key[j]+m[w.keyPos+i*K+j]+blank[j]+(m[w.noise+j]+m[w.noise+K+j]);
      for (int a=0;a<5;a++) v+=features[i*5+a]*m[w.english+j*5+a];
      s->encoded[i][j]=v;
    }
  }
  for (int l=0;l<8;l++) {
    const float *p=normalize(m+w.encoder+l*w.keyBlock,x,tmp,n,K);
    p=project(s,p,tmp,qkv,n,K,3*K,-1);
    attention(qkv,tmp,n,K,8);
    p=project(s,p,tmp,qkv,n,K,K,-1);
    vDSP_vadd(x,1,qkv,1,x,1,n*K);
    p=normalize(p,x,tmp,n,K);
    p=project(s,p,tmp,qkv,n,K,3*K,-1);
    for (int j=0;j<n*3*K;j++) qkv[j]=fmaxf(0,qkv[j]);
    project(s,p,qkv,tmp,n,3*K,K,-1);
    vDSP_vadd(x,1,tmp,1,x,1,n*K);
  }
  normalize(m+w.keyNorm,x,x,n,K);
  return true;
}

// Each node stores one token's K,V at every layer, and links to its prefix.
// The initial context can be evaluated in one causal batch. Later batches
// contain only new siblings from the beam at a single consumed key offset.
bool joint_history(JointState *s, const void *data, int start, int count,
                   const int32_t *tokens, const int32_t *parents, const int32_t *reuse) {
  if (count<1 || count>P || start<0 || start>Nodes-count) return false;
  const float *m=data;
  const Layout w=s->w;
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
      float token[H];
      vDSP_vadd(row(s,m+w.symbols,tokens[i],H,token),1,m+w.pos+depth*H,1,x+n*H,1,H);
      n++;
    }
    node->parent=parent;
    node->depth=depth;
  }
  if (!n) return true;
  for (int l=0;l<4;l++) {
    const float *p=normalize(m+w.history+l*w.histBlock,x,tmp,n,H);
    p=project(s,p,tmp,qkv,n,H,3*H,4*l);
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
    p=project(s,p,tmp,qkv,n,H,H,4*l+1);
    vDSP_vadd(x,1,qkv,1,x,1,n*H);
    p=normalize(p,x,tmp,n,H);
    p=project(s,p,tmp,qkv,n,H,3*H,4*l+2);
    int size=n*H*3;
    float scale=M_SQRT1_2;
    vDSP_vsmul(qkv,1,&scale,tmp,1,size);
    for (int j=0;j<size;j++) tmp[j]=erff(tmp[j]);
    for (int j=0;j<size;j++) qkv[j]*=.5f*(1+tmp[j]);
    project(s,p,qkv,tmp,n,3*H,H,4*l+3);
    vDSP_vadd(x,1,tmp,1,x,1,n*H);
  }
  normalize(m+w.norm,x,tmp,n,H);
  for (int i=0;i<n;i++) memcpy(s->node[slots[i]].h,tmp+i*H,H*sizeof(float));
  return true;
}

bool joint_scores(JointState *s, const void *data, int at, int literal,
                  int start, int count, const int32_t *ids, int choices, float *out) {
  if (at<0 || at>=N || literal<1 || literal>=V || count<1 || count>B ||
      start<0 || start>Nodes-count || choices<1 || choices>V) return false;
  const float *m=data;
  const Layout w=s->w;
  float input[B][K+H], hidden[B*H], delta[B][K+1];
  for (int i=0;i<count;i++) {
    memcpy(input[i],s->encoded[at],K*sizeof(float));
    memcpy(input[i]+K,s->node[start+i].h,H*sizeof(float));
  }
  project(s,m+w.fuse,input[0],hidden,count,K+H,H,16);
  for (int i=0;i<count*H;i++) hidden[i]/=1+expf(-hidden[i]);
  project(s,m+w.delta,hidden,delta[0],count,H,K+1,17);
  float gate[B];
  for (int i=0;i<count;i++) {
    vDSP_vadd(s->encoded[at],1,delta[i],1,delta[i],1,K);
    gate[i]=1/(1+expf(1.5f-delta[i][K]));
  }
  // Hypotheses at this key share the same legal rows.
  for (int j=0;j<choices;j++) {
    int k=ids[j], t=j ? k : literal;
    if (k<0 || k>=V) return false;
    float textRow[H], keyRow[K];
    const float *th=row(s,m+w.textHead,t,H,textRow), *kh=row(s,m+w.keyHead,k,K,keyRow);
    for (int i=0;i<count;i++) {
      float text=m[w.textBias+t]+cblas_sdot(H,s->node[start+i].h,1,th,1);
      out[i*choices+j]=m[w.keyBias+k]+cblas_sdot(K,delta[i],1,kh,1)+gate[i]*text;
    }
  }
  for (int i=0;i<count;i++,out+=choices) {
    float max=-INFINITY, sum=0;
    for (int j=0;j<choices;j++) max=fmaxf(max,out[j]);
    for (int j=0;j<choices;j++) sum+=expf(out[j]-max);
    float norm=max+logf(sum);
    if (!isfinite(norm)) return false;
    for (int j=0;j<choices;j++) out[j]-=norm;
  }
  return true;
}

// Same features and order as PhraseEvidence. The base scores are log probabilities.
// Re-normalizing after the residual keeps paths at different offsets comparable.
typedef struct {
  float query[(K+H+1)*8], hidden[(18+1)*32], out[33];
} PhraseWeights;
size_t phrase_bytes(void) { return sizeof(PhraseWeights); }

bool phrase_scores(JointState *s, const void *data, int at, int start, int count,
                   const float *items, int choices, float *out) {
  if (at<0 || at>=N || count<1 || count>B || start<0 || start>Nodes-count ||
      choices<1 || choices>V) return false;
  const PhraseWeights *m=data;
  enum { Limit=10 };
  for (int i=0;i<count;i++,items+=Limit*9,out+=choices) {
    if (items[0]==0) continue;
    float input[K+H], query[8], features[Limit][18], hidden[Limit*32], value[Limit];
    memcpy(input,s->encoded[at],K*sizeof(float));
    memcpy(input+K,s->node[start+i].h,H*sizeof(float));
    dense(m->query,input,query,1,K+H,8);
    for (int j=0;j<8;j++) query[j]=tanhf(query[j]);
    int n=0, slot[Limit];
    for (;n<Limit && items[n*9]!=0;n++) {
      int a=slot[n]=(int)items[n*9];
      if (a<1 || a>=choices) return false;
      memcpy(features[n],items+n*9+1,8*sizeof(float));
      features[n][8]=fmaxf(-16,out[a])/4;
      features[n][9]=fmaxf(-16,out[0])/4;
      memcpy(features[n]+10,query,8*sizeof(float));
    }
    dense(m->hidden,features[0],hidden,n,18,32);
    for (int j=0;j<n*32;j++) hidden[j]/=1+expf(-hidden[j]);
    dense(m->out,hidden,value,n,32,1);
    for (int j=0;j<n;j++) {
      bool best=true;
      for (int k=0;k<n;k++) if (slot[j]==slot[k] &&
          (value[j]<value[k] || (value[j]==value[k] && j>k))) best=false;
      if (best) out[slot[j]]+=6*tanhf(value[j]/6);
    }
    float sum=0;
    for (int j=0;j<choices;j++) sum+=expf(out[j]);
    if (!isfinite(sum) || sum<=0) return false;
    float shift=logf(sum);
    for (int j=0;j<choices;j++) out[j]-=shift;
  }
  return true;
}
