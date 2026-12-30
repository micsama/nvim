#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

bool cursor_logits(const void *data, int W, int S, int C,
                   const int32_t *dilations, int layers, int d, int heads, int global_layers, int ffn,
                   float *scratch, const int32_t *tokens, int prefix,
                   int count, const int32_t *starts, const int32_t *sizes,
                   float *out, int capacity);

bool script_logits(const void *data, int width, int vocab, int heads,
                   const int32_t *dilations, int layers, float *scratch,
                   const int32_t *tokens, int count, float *out);

/// Keep a performance core clocked up for this long, so the next key does not start on a slow one.
/// Costs about 0.2 W while it lasts. Zero stops it. Does nothing on Intel.
void keep_warm(uint64_t nanoseconds);

// The joint model operates on one composition at a time.
typedef struct JointState JointState;
JointState *joint_create(int bits);
void joint_destroy(JointState *state);
void joint_reset(JointState *state);
size_t joint_bytes(int bits);
bool joint_encode(JointState *state, const void *data, int n, const int32_t *ids, const float *features);
bool joint_history(JointState *state, const void *data, int start, int count,
                   const int32_t *tokens, const int32_t *parents, const int32_t *reuse);
bool joint_scores(JointState *state, const void *data, int at, int literal,
                  int start, int count, const int32_t *ids, int choices, float *out);
size_t phrase_bytes(void);
bool phrase_scores(JointState *state, const void *data, int at, int start, int count,
                   const float *items, int choices, float *out);
