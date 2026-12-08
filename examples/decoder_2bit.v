module top(input [1:0] n, output [3:0] decoded);
  assign decoded = 4'b0001 << n;
endmodule
