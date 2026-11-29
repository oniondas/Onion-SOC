/* riscv-tests image: everything in SRAM at 0x1000_0000 (boot ROM jumps here) */
OUTPUT_ARCH("riscv")
ENTRY(_start)
SECTIONS
{
  . = 0x10000000;
  .text.init : { *(.text.init) }
  .text : { *(.text) }
  . = ALIGN(0x1000);
  .data : { *(.data) *(.sdata) }
  .bss : { *(.bss) *(.sbss) }
  _end = .;
}
