/* Read before each file by the clang analyzer, so that it knows which functions allocate and free. */
#ifndef __cplusplus
void *k_malloc(__SIZE_TYPE__) __attribute__((ownership_returns(malloc, 1)));
void *k_calloc(__SIZE_TYPE__, __SIZE_TYPE__) __attribute__((ownership_returns(malloc)));
void k_free(void *) __attribute__((ownership_takes(malloc, 1)));
void *pvPortMalloc(__SIZE_TYPE__) __attribute__((ownership_returns(malloc, 1)));
void vPortFree(void *) __attribute__((ownership_takes(malloc, 1)));
#endif
