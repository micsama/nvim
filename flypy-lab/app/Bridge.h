#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef uintptr_t FHSession;
typedef struct FHFrame FHFrame;
void fh_start(const char *shared, const char *scratch);
bool fh_build(const char *shared, const char *scratch);
FHSession fh_open(void);
void fh_close(FHSession id);
void fh_clear(FHSession id);
bool fh_key(FHSession id, int key);
bool fh_pick(FHSession id, int index);
typedef struct FHList FHList;
FHList *fh_list(FHSession id, int start);
const char *fh_next(FHList *items);
void fh_end(FHList *items);
const char *fh_raw(FHSession id);
FHFrame *fh_frame(FHSession id);
const char *fh_mark(FHFrame *f);
const char *fh_commit(FHFrame *f);
const char *fh_option(FHFrame *f, int index);
bool fh_more(FHFrame *f);
void fh_release(FHFrame *f);
// FP32 encoder. Both the packed model and its inputs are size-checked by the
// bridge.
#include <stddef.h>
bool fh_score(const void *model, size_t bytes, const int32_t *context, int n,
              const int32_t *options, int count, int width, float *scores);

// Parallel clean-key sentence model. Inputs refer to the bundled syllable buckets.
bool fh_sentence(const void *data, size_t bytes, int n, const int32_t *tokens,
                 const int32_t *starts, const int32_t *sizes, const int32_t *base,
                 int32_t *top, int32_t *fused);
