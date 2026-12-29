#include "Bridge.h"
int main(int argc, char **argv) {
  return argc == 3 && fh_build(argv[1], argv[2]) ? 0 : 1;
}
