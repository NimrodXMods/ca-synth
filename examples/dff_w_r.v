// Synchronous reset, with priority over enable.
module top(input CLK, input D, input E, input RST, output reg Q);
  always @(posedge CLK)
    if (RST) Q <= 1'b0;
    else if (E) Q <= D;
endmodule
