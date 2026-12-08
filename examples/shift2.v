module top(input [3:0] a, output [3:0] shifted_a);
  assign shifted_a = {a[0], a[3:1]};
endmodule
