// Four 1-bit registers; synchronous reset, write port (waddr, data, write_enable), every register visible.
module top(input rst, input clk, input data, input [1:0] waddr, input write_enable,
           output y0, output y1, output y2, output y3);
  reg [3:0] r;
  always @(posedge clk)
    if (rst) r <= 4'b0;
    else if (write_enable) r[waddr] <= data;
  assign {y3, y2, y1, y0} = r;
endmodule
