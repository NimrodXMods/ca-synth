module top(input enable, input n, output [1:0] decoded);
  assign decoded = {enable & n, enable & ~n};
endmodule
