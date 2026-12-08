// SR latch, set-dominant; recognised and mapped to CA_RSLATCH.
module top(input R, input S, output reg Q);
  always @* begin
    if (S) Q = 1'b1;
    else if (R) Q = 1'b0;
  end
endmodule
