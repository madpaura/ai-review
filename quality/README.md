# How good are the reviews?

These programs measure ai-review on [Zephyr](https://github.com/zephyrproject-rtos/zephyr) 4.3.0. Nothing is sent to the Zephyr project. The Git host is simulated, the sandbox is the real one.

```bash
git clone --depth 1 -b v4.3.0 https://github.com/zephyrproject-rtos/zephyr /tmp/zephyr
docker build -t ai-review/analyzer analyzer && docker build -t ai-review/zephyr quality/zephyr
.venv/bin/python quality/run.py /tmp/zephyr           # planted defects, about 12 minutes
.venv/bin/python quality/run.py /tmp/zephyr races dma # only these groups
.venv/bin/python quality/run.py other                 # other systems, needs no Zephyr source
```

`run.py` always uses the checks as they are in your checkout. It fails when a defect is missed or when a correct look-alike gets a comment.

## Results, 30 December 2026

**All results here are from the checks that need no model.** No model was available for this measurement. What the model adds is not known yet, see the last part.

### Planted defects

| Group | Before | Now | What is planted |
|---|---|---|---|
| Races | 1 of 7 | 7 of 7 | data shared between interrupts, work items and threads |
| Interrupts and locks | 0 of 4 | 4 of 4 | waiting in an interrupt or with interrupts locked |
| Cache and DMA | 0 of 6 | 6 of 6 | missing or removed cache flush and invalidate, DMA from a local array |
| Memory | 4 of 10 | 10 of 10 | leak, use after free, double free, unchecked allocation, overflow, unset value |
| Logic | 6 of 8 | 8 of 8 | wrong operator, stray semicolon, tests that never hold, returning with a lock held |
| Security | 2 of 8 | 8 of 8 | committed key, unchecked TLS peer, weak random, unchecked length from a message, secret in the log |
| Scripts | 14 of 15 | 15 of 15 | Python, shell, JavaScript, Dockerfile, GitHub workflow |
| Firmware and stacks | not measured | 11 of 11 | DTCM growth, nearly full and overflow, DMA buffer in DTCM, thread, main and interrupt stack, recursion, warnings, broken build |
| Tests that run | not measured | 6 of 6 | leak, unset value, overflow, undefined shift, untested lines, failing test |
| The change as a whole | not measured | 8 of 8 | size, ticket, missing test, callers, complexity, conflict marker, format, vulnerable package (osv.dev is simulated) |

The checks were improved until they found these, so this table shows that each feature works. It does not say how many unknown bugs a review finds.

### Without Zephyr

The checks look for general C mistakes, and know the function names of several systems. `quality/run.py other` plants the same ten defects in a small firmware for each of FreeRTOS, CMSIS-RTOS2 with ST's HAL, ThreadX, RT-Thread and bare metal. The first run found 40 of 49. The gaps were names of waiting calls in ThreadX, RT-Thread and CMSIS-RTOS2, a lock released twice through a branch, and two bare metal patterns. Now it finds 49 of 49. As above, the checks were improved until they did.

Each new release of four projects was also reviewed as one change against the release before it: lwIP 2.2.0, the FreeRTOS kernel 10.4.1 with 120 demo files, and the HackRF and Ubertooth firmware. No check that depends on Zephyr said anything there. The new checks in `guards.py` and `heap.py` gave 37 comments of medium severity or higher, and 32 were wrong. After the fixes, the 5 right ones are left. Then newer releases of HackRF, Arduino's AVR core and sigrok's fx2lafw, which were not used for the fixes, gave one such comment. It was wrong and is fixed.

Only for Zephyr: the stack of each thread and of interrupts, the data behind `dev->data`, and work queues.

### Real bugs

Fixes from Zephyr's history were taken back, one at a time, and reviewed. A bug counts as found only if a comment names it.

| Set | First try | Now |
|---|---|---|
| 15 memory, lock and pointer fixes, picked by hand | 0 | 12 |
| 20 more of these, picked by chance | 0 | 5 |
| 20 fixes of any kind, picked by chance | 0 | 0 |

The honest number for a bug that nobody prepared for is therefore close to zero without a model. Most of these bugs are a wrong register, a wrong setting for one chip or a wrong step in a protocol. A rule cannot know that. The model has to, with the wiki and the ticket at hand.

### False alarms

100 ordinary commits with 15,600 new or changed lines give 8 comments of medium severity or higher, in 4 commits. Six are right (one of them minor), and two are races that may not be possible because the hardware takes turns with the code. The checks were adjusted on these commits.

40 commits that were not used for that, with 6,200 lines, gave 6 such comments: two right, two unclear races of the same kind, and two wrong ones, which are fixed since then.

Four of the six are still in Zephyr's main branch on that day:

- `drivers/flash/flash_ite_it51xxx_m1k.c`, `flash_it51xxx_ex_op`: an unknown operation returns with the semaphore still taken, and the next flash call hangs.
- `drivers/video/video_stm32_jpeg.c`, `stm32_jpeg_set_stream`: returns with the mutex held when the resolutions differ.
- The same file, `HAL_JPEG_DataReadyCallback` and `HAL_JPEG_EncodeCpltCallback`: both lock a mutex in an interrupt, which Zephyr does not allow.

## Measure the model

`real_bugs.py` puts real bugs back and reviews each with your own model. It costs one full review for each bug.

```bash
git clone --shallow-since=2025-10-15 https://github.com/zephyrproject-rtos/zephyr /tmp/zephyr-history
ANTHROPIC_API_KEY=... .venv/bin/python quality/real_bugs.py /tmp/zephyr-history --count 5
QUALITY_LLM_URL=http://10.0.0.5:8000/v1 QUALITY_LLM_MODEL=my-model .venv/bin/python quality/real_bugs.py /tmp/zephyr-history
```

A person compares each comment with the title of the fix. The first review also reads all of Zephyr into the code graph, which takes a few minutes.

## Files

- `zephyr_cases.py`: the planted defects. Add one when a review misses something.
- `other_cases.py`: the ones for other systems.
- `cases.py`: applies them and scores the findings.
- `lab.py`: a temporary ai-review installation with a simulated Git host.
