#define ACCELERATE_NEW_LAPACK
#include "Decode.h"
#include "Parallel.h"
#include "JointWeights.h"
#include <stdlib.h>

// Order is shared with training/model/export_transducer.py. The key width is fixed;
// key layers, text width and text blocks come from joint.json. Projection rows remain
// directly addressable.
enum { V=7995, K=384, N=97, B=JointBeam, P=JointContext,
       CacheStart=P+JointLive, Nodes=CacheStart+JointCache, MaxH=384, MaxLayers=8,
       Tmp=P*3*MaxH>N*K ? P*3*MaxH : N*K };
// Offsets are in 32-bit words. Only the large matrices use block storage.
typedef struct {
  size_t keyPos, noise, english, encoder, keyBlock, keyNorm;
  size_t symbols, pos, history, histBlock, norm;
  size_t fuse, delta, keyHead, keyBias, textHead, textBias, size;
} Layout;

static bool valid(int bits, int layers, int H, int blocks) {
  return (bits==4 || bits==8 || bits==32) && layers>=1 && layers<=MaxLayers &&
         blocks>=1 && blocks<=MaxLayers && H>=64 && H<=MaxH && H%64==0;
}

static Layout layout(int bits, int layers, int H, int blocks) {
  Layout t;
  t.keyPos=matrix_words(V*K,bits);
  t.noise=t.keyPos+N*K;
  t.english=t.noise+2*K;
  t.encoder=t.english+K*5;
  t.keyBlock=matrix_words(10*K*K,bits)+12*K;
  t.keyNorm=t.encoder+layers*t.keyBlock;
  t.symbols=t.keyNorm+2*K;
  t.pos=t.symbols+matrix_words(V*H,bits);
  t.history=t.pos+N*H;
  t.histBlock=matrix_words(10*H*H,bits)+12*H;
  t.norm=t.history+blocks*t.histBlock;
  t.fuse=t.norm+2*H;
  t.delta=t.fuse+matrix_words((K+H)*H,bits)+H;
  t.keyHead=t.delta+matrix_words(H*(K+1),bits)+K+1;
  t.keyBias=t.keyHead+matrix_words(V*K,bits);
  t.textHead=t.keyBias+V;
  t.textBias=t.textHead+matrix_words(V*H,bits);
  t.size=t.textBias+V;
  return t;
}

// Each node's per-block K,V and final state live in the trailing buffer.
typedef struct { int parent, depth; } Node;
// History and fusion run repeatedly within one keypress. Expand only their
// matrices once. The large encoder streams through one reusable scratch block.
enum { Scratch=3*K*K };
struct JointState {
  int bits, layers, H, blocks;
  Layout w;
  Node node[Nodes];
  float encoded[N][K], tmp[Tmp], qkv[3*N*K];
  float *kv, *h;
  const float *hot[4*MaxLayers+2];
  size_t used;
  float scratch[];
};

static float *kv(JointState *s, int node, int block, int part) {
  return s->kv+((size_t)(node*s->blocks+block)*2+part)*s->H;
}

