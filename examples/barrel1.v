module top(input [3:0] a, input [1:0] shift, output [3:0] shifted_a);
  assign shifted_a = a >> shift;
endmodule
