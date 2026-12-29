/* Small Cortex-M7 part, sized down so that fitment decisions are visible. */
MEMORY
{
  ITCM  (rx)  : ORIGIN = 0x00000000, LENGTH = 1K
  FLASH (rx)  : ORIGIN = 0x08000000, LENGTH = 64K
  DTCM  (rw)  : ORIGIN = 0x20000000, LENGTH = 8K
  RAM   (rw)  : ORIGIN = 0x24000000, LENGTH = 32K
}
_Min_Stack_Size = 0x200;
ENTRY(Reset_Handler)
SECTIONS
{
  .vectors : { KEEP(*(.vectors)) } > FLASH
  .itcm : { *(.itcm*) . = ALIGN(4); } > ITCM AT > FLASH
  .text : { *(.text*) *(.rodata*) . = ALIGN(4); } > FLASH
  .data : { *(.data*) . = ALIGN(4); } > DTCM AT > FLASH
  .bss (NOLOAD) : { *(.dtcm_bss*) *(.bss*) *(COMMON) . = ALIGN(4); end = .; } > DTCM
  .ram (NOLOAD) : { *(.dma_ram*) } > RAM
}
