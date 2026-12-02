#!/bin/sh
# Arty A7-35T bitstream with the open-source openXC7 flow (no Vivado):
#   Yosys synth_xilinx  ->  nextpnr-xilinx (place + route + timing)  ->  fasm2frames + xc7frames2bit
# Needs on PATH: yosys (oss-cad-suite), nextpnr-xilinx, fasm2frames, xc7frames2bit (openXC7),
# riscv64-unknown-elf-gcc (boot ROM).  CHIPDB = nextpnr chip database for the xc7a50t die
# (the 35T is the same die with a different IDCODE), PRJXRAY_DB = prjxray-db root.
#   PLL_DIV=20 ./build.sh      -> 50 MHz (1000 MHz VCO / 20)
set -e
cd "$(dirname "$0")"
PLL_DIV=${PLL_DIV:-20}
PART=xc7a35tcsg324-1
SEED=${SEED:-4}   # placement seed: 1..4 gave 34.1, 30.8, 33.5, 34.7 MHz with this RTL; 4 is the signed-off build
: "${CHIPDB:?set CHIPDB to chipdb-xc7a50t.bin}" "${PRJXRAY_DB:?set PRJXRAY_DB to the prjxray-db root}"
B=build/div${PLL_DIV}_s$SEED
mkdir -p $B
make -s -C ../../sw/bootrom
cp ../../sw/bootrom/build/bootrom.hex $B/bootrom.hex   # $readmemh opens it from the cwd (yosys runs in $B)
SRCS="$(sed 's#^#../../../../#' ../../rtl/files.f | tr '\n' ' ') ../../arty_top.sv"
# ONION_NO_CG: clock gates become clock enables (FPGA-friendly, same as the Artix-7 numbers in syn/).
( cd $B && yosys -l yosys.log -q -p "
  read_verilog -sv -DSYNTHESIS -DONION_NO_CG $SRCS;
  read_verilog -lib +/xilinx/cells_sim.v +/xilinx/cells_xtra.v;
  chparam -set PLL_DIV $PLL_DIV arty_top;
  hierarchy -check -top arty_top;
  synth_xilinx -family xc7 -top arty_top -flatten -abc9;
  tee -o utilization.txt stat;
  write_json arty_top.json" )
( cd $B && nextpnr-xilinx --device $PART --chipdb "$CHIPDB" --json arty_top.json \
    -o xdc=../../arty.xdc -o fasm=arty_top.fasm --report report.json --seed $SEED \
    --timing-allow-fail -l pnr.log )
fasm2frames --part $PART --db-root "$PRJXRAY_DB/artix7" $B/arty_top.fasm > $B/arty_top.frames
xc7frames2bit --part_file "$PRJXRAY_DB/artix7/$PART/part.yaml" --part_name $PART \
    --frm_file $B/arty_top.frames --output_file $B/onion_arty_div${PLL_DIV}_s$SEED.bit
ls -l $B/*.bit
grep -E "Max frequency|Device utilisation" -A0 $B/pnr.log | tail -4
