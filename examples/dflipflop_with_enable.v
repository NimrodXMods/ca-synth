module top(input CLK, input D, input E, output reg Q);
  always @(posedge CLK) if (E) Q <= D;
endmodule
