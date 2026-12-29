CROSS   = arm-none-eabi-gcc
CFLAGS  = -mcpu=cortex-m7 -mthumb -O2 -ffunction-sections -Wall -Wextra -Isrc
OBJ     = build/main.o build/control.o build/parser.o

all: build/firmware.elf
build/%.o: src/%.c src/*.h
	@mkdir -p build
	$(CROSS) $(CFLAGS) -c $< -o $@
build/firmware.elf: $(OBJ) link.ld
	$(CROSS) -mcpu=cortex-m7 -mthumb -nostartfiles --specs=nosys.specs -T link.ld -Wl,--no-warn-rwx-segments $(OBJ) -o $@

test: build/test_parser
	./build/test_parser
build/test_parser: tests/test_parser.c src/parser.c
	@mkdir -p build
	gcc -g -O0 -Wall -Isrc $^ -o $@
clean:
	rm -rf build
.PHONY: all test clean
