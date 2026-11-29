/* OnionSoC firmware linker script: image runs from on-chip SRAM.
 * 0x1000_0000 .text/.rodata/.data/.bss, stack grows down from top of SRAM.
 * (.data needs no copy because the image is loaded straight into SRAM.) */
OUTPUT_ARCH("riscv")
ENTRY(_start)
MEMORY { SRAM (rwx) : ORIGIN = 0x10000000, LENGTH = 64K }
SECTIONS
{
  .text : {
    *(.text.init)
    *(.text .text.*)
  } > SRAM
  .rodata : { *(.rodata .rodata.* .srodata .srodata.*) } > SRAM
  .data : ALIGN(4) {
    *(.data .data.*)
    __global_pointer$ = . + 0x800;
    *(.sdata .sdata.*)
  } > SRAM
  .bss (NOLOAD) : ALIGN(4) {
    __bss_start = .;
    *(.sbss .sbss.*) *(.bss .bss.*) *(COMMON)
    . = ALIGN(4);
    __bss_end = .;
  } > SRAM
  __stack_top = ORIGIN(SRAM) + LENGTH(SRAM);
  _end = __bss_end;
}
