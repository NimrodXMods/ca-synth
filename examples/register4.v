module top(input CLK, input [3:0] Data, input E, input RST, output reg [3:0] Q);
  always @(posedge CLK)
    if (RST) Q <= 4'b0;
    else if (E) Q <= Data;
endmodule
