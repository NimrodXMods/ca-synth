// NPU-P0: a 1-bit CPU with four registers R0..R3 (y = R3). On the rising clock edge:
// rst: all registers 0; op 0 NOP; op 1 LOAD R[reg1] <= data; op 2 MOV R[reg1] <= R[reg2];
// op 3 NAND R0 <= ~(R0 & R1).
module top(input rst, input clk, input [1:0] op, input data, input [1:0] reg1, input [1:0] reg2, output y);
  reg [3:0] R;
  always @(posedge clk)
    if (rst) R <= 4'b0;
    else case (op)
      2'd1: R[reg1] <= data;
      2'd2: R[reg1] <= R[reg2];
      2'd3: R[0] <= ~(R[0] & R[1]);
      default: ;
    endcase
  assign y = R[3];
endmodule
