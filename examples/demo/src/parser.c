#include "parser.h"
#include <stdlib.h>
#include <string.h>

int parse_frame(const char *text, char *name, int32_t *value)
{
    const char *eq = strchr(text, '=');
    if (eq == NULL || (size_t)(eq - text) >= MAX_NAME) {
        return -1;
    }
    memcpy(name, text, (size_t)(eq - text));
    name[eq - text] = '\0';
    *value = (int32_t)strtol(eq + 1, NULL, 10);
    return 0;
}
