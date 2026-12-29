#include "parser.h"
#include <assert.h>
#include <string.h>

int main(void)
{
    char name[MAX_NAME];
    int32_t value = 0;
    assert(parse_frame("gain=12", name, &value) == 0);
    assert(strcmp(name, "gain") == 0 && value == 12);
    assert(parse_frame("broken", name, &value) == -1);
    return 0;
}
