#include "Decode.h"
#include <dispatch/dispatch.h>
#include <pthread.h>
#include <stdatomic.h>
#include <time.h>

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
