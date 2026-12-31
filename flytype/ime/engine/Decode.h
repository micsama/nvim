#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

/// Keep a performance core clocked up for this long, so the next key does not start on a slow one.
/// Costs about 0.2 W while it lasts. Zero stops it. Does nothing on Intel.
void keep_warm(uint64_t nanoseconds);

// The joint model operates on one composition at a time.
// One context (BOS + 32 characters), then three disjoint generations. Offset
// zero uses the last context node. Nonempty prefixes use offsets 1 through 47.
enum { JointContext = 33, JointMaxKeys = 48, JointBeam = 4, JointBanks = 3,
       JointBankSize = (JointMaxKeys-1)*JointBeam };
typedef struct JointState JointState;
// layers: key encoder layers; width, blocks: causal text model.
JointState *joint_create(int bits, int layers, int width, int blocks);
void joint_destroy(JointState *state);
void joint_reset(JointState *state);
size_t joint_bytes(int bits, int layers, int width, int blocks);
bool joint_encode(JointState *state, const void *data, int n, const int32_t *ids, const float *features);
bool joint_history(JointState *state, const void *data, int start, int count,
                   const int32_t *tokens, const int32_t *parents, const int32_t *reuse);
bool joint_scores(JointState *state, const void *data, int at, int literal,
                  int start, int count, const int32_t *ids, int choices, float *out);
size_t word_end_bytes(int width);
float word_end_logp(JointState *state, const void *data, int parent, int token);
size_t key_edit_bytes(void);
int key_edit(const void *data, const uint8_t *keys, int n, float *logp);
size_t phrase_bytes(int width);
bool phrase_scores(JointState *state, const void *data, int at, int start, int count,
                   const float *items, int choices, float *out);

// A word is retrieved only from the typed keys. Its slot is the current
// character's index in the legal action table, never its vocabulary ID.
typedef struct {
  int32_t slot, length, step, tokens[4];
  float frequency, relative, strength;
  bool half, final;
} JointWord;
enum { JointPublicWords = 8, JointMemories = 2, JointWords = JointPublicWords + JointMemories };
size_t word_reader_bytes(void);
// One zero-padded group of JointWords per active path.
bool word_scores(JointState *state, const void *data, const void *reader, const JointWord *words,
                 int at, int offset, int start, int count, int choices, float *out);