size_t joint_bytes(int bits, int layers, int H, int blocks) {
  if (!valid(bits,layers,H,blocks)) return 0;
  return layout(bits,layers,H,blocks).size*sizeof(float);
}
JointState *joint_create(int bits, int layers, int H, int blocks) {
  if (!valid(bits,layers,H,blocks)) return NULL;
  size_t states=(size_t)Nodes*(2*blocks+1)*H;
  size_t hot=(size_t)blocks*10*H*H+(K+H)*H+H*(K+1);
  size_t extra=bits==32 ? 0 : Scratch+hot;
  JointState *s=calloc(1,sizeof(*s)+(extra+states)*sizeof(float));
  if (!s) return NULL;
  s->bits=bits; s->layers=layers; s->H=H; s->blocks=blocks;
  s->w=layout(bits,layers,H,blocks);
  s->kv=s->scratch+extra;
  s->h=s->kv+(size_t)Nodes*2*blocks*H;
  return s;
}
void joint_destroy(JointState *s) { free(s); }
void joint_reset(JointState *s) {
  memset(s->node,0,sizeof(s->node));
  memset(s->kv,0,(size_t)Nodes*(2*s->blocks+1)*s->H*sizeof(float));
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
  for (int l=0;l<s->layers;l++) {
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

// Save only the final state and per-layer K,V. A live node always gets a
// parent from the current beam, never a link into an evictable cache slot.
static inline void copy_history(JointState *s, int dest, int src) {
  memcpy(kv(s,dest,0,0),kv(s,src,0,0),2*s->blocks*s->H*sizeof(float));
  memcpy(s->h+dest*s->H,s->h+src*s->H,s->H*sizeof(float));
}

void joint_remember(JointState *s, int node, int slot) {
  if (node<P || node>=CacheStart || slot<0 || slot>=JointCache) return;
  copy_history(s,CacheStart+slot,node);
}

// Each node stores one token's K,V at every layer, and links to its prefix.
// The initial context can be evaluated in one causal batch. Later batches
// contain only new siblings from the beam at a single consumed key offset.
bool joint_history(JointState *s, const void *data, int start, int count,
                   const int32_t *tokens, const int32_t *parents, const int32_t *reuse) {
  if (count<1 || count>P || start<0 || start>CacheStart-count) return false;
  const float *m=data;
  const Layout w=s->w;
  const int H=s->H, blocks=s->blocks;
  int slots[P], n=0;
  float x[P*MaxH], *tmp=s->tmp, *qkv=s->qkv;
  for (int i=0;i<count;i++) {
    int id=start+i, parent=parents[i], old=reuse[i];
    if (parent < -1 || parent>=id || old>=JointCache || tokens[i]<1 || tokens[i]>=V) return false;
    Node *node=s->node+id;
    int depth=parent<0 ? 0 : s->node[parent].depth+1;
    if (depth>=N) return false;
    if (old>=0) {
      copy_history(s,id,CacheStart+old);
    } else {
      slots[n]=id;
      float token[MaxH];
      vDSP_vadd(row(s,m+w.symbols,tokens[i],H,token),1,m+w.pos+depth*H,1,x+n*H,1,H);
      n++;
    }
    node->parent=parent;
    node->depth=depth;
  }
  if (!n) return true;
  for (int l=0;l<blocks;l++) {
    const float *p=normalize(m+w.history+l*w.histBlock,x,tmp,n,H);
    p=project(s,p,tmp,qkv,n,H,3*H,4*l);
    for (int i=0;i<n;i++) {
      float *src=qkv+3*i*H;
      memcpy(kv(s,slots[i],l,0),src+H,2*H*sizeof(float));
      int chain[N], length=0;
      for (int k=slots[i];k>=0;k=s->node[k].parent) chain[length++]=k;
      for (int a=0;a<H;a+=64) {
        float *dst=tmp+i*H+a, w[N], max=-INFINITY, total=0;
        for (int j=0;j<length;j++) {
          w[j]=cblas_sdot(64,src+a,1,kv(s,chain[j],l,0)+a,1)*0.125f;
          max=fmaxf(max,w[j]);
        }
        for (int j=0;j<length;j++) total+=(w[j]=expf(w[j]-max));
        memset(dst,0,64*sizeof(float));
        for (int j=0;j<length;j++) {
          const float *v=kv(s,chain[j],l,1)+a;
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
  for (int i=0;i<n;i++) memcpy(s->h+slots[i]*H,tmp+i*H,H*sizeof(float));
  return true;
}

bool joint_scores(JointState *s, const void *data, int at, int literal,
                  int start, int count, const int32_t *ids, int choices, float *out) {
  if (at<0 || at>=N || literal<1 || literal>=V || count<1 || count>B ||
      start<0 || start>Nodes-count || choices<1 || choices>V) return false;
  const float *m=data;
  const Layout w=s->w;
  const int H=s->H, hot=4*s->blocks;
  float input[B*(K+MaxH)], hidden[B*MaxH], delta[B][K+1];
  for (int i=0;i<count;i++) {
    memcpy(input+i*(K+H),s->encoded[at],K*sizeof(float));
    memcpy(input+i*(K+H)+K,s->h+(start+i)*H,H*sizeof(float));
  }
  project(s,m+w.fuse,input,hidden,count,K+H,H,hot);
  for (int i=0;i<count*H;i++) hidden[i]/=1+expf(-hidden[i]);
  project(s,m+w.delta,hidden,delta[0],count,H,K+1,hot+1);
  float gate[B];
  for (int i=0;i<count;i++) {
    vDSP_vadd(s->encoded[at],1,delta[i],1,delta[i],1,K);
    gate[i]=1/(1+expf(1.5f-delta[i][K]));
  }
  // Hypotheses at this key share the same legal rows.
  for (int j=0;j<choices;j++) {
    int k=ids[j], t=j ? k : literal;
    if (k<0 || k>=V) return false;
    float textRow[MaxH], keyRow[K];
    const float *th=row(s,m+w.textHead,t,H,textRow), *kh=row(s,m+w.keyHead,k,K,keyRow);
    for (int i=0;i<count;i++) {
      float text=m[w.textBias+t]+cblas_sdot(H,s->h+(start+i)*H,1,th,1);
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

// The optional boundary head follows the text projection. Only the last
// decision on each finished path needs a score, and its parent is still live.
enum { EndHidden=64 };
size_t word_end_bytes(int width) { return (2*width+2)*EndHidden*sizeof(float); }

float word_end_logp(JointState *s, const void *data, int parent, int token) {
  const int H=s->H;
  const float *m=data;
  float buf[MaxH], x[2*MaxH], h[EndHidden];
  memcpy(x,s->h+parent*H,H*sizeof(float));
  const float *embedding=row(s,m+s->w.symbols,token,H,buf);
  for (int j=0;j<H;j++) x[H+j]=5*embedding[j];
  const float *v=dense(m+s->w.size,x,h,1,2*H,EndHidden);
  float logit=0;
  for (int j=0;j<EndHidden;j++) logit+=v[j]*h[j]/(1+expf(-h[j]));
  return -log1pf(fminf(99.f,expf(-logit)));
}

// Per letter: insert one of 26 finals, or replace this key. The no-edit
// action has logit zero, even when the best alternative has a negative logit.
enum { W=96, EditLayers=6, Actions=52 };
size_t key_edit_bytes(void) {
  return (53*W + EditLayers*(3*W*W+3*W) + Actions*(W+1))*sizeof(float);
}

int key_edit(const void *data, const uint8_t *keys, int n, float *logp) {
  static const int32_t dilation[EditLayers]={1,2,4,8,2,1};
  int32_t tokens[48];
  float scratch[5*48][W], logits[48*Actions];
  if (n<4 || n>48) return -1;
  for (int i=0;i<n;i++) {
    if (keys[i]<'a' || keys[i]>'z') return -1;
    tokens[i]=keys[i]-'a'+1+(i%2)*26;
  }
  const float *head=parallel(data,53,n,W,EditLayers,dilation,tokens,scratch);
  dense(head,scratch[0],logits,n,W,Actions);
  int best=0;
  for (int i=1;i<n*Actions;i++) if (logits[i]>logits[best]) best=i;
  float total=expf(-logits[best]);
  for (int i=0;i<n*Actions;i++) total+=expf(logits[i]-logits[best]);
  *logp=-logf(total);
  return best;
}

// Same features and order as PhraseEvidence. The base scores are log probabilities.
// Re-normalizing after the residual keeps paths at different offsets comparable.
// Layout: query (K+H)x8 and bias, hidden 18x32 and bias, out 32x1 and bias.
size_t phrase_bytes(int H) { return ((K+H+1)*8+(18+1)*32+33)*sizeof(float); }

bool phrase_scores(JointState *s, const void *data, int at, int start, int count,
                   const float *items, int choices, float *out) {
  if (at<0 || at>=N || count<1 || count>B || start<0 || start>Nodes-count ||
      choices<1 || choices>V) return false;
  const int H=s->H;
  const float *wq=data, *wh=wq+(K+H+1)*8, *wo=wh+(18+1)*32;
  enum { Limit=10 };
  for (int i=0;i<count;i++,items+=Limit*9,out+=choices) {
    if (items[0]==0) continue;
    float input[K+MaxH], query[8], features[Limit][18], hidden[Limit*32], value[Limit];
    memcpy(input,s->encoded[at],K*sizeof(float));
    memcpy(input+K,s->h+(start+i)*H,H*sizeof(float));
    dense(wq,input,query,1,K+H,8);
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
    dense(wh,features[0],hidden,n,18,32);
    for (int j=0;j<n*32;j++) hidden[j]/=1+expf(-hidden[j]);
    dense(wo,hidden,value,n,32,1);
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

#include "WordReader.h"
