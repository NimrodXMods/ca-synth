module top(input n, output [1:0] decoded);
  assign decoded = {n, ~n};
endmodule
