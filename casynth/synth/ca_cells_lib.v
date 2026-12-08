// The CA cell library as Verilog blackboxes (read with `read_verilog -lib`): a design may instantiate any CA
// cell by name, like an FPGA vendor's primitives, to force a mapping. Instances pass through synthesis untouched
// (abc maps only yosys's internal gates). Pin names as in casynth/common/celltypes.py CELL_TYPES.

module CA_NAND2(input A, input B, output Y); endmodule
module CA_INV(input A, output Y); endmodule
module CA_BUF(input A, output Y); endmodule
module CA_AND2(input A, input B, output Y); endmodule
module CA_OR2(input A, input B, output Y); endmodule
module CA_NOR2(input A, input B, output Y); endmodule
module CA_XOR2(input A, input B, output Y); endmodule
module CA_XNOR2(input A, input B, output Y); endmodule
module CA_MUX2(input A, input B, input S, output Y); endmodule  // Y = S ? B : A
module CA_TIE0(output Y); endmodule
module CA_TIE1(output Y); endmodule
module CA_DFF(input D, input C, output Q); endmodule  // rising-edge D flip-flop
module CA_DLATCH(input D, input E, output Q); endmodule  // transparent while E=1
module CA_RSLATCH(input S, input R, output Q); endmodule  // set-dominant set/reset latch
