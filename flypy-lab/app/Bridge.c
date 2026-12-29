#include "Bridge.h"
#include <rime_api.h>
#include <stdlib.h>

static RimeApi *api;
struct FHFrame {
  RimeContext ctx;
  RimeCommit commit;
  bool has_ctx, has_commit;
};

static void configure(const char *shared, const char *scratch, bool deploy) {
  api = rime_get_api();
  RIME_STRUCT(RimeTraits, t);
  t.shared_data_dir = shared;
  t.user_data_dir = scratch;
  t.app_name = "rime.flypylab";
  t.distribution_name = "Flypy Lab";
  t.distribution_code_name = "flypylab";
  t.distribution_version = "0.1";
  t.min_log_level = 2;
  t.log_dir = "";
  api->setup(&t);
  if (deploy)
    api->deployer_initialize(&t);
  else
    api->initialize(&t);
}

bool fh_build(const char *shared, const char *scratch) {
  configure(shared, scratch, true);
  return api->deploy();
}
void fh_start(const char *shared, const char *scratch) {
  configure(shared, scratch, false);
}
FHSession fh_open(void) {
  FHSession s = api->create_session();
  if (s && !api->select_schema(s, "flylab")) {
    api->destroy_session(s);
    return 0;
  }
  return s;
}
void fh_close(FHSession id) {
  if (id)
    api->destroy_session(id);
}
void fh_clear(FHSession id) { api->clear_composition(id); }
bool fh_key(FHSession id, int key) { return api->process_key(id, key, 0); }
bool fh_pick(FHSession id, int i) {
  return i >= 0 && api->select_candidate(id, i);
}
// Reading later candidates must not move the composition or the Rime cursor.
struct FHList { RimeCandidateListIterator iter; };
FHList *fh_list(FHSession id, int start) {
  FHList *list = calloc(1, sizeof *list);
  if (list && !api->candidate_list_from_index(id, &list->iter, start)) {
    free(list);
    return NULL;
  }
  return list;
}
const char *fh_next(FHList *list) {
  return api->candidate_list_next(&list->iter) ? list->iter.candidate.text : NULL;
}
void fh_end(FHList *list) {
  api->candidate_list_end(&list->iter);
  free(list);
}
const char *fh_raw(FHSession id) { return api->get_input(id); }
FHFrame *fh_frame(FHSession id) {
  FHFrame *f = calloc(1, sizeof *f);
  if (!f)
    return NULL;
  RIME_STRUCT_INIT(RimeContext, f->ctx);
  RIME_STRUCT_INIT(RimeCommit, f->commit);
  f->has_commit = api->get_commit(id, &f->commit);
  f->has_ctx = api->get_context(id, &f->ctx);
  return f;
}
const char *fh_mark(FHFrame *f) { return f->ctx.composition.preedit; }
const char *fh_commit(FHFrame *f) { return f->commit.text; }
const char *fh_option(FHFrame *f, int i) {
  if (i < 0 || i >= f->ctx.menu.num_candidates)
    return NULL;
  return f->ctx.menu.candidates[i].text;
}
bool fh_more(FHFrame *f) {
  return f->ctx.menu.num_candidates && !f->ctx.menu.is_last_page;
}
void fh_release(FHFrame *f) {
  if (f->has_ctx)
    api->free_context(&f->ctx);
  if (f->has_commit)
    api->free_commit(&f->commit);
  free(f);
}
