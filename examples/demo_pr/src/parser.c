#include "parser.h"
#include <stdlib.h>
#include <string.h>

int parse_frame(const char *text, char *name, int32_t *value)
{
    char *copy = malloc(strlen(text) + 1);
    if (copy == NULL) {
        return -1;
    }
    strcpy(copy, text);
    char *eq = strchr(copy, '=');
    if (eq == NULL) {
        return -1;
    }
    *eq = '\0';
    strcpy(name, copy);
    *value = (int32_t)strtol(eq + 1, NULL, 10);
    free(copy);
    return 0;
}
