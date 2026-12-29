#ifndef PARSER_H
#define PARSER_H
#include <stddef.h>
#include <stdint.h>

#define MAX_NAME 16

/* Parse one "name=value" frame. Returns 0 on success, -1 on malformed input. */
int parse_frame(const char *text, char *name, int32_t *value);
#endif
