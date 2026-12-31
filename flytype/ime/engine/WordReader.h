// Shared projection for public terms and simulated choices. The tensor order
// matches export_transducer.py. Included after JointState and row().
#pragma once

enum { WordDim=16, WordQuery=24, WordHidden=48, WordInputs=29, WordRows=B*JointWords };

size_t word_reader_bytes(void) {
  return sizeof(float)*(V*WordDim + (2*K+1)*WordQuery +
                        (WordInputs+1)*WordHidden + (WordHidden+1)*4);
}

static inline float word_softplus(float x) {
  return fmaxf(x,0) + log1pf(expf(-fabsf(x)));
}

// Cache by character AND key position. Paths share key evidence but their
// histories are different. Each row of an INT4 head is unpacked just once.
typedef struct {
  int id, position;
  float key, text[B];
} WordToken;

bool word_scores(JointState *s, const void *data, const void *reader, const JointWord *words,
                 int at, int offset, int start, int count, int choices, float *out) {
  if (s->H!=K || at<0 || at>=N || count<1 || count>B || start<0 ||
      start>Nodes-count || choices<2 || choices>V) return false;
  const float *m=data, *embedding=reader;
  float x[B][2*K], q[B][WordQuery], features[WordRows][WordInputs];
  for (int i=0;i<count;i++) {
    memcpy(x[i],s->encoded[at],K*sizeof(float));
    memcpy(x[i]+K,s->h+(start+i)*K,K*sizeof(float));
  }
  const float *wh=dense(embedding+V*WordDim,x[0],q[0],count,2*K,WordQuery);
  for (int i=0;i<count;i++) for (int j=0;j<WordQuery;j++) q[i][j]=tanhf(q[i][j]);

  WordToken seen[4*WordRows];
  int distinct=0, rows=0, cuts[B+1]={0};
  for (int i=0;i<count;i++) {
    const float *scores=out+i*choices;
    float first=-12, second=-12;
    for (int j=0;j<choices;j++) {
      if (scores[j]>first) { second=first; first=scores[j]; }
      else if (scores[j]>second) second=scores[j];
    }
    for (int t=0;t<JointWords;t++) {
      const JointWord *w=words+i*JointWords+t;
      if (!w->length) break;
      if (w->length<2 || w->length>4 || w->slot<1 || w->slot>=choices ||
          w->step<0 || w->step>=w->length || 2*w->step>offset) return false;
      int begin=at-2*w->step;
      if (begin<0 || begin+2*(w->length-1)>=N) return false;
      float *f=features[rows++];
      f[0]=w->frequency; f[1]=w->relative; f[2]=w->length*.25f;
      f[3]=w->final; f[4]=w->half; f[5]=fmaxf(-12,scores[w->slot])*.25f;
      f[6]=offset==2*w->step; f[7]=w->step/3.f;
      f[8]=(scores[w->slot]==first ? second : first)*.25f;
      memset(f+9,0,12*sizeof(float));
      for (int c=0;c<w->length;c++) {
        int id=w->tokens[c], pos=begin+2*c;
        if (id<1 || id>=V) return false;
        int index=0;
        while (index<distinct && (seen[index].id!=id || seen[index].position!=pos)) index++;
        WordToken *part=seen+index;
        if (index==distinct) {
          part->id=id; part->position=pos;
          distinct++;
          float key[K], text[K];
          const float *k=row(s,m+s->w.keyHead,id,K,key);
          const float *h=row(s,m+s->w.textHead,id,K,text);
          part->key=(m[s->w.keyBias+id]+cblas_sdot(K,k,1,s->encoded[pos],1))/5;
          for (int j=0;j<count;j++)
            part->text[j]=(m[s->w.textBias+id]+cblas_sdot(K,h,1,s->h+(start+j)*K,1))/5;
        }
        f[9+c]=part->key;
        f[13+c]=part->text[i];
        f[17+c]=cblas_sdot(WordDim,q[i],1,embedding+WordDim*id,1)*.25f;
      }
      memcpy(f+21,q[i]+WordDim,8*sizeof(float));
    }
    cuts[i+1]=rows;
  }
  if (!rows) return true;
  float hidden[WordRows*WordHidden], value[WordRows][4];
  const float *wo=dense(wh,features[0],hidden,rows,WordInputs,WordHidden);
  for (int j=0;j<rows*WordHidden;j++) hidden[j]/=1+expf(-hidden[j]);
  dense(wo,hidden,value[0],rows,WordHidden,4);
  for (int i=0;i<count;i++) {
    float *scores=out+i*choices;
    const JointWord *hits=words+i*JointWords;
    int n=cuts[i+1]-cuts[i];
    if (!n) continue;
    float change[JointWords];
    for (int t=0;t<n;t++) {
      float strength=hits[t].strength;
      const float *z=value[cuts[i]+t];
      // Channel 1 predicts whether the entire term matches during training.
      // First confirmation and repeats are separate nonnegative contributions.
      change[t]=strength>0 ? fminf(12,fminf(1,strength*3.2f/1.05f)*word_softplus(z[2])+
                                      strength*word_softplus(z[3])) : 5*tanhf(z[0]/5);
    }
    // At most one contribution from each source for a given action.
    for (int t=0;t<n;t++) {
      bool best=true;
      for (int j=0;j<n;j++) if (hits[j].slot==hits[t].slot &&
          (hits[j].strength>0)==(hits[t].strength>0) &&
          (change[j]>change[t] || (j<t && change[j]==change[t]))) best=false;
      if (best) scores[hits[t].slot]+=change[t];
    }
    float high=-INFINITY, sum=0;
    for (int j=0;j<choices;j++) high=fmaxf(high,scores[j]);
    for (int j=0;j<choices;j++) sum+=expf(scores[j]-high);
    float norm=high+logf(sum);
    for (int j=0;j<choices;j++) scores[j]-=norm;
  }
  return true;
}
